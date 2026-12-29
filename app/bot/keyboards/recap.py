from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.services.mini_app_links import recap_scope


def recap_url(bot, username: str, year: int, source: int, *, mine=False) -> str:
    selector = recap_scope(bot.token, year, min(0, source), mine=mine)
    return f'https://t.me/{username}?startapp={selector}'


def recap_links(bot, username, year, source, *, back=False, mine=False, owner_menu=False):
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text='Листать рекап →', url=recap_url(bot, username, year, source, mine=mine)))
    if source < 0 and not mine:
        kb.row(InlineKeyboardButton(text='Мой год в чате', url=recap_url(bot, username, year, source, mine=True)))
    if owner_menu:
        kb.row(InlineKeyboardButton(text='Выбрать группу', callback_data='recap:entry:chat'))
    if back:
        kb.row(InlineKeyboardButton(text='⬅️ Назад', callback_data='stats:back:root'))
    return kb.as_markup()


def recap_chat_pick_mode_kb(year: int, mode: str, chat_options: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for chat_id, title in chat_options:
        kb.row(
            InlineKeyboardButton(
                text=title[:48],
                callback_data=f"recap:pick:{mode}:{chat_id}:{year}",
            )
        )
    kb.row(InlineKeyboardButton(text="⬅️ К выбору", callback_data="recap:entry:menu"))
    return kb.as_markup()
