from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, date
import pytz


@dataclass(frozen=True)
class SessionWindow:
    """A session covers one full calendar day in the chat's timezone."""

    session_date: date

    def accepts(self, session) -> bool:
        # The scheduler may still be closing yesterday's cards after midnight.
        return session.status == "active" and session.session_date == self.session_date


def now_in_tz(tz_name: str) -> datetime:
    tz = pytz.timezone(tz_name)
    return datetime.now(tz)


def get_session_window(tz_name: str) -> SessionWindow:
    return SessionWindow(now_in_tz(tz_name).date())


# =============================================================================
# Временные слоты
# =============================================================================

TIME_SLOTS = {
    "night": "🌙",
    "morning": "🌅",
    "afternoon": "☀️",
    "evening": "🌆",
    "all_day": "🕐",
}

SLOT_TITLES = {
    "night": "Ночной серун",
    "morning": "Утренний просер",
    "afternoon": "Дневной навальщик",
    "evening": "Вечерний сливатор",
    "all_day": "Круглосуточный серун",
}


def get_time_slot(dt: datetime, tz_name: str = "Europe/Minsk") -> str:
    """Определяет временной слот по времени."""
    local_dt = dt.astimezone(pytz.timezone(tz_name))
    hour = local_dt.hour
    
    if 0 <= hour < 6:
        return "night"
    elif 6 <= hour < 12:
        return "morning"
    elif 12 <= hour < 18:
        return "afternoon"
    else:
        return "evening"


def get_slot_emoji(slot: str) -> str:
    """Возвращает эмодзи временного слота."""
    return TIME_SLOTS.get(slot, "⏰")


def get_slot_title(slot: str) -> str:
    """Возвращает название титула слота."""
    return SLOT_TITLES.get(slot, "Участник")


def get_dominant_slot(slot_counts: dict[str, int]) -> str | None:
    """Определяет доминирующий слот по счётчикам."""
    if not slot_counts or all(v == 0 for v in slot_counts.values()):
        return None

    total = sum(slot_counts.values())
    non_zero_slots = [k for k, v in slot_counts.items() if v > 0]
    if len(non_zero_slots) == 1:
        return non_zero_slots[0]

    if total < 3:
        return None

    if len(non_zero_slots) == 4:
        values = [slot_counts[s] for s in non_zero_slots]
        if max(values) - min(values) <= 1:  # Разница не больше 1
            return "all_day"

    ranked = sorted(slot_counts.items(), key=lambda item: (-item[1], item[0]))
    top_slot, top_count = ranked[0]
    second_count = ranked[1][1] if len(ranked) > 1 else 0
    if top_count <= 0 or top_count == second_count:
        return None
    return top_slot


def get_slot_popup(slot: str, hour: int) -> str:
    """Возвращает текст попапа для слота."""
    popups = {
        "night": "Ночной серун 🌙",
        "morning": "Кофе с сигаркой ☕" if hour < 9 else "Доброе утро 🌅",
        "afternoon": "После обеда 🍽️" if hour < 14 else "Дневной сеанс ☀️",
        "evening": "Вечерний ритуал 🌆" if hour < 21 else "Почти ночь 🌙",
    }
    return popups.get(slot, "")
