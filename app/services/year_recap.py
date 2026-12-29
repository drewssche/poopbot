"""One read-only projection for a Telegram cover and the complete Mini App story."""
from __future__ import annotations

import base64
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Chat, PoopEvent, Session as Day, User
from app.services.recap_common import is_recap_available, recap_target_year
from app.services.report_animals import mass_comparison
from app.services.stats_common import estimate_waste_metrics
from app.services.time_service import now_in_tz


def _name(user: User | None) -> str:
    if user is None:
        return 'Участник'
    name = ' '.join(filter(None, (user.first_name, user.last_name))).strip()
    if user.username and not user.disable_mentions:
        return '@' + user.username
    return name or user.username or 'Участник'


@lru_cache(maxsize=32)
def _icon(key: str) -> str:
    path = Path(__file__).resolve().parents[1] / 'assets' / 'reports' / f'animal-{key}.png'
    return 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')


def _estimate(count: int) -> dict:
    grams, water, _ = estimate_waste_metrics(count)
    animal, label = mass_comparison(grams / 1000)
    return dict(grams=int(grams), water=int(water), animal=label, reference=animal.kg, image=_icon(animal.icon))


def _longest(days: set[date]) -> tuple[int, date]:
    best = run = 0
    previous = None
    for day in sorted(days):
        run = run + 1 if previous and day - previous == timedelta(days=1) else 1
        if run > best:
            best, end = run, day
        previous = day
    return best, end


def read_recap(db: Session, chat_id: int, user_id: int, year: int, mine: bool = False, *,
               owner_id: int | None = None, today: date | None = None) -> dict:
    """Called only after verifying the launch and checking current Telegram membership."""
    chat = db.get(Chat, chat_id)
    if not chat or not chat.is_enabled or (chat_id > 0 and (chat_id != user_id or mine)):
        raise PermissionError
    today = today or now_in_tz(chat.timezone).date()
    if year != recap_target_year(today) or not is_recap_available(today, user_id, owner_id):
        raise PermissionError
    return project_recap(db, chat_id, year, today, user_id=user_id if chat_id > 0 or mine else None)


def project_recap(db: Session, chat_id: int, year: int, today: date, *, user_id: int | None = None) -> dict:
    """Never return raw events, user IDs, chat IDs or individual answers."""
    if not chat_id or (chat_id > 0 and chat_id != user_id):
        raise ValueError('Invalid recap scope')
    end = min(today, date(year, 12, 31))
    start = date(year, 1, 1)
    mode = 'personal' if chat_id > 0 else 'mine' if user_id is not None else 'group'
    scope = Day.chat_id == chat_id
    if mode == 'personal':
        # Only the viewer's own records across groups and their private journal.
        scope = or_(Day.chat_id < 0, Day.chat_id == user_id)
    filters = [scope, PoopEvent.origin_chat_id == Day.chat_id, Day.session_date <= end]
    if user_id is not None:
        filters.append(PoopEvent.user_id == user_id)
        first = db.scalar(select(func.min(Day.session_date)).select_from(Day)
                          .join(PoopEvent, PoopEvent.session_id == Day.session_id).where(*filters))
    else:
        first = db.scalar(select(func.min(Day.session_date)).where(scope, Day.session_date <= end))
    if first is None:
        first = db.scalar(select(func.min(Day.session_date)).where(Day.chat_id == chat_id, Day.session_date <= end))
    start = max(start, first or start)
    rows = db.execute(
        select(Day.session_date, PoopEvent.user_id, PoopEvent.bristol, PoopEvent.feeling)
        .join(PoopEvent, PoopEvent.session_id == Day.session_id)
        .where(*filters, Day.session_date >= start)
    )
    people, days, weekdays, months = Counter(), Counter(), Counter(), Counter()
    by_user = defaultdict(set)
    kinds, feelings = [0] * 4, [0] * 3
    mood_index = {'great': 0, 'ok': 1, 'bad': 2}
    for day, uid, kind, mood in rows:
        days[day] += 1
        weekdays[day.weekday()] += 1
        months[day.month] += 1
        people[uid] += 1
        by_user[uid].add(day)
        if kind is not None and 1 <= kind <= 7:
            kinds[(kind - 1) // 2] += 1
        if mood in mood_index:
            feelings[mood_index[mood]] += 1

    total = sum(days.values())
    span = max(0, (end - start).days + 1)
    result = dict(year=year, mode=mode, total=total, start=start.isoformat(), end=end.isoformat(),
                  active=len(days), days=span, people=len(people))
    if not total:
        return result

    runs = {uid: _longest(history) for uid, history in by_user.items()}
    champion = min(runs, key=lambda uid: (-runs[uid][0], runs[uid][1], uid))
    length, last = runs[champion]
    if mode == 'group':
        top = sorted(people, key=lambda uid: (-people[uid], uid))[:3]
        names = {u.user_id: _name(u) for u in db.scalars(
            select(User).where(User.user_id.in_([*top, champion])))}
        leaders = [dict(name=names.get(uid, 'Участник'), count=people[uid], **_estimate(people[uid]))
                   for uid in top]
        champion_name = names.get(champion, 'Участник')
    else:
        top_days = sorted(days, key=lambda d: (-days[d], d))[:3]
        leaders = [dict(date=d.isoformat(), count=days[d], **_estimate(days[d])) for d in top_days]
        champion_name = None
    peak = min(days, key=lambda d: (-days[d], d))
    weekday = min(weekdays, key=lambda w: (-weekdays[w], w))
    holidays = [dict(date=d.isoformat(), count=days[d], label=label) for d, label in (
        (date(year, 2, 9), 'День какашки'), (date(year, 11, 19), 'Всемирный день туалета'),
    ) if start <= d <= end]
    return dict(
        **result, average=round(total / span, 2), months=[months[m] for m in range(start.month, end.month + 1)],
        leaders=leaders, kinds=kinds, feelings=feelings, estimate=_estimate(total),
        streak=dict(name=champion_name, length=length, start=(last - timedelta(days=length - 1)).isoformat(),
                    end=last.isoformat()),
        peak=dict(date=peak.isoformat(), count=days[peak]), weekday=dict(index=weekday, count=weekdays[weekday]),
        holidays=holidays,
    )
