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
