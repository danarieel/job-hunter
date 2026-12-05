#!/usr/bin/env python3
"""
Self-verification suite for Job Hunter - runs without Telegram.
Provides comprehensive checks for all modules and integration pipelines.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import httpx

# Ensure project root in path
ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from configs import config
from modules import hunter, security
from modules.database import Database

log = logging.getLogger("verify")


@dataclass
class CheckResult:
    """Result of a single verification check."""
    name: str
    passed: bool
    message: str = ""
    duration_ms: float = 0.0
    details: dict = field(default_factory=dict)


@dataclass
class VerificationReport:
    """Complete verification report."""
    checks: list[CheckResult] = field(default_factory=list)
    start_time: float = field(default_factory=time.time)
    end_time: float = 0.0

    def add(self, result: CheckResult) -> None:
        self.checks.append(result)
        status = "✅ PASS" if result.passed else "❌ FAIL"
        result.message = security.mask_text(result.message)
        result.details = security.scrub_payload(result.details)
        log.info("%s | %s (%.1fms) | %s", status, result.name, result.duration_ms, result.message)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def failed_count(self) -> int:
        return sum(1 for c in self.checks if not c.passed)

    @property
    def total_duration_ms(self) -> float:
        return (self.end_time - self.start_time) * 1000

    def summary(self) -> str:
        lines = [
            "",
            "=" * 60,
            "VERIFICATION REPORT",
            "=" * 60,
            f"Total checks: {len(self.checks)}",
            f"Passed: {len(self.checks) - self.failed_count}",
            f"Failed: {self.failed_count}",
            f"Duration: {self.total_duration_ms:.1f}ms",
            "",
        ]
        for c in self.checks:
            status = "✅" if c.passed else "❌"
            lines.append(f"  {status} {c.name}")
            if c.message:
                lines.append(f"      {c.message}")
            if c.details:
                for k, v in c.details.items():
                    lines.append(f"      {k}: {v}")
        lines.append("=" * 60)
        return "\n".join(lines)

    def to_json(self) -> str:
        return json.dumps({
            "passed": self.passed,
            "total": len(self.checks),
            "failed": self.failed_count,
            "duration_ms": self.total_duration_ms,
            "checks": [
                {
                    "name": c.name,
                    "passed": c.passed,
                    "message": c.message,
                    "duration_ms": c.duration_ms,
                    "details": c.details,
                }
                for c in self.checks
            ]
        }, indent=2)


def timed_check(name: str) -> Callable:
    """Decorator to time and wrap a check function."""
    def decorator(func: Callable) -> Callable:
        async def wrapper(report: VerificationReport, *args, **kwargs):
            start = time.time()
            try:
                result = await func(report, *args, **kwargs)
                duration = (time.time() - start) * 1000
                if isinstance(result, CheckResult):
                    result.duration_ms = duration
                    report.add(result)
                elif isinstance(result, tuple) and len(result) == 2:
                    passed, msg = result
                    report.add(CheckResult(name, passed, msg, duration))
                else:
                    report.add(CheckResult(name, bool(result), str(result), duration))
            except Exception as e:
                duration = (time.time() - start) * 1000
                report.add(CheckResult(name, False, f"Exception: {security.mask_text(str(e))}", duration))
        return wrapper
    return decorator


# ============================================================
# 1. ENVIRONMENT & CONFIG CHECKS
# ============================================================

@timed_check("env_file_exists")
async def check_env_file(report: VerificationReport) -> CheckResult:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return CheckResult("env_file_exists", False, ".env file not found. Copy .env.example to .env and fill values.")
    return CheckResult("env_file_exists", True, ".env file exists")


@timed_check("required_env_vars")
async def check_required_env_vars(report: VerificationReport) -> CheckResult:
    required = ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        return CheckResult(
            "required_env_vars",
            False,
            f"Missing required env vars: {', '.join(missing)}",
        )
    try:
        if int(config.TELEGRAM_CHAT_ID) <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return CheckResult(
            "required_env_vars",
            False,
            "TELEGRAM_CHAT_ID must be a positive private-chat ID",
        )
    if config.USE_OPENROUTER and not config.OPENROUTER_API_KEY:
        return CheckResult(
            "required_env_vars",
            False,
            "OPENROUTER_API_KEY is required when USE_OPENROUTER=true",
        )
    if not config.USE_OPENROUTER and not config.OLLAMA_URL:
        return CheckResult("required_env_vars", False, "OLLAMA_URL is required for local inference")
    return CheckResult("required_env_vars", True, "Required runtime configuration is present")


@timed_check("config_loads")
async def check_config_loads(report: VerificationReport) -> CheckResult:
    try:
        _ = config.TELEGRAM_BOT_TOKEN
        _ = config.TELEGRAM_CHAT_ID
        _ = config.OPENROUTER_API_KEY
        _ = config.DB_PATH
        _ = config.HARVEST_INTERVAL
        return CheckResult("config_loads", True, "Config loads without errors")
    except Exception as e:
        return CheckResult("config_loads", False, f"Config error: {e}")


@timed_check("database_path_writable")
async def check_database_path_writable(report: VerificationReport) -> CheckResult:
    """Check directory writability without creating or changing the database path."""
    db_path = Path(config.DB_PATH).expanduser()
    if not db_path.parent.is_dir():
        return CheckResult(
            "database_path_writable",
            False,
            "Database parent directory does not exist; verification did not create it",
        )
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=".job-hunter-write-test-",
            dir=db_path.parent,
            delete=True,
        ) as test_file:
            test_file.write("test")
            test_file.flush()
        return CheckResult("database_path_writable", True, "Database directory is writable")
    except OSError as exc:
        return CheckResult(
            "database_path_writable",
            False,
            f"Database directory is not writable: {security.mask_text(str(exc))}",
        )


# ============================================================
# 2. DATABASE MODULE CHECKS
# ============================================================

@timed_check("database_init")
async def check_database_init(report: VerificationReport) -> CheckResult:
    """Verify schema creation in an isolated temporary directory."""
    try:
        with tempfile.TemporaryDirectory(prefix="job-hunter-verify-") as temp_dir:
            db = Database(str(Path(temp_dir) / "verify.sqlite"))
            db.init()
            assert db.is_seen("nonexistent_id") is False
            db.init()
        return CheckResult("database_init", True, "Database initializes successfully")
    except Exception as exc:
        return CheckResult("database_init", False, f"Database init failed: {exc}")


@timed_check("database_crud")
async def check_database_crud(report: VerificationReport) -> CheckResult:
    """Exercise CRUD operations against an isolated temporary database."""
    try:
        with tempfile.TemporaryDirectory(prefix="job-hunter-verify-") as temp_dir:
            db = Database(str(Path(temp_dir) / "crud.sqlite"))
            db.init()
            vacancy = {
                "id": "verify_test_1",
                "source": "hh",
                "title": "Test DevOps",
                "employer": "TestCorp",
                "url": "https://hh.ru/vacancy/verify",
                "description": "Linux Docker Python",
                "score": 8,
                "verdict": "Test verdict",
                "cover_letter": "Test letter",
            }
            assert db.add_vacancy(vacancy) is True
            assert db.add_vacancy(vacancy) is False
            unnotified = db.get_unnotified()
            assert len(unnotified) == 1
            assert unnotified[0]["id"] == "verify_test_1"
            db.set_status("verify_test_1", "sent")
            assert len(db.get_unnotified()) == 0
            db.set_status("verify_test_1", "approved")

            rejected_vacancy = {**vacancy, "id": "verify_rej_1", "score": 2}
            assert db.add_rejected(rejected_vacancy, reason="stage1") is True
            rejected = db.get_rejected(limit=5)
            assert len(rejected) == 1
            assert rejected[0]["reason"] == "stage1"
            assert db.stats().get("approved") == 1
        return CheckResult("database_crud", True, "All CRUD operations work correctly")
    except Exception as exc:
        return CheckResult("database_crud", False, f"CRUD failed: {exc}")


@timed_check("database_concurrent_access")
async def check_database_concurrent_access(report: VerificationReport) -> CheckResult:
    """Verify atomic deduplication across concurrent independent connections."""
    from concurrent.futures import ThreadPoolExecutor

    try:
        with tempfile.TemporaryDirectory(prefix="job-hunter-verify-") as temp_dir:
            db_path = str(Path(temp_dir) / "concurrent.sqlite")
            db_one = Database(db_path)
            db_two = Database(db_path)
            db_one.init()
            db_two.init()
            vacancy = {
                "id": "concurrent-dedup",
                "source": "hh",
                "title": "Synthetic role",
                "employer": "Synthetic Corp",
                "url": "https://example.test/jobs/concurrent",
            }
            loop = asyncio.get_running_loop()
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = await asyncio.gather(
                    loop.run_in_executor(executor, db_one.add_vacancy, vacancy),
                    loop.run_in_executor(executor, db_two.add_vacancy, vacancy),
                )
            assert sorted(results) == [False, True]
            assert db_one.is_seen("concurrent-dedup") is True
        return CheckResult(
            "database_concurrent_access",
            True,
            "Concurrent inserts produced one active vacancy without duplicates",
        )
    except Exception as exc:
        return CheckResult(
            "database_concurrent_access",
            False,
            f"Concurrent database check failed: {security.mask_text(str(exc))}",
        )


# ============================================================
# 3. HUNTER MODULE CHECKS
# ============================================================

@timed_check("synthetic_vacancies_generation")
async def check_synthetic_vacancies(report: VerificationReport) -> CheckResult:
    try:
        vacs = hunter.generate_synthetic_vacancies(per_query=1, seed=42)
        if not vacs:
            return CheckResult("synthetic_vacancies_generation", False, "No vacancies generated")
        for v in vacs:
            assert "id" in v and v["id"].startswith("synth_")
            assert "title" in v and v["title"]
            assert "employer" in v and v["employer"]
            assert "description" in v and v["description"]
            assert v["source"] == "synthetic"
        vacs2 = hunter.generate_synthetic_vacancies(per_query=1, seed=42)
        assert [v["id"] for v in vacs] == [v["id"] for v in vacs2]
        return CheckResult(
            "synthetic_vacancies_generation",
            True,
            f"Generated {len(vacs)} synthetic vacancies, deterministic",
        )
    except Exception as e:
        return CheckResult("synthetic_vacancies_generation", False, f"Synthetic generation failed: {e}")


@timed_check("hunter_stage1_mock")
async def check_hunter_stage1_mock(report: VerificationReport) -> CheckResult:
    from unittest.mock import AsyncMock, patch
    try:
        client = AsyncMock()
        vac = {"title": "DevOps", "description": "Linux Docker Kubernetes", "employer": "Test"}

        with patch("modules.hunter._llm", new=AsyncMock(return_value={"relevant": True})):
            result = await hunter._stage1(client, vac)
            assert result is True

        with patch("modules.hunter._llm", new=AsyncMock(return_value={"relevant": False})):
            result = await hunter._stage1(client, vac)
            assert result is False

        return CheckResult("hunter_stage1_mock", True, "Stage1 returns bool correctly with mocked LLM")
    except Exception as e:
        return CheckResult("hunter_stage1_mock", False, f"Stage1 mock test failed: {e}")


@timed_check("hunter_stage2_mock")
async def check_hunter_stage2_mock(report: VerificationReport) -> CheckResult:
    from unittest.mock import AsyncMock, patch
    try:
        client = AsyncMock()
        mock_return = {
            "score": 8,
            "verdict": "Плюсы: Linux, Docker. Минусы: нет K8s.",
            "cover_letter": "Здравствуйте! Откликаюсь на позицию DevOps..."
        }

        with patch("modules.hunter._llm", new=AsyncMock(return_value=mock_return)):
            result = await hunter._stage2(
                client,
                {"title": "DevOps", "description": "Linux", "employer": "Test"},
                "resume text",
            )
            assert result["score"] == 8
            assert "Плюсы" in result["verdict"]
            assert "Здравствуйте" in result["cover_letter"]

        return CheckResult("hunter_stage2_mock", True, "Stage2 returns parsed result with mocked LLM")
    except Exception as e:
        return CheckResult("hunter_stage2_mock", False, f"Stage2 mock test failed: {e}")


@timed_check("harvest_pipeline_mock")
async def check_harvest_pipeline_mock(report: VerificationReport) -> CheckResult:
    """Exercise the adapter pipeline with synthetic vacancies and a temp DB."""
    from unittest.mock import AsyncMock, patch

    from modules.sources import Vacancy

    fake_vacancies = [
        Vacancy(
            id="hh:verify-hh-1",
            source="hh",
            title="Synthetic DevOps Engineer",
            employer="Synthetic TestCorp",
            url="https://hh.ru/vacancy/verify-hh-1",
            description="Linux, Docker, Python",
        )
    ]
    try:
        with tempfile.TemporaryDirectory(prefix="job-hunter-verify-") as temp_dir:
            db = Database(str(Path(temp_dir) / "harvest.sqlite"))
            db.init()
            with (
                patch("configs.config.HH_QUERIES", ["DevOps"]),
                patch("configs.config.MAX_VACANCIES_PER_CYCLE", 20),
                patch(
                    "modules.sources.hh.HHSource.fetch_vacancies",
                    new=AsyncMock(return_value=fake_vacancies),
                ),
                patch("modules.hunter._stage1", new=AsyncMock(return_value=True)),
                patch(
                    "modules.hunter._stage2",
                    new=AsyncMock(return_value={
                        "score": 7,
                        "verdict": "Synthetic test verdict",
                        "cover_letter": "Synthetic test cover letter",
                    }),
                ),
            ):
                added = await hunter.harvest_all_sources(db, sources=["hh"])

            assert added == 1, f"Expected one added vacancy, got {added}"
            unnotified = db.get_unnotified()
            assert len(unnotified) == 1
            assert unnotified[0]["score"] == 7
            assert unnotified[0]["verdict"] == "Synthetic test verdict"

        return CheckResult("harvest_pipeline_mock", True, "Mocked adapter harvest pipeline works")
    except Exception as exc:
        return CheckResult("harvest_pipeline_mock", False, f"Harvest pipeline failed: {security.mask_text(str(exc))}")


# ============================================================
# 4. SECURITY MODULE CHECKS
# ============================================================

@timed_check("security_scrub_payload")
async def check_security_scrub_payload(report: VerificationReport) -> CheckResult:
    try:
        payload = {
            "api_key": "sk-12345",
            "token": "Bearer abcdef",
            "nested": {
                "secret": "supersecret",
                "normal": "value"
            },
            "list": [{"password": "pwd123"}, {"key": "key456"}]
        }
        scrubbed = security.scrub_payload(payload)
        assert scrubbed["api_key"] == "[REDACTED]"
        assert scrubbed["token"] == "[REDACTED]"
        assert scrubbed["nested"]["secret"] == "[REDACTED]"
        assert scrubbed["nested"]["normal"] == "value"
        assert scrubbed["list"][0]["password"] == "[REDACTED]"
        assert scrubbed["list"][1]["key"] == "[REDACTED]"

        scrubbed_list = security.scrub_payload([{"api_key": "x"}, "plain"])
        assert scrubbed_list[0]["api_key"] == "[REDACTED]"
        assert scrubbed_list[1] == "plain"

        return CheckResult("security_scrub_payload", True, "scrub_payload masks all sensitive keys recursively")
    except Exception as e:
        return CheckResult("security_scrub_payload", False, f"Scrub payload failed: {e}")


@timed_check("security_mask_text")
async def check_security_mask_text(report: VerificationReport) -> CheckResult:
    try:
        text = "Here is my token: Bearer abc123def456 and Authorization: Basic xyz789"
        masked = security.mask_text(text)
        assert "abc123def456" not in masked
        assert "[REDACTED]" in masked
        assert "xyz789" not in masked
        assert "api_key=secret123" not in security.mask_text("api_key=secret123")
        return CheckResult("security_mask_text", True, "mask_text replaces token patterns in free text")
    except Exception as e:
        return CheckResult("security_mask_text", False, f"Mask text failed: {e}")


@timed_check("security_extract_sensitive_keys")
async def check_security_extract_keys(report: VerificationReport) -> CheckResult:
    try:
        payload = {"api_key": "x", "normal": "y", "nested": {"token": "z"}}
        keys = security.extract_sensitive_keys(payload)
        assert "api_key" in keys
        assert "token" in keys
        assert "normal" not in keys
        return CheckResult("security_extract_sensitive_keys", True, "extract_sensitive_keys finds sensitive key names")
    except Exception as e:
        return CheckResult("security_extract_sensitive_keys", False, f"Extract keys failed: {e}")


# ============================================================
# 5. LLM CONNECTIVITY CHECKS (optional)
# ============================================================

@timed_check("llm_openrouter_connectivity")
async def check_openrouter_connectivity(report: VerificationReport) -> CheckResult:
    if not config.USE_OPENROUTER:
        return CheckResult("llm_openrouter_connectivity", True, "Skipped (local provider selected)")
    if not config.OPENROUTER_API_KEY:
        return CheckResult("llm_openrouter_connectivity", False, "OPENROUTER_API_KEY is missing")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(
                f"{config.OPENROUTER_BASE_URL}/models",
                headers={"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"},
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise ValueError("OpenRouter returned an invalid models response")
        return CheckResult("llm_openrouter_connectivity", True, "OpenRouter API is reachable")
    except Exception as exc:
        return CheckResult(
            "llm_openrouter_connectivity",
            False,
            f"OpenRouter connectivity failed: {security.mask_text(str(exc))}",
        )


@timed_check("llm_ollama_connectivity")
async def check_ollama_connectivity(report: VerificationReport) -> CheckResult:
    if config.USE_OPENROUTER:
        return CheckResult("llm_ollama_connectivity", True, "Skipped (OpenRouter selected)")
    tags_url = config.OLLAMA_URL.rsplit("/api/", 1)[0] + "/api/tags"
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(tags_url)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("models", []), list):
                raise ValueError("Ollama returned an invalid models response")
            models = [str(model.get("name", "")) for model in payload.get("models", []) if isinstance(model, dict)]
        return CheckResult("llm_ollama_connectivity", True, f"Ollama reachable, models: {models}")
    except Exception as exc:
        return CheckResult(
            "llm_ollama_connectivity",
            False,
            f"Ollama not reachable: {security.mask_text(str(exc))}",
        )


@timed_check("hh_api_connectivity")
async def check_hh_api(report: VerificationReport) -> CheckResult:
    try:
        from modules.sources import get_source

        source = get_source("hh")
        async with source:
            vacancies = await source.search("DevOps", per_page=1)
        return CheckResult(
            "hh_api_connectivity",
            True,
            f"HH API reachable, returned {len(vacancies)} sample vacancies",
        )
    except Exception as exc:
        return CheckResult(
            "hh_api_connectivity",
            False,
            f"HH API unreachable: {security.mask_text(str(exc))}",
        )


# ============================================================
# 6. BOT MODULE CHECKS (no Telegram)
# ============================================================

@timed_check("bot_imports")
async def check_bot_imports(report: VerificationReport) -> CheckResult:
    try:
        import bot

        assert callable(bot.setup)
        assert callable(bot.send_pending_cards)
        assert callable(bot._format_card)
        assert callable(bot.OwnerMiddleware)
        return CheckResult("bot_imports", True, "Bot handlers and security middleware import successfully")
    except Exception as exc:
        return CheckResult(
            "bot_imports",
            False,
            f"Bot import check failed: {security.mask_text(str(exc))}",
        )


@timed_check("bot_card_formatting")
async def check_bot_card_formatting(report: VerificationReport) -> CheckResult:
    try:
        import bot

        rendered = bot._format_card({
            "id": "hh:123",
            "source": "hh",
            "title": "<script>alert(1)</script>",
            "employer": "Synthetic Corp",
            "score": 8,
            "verdict": "Synthetic verdict",
            "cover_letter": "Synthetic letter",
            "url": "https://hh.ru/vacancy/123",
        })
        assert "<script>" not in rendered
        assert "&lt;script&gt;" in rendered
        assert 'href="https://hh.ru/vacancy/123"' in rendered
        return CheckResult("bot_card_formatting", True, "HTML is escaped and source URL is validated")
    except Exception as exc:
        return CheckResult(
            "bot_card_formatting",
            False,
            f"Card formatting check failed: {security.mask_text(str(exc))}",
        )


# ============================================================
# 7. END-TO-END INTEGRATION CHECK
# ============================================================

@timed_check("e2e_pipeline_dry_run")
async def check_e2e_pipeline_dry_run(report: VerificationReport) -> CheckResult:
    """Run a fully mocked adapter pipeline against an isolated temporary database."""
    from unittest.mock import AsyncMock, patch

    from modules.sources import Vacancy

    fake_vacancies = [
        Vacancy(
            id=f"hh:{index}",
            source="hh",
            title=title,
            employer="Synthetic TestCorp",
            url=f"https://hh.ru/vacancy/{index}",
            description=description,
        )
        for index, (title, description) in enumerate(
            [
                ("DevOps Engineer", "Linux, Docker, CI/CD"),
                ("SRE", "Kubernetes, Monitoring, Python"),
                ("Platform Engineer", "AWS, Terraform, Go"),
            ],
            start=1,
        )
    ]
    try:
        with tempfile.TemporaryDirectory(prefix="job-hunter-verify-") as temp_dir:
            db = Database(str(Path(temp_dir) / "e2e.sqlite"))
            db.init()
            with (
                patch("configs.config.HH_QUERIES", ["DevOps"]),
                patch("configs.config.MAX_VACANCIES_PER_CYCLE", 20),
                patch(
                    "modules.sources.hh.HHSource.fetch_vacancies",
                    new=AsyncMock(return_value=fake_vacancies),
                ),
                patch("modules.hunter._stage1", new=AsyncMock(return_value=True)),
                patch(
                    "modules.hunter._stage2",
                    new=AsyncMock(return_value={
                        "score": 8,
                        "verdict": "Synthetic test verdict",
                        "cover_letter": "Synthetic test cover letter",
                    }),
                ),
            ):
                added = await hunter.harvest_all_sources(db, sources=["hh"])

            assert added == 3, f"Expected 3 added, got {added}"
            unnotified = db.get_unnotified()
            assert len(unnotified) == 3
            for vacancy in unnotified:
                assert vacancy["score"] == 8
                assert vacancy["verdict"] == "Synthetic test verdict"
                assert vacancy["cover_letter"] == ""
                assert vacancy["status"] == "new"

            first_id = unnotified[0]["id"]
            db.set_status(first_id, "sent")
            db.set_status(first_id, "approved")
            assert len(db.get_unnotified()) == 2
            stats = db.stats()
            assert stats["approved"] == 1
            assert stats["new"] == 2

        return CheckResult(
            "e2e_pipeline_dry_run",
            True,
            f"E2E adapter pipeline works: {added} added, status flow verified",
        )
    except Exception as exc:
        return CheckResult(
            "e2e_pipeline_dry_run",
            False,
            f"E2E pipeline failed: {security.mask_text(str(exc))}",
        )


# ============================================================
# MAIN VERIFICATION RUNNER
# ============================================================

async def run_all_verifications(include_network: bool = False) -> VerificationReport:
    """Run all verification checks."""
    report = VerificationReport()

    log.info("Starting verification suite...")

    # 1. Environment & Config
    await check_env_file(report)
    await check_required_env_vars(report)
    await check_config_loads(report)
    await check_database_path_writable(report)

    # 2. Database
    await check_database_init(report)
    await check_database_crud(report)
    await check_database_concurrent_access(report)

    # 3. Hunter
    await check_synthetic_vacancies(report)
    await check_hunter_stage1_mock(report)
    await check_hunter_stage2_mock(report)
    await check_harvest_pipeline_mock(report)

    # 4. Security
    await check_security_scrub_payload(report)
    await check_security_mask_text(report)
    await check_security_extract_keys(report)

    # 5. Network (optional)
    if include_network:
        await check_openrouter_connectivity(report)
        await check_ollama_connectivity(report)
        await check_hh_api(report)

    # 6. Bot
    await check_bot_imports(report)
    await check_bot_card_formatting(report)

    # 7. E2E
    await check_e2e_pipeline_dry_run(report)

    report.end_time = time.time()
    return report


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Job Hunter Self-Verification")
    parser.add_argument(
        "--network",
        action="store_true",
        help="Include network connectivity checks (OpenRouter, Ollama, HH)",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    parser.add_argument("--quiet", action="store_true", help="Only show summary")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.WARNING if args.quiet else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    report = asyncio.run(run_all_verifications(include_network=args.network))

    if args.json:
        print(report.to_json())
    else:
        print(report.summary())

    sys.exit(0 if report.passed else 1)


if __name__ == "__main__":
    main()