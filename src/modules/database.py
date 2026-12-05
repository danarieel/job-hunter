"""SQLite storage for deduplication and vacancy statuses."""
from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Union

from modules.security import mask_text

PathLike = Union[str, Path]

SCHEMA = """
CREATE TABLE IF NOT EXISTS vacancies (
    id             TEXT PRIMARY KEY,
    source         TEXT NOT NULL,   -- hh | telegram
    title          TEXT NOT NULL,
    employer       TEXT NOT NULL,
    url            TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    score          INTEGER,
    verdict        TEXT,
    cover_letter  TEXT,
    status         TEXT NOT NULL DEFAULT 'new',  -- new | sent | approved | skipped
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_status ON vacancies(status);
CREATE TABLE IF NOT EXISTS rejected_vacancies (
    id             TEXT PRIMARY KEY,
    source         TEXT NOT NULL,
    title          TEXT NOT NULL,
    employer       TEXT NOT NULL,
    url            TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    score          INTEGER,
    verdict        TEXT,
    cover_letter  TEXT,
    reason         TEXT NOT NULL,  -- stage1 | stage2_score | stage2_missing
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rejected_created ON rejected_vacancies(created_at);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    vacancy_id  TEXT NOT NULL,
    comment     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedback(created_at);
"""

SCHEMA_VERSION = 3
VALID_STATUSES = {"new", "sent", "approved", "skipped"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: PathLike = "job_hunter.sqlite"):
        self._is_memory = str(path) == ":memory:"
        self._uri = self._is_memory
        self.path = (
            f"file:job_hunter_{uuid.uuid4().hex}?mode=memory&cache=shared"
            if self._is_memory
            else str(Path(path).expanduser())
        )
        self._memory_anchor = (
            sqlite3.connect(self.path, uri=True) if self._is_memory else None
        )

    def close(self) -> None:
        """Release the anchor connection used to keep an in-memory database alive."""
        if self._memory_anchor is not None:
            self._memory_anchor.close()
            self._memory_anchor = None

    @staticmethod
    def _validate_id(vacancy_id: object) -> str:
        """Validate a stable vacancy identifier before it reaches SQLite."""
        value = str("" if vacancy_id is None else vacancy_id).strip()
        if not value or len(value) > 256 or any(ord(char) < 32 for char in value):
            raise ValueError("vacancy ID must be a non-empty printable string of at most 256 characters")
        return value

    @staticmethod
    def _validate_limit(limit: int, maximum: int = 1000) -> int:
        """Validate and bound caller-controlled SQL LIMIT values."""
        if isinstance(limit, bool):
            raise ValueError("limit must be a positive integer")
        try:
            value = int(limit)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("limit must be a positive integer") from exc
        if value < 1:
            raise ValueError("limit must be a positive integer")
        return min(value, maximum)

    # ── internals ────────────────────────────────────────────────
    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if not self._is_memory:
            db_path = Path(self.path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                file_descriptor = os.open(
                    self.path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
            except FileExistsError:
                pass
            else:
                os.close(file_descriptor)
        if not self._is_memory and os.name == "posix":
            os.chmod(self.path, 0o600)
        conn = sqlite3.connect(self.path, timeout=30, uri=self._uri)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ── public API ────────────────────────────────────────────────
    def init(self) -> None:
        """Create or migrate the database without dropping existing records."""
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                raise RuntimeError(
                    f"Database schema version {version} is newer than supported version {SCHEMA_VERSION}"
                )
            if version == 0:
                conn.executescript(
                    "BEGIN IMMEDIATE;\\n"
                    + SCHEMA
                    + "\\nPRAGMA user_version = 1;\\nCOMMIT;"
                )
                version = 1
            if version == 1:
                conn.executescript(
                    "BEGIN IMMEDIATE;\\n"
                    "ALTER TABLE vacancies ADD COLUMN delivery_claimed_at TEXT;\\n"
                    "PRAGMA user_version = 2;\\n"
                    "COMMIT;"
                )
                version = 2
            if version == 2:
                conn.executescript(
                    "BEGIN IMMEDIATE;\\n"
                    "ALTER TABLE vacancies ADD COLUMN delivery_claim_token TEXT;\\n"
                    "PRAGMA user_version = 3;\\n"
                    "COMMIT;"
                )

    def claim_unnotified(
        self,
        limit: int = 20,
        lease_seconds: int = 300,
    ) -> list[sqlite3.Row]:
        """Atomically lease pending notifications across concurrent bot processes."""
        limit = self._validate_limit(limit, maximum=100)
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 1:
            raise ValueError("lease_seconds must be a positive integer")

        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expired_before = (now_dt - timedelta(seconds=lease_seconds)).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                """SELECT * FROM vacancies
                   WHERE status = 'new'
                     AND (delivery_claimed_at IS NULL OR delivery_claimed_at < ?)
                   ORDER BY score DESC
                   LIMIT ?""",
                (expired_before, limit),
            ).fetchall()
            claimed_rows = []
            for row in rows:
                claim_token = uuid.uuid4().hex
                cursor = conn.execute(
                    """UPDATE vacancies
                       SET delivery_claimed_at = ?, delivery_claim_token = ?, updated_at = ?
                       WHERE id = ? AND status = 'new'
                         AND (delivery_claimed_at IS NULL OR delivery_claimed_at < ?)""",
                    (now, claim_token, now, row["id"], expired_before),
                )
                if cursor.rowcount:
                    claimed = conn.execute(
                        "SELECT * FROM vacancies WHERE id = ?",
                        (row["id"],),
                    ).fetchone()
                    if claimed is not None:
                        claimed_rows.append(claimed)
        return claimed_rows

    def release_delivery_claim(self, vacancy_id: str, claim_token: str) -> bool:
        """Release a notification lease only when the caller still owns it."""
        vacancy_id = self._validate_id(vacancy_id)
        with self._connect() as conn:
            cursor = conn.execute(
                """UPDATE vacancies
                   SET delivery_claimed_at = NULL, delivery_claim_token = NULL, updated_at = ?
                   WHERE id = ? AND status = 'new' AND delivery_claim_token = ?""",
                (_now(), vacancy_id, claim_token),
            )
        return cursor.rowcount > 0

    def complete_delivery(self, vacancy_id: str, claim_token: str) -> bool:
        """Mark a notification sent only when the caller still owns its lease."""
        vacancy_id = self._validate_id(vacancy_id)
        with self._connect() as conn:
            cursor = conn.execute(
                """UPDATE vacancies
                   SET status = 'sent', delivery_claimed_at = NULL,
                       delivery_claim_token = NULL, updated_at = ?
                   WHERE id = ? AND status = 'new' AND delivery_claim_token = ?""",
                (_now(), vacancy_id, claim_token),
            )
        return cursor.rowcount > 0

    def backup_to(self, destination: PathLike) -> Path:
        """Create a consistent, non-overwriting SQLite backup and verify its integrity."""
        backup_path = Path(destination).expanduser().resolve()
        source_path = None if self._is_memory else Path(self.path).resolve()
        if source_path is not None and backup_path == source_path:
            raise ValueError("backup destination must differ from the database path")
        backup_path.parent.mkdir(parents=True, exist_ok=True)

        file_descriptor = os.open(
            backup_path,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
        os.close(file_descriptor)
        source = sqlite3.connect(self.path, uri=self._uri, timeout=30)
        target = sqlite3.connect(str(backup_path), timeout=30)
        try:
            source.backup(target)
            result = target.execute("PRAGMA integrity_check").fetchone()
            if result is None or result[0] != "ok":
                raise sqlite3.DatabaseError("SQLite backup integrity check failed")
        except Exception:
            target.close()
            source.close()
            backup_path.unlink(missing_ok=True)
            raise
        target.close()
        source.close()
        if os.name == "posix":
            os.chmod(backup_path, 0o600)
        return backup_path

    def is_seen(self, vacancy_id: str) -> bool:
        """Return whether an ID exists in either active or rejected vacancies."""
        vacancy_id = self._validate_id(vacancy_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM vacancies WHERE id = ?
                UNION ALL
                SELECT 1 FROM rejected_vacancies WHERE id = ?
                LIMIT 1
                """,
                (vacancy_id, vacancy_id),
            ).fetchone()
        return row is not None

    def add_vacancy(self, data: dict, status: str = "new") -> bool:
        """Atomically insert a vacancy unless its ID is already known."""
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")
        vacancy_id = self._validate_id(data.get("id"))
        now = _now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            exists = conn.execute(
                """
                SELECT 1 FROM vacancies WHERE id = ?
                UNION ALL
                SELECT 1 FROM rejected_vacancies WHERE id = ?
                LIMIT 1
                """,
                (vacancy_id, vacancy_id),
            ).fetchone()
            if exists:
                return False
            conn.execute(
                """INSERT INTO vacancies
                   (id, source, title, employer, url, description,
                    score, verdict, cover_letter, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    vacancy_id,
                    data.get("source", "hh"),
                    data.get("title", ""),
                    data.get("employer", ""),
                    data.get("url", ""),
                    data.get("description", ""),
                    data.get("score"),
                    data.get("verdict"),
                    data.get("cover_letter") or "",
                    status,
                    now,
                    now,
                ),
            )
        return True

    def add_rejected(self, data: dict, reason: str) -> bool:
        """Atomically add a rejected vacancy unless its ID is already known."""
        vacancy_id = self._validate_id(data.get("id"))
        safe_reason = mask_text(str(reason or "").strip())[:2000] or "unspecified"
        now = _now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            exists = conn.execute(
                """
                SELECT 1 FROM vacancies WHERE id = ?
                UNION ALL
                SELECT 1 FROM rejected_vacancies WHERE id = ?
                LIMIT 1
                """,
                (vacancy_id, vacancy_id),
            ).fetchone()
            if exists:
                return False
            conn.execute(
                """INSERT INTO rejected_vacancies
                   (id, source, title, employer, url, description,
                    score, verdict, cover_letter, reason, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    vacancy_id,
                    data.get("source", "hh"),
                    data.get("title", ""),
                    data.get("employer", ""),
                    data.get("url", ""),
                    data.get("description", ""),
                    data.get("score"),
                    data.get("verdict"),
                    data.get("cover_letter") or "",
                    safe_reason,
                    now,
                ),
            )
        return True

    def get_rejected(self, limit: int = 50) -> list[sqlite3.Row]:
        """List recently rejected vacancies for review."""
        limit = self._validate_limit(limit)
        with self._connect() as conn:
            return conn.execute(
                "SELECT * FROM rejected_vacancies ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()

    def get_pending(self, limit: int = 100) -> list[sqlite3.Row]:
        """List a bounded set of new or sent vacancies for status display."""
        limit = self._validate_limit(limit, maximum=500)
        with self._connect() as conn:
            return conn.execute(
                """SELECT * FROM vacancies
                   WHERE status IN ('new', 'sent')
                   ORDER BY score DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()

    def get_unnotified(self, limit: int = 20) -> list[sqlite3.Row]:
        """List a bounded batch of vacancies awaiting Telegram delivery."""
        limit = self._validate_limit(limit, maximum=100)
        with self._connect() as conn:
            return conn.execute(
                """SELECT * FROM vacancies
                   WHERE status = 'new'
                   ORDER BY score DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()

    def get_vacancy_by_id(self, vacancy_id: str):
        """Fetch a single vacancy row by id (used for on-demand cover letter generation)."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT * FROM vacancies WHERE id = ?", (vacancy_id,)
            ).fetchone()

    def set_cover_letter(self, vacancy_id: str, cover_letter: str) -> bool:
        """Update the generated cover letter for a vacancy. Returns True if updated."""
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE vacancies SET cover_letter = ?, updated_at = ? WHERE id = ?",
                (cover_letter or "", _now(), vacancy_id),
            )
            return cur.rowcount > 0

    def set_status(self, vacancy_id: str, status: str) -> bool:
        """Update a vacancy status and report whether the row existed."""
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")
        with self._connect() as conn:
            cursor = conn.execute(
                """UPDATE vacancies
                   SET status = ?, delivery_claimed_at = NULL, delivery_claim_token = NULL, updated_at = ?
                   WHERE id = ?""",
                (status, _now(), vacancy_id),
            )
            return cursor.rowcount > 0

    def stats(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS c FROM vacancies GROUP BY status"
            ).fetchall()
        return {row["status"]: row["c"] for row in rows}

    # ── settings ─────────────────────────────────────────────────────
    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

    # ── feedback (user rejection reasons) ─────────────────────────────────
    def add_feedback(self, vacancy_id: str, comment: str) -> None:
        """Store a redacted user rejection comment for model adaptation."""
        vacancy_id = self._validate_id(vacancy_id)
        safe_comment = mask_text(str(comment or "").strip())[:2000]
        if not safe_comment:
            return
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO feedback (vacancy_id, comment, created_at) VALUES (?, ?, ?)",
                (vacancy_id, safe_comment, now),
            )

    def get_recent_feedback(self, limit: int = 10) -> list[str]:
        """Return redacted recent user comments for in-context learning."""
        limit = self._validate_limit(limit, maximum=100)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT comment FROM feedback ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [mask_text(row["comment"]) for row in rows]

    def reject_vacancy(self, vacancy_id: str, reason: str) -> bool:
        """Atomically move an active vacancy to the rejected table."""
        vacancy_id = self._validate_id(vacancy_id)
        safe_reason = mask_text(str(reason or "").strip())[:2000] or "unspecified"
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM vacancies WHERE id = ?", (vacancy_id,)
            ).fetchone()
            if row is None:
                return False
            exists = conn.execute(
                "SELECT 1 FROM rejected_vacancies WHERE id = ?", (vacancy_id,)
            ).fetchone()
            if exists is not None:
                return False
            conn.execute(
                """INSERT INTO rejected_vacancies
                   (id, source, title, employer, url, description,
                    score, verdict, cover_letter, reason, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    row["id"],
                    row["source"],
                    row["title"],
                    row["employer"],
                    row["url"],
                    row["description"],
                    row["score"],
                    row["verdict"],
                    row["cover_letter"] or "",
                    safe_reason,
                    _now(),
                ),
            )
            conn.execute("DELETE FROM vacancies WHERE id = ?", (vacancy_id,))
        return True
