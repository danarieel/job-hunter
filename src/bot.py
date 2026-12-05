"""Telegram bot for the AI Career Agent (aiogram 3)."""
from __future__ import annotations

import asyncio
import html
import logging
import sys
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

import httpx

if __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from aiogram import BaseMiddleware, Bot, Dispatcher, F, types
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from configs import config
from modules import hunter
from modules.database import Database
from modules.security import mask_text

log = logging.getLogger(__name__)

# ── module-level singletons (initialised in setup()) ──────────────
bot_instance: Optional[Bot] = None
global_dp: Optional[Dispatcher] = None
db: Optional[Database] = None

# user_id -> vacancy_id awaiting a manual rejection comment
pending_reject_comment: dict[int, str] = {}

# current source mode for filtering (global default; can be overridden per user)
current_source_mode: str = "all"
_send_lock = asyncio.Lock()
SOURCE_MODES = {"all": "Все", "hh": "HH", "telegram": "Telegram", "synthetic": "Синтетика"}

def _filter_by_source(rows: list, source: str) -> list[dict]:
    # sqlite3.Row has no .get(); normalise to dicts so handlers can use mapping access.
    converted = [r if isinstance(r, dict) else dict(r) for r in rows]
    if source == "all":
        return converted
    return [r for r in converted if (r.get("source") or "") == source]


def _esc(value: object) -> str:
    """Escape untrusted values for Telegram HTML parse mode."""
    return html.escape(str(value if value is not None else ""), quote=True)


def _esc_limited(value: object, max_length: int) -> str:
    """Escape and bound a Telegram text fragment without cutting an HTML entity."""
    escaped = _esc(value)
    if len(escaped) <= max_length:
        return escaped
    prefix = escaped[:max_length]
    ampersand = prefix.rfind("&")
    semicolon = prefix.rfind(";")
    if ampersand > semicolon:
        prefix = prefix[:ampersand]
    return prefix + "…"


def _safe_url(value: object, source: str) -> str:
    """Accept only HTTPS vacancy URLs on known source domains."""
    if not isinstance(value, str) or not value or any(ord(char) < 32 for char in value):
        return ""
    allowed_hosts = {
        "hh": {"hh.ru", "www.hh.ru"},
        "telegram": {"t.me", "www.t.me"},
        "habr": {"career.habr.com", "habr.com", "www.habr.com"},
    }
    try:
        parsed = urlsplit(value.strip())
        host = (parsed.hostname or "").casefold()
        if (
            parsed.scheme.casefold() != "https"
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or host not in allowed_hosts.get(source, set())
            or parsed.port not in (None, 443)
            or any(char.isspace() for char in value)
        ):
            return ""
    except ValueError:
        return ""
    return value.strip()


def _is_allowed_chat(chat_id: int, chat_type: object) -> bool:
    """Allow only the configured positive private-chat ID."""
    try:
        owner_chat_id = int(config.TELEGRAM_CHAT_ID)
    except (TypeError, ValueError):
        return False
    normalized_type = getattr(chat_type, "value", chat_type)
    return owner_chat_id > 0 and normalized_type == "private" and chat_id == owner_chat_id


class OwnerMiddleware(BaseMiddleware):
    """Reject all Telegram updates except those from the configured owner chat."""

    async def __call__(self, handler, event, data):
        chat = getattr(event, "chat", None)
        if chat is None and isinstance(event, types.CallbackQuery) and event.message:
            chat = event.message.chat
        if chat is None or not _is_allowed_chat(chat.id, chat.type):
            if isinstance(event, types.CallbackQuery):
                await event.answer("Доступ запрещён.", show_alert=True)
            elif isinstance(event, types.Message):
                await event.answer("Доступ запрещён.")
            return None
        return await handler(event, data)



def _score_value(value: object) -> int | None:
    """Return a validated vacancy score in the supported 0-10 range."""
    if isinstance(value, bool):
        return None
    try:
        score = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return score if 0 <= score <= 10 else None
def _short(s: str, n: int = 160) -> str:
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[:n] + "…"


def _main_menu() -> InlineKeyboardMarkup:
    """Main menu with all sections."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📋 Вакансии", callback_data="menu:vacancies")],
            [
                InlineKeyboardButton(text="🔎 HH", callback_data="menu:source:hh"),
                InlineKeyboardButton(text="💬 Telegram", callback_data="menu:source:telegram"),
                InlineKeyboardButton(text="🔄 Все", callback_data="menu:source:all"),
            ],
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="menu:stats"),
                InlineKeyboardButton(text="❌ Отклонённые", callback_data="menu:rejected"),
            ],
            [
                InlineKeyboardButton(text="🤖 AI-чат", callback_data="menu:ai"),
                InlineKeyboardButton(text="⚙️ Настройки", callback_data="menu:settings"),
            ],
            [InlineKeyboardButton(text="📖 Помощь и гайд", callback_data="menu:help")],
        ]
    )


def _vacancies_menu() -> InlineKeyboardMarkup:
    """Submenu for vacancy actions."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📋 Список (new/sent)", callback_data="menu:status")],
            [InlineKeyboardButton(text="🔍 Поиск по ключевым словам", callback_data="menu:search")],
            [InlineKeyboardButton(text="🎯 По score (топ)", callback_data="menu:top")],
            [InlineKeyboardButton(text="🔄 Обновить сейчас", callback_data="menu:harvest")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]
    )


