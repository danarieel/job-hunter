# Deep Cleanup Audit Report

**Audit baseline:** `main` at `1e91c3b`  
**Working branch:** `refactor/deep-cleanup`  
**Last documentation review:** 2026-12-05

## Scope and completed work

- [x] Replace personalized resume/profile content in `.env.example` with neutral placeholders.
- [x] Expand Git and Docker ignore rules for environment files, credentials, private keys, SQLite files and sidecars, backups, logs, exports, and client sessions.
- [x] Add recursive secret and PII redaction for structured payloads, byte strings, opaque objects, labeled identity fields, addresses, email addresses, and common phone formats.
- [x] Add synthetic regression tests for redaction boundaries, malformed payloads, rejection reasons, and repository artifact detection.
- [x] Add a Git-path hygiene scanner covering tracked files and paths in reachable Git history.
- [x] Harden SQLite identifier validation, restrictive file permissions, atomic cross-table deduplication, rejection metadata redaction, and in-memory database lifecycle.
- [x] Remove duplicate legacy collectors and route harvesting through source adapters.
- [x] Harden LLM provider selection and response validation; defer affected vacancies when a provider fails.
- [x] Restrict Telegram actions to the configured private owner chat; escape HTML and validate source URLs.
- [x] Stop exposing resume contents and numeric chat identifiers in bot settings.
- [x] Pin direct Python dependencies and container images; run application containers as non-root.
- [x] Use named volumes for SQLite/session data and Ollama models; keep Ollama loopback-bound on the host.
- [x] Add CI for Python 3.10 and 3.12, Ruff, compilation, pytest, repository hygiene, pip-audit, Compose validation, application image build, and Gitleaks.
- [x] Align README, environment template, local verification script, Makefile, and in-bot troubleshooting text with current behavior.

## Validation evidence

The branch-head CI run `47459392538` completed successfully for commit `1920cf63` before the final documentation-only and verification-script updates. Both Python matrix jobs passed all steps: dependency installation, Ruff, compile, pytest, repository path audit, pip-audit, Docker Compose validation, and application image build. The separate Gitleaks history scan also passed.

After the final documentation, model-default, and CLI updates, branch-head CI run `47459997576` completed successfully for commit `492f2cac`. Both Python matrix jobs passed all validation steps, and the Gitleaks history scan passed.

## Privacy and Git-history limitations

- No tracked SQLite databases, SQL dumps, database backups, Telethon sessions, or private-key files were found in the reviewed reachable `main` history paths.
- Historical versions of `.env.example` contained personalized resume/profile information. The current template is sanitized, but those historical blobs remain reachable from the base branch.
- Gitleaks scans for secret patterns; it does not identify arbitrary personal information. Removing historical PII requires a separately coordinated Git history rewrite and force-push. This PR does not rewrite `main`.
- Redaction is defense in depth, not complete anonymization. Arbitrary names and all personal details in free text cannot be reliably detected. Treat resumes, vacancy content, SQLite files, backups, and logs as personal data.

## Source and service constraints

- hh.ru is the default vacancy source. Public access depends on API availability and rate limits; OAuth client credentials are optional for supported flows.
- Telegram channel collection is opt-in and requires Telethon API credentials plus an existing authorized session.
- Habr Career collection is intentionally disabled. Its published API terms require application activation and OAuth 2.0, user-initiated requests, and prohibit persistent storage of information materials except narrow temporary technical caching. The current application persists vacancies in SQLite, so an automatic collector is not enabled. See the [official API terms](https://career.habr.com/info/legal/api_rules) and [API documentation](https://career.habr.com/info/api).

## Remaining operational checks

These checks require the operator's own credentials or deployment host and are not represented as CI successes:

1. Run a real hh.ru → configured LLM → SQLite → private Telegram delivery smoke test.
2. If using local Ollama, pull the configured model and verify inference through the Compose profile.
3. Back up and restore the named data volumes on the target host before production use.
4. Decide separately whether to coordinate removal of historical PII from the base Git history.

## Safety constraints observed

- All changes are isolated on `refactor/deep-cleanup` and proposed through a draft pull request.
- No changes were made directly to `main`.
- No runtime databases, Docker volumes, or user data were deleted.
- No production dumps, credentials, or authenticated sessions were committed.
