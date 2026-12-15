# Demo run of show (about 30 minutes)

Audience point: an AI agent can do real data-engineering work (build, test, debug, document, open a PR) because the safety is in Snowflake and in scripts, not in hoping the model behaves.

## Before you go on stage (the night before and an hour before)

1. Environment built (`docs/demo/setup_checklist.md` complete) and the baseline loaded.
2. Rehearse the whole chain once (DEMO-1, deploy, DEMO-2, deploy, `demo_scripts/trigger_incident.sql`, DEMO-3) so finished draft PRs, documents and Jira comments exist as a fallback. Then reset (`setup/99_teardown.sql`, rebuild `00` to `03`; about 10 minutes) so the audience sees an empty environment. Keep the rehearsal PRs open in browser tabs.
3. Have the finished files in `reference/` ready: if a live build fails, run them and carry on. Keep the browser tabs open: Jira board, the PRs, Snowsight (Task history, the agent).
4. Record a screen video of the full run (backup if Wi-Fi or Cortex is down). Take screenshots of every step.
5. Open CoCo Desktop in the project folder, check the connection profile is `demo`, the MCP servers `demo-jira` and `demo-github` show as connected, and the skill `ticket-to-pr` is listed.
6. Close everything else: no other Snowflake accounts, no other Jira or Git windows, notifications off.

## Run of show

| Min | Part | What you do | What to say |
|---|---|---|---|
| 0-3 | Intro | One slide: the flow Jira ticket -> branch -> change -> sandbox validation -> review -> draft PR -> Jira comment, with a human merging. | "The agent proposes, a person disposes." |
| 3-8 | The environment | Show Snowsight: database `RETAIL_DEMO_DB`, the six schemas, the roles, the empty `ETL/` folder, the landing stage with no files. Show the three Jira stories and their Technical Details. | "The environment is empty on purpose. The story says exactly what to build." |
| 8-11 | The guardrails | In CoCo with profile `demo`, run the three statements in `docs/guardrails.md` (delete refused, create in STAGING refused, create in SANDBOX works). Then show `cli.py guard` refusing a `DELETE`. | "Even if the model wants to, Snowflake itself says no. That is the real guardrail." |
| 11-17 | Use case 1: build a pipeline with a task graph | Prompt: *Work Jira ticket DEMO-1 using the ticket-to-pr skill.* Show it read the ticket, claim it (Jira comment appears), write the SQL files from the Technical Details, build the sandbox copies. Then switch to the finished rehearsal result: the draft PR, `DEMO-1_VALIDATION.md`, `DEMO-1_CODE_REVIEW.md`. Merge it and deploy as `DEMO_ETL_ROLE` (or run `reference/`): the task graph appears and `EXECUTE TASK T_INGEST` turns it green. | "A pipeline of tables, procedures and a task graph, built from a story, tested on copies, reviewed, and waiting for a person." |
| 17-18 | The gate | Prompt: *Work Jira ticket DEMO-5.* It stops with a question and posts the reason. | "It knows when a ticket is not ready." |
| 18-22 | Use case 2: build the Snowflake Agent | Prompt: *Work Jira ticket DEMO-2 using the ticket-to-pr skill.* Show the semantic views and the agent created as key-named copies in the sandbox, then the PR (pre-run). Deploy as `DEMO_ADMIN`. Then in Snowsight (Cortex Agents) as `DEMO_ANALYST_ROLE`: ask *What was revenue by country last week?* then *Which data quality checks failed recently?* then *How long did the last pipeline run take, step by step?* Show the SQL the agent generated and the semantic view. | "Business users ask in English. The agent answers from governed semantic views." |
| 22-28 | Use case 3: root cause analysis | Run `demo_scripts/trigger_incident.sql` beforehand (or live: about a minute). Ask the agent: *Revenue for Germany jumped yesterday. Why?* It points at the failed check and POS_EU. Prompt: *Work Jira ticket DEMO-3 using the ticket-to-pr skill. It is a bug: start the run read only, find the root cause with queries only, then switch to sandbox writes for the fix.* Show the read-only refusal (a `CREATE` is blocked during analysis), then `DEMO-3_ROOT_CAUSE.md` (problem, root cause, debugging, conclusion), the fix in `SP_CLEAN_MERGE`, the repair script marked "not run by the automation", the PR. | "No task failed. The data was wrong. Counts of rows per source and file found it in minutes." |
| 28-30 | Close | Show the draft PR on GitHub with the checklist; click nothing. Mention branch protection. | "A person reviews and merges. That is the point." |

## Prompts (copy and paste)

- `Work Jira ticket DEMO-1 using the ticket-to-pr skill. Stop at any gate that fails and tell me why.`
- `Work Jira ticket DEMO-2 using the ticket-to-pr skill. Build exactly the names in its Technical Details.`
- `Work Jira ticket DEMO-5 using the ticket-to-pr skill.` (expected: stops and asks)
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
