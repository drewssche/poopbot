"""Plain-text diagnostics for older local tools. The bot only publishes visual covers."""
from datetime import date
from html import escape

from sqlalchemy.orm import Session

from app.db.models import Chat, User
from app.services.time_service import now_in_tz
from app.services.year_recap import project_recap


def _user_label(user: User | None, user_id: int) -> str:
    if user is None:
        return f"id:{user_id}"
    if bool(getattr(user, "disable_mentions", False)):
        full = " ".join(part for part in [user.first_name or "", user.last_name or ""] if part).strip()
        if full:
            return escape(full)
        return escape((user.username or "").strip() or f"id:{user_id}")
    if user.username:
        return escape(f"@{user.username}")
    full = " ".join(part for part in [user.first_name or "", user.last_name or ""] if part).strip()
    return escape(full or f"id:{user_id}")


def _diagnostic(db, chat_id, year, user_id=None):
    chat = db.get(Chat, chat_id)
    today = now_in_tz(chat.timezone if chat else 'Europe/Minsk').date()
    d = project_recap(db, chat_id, year, today, user_id=user_id)
    if not d['total']:
        return [f'За {year} год пока нет отметок.']
    def fmt(day):
        return date.fromisoformat(day).strftime('%d.%m.%y')
    peak, streak = d['peak'], d['streak']
    return [
        f"Период {fmt(d['start'])}–{fmt(d['end'])} · 💩({d['total']}) · участников {d['people']}",
        f"Активных дней {d['active']}/{d['days']} · {d['average']:.2f} в день",
        '\n'.join(f"{escape(item.get('name') or item['date'])} — {item['count']}" for item in d['leaders']),
        f"{escape(streak['name'] or '')} · серия {streak['length']} дн.",
        f"Консистенция {d['kinds']} · самочувствие {d['feelings']}",
        f"Пик {fmt(peak['date'])} — {peak['count']}" + ''.join(
            f"\n{fmt(h['date'])} — {h['count']}" for h in d['holidays']),
        f"{d['estimate']['grams']} г · {d['estimate']['water']} л",
    ]


def build_chat_year_recap_cards(db: Session, chat_id: int, year: int) -> list[str]:
    return _diagnostic(db, chat_id, year)


def build_my_year_recap_cards(db: Session, chat_id: int, user_id: int, year: int) -> list[str]:
    return _diagnostic(db, chat_id, year, user_id)


def build_my_year_recap_cards_all_chats(db: Session, user_id: int, year: int) -> list[str]:
    return _diagnostic(db, user_id, year, user_id)
