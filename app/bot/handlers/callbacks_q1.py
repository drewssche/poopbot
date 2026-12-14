from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import CallbackQuery
from sqlalchemy import select

from app.bot.keyboards.q1 import q1_keyboard
from app.bot.keyboards.q2 import q2_keyboard
from app.bot.yesterday import offer_yesterday
from app.db.runtime import get_session_factory
from app.db.models import CommandMessage, Session as DaySession, SessionMessage, SessionUserState
from app.db.session import db_session
from app.services.command_message_service import (
    get_any_command_message_id,
    get_command_message_id,
)
from app.services.poop_event_service import reconcile_events_count
from app.services.q1_service import (
    apply_minus,
    apply_plus,
    render_q1,
    render_q1_private,
    restore_streak_for_user,
    should_show_restore_streak_button,
)
from app.services.q2_q3_service import ensure_q2_q3_exist, render_q2_private_text, should_show_q2_q3_button
from app.services.rate_limit_service import check_rate_limit
from app.services.q1_card_service import edit_question, send_question, recover_question
from app.services.reminder_service import LATE_REMINDER_COMMAND
from app.services.time_service import get_time_slot, get_slot_popup
from app.services.repo_service import (
    ensure_chat_member,
    get_or_create_session,
    get_session_message_id,
    set_session_message_id,
    upsert_chat,
    upsert_user,
)
from app.services.time_service import get_session_window, now_in_tz

logger = logging.getLogger(__name__)
router = Router()

_session_factory = None


def _is_stale_callback_error(e: TelegramBadRequest) -> bool:
    msg = str(e).lower()
    return "query is too old" in msg or "query id is invalid" in msg


def _log_q1_result(cb: CallbackQuery, outcome: str, session_id: int | None = None) -> None:
    logger.info(
        "Q1 action chat_id=%s user_id=%s message_id=%s session_id=%s action=%s outcome=%s",
        cb.message.chat.id, cb.from_user.id, cb.message.message_id, session_id, cb.data, outcome,
    )


def init_db(database_url: str) -> None:
    global _session_factory
    _session_factory = get_session_factory(database_url)


def _resolve_reminder_context(db, chat_id: int, current_sess, cb: CallbackQuery, command: str) -> bool:
    current_q1_msg_id = get_session_message_id(db, current_sess.session_id, "Q1")
    current_reminder_msg_id = get_command_message_id(
        db, chat_id, 0, command, current_sess.session_date
    ) or get_any_command_message_id(db, chat_id, command, current_sess.session_date)

    row_by_msg = db.scalar(
        select(CommandMessage).where(
            CommandMessage.chat_id == chat_id,
            CommandMessage.command == command,
            CommandMessage.message_id == cb.message.message_id,
        )
    )

    is_current_by_msg_id = current_reminder_msg_id is not None and cb.message.message_id == current_reminder_msg_id
    is_current_by_reply = (
        cb.message.reply_to_message is not None
        and current_q1_msg_id is not None
        and cb.message.reply_to_message.message_id == current_q1_msg_id
    )
    is_current_by_mapping = row_by_msg is not None and row_by_msg.session_date == current_sess.session_date

    return is_current_by_msg_id or is_current_by_reply or is_current_by_mapping


