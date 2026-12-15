"""Guarded Snowflake execution: the only way the automation runs SQL.

Why a runner and not "the agent runs SQL after calling the guard": a runtime without hooks
cannot stop an agent that forgets. Here the guard, the role pin and the statement log are
part of the execution path, so they cannot be skipped.

What it does, in order:
  1. Runs statement_guard.check_sql on the whole script. Any blocking finding: nothing is
     sent to Snowflake and the blocked statements are logged.
  2. Connects with the pinned role and warehouse, verifies CURRENT_ROLE(), turns secondary
     roles off, sets a statement timeout and a query tag.
  3. Splits the script (keeping $$ bodies and quoted text intact) and runs each statement.
     A SELECT that touches PROD is first costed with EXPLAIN and refused above the byte cap.
  4. Fetches at most max_rows rows per statement and appends a log record (no row content)
     to .automation/runs/<KEY>/statements.jsonl for VALIDATION.md.

Authentication is whatever the named profile in connections.toml says. The file is looked up in
$SNOWFLAKE_HOME (start-demo-shell.ps1 points it at the demo folder), and tools/make_connection.py
writes it from the .env file.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import policy
from .run_state import now_iso, statements_path
from .scope_guard import check_scope, created_and_dropped
from .statement_guard import PROD_RE, blocking, check_read_only, check_sql, sanitize

READ_KINDS = {"SELECT", "WITH", "SHOW", "DESC", "DESCRIBE", "EXPLAIN", "LIST", "LS"}
# CALL returns its result as a row (stored procedure output), so it is fetched like a read.
FETCH_KINDS = READ_KINDS | {"CALL"}
# Statements that read PROD data into somewhere else are costed like a SELECT.
COSTED_KINDS = {"SELECT", "WITH", "INSERT", "MERGE"}
CTAS_RE = re.compile(r"^\s*create\s+(?:or\s+replace\s+)?(?:(?:local\s+|global\s+)?(?:transient|temporary|temp|volatile)\s+)*table\b.*?\bas\s*\(?\s*(?:select|with)\b", re.IGNORECASE | re.DOTALL)


def needs_cost_check(kind: str, statement: str, touches_prod: bool) -> bool:
    """A statement that scans PROD must pass the byte cap, whether it returns rows or copies them."""
    if not touches_prod:
        return False
    return kind in COSTED_KINDS or (kind == "CREATE" and bool(CTAS_RE.match(statement)))
SCHEMA_RE = re.compile(
    r"\b(?:" + "|".join(policy.PROTECTED_SCHEMAS + policy.WRITE_SCHEMAS) + r")\b(?=\s*\.\s*[\"A-Za-z_])", re.IGNORECASE
)


class RunnerError(RuntimeError):
    pass


@dataclass
class RunnerConfig:
    role: str
    warehouse: str
    database: str
    connection_name: str = ""
    statement_timeout_seconds: int = 300
    max_rows: int = 1000
    preview_rows: int = 5
    prod_read_max_bytes: int = 500_000_000

    @staticmethod
    def from_config(cfg: dict) -> "RunnerConfig":
        sf = cfg["snowflake"]
        return RunnerConfig(
            role=sf["role"],
            warehouse=sf["warehouse"],
            database=sf["database"],
            connection_name=sf.get("connection_name", ""),
            statement_timeout_seconds=sf.get("statement_timeout_seconds", 300),
            max_rows=sf.get("max_result_rows", 1000),
            preview_rows=sf.get("preview_rows", 5),
            prod_read_max_bytes=sf.get("protected_read_max_bytes", 500_000_000),
        )


@dataclass
class StatementResult:
    seq: int
    kind: str
    sql_head: str
    touches_prod: bool
    schemas: list[str]
    status: str  # ok | blocked | error | refused
    rows: int | None = None
    seconds: float | None = None
    query_id: str | None = None
    detail: str = ""
    preview: list[list] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    created: list[str] = field(default_factory=list)  # "TYPE NAME" of objects this statement created (for cleanup)
    dropped: list[str] = field(default_factory=list)

    def log_record(self) -> dict:
        record = {k: v for k, v in self.__dict__.items() if k not in ("preview", "columns")}
        record["at"] = now_iso()
        return record


def split_for_execution(sql: str) -> list[str]:
    """Split on ';' outside quotes and $$ bodies. Comments are removed."""
    text = sanitize(sql.replace("\ufeff", ""), blank_strings=False)
    pieces: list[str] = []
    buf: list[str] = []
    in_dollar = in_quote = False
    i, n = 0, len(text)
    while i < n:
        if not in_quote and text.startswith("$$", i):
            in_dollar = not in_dollar
            buf.append("$$")
            i += 2
            continue
        ch = text[i]
        if not in_dollar and ch == "'":
            if in_quote and text[i + 1 : i + 2] == "'":
                buf.append("''")
                i += 2
                continue
            in_quote = not in_quote
        if ch == ";" and not in_dollar and not in_quote:
            statement = "".join(buf).strip()
            if statement:
                pieces.append(statement)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        pieces.append(tail)
    return pieces


def statement_kind(statement: str) -> str:
    match = re.match(r"\s*\(?\s*([A-Za-z]+)", statement)
    return match.group(1).upper() if match else "UNKNOWN"


def _short(statement: str, limit: int = 200) -> str:
    return " ".join(statement.split())[:limit]


def _schemas(statement: str) -> list[str]:
    return sorted({m.group(0).upper() for m in SCHEMA_RE.finditer(statement)})


def _append_log(repo_root: Path, key: str, results: list[StatementResult]) -> None:
    path = statements_path(repo_root, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for result in results:
            handle.write(json.dumps(result.log_record()) + "\n")


def default_connect(config: RunnerConfig):
    """Connect with the named profile, forcing role, warehouse and database from settings."""
    try:
        import snowflake.connector  # type: ignore
    except ImportError as error:  # pragma: no cover
        raise RunnerError("snowflake-connector-python is not installed: python -m pip install snowflake-connector-python") from error
    kwargs = {"role": config.role, "warehouse": config.warehouse, "database": config.database}
    if config.connection_name:
        kwargs["connection_name"] = config.connection_name
    return snowflake.connector.connect(**kwargs)


def _bytes_assigned(cursor, statement: str) -> int | None:
    try:
        cursor.execute("EXPLAIN USING JSON " + statement)
        row = cursor.fetchone()
        plan = json.loads(row[0]) if row and isinstance(row[0], str) else None
        return int(plan["GlobalStats"]["bytesAssigned"]) if plan else None
    except Exception:  # noqa: BLE001 - any failure means "cannot estimate"
        return None


def run_sql(
    sql: str,
    *,
    key: str,
    repo_root: Path,
    config: RunnerConfig,
    connect: Callable[[RunnerConfig], object] | None = None,
    run_id: str = "",
    log: bool = True,
    scope: list[str] | None = None,
    read_only: bool = False,
) -> dict:
    """Run a script through the guards. Returns {"ok", "results", "violations"}.

    scope=None runs only the statement guard (PROD is read only). A list, even an empty one,
    also applies the scope guard: key-named write targets, PROD reads limited to that list."""
    violations = check_sql(sql, allowed_role=config.role)
    if read_only:
        violations = violations + check_read_only(sql)
    if scope is not None:
        violations = violations + check_scope(sql, key, scope)
    block = blocking(violations)
    statements = split_for_execution(sql)
    if block:
        results = [
            StatementResult(
                seq=i, kind="BLOCKED", sql_head=_short(v.statement or v.detail), touches_prod=bool(PROD_RE.search(v.statement or "")),
                schemas=[], status="blocked", detail=f"{v.rule}: {v.detail}",
            )
            for i, v in enumerate(block, 1)
        ]
        if log:
            _append_log(repo_root, key, results)
        return {"ok": False, "results": results, "violations": violations}

    try:
        connection = (connect or default_connect)(config)
    except RunnerError:
        raise
    except Exception as error:  # noqa: BLE001 - connector errors (login cancelled, role not granted, network)
        raise RunnerError(f"could not connect to Snowflake: {str(error)[:300]}") from error
    results: list[StatementResult] = []
    ok = True
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT CURRENT_ROLE()")
        current = (cursor.fetchone() or [""])[0]
        if str(current).upper() != config.role.upper():
            raise RunnerError(f"session role is {current}, expected {config.role}; refusing to run anything")
        cursor.execute("USE SECONDARY ROLES NONE")
        tag = f"demo:{key}:{run_id}".replace("'", "")
        cursor.execute(f"ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS = {int(config.statement_timeout_seconds)}, QUERY_TAG = '{tag}'")

        for seq, statement in enumerate(statements, 1):
            kind = statement_kind(statement)
            touches_prod = bool(PROD_RE.search(sanitize(statement)))
            result = StatementResult(seq=seq, kind=kind, sql_head=_short(statement), touches_prod=touches_prod, schemas=_schemas(statement), status="ok")
            try:
                if needs_cost_check(kind, statement, touches_prod):
                    cost = _bytes_assigned(cursor, statement)
                    if cost is None:
                        result.status, result.detail = "refused", "cannot estimate the bytes this PROD read would scan; simplify or bound it more"
                    elif cost > config.prod_read_max_bytes:
                        result.status, result.detail = "refused", f"PROD read would scan {cost} bytes, above the cap of {config.prod_read_max_bytes}"
                if result.status == "ok":
                    started = time.monotonic()
                    cursor.execute(statement)
                    result.seconds = round(time.monotonic() - started, 2)
                    result.created, result.dropped = created_and_dropped(sanitize(statement))
                    result.query_id = getattr(cursor, "sfqid", None)
                    if kind in FETCH_KINDS:
                        fetched = cursor.fetchmany(config.max_rows + 1)
                        result.rows = min(len(fetched), config.max_rows)
                        if len(fetched) > config.max_rows:
                            result.detail = f"truncated at {config.max_rows} rows"
                        result.columns = [d[0] for d in (cursor.description or [])]
                        result.preview = [list(r) for r in fetched[: config.preview_rows]]
                    else:
                        result.rows = cursor.rowcount if isinstance(cursor.rowcount, int) and cursor.rowcount >= 0 else None
            except Exception as error:  # noqa: BLE001
                result.status, result.detail = "error", str(error)[:300]
            results.append(result)
            if result.status != "ok":
                ok = False
                break
    finally:
        try:
            connection.close()
        except Exception:  # noqa: BLE001
            pass
        if log:
            _append_log(repo_root, key, results)
    return {"ok": ok, "results": results, "violations": violations}


def statement_log_markdown(records: list[dict], limit: int = 25) -> str:
    """Compact table for VALIDATION.md: target schemas, type, rows, seconds. No row content."""
    header = "| # | Type | Schemas | PROD | Status | Rows | Seconds |\n|---|---|---|---|---|---|---|"
    shown = records[:limit]
    rows = [
        f"| {n} | {r['kind']} | {', '.join(r.get('schemas') or []) or '-'} | {'read' if r.get('touches_prod') else '-'} | {r['status']} | {r.get('rows') if r.get('rows') is not None else '-'} | {r.get('seconds') if r.get('seconds') is not None else '-'} |"
        for n, r in enumerate(shown, 1)
    ]
    note = f"\n\n{len(records) - limit} further statements not shown." if len(records) > limit else ""
    return header + "\n" + "\n".join(rows) + note
