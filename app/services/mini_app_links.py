"""Signed group selectors; possession never replaces Telegram membership checks."""
import hashlib
import hmac
import re


def group_scope(token: str, chat_id: int) -> str:
    if chat_id >= 0:
        raise ValueError('Group required')
    value = f'g{abs(chat_id)}'
    digest = hmac.new(token.encode(), ('mini-app-scope:' + value).encode(), hashlib.sha256).hexdigest()[:24]
    return f'{value}_{digest}'


def scope_chat(token: str, value: str) -> int:
    if not isinstance(value, str) or not re.fullmatch(r'g[1-9][0-9]{0,15}_[0-9a-f]{24}', value):
        raise ValueError('Invalid group link')
    chat_id = -int(value.split('_')[0][1:])
    if not hmac.compare_digest(value, group_scope(token, chat_id)):
        raise ValueError('Invalid group link')
    return chat_id


def recap_scope(token: str, year: int, chat_id: int = 0, *, mine: bool = False) -> str:
    """Group totals, my marks in that group, or my combined year (no user ID in a link)."""
    if chat_id > 0 or not 2000 <= year <= 2099 or (mine and not chat_id):
        raise ValueError('Invalid recap')
    mode = 'm' if mine else 'g' if chat_id else 'p'
    value = f'r{year}_{mode}{abs(chat_id)}'
    digest = hmac.new(token.encode(), ('year-recap:' + value).encode(), hashlib.sha256).hexdigest()[:24]
    return f'{value}_{digest}'


def parse_recap_scope(token: str, value: str) -> tuple[int, int, bool]:
    match = isinstance(value, str) and re.fullmatch(r'r(20[0-9]{2})_([gmp])([0-9]{1,16})_[0-9a-f]{24}', value)
    if not match:
        raise ValueError('Invalid recap link')
    year, mode, group = match.groups()
    year, chat_id = int(year), -int(group)
    if not hmac.compare_digest(value, recap_scope(token, year, chat_id, mine=mode == 'm')):
        raise ValueError('Invalid recap link')
    return year, chat_id, mode == 'm'
