# Deep Cleanup Audit Plan

## Scope

Audit the current `main` baseline for privacy, credential handling, data safety, correctness, maintainability, tests, deployment, and documentation.

## Findings confirmed during the initial pass

- [ ] Correct misspelled and incomplete SQLite/session ignore patterns.
- [ ] Replace personalized resume data in `.env.example` with synthetic placeholders.
- [ ] Expand secret and PII redaction; test nested payloads, headers, URLs, Unicode, and malformed input.
- [ ] Prevent diagnostics from logging credential-bearing request URLs or exception payloads.
- [ ] Remove machine-specific database defaults and make deduplication atomic.
- [ ] Pin container images, run the app as non-root, and use persistent data volumes safely.
- [ ] Expand CI with compile, lint/format, tests, Compose validation, and repository secret scanning.
- [ ] Review parsing boundaries, asynchronous cancellation, retries, and concurrent operations.
- [ ] Align README and environment documentation with actual runtime behavior.

## Execution phases

1. **Privacy and repository hygiene:** inspect tracked files and reachable Git history for secrets, personal data, and database/session artifacts. Do not copy secret values into reports. Add synthetic redaction tests.
2. **Data and runtime reliability:** harden SQLite transactions, input validation, API response parsing, timeout handling, and concurrency.
3. **Architecture and maintainability:** remove duplication and dead code, improve module boundaries, naming, typing, and test isolation.
4. **Infrastructure and documentation:** harden Docker/Compose, CI, dependency and image pinning, operational instructions, backup/restore guidance.

## Validation gates

Run `python -m compileall`, `python -m pytest`, Ruff checks, and `docker compose config --quiet` where the execution environment supports them. Add targeted synthetic tests for each fixed regression. Record checks that require external credentials or a deployment host as manual operational checks.

## Safety constraints

- Work only on `refactor/deep-cleanup`, based on the audited `main` commit.
- Never modify `main`.
- Never delete user data, SQLite databases, or Docker volumes.
- Never commit secrets, real personal data, production dumps, or authenticated sessions.
- Keep the pull request in draft until implementation and validation are complete.


## Audit evidence and limitations

### Git history review

- Reviewed the reachable commit list on the audited `main` baseline and inspected changed paths across its 22 commits.
- No tracked SQLite databases, database dumps, SQL exports, Telethon session files, private-key files, or backup artifacts were found by the historical path review.
- Historical revisions of `.env.example` did contain personalized resume/profile information. The current branch replaces it with neutral empty values, but the old blob remains reachable from `main` history.
- Gitleaks passed on an intermediate cleanup revision. The final branch-head scan is still required after the latest commits.
- Secret scanning does not detect arbitrary personal information. A complete history purge would require a coordinated history rewrite and force-push of the affected base branch, which is intentionally outside this branch-only cleanup.

### Additional issues found during validation

- A regression test exposed that the plain English `Address:` label was not included in the PII label matcher. The matcher now covers plain, home, residential, and mailing address labels.
- Non-JSON payload objects and byte strings could bypass recursive redaction before serialization. They are now converted to masked text, and regression coverage was added.
- Bot help text still described the removed `/start` chat-ID enrollment and claimed that missing hh.ru OAuth credentials trigger demo vacancies. The help text now matches the configured private-chat model and current source behavior.

### Current validation status

- Ruff and compile checks passed on the revision before the address-redaction regression was fixed.
- The Python 3.12 test job exposed that regression (59 passed, 1 failed); the implementation and test were corrected in subsequent commits.
- The latest branch-head CI run must complete before this phase can be marked green.
- Credential-backed integration checks and deployment-host backup/restore checks remain manual operational gates.


### Follow-up regression findings

- Rejection comments were redacted in the feedback table but were also copied into the rejected-vacancy reason field without redaction. Both direct rejection insertion and active-vacancy rejection now sanitize and bound reason text.
- The explicit `:memory:` SQLite mode opened a fresh isolated database for each operation. It now uses a shared in-memory URI held alive by an anchor connection, with an explicit close method and a persistence regression test.
- Address masking now consumes the full labeled value through commas, stopping at line/field boundaries so salary ranges remain intact.
