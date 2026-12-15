"""Statement guard: SQL the automation runs may read PROD but never write to it.

Rule enforced here
  * PROD  = the protected schemas RAW, STAGING, CURATED, OPS and AI of the demo database (policy.py).
            Allowed on PROD: SELECT, SHOW, DESC, EXPLAIN, GET_DDL, LIST.
  * Every write, DDL, grant, CALL or COPY must target a fully qualified object in the write schema
    (SANDBOX). An unqualified target is rejected, so a leftover USE SCHEMA can never decide where a
    write lands.
  * Reads of PROD tables must be bounded (WHERE / LIMIT / SAMPLE ...). Metadata reads,
    COUNT(*) and GET_DDL are exempt.
  * Dynamic SQL (EXECUTE IMMEDIATE, IDENTIFIER(...)) is rejected because it cannot be analysed.

Limits: this is a static check. It cannot see SQL built from strings at run time. The Snowflake
role grants are the hard control; this guard stops the attempt before it is sent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import policy

DEFAULT_ROLE = policy.ROLE

PROD_RE = policy.PROTECTED_RE
WRITE_RE = policy.WRITE_RE

_ID = r'(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_$]*)'
NAME = rf"@?{_ID}(?:\s*\.\s*{_ID}){{0,2}}"

_CREATE_MODS = (
    r"(?:(?:LOCAL|GLOBAL|TEMP|TEMPORARY|VOLATILE|TRANSIENT|SECURE|RECURSIVE|EXTERNAL|"
    r"MATERIALIZED|DYNAMIC|HYBRID|ICEBERG|EVENT|APPLICATION|NETWORK|STORAGE|API|"
    r"NOTIFICATION|SECURITY|CATALOG|AGGREGATE)\s+)*"
)
_OBJTYPE = r"(SEMANTIC\s+VIEW|[A-Za-z]+(?:\s+(?:FORMAT|POLICY|MONITOR))?)"

RE_INSERT = re.compile(rf"\bINSERT\s+(?:OVERWRITE\s+)?INTO\s+({NAME})", re.I)
RE_INSERT_KW = re.compile(r"\bINSERT\s+(?:OVERWRITE\s+)?INTO\b", re.I)
RE_INSERT_MULTI = re.compile(r"\bINSERT\s+(?:OVERWRITE\s+)?(?:ALL|FIRST)\b", re.I)
RE_UPDATE = re.compile(rf"\bUPDATE\s+(?!SET\b)({NAME})(?:\s+(?:AS\s+)?{_ID})?\s+SET\b", re.I)
RE_UPDATE_KW = re.compile(r"\bUPDATE\s+(?!SET\b)(?![;)])\S", re.I)
RE_DELETE = re.compile(rf"\bDELETE\s+FROM\s+({NAME})", re.I)
RE_DELETE_KW = re.compile(r"\bDELETE\s+FROM\b", re.I)
RE_MERGE = re.compile(rf"\bMERGE\s+INTO\s+({NAME})", re.I)
RE_MERGE_KW = re.compile(r"\bMERGE\s+INTO\b", re.I)
RE_TRUNCATE = re.compile(rf"\bTRUNCATE\s+(?:TABLE\s+)?(?:IF\s+EXISTS\s+)?({NAME})", re.I)
RE_TRUNCATE_KW = re.compile(r"\bTRUNCATE\b", re.I)
RE_CREATE = re.compile(
    rf"\bCREATE\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?{_CREATE_MODS}{_OBJTYPE}\s+(?:IF\s+NOT\s+EXISTS\s+)?({NAME})",
    re.I,
)
RE_CREATE_KW = re.compile(r"\bCREATE\b", re.I)
RE_DROP = re.compile(rf"\b(?:DROP|UNDROP)\s+{_OBJTYPE}\s+(?:IF\s+EXISTS\s+)?({NAME})", re.I)
RE_DROP_KW = re.compile(r"\b(?:DROP|UNDROP)\b", re.I)
RE_ALTER = re.compile(
    rf"\bALTER\s+(?:(?:DYNAMIC|MATERIALIZED|EXTERNAL)\s+)?{_OBJTYPE}\s+(?:IF\s+EXISTS\s+)?({NAME})", re.I
)
RE_ALTER_KW = re.compile(r"\bALTER\b", re.I)
RE_CALL = re.compile(rf"\bCALL\s+({NAME})", re.I)
RE_CALL_KW = re.compile(r"\bCALL\b", re.I)
RE_COPY = re.compile(rf"\bCOPY\s+INTO\s+({NAME})", re.I)
RE_COPY_KW = re.compile(r"\bCOPY\s+INTO\b", re.I)
RE_FILE_OPS = re.compile(r"^\s*(?:PUT|REMOVE|RM)\b", re.I)
RE_DYNAMIC = re.compile(r"\bEXECUTE\s+(?:IMMEDIATE|TASK|ALERT|NOTEBOOK)\b|\bIDENTIFIER\s*\(", re.I)
RE_USE_ROLE = re.compile(rf"\bUSE\s+ROLE\s+({NAME})", re.I)
RE_USE_SECONDARY = re.compile(r"\bUSE\s+SECONDARY\s+ROLES\s+(\w+)", re.I)
RE_GRANT_START = re.compile(r"^\s*(GRANT|REVOKE)\b", re.I)
RE_ALTER_SESSION = re.compile(r"^\s*ALTER\s+SESSION\b", re.I)
RE_COMMENT_ON = re.compile(rf"^\s*COMMENT\s+(?:IF\s+EXISTS\s+)?ON\s+{_ID}(?:\s+{_ID})?\s+({NAME})", re.I)

BOUND_RE = re.compile(
    r"\b(?:WHERE|LIMIT|SAMPLE|TABLESAMPLE|QUALIFY|FETCH)\b|\bTOP\s+\d+|GET_DDL|INFORMATION_SCHEMA|"
    r"^\s*SELECT\s+COUNT\s*\(\s*\*\s*\)\s+FROM\b",
    re.I | re.S,
)
READ_ONLY_FIRST = re.compile(r"^\s*(?:SHOW|DESC|DESCRIBE|EXPLAIN|LIST|LS|USE|SET|UNSET)\b", re.I)
BOUNDED_CHECK_FIRST = re.compile(r"^\s*(?:SELECT|WITH|INSERT|MERGE|UPDATE|DELETE)\b", re.I)
CTAS_RE = re.compile(r"^\s*CREATE\b(?:(?!\bVIEW\b|\bPROCEDURE\b|\bFUNCTION\b|\bTASK\b|\bDYNAMIC\b).)*?\bTABLE\b.*?\bAS\b\s*\(?\s*(?:SELECT|WITH)\b", re.I | re.S)

# CREATE/ALTER/DROP of these are never in scope for the automation.
ACCOUNT_LEVEL = {"ROLE", "USER", "WAREHOUSE", "INTEGRATION", "SHARE", "RESOURCE MONITOR",
                 "DATABASE", "NETWORK POLICY", "ACCOUNT", "REPLICATION", "FAILOVER", "CONNECTION"}


@dataclass(frozen=True)
class Violation:
    """severity 'block' stops the statement. 'review' is shown to a human but does not block
    (dynamic SQL inside a procedure body being deployed, which cannot be analysed statically)."""

    rule: str
    detail: str
    statement: str = ""
    severity: str = "block"

    def __str__(self) -> str:
        excerpt = " ".join(self.statement.split())[:140]
        tag = self.rule if self.severity == "block" else f"{self.rule}:review"
        return f"[{tag}] {self.detail}" + (f" :: {excerpt}" if excerpt else "")


def sanitize(sql: str, blank_strings: bool = True) -> str:
    """Remove comments; optionally blank string literal contents. Keeps $$ bodies as code."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-" or ch == "/" and nxt == "/":
            while i < n and sql[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
            out.append(" ")
            continue
        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'" and j + 1 < n and sql[j + 1] == "'":
                    j += 2
                    continue
                if sql[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if sql[j] == "'":
                    break
                j += 1
            literal = sql[i : j + 1]
            out.append("''" if blank_strings else literal)
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def split_statements(cleaned: str) -> list[tuple[str, bool]]:
    """Split on ';'. Returns (text, inside_dollar_body). Pieces inside $$ ... $$ are marked."""
    pieces: list[tuple[str, bool]] = []
    buf: list[str] = []
    in_body = False
    i, n = 0, len(cleaned)
    while i < n:
        if cleaned.startswith("$$", i):
            buf.append("$$")
            in_body = not in_body
            i += 2
            continue
        if cleaned[i] == ";":
            text = "".join(buf).strip()
            if text:
                pieces.append((text, in_body))
            buf = []
            i += 1
            continue
        buf.append(cleaned[i])
        i += 1
    tail = "".join(buf).strip()
    if tail:
        pieces.append((tail, in_body))
    return pieces


def _parts(name: str) -> list[str]:
    cleaned = name.upper().replace('"', "").lstrip("@")
    return [p.strip() for p in cleaned.split(".")]


def _target_ok(name: str, *, is_schema: bool = False) -> bool:
    """Every write is written as <database>.<write schema>.<object>."""
    parts = _parts(name)
    if is_schema:
        return len(parts) == 2 and parts[0] == policy.DATABASE and policy.is_write_schema(parts[1])
    return len(parts) == 3 and parts[0] == policy.DATABASE and policy.is_write_schema(parts[1])


def _check_target(name: str, rule: str, stmt: str, *, is_schema: bool = False) -> list[Violation]:
    if PROD_RE.search(name.upper()):
        return [Violation(rule, f"write to PROD object {name}", stmt)]
    if not _target_ok(name, is_schema=is_schema):
        return [Violation(rule, f"target {name} is not a fully qualified object in {policy.example_write_schema()}", stmt)]
    return []


def _check_write_pattern(piece: str, regex: re.Pattern, kw: re.Pattern, rule: str) -> list[Violation]:
    violations: list[Violation] = []
    matches = list(regex.finditer(piece))
    if len(kw.findall(piece)) != len(matches):
        violations.append(Violation(rule, "write statement found but its target could not be parsed", piece))
    for match in matches:
        violations.extend(_check_target(match.group(match.lastindex), rule, piece))
    return violations


def _check_grant(piece: str) -> list[Violation]:
    up = piece.upper()
    out: list[Violation] = []
    if PROD_RE.search(up):
        out.append(Violation("grant-prod", "GRANT/REVOKE touching a PROD object", piece))
    if re.search(r"\bOWNERSHIP\b", up):
        out.append(Violation("grant-ownership", "OWNERSHIP grants are not allowed", piece))
    if re.search(r"\b(?:TO|FROM)\s+(?:ROLE\s+)?PUBLIC\b", up):
        out.append(Violation("grant-public", "grants to PUBLIC are not allowed", piece))
    if re.match(r"^\s*(?:GRANT|REVOKE)\s+ROLE\b", up):
        out.append(Violation("grant-role", "granting a role to a role/user is not allowed", piece))
    if "WITH GRANT OPTION" in up:
        out.append(Violation("grant-option", "WITH GRANT OPTION is not allowed", piece))
    on_match = re.search(r"\bON\b(.*?)\b(?:TO|FROM)\b", up, re.S)
    if not on_match or not WRITE_RE.search(on_match.group(1)):
        out.append(Violation("grant-target", "grant target is not an object in the write schema (SANDBOX)", piece))
    return out


def check_sql(sql: str, *, allowed_role: str = DEFAULT_ROLE, blank_strings: bool = True) -> list[Violation]:
    cleaned = sanitize(sql, blank_strings=blank_strings)
    violations: list[Violation] = []

    for role in RE_USE_ROLE.findall(cleaned):
        if role.upper().replace('"', "") != allowed_role.upper():
            violations.append(Violation("use-role", f"USE ROLE {role} is not allowed; only {allowed_role}"))
    for mode in RE_USE_SECONDARY.findall(cleaned):
        if mode.upper() != "NONE":
            violations.append(Violation("use-role", "USE SECONDARY ROLES must be NONE"))

    for piece, in_body in split_statements(cleaned):
        if RE_DYNAMIC.search(piece):
            violations.append(
                Violation(
                    "dynamic-sql",
                    "dynamic SQL cannot be analysed",
                    piece,
                    severity="review" if in_body else "block",
                )
            )
        if RE_GRANT_START.match(piece):
            violations.extend(_check_grant(piece))
            continue
        if RE_FILE_OPS.match(piece):
            ok = WRITE_RE.search(piece) and not PROD_RE.search(piece)
            if not ok:
                violations.append(Violation("stage-write", "PUT/REMOVE only on a stage in the write schema (SANDBOX)", piece))
            continue
        if RE_ALTER_SESSION.match(piece):
            continue

        if RE_INSERT_MULTI.search(piece):
            violations.append(Violation("insert", "multi-table INSERT cannot be analysed", piece))
        violations.extend(_check_write_pattern(piece, RE_INSERT, RE_INSERT_KW, "insert"))
        violations.extend(_check_write_pattern(piece, RE_UPDATE, RE_UPDATE_KW, "update"))
        violations.extend(_check_write_pattern(piece, RE_DELETE, RE_DELETE_KW, "delete"))
        violations.extend(_check_write_pattern(piece, RE_MERGE, RE_MERGE_KW, "merge"))
        violations.extend(_check_write_pattern(piece, RE_TRUNCATE, RE_TRUNCATE_KW, "truncate"))
        violations.extend(_check_write_pattern(piece, RE_CALL, RE_CALL_KW, "call"))
        violations.extend(_check_write_pattern(piece, RE_COPY, RE_COPY_KW, "copy"))

        creates = list(RE_CREATE.finditer(piece))
        if len(RE_CREATE_KW.findall(piece)) != len(creates):
            violations.append(Violation("create", "CREATE found but its target could not be parsed", piece))
        for match in creates:
            kind = re.sub(r"\s+", " ", match.group(1).upper())
            if kind in ACCOUNT_LEVEL:
                violations.append(Violation("create", f"CREATE {kind} is out of scope", piece))
            else:
                violations.extend(_check_target(match.group(2), "create", piece, is_schema=(kind == "SCHEMA")))

        is_alter = bool(re.match(r"^\s*ALTER\b", piece, re.I))
        if not is_alter:  # ALTER ... DROP COLUMN is covered by the ALTER target check below
            drops = list(RE_DROP.finditer(piece))
            if len(RE_DROP_KW.findall(piece)) != len(drops):
                violations.append(Violation("drop", "DROP found but its target could not be parsed", piece))
            for match in drops:
                kind = re.sub(r"\s+", " ", match.group(1).upper())
                if kind in ACCOUNT_LEVEL:
                    violations.append(Violation("drop", f"DROP {kind} is out of scope", piece))
                else:
                    violations.extend(_check_target(match.group(2), "drop", piece, is_schema=(kind == "SCHEMA")))

        alters = list(RE_ALTER.finditer(piece))
        if len(RE_ALTER_KW.findall(piece)) != len(alters):
            violations.append(Violation("alter", "ALTER found but its target could not be parsed", piece))
        for match in alters:
            kind = re.sub(r"\s+", " ", match.group(1).upper())
            if kind in ACCOUNT_LEVEL:
                violations.append(Violation("alter", f"ALTER {kind} is out of scope", piece))
            else:
                violations.extend(_check_target(match.group(2), "alter", piece, is_schema=(kind == "SCHEMA")))
        if is_alter and PROD_RE.search(piece.upper()):
            violations.append(Violation("alter", "ALTER statement mentions a PROD object (rename/swap/target)", piece))

        comment = RE_COMMENT_ON.match(piece)
        if comment:
            violations.extend(_check_target(comment.group(1), "comment", piece))

        # Bounded PROD reads (top-level statements only, not code deployed inside $$ bodies)
        up = piece.upper()
        if (
            not in_body
            and PROD_RE.search(up)
            and not READ_ONLY_FIRST.match(piece)
            and (BOUNDED_CHECK_FIRST.match(piece) or CTAS_RE.match(piece))
            and not BOUND_RE.search(piece)
        ):
            violations.append(
                Violation("unbounded-prod-read", "read of a PROD table needs WHERE, LIMIT or SAMPLE", piece)
            )
    return violations


READ_ONLY_START = re.compile(r"^\s*(SELECT|WITH|SHOW|DESC|DESCRIBE|EXPLAIN|LIST|LS|USE|SET|UNSET)\b", re.I)
READ_ONLY_QUERY_START = re.compile(r"^\s*(?:SELECT|WITH)\b", re.I)
WRITE_WORD_RE = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|TRUNCATE|CREATE|DROP|UNDROP|ALTER|CALL|COPY|PUT|REMOVE|GRANT|REVOKE|EXECUTE)\b", re.I
)
SIDE_EFFECT_FUNCTION_RE = re.compile(r"\bSYSTEM\$(?:CANCEL|ABORT|SEND|ENABLE|DISABLE|SET|UNSET|PIPE_FORCE|WAIT)\w*", re.I)


