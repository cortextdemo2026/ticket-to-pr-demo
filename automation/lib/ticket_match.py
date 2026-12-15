"""S1: ticket intake helpers (dedupe matcher, claim state, branch naming).

Real branch names are never uniform (DEMO-12_x, Correcting_..._DEMO_15, hotfix_DEMO-21-...,
user/DEMO-30/..., a bare DEMO-40, feature/ and bugfix/ prefixes, hyphen or underscore between
project and number). So the key is matched anywhere in the text, case-insensitively, with
'-' and '_' treated as the same, and with a boundary so DEMO-12 never matches DEMO-123.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Sequence

KEY_RE = re.compile(r"^([A-Za-z][A-Za-z0-9]*)[-_](\d+)$")

# Markers the automation writes in JIRA comments. Format: [agent-run:<run_id>:<state>]
CLAIM_MARKER_RE = re.compile(r"\[agent-run:([A-Za-z0-9._-]+):(claimed|done|stopped)\]")


def parse_key(key: str) -> tuple[str, int]:
    match = KEY_RE.match(key.strip())
    if not match:
        raise ValueError(f"not a JIRA key: {key!r}")
    return match.group(1).upper(), int(match.group(2))


def canonical_key(key: str) -> str:
    project, number = parse_key(key)
    return f"{project}-{number}"


def key_pattern(key: str) -> re.Pattern[str]:
    project, number = parse_key(key)
    return re.compile(
        rf"(?<![A-Za-z0-9]){re.escape(project)}[-_]{number}(?![0-9])", re.IGNORECASE
    )


def mentions_key(key: str, text: str) -> bool:
    return bool(key_pattern(key).search(text or ""))


PR_LINK_RE = re.compile(r"https?://[^\s)>\]]+/(?:pull/\d+|pull-requests/\d+)", re.IGNORECASE)


@dataclass(frozen=True)
class Reason:
    source: str  # branch | pr | commit | docs | jira
    text: str


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def claim_state(
    comments: Sequence[dict],
    now: datetime | None = None,
    expiry_hours: float = 4,
) -> tuple[str, str | None]:
    """Return (state, run_id) from JIRA comments.

    comments: [{"created": ISO8601, "body": str}], any order.
    state: none | claimed | stale_claim | done | stopped_waiting | stopped_answered
    - claimed         an agent run claimed the ticket and has not expired
    - stale_claim     claimed more than expiry_hours ago with no done/stopped marker (run crashed)
    - done            a run finished and opened a PR
    - stopped_waiting a run stopped at a gate and no human has commented since
    - stopped_answered a human commented after the stop, so the ticket may be retried
    """
    now = now or datetime.now(timezone.utc)
    def _when(c):
        # An activity comment is edited in place, so its last update is what shows the run is alive.
        return _parse_time(c.get("updated") or c["created"])

    ordered = sorted(comments, key=_when)
    last_marker = None
    last_marker_index = -1
    for index, comment in enumerate(ordered):
        match = CLAIM_MARKER_RE.search(comment.get("body", ""))
        if match:
            last_marker = (match.group(1), match.group(2), _when(comment))
            last_marker_index = index
    if last_marker is None:
        return "none", None
    run_id, state, created = last_marker
    if state == "done":
        return "done", run_id
    if state == "claimed":
        if now - created > timedelta(hours=expiry_hours):
            return "stale_claim", run_id
        return "claimed", run_id
    later_human = any(
        not CLAIM_MARKER_RE.search(c.get("body", "")) for c in ordered[last_marker_index + 1 :]
    )
    return ("stopped_answered" if later_human else "stopped_waiting"), run_id


def handled_reasons(
    key: str,
    *,
    branches: Iterable[str] = (),
    prs: Iterable[str] = (),
    commits: Iterable[str] = (),
    doc_dirs: Iterable[str] = (),
    jira_comments: Sequence[dict] = (),
    description: str = "",
    now: datetime | None = None,
    expiry_hours: float = 4,
) -> list[Reason]:
    """Reasons to skip this ticket. Empty list means it is safe to work on."""
    reasons: list[Reason] = []
    pattern = key_pattern(key)
    # A pull request linked on the ticket means a person already delivered it, even when the
    # branch and commits carry a different key (DEMO-2938 delivered as SHOP-2938).
    for text in [description, *(c.get("body", "") for c in jira_comments)]:
        for link in PR_LINK_RE.findall(text or ""):
            reasons.append(Reason("jira-pr-link", link))
    for name in branches:
        if pattern.search(name):
            reasons.append(Reason("branch", name))
    for text in prs:
        if pattern.search(text):
            reasons.append(Reason("pr", text))
    for subject in commits:
        if pattern.search(subject):
            reasons.append(Reason("commit", subject))
    for name in doc_dirs:
        if pattern.search(name):
            reasons.append(Reason("docs", name))
    state, run_id = claim_state(jira_comments, now=now, expiry_hours=expiry_hours)
    if state in ("claimed", "done", "stopped_waiting"):
        reasons.append(Reason("jira", f"agent run {run_id} state={state}"))
    return reasons


def possible_duplicates(
    key: str,
    other_projects: Iterable[str],
    *,
    branches: Iterable[str] = (),
    prs: Iterable[str] = (),
    commits: Iterable[str] = (),
    doc_dirs: Iterable[str] = (),
) -> list[Reason]:
    """Same number under another allowed project key (SHOP-2938 for DEMO-2938).

    Might be a different ticket, so this is not a skip reason. The caller stops and asks.
    """
    project, number = parse_key(key)
    patterns = [
        key_pattern(f"{other}-{number}") for other in other_projects if other.upper() != project
    ]
    found: list[Reason] = []
    for source, texts in (("branch", branches), ("pr", prs), ("commit", commits), ("docs", doc_dirs)):
        for text in texts:
            if any(p.search(text) for p in patterns):
                found.append(Reason(source, text))
    return found


def slugify(title: str, max_length: int = 40) -> str:
    words = re.findall(r"[a-z0-9]+", title.lower())
    slug = ""
    for word in words:
        candidate = f"{slug}-{word}" if slug else word
        if len(candidate) > max_length:
            break
        slug = candidate
    return slug or "change"


def branch_name(prefix: str, key: str, title: str, max_length: int = 40) -> str:
    return f"{prefix}/{canonical_key(key)}-{slugify(title, max_length)}"