def _settings_menu() -> InlineKeyboardMarkup:
    """Settings submenu."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👤 Моё резюме", callback_data="menu:settings:resume")],
            [InlineKeyboardButton(text="🔑 API / Токены", callback_data="menu:settings:tokens")],
            [InlineKeyboardButton(text="📡 Источники (TG каналы)", callback_data="menu:settings:sources")],
            [InlineKeyboardButton(text="⏱ Интервал сбора", callback_data="menu:settings:interval")],
            [InlineKeyboardButton(text="🔔 Уведомления", callback_data="menu:settings:notify")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]
    )


def _help_menu() -> InlineKeyboardMarkup:
    """Help/guide submenu."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Быстрый старт", callback_data="menu:help:quickstart")],
            [InlineKeyboardButton(text="🎯 Как работают оценки", callback_data="menu:help:scoring")],
            [InlineKeyboardButton(text="💬 AI-чат — примеры", callback_data="menu:help:ai")],
            [InlineKeyboardButton(text="🚫 Отклонение с комментарием", callback_data="menu:help:reject")],
            [InlineKeyboardButton(text="⚙️ Настройка .env", callback_data="menu:help:env")],
            [InlineKeyboardButton(text="🐛 Решение проблем", callback_data="menu:help:troubleshoot")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]
    )


def _back_to_main() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ В главное меню", callback_data="menu:main")]]
    )