def check_read_only(sql: str) -> list[Violation]:
    """Extra rule for a read-only run (root-cause analysis): nothing may change, not even a
    temporary table or a sandbox copy. Only queries and metadata statements are allowed."""
    violations: list[Violation] = []
    for piece, _in_body in split_statements(sanitize(sql, blank_strings=True)):
        start = READ_ONLY_START.match(piece)
        if not start:
            word = (piece.split() or ["?"])[0].upper()
            violations.append(
                Violation("read-only-run", f"this run is read only (root-cause analysis); {word} is not allowed. "
                          "Only SELECT, WITH, SHOW, DESC, EXPLAIN, LIST and USE/SET are. Switch with `run mode` only after the cause is documented", piece)
            )
            continue
        if READ_ONLY_QUERY_START.match(piece):
            hit = WRITE_WORD_RE.search(piece)
            if hit:
                violations.append(Violation("read-only-run", f"this run is read only; a query containing {hit.group(0).upper()} is not allowed", piece))
        if SIDE_EFFECT_FUNCTION_RE.search(piece):
            violations.append(Violation("read-only-run", "this run is read only; that system function changes state", piece))
    return violations


def blocking(violations: list[Violation]) -> list[Violation]:
    return [v for v in violations if v.severity == "block"]


def is_clean(sql: str, **kwargs) -> bool:
    return not blocking(check_sql(sql, **kwargs))
