"""Scripted checks for the mechanical items of docs/standards.md.

These run before commit and again in the reviewer, so the model only has to judge the
non-mechanical items (is a new table needed, is the logic right, is the scope right).
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from . import policy

SQL_SUFFIXES = (".sql", ".snowql", ".snowsql")

SECRET_PATTERNS = [
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}\b")),
    ("password-assignment", re.compile(r"""(?i)\b(?:password|passwd|pwd)\b\s*[:=]\s*['"]?(?!\s|['"]|<|\$|\{|\*)[^\s'"]{4,}""")),
    ("token-assignment", re.compile(r"""(?i)\b(?:api[_-]?key|secret|token|access[_-]?key)\b\s*[:=]\s*['"][A-Za-z0-9_\-/+=]{16,}['"]""")),
    ("connection-string-credentials", re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]{3,}@")),
]


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    detail: str
    severity: str = "block"  # block | review
    # Identity used to tell a pre-existing finding from a new one (line numbers shift, so they are not part of it).
    key: str = field(default="", compare=False)

    def identity(self) -> tuple[str, str]:
        return (self.rule, self.key or self.detail)

    def __str__(self) -> str:
        return f"[{self.rule}{'' if self.severity == 'block' else ':review'}] {self.path}: {self.detail}"


def _norm(path: str) -> str:
    return path.replace("\\", "/")


def is_sql_file(path: str) -> bool:
    return _norm(path).lower().endswith(SQL_SUFFIXES)


def is_pipeline_file(path: str) -> bool:
    """Deployed pipeline code: ETL/<pipeline>/NN_name.sql or Update_Scripts/<KEY>_name.sql."""
    return bool(re.match(r"^(?:ETL|Update_Scripts)/", _norm(path), re.I)) and is_sql_file(path)


def _strip_comments(text: str) -> str:
    return re.sub(r"--[^\n]*", "", text)


def check_no_test_objects(path: str, text: str) -> list[Finding]:
    """Standard 2: test copies (<NAME>_VALIDATION_<KEY>) live only in SANDBOX and never in committed pipeline code."""
    if not is_pipeline_file(path):
        return []
    findings = []
    for match in re.finditer(r"\b[A-Z0-9_]+_VALIDATION_[A-Z0-9_]+\b", _strip_comments(text), re.I):
        findings.append(Finding("test-object", path, f"pipeline code references the test object {match.group(0)}", key=match.group(0).upper()))
    return findings


def check_sandbox_writes(path: str, text: str) -> list[Finding]:
    """Standard 2: committed pipeline code must not create or write into the SANDBOX schema."""
    if not is_pipeline_file(path):
        return []
    if policy.WRITE_RE.search(_strip_comments(text)):
        return [Finding("sandbox-reference", path, f"pipeline code references the {', '.join(policy.WRITE_SCHEMAS)} schema, which is only for validation copies")]
    return []


def check_create_or_replace_table(path: str, text: str) -> list[Finding]:
    """Standard 3: CREATE OR REPLACE TABLE on a pipeline table destroys its data and its grants."""
    if not is_pipeline_file(path):
        return []
    findings: list[Finding] = []
    pattern = re.compile(
        r"CREATE\s+OR\s+REPLACE\s+(?!TEMP|TEMPORARY|TRANSIENT\s+TEMP)(?:TRANSIENT\s+)?TABLE\s+([A-Za-z0-9_\".$]+)", re.I
    )
    for match in pattern.finditer(_strip_comments(text)):
        findings.append(
            Finding("replace-table", path, f"CREATE OR REPLACE TABLE {match.group(1)} drops the data; use CREATE TABLE IF NOT EXISTS or ALTER TABLE", key=match.group(1).upper())
        )
    return findings


def check_table_comments(path: str, text: str) -> list[Finding]:
    """Standard 4: every new permanent table says what it is for (COMMENT = '...')."""
    if not is_pipeline_file(path):
        return []
    findings: list[Finding] = []
    cleaned = _strip_comments(text)
    for match in re.finditer(
        r"CREATE\s+(?:OR\s+REPLACE\s+)?(?!TEMP|TEMPORARY|VOLATILE)(?:TRANSIENT\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_\".$]+)\s*\(",
        cleaned,
        re.I,
    ):
        depth, i = 1, match.end()
        while i < len(cleaned) and depth:
            depth += {"(": 1, ")": -1}.get(cleaned[i], 0)
            i += 1
        tail = cleaned[i : cleaned.find(";", i) if cleaned.find(";", i) != -1 else len(cleaned)]
        if not re.search(r"\bCOMMENT\s*=", tail, re.I):
            findings.append(Finding("table-comment", path, f"table {match.group(1)} has no COMMENT = '...'", key=match.group(1).upper()))
    return findings


