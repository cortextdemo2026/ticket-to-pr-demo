"""Write the Snowflake connection profile for the demo from the .env file.

    python tools/make_connection.py

Creates $SNOWFLAKE_HOME/connections.toml (the demo shell points SNOWFLAKE_HOME at C:\\demo\\home\\.snowflake)
with two profiles:
  demo        role DEMO_AGENT_ROLE: what the ticket automation and Cortex Code use for the ticket flow
  demo-admin  role DEMO_ADMIN: for running the setup scripts and building the agent, never used by the automation

Login: key pair when DEMO_SNOWFLAKE_PRIVATE_KEY_FILE is set (recommended, see tools/make_keypair.py),
otherwise user and password (new accounts may demand multi-factor authentication for that).
The file sits outside the project and outside git. No secret is printed.
Refuses to run when SNOWFLAKE_HOME is not set, so it can never overwrite another profile file by accident.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PROFILES = (
    ("demo", "DEMO_AGENT_ROLE", "DEMO_AGENT_WH"),
    ("demo-admin", "DEMO_ADMIN", "DEMO_AGENT_WH"),
)


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                name, _, value = line.partition("=")
                values[name.strip()] = value.strip()
    return values


def toml_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _filled(env: dict[str, str], name: str) -> bool:
    return bool(env.get(name)) and not env[name].startswith("<")


def render(env: dict[str, str]) -> str:
    use_key = _filled(env, "DEMO_SNOWFLAKE_PRIVATE_KEY_FILE")
    needed = ["DEMO_SNOWFLAKE_ACCOUNT", "DEMO_SNOWFLAKE_USER"] + ([] if use_key else ["DEMO_SNOWFLAKE_PASSWORD"])
    missing = [n for n in needed if not _filled(env, n)]
    if missing:
        raise SystemExit(f"fill these in .env first: {', '.join(missing)}")
    blocks = []
    for name, role, warehouse in PROFILES:
        # The ticket automation logs in as its own key-only user when one is configured; the admin profile is you.
        user = env["DEMO_SNOWFLAKE_USER"]
        if name == "demo" and _filled(env, "DEMO_SNOWFLAKE_AUTOMATION_USER"):
            user = env["DEMO_SNOWFLAKE_AUTOMATION_USER"]
        lines = [
            f"[{name}]",
            f"account = {toml_string(env['DEMO_SNOWFLAKE_ACCOUNT'])}",
            f"user = {toml_string(user)}",
        ]
        if use_key:
            lines += ['authenticator = "SNOWFLAKE_JWT"', f"private_key_file = {toml_string(env['DEMO_SNOWFLAKE_PRIVATE_KEY_FILE'])}"]
        else:
            lines.append(f"password = {toml_string(env['DEMO_SNOWFLAKE_PASSWORD'])}")
        lines += [f"role = {toml_string(role)}", f"warehouse = {toml_string(warehouse)}", 'database = "RETAIL_DEMO_DB"', ""]
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


def main() -> int:
    home = os.environ.get("SNOWFLAKE_HOME", "")
    if not home:
        print("SNOWFLAKE_HOME is not set: run .\\start-demo-shell.ps1 first", file=sys.stderr)
        return 2
    target = Path(home) / "connections.toml"
    text = render(read_env(ROOT / ".env"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    print(f"wrote {target} (profiles: demo, demo-admin)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
