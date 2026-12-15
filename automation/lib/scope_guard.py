"""Scope guard: a run may only touch what its ticket names, and only through key-named copies.

This sits on top of statement_guard (which already stops every PROD write). It adds two rules
that apply inside one ticket's run, in `cli.py sql`:

  1. Every object a statement creates, changes, drops, grants on or calls must be a
     key-named object: its name ends with _VALIDATION_<KEY>, for example
     RETAIL_DEMO_DB.SANDBOX.ORDERS_CLEAN_VALIDATION_DEMO_123. So a run can never overwrite a shared
     object in the write schema (another ticket's copies, anything a person put there).
     Schemas are never created or dropped.
  2. Every PROD object a statement reads (SELECT, JOIN, CLONE source, a name inside a procedure
     body being deployed) must be in the run's scope list, which is the set of tables the changed
     code names, recorded in step S3 with `cli.py run scope`. Metadata statements (SHOW, DESC,
     EXPLAIN, LIST, USE, SET) are exempt, and so is INFORMATION_SCHEMA.

Limits: static text analysis, like the statement guard. A PROD table reached through an
unqualified name or a view on top of it is not seen. The Snowflake role grants remain the hard
control (setup/02_grants.sql).
"""
from __future__ import annotations

import re

from . import policy
from .statement_guard import (
    ACCOUNT_LEVEL,
    NAME,
    READ_ONLY_FIRST,
    RE_ALTER,
    RE_ALTER_SESSION,
    RE_CALL,
    RE_COMMENT_ON,
    RE_COPY,
    RE_CREATE,
    RE_DELETE,
    RE_DROP,
    RE_GRANT_START,
    RE_INSERT,
    RE_MERGE,
    RE_TRUNCATE,
    RE_UPDATE,
    Violation,
    _parts,
    sanitize,
    split_statements,
)

# A PROD object reference: SCHEMA.OBJECT, optionally preceded by the database name.
PROD_REF_RE = policy.PROTECTED_REF_RE
THREE_PART_RE = re.compile(r'("[^"]+"|[A-Za-z_][A-Za-z0-9_$]*)\s*\.\s*("[^"]+"|[A-Za-z_][A-Za-z0-9_$]*)\s*\.\s*("[^"]+"|[A-Za-z_][A-Za-z0-9_$]*)')
SCHEMA_KINDS = {"SCHEMA"}


def key_token(key: str) -> str:
    """DEMO-123 -> DEMO_123 (a valid identifier fragment)."""
    return key.upper().replace("-", "_")


def key_suffix(key: str) -> str:
    """The ending every test object of this ticket carries: _VALIDATION_DEMO_123."""
    return "_VALIDATION_" + key_token(key)


def is_key_named(name: str, key: str) -> bool:
    """True when the object is <NAME>_VALIDATION_<KEY>, with a non-empty <NAME>."""
    obj = _parts(name)[-1]
    suffix = key_suffix(key)
    return obj.endswith(suffix) and len(obj) > len(suffix)


def normalize_scope_entry(entry: str) -> str:
    """'retail_demo_db.STAGING.T1' or 'STAGING.T1' -> 'STAGING.T1'."""
    parts = _parts(entry.strip())
    if len(parts) == 3 and parts[0] == policy.DATABASE:
        parts = parts[1:]
    if len(parts) != 2 or parts[0] not in policy.PROTECTED_SCHEMAS:
        raise ValueError(f"scope entry {entry!r} must look like {policy.DATABASE}.STAGING.TABLE_NAME (a table in a protected schema)")
    return ".".join(parts)


def normalize_scope(entries: list[str]) -> set[str]:
    return {normalize_scope_entry(e) for e in entries}


def _write_targets(piece: str) -> list[tuple[str, str, bool]]:
    """(rule, object name, is_schema) for every object this statement changes."""
    found: list[tuple[str, str, bool]] = []
    for rule, regex in (
        ("insert", RE_INSERT), ("update", RE_UPDATE), ("delete", RE_DELETE), ("merge", RE_MERGE),
        ("truncate", RE_TRUNCATE), ("call", RE_CALL), ("copy", RE_COPY),
    ):
        for match in regex.finditer(piece):
            found.append((rule, match.group(match.lastindex), False))
    for match in RE_CREATE.finditer(piece):
        kind = re.sub(r"\s+", " ", match.group(1).upper())
        if kind not in ACCOUNT_LEVEL:
            found.append(("create", match.group(2), kind in SCHEMA_KINDS))
    if not re.match(r"^\s*ALTER\b", piece, re.I):
        for match in RE_DROP.finditer(piece):
            kind = re.sub(r"\s+", " ", match.group(1).upper())
            if kind not in ACCOUNT_LEVEL:
                found.append(("drop", match.group(2), kind in SCHEMA_KINDS))
    for match in RE_ALTER.finditer(piece):
        kind = re.sub(r"\s+", " ", match.group(1).upper())
        if kind not in ACCOUNT_LEVEL:
            found.append(("alter", match.group(2), kind in SCHEMA_KINDS))
    comment = RE_COMMENT_ON.match(piece)
    if comment:
        found.append(("comment", comment.group(1), False))
    return found


