"""Jira Cloud access for the ticket automation: read, comment, label. Nothing else.

Why a script and not only an MCP server: the agent that runs the workflow must not be able to
change a ticket's status, however it is prompted. This client has no transition call at all, and
a test asserts that. Every write is a dry run unless the caller passes apply=True.

Auth (Atlassian Cloud): account email plus an API token, sent as HTTP Basic. They are read from the
environment (DEMO_JIRA_EMAIL, DEMO_JIRA_API_TOKEN, DEMO_JIRA_URL), never written to a file, a log or a
comment; comments containing the token are refused.

The v2 REST API is used because it takes plain text and wiki markup for comments and descriptions,
which is what the activity comment is written in.
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

URL_ENV, EMAIL_ENV, TOKEN_ENV = "DEMO_JIRA_URL", "DEMO_JIRA_EMAIL", "DEMO_JIRA_API_TOKEN"
ACTIVITY_MARKER = "[agent-activity:{run_id}]"
MAX_COMMENT_TABLE_ROWS = 30


class JiraError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def credentials_from_env(env: dict | None = None) -> tuple[str, str, str]:
    """(site url, email, token). Raises with a pointer to .env.example when any is missing."""
    env = os.environ if env is None else env
    url, email, token = ((env.get(n) or "").strip() for n in (URL_ENV, EMAIL_ENV, TOKEN_ENV))
    missing = [n for n, v in ((URL_ENV, url), (EMAIL_ENV, email), (TOKEN_ENV, token)) if not v]
    if missing:
        raise JiraError(f"missing {', '.join(missing)}: fill .env (see .env.example) and start the demo shell")
    return url.rstrip("/"), email, token


def connect(base_url: str = "", env: dict | None = None, transport_factory=None) -> "Jira":
    """Return a client for the configured site. The base_url argument overrides DEMO_JIRA_URL."""
    url, email, token = credentials_from_env(env)
    client = Jira(base_url or url, email, token, transport=transport_factory(email, token) if transport_factory else None)
    client.whoami()
    return client


def check_comment_body(body: str, token: str = "") -> None:
    """Refuse a comment that leaks the token or looks like a raw data dump."""
    if not body.strip():
        raise JiraError("refusing to post an empty comment")
    if token and token in body:
        raise JiraError("refusing to post: the comment contains the Jira token")
    rows = sum(1 for line in body.splitlines() if line.lstrip().startswith("|"))
    if rows > MAX_COMMENT_TABLE_ROWS:
        raise JiraError(f"refusing to post: {rows} table rows looks like raw data (limit {MAX_COMMENT_TABLE_ROWS})")


@dataclass
class Comment:
    id: str
    author: str  # Atlassian account id
    created: str
    updated: str
    body: str


@dataclass
class Issue:
    key: str
    summary: str
    status: str
    issue_type: str
    assignee: str  # Atlassian account id, empty when unassigned
    labels: list[str]
    description: str
    comments: list[Comment]

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "summary": self.summary,
            "status": self.status,
            "type": self.issue_type,
            "assignee": self.assignee,
            "labels": self.labels,
            "description": self.description,
            "comments": [c.__dict__ for c in self.comments],
        }


Transport = Callable[[str, str, dict | None], tuple[int, str]]


def _urllib_transport(email: str, token: str) -> Transport:
    basic = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")

    def send(method: str, url: str, payload: dict | None) -> tuple[int, str]:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Basic {basic}")
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", errors="replace")

    return send


def _text(value) -> str:
    """Descriptions and comments are plain strings in the v2 API; tolerate Atlassian document format."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts: list[str] = []

        def walk(node):
            if isinstance(node, dict):
                if node.get("type") == "text":
                    parts.append(node.get("text", ""))
                for child in node.get("content", []) or []:
                    walk(child)
                if node.get("type") in ("paragraph", "heading", "listItem"):
                    parts.append("\n")

        walk(value)
        return "".join(parts).strip()
    return ""