def _vacancy_keyboard(vid: str) -> InlineKeyboardMarkup:
    """Buttons: Approve, Skip, Reject-with-comment for a given vacancy id."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{vid}"),
                InlineKeyboardButton(text="⏭️ Скип", callback_data=f"skip:{vid}"),
            ],
            [
                InlineKeyboardButton(text="🚫 Отклонить", callback_data=f"reject:{vid}"),
            ],
        ]
    )


def _format_card(v: dict) -> str:
    """Build an escaped Telegram HTML card with a validated source URL."""
    source = str(v.get("source") or "")
    raw_url = v.get("url") or ""
    if source == "hh":
        url = _safe_url(raw_url, source)
        if not url:
            vacancy_id = str(v.get("id") or "")
            if vacancy_id.startswith("hh:"):
                vacancy_id = vacancy_id[3:]
            if vacancy_id.isdecimal():
                url = f"https://hh.ru/vacancy/{vacancy_id}"
        link_label = "Открыть на hh.ru"
        src_badge = "🔵 HH"
    elif source == "telegram":
        url = _safe_url(raw_url, source)
        link_label = "Открыть в Telegram"
        src_badge = "🟢 Telegram"
    elif source == "habr":
        url = _safe_url(raw_url, source)
        link_label = "Открыть на Habr Career"
        src_badge = "🟣 Habr"
    else:
        url = ""
        link_label = "Ссылка"
        src_badge = ""

    if isinstance(url, str) and len(_esc(url)) > 700:
        url = ""

    score = _score_value(v.get("score"))
    if score is None:
        score = "—"

    if isinstance(score, int) and score >= 9:
        score_emoji = "🟢"
    elif isinstance(score, int) and score >= 7:
        score_emoji = "🟡"
    elif isinstance(score, int) and score >= 5:
        score_emoji = "🟠"
    else:
        score_emoji = "🔴"

    lines = [
        f"<b>{_esc_limited(v.get('title', ''), 250)}</b> {src_badge}",
        f"🏢 {_esc_limited(v.get('employer', ''), 150)}",
        f"{score_emoji} <b>Оценка:</b> {score}/10",
        f"💬 <b>Вердикт:</b> {_esc_limited(v.get('verdict') or '—', 700)}",
        "",
    ]
    if url:
        lines.append(f'<a href="{_esc(url)}">{_esc(link_label)}</a>')
    lines.extend([
        "",
        "📝 <b>Сопроводительное письмо:</b>",
        _esc_limited(v.get("cover_letter") or "—", 1_000),
    ])
    return "\n".join(lines)


async def _generate_cover_letter(vacancy: dict) -> str:
    """Generate a personalised cover letter for an approved vacancy via the LLM.

    Runs the deep evaluation (stage 2) on demand, so the LLM is only spent for
    vacancies the user actually approved — not for every harvested vacancy.
    Returns the cover letter text (empty string on failure).
    """
    if not vacancy:
        return ""
    try:
        resume_text = (
            await hunter._fetch_resume_text(config.RESUME_URL)
            if config.RESUME_URL
            else config.RESUME_TEXT
        )
        async with httpx.AsyncClient() as client:
            result = await hunter._stage2(client, vacancy, resume=resume_text)
        return (result or {}).get("cover_letter") or ""
    except Exception as e:
        log.warning("Cover letter generation failed: %s", mask_text(str(e)))
        return ""


def register_handlers(dispatcher: Dispatcher) -> None:
    """Register all message/callback handlers on the dispatcher."""

    @dispatcher.message(Command("start"))
    async def cmd_start(m: types.Message):
        await m.answer(
            "Привет! Я Job Hunter — бот, который присылает актуальные вакансии с письмами.\n"
            "Используй /help для списка команд.",
            parse_mode="HTML",
            reply_markup=_main_menu(),
        )

    @dispatcher.message(Command("help"))
    async def cmd_help(m: types.Message):
        await m.answer(
            "<b>Job Hunter — команды</b>\n\n"
            "Основное:\n"
            "/start — приветствие\n"
            "/help — это сообщение\n"
            "/status — текущие вакансии (с учётом фильтра)\n"
            "/stats — статистика базы\n"
            "/rejected — последние отклонённые вакансии с причинами\n"
            "/approve &lt;id&gt; — пометить вакансию как одобренную\n"
            "/skip &lt;id&gt; — пропустить вакансию\n\n"
            "Меню (кнопки снизу):\n"
            "• 📋 Статус — список вакансий\n"
            "• 🔎 HH — только вакансии с hh.ru\n"
            "• 💬 Telegram — только вакансии из Telegram-каналов\n"
            "• 📊 Статистика — цифры по базе\n"
            "• ❌ Отклонённые — последние отказы\n"
            "• 💬 AI-чат — задайте вопрос о вакансиях (например: \"есть ли что-то по Python?\").\n\n"
            "В карточках вакансий доступны кнопки:\n"
            "✅ Одобрить — подтвердить интерес\n"
            "⏭️ Скип — убрать из очереди\n"
            "🚫 Отклонить — перейти в отказ с комментарием\n",
            parse_mode="HTML",
            reply_markup=_main_menu(),
        )

    @dispatcher.message(Command("status"))
    async def cmd_status(m: types.Message):
        if not db:
            await m.answer("База данных не инициализирована.")
            return
        rows = db.get_pending()
        rows = _filter_by_source(rows, current_source_mode)
        if not rows:
            mode_name = SOURCE_MODES.get(current_source_mode, current_source_mode)
            await m.answer(f"Новых вакансий нет (фильтр: {mode_name}).")
            return
        mode_name = SOURCE_MODES.get(current_source_mode, current_source_mode)
        text = f"<b>Текущие вакансии (new/sent) — фильтр: {mode_name}</b>"
        for r in rows[:10]:
            vid = _esc(str(r["id"]))
            title = _esc(r["title"])
            employer = _esc(r["employer"])
            score = _score_value(r["score"])
            verdict = _esc(r["verdict"] or "—")
            cl = _esc(_short(r["cover_letter"] or "", 160))
            url = _esc(_safe_url(r["url"], r.get("source", "")))
            src = r.get("source", "")
            src_badge = f" [{_esc(src)}]" if src else ""
            text += (
                f"\n\n• <b>{title}</b>{src_badge} — {employer} (score={score if score is not None else '—'})"
                f"\n  ID: {vid}"
                f"\n  Вердикт: {verdict}"
                f"\n  Письмо: {cl}"
            )
            if url:
                text += f'\n  <a href="{url}">Ссылка</a>'
        await m.answer(text, parse_mode="HTML")

    @dispatcher.message(Command("stats"))
    async def cmd_stats(m: types.Message):
        if not db:
            await m.answer("База данных не инициализирована.")
            return
        st = db.stats()
        text = "Статистика базы:\n"
        for status, count in st.items():
            text += f"  {status}: {count}\n"
        rejected_count = len(db.get_rejected(limit=1000))
        text += f"  rejected (total): {rejected_count}"
        await m.answer(text, parse_mode="HTML")

    @dispatcher.message(Command("approve"))
    async def cmd_approve(m: types.Message):
        parts = m.text.split()
        if len(parts) < 2:
            await m.answer("Укажи ID: /approve <id>")
            return
        if not db:
            await m.answer("База данных не инициализирована.")
            return
        if not db.set_status(parts[1], "approved"):
            await m.answer("Вакансия не найдена.")
            return
        await m.answer(f"Вакансия {_esc(parts[1])} → <b>approved</b>", parse_mode="HTML")
        # Generate personalised cover letter on approval (deep eval on demand)
        vac = db.get_vacancy_by_id(parts[1]) if hasattr(db, "get_vacancy_by_id") else None
        if vac is not None:
            letter = await _generate_cover_letter(dict(vac))
            if letter:
                db.set_cover_letter(parts[1], letter)
                await m.answer(
                    f"📝 <b>Сопроводительное письмо</b> (ID {_esc(parts[1])}):\n\n{_esc(letter)}",
                    parse_mode="HTML",
                )

    @dispatcher.message(Command("skip"))
    async def cmd_skip(m: types.Message):
        parts = m.text.split()
        if len(parts) < 2:
            await m.answer("Укажи ID: /skip <id>")
            return
        if not db:
            await m.answer("База данных не инициализирована.")
            return
        if not db.set_status(parts[1], "skipped"):
            await m.answer("Вакансия не найдена.")
            return
        await m.answer(f"Вакансия {_esc(parts[1])} → <b>skipped</b>", parse_mode="HTML")

    @dispatcher.message(Command("menu"))
    async def cmd_menu(m: types.Message):
        await m.answer(
            "🏠 <b>Главное меню Job Hunter</b>\n\n"
            "Выберите раздел ниже 👇",
            parse_mode="HTML",
            reply_markup=_main_menu(),
        )

    @dispatcher.message(Command("search"))
    async def cmd_search(m: types.Message):
        parts = m.text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await m.answer("Укажи слово: /search python")
            return
        if not db:
            await m.answer("База данных не инициализирована.")
            return
        q = parts[1].strip().lower()
        rows = db.get_pending()
        rows = _filter_by_source(rows, current_source_mode)
        found = [
            r for r in rows
            if q in (r.get("title") or "").lower()
            or q in (r.get("employer") or "").lower()
            or q in (r.get("description") or "").lower()
        ]
        if not found:
            await m.answer(f"🔍 По запросу «{q}» ничего не найдено.")
            return
        text = f"🔍 <b>Найдено по запросу «{_esc(q)}»:</b>"
        for r in found[:10]:
            url = _esc(_safe_url(r.get("url"), r.get("source", "")))
            score = _score_value(r["score"])
            score_text = str(score) if score is not None else "—"
            text += (
                f"\n\n• <b>{_esc(r['title'])}</b> [{_esc(r.get('source', ''))}] — {_esc(r['employer'])}\n"
                f"  score={score_text} · ID: <code>{_esc(str(r['id']))}</code>"
            )
            if url:
                text += f'\n  <a href="{url}">Ссылка</a>'
        await m.answer(text, parse_mode="HTML")

    @dispatcher.message(Command("rejected"))
    async def cmd_rejected(m: types.Message):
        if not db:
            await m.answer("База данных не инициализирована.")
            return
        rows = db.get_rejected(limit=20)
        if not rows:
            await m.answer("Отклонённых вакансий пока нет.")
            return
        text = "Последние 20 отклонённых вакансий:\n"
        for r in rows:
            score = _score_value(r["score"])
            reason = r["reason"] or "?"
            score_text = str(score) if score is not None else "—"
            text += (
                f"- ID {_esc(r['id'])} | {_esc(r['title'])} | {_esc(r['employer'])}"
                f" | score={score_text} | reason={_esc(reason)}\n"
            )
        await m.answer(text, parse_mode="HTML")

    @dispatcher.callback_query(F.data.startswith("menu:"))
    async def on_menu(q: types.CallbackQuery):
        global current_source_mode
        action = q.data.split(":", 1)[1]
        if not db:
            await q.answer("Ошибка БД", show_alert=True)
            return

        # ---- main menu ----
        if action == "main":
            await q.message.edit_text(
                "🏠 <b>Главное меню Job Hunter</b>\n\n"
                "Выберите раздел ниже 👇",
                parse_mode="HTML",
                reply_markup=_main_menu(),
            )
            await q.answer()
            return

        # ---- vacancies submenu ----
        if action == "vacancies":
            await q.message.edit_text(
                "📋 <b>Вакансии</b>\n\n"
                "Список, поиск по словам, топ по оценке и запуск сбора вручную.",
                parse_mode="HTML",
                reply_markup=_vacancies_menu(),
            )
            await q.answer()
            return

        if action == "search":
            await q.message.edit_text(
                "🔍 <b>Поиск по ключевым словам</b>\n\n"
                "Отправьте команду:\n"
                "<code>/search python</code>\n"
                "<code>/search devops</code>",
                parse_mode="HTML",
                reply_markup=_back_to_main(),
            )
            await q.answer()
            return

        if action == "top":
            rows = _filter_by_source(db.get_pending(), current_source_mode)
            rows = sorted(rows, key=lambda r: (_score_value(r["score"]) or 0), reverse=True)[:7]
            if not rows:
                await q.message.edit_text("🎯 Вакансий пока нет.", reply_markup=_back_to_main())
                await q.answer()
                return
            text = "🎯 <b>Топ вакансий по score</b>"
            for r in rows:
                url = _esc(_safe_url(r["url"], r.get("source", "")))
                score = _score_value(r["score"])
                score_text = str(score) if score is not None else "—"
                vacancy_id = _esc(str(r["id"]))
                line = (
                    f"\n\n<b>{_esc(r['title'])}</b> [{_esc(r.get('source', ''))}] — "
                    f"{_esc(r['employer'])}\n"
                    f"  Оценка: {score_text}/10 · ID: <code>{vacancy_id}</code>"
                )
                if url:
                    line += f'\n  <a href="{url}">Ссылка</a>'
                text += line
            await q.message.edit_text(text, parse_mode="HTML", reply_markup=_back_to_main())
            await q.answer()
            return

        if action == "harvest":
            await q.answer("Запускаю сбор вакансий…")
            await q.message.edit_text(
                "🔄 <b>Сбор запущен</b>\n\n"
                "Бот собирает вакансии и пришлёт карточки в чат (1–3 мин).",
                parse_mode="HTML",
                reply_markup=_back_to_main(),
            )
            asyncio.create_task(_manual_harvest(q.message.chat.id))
            return

        # ---- source filter ----
        if action.startswith("source:"):
            mode = action.split(":", 1)[1]
            if mode not in SOURCE_MODES:
                await q.answer("Неизвестный режим", show_alert=True)
                return
            current_source_mode = mode
            label = SOURCE_MODES[mode]
            rows = _filter_by_source(db.get_pending(), mode)
            if not rows:
                await q.message.edit_text(
                    f"<b>Фильтр:</b> {label}\n\nНовых вакансий нет.",
                    parse_mode="HTML",
                    reply_markup=_main_menu(),
                )
            else:
                text = f"<b>Вакансии — фильтр: {label}</b>"
                for r in rows[:10]:
                    vid = _esc(str(r["id"]))
                    title = _esc(r["title"])
                    employer = _esc(r["employer"])
                    score = _score_value(r["score"])
                    verdict = _esc(r["verdict"] or "—")
                    cl = _esc(_short(r["cover_letter"] or "", 160))
                    url = _esc(_safe_url(r["url"], r.get("source", "")))
                    src = r.get("source", "")
                    text += (
                        f"\n\n• <b>{title}</b> [{_esc(src)}] — {employer} (score={score if score is not None else '—'})"
                        f"\n  ID: {vid}"
                        f"\n  Вердикт: {verdict}"
                        f"\n  Письмо: {cl}"
                    )
                    if url:
                        text += f'\n  <a href="{url}">Ссылка</a>'
                await q.message.edit_text(
                    text, parse_mode="HTML", reply_markup=_main_menu()
                )
            await q.answer(f"Режим: {label}")
            return

        # ---- status ----
        if action == "status":
            rows = _filter_by_source(db.get_pending(), current_source_mode)
            label = SOURCE_MODES.get(current_source_mode, current_source_mode)
            if not rows:
                await q.message.edit_text(
                    f"Новых вакансий нет (фильтр: {label}).",
                    reply_markup=_main_menu(),
                )
            else:
                text = f"<b>Текущие вакансии (new/sent) — фильтр: {label}</b>"
                for r in rows[:10]:
                    vid = _esc(str(r["id"]))
                    title = _esc(r["title"])
                    employer = _esc(r["employer"])
                    score = _score_value(r["score"])
                    verdict = _esc(r["verdict"] or "—")
                    cl = _esc(_short(r["cover_letter"] or "", 160))
                    url = _esc(_safe_url(r["url"], r.get("source", "")))
                    src = r.get("source", "")
                    text += (
                        f"\n\n• <b>{title}</b> [{_esc(src)}] — {employer} (score={score if score is not None else '—'})"
                        f"\n  ID: {vid}"
                        f"\n  Вердикт: {verdict}"
                        f"\n  Письмо: {cl}"
                    )
                    if url:
                        text += f'\n  <a href="{url}">Ссылка</a>'
                await q.message.edit_text(
                    text, parse_mode="HTML", reply_markup=_main_menu()
                )
            await q.answer()
            return

        # ---- stats ----
        if action == "stats":
            st = db.stats()
            text = "<b>Статистика базы:</b>\n" + "\n".join(
                f"  {s}: {c}" for s, c in st.items()
            )
            text += f"\n  rejected (total): {len(db.get_rejected(limit=1000))}"
            await q.message.edit_text(text, parse_mode="HTML", reply_markup=_main_menu())
            await q.answer()
            return

        # ---- rejected ----
        if action == "rejected":
            rows = db.get_rejected(limit=20)
            if not rows:
                await q.message.edit_text("Отклонённых вакансий пока нет.", reply_markup=_main_menu())
            else:
                text = "Последние 20 отклонённых:\n"
                for r in rows:
                    score = _score_value(r["score"])
                    score_text = str(score) if score is not None else "—"
                    text += (
                        f"- ID {_esc(r['id'])} | {_esc(r['title'])} | {_esc(r['employer'])}"
                        f" | score={score_text} | reason={_esc(r['reason'])}\n"
                    )
                await q.message.edit_text(text, reply_markup=_main_menu())
            await q.answer()
            return

        # ---- AI chat prompt ----
        if action == "ai":
            await q.message.edit_text(
                "💬 <b>AI-чат</b>\n\n"
                "Напишите любой вопрос о вакансиях (например: \"какие есть вакансии по Python?\"). "
                "Я подберу подходящие и дам совет.",
                parse_mode="HTML",
                reply_markup=_main_menu(),
            )
            await q.answer()
            return

        # ---- settings ----
        if action == "settings":
            await q.message.edit_text(
                "⚙️ <b>Настройки</b>\n\n"
                "Просмотр текущей конфигурации. Изменения — через <code>.env</code> "
                "и перезапуск бота.",
                parse_mode="HTML",
                reply_markup=_settings_menu(),
            )
            await q.answer()
            return

        if action == "settings:resume":
            url_status = "задан" if config.RESUME_URL else "не задан"
            resume_status = "задано" if config.RESUME_TEXT else "не задано"
            resume_length = len(config.RESUME_TEXT)
            text = (
                "👤 <b>Резюме</b>\n\n"
                f"🔗 URL: {url_status}\n"
                f"📄 Текст: {resume_status} ({resume_length} символов)\n\n"
                "Содержимое резюме не выводится в Telegram.\n\n"
                "✏️ Изменяется через <code>RESUME_URL</code> / "
                "<code>RESUME_TEXT</code> в <code>.env</code>."
            )
            await q.message.edit_text(text, parse_mode="HTML", reply_markup=_settings_menu())
            await q.answer()
            return

        if action == "settings:tokens":
            def _present(v: str) -> str:
                return "✅ задан" if v else "❌ не задан"

            text = (
                "🔑 <b>API / Токены</b>\n\n"
                f"Telegram Bot Token: {_present(config.TELEGRAM_BOT_TOKEN)}\n"
                f"Telegram Chat ID: {_present(config.TELEGRAM_CHAT_ID)}\n"
                f"Telegram Proxy: {_present(config.TELEGRAM_PROXY)}\n"
                f"OpenRouter API Key: {_present(config.OPENROUTER_API_KEY)}\n"
                f"HH Access Token: {_present(config.HH_ACCESS_TOKEN)}\n\n"
                "🔒 Значения токенов никогда не отображаются и не передаются в LLM."
            )
            await q.message.edit_text(text, parse_mode="HTML", reply_markup=_settings_menu())
            await q.answer()
            return

        if action == "settings:sources":
            channels = ", ".join(c for c in config.TG_CHANNELS if c) or "(нет)"
            text = (
                "📡 <b>Источники</b>\n\n"
                f"Telegram-каналы: <code>{_esc(channels)}</code>\n"
                "hh.ru: ✅ включён\n"
                f"TG-каналы: {'✅ включены' if config.USE_TELEGRAM_CHANNELS else '❌ выключены'}\n\n"
                "✏️ Изменяется через <code>TG_CHANNELS</code> и "
                "<code>USE_TELEGRAM_CHANNELS</code> в <code>.env</code>."
            )
            await q.message.edit_text(text, parse_mode="HTML", reply_markup=_settings_menu())
            await q.answer()
            return

        if action == "settings:interval":
            try:
                interval_seconds = int(config.HARVEST_INTERVAL)
                if interval_seconds <= 0:
                    interval_seconds = 900
            except (TypeError, ValueError):
                interval_seconds = 900
            text = (
                "⏱ <b>Интервал сбора</b>\n\n"
                f"Текущий: <b>{interval_seconds}</b> сек "
                f"(~{interval_seconds // 60} мин)\n\n"
                "✏️ Изменяется через <code>HARVEST_INTERVAL</code> в <code>.env</code>."
            )
            await q.message.edit_text(text, parse_mode="HTML", reply_markup=_settings_menu())
            await q.answer()
            return

        if action == "settings:notify":
            target_status = "задан" if config.TELEGRAM_CHAT_ID else "не задан"
            text = (
                "🔔 <b>Уведомления</b>\n\n"
                f"Приватный чат для карточек: {target_status}\n"
                "Числовой chat ID не отображается в Telegram.\n\n"
                "✏️ Chat ID задаётся через TELEGRAM_CHAT_ID в .env."
            )
            await q.message.edit_text(text, parse_mode="HTML", reply_markup=_settings_menu())
            await q.answer()
            return

        # ---- help ----
        if action == "help":
            await q.message.edit_text(
                "📖 <b>Помощь и гайд</b>\n\n"
                "Выберите тему 👇",
                parse_mode="HTML",
                reply_markup=_help_menu(),
            )
            await q.answer()
            return

        if action == "help:quickstart":
            await q.message.edit_text(
                "🚀 <b>Быстрый старт</b>\n\n"
                "1. Запустите: <code>python main.py</code>\n"
                "2. Укажите положительный приватный TELEGRAM_CHAT_ID в .env.\n"
                "3. Бот сразу соберёт вакансии и пришлёт карточки.\n"
                "4. В карточке: ✅ Одобрить · ⏭️ Скип · 🚫 Отклонить\n"
                "5. 🚫 Отклонить → напишите причину одним сообщением.\n"
                "6. 📊 /status · /stats · 🤖 AI-чат — просто напишите вопрос в чат.",
                parse_mode="HTML",
                reply_markup=_help_menu(),
            )
            await q.answer()
            return

        if action == "help:scoring":
            await q.message.edit_text(
                "🎯 <b>Как работают оценки</b>\n\n"
                "<b>Этап 1 — фильтр:</b> отсекает не-IT, продажи, "
                "senior/lead с опытом &gt;3–4 лет.\n\n"
                "<b>Этап 2 — глубокая оценка (1–10):</b>\n"
                "• 9–10 — идеальное совпадение\n"
                "• 7–8 — сильное совпадение\n"
                "• 5–6 — частичное\n"
                "• 1–4 — не подходит\n\n"
                "Порог: <code>SCORE_THRESHOLD</code> (по умолчанию 7).\n"
                "Отклонённые — в /rejected.",
                parse_mode="HTML",
                reply_markup=_help_menu(),
            )
            await q.answer()
            return

        if action == "help:ai":
            await q.message.edit_text(
                "🤖 <b>AI-чат — примеры</b>\n\n"
                "Просто напишите вопрос в чат (без команд):\n\n"
                "• «есть ли вакансии по Python?»\n"
                "• «какие вакансии с удалёнкой и score выше 8?»\n"
                "• «сравни топ-3 вакансии по моему стеку»\n"
                "• «что подтянуть, чтобы подходить лучше?»\n\n"
                "AI использует только реальные вакансии и ваше резюме.",
                parse_mode="HTML",
                reply_markup=_help_menu(),
            )
            await q.answer()
            return

        if action == "help:reject":
            await q.message.edit_text(
                "🚫 <b>Отклонение с комментарием</b>\n\n"
                "1. На карточке нажмите 🚫 Отклонить.\n"
                "2. Напишите причину одним сообщением:\n"
                "   «требуют 5 лет опыта, у меня 2»\n"
                "   «нет Kubernetes в стеке»\n"
                "3. Вакансия уйдёт в /rejected, комментарий — в обратную связь.\n\n"
                "🧠 Модель учитывает ваши отзывы в следующих оценках.",
                parse_mode="HTML",
                reply_markup=_help_menu(),
            )
            await q.answer()
            return

        if action == "help:env":
            await q.message.edit_text(
                "⚙️ <b>Настройка .env</b>\n\n"
                "Обязательные:\n"
                "<code>TELEGRAM_BOT_TOKEN</code> — токен бота\n"
                "<code>TELEGRAM_CHAT_ID</code> — ваш chat_id\n\n"
                "Полезные:\n"
                "<code>TELEGRAM_PROXY</code> — socks5/http прокси\n"
                "<code>OPENROUTER_API_KEY</code> — ключ OpenRouter\n"
                "<code>HH_ACCESS_TOKEN</code> — необязательный OAuth-токен hh.ru\n"
                "<code>HARVEST_INTERVAL</code> — интервал сбора (сек)\n"
                "<code>SCORE_THRESHOLD</code> — порог оценки\n\n"
                "🔒 Файл <code>.env</code> исключён из Git. "
                "Не вставляйте секреты в резюме или пользовательские сообщения.",
                parse_mode="HTML",
                reply_markup=_help_menu(),
            )
            await q.answer()
            return

        if action == "help:troubleshoot":
            await q.message.edit_text(
                "🐛 <b>Решение проблем</b>\n\n"
                "• <b>TelegramConflictError</b> — запущено несколько копий. "
                "Остановите лишний процесс через Ctrl+C или выполните "
                "<code>docker compose restart bot</code>. Оставьте один экземпляр.\n\n"
                "• <b>Карточки не приходят</b> — проверьте <code>TELEGRAM_CHAT_ID</code>, "
                "нажмите /start.\n\n"
                "• <b>Таймауты</b> — задайте <code>TELEGRAM_PROXY</code>.\n\n"
                "• <b>OpenRouter 401/429</b> — проверьте <code>OPENROUTER_API_KEY</code> и лимиты.\n\n"
                "• <b>Нет вакансий с hh</b> — проверьте доступность API, сеть и OAuth-настройки.\n\n"
                "• Диагностика: <code>python main.py --check</code>.",
                parse_mode="HTML",
                reply_markup=_help_menu(),
            )
            await q.answer()
            return

        await q.answer()

    @dispatcher.callback_query(F.data.startswith("approve:"))
    async def on_approve(q: types.CallbackQuery):
        vid = q.data.split(":", 1)[1]
        if not db:
            await q.answer("Ошибка БД", show_alert=True)
            return
        db.set_status(vid, "approved")
        try:
            await q.message.edit_text(
                f"✅ Вакансия <b>одобрена</b> (ID {_esc(vid)}).", parse_mode="HTML"
            )
        except Exception:
            pass
        await q.answer("Одобрено")
        # Deep evaluation (score/verdict/cover letter) is generated on approval
        # so the LLM is not spent on vacancies the user is not interested in.
        vac = db.get_vacancy_by_id(vid) if hasattr(db, "get_vacancy_by_id") else None
        if vac is None:
            rows = db.get_unnotified()
            vac = next((r for r in rows if str(r["id"]) == vid), None)
        if vac is None:
            return
        letter = await _generate_cover_letter(dict(vac))
        if letter:
            db.set_cover_letter(vid, letter)
            try:
                await q.message.answer(
                    f"📝 <b>Сопроводительное письмо</b> (ID {_esc(vid)}):\n\n{_esc(letter)}",
                    parse_mode="HTML",
                )
            except Exception as e:
                log.warning("Failed to deliver cover letter %s: %s", _esc(vid), mask_text(str(e)))

    @dispatcher.callback_query(F.data.startswith("skip:"))
    async def on_skip(q: types.CallbackQuery):
        vid = q.data.split(":", 1)[1]
        if not db:
            await q.answer("Ошибка БД", show_alert=True)
            return
        db.set_status(vid, "skipped")
        try:
            await q.message.edit_text(
                f"⏭️ Вакансия <b>пропущена</b> (ID {_esc(vid)}).", parse_mode="HTML"
            )
        except Exception:
            pass
        await q.answer("Скип")

    @dispatcher.callback_query(F.data.startswith("reject:"))
    async def on_reject(q: types.CallbackQuery):
        vid = q.data.split(":", 1)[1]
        if not db:
            await q.answer("Ошибка БД", show_alert=True)
            return
        uid = q.from_user.id if q.from_user else 0
        pending_reject_comment[uid] = vid
        await q.answer("Напишите причину отказа одним сообщением")
        try:
            await q.message.edit_text(
                f"🚫 Отклоняем вакансию <b>{_esc(vid)}</b>.\n"
                "Напишите <b>одним сообщением</b> причину отказа (например: "
                "\"требуется 5 лет опыта, у меня 2\", \"стек не совпадает\"). "
                "Этот комментарий будет учтён моделью при следующих оценках.",
                parse_mode="HTML",
            )
        except Exception:
            pass

    @dispatcher.message()
    async def on_free_text(m: types.Message):
        if not m.text or m.text.startswith("/"):
            return  # ignore commands (handled earlier)

        uid = m.from_user.id if m.from_user else 0
        vid = pending_reject_comment.pop(uid, None)
        if vid:
            comment = m.text.strip()
            if not comment:
                await m.answer("Пустой комментарий — попробуйте ещё раз. Жду причину отказа.")
                pending_reject_comment[uid] = vid
                return
            if db:
                db.add_feedback(vid, comment)
                moved = db.reject_vacancy(vid, reason=f"manual:{comment}")
                if moved:
                    await m.answer(
                        f"✅ Вакансия <b>{_esc(vid)}</b> отклонена. Причина сохранена и будет учтена моделью.",
                        parse_mode="HTML",
                    )
                else:
                    await m.answer("Вакансия уже обработана или не найдена.")
            else:
                await m.answer("Ошибка БД.")
            return

        # Нет ожидания комментария → AI-чат
        await _ai_chat(m)


async def _ai_chat(m: types.Message) -> None:
    """Консультационный AI-чат по вакансиям."""
    if not db or not bot_instance:
        await m.answer("AI-чат временно недоступен.")
        return

    question = (m.text or "").strip()
    if not question:
        await m.answer("Задайте вопрос по вакансиям.")
        return

    await m.answer("🤔 Думаю…")
    async with httpx.AsyncClient() as client:
        rows = db.get_pending()
        rows = _filter_by_source(rows, current_source_mode)
        rows = rows[:10]
        answer = await hunter.chat_answer(client, question, [dict(r) for r in rows])
    await m.answer(f"💬 {_esc(answer)}", parse_mode="HTML")


async def send_pending_cards() -> int:
    """Send pending vacancies to the configured private owner chat."""
    if not db or not bot_instance or not config.TELEGRAM_CHAT_ID:
        return 0
    async with _send_lock:
        rows = db.claim_unnotified()
        sent = 0
        for row in rows:
            vacancy_id = str(row["id"])
            try:
                for attempt in range(2):
                    try:
                        await bot_instance.send_message(
                            chat_id=config.TELEGRAM_CHAT_ID,
                            text=_format_card(dict(row)),
                            parse_mode="HTML",
                            reply_markup=_vacancy_keyboard(vacancy_id),
                        )
                        break
                    except TelegramRetryAfter as exc:
                        if attempt == 1:
                            raise
                        retry_after = float(exc.retry_after)
                        if retry_after >= 240:
                            raise
                        await asyncio.sleep(retry_after)
                if not db.mark_notification_sent(vacancy_id):
                    log.error(
                        "Telegram accepted card %s but its delivery state could not be finalized",
                        mask_text(vacancy_id),
                    )
                sent += 1
            except Exception as exc:
                db.release_notification_claim(vacancy_id)
                log.warning(
                    "Failed to send card %s: %s",
                    mask_text(vacancy_id),
                    mask_text(str(exc)),
                )
        return sent


async def _manual_harvest(chat_id: int) -> None:
    """Manually run a harvest cycle and notify the user via Telegram."""
    added = 0
    sent = 0
    try:
        added = await hunter.harvest(db)
        sent = await send_pending_cards()
    except Exception as e:
        log.error("Manual harvest failed: %s", mask_text(str(e)))
        try:
            await bot_instance.send_message(
                chat_id=chat_id,
                text=f"❌ Ошибка сбора: {_esc(mask_text(str(e)))}",
                parse_mode="HTML",
            )
            return
        except Exception:
            return
    try:
        await bot_instance.send_message(
            chat_id=chat_id,
            text=(
                f"✅ <b>Сбор завершён</b>\n\n"
                f"Добавлено новых: <b>{added}</b>\n"
                f"Отправлено карточек: <b>{sent}</b>\n"
                f"Источник: <code>all</code>"
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass


def setup(bot: Bot, dispatcher: Dispatcher, database: Database) -> None:
    global bot_instance, global_dp, db
    bot_instance = bot
    global_dp = dispatcher
    db = database
    dispatcher.message.outer_middleware(OwnerMiddleware())
    dispatcher.callback_query.outer_middleware(OwnerMiddleware())
    register_handlers(dispatcher)
    log.info("Bot dispatcher configured.")
