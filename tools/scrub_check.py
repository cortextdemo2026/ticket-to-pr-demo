"""Fail if any tracked or untracked project file contains a term from the local scrub list.

The list lives in `.scrub-terms.local` (one term per line, case-insensitive, git-ignored) so the
list itself is never published. Extra terms can come from the SCRUB_TERMS environment variable
(comma separated). Matches are reported as file:line:term. The matching line is never printed.

    python tools/scrub_check.py            # exit 1 when anything is found
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMS_FILE = ".scrub-terms.local"
SKIP_DIRS = {".git", ".venv", "__pycache__", ".automation", "home", "node_modules"}
SKIP_FILES = {TERMS_FILE, ".env"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".gz", ".pyc", ".parquet"}


def load_terms(root: Path, env: dict[str, str] | None = None) -> list[str]:
    env = os.environ if env is None else env
    terms: list[str] = []
    path = root / TERMS_FILE
    if path.is_file():
        terms += [ln.strip() for ln in path.read_text(encoding="utf-8-sig").splitlines()]
    terms += [t.strip() for t in env.get("SCRUB_TERMS", "").split(",")]
    return sorted({t.lower() for t in terms if t and not t.startswith("#")})


def project_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if set(rel.parts[:-1]) & SKIP_DIRS or path.name in SKIP_FILES or path.suffix.lower() in BINARY_SUFFIXES:
            continue
        files.append(path)
    return files


def scan(root: Path, terms: list[str]) -> list[str]:
    hits: list[str] = []
    for path in project_files(root):
        rel = path.relative_to(root).as_posix()
        for term in terms:                                  # file and folder names count too
            if term in rel.lower():
                hits.append(f"{rel}: name contains '{term}'")
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            lowered = line.lower()
            for term in terms:
                if term in lowered:
                    hits.append(f"{rel}:{number}: contains '{term}'")
    return hits


def scan_git_history(root: Path, terms: list[str]) -> list[str]:
    """Commit messages and author fields are part of what gets published too."""
    if not (root / ".git").exists():
        return []
    try:
        log = subprocess.run(["git", "log", "--all", "--format=%an%n%ae%n%cn%n%ce%n%s%n%b"], cwd=root, capture_output=True, text=True, check=True).stdout.lower()
    except (OSError, subprocess.CalledProcessError):
        return []
    return [f"git history: contains '{term}'" for term in terms if term in log]


def main() -> int:
    terms = load_terms(ROOT)
    if not terms:
        print(f"no terms: create {TERMS_FILE} (one term per line) or set SCRUB_TERMS", file=sys.stderr)
        return 2
    hits = scan(ROOT, terms) + scan_git_history(ROOT, terms)
    for hit in hits:
        print(hit)
    print(f"scrub check: {'FAILED, ' + str(len(hits)) + ' hit(s)' if hits else 'clean'} ({len(terms)} terms)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
