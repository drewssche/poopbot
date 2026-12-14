"""Personal confirmations for the previous day, including in group chats."""
from __future__ import annotations

import hmac
import logging
from datetime import UTC, date, datetime, timedelta

from aiogram.exceptions import TelegramAPIError
from aiogram.methods.base import TelegramMethod
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Chat, CommandMessage, Session as DaySession, SessionMessage, User
from app.services.q1_card_service import recover_question
from app.services.q1_markup import YESTERDAY_BUTTON
from app.services.restore_period_service import has_mark, lock_restore_chat
from app.services.time_service import now_in_tz
from app.services.weekly_report_card import MONTHS

logger = logging.getLogger(__name__)
PROMPT = "yesterday_prompt"
ALREADY_MARKED = "🧠 Ложная тревога! Вчера ты уже отметился."
EXPIRED = f"Этот вопрос устарел. Открой «{YESTERDAY_BUTTON}» в сегодняшнем опросе."
FALLBACK = "Открой вчерашний опрос и нажми «💩 Забыл отметиться»."


class SendPersonalReply(TelegramMethod[Message]):
    # Telegram routes this by the callback alone. With no chat_id, even an
    # older server cannot accidentally send the prompt to the entire group.
    __api_method__ = "sendMessage"
    __returning__ = Message
    ephemeral_message_parameters: dict[str, str]
    text: str
    reply_markup: InlineKeyboardMarkup


class DeletePersonalReply(TelegramMethod[bool]):
    __api_method__ = "deleteEphemeralMessage"
    __returning__ = bool
    chat_id: int
    receiver_user_id: int
    ephemeral_message_id: int


def _action(token: str, receipt: CommandMessage, choice: str) -> str:
    # Ephemeral IDs can be reused. Sign the issuance of this user's prompt
    # instead, so an old Yes can't revive a cancelled or superseded request.
    payload = (f"{PROMPT}:{receipt.chat_id}:{receipt.user_id}:{receipt.session_date}:"
               f"{receipt.message_id}:{receipt.created_at.isoformat()}:{choice}")
    signature = hmac.digest(token.encode(), payload.encode(), "sha256").hex()[:24]
    return f"q1:yesterday:{choice}:{signature}"


def yesterday_session(db: Session, chat_id: int, today: date) -> DaySession | None:
    return db.scalar(select(DaySession).where(
        DaySession.chat_id == chat_id, DaySession.session_date == today - timedelta(days=1),
        DaySession.status == "closed",
    ))


def _current_question(db: Session, cb: CallbackQuery, today: date) -> bool:
    current = db.scalar(select(DaySession).where(
        DaySession.chat_id == cb.message.chat.id, DaySession.session_date == today,
        DaySession.status == "active",
    ))
    if current is None:
        return False
    original = db.get(SessionMessage, (current.session_id, "Q1"))
    if original is None:
        return recover_question(db, current, cb.message, cb.bot.id)
    return original.message_id == cb.message.message_id


def _prepare_prompt(
    db: Session, cb: CallbackQuery, first_mark_date: date | None,
) -> tuple[SendPersonalReply | None, str | None]:
    chat_id, user_id = cb.message.chat.id, cb.from_user.id
    lock_restore_chat(db, chat_id)
    chat = db.get(Chat, chat_id)
    if not chat or not chat.is_enabled or (chat_id > 0 and chat_id != user_id):
        return None, EXPIRED
    today = now_in_tz(chat.timezone).date()
    if first_mark_date is None:
        if not _current_question(db, cb, today):
            return None, EXPIRED
    elif first_mark_date != today:
        return None, EXPIRED
    yesterday = yesterday_session(db, chat_id, today)
    if yesterday is None:
        return None, "За вчера в этом чате нет закрытого опроса."
    if has_mark(db, sess=yesterday, user_id=user_id):
        return None, ALREADY_MARKED

    # One receipt per user and local day. A manual press may reopen the
    # confirmation, but +/- and bot restarts must not repeat the reminder.
    key = (chat_id, user_id, PROMPT, today)
    receipt = db.get(CommandMessage, key)
    if receipt is not None and first_mark_date is not None:
        return None, None
    if receipt is None:
        if db.get(User, user_id) is None:
            db.add(User(user_id=user_id))
            db.flush()
        receipt = CommandMessage(chat_id=chat_id, user_id=user_id, command=PROMPT, session_date=today)
        db.add(receipt)
    receipt.message_id = cb.message.message_id
    receipt.created_at = datetime.now(UTC).replace(tzinfo=None)
    day = yesterday.session_date
    text = f"🧠 Память возвращается!\nВчера, {day.day} {MONTHS[day.month - 1]}, ты точно какал?"
    buttons = [
        InlineKeyboardButton(text=label, callback_data=_action(cb.bot.token, receipt, choice))
        for label, choice in (("💩 Точно какал", "yes"), ("🤔 Показалось", "no"))
    ]
    return SendPersonalReply(
        ephemeral_message_parameters={"callback_query_id": cb.id}, text=text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[buttons]),
    ), None


async def offer_yesterday(cb: CallbackQuery, factory, *, first_mark_date: date | None = None) -> str | None:
    automatic = first_mark_date is not None
    try:
        with factory.begin() as db:
            prompt, notice = _prepare_prompt(db, cb, first_mark_date)
        if prompt is None:
            return None if automatic else notice
        await cb.bot(prompt, request_timeout=3)
        logger.info("Yesterday prompt accepted automatic=%s", automatic)
    except Exception as exc:
        # A failed reminder is independent of today's already committed mark.
        logger.warning("Yesterday prompt unavailable automatic=%s reason=%s", automatic, type(exc).__name__)
        return FALLBACK
    return None


def consume_choice(db: Session, cb: CallbackQuery, today: date) -> str | None:
    receipt = db.get(CommandMessage, (cb.message.chat.id, cb.from_user.id, PROMPT, today))
    if not receipt or not receipt.message_id or not cb.data.isascii():
        return None
    for choice in ("yes", "no"):
        if hmac.compare_digest(cb.data, _action(cb.bot.token, receipt, choice)):
            receipt.message_id = 0
            return choice
    return None


async def dismiss_prompt(cb: CallbackQuery) -> None:
    mid = getattr(cb.message, "ephemeral_message_id", None)
    if mid is None:
        return
    try:
        await cb.bot(DeletePersonalReply(chat_id=cb.message.chat.id, receiver_user_id=cb.from_user.id,
                                         ephemeral_message_id=mid), request_timeout=3)
    except TelegramAPIError as exc:
        logger.info("Yesterday prompt already unavailable reason=%s", type(exc).__name__)