@router.callback_query(F.data.in_({"q1:plus", "q1:minus", "q1:plus_late", "q1:restore_streak"}))
async def q1_callbacks(cb: CallbackQuery) -> None:
    if cb.message is None or cb.from_user is None:
        return

    from app.core.config import load_settings

    settings = load_settings()
    init_db(settings.database_url)

    chat_id = cb.message.chat.id
    user = cb.from_user
    is_private_chat = cb.message.chat.type == "private"
    committed = False
    session_id = None
    _log_q1_result(cb, "received")

    try:
        with db_session(_session_factory) as db:
            chat = upsert_chat(db, chat_id=chat_id)
            window = get_session_window(chat.timezone)

            if window.is_blocked_window:
                _log_q1_result(cb, "blocked_window")
                await cb.answer("Новая сессия начнётся в 00:05", show_alert=False)
                return

            rate_limit_scope = "Q1_RESTORE" if cb.data == "q1:restore_streak" else "Q1"
            cooldown_seconds = 4 if cb.data == "q1:restore_streak" else 2
            if not check_rate_limit(
                db,
                chat_id=chat_id,
                user_id=user.id,
                scope=rate_limit_scope,
                cooldown_seconds=cooldown_seconds,
            ):
                _log_q1_result(cb, "rate_limited")
                await cb.answer("Не так быстро, здоровяк", show_alert=False)
                return

            upsert_user(db, user_id=user.id, username=user.username, first_name=user.first_name, last_name=user.last_name)
            db.flush()
            current_sess = get_or_create_session(db, chat_id=chat_id, session_date=window.session_date)

            if cb.data == "q1:plus_late":
                reminder_command = LATE_REMINDER_COMMAND
                if not _resolve_reminder_context(db, chat_id, current_sess, cb, reminder_command):
                    _log_q1_result(cb, "stale_reminder", current_sess.session_id)
                    await cb.answer("Неактуально", show_alert=False)
                    return
                sess = current_sess
            else:
                sess = db.scalar(
                    select(DaySession)
                    .join(SessionMessage, SessionMessage.session_id == DaySession.session_id)
                    .where(
                        DaySession.chat_id == chat_id,
                        SessionMessage.kind == "Q1",
                        SessionMessage.message_id == cb.message.message_id,
                    )
                )
                if sess is None and recover_question(db, current_sess, cb.message, getattr(cb.bot, "id", None)):
                    sess = current_sess
                    _log_q1_result(cb, "recovered_message", sess.session_id)
                if sess is None:
                    _log_q1_result(cb, "unknown_message")
                    await cb.answer("Неактуально", show_alert=False)
                    return

            session_id = sess.session_id
            if sess.status == "closed":
                _log_q1_result(cb, "closed_session", session_id)
                await cb.answer("Сессия закрыта", show_alert=False)
                return

            q1_msg_id = get_session_message_id(db, sess.session_id, "Q1")
            late_msg_id = (
                cb.message.message_id
                if cb.data == "q1:plus_late"
                else (
                    get_command_message_id(db, chat_id, 0, LATE_REMINDER_COMMAND, sess.session_date)
                    or get_any_command_message_id(db, chat_id, LATE_REMINDER_COMMAND, sess.session_date)
                )
            )

            if cb.data != "q1:plus_late":
                allowed_msg_ids = {mid for mid in (q1_msg_id, late_msg_id) if mid}
                if allowed_msg_ids and cb.message.message_id not in allowed_msg_ids:
                    _log_q1_result(cb, "stale_message", session_id)
                    await cb.answer("Неактуально", show_alert=False)
                    return

            if cb.data == "q1:restore_streak":
                ensure_chat_member(db, chat_id=chat_id, user_id=user.id)
                changed, popup = restore_streak_for_user(db, chat_id, user.id, current_sess.session_date)
            elif cb.data == "q1:minus":
                changed, popup = apply_minus(db, sess.session_id, user.id)
            else:
                ensure_chat_member(db, chat_id=chat_id, user_id=user.id)
                changed, popup = apply_plus(db, sess.session_id, user.id, origin_chat_id=chat_id)
                
                # Контекстный попап по времени
                if changed:
                    now = now_in_tz(chat.timezone)
                    current_hour = now.hour
                    current_slot = get_time_slot(now, chat.timezone)
                    slot_popup = get_slot_popup(current_slot, current_hour)
                    if slot_popup:
                        popup = slot_popup

            if cb.data != "q1:restore_streak":
                state = db.get(SessionUserState, {"session_id": sess.session_id, "user_id": user.id})
                reconcile_events_count(
                    db,
                    session_id=sess.session_id,
                    user_id=user.id,
                    poops_n=int(state.poops_n) if state else 0,
                    origin_chat_id=chat_id,
                )

            db.commit()
            committed = True
            _log_q1_result(cb, "saved" if changed else "unchanged", session_id)

            if changed and cb.data != "q1:restore_streak":
                # A saved count is useful even while the photo publisher catches
                # up. Capture this action's result, not a later concurrent count.
                count = int(state.poops_n) if state else 0
                popup = (f"Сохранено. Твоих отметок за день: {count}.\n{popup}" if cb.data != "q1:minus"
                         else f"Отметка удалена. Твоих отметок за день: {count}.")
                if cb.data in {"q1:plus", "q1:plus_late"} and count == 1 and sess.session_date == window.session_date:
                    notice = await offer_yesterday(cb, _session_factory, first_mark_date=sess.session_date)
                    if notice:
                        popup += f"\n{notice}"

            # Telegram acknowledgement must never roll back a saved action or
            # prevent refreshing Q1/private Q2 when the callback has expired.
            try:
                await cb.answer(popup, show_alert=False)
            except TelegramAPIError as e:
                reason = (
                    "stale_callback"
                    if isinstance(e, TelegramBadRequest) and _is_stale_callback_error(e)
                    else type(e).__name__
                )
                logger.warning(
                    "Q1 acknowledgement failed chat_id=%s user_id=%s message_id=%s "
                    "session_id=%s action=%s committed=true reason=%s",
                    chat_id, user.id, cb.message.message_id, session_id, cb.data, reason,
                )

            text = (
                render_q1_private(db, chat_id=chat_id, session_id=sess.session_id, user_id=user.id, session_date=sess.session_date)
                if is_private_chat
                else render_q1(db, chat_id=chat_id, session_id=sess.session_id, session_date=sess.session_date)
            )
            has_any_members = True if is_private_chat else ("Участники:" in text)
            try:
                if q1_msg_id:
                    await edit_question(cb.bot, db,
                        chat_id=chat_id,
                        message_id=q1_msg_id,
                        text=text,
                        reply_markup=q1_keyboard(
                            has_any_members,
                            show_restore_streak_button=should_show_restore_streak_button(
                                db,
                                chat_id=chat_id,
                                session_date=sess.session_date,
                                viewer_user_id=user.id if is_private_chat else None,
                                is_private_chat=is_private_chat,
                            ),
                            show_q2_q3_button=should_show_q2_q3_button(
                                db,
                                chat_q2_q3_enabled=bool(chat.q2_q3_enabled),
                                session_id=sess.session_id,
                                is_private_chat=is_private_chat,
                            ),
                        ),
                    )
                else:
                    sent = await send_question(cb.bot, db, session_id=sess.session_id,
                        chat_id=chat_id,
                        text=text,
                        reply_markup=q1_keyboard(
                            has_any_members,
                            show_restore_streak_button=should_show_restore_streak_button(
                                db,
                                chat_id=chat_id,
                                session_date=sess.session_date,
                                viewer_user_id=user.id if is_private_chat else None,
                                is_private_chat=is_private_chat,
                            ),
                            show_q2_q3_button=should_show_q2_q3_button(
                                db,
                                chat_q2_q3_enabled=bool(chat.q2_q3_enabled),
                                session_id=sess.session_id,
                                is_private_chat=is_private_chat,
                            ),
                        ),
                    )
                    set_session_message_id(db, sess.session_id, "Q1", sent.message_id)
                    q1_msg_id = sent.message_id
            except TelegramBadRequest as e:
                if "message is not modified" not in str(e).lower():
                    logger.exception("Failed to edit Q1 message: %s", e)

            if is_private_chat and cb.data not in {"q1:minus", "q1:restore_streak"} and changed:
                state = db.get(SessionUserState, {"session_id": sess.session_id, "user_id": user.id})
                target_n = max(1, int(state.poops_n)) if state is not None else 1
                try:
                    await edit_question(cb.bot, db,
                        chat_id=chat_id,
                        message_id=q1_msg_id or cb.message.message_id,
                        text=render_q2_private_text(db, sess.session_id, user.id, target_n),
                        reply_markup=q2_keyboard(private_flow=True, event_n=target_n),
                    )
                except TelegramBadRequest as e:
                    if "message is not modified" not in str(e).lower():
                        logger.exception("Failed to open private Q2 flow: %s", e)
                return

            if bool(chat.q2_q3_enabled) and not is_private_chat:
                try:
                    await ensure_q2_q3_exist(cb.bot, db, chat_id, sess.session_id)
                except Exception:
                    logger.exception("Failed to refresh Q2/Q3 after Q1 action")

    except TelegramBadRequest as e:
        _log_q1_result(cb, "post_commit_error" if committed else "rolled_back", session_id)
        if _is_stale_callback_error(e):
            return
        logger.exception("Unhandled telegram error in q1_callbacks")
        try:
            await cb.answer(
                "Изменения сохранены, но сообщение не обновилось" if committed else "Ошибка, попробуй ещё раз",
                show_alert=False,
            )
        except TelegramBadRequest as answer_err:
            if _is_stale_callback_error(answer_err):
                return
            raise
    except Exception:
        _log_q1_result(cb, "post_commit_error" if committed else "rolled_back", session_id)
        logger.exception("Unhandled exception in q1_callbacks")
        try:
            await cb.answer(
                "Изменения сохранены, но сообщение не обновилось" if committed else "Ошибка, попробуй ещё раз",
                show_alert=False,
            )
        except TelegramBadRequest as e:
            if _is_stale_callback_error(e):
                return
        except Exception:
            pass


