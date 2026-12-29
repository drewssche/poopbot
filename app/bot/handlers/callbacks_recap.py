"""Recap launch and compatibility with pre-Mini App buttons. Never post a page."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery

from app.bot.keyboards.recap import recap_chat_pick_mode_kb, recap_links
from app.core.config import load_settings
from app.core.security_audit import telegram_denied
from app.db.models import Chat
from app.db.runtime import get_session_factory
from app.db.session import db_session
from app.services.recap_access import remember_launch
from app.services.recap_common import is_recap_available, list_user_member_chat_ids, recap_target_year
from app.services.time_service import now_in_tz

router = Router()
_session_factory = None


def init_db(database_url: str) -> None:
    global _session_factory
    _session_factory = get_session_factory(database_url)


async def _edit(cb, text, kb):
    try:
        if cb.message.photo:
            await cb.message.edit_reply_markup(reply_markup=kb)
        else:
            await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as exc:
        if 'message is not modified' not in str(exc).lower():
            raise


@router.callback_query(F.data == 'stats:open:recap')
@router.callback_query(F.data.startswith('recap:'))
async def recap_open(cb: CallbackQuery) -> None:
    if cb.message is None or cb.from_user is None or not cb.data:
        return
    settings = load_settings()
    init_db(settings.database_url)
    chat_id, uid = cb.message.chat.id, cb.from_user.id
    private = cb.message.chat.type == 'private'
    owner = private and uid == settings.bot_owner_id
    with db_session(_session_factory) as db:
        chat = db.get(Chat, chat_id)
        today = now_in_tz(chat.timezone if chat else 'Europe/Minsk').date()
        enabled = chat and chat.is_enabled and (not private or chat_id == uid)
        options = list_user_member_chat_ids(db, uid) if owner else []
        if enabled and not private and is_recap_available(today, uid, None):
            remember_launch(db, cb, today)

    if not enabled or not is_recap_available(today, uid, settings.bot_owner_id if private else None):
        telegram_denied(cb, 'recap', 'outside_recap_window')
        await cb.answer('Рекап доступен с 30 декабря по 3 января', show_alert=True)
        return
    year = recap_target_year(today)
    source, mine = chat_id, False
    data = cb.data
    picker = data in ('recap:entry:chat', 'recap:entry:personal') and owner
    if data.startswith(('recap:pick:', 'recap:chatnext:', 'recap:next:')):
        try:
            _, op, first, second, third = data.split(':')
            if op == 'pick':
                if not owner or first not in ('chat', 'personal'):
                    raise ValueError
                source, requested, mine = int(second), int(third), first == 'personal'
            else:
                source, requested, mine = int(first), int(second), op == 'next'
                if not 1 <= int(third) <= 7 or (mine and not private):
                    raise ValueError
            if requested != year or (not private and source != chat_id):
                raise ValueError
            if private and not ((source == 0 and mine) or (owner and source in options)):
                if not (mine and source < 0 and op == 'next'):
                    raise ValueError
                # An old private link can only select the viewer's own results.
                # The API independently verifies current group membership.
                with db_session(_session_factory) as db:
                    if source not in list_user_member_chat_ids(db, uid):
                        raise ValueError
            mine = mine and source < 0
        except ValueError:
            telegram_denied(cb, 'recap_card', 'chat_scope_rejected')
            await cb.answer('Открой новый рекап через /stats', show_alert=True)
            return
    elif data not in {'stats:open:recap', 'recap:entry:menu', 'recap:entry:chat', 'recap:entry:personal'}:
        await cb.answer('Открой рекап через /stats')
        return

    # Acknowledge before any Telegram lookups or edits, including old "Next".
    await cb.answer()
    if picker:
        choices = []
        for cid in options:
            try:
                name = (await cb.bot.get_chat(cid)).title
            except Exception:
                name = None
            choices.append((cid, name or 'Группа'))
        kb = recap_chat_pick_mode_kb(year, 'chat', choices)
        await _edit(cb, 'Выбери группу' if choices else 'Пока нет доступных групп', kb)
        return

    username = (await cb.bot.me()).username
    kb = recap_links(cb.bot, username, year, source, mine=mine, back=True, owner_menu=owner)
    title = 'Твой год' if source >= 0 or mine else 'Итоги чата'
    await _edit(cb, f'🎉 {title} · {year}', kb)
