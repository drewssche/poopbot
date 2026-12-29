"""Publish one cover per year. All page navigation lives in the Mini App."""
import asyncio
from datetime import date
import logging

from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import BufferedInputFile, InputMediaPhoto
from PIL import Image
from sqlalchemy import delete, update
from sqlalchemy.dialects.postgresql import insert

from app.bot.keyboards.recap import recap_links
from app.db.models import Chat, CommandMessage, User
from app.services.command_message_service import get_command_message_id, set_command_message_id
from app.services.report_layouts import ASSETS, BROWN, MUTED, PALE, Canvas
from app.services.weekly_report_card import period_text, plural
from app.services.year_recap import project_recap

logger = logging.getLogger(__name__)
COVER = 'recap_cover'
ANNOUNCE = 'recap_announce'


def render_cover(data: dict, title: str = '') -> bytes:
    c = Canvas(716)
    c.logo(46, 36, 242, 57)
    c.d.rounded_rectangle((556, 36, 794, 96), 30, PALE)
    c.text(675, 54, f"Рекап {data['year']}", 27, BROWN, 650, anchor='mt')
    personal = data['mode'] != 'group'
    heading = 'Твой год' if personal else ' '.join(title.split()) or 'Год в чате'
    if c.d.textlength(heading, font=c.font(48, 650)) <= 748:
        c.text(46, 137, heading, 48, weight=650)
    else:
        words = heading.split()
        split = min(range(1, len(words)), default=1, key=lambda i: abs(len(' '.join(words[:i])) - len(heading)/2))
        for i, line in enumerate((words[:split], words[split:])):
            c.text(46, 112 + 43*i, ' '.join(line), 36, weight=650, width=748)
    start, end = date.fromisoformat(data['start']), date.fromisoformat(data['end'])
    period = period_text(start, end) if start != end else end.strftime('%d.%m.%Y')
    c.text(48, 207, period, 28, MUTED)
    hero = Image.open(ASSETS / 'recap-crown.png').convert('RGBA')
    hero.thumbnail((345, 309), Image.Resampling.LANCZOS)
    c.im.paste(hero, (448, 241), hero)
    n = data['total']
    value = f'{n:,}'.replace(',', ' ')
    size = 162
    while c.d.textlength(value, font=c.font(size, 650)) > 375:
        size -= 3
    c.text(39, 362, value, size, BROWN, 650, anchor='lm')
    c.text(48, 461, plural(n, 'отметка', 'отметки', 'отметок'), 41, weight=600)
    count = data['people']
    first = (str(count), plural(count, 'участник', 'участника', 'участников'))
    if personal:
        first = (str(data['streak']['length'] if n else 0), 'Лучшая серия, дней')
    for x, (number, label) in [(46, first), (431, (f"{data['active']} из {data['days']}", 'Дни с отметками'))]:
        c.d.rounded_rectangle((x, 558, x + 362, 680), 30, PALE)
        c.text(x + 26, 580, number, 46, BROWN, 650)
        c.text(x + 26, 635, label, 25, weight=500)
    return c.png()


def _reserve(db, chat_id, day):
    # Commit a unique claim before contacting Telegram. A lost response must
    # not create another post when /start or the scheduler runs again.
    db.execute(insert(User).values(user_id=0, first_name='system').on_conflict_do_nothing())
    claim = db.execute(insert(CommandMessage).values(
        chat_id=chat_id, session_date=day, user_id=0, command=COVER, message_id=0,
    ).on_conflict_do_nothing().returning(CommandMessage.message_id)).scalar_one_or_none()
    db.commit()
    return claim is not None


async def publish_cover(bot, db, chat_id, day, *, replace_id=None, fresh=False):
    """Upgrade only a known old announcement. A fresh post is an explicit one-off replacement."""
    chat = db.get(Chat, chat_id)
    if not chat or not chat.is_enabled or not chat.notifications_enabled or (day.month, day.day) != (12, 30):
        return None
    prior = get_command_message_id(db, chat_id, 0, ANNOUNCE, day)
    if prior != replace_id or get_command_message_id(db, chat_id, 0, COVER, day) is not None:
        return None
    data = project_recap(db, chat_id, day.year, day, user_id=chat_id if chat_id > 0 else None)
    db.commit()
    username = (await bot.me()).username
    title = ''
    if chat_id < 0:
        try:
            title = (await bot.get_chat(chat_id)).title or ''
        except Exception as exc:
            logger.info('Recap title unavailable: %s', type(exc).__name__)
    image = await asyncio.to_thread(render_cover, data, title)
    kb = recap_links(bot, username, day.year, chat_id)
    upload = BufferedInputFile(image, filename=f'poopcheck-{day.year}.png')
    if not _reserve(db, chat_id, day):
        return None
    try:
        if prior and not fresh:
            sent = await bot.edit_message_media(chat_id=chat_id, message_id=prior,
                                                media=InputMediaPhoto(media=upload), reply_markup=kb)
        else:
            sent = await bot.send_photo(chat_id=chat_id, photo=upload, reply_markup=kb)
    except (TelegramBadRequest, TelegramRetryAfter):
        # An explicit rejection is safe to retry. Unknown delivery stays reserved.
        db.execute(delete(CommandMessage).where(
            CommandMessage.chat_id == chat_id, CommandMessage.user_id == 0, CommandMessage.command == COVER,
            CommandMessage.session_date == day, CommandMessage.message_id == 0))
        db.commit()
        raise
    db.execute(update(CommandMessage).where(
        CommandMessage.chat_id == chat_id, CommandMessage.user_id == 0, CommandMessage.command == COVER,
        CommandMessage.session_date == day).values(message_id=sent.message_id))
    set_command_message_id(db, chat_id, 0, ANNOUNCE, day, sent.message_id)
    db.commit()
    return sent


async def announce_recap(bot, db, chat_id, day):
    if (day.month, day.day) != (12, 30):
        return
    db.commit()
    try:
        await asyncio.wait_for(publish_cover(bot, db, chat_id, day), timeout=10)
    except Exception as exc:
        db.rollback()
        logger.warning('Recap cover unavailable chat_id=%s error=%s', chat_id, type(exc).__name__)
