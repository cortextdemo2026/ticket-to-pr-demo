"""Write the Cortex Code MCP configuration for the demo (read-only Jira and GitHub servers).

    python tools/make_mcp_config.py

Creates $SNOWFLAKE_HOME/cortex/mcp.json, which is the demo folder and not the one every other project uses.
Servers are named demo-jira and demo-github on purpose: nothing else on this computer uses those names.

  demo-jira    mcp-atlassian from the demo virtual environment (<demo home>/venvs/mcp-atlassian), started --read-only
  demo-github  the hosted GitHub MCP server with the read-only header

Tokens are copied from .env into the file (it lives outside the project and outside git). Nothing is printed.
Writes happen only through automation/cli.py, never through these servers.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_connection import ROOT, _filled, read_env  # noqa: E402

JIRA_EXE = Path("venvs") / "mcp-atlassian" / "Scripts" / "mcp-atlassian.exe"


def render(env: dict[str, str], home: Path, project_keys: list[str]) -> dict:
    missing = [n for n in ("DEMO_JIRA_URL", "DEMO_JIRA_EMAIL", "DEMO_JIRA_API_TOKEN", "DEMO_GITHUB_TOKEN") if not _filled(env, n)]
    if missing:
        raise SystemExit(f"fill these in .env first: {', '.join(missing)}")
    exe = home.parent / JIRA_EXE
    return {
        "mcpServers": {
            "demo-jira": {
                "command": str(exe),
                "args": ["--read-only", "--jira-projects-filter", ",".join(project_keys)],
                "env": {
                    "JIRA_URL": env["DEMO_JIRA_URL"],
                    "JIRA_USERNAME": env["DEMO_JIRA_EMAIL"],
                    "JIRA_API_TOKEN": env["DEMO_JIRA_API_TOKEN"],
                },
            },
            "demo-github": {
                "url": "https://api.githubcopilot.com/mcp/",
                "headers": {
                    "Authorization": f"Bearer {env['DEMO_GITHUB_TOKEN']}",
                    "X-MCP-Readonly": "true",
                },
            },
        }
    }


def main() -> int:
    home_text = os.environ.get("SNOWFLAKE_HOME", "")
    if not home_text:
        print("SNOWFLAKE_HOME is not set: run .\\start-demo-shell.ps1 first", file=sys.stderr)
        return 2
    home = Path(home_text)
    config = json.loads((ROOT / "automation" / "config" / "automation.json").read_text(encoding="utf-8"))
    data = render(read_env(ROOT / ".env"), home, config["jira"]["project_keys"])
    target = home / "cortex" / "mcp.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2), encoding="utf-8", newline="\n")
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    print(f"wrote {target} (servers: {', '.join(data['mcpServers'])})")
    if not (home.parent / JIRA_EXE).exists():
        print(f"note: {home.parent / JIRA_EXE} does not exist yet; create it:\n  python -m venv {home.parent / 'venvs' / 'mcp-atlassian'}\n  {home.parent / 'venvs' / 'mcp-atlassian' / 'Scripts' / 'pip.exe'} install mcp-atlassian")
    return 0


if __name__ == "__main__":
    sys.exit(main())