class Jira:
    def __init__(self, base_url: str, email: str = "", token: str = "", transport: Transport | None = None):
        self.base = base_url.rstrip("/") + "/rest/api/2"
        self.email = email
        self.token = token
        self._send = transport or _urllib_transport(email, token)

    # ---- plumbing -------------------------------------------------------------------
    def _call(self, method: str, path: str, payload: dict | None = None, ok=(200, 201, 204)):
        status, text = self._send(method, f"{self.base}{path}", payload)
        if status not in ok:
            hint = {
                401: " (email or API token wrong, or the token was revoked)",
                403: " (the account lacks permission)",
                404: " (not found, or no permission)",
            }.get(status, "")
            raise JiraError(f"Jira {method} {path.split('?')[0]} returned HTTP {status}{hint}", status)
        return json.loads(text) if text.strip() else {}

    # ---- reads ----------------------------------------------------------------------
    def whoami(self) -> dict:
        data = self._call("GET", "/myself")
        return {"account_id": data.get("accountId"), "display_name": data.get("displayName"), "active": data.get("active")}

    def get_issue(self, key: str) -> Issue:
        fields = "summary,status,issuetype,assignee,labels,description,comment"
        data = self._call("GET", f"/issue/{urllib.parse.quote(key)}?fields={fields}")
        f = data["fields"]
        comments = [
            Comment(
                id=str(c["id"]),
                author=(c.get("author") or {}).get("accountId", ""),
                created=c.get("created", ""),
                updated=c.get("updated", c.get("created", "")),
                body=_text(c.get("body", "")),
            )
            for c in (f.get("comment") or {}).get("comments", [])
        ]
        return Issue(
            key=data["key"],
            summary=f.get("summary", ""),
            status=(f.get("status") or {}).get("name", ""),
            issue_type=(f.get("issuetype") or {}).get("name", ""),
            assignee=(f.get("assignee") or {}).get("accountId", ""),
            labels=list(f.get("labels") or []),
            description=_text(f.get("description") or ""),
            comments=comments,
        )

    def search(self, jql: str, limit: int = 50) -> list[dict]:
        query = urllib.parse.urlencode({"jql": jql, "maxResults": limit, "fields": "summary,status,labels,assignee,issuetype"})
        data = self._call("GET", f"/search/jql?{query}")
        return [
            {
                "key": i["key"],
                "summary": i["fields"].get("summary", ""),
                "status": (i["fields"].get("status") or {}).get("name", ""),
                "labels": i["fields"].get("labels") or [],
                "assignee": (i["fields"].get("assignee") or {}).get("accountId", ""),
                "type": (i["fields"].get("issuetype") or {}).get("name", ""),
            }
            for i in data.get("issues", [])
        ]

    # ---- writes: comment and label only, dry run unless apply=True -------------------
    def add_comment(self, key: str, body: str, apply: bool = False) -> dict:
        check_comment_body(body, self.token)
        if not apply:
            return {"dry_run": True, "action": "add_comment", "key": key, "chars": len(body)}
        data = self._call("POST", f"/issue/{urllib.parse.quote(key)}/comment", {"body": body})
        return {"dry_run": False, "action": "add_comment", "key": key, "id": str(data.get("id"))}

    def update_comment(self, key: str, comment_id: str, body: str, apply: bool = False) -> dict:
        check_comment_body(body, self.token)
        if not apply:
            return {"dry_run": True, "action": "update_comment", "key": key, "id": comment_id, "chars": len(body)}
        self._call("PUT", f"/issue/{urllib.parse.quote(key)}/comment/{comment_id}", {"body": body})
        return {"dry_run": False, "action": "update_comment", "key": key, "id": comment_id}

    def upsert_activity(self, key: str, run_id: str, body: str, me: str, apply: bool = False) -> dict:
        """One activity comment per run, edited in place as steps complete (no comment spam).

        me is the account id of the automation's own Jira account."""
        marker = ACTIVITY_MARKER.format(run_id=run_id)
        if marker not in body:
            body = f"{marker}\n{body}"
        existing = next(
            (c for c in self.get_issue(key).comments if marker in c.body and c.author == me),
            None,
        )
        if existing:
            return self.update_comment(key, existing.id, body, apply)
        return self.add_comment(key, body, apply)

    def set_labels(self, key: str, add: list[str] = (), remove: list[str] = (), apply: bool = False) -> dict:
        changes = [{"add": label} for label in add] + [{"remove": label} for label in remove]
        for label in [*add, *remove]:
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", label):
                raise JiraError(f"invalid label {label!r}")
        if not apply:
            return {"dry_run": True, "action": "set_labels", "key": key, "add": list(add), "remove": list(remove)}
        self._call("PUT", f"/issue/{urllib.parse.quote(key)}", {"update": {"labels": changes}})
        return {"dry_run": False, "action": "set_labels", "key": key, "add": list(add), "remove": list(remove)}


def build_default_jql(jira_cfg: dict, include_label: bool = True) -> str:
    projects = ", ".join(jira_cfg["project_keys"])
    jql = f'project in ({projects}) AND assignee = currentUser() AND status = "{jira_cfg["ready_status"]}"'
    if include_label and jira_cfg.get("eligible_label"):
        jql += f' AND labels = "{jira_cfg["eligible_label"]}"'
    return jql + " ORDER BY created ASC"
