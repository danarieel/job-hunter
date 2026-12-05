# Portfolio Demo Concept

## Purpose

Demonstrate the Job Hunter engineering approach without publishing this repository or exposing candidate data, real vacancy history, credentials, or deployment details.

This document is a preparation plan. It does not authorize making this private repository public.

## Safe demo boundary

Use only:

- Synthetic vacancy fixtures written specifically for the demonstration.
- Fictional employer names and generic locations.
- A fabricated candidate profile with no real contact details.
- An anonymized pipeline result generated from the synthetic fixture.
- Static architecture diagrams and a technology list.

Never use:

- Resume text, real cover letters, candidate feedback, or Telegram chat IDs.
- Real vacancy records copied from the production SQLite database.
- API tokens, provider request IDs, private endpoints, session files, or .env values.
- Production logs, database screenshots, backups, or Git history.
- Screenshots that reveal the private repository URL or account details.

## Demonstration architecture

```mermaid
flowchart TD
    Fixture[Synthetic vacancy fixture] --> Normalize[Normalize]
    Normalize --> Dedup[SQLite deduplication]
    Dedup --> Filter[Keyword filter]
    Filter --> Stage1[LLM relevance]
    Stage1 -->|Relevant| Stage2[LLM score and verdict]
    Stage2 --> Store[SQLite]
    Store --> Telegram[Private Telegram delivery]
    Telegram --> Approve[Human approval]
    Approve --> Letter[On-demand cover letter]
```

## Synthetic vacancy

```json
{
  "id": "demo:platform-001",
  "source": "synthetic",
  "title": "Platform Engineer",
  "employer": "Northstar Example Labs",
  "location": "Remote",
  "remote": true,
  "description": "Maintain Linux services, improve Docker deployments, support CI pipelines, and operate Kubernetes workloads."
}
```

## Anonymized pipeline output

```json
{
  "vacancy_id": "demo:platform-001",
  "normalization": "passed",
  "deduplication": "new",
  "keyword_filter": "passed",
  "stage_1": {
    "relevant": true
  },
  "stage_2": {
    "score": 8,
    "verdict": "Strong infrastructure match; verify production Kubernetes depth.",
    "cover_letter": ""
  },
  "database": "accepted",
  "telegram": "sent",
  "cover_letter_generation": "deferred_until_approval"
}
```

All names, identifiers, descriptions, scores, and results above are fictional.

## Deduplication explanation

1. The source adapter produces a stable source-prefixed vacancy ID.
2. The pipeline checks both active and rejected records in SQLite.
3. It also tracks IDs seen during the current harvest cycle, including records deferred after provider failures.
4. Database writes use an immediate transaction so concurrent writers cannot insert the same ID into active and rejected tables.
5. Telegram delivery uses an atomic, token-owned lease to avoid concurrent workers sending the same pending card.

Delivery remains at-least-once. A process crash after Telegram accepts a message but before SQLite records completion can result in a retry after the lease expires.

## LLM evaluation explanation

- A cheap keyword filter rejects obvious mismatches before model usage.
- Stage 1 returns a strict boolean relevance decision.
- Stage 2 scores only relevant vacancies and returns a short verdict.
- Cover-letter generation is deferred until a human approves a vacancy.
- Invalid provider output and timeouts defer processing; they do not count as negative relevance decisions.
- OpenRouter and local Ollama are supported through explicit provider selection.

## Technology list

- Python 3.10+
- httpx and tenacity
- SQLite with WAL mode and online backup
- aiogram 3
- Optional Telethon
- OpenRouter or local Ollama
- Docker Compose
- pytest and pytest-asyncio
- Ruff, pip-audit, Gitleaks
- GitHub Actions

## Suggested public artifacts

Create a separate, sanitized presentation package only after manual review:

1. One architecture diagram exported as SVG or PNG.
2. One synthetic vacancy JSON fixture.
3. One anonymized pipeline result JSON fixture.
4. A short explanation of source adapters, deduplication, two-stage LLM evaluation, and notification leases.
5. A technology list and explicit limitations.

Do not copy this repository, its source files, private README sections, issue history, commit history, or configuration into a public repository. Keep the actual Job Hunter repository private.

## Release checklist

- [ ] Verify every example is synthetic and contains no real identifiers.
- [ ] Search exported artifacts for email addresses, phone numbers, tokens, URLs with credentials, and personal names.
- [ ] Confirm no production screenshots, logs, database exports, or session files are included.
- [ ] Confirm the private repository URL and account details are not visible.
- [ ] Review the final package manually before sharing.