@router.callback_query(F.data == "q1:q2q3")
async def q1_open_q2_q3(cb: CallbackQuery) -> None:
    if cb.message is None or cb.from_user is None:
        return

    from app.core.config import load_settings

    settings = load_settings()
    init_db(settings.database_url)

    chat_id = cb.message.chat.id

    try:
        with db_session(_session_factory) as db:
            chat = upsert_chat(db, chat_id=chat_id)
            window = get_session_window(chat.timezone)
            if window.is_blocked_window:
                await cb.answer("Новая сессия начнётся в 00:05", show_alert=False)
                return

            sess = db.scalar(
                select(DaySession)
                .join(SessionMessage, SessionMessage.session_id == DaySession.session_id)
                .where(
                    DaySession.chat_id == chat_id,
                    SessionMessage.kind == "Q1",
                    SessionMessage.message_id == cb.message.message_id,
                )
            )
            if sess is None or sess.status == "closed":
                await cb.answer("Неактуально", show_alert=False)
                return

            if cb.message.chat.type == "private":
                await cb.answer("В личке используй +💩", show_alert=False)
                return

            if not check_rate_limit(db, chat_id=chat_id, user_id=cb.from_user.id, scope="Q1_Q2Q3", cooldown_seconds=4):
                await cb.answer("Не так быстро, здоровяк", show_alert=False)
                return

            q2_id = get_session_message_id(db, sess.session_id, "Q2")
            q3_id = get_session_message_id(db, sess.session_id, "Q3")
            if q2_id or q3_id:
                q1_text = render_q1(db, chat_id=chat_id, session_id=sess.session_id, session_date=sess.session_date)
                has_any_members = "Участники:" in q1_text
                try:
                    await edit_question(cb.bot, db,
                        chat_id=chat_id,
                        message_id=get_session_message_id(db, sess.session_id, "Q1") or cb.message.message_id,
                        text=q1_text,
                        reply_markup=q1_keyboard(
                            has_any_members,
                            show_restore_streak_button=should_show_restore_streak_button(
                                db,
                                chat_id=chat_id,
                                session_date=sess.session_date,
                                viewer_user_id=cb.from_user.id if cb.message.chat.type == "private" else None,
                                is_private_chat=cb.message.chat.type == "private",
                            ),
                            show_q2_q3_button=False,
                        ),
                    )
                except TelegramBadRequest:
                    pass
                await cb.answer("Уточняющие вопросы уже опубликованы", show_alert=False)
                return

            await ensure_q2_q3_exist(cb.bot, db, chat_id, sess.session_id)

            q1_text = render_q1(db, chat_id=chat_id, session_id=sess.session_id, session_date=sess.session_date)
            has_any_members = "Участники:" in q1_text
            q1_id = get_session_message_id(db, sess.session_id, "Q1")
            if q1_id:
                try:
                    await edit_question(cb.bot, db,
                        chat_id=chat_id,
                        message_id=q1_id,
                        text=q1_text,
                        reply_markup=q1_keyboard(
                            has_any_members,
                            show_restore_streak_button=should_show_restore_streak_button(
                                db,
                                chat_id=chat_id,
                                session_date=sess.session_date,
                                viewer_user_id=cb.from_user.id if cb.message.chat.type == "private" else None,
                                is_private_chat=cb.message.chat.type == "private",
                            ),
                            show_q2_q3_button=False,
                        ),
                    )
                except TelegramBadRequest as e:
                    if "message is not modified" not in str(e).lower():
                        logger.exception("Failed to hide Q2/Q3 button after manual publish: %s", e)

            await cb.answer("Уточняющие вопросы опубликованы", show_alert=False)
    except Exception:
        logger.exception("Unhandled exception in q1_open_q2_q3")
        try:
            await cb.answer("Ошибка, попробуй ещё раз", show_alert=False)
        except Exception:
            pass
