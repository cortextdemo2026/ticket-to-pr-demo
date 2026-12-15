"""Create the demo stories in your Jira Cloud project from docs/demo/jira_stories.md.

    python tools/create_jira_stories.py                 dry run: shows what would be created
    python tools/create_jira_stories.py --apply         creates the stories (labels: agent-eligible, assigned to you)
    python tools/create_jira_stories.py --show DEMO-1   prints the Jira text for one story

You run this by hand, once, before the demo. The ticket automation itself never creates tickets.
It needs the project (key DEMO) to exist already and DEMO_JIRA_URL, DEMO_JIRA_EMAIL, DEMO_JIRA_API_TOKEN in .env.
Stories that already exist (same summary) are skipped, so running it twice is safe.
It does not change any status: you move a story to In Progress yourself when you want the automation to pick it up.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "automation"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

STORIES_FILE = ROOT / "docs" / "demo" / "jira_stories.md"
HEADER_RE = re.compile(r"^## (?P<key>[A-Z]+-\d+) \((?P<type>[^)]+)\): (?P<summary>.+)$")
LABELS = ["agent-eligible"]


# ---- Markdown to Jira wiki markup ---------------------------------------------------------

def _escape_plain(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("[", "\\[").replace("]", "\\]")


def _escape_code(text: str) -> str:
    for ch in ("\\", "{", "}", "[", "]", "*", "_", "|"):
        text = text.replace(ch, "\\" + ch)
    return text


def inline(text: str) -> str:
    """`code` -> {{code}}, **bold** -> *bold*, *italic* -> _italic_; everything else is escaped."""
    out: list[str] = []
    pos = 0
    pattern = re.compile(r"`([^`]+)`|\*\*([^*]+)\*\*|(?<![\w*])\*([^*\n]+)\*(?![\w*])")
    for match in pattern.finditer(text):
        out.append(_escape_plain(text[pos:match.start()]))
        if match.group(1) is not None:
            out.append("{{" + _escape_code(match.group(1)) + "}}")
        elif match.group(2) is not None:
            out.append("*" + inline(match.group(2)) + "*")
        else:
            out.append("_" + inline(match.group(3)) + "_")
        pos = match.end()
    out.append(_escape_plain(text[pos:]))
    return "".join(out)


def _split_row(line: str) -> list[str]:
    cells = re.split(r"(?<!\\)\|", line.strip())
    return [c.strip() for c in cells[1:-1]]


def to_wiki(markdown: str) -> str:
    lines = markdown.strip("\n").splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            out.append("")
            i += 1
            continue
        if line.lstrip().startswith("|"):  # a table: header row, separator row, body rows
            header = _split_row(line)
            out.append("||" + "||".join(inline(c) for c in header) + "||")
            i += 1
            if i < len(lines) and re.fullmatch(r"\s*\|[\s:|-]+\|\s*", lines[i]):
                i += 1
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                out.append("|" + "|".join(inline(c) or " " for c in _split_row(lines[i])) + "|")
                i += 1
            continue
        bold_only = re.fullmatch(r"\*\*(.+?)\*\*", line.strip())
        if bold_only:
            out.append("h3. " + inline(bold_only.group(1)))
        elif re.match(r"^\d+\.\s", line):
            out.append("# " + inline(re.sub(r"^\d+\.\s+", "", line)))
        elif re.match(r"^\s*-\s", line):
            out.append("* " + inline(re.sub(r"^\s*-\s+", "", line)))
        else:
            out.append(inline(line))
        i += 1
    return "\n".join(out).strip() + "\n"


# ---- Reading the stories file -------------------------------------------------------------

def parse_stories(text: str) -> list[dict]:
    stories: list[dict] = []
    current: dict | None = None
    for line in text.splitlines():
        header = HEADER_RE.match(line)
        if header:
            current = {"key": header["key"], "type": header["type"].split(",")[0].strip(), "summary": header["summary"].strip(), "body": []}
            stories.append(current)
            continue
        if line.startswith("## ") or line.strip() == "---":
            current = None  # a section that is not a story (the optional list, separators)
            continue
        if current is not None:
            current["body"].append(line)
    for story in stories:
        story["markdown"] = "\n".join(story["body"]).strip()
        story["wiki"] = to_wiki(story["markdown"])
        del story["body"]
    return stories


# ---- Creating them -------------------------------------------------------------------------

def project_issue_types(jira, project: str) -> list[str]:
    data = jira._call("GET", f"/project/{project}")
    return [t["name"] for t in data.get("issueTypes", [])]


def choose_type(wanted: str, available: list[str]) -> str:
    lowered = {a.lower(): a for a in available}
    if wanted.lower() in lowered:
        return lowered[wanted.lower()]
    for fallback in ("Task", "Story"):
        if fallback.lower() in lowered:
            return lowered[fallback.lower()]
    raise SystemExit(f"the project has no suitable issue type (found: {', '.join(available) or 'none'})")


def existing_summaries(jira, project: str) -> set[str]:
    return {i["summary"] for i in jira.search(f'project = "{project}" ORDER BY created ASC', limit=100)}


def create(jira, project: str, story: dict, issue_type: str, account_id: str) -> str:
    fields = {
        "project": {"key": project},
        "issuetype": {"name": issue_type},
        "summary": story["summary"],
        "description": story["wiki"],
        "labels": LABELS,
    }
    try:
        result = jira._call("POST", "/issue", {"fields": {**fields, "assignee": {"accountId": account_id}}})
    except Exception:  # noqa: BLE001 - some screens have no assignee field; create unassigned and say so
        result = jira._call("POST", "/issue", {"fields": fields})
        print("  note: could not assign it to you; assign it by hand")
    return result["key"]


def main(argv: list[str] | None = None) -> int:
    from lib import jira_client
    from make_connection import read_env

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="create the stories (default is a dry run)")
    parser.add_argument("--show", metavar="KEY", help="print the Jira text of one story and stop")
    parser.add_argument("--file", default=str(STORIES_FILE))
    args = parser.parse_args(argv)

    stories = parse_stories(Path(args.file).read_text(encoding="utf-8"))
    if args.show:
        for story in stories:
            if story["key"] == args.show:
                print(story["wiki"])
                return 0
        print(f"no story {args.show} in {args.file}", file=sys.stderr)
        return 2

    env = {**read_env(ROOT / ".env"), **{k: v for k, v in os.environ.items() if k.startswith("DEMO_")}}
    project = env.get("DEMO_JIRA_PROJECT", "DEMO") or "DEMO"
    try:
        jira = jira_client.connect(env=env)
        me = jira.whoami()["account_id"]
        types = project_issue_types(jira, project)
        have = existing_summaries(jira, project)
    except jira_client.JiraError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(f"project {project}: issue types {', '.join(types)}")
    created = 0
    for story in stories:
        issue_type = choose_type(story["type"], types)
        if story["summary"] in have:
            print(f"skip   {story['key']}: '{story['summary']}' already exists")
            continue
        note = "" if issue_type.lower() == story["type"].lower() else f" (the project has no '{story['type']}' type; using '{issue_type}')"
        if not args.apply:
            print(f"would create [{issue_type}] {story['summary']}{note}  ({len(story['wiki'])} characters)")
            continue
        key = create(jira, project, story, issue_type, me)
        created += 1
        flag = "" if key == story["key"] else f"   WARNING: the story text says {story['key']}; fix the references or recreate the project"
        print(f"created {key}: {story['summary']}{note}{flag}")
    if not args.apply:
        print("dry run only: add --apply to create them")
    else:
        print(f"{created} created. Move a story to In Progress when you want the automation to pick it up.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
