# Engineering and Security Hardening Audit

**Baseline:** `main` at `52861a96e97e70a8ec43babe09c8ab29015605da`  
**Working branch:** `refactor/deep-cleanup-hardening`  
**Audit date:** 2026-12-05

## Scope

Reviewed the current source layout, source adapters, normalization, filtering, LLM providers and prompts, SQLite persistence, Telegram handlers and delivery, configuration, tests, Docker files, dependency manifests, GitHub Actions, repository hygiene scripts, and documentation.

The requested branch name `refactor/deep-cleanup` already existed and had diverged from `main` (211 commits ahead and 2 behind at inspection time). It and the pre-existing Draft PR #1 were left untouched. Work is isolated on a new branch created from the current `main`; no force-push or history rewrite was performed.

## Findings addressed in this change

- SQLite schema initialization had no explicit version marker or additive migration path for notification delivery state.
- SQLite exposed no application-level consistent backup operation.
- Telegram notification selection used a process-local lock and a read-only query. Separate bot processes could claim the same pending row concurrently.
- Telegram send failures had no durable claim/release lifecycle.
- The Stage 2 evaluation generated a cover letter during bulk screening, then discarded it before persistence; approval generated it again.
- LLM request handlers retried malformed structured output inconsistently and classified provider transport failure as a generic response error.
- Source retry policy treated permanent HTTP errors such as 404 as retryable.
- Telegram vacancy cards did not bound untrusted text fields against the Bot API message-size limit.
- The shell verification script audited development dependencies while CI and Makefile intentionally audit runtime dependencies only.
- README was bilingual and did not provide the requested consolidated English architecture, pipeline, cost, operations, and limitations reference.

## Changes in this branch

- Additive SQLite migration to schema version 1. Existing rows are preserved; a database reporting a newer schema version is rejected rather than downgraded.
- Consistent SQLite backup through the SQLite backup API. The destination must not exist, and the created file is restricted to owner-only permissions on POSIX.
- Transactional notification leases with an expiry, attempt counter, cross-process claim protection, explicit sent finalization, and claim release after failures.
- Telegram RetryAfter handling and bounded HTML-escaped card fields.
- Stage 2 screening mode that requests no cover letter, bounded resume/vacancy/feedback context, structured-output retry, and explicit provider-unavailable classification.
- Retry only transport errors and transient HTTP statuses for source adapters; permanent HTTP errors are not retried.
- Regression tests for migration preservation, backup integrity, notification claim concurrency and recovery, Telegram failures, message bounds, hh.ru malformed responses and retry behavior, and LLM failures/context bounds.
- English README with Mermaid architecture, synthetic vacancy example, operational sections, and a separate synthetic-only portfolio demo brief.
- Align `scripts/verify.sh` dependency auditing with the runtime dependency audit in CI and Makefile.

## Security and privacy notes

- The repository was confirmed private at audit time. Repository visibility and access permissions were not changed.
- Current `.env.example` contains placeholders only. Git and Docker ignore rules cover environment files, private keys, SQLite databases and sidecars, backups, logs, exports, and Telegram sessions.
- The application image runs as non-root with a read-only root filesystem, all Linux capabilities dropped, and `no-new-privileges`. The Ollama image also runs as non-root. Fixed image tags, Gitleaks, and dependency auditing are retained.
- Redaction is pattern-based defense in depth, not complete anonymization. Arbitrary names and all personal details in free text cannot be reliably detected.
- Earlier reachable Git history contains previously committed personal resume/profile material in an old environment-template revision. The current template is sanitized, but the historical blob remains reachable. Its contents are intentionally not reproduced here. No Git history rewrite was authorized or performed.
- Gitleaks scans Git history for credential patterns; it does not detect all personal information. If CI identifies a real credential, rotate it at its provider and revoke the old value. Historical PII removal requires a separately approved coordinated history rewrite and is outside this change.

## Remaining limitations

- Docker Compose has no service healthchecks. The restart policy handles process exit but does not prove Telegram or LLM provider readiness.
- Provider token usage and exact inference spend are not persisted; cost controls are input budgets and staged evaluation, not a usage ledger.
- SQLite remains a single-host persistence layer; multi-host operation needs a server database and durable queue.
- Telegram message delivery is at-least-once around ambiguous failures because the Bot API does not expose a send idempotency key.

## Validation status

GitHub Actions PR CI run [#588](https://github.com/danarieel/job-hunter/actions/runs/47527786577) completed successfully on code-bearing commit `7f92ada739de92bed8db9ec7329d1500b72e2c80`.

| Check | Python 3.10 | Python 3.12 |
|---|---:|---:|
| Ruff | Passed | Passed |
| compileall | Passed | Passed |
| pytest | 109 passed | 109 passed |
| Repository artifact path audit | Passed | Passed |
| Runtime dependency audit | Passed; no known vulnerabilities | Passed; no known vulnerabilities |
| Docker Compose validation | Passed | Passed |
| Application image build | Passed | Passed |

The separate Gitleaks history scan also passed. The audit-report update after this validated code commit changes documentation only; the PR workflow is rerun for the final head.

## Remaining operational checks

These require the operator's own credentials or deployment host:

1. Run a real hh.ru → selected LLM provider → SQLite → private Telegram smoke test.
2. If using Ollama, pull the configured model and verify inference through the Compose profile.
3. Exercise backup and restore on a separate copy of the named data volume.
4. Review the historical PII finding and decide separately whether to authorize a coordinated Git history rewrite.
5. Confirm the deployment's Telegram notification behavior under an ambiguous network failure. Telegram does not expose a message-send idempotency key, so delivery is at-least-once around a crash between remote acceptance and local state finalization.

## Safety constraints observed

- No changes were made directly to `main`.
- No force-push, Git history rewrite, repository visibility change, or permission change was performed.
- No SQLite databases, persistent Docker volumes, user history, or configuration were deleted.
- No production dumps, resume text, contact details, tokens, or authenticated sessions were copied into the branch or portfolio demo.