def check_secrets(path: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for name, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                digest = hashlib.sha1(line.strip().encode("utf-8", "ignore")).hexdigest()[:12]
                findings.append(Finding("secret", path, f"line {lineno}: possible {name}", key=f"{name}:{digest}"))
    return findings


def _check_file_all(path: str, text: str) -> list[Finding]:
    findings = check_secrets(path, text)
    if is_sql_file(path):
        findings += check_no_test_objects(path, text)
        findings += check_sandbox_writes(path, text)
        findings += check_create_or_replace_table(path, text)
        findings += check_table_comments(path, text)
    return findings


def check_file(path: str, text: str, base_text: str | None = None) -> list[Finding]:
    """All mechanical checks for one file.

    base_text is the file as it is on the base branch. When given, only findings that are NEW compared
    with the base are returned, so a PR is not failed for problems that were already there.
    """
    findings = _check_file_all(path, text)
    if base_text is None:
        return findings
    remaining = Counter(f.identity() for f in _check_file_all(path, base_text))
    fresh: list[Finding] = []
    for finding in findings:
        if remaining[finding.identity()] > 0:
            remaining[finding.identity()] -= 1
        else:
            fresh.append(finding)
    return fresh


VALIDATION_HEADINGS = (
    "## Problem statement",
    "## Goal",
    "## Validation details",
    "### 1) Validation analysis",
    "### 2) Sample query",
    "### 3) Status",
    "### 4) Conclusion",
    "## Final summary",
)
ROOT_CAUSE_HEADINGS = (
    "## Problem Details",
    "## ROOT_CAUSE Details",
    "## Debugging Details",
    "## Conclusion",
)
VALIDATION_HEADER_FIELDS = ("Title:", "Date:", "User:")
STATUS_RE = re.compile(r"^Status:\s*(PASSED|FAILED|NOT RUN)\s*$", re.MULTILINE)
PROD_SAFETY_PHRASE = "No PROD writes performed"
REVIEW_DOC_EXTRA_ROWS = 30


def ticket_doc_name(key: str, name: str) -> str:
    """Ticket documents carry the ticket key: docs/tickets/<KEY>/<KEY>_VALIDATION.md."""
    return f"{key}_{name}"


def check_ticket_docs(repo_root: Path, key: str, *, is_bug: bool, docs_root: str = "docs/tickets",
                      required: Iterable[str] = ("VALIDATION.md", "KNOWLEDGE.md"),
                      required_bug: Iterable[str] = ("ROOT_CAUSE.md",), max_table_rows: int = 30,
                      require_review: bool = False) -> list[Finding]:
    base = repo_root / docs_root / key
    findings: list[Finding] = []
    names = list(required) + (list(required_bug) if is_bug else []) + (["CODE_REVIEW.md"] if require_review else [])
    for name in names:
        file_name = ticket_doc_name(key, name)
        path = base / file_name
        rel = f"{docs_root}/{key}/{file_name}"
        if not path.is_file():
            findings.append(Finding("docs-missing", rel, "required document is missing"))
        elif len(path.read_text(encoding="utf-8").strip()) < 40:
            findings.append(Finding("docs-empty", rel, "document is empty or a stub"))
    validation = base / ticket_doc_name(key, "VALIDATION.md")
    if validation.is_file():
        text = validation.read_text(encoding="utf-8")
        rel = f"{docs_root}/{key}/{validation.name}"
        for heading in VALIDATION_HEADINGS:
            if heading not in text:
                findings.append(Finding("docs-heading", rel, f"missing section '{heading}'"))
        head = text.split("## ", 1)[0]
        for field_name in VALIDATION_HEADER_FIELDS:
            if not re.search(rf"^{re.escape(field_name)}[ \t]*\S", head, re.MULTILINE):
                findings.append(Finding("docs-header", rel, f"the first lines must give a value for '{field_name}'"))
        if not STATUS_RE.search(text):
            findings.append(Finding("docs-status", rel, "need a line 'Status: PASSED', 'Status: FAILED' or 'Status: NOT RUN' under '### 3) Status'"))
        if PROD_SAFETY_PHRASE not in text:
            findings.append(Finding("docs-prod-statement", rel, f"missing the statement '{PROD_SAFETY_PHRASE}'"))
    root_cause = base / ticket_doc_name(key, "ROOT_CAUSE.md")
    if is_bug and root_cause.is_file():
        text = root_cause.read_text(encoding="utf-8")
        rel = f"{docs_root}/{key}/{root_cause.name}"
        for heading in ROOT_CAUSE_HEADINGS:
            if heading not in text:
                findings.append(Finding("docs-heading", rel, f"missing section '{heading}'"))
        head = text.split("## ", 1)[0]
        for field_name in VALIDATION_HEADER_FIELDS:
            if not re.search(rf"^{re.escape(field_name)}[ \t]*\S", head, re.MULTILINE):
                findings.append(Finding("docs-header", rel, f"the first lines must give a value for '{field_name}'"))
    if base.is_dir():
        for md in base.glob("*.md"):
            rows = sum(1 for ln in md.read_text(encoding="utf-8").splitlines() if ln.lstrip().startswith("|"))
            # CODE_REVIEW.md is a checklist, so its tables are long by design.
            limit = max_table_rows + REVIEW_DOC_EXTRA_ROWS if md.name.endswith("_CODE_REVIEW.md") else max_table_rows
            if rows > limit:
                findings.append(
                    Finding("docs-raw-data", f"{docs_root}/{key}/{md.name}", f"{rows} table rows; use counts and aggregates, not raw rows (limit {limit})")
                )
    return findings
