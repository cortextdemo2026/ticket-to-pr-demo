## {{KEY}}: {{TITLE}}

Jira: {{JIRA_URL}}
Draft PR opened by the ticket automation (run {{RUN_ID}}). A person reviews and merges. Nothing here has been run on the pipeline layers.

### Summary

{{SUMMARY}}

### What changed

| Files | Snowflake objects |
|---|---|
| {{FILES}} | {{OBJECTS}} |

### Validation

- Tier reached: **{{TIER}}**  ({{TIER_MEANING}})
- Result: **{{RESULT}}**; regression suite {{CASES_PASSED}} of {{CASES_TOTAL}} passed, full suite re-run
- Sample: {{SAMPLE_SUMMARY}}
- Pipeline layers during validation: read only (SELECT, SHOW, DESC, GET_DDL, CLONE source). No PROD writes performed.
- Full evidence: [{{KEY}}_VALIDATION.md](docs/tickets/{{KEY}}/{{KEY}}_VALIDATION.md)

### After the merge (done by a person)

{{DEPLOY_STEPS}}

### Documents

[Validation](docs/tickets/{{KEY}}/{{KEY}}_VALIDATION.md) | [Knowledge](docs/tickets/{{KEY}}/{{KEY}}_KNOWLEDGE.md){{ROOT_CAUSE_LINK}} | [Code review](docs/tickets/{{KEY}}/{{KEY}}_CODE_REVIEW.md)

### Assumptions to confirm

{{ASSUMPTIONS}}

### Open review findings

{{OPEN_FINDINGS}}
