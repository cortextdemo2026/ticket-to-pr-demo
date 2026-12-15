"""Where the automation may read and write in Snowflake. One place, read from automation.json.

  protected schemas  the pipeline layers (RAW, STAGING, CURATED, OPS, AI). Read only for the automation.
                     Called "PROD" in some rule names and log fields.
  write schemas      where the automation may create objects (SANDBOX), always named <NAME>_VALIDATION_<KEY>.

The Snowflake grants (setup/02_grants.sql) are the real control. These patterns stop an attempt before it is sent.
"""
from __future__ import annotations

import re

from .config import load_config

_SF = load_config()["snowflake"]

DATABASE: str = _SF["database"].upper()
ROLE: str = _SF["role"].upper()
WAREHOUSE: str = _SF["warehouse"].upper()
PROTECTED_SCHEMAS: tuple[str, ...] = tuple(s.upper() for s in _SF["protected_schemas"])
WRITE_SCHEMAS: tuple[str, ...] = tuple(s.upper() for s in _SF["write_schemas"])

_PROTECTED_ALT = "|".join(re.escape(s) for s in PROTECTED_SCHEMAS)
_WRITE_ALT = "|".join(re.escape(s) for s in WRITE_SCHEMAS)
_DB = re.escape(DATABASE)

# <DB>.<protected schema> or a bare <protected schema>, in a position where it is followed by an object name.
PROTECTED_RE = re.compile(
    rf'(?<![\w$"])(?:{_DB}\s*\.\s*)?"?(?:{_PROTECTED_ALT})"?\s*\.\s*(?=["A-Za-z_])', re.IGNORECASE
)
# A protected object reference with its parts captured: group 1 schema, group 2 object.
PROTECTED_REF_RE = re.compile(
    rf'(?<![\w$"])(?:{_DB}\s*\.\s*)?"?({_PROTECTED_ALT})"?\s*\.\s*("[^"]+"|[A-Za-z_][A-Za-z0-9_$]*)', re.IGNORECASE
)
# <DB>.<write schema>, fully qualified.
WRITE_RE = re.compile(rf'(?<![\w$"]){_DB}\s*\.\s*"?(?:{_WRITE_ALT})"?(?![\w$])', re.IGNORECASE)
# Pieces of a name, already upper-cased and unquoted.
def is_write_schema(name: str) -> bool:
    return name.upper().strip('"') in WRITE_SCHEMAS


def example_write_schema() -> str:
    return f"{DATABASE}.{WRITE_SCHEMAS[0]}"
