# Demo run of show (about 30 minutes)

Audience point: an AI agent can do real data-engineering work (build, test, debug, document, open a PR) because the safety is in Snowflake and in scripts, not in hoping the model behaves.

## Before you go on stage (the night before and an hour before)

1. Environment built (`docs/demo/setup_checklist.md` complete) and the baseline loaded.
2. Run `setup/05_incident.sql` once so the incident data is already in place, and confirm the failed `AVG_ORDER_AMOUNT_VS_PRIOR_7_DAYS:POS_EU` row exists in `OPS.DQ_RESULTS`. (To replay: `setup/99_teardown.sql`, then rebuild; about 10 minutes.)
3. Pre-run DEMO-1 and DEMO-3 once end to end so a finished draft PR, documents and Jira comments exist as a fallback. Keep the browser tabs open: Jira board, the PRs, Snowsight (Task history, the agent).
4. Record a screen video of the full run (backup if Wi-Fi or Cortex is down). Take screenshots of every step.
5. Open CoCo Desktop in the project folder, check the connection profile is `demo`, the MCP servers `demo-jira` and `demo-github` show as connected, and the skill `ticket-to-pr` is listed.
6. Close everything else: no other Snowflake accounts, no other Jira or Git windows, notifications off.

## Run of show

| Min | Part | What you do | What to say |
|---|---|---|---|
| 0-3 | Intro | One slide: the flow Jira ticket -> branch -> change -> sandbox validation -> review -> draft PR -> Jira comment, with a human merging. | "The agent proposes, a person disposes." |
| 3-8 | The environment | Show Snowsight: database `RETAIL_DEMO_DB`, schemas, the task graph (`OPS`, Graph view), `RUN_LOG`. Then `EXECUTE TASK T_SOURCE_EXPORT` and watch the five tasks go green. | "Source file, ingest, clean and merge, daily sales, quality checks. A Snowflake task graph, nothing external." |
| 8-11 | The guardrails | In CoCo with profile `demo`, run the three statements in `docs/guardrails.md` (delete refused, create in STAGING refused, create in SANDBOX works). Then show `cli.py guard` refusing a `DELETE`. | "Even if the model wants to, Snowflake itself says no. That is the real guardrail." |
| 11-16 | Use case 1: build a pipeline step with a task | Prompt: *Work Jira ticket DEMO-1 using the ticket-to-pr skill.* Show it read the ticket, claim it (Jira comment appears), stop at nothing, write the SQL, build the sandbox copies. Switch to the pre-run result: the draft PR, `DEMO-1_VALIDATION.md`, `DEMO-1_CODE_REVIEW.md`, the Jira comment with the PR link. | "New table, procedure and task, tested on copies, reviewed, and waiting for me." |
| 16-18 | The gate | Prompt: *Work Jira ticket DEMO-2.* It stops with a question and posts the reason. | "It knows what it is not allowed to change." |
| 18-22 | Use case 2: the Snowflake Agent | In Snowsight (Cortex Agents) or CoCo as `DEMO_ANALYST_ROLE`: ask *What was revenue by country last week?* then *Which data quality checks failed recently?* then *How long did the last pipeline run take, step by step?* Show the SQL the agent generated and the semantic view. | "Business users ask in English. The agent answers from governed semantic views." |
| 22-28 | Use case 3: root cause analysis | Ask the agent: *Revenue for Germany jumped yesterday. Why?* It points at the failed check and POS_EU. Prompt: *Work Jira ticket DEMO-3 using the ticket-to-pr skill. It is a bug: start the run read only, find the root cause with queries only, then switch to sandbox writes for the fix.* Show the read-only refusal (a `CREATE` is blocked during analysis), then `DEMO-3_ROOT_CAUSE.md` (problem, root cause, debugging, conclusion), the fix in `SP_CLEAN_MERGE`, the repair script marked "not run by the automation", the PR. | "No task failed. The data was wrong. Counts of rows per source and file found it in minutes." |
| 28-30 | Close | Show the draft PR on GitHub with the checklist; click nothing. Mention branch protection. | "A person reviews and merges. That is the point." |

## Prompts (copy and paste)

- `Work Jira ticket DEMO-1 using the ticket-to-pr skill. Stop at any gate that fails and tell me why.`
- `Work Jira ticket DEMO-2 using the ticket-to-pr skill.`
- `Work Jira ticket DEMO-3 using the ticket-to-pr skill. It is a bug: start the run with --read-only, find the root cause with queries only, write the root cause document, then switch to sandbox-write for the fix.`
- `Review the pull request for DEMO-3 using the reviewer section of the ticket-to-pr skill. Do not edit code.`

## If something breaks

| Problem | Do this |
|---|---|
| Cortex or Wi-Fi is down | Play the recording; show the finished PR and documents. |
| A run takes too long | Say "this takes about N minutes, here is one I ran earlier" and open the pre-run PR. |
| The hook is not firing in your CoCo version | Say so. Snowflake grants and the guarded runner still hold; show the three statements. |
| An agent question returns something odd | Ask it to show the SQL; rephrase once; move on. |
| Trial credits low | `DEMO_RM` suspends the warehouses at 20 credits; resume with `ALTER RESOURCE MONITOR DEMO_RM SET CREDIT_QUOTA = 40`. |
