"""Create an RSA key pair for key-pair login to the demo Snowflake account.

    python tools/make_keypair.py

Why: new Snowflake accounts ask for multi-factor authentication on password logins, which a script cannot
answer. A key pair has no such prompt and no password to leak.

Writes the private key (PKCS8 PEM, no passphrase) to <demo home>/keys/demo_rsa_key.p8, outside the project
and outside git, and prints the PUBLIC key as one SQL statement for you to run once in Snowsight as ACCOUNTADMIN.
The private key is never printed. Refuses to overwrite an existing key.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def key_path() -> Path:
    home = os.environ.get("SNOWFLAKE_HOME", "")
    if not home:
        raise SystemExit("SNOWFLAKE_HOME is not set: run .\\start-demo-shell.ps1 first")
    return Path(home).parent / "keys" / "demo_rsa_key.p8"


def _env_user() -> str:
    """DEMO_SNOWFLAKE_USER from the environment or .env, or an empty string."""
    from make_connection import read_env

    root = Path(__file__).resolve().parents[1]
    value = os.environ.get("DEMO_SNOWFLAKE_USER") or read_env(root / ".env").get("DEMO_SNOWFLAKE_USER", "")
    return value if value and not value.startswith("<") else ""


def public_key_body(private_key) -> str:
    der = private_key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    import base64

    return base64.b64encode(der).decode("ascii")


def main() -> int:
    path = key_path()
    if path.exists():
        print(f"{path} already exists; not overwriting. Delete it first if you want a new pair.", file=sys.stderr)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path.write_bytes(
        private_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    print(f"private key written to {path}")
    print("Add this line to .env:")
    print(f"DEMO_SNOWFLAKE_PRIVATE_KEY_FILE={path}")
    user = _env_user() or "<YOUR_USER>"
    print(f"\nRun this once in Snowsight as ACCOUNTADMIN{'' if _env_user() else ' (replace <YOUR_USER> with your login name)'}:\n")
    print("(If Snowflake says the user does not exist, the name is case sensitive: put it in double quotes.)")
    print(f"ALTER USER {user} SET RSA_PUBLIC_KEY='{public_key_body(private_key)}';")
    return 0


if __name__ == "__main__":
    sys.exit(main())
