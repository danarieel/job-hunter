"""Telegram bot for the AI Career Agent (aiogram 3)."""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

if __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from modules.database import Database
import config

log = logging.getLogger(__name__)

# ── module-level singletons (initialised in setup()) ──────────────
bot_instance: Optional[Bot] = None
global_dp: Optional[Dispatcher] = None
db: Optional[Database] = None


def _main_menu() -> InlineKeyboardMarkup:
    """Main menu: status, rejected list."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📋 Статус", callback_data="menu:status")],
            [InlineKeyboardButton(text="❌ Отклонённые", callback_data="menu:rejected")],
        ]
    )


def _vacancy_keyboard(vid: str) -> InlineKeyboardMarkup:
    """Buttons: Approve and Skip for a given vacancy id."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{vid}"),
                InlineKeyboardButton(text="⏭️ Скип", callback_data=f"skip:{vid}"),
            ]
        ]
    )


def _format_card(v: dict) -> str:
    """Human-readable card text for a vacancy."""
    source = v.get("source", "")
    url = v.get("url") or ""
    if source == "hh":
        url = f"https://hh.ru/vacancy/{v.get('id', '')}"
        link_label = "Открыть на hh.ru"
    elif source == "telegram":
        link_label = "Открыть в Telegram"
        if not url:
            url = "#"
    else:
        link_label = "Демо-вакансия (пример)"
        url = "#"

    lines = [
        f"<b>{v.get('title', '')}</b>",
        f"Компания: {v.get('employer', '')}",
        f"Оценка: {v.get('score', 0)}/10",
        f"Вердикт: {v.get('verdict', '-')}",
        "",
        f"<a href='{url}'>{link_label}</a>",
        "",
        "Сопроводительное письмо:",
        v.get("cover_letter", "-"),
    ]
    return "\n".join(lines)


def register_handlers(dispatcher: Dispatcher) -> None:
    """Register all message/callback handlers on the dispatcher."""

    @dispatcher.message(Command("start"))
    async def cmd_start(m: types.Message):
        # remember this chat so the bot can deliver cards here later
        if db:
            try:
                db.set_setting("chat_id", str(m.chat.id))
            except Exception:
                pass
        await m.answer(
            "Привет! Я Job Hunter — бот, который присылает актуальные вакансии с письмами.\n"
            "Используй /help для списка команд.",
            parse_mode="HTML",
            reply_markup=_main_menu(),
        )

    @dispatcher.message(Command("help"))
    async def cmd_help(m: types.Message):
        await m.answer(
            "<b>Job Hunter — команды</b>\n"
            "/start — приветствие и сохранение чата\n"
            "/help — это сообщение\n"
            "/status — список текущих вакансий (new/sent)\n"
            "/rejected — последние отклонённые вакансии с причинами\n"
            "/stats — статистика базы (new/sent/approved/skipped/rejected)\n"
            "/approve <id> — пометить вакансию как одобренную\n"
            "/skip <id> — пропустить вакансию\n\n"
            "В карточках вакансий доступны кнопки:\n"
            "✅ Одобрить — подтвердить интерес\n"
            "⏭️ Скип — убрать из очереди\n",
            parse_mode="HTML",
            reply_markup=_main_menu(),
        )

    @dispatcher.message(Command("status"))
    async def cmd_status(m: types.Message):
        if not db:
            await m.answer("База данных не инициализирована.")
            return
        rows = db.get_pending()
        if not rows:
            await m.answer("Новых вакансий нет.")
            return
        text = "Текущие вакансии (status=new):\n"
        for r in rows[:10]:
            text += f"- ID {r['id']} | {r['title']} | {r['employer']} | score={r['score']}\n"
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
        db.set_status(parts[1], "approved")
        await m.answer(f"Вакансия {parts[1]} → <b>approved</b>", parse_mode="HTML")

    @dispatcher.message(Command("skip"))
    async def cmd_skip(m: types.Message):
        parts = m.text.split()
        if len(parts) < 2:
            await m.answer("Укажи ID: /skip <id>")
            return
        if not db:
            await m.answer("База данных не инициализирована.")
            return
        db.set_status(parts[1], "skipped")
        await m.answer(f"Вакансия {parts[1]} → <b>skipped</b>", parse_mode="HTML")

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
            score = r["score"] if r["score"] is not None else "—"
            reason = r["reason"] or "?"
            text += f"- ID {r['id']} | {r['title']} | {r['employer']} | score={score} | reason={reason}\n"
        await m.answer(text, parse_mode="HTML")

    @dispatcher.callback_query(F.data.startswith("menu:"))
    async def on_menu(q: types.CallbackQuery):
        action = q.data.split(":", 1)[1]
        if not db:
            await q.answer("Ошибка БД", show_alert=True)
            return
        if action == "status":
            rows = db.get_pending()
            if not rows:
                await q.message.edit_text("Новых вакансий нет.", reply_markup=_main_menu())
            else:
                text = "Текущие вакансии (new/sent):\n"
                for r in rows[:10]:
                    text += f"- ID {r['id']} | {r['title']} | {r['employer']} | score={r['score']}\n"
                await q.message.edit_text(text, reply_markup=_main_menu())
        elif action == "rejected":
            rows = db.get_rejected(limit=20)
            if not rows:
                await q.message.edit_text("Отклонённых вакансий пока нет.", reply_markup=_main_menu())
            else:
                text = "Последние 20 отклонённых:\n"
                for r in rows:
                    score = r["score"] if r["score"] is not None else "—"
                    text += f"- ID {r['id']} | {r['title']} | {r['employer']} | score={score} | reason={r['reason']}\n"
                await q.message.edit_text(text, reply_markup=_main_menu())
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
                f"✅ Вакансия <b>одобрена</b> (ID {vid}).", parse_mode="HTML"
            )
        except Exception:
            pass
        await q.answer("Одобрено")

    @dispatcher.callback_query(F.data.startswith("skip:"))
    async def on_skip(q: types.CallbackQuery):
        vid = q.data.split(":", 1)[1]
        if not db:
            await q.answer("Ошибка БД", show_alert=True)
            return
        db.set_status(vid, "skipped")
        try:
            await q.message.edit_text(
                f"⏭️ Вакансия <b>пропущена</b> (ID {vid}).", parse_mode="HTML"
            )
        except Exception:
            pass
        await q.answer("Скип")


async def send_pending_cards() -> int:
    """Send all 'new' vacancies to the saved chat_id (fallback to config.TELEGRAM_CHAT_ID)."""
    if not db or not bot_instance:
        return 0
    target = db.get_setting("chat_id") or config.TELEGRAM_CHAT_ID
    rows = db.get_unnotified()
    sent = 0
    for r in rows:
        try:
            await bot_instance.send_message(
                chat_id=target,
                text=_format_card(dict(r)),
                parse_mode="HTML",
                reply_markup=_vacancy_keyboard(r["id"]),
            )
            db.set_status(str(r["id"]), "sent")
            sent += 1
        except Exception as e:
            log.warning("Failed to send card %s: %s", r["id"], e)
    return sent


def setup(bot: Bot, dispatcher: Dispatcher, database: Database) -> None:
    global bot_instance, global_dp, db
    bot_instance = bot
    global_dp = dispatcher
    db = database
    register_handlers(dispatcher)
    log.info("Bot dispatcher configured.")
