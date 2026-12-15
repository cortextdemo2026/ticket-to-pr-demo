-- 04  A key-only login for the ticket automation. Run as ACCOUNTADMIN after 00.
-- Why a separate user: it can hold only DEMO_AGENT_ROLE (read on the pipeline layers, write in SANDBOX),
-- so the automation never has your admin rights, and it has no password to leak.
-- The name is upper case on purpose: key-pair login builds its token from the upper case name.
-- Replace <PUBLIC_KEY> with the single-line public key that tools/make_keypair.py printed
-- (the text between the quotes of its ALTER USER statement).

USE ROLE ACCOUNTADMIN;

CREATE USER IF NOT EXISTS DEMO_AUTOMATION
  TYPE = SERVICE
  DEFAULT_ROLE = DEMO_AGENT_ROLE
  DEFAULT_WAREHOUSE = DEMO_AGENT_WH
  COMMENT = 'Ticket automation login: key pair only, DEMO_AGENT_ROLE only.';

ALTER USER DEMO_AUTOMATION SET RSA_PUBLIC_KEY = '<PUBLIC_KEY>';

GRANT ROLE DEMO_AGENT_ROLE TO USER DEMO_AUTOMATION;

DESC USER DEMO_AUTOMATION;  -- RSA_PUBLIC_KEY_FP must start with SHA256:
