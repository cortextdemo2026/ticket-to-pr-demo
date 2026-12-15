# Jira comment formats

The first token is a marker. automation/lib/ticket_match.py reads it to decide whether a ticket is
claimed, finished, or waiting for an answer. Do not change the marker format.

Never include raw data rows, credentials or personal data in a comment. Counts and aggregates only.
Never change the ticket status. Add and remove only the labels listed in automation/config/automation.json.

## 1. Claim (posted as soon as a ticket is chosen)

```
[agent-run:{{RUN_ID}}:claimed] Automation started on this ticket.
Branch: {{BRANCH}}
If this run does not finish, the claim expires after {{EXPIRY_HOURS}} hours and another run may retry.
```

Label added: agent-in-progress

## 2. Stopped at a gate (no PR opened)

```
[agent-run:{{RUN_ID}}:stopped] I could not continue without an answer.

Gate: {{GATE}}
Question: {{QUESTION}}
What I found: {{FINDINGS}}
Options I see:
1. {{OPTION_1}}
2. {{OPTION_2}}

Reply on this ticket. The next run will pick it up once someone has commented.
```

Label removed: agent-in-progress

Gates: missing acceptance criteria; two reasonable implementations; new table, column or step without an answer to standards section 5; no Technical Details section; objects the story depends on do not exist yet; a data repair without a dry-run plan; ticket too large for one run.

## 3. Finished (draft PR opened)

```
[agent-run:{{RUN_ID}}:done] Draft PR opened: {{PR_URL}}

Validation: {{RESULT}} (tier {{TIER}}); regression suite {{CASES_PASSED}} of {{CASES_TOTAL}} passed.
Pipeline layers: read only, no writes performed.
Assumptions to confirm: {{ASSUMPTIONS}}
Open review findings: {{OPEN_FINDINGS}}
Next: review the PR, then deploy after merge. The automation does not merge or deploy.
```

Label swapped: agent-in-progress removed, agent-pr-opened added

## 4. Run failed after the claim (unexpected error)

```
[agent-run:{{RUN_ID}}:stopped] The run failed before finishing: {{ERROR_SUMMARY}}
Branch (if created): {{BRANCH}}
No PR was opened. A person should look at this run.
```
