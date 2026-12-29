"""One-time, idempotent replacement of tracked December announcements."""
import argparse
import asyncio
from datetime import date

from aiogram import Bot
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import load_settings
from app.db.models import Chat, CommandMessage
from app.services.command_message_service import get_command_message_id
from app.services.recap_cover import ANNOUNCE, COVER, publish_cover
from app.services.time_service import now_in_tz


async def upgrade(day, apply, fresh_group=None):
    settings = load_settings()
    engine = create_engine(settings.database_url, hide_parameters=True)
    with Session(engine) as db:
        candidates = db.execute(
            select(Chat.chat_id, CommandMessage.message_id, Chat.timezone)
            .join(CommandMessage, CommandMessage.chat_id == Chat.chat_id)
            .where(Chat.is_enabled, Chat.notifications_enabled,
                   CommandMessage.session_date == day, CommandMessage.user_id == 0,
                   CommandMessage.command == ANNOUNCE, CommandMessage.message_id > 0)
        ).all()
    async with Bot(settings.bot_token).context() as bot:
        for chat_id, message_id, timezone in candidates:
            if now_in_tz(timezone).date() != day:
                continue
            fresh = chat_id == fresh_group
            label = 'requested group' if fresh else 'group' if chat_id < 0 else 'private'
            with Session(engine, expire_on_commit=False) as db:
                if get_command_message_id(db, chat_id, 0, COVER, day) is not None:
                    print(label, 'already processed')
                    continue
                if not apply:
                    print(label, 'would replace', message_id, 'new post' if fresh else 'in place')
                    continue
                try:
                    sent = await publish_cover(bot, db, chat_id, day, replace_id=message_id, fresh=fresh)
                    if sent is None:
                        print(label, 'skipped')
                        continue
                    assert sent.chat.id == chat_id and sent.photo and sent.reply_markup
                    if not fresh:
                        assert sent.message_id == message_id
                    buttons = [btn for row in sent.reply_markup.inline_keyboard for btn in row]
                    assert all(b.url and '?startapp=r' in b.url for b in buttons)
                    print(label, 'replaced', message_id, 'with', sent.message_id, 'links', len(buttons))
                except Exception as exc:
                    print(label, 'failed', type(exc).__name__)
                    raise SystemExit(1) from None
    engine.dispose()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--year', type=int, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--fresh-group', type=int, help='Post a fresh cover in this group only, keeping the original for manual review')
    args = parser.parse_args()
    if args.fresh_group is not None and args.fresh_group >= 0:
        parser.error('Fresh posts require an explicit group ID')
    asyncio.run(upgrade(date(args.year, 12, 30), args.apply, args.fresh_group))