def _grant_targets(piece: str) -> tuple[list[str], bool]:
    """(three-part object names after ON, whether the grant is on ALL/FUTURE objects)."""
    on_match = re.search(r"\bON\b(.*?)\b(?:TO|FROM)\b", piece, re.S | re.I)
    if not on_match:
        return [], False
    text = on_match.group(1)
    wildcard = bool(re.search(r"\b(?:ALL|FUTURE)\b", text, re.I))
    names = [".".join(m.groups()) for m in THREE_PART_RE.finditer(text)]
    return names, wildcard


def check_scope(sql: str, key: str, scope: list[str] | set[str]) -> list[Violation]:
    allowed_reads = normalize_scope(list(scope)) if not isinstance(scope, set) else scope
    violations: list[Violation] = []

    for piece, _in_body in split_statements(sanitize(sql)):
        if RE_ALTER_SESSION.match(piece):
            continue

        if RE_GRANT_START.match(piece):
            names, wildcard = _grant_targets(piece)
            if wildcard:
                violations.append(Violation("scope-grant", "grants on ALL or FUTURE objects are not allowed in a ticket run", piece))
            elif not names:
                violations.append(Violation("scope-grant", "grant target could not be parsed", piece))
            for name in names:
                if not is_key_named(name, key):
                    violations.append(Violation("scope-grant", f"grant on {name}: the object must be named *{key_suffix(key)}", piece))
            continue

        if READ_ONLY_FIRST.match(piece):
            continue  # SHOW, DESC, EXPLAIN, LIST, USE, SET: metadata, no scope check

        for rule, name, is_schema in _write_targets(piece):
            if is_schema:
                violations.append(Violation("scope-schema", f"{rule} of schema {name} is not allowed in a ticket run", piece))
            elif not is_key_named(name, key):
                violations.append(
                    Violation("scope-write", f"{rule} target {name} must be named *{key_suffix(key)}, so it cannot touch a shared object", piece)
                )

        for match in PROD_REF_RE.finditer(piece):
            ref = f"{match.group(1)}.{match.group(2)}".upper().replace('"', "")
            if ref not in allowed_reads:
                violations.append(
                    Violation("scope-read", f"{ref} is not in this run's scope; add it with: cli.py run scope --key {key} --object RETAIL_DEMO_DB.{ref} (only if the changed code uses it)", piece)
                )
    return violations


def created_and_dropped(piece: str) -> tuple[list[str], list[str]]:
    """'TYPE NAME' strings for objects a statement creates and drops, for the cleanup list.

    Procedures and functions carry their argument types because DROP needs the signature."""
    created: list[str] = []
    dropped: list[str] = []
    for match in RE_CREATE.finditer(piece):
        kind = re.sub(r"\s+", " ", match.group(1).upper())
        if kind in ACCOUNT_LEVEL or kind in SCHEMA_KINDS:
            continue
        name = re.sub(r"\s+", "", match.group(2))
        if kind in ("PROCEDURE", "FUNCTION"):
            name += _signature(piece, match.end())
        created.append(f"{kind} {name}")
    if not re.match(r"^\s*ALTER\b", piece, re.I):
        for match in RE_DROP.finditer(piece):
            kind = re.sub(r"\s+", " ", match.group(1).upper())
            if kind in ACCOUNT_LEVEL or kind in SCHEMA_KINDS:
                continue
            name = re.sub(r"\s+", "", match.group(2))
            if kind in ("PROCEDURE", "FUNCTION"):
                name += _signature(piece, match.end())
            dropped.append(f"{kind} {name}")
    return created, dropped


def _signature(piece: str, start: int) -> str:
    """'(VARCHAR, NUMBER)' from 'name(a VARCHAR, b NUMBER(38,0))' or from a DROP's '(VARCHAR, NUMBER)'."""
    rest = piece[start:]
    open_at = rest.find("(")
    if open_at == -1 or rest[:open_at].strip():
        return "()"
    depth, i, args, current = 0, open_at, [], []
    while i < len(rest):
        ch = rest[i]
        if ch == "(":
            depth += 1
            if depth > 1:
                current.append(ch)
        elif ch == ")":
            depth -= 1
            if depth == 0:
                break
            current.append(ch)
        elif ch == "," and depth == 1:
            args.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    if "".join(current).strip():
        args.append("".join(current).strip())
    types = []
    for arg in args:
        tokens = arg.split()
        # CREATE has "name TYPE [DEFAULT ...]"; DROP has just "TYPE". Two or more tokens: the second is the type.
        if len(tokens) >= 2 and not re.match(r"^\w+\(", tokens[0]) and tokens[0].upper() not in ("NUMBER", "VARCHAR", "FLOAT", "VARIANT", "ARRAY", "OBJECT", "BOOLEAN", "DATE", "TIMESTAMP_NTZ", "TIMESTAMP_LTZ", "TIMESTAMP_TZ", "INT", "INTEGER", "STRING", "TEXT", "BINARY", "TIME", "DOUBLE", "DECIMAL"):
            types.append(tokens[1])
        else:
            types.append(tokens[0] if tokens else "")
    return "(" + ", ".join(t for t in types if t) + ")"


__all__ = ["NAME", "check_scope", "created_and_dropped", "is_key_named", "key_suffix", "key_token", "normalize_scope", "normalize_scope_entry"]
