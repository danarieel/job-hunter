# Safe Portfolio Demonstration

## Objective

Demonstrate the engineering design of an automated job discovery pipeline without publishing the private Job Hunter repository or disclosing personal employment data.

This document is a concept and content brief. It is not permission to publish the repository, its source code, configuration, prompts, database, or operational history.

## Public Demo Components

1. **Architecture diagram:** recreate the pipeline at a conceptual level using generic source, normalization, filtering, LLM evaluation, SQLite, and notification components.
2. **Synthetic vacancy:** use only the fabricated vacancy below.
3. **Anonymized output:** generate the result from the synthetic input, not from production logs or SQLite rows.
4. **Technology list:** Python, httpx, SQLite, aiogram, Docker Compose, GitHub Actions, Gitleaks, pytest, and an optional OpenRouter/Ollama provider.
5. **Engineering explanation:** show how stable source IDs prevent duplicate persistence, how Stage 1 avoids expensive Stage 2 calls for irrelevant roles, and how the notification lease coordinates concurrent bot processes.

## Synthetic Vacancy

```json
{
  "id": "demo:platform-001",
  "source": "demo",
  "title": "Platform Engineer",
  "employer": "Example Systems",
  "description": "Maintain Linux services, build CI pipelines, and improve Kubernetes observability.",
  "location": "Remote"
}
```

All names, identifiers, and descriptions in this example are fictional.

## Example Pipeline Output

```json
{
  "vacancy_id": "demo:platform-001",
  "stage_1": {
    "relevant": true
  },
  "stage_2": {
    "score": 8,
    "verdict": "Strong match for Linux, automation, and platform operations."
  },
  "persistence": {
    "inserted": true,
    "duplicate_on_second_run": true
  },
  "notification": {
    "state": "sent",
    "cover_letter": "not generated during screening"
  }
}
```

## Deduplication Explanation

The source ID is namespaced by its adapter, for example `hh:12345`. Before spending LLM tokens, the pipeline checks active and rejected history. SQLite then repeats the check inside a write transaction before inserting, protecting against concurrent harvests. The second synthetic run therefore skips evaluation and does not create another row.

## LLM Evaluation Explanation

The deterministic pre-filter rejects obvious mismatches without model calls. Stage 1 asks a compact relevance question. Only relevant vacancies reach Stage 2 for a score and rationale. Screening does not generate an application letter; letter generation is deferred until the user approves a vacancy.

## Publication Safety Checklist

- [ ] Create a separate demo repository or static presentation. Do not fork or mirror the private repository.
- [ ] Recreate diagrams and examples from this document rather than copying source prompts or runtime configuration.
- [ ] Use only synthetic vacancy data and fabricated evaluation output.
- [ ] Do not use real vacancy history, employer contact details, candidate names, resume text, cover letters, feedback, Telegram IDs, or screenshots from production.
- [ ] Do not include `.env`, tokens, OAuth credentials, session files, database files, WAL/SHM files, logs, backups, or CI artifacts containing operational data.
- [ ] Review the final demo and its Git history for secrets and personal information before publication.
- [ ] Keep the Job Hunter repository private and do not alter its visibility or access permissions.
