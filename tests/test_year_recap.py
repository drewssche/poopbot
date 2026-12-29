import asyncio
from datetime import date
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.bot.handlers import callbacks_recap
from app.db.base import Base
from app.db.models import Chat, ChatMember, User, Session as Day, PoopEvent
from app.services.command_message_service import get_command_message_id, set_command_message_id
from app.services.mini_app_links import parse_recap_scope
from app.services.recap_cover import ANNOUNCE, COVER, announce_recap, publish_cover
from app.services.year_recap import read_recap

TODAY = date(2026, 12, 30)


@pytest.fixture
def factory():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as db:
        db.add_all([Chat(chat_id=-11), Chat(chat_id=-22), Chat(chat_id=7), Chat(chat_id=8),
                    User(user_id=7, username='one'), User(user_id=8, username='two', first_name='Два', disable_mentions=True),
                    ChatMember(chat_id=-11, user_id=7)])
        db.flush()
        for cid, day, users in [
            (-11, '2026-02-10', []), (-11, '2026-12-28', [7]),
            (-11, '2026-12-29', [7, 7]), (-11, '2026-12-30', [8, 7, 8]),
            (-11, '2026-12-31', [7]), (-22, '2026-12-16', [7]), (7, '2026-12-10', [7]),
        ]:
            session = Day(chat_id=cid, session_date=date.fromisoformat(day))
            db.add(session)
            db.flush()
            for i, uid in enumerate(users, 1):
                db.add(PoopEvent(session_id=session.session_id, user_id=uid, event_n=i, origin_chat_id=cid,
                                 bristol=4 if i == 1 else None, feeling='ok' if i > 1 else None))
            if day == '2026-12-28':
                db.add(PoopEvent(session_id=session.session_id, user_id=8, event_n=1, origin_chat_id=-22))
    yield factory
    engine.dispose()


def test_current_period_private_and_group_totals(factory):
    with factory() as db:
        d = read_recap(db, -11, 7, 2026, today=TODAY)
        assert (d['start'], d['end'], d['days'], d['total'], d['active']) == ('2026-02-10','2026-12-30',324,6,3)
        assert d['months'] == [0]*10 + [6]
        assert d['average'] == round(6/324, 2)
        assert d['peak'] == {'date':'2026-12-30', 'count':3}
        assert d['weekday'] == {'index':2, 'count':3}
        assert d['kinds'] == [0,3,0,0] and d['feelings'] == [0,3,0]
        assert [h['date'] for h in d['holidays']] == ['2026-11-19']
        assert d['streak'] == dict(name='@one',length=3,start='2026-12-28',end='2026-12-30')
        assert [(l['name'],l['count']) for l in d['leaders']] == [('@one',4),('Два',2)]
        assert d['estimate']['grams'] == 900 and d['estimate']['water'] == 36
        assert d['estimate']['image'].startswith('data:image/png;base64,')
        mine = read_recap(db,-11,7,2026,True,today=TODAY)
        assert mine['total'] == 4 and mine['days'] == 3 and mine['mode'] == 'mine'
        assert all('name' not in l for l in mine['leaders']) and mine['streak']['name'] is None
        personal = read_recap(db,7,7,2026,today=TODAY)
        assert personal['total'] == 6 and personal['mode'] == 'personal'
        assert read_recap(db,-22,8,2026,True,today=TODAY)['total'] == 0
        assert not db.dirty and not db.new and not db.deleted


def test_window_year_boundary_and_scope(factory):
    with factory() as db:
        january = read_recap(db,-11,7,2026,today=date(2027,1,3))
        assert january['end'] == '2026-12-31' and january['days'] == 325 and january['total'] == 7
        for cid, year, today in [(7,2026,TODAY),(-11,2027,TODAY),(-11,2026,date(2027,1,4)),(-11,2026,date(2026,12,29)),(-99,2026,TODAY)]:
            with pytest.raises(PermissionError):
                read_recap(db,cid,8,year,today=today)
        db.get(Chat,-11).is_enabled = False
        with pytest.raises(PermissionError):
            read_recap(db,-11,8,2026,today=TODAY)


def fake_bot():
    sent = NS(message_id=456)
    return NS(token='sample', me=AsyncMock(return_value=NS(username='test_bot')),
              get_chat=AsyncMock(return_value=NS(title='Тест')),
              send_photo=AsyncMock(return_value=sent), edit_message_media=AsyncMock(return_value=sent),
              send_message=AsyncMock())


@pytest.mark.asyncio
async def test_simultaneous_launch_durable_after_q1_failure(factory):
    bot = fake_bot()
    with factory() as db, factory() as other:
        await asyncio.gather(*(announce_recap(bot, s, -11, TODAY) for s in (db, other)))
        db.rollback()
        other.rollback()
    with factory() as db:
        await announce_recap(bot, db, -11, TODAY)
        for key in (ANNOUNCE, COVER):
            assert get_command_message_id(db, -11, 0, key, TODAY) == 456
    bot.send_photo.assert_awaited_once()
    args = bot.send_photo.call_args.kwargs
    assert args['photo'].data.startswith(b'\x89PNG')
    rows = args['reply_markup'].inline_keyboard
    assert [parse_recap_scope('sample',row[0].url.split('startapp=')[1]) for row in rows] == [
        (2026,-11,False),(2026,-11,True)]
    bot.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_known_announcement_edited_once_only(factory):
    bot = fake_bot()
    with factory() as db:
        set_command_message_id(db, 7, 0, ANNOUNCE, TODAY, 456)
        db.commit()
        await announce_recap(bot, db, 7, TODAY)
        for mid in (888, 456, 456):
            await publish_cover(bot, db, 7, TODAY, replace_id=mid)
        db.get(Chat,-11).notifications_enabled = False
        await announce_recap(bot, db, -11, TODAY)
        await announce_recap(bot, db, -22, date(2026,12,31))
    bot.edit_message_media.assert_awaited_once()
    args = bot.edit_message_media.call_args.kwargs
    assert (args['chat_id'],args['message_id']) == (7,456)
    assert len(args['reply_markup'].inline_keyboard) == 1
    bot.send_photo.assert_not_called()


@pytest.mark.asyncio
async def test_uncertain_send_is_not_duplicated(factory):
    bot = fake_bot()
    bot.send_photo.side_effect = TimeoutError
    with factory() as db:
        await announce_recap(bot, db, -11, TODAY)
        await announce_recap(bot, db, -11, TODAY)
        assert get_command_message_id(db, -11, 0, COVER, TODAY) == 0
    bot.send_photo.assert_awaited_once()


@pytest.mark.asyncio
async def test_legacy_pages_only_edit_in_place(factory, monkeypatch):
    monkeypatch.setattr(callbacks_recap,'load_settings',lambda: NS(database_url='test',bot_owner_id=99))
    monkeypatch.setattr(callbacks_recap,'get_session_factory',lambda _: factory)
    monkeypatch.setattr(callbacks_recap,'now_in_tz',lambda _: NS(date=lambda:TODAY))
    cb = NS(message=NS(chat=NS(id=-11,type='supergroup'),photo=None,edit_text=AsyncMock()),
            from_user=NS(id=7),data='recap:chatnext:-11:2026:2',answer=AsyncMock(),bot=fake_bot())
    await asyncio.gather(callbacks_recap.recap_open(cb), callbacks_recap.recap_open(cb))
    assert cb.answer.await_count == 2
    replies = cb.message.edit_text.await_args_list
    assert len(replies) == 2 and replies[0] == replies[1]
    cb.data='recap:chatnext:-22:2026:2'
    await callbacks_recap.recap_open(cb)
    assert cb.message.edit_text.await_count == 2
    cb.bot.send_message.assert_not_called()
    cb.bot.send_photo.assert_not_called()


def test_private_group_confirmation_requires_own_stats_same_signed_context_and_fresh_click(factory):
    from datetime import UTC, datetime, timedelta
    from app.services.recap_access import remember_launch, launch_matches
    from app.db.models import RateLimit
    cb = NS(data='stats:open:recap', from_user=NS(id=7), chat_instance='instance',
            message=NS(chat=NS(id=-11,type='supergroup',username=None),forward_origin=None,message_id=42))
    viewer = dict(user={'id':7},chat_type='supergroup',chat_instance='instance',
                  auth_date=datetime.now(UTC).timestamp())
    with factory() as db:
        remember_launch(db, cb, TODAY)
        assert not launch_matches(db, -11, viewer)
        set_command_message_id(db,-11,7,'stats',TODAY,42)
        db.commit()
        cb.message.chat.username='public'
        remember_launch(db, cb, TODAY)
        assert not launch_matches(db,-11,viewer)
        cb.message.chat.username=None
        remember_launch(db,cb,TODAY)
        db.commit()
        assert launch_matches(db,-11,viewer)
        assert not launch_matches(db,-22,viewer)
        for extra in [dict(user={'id':8}),dict(chat_instance='other'),dict(chat_type='private'),
                      dict(auth_date=0),dict(chat_instance=None)]:
            assert not launch_matches(db,-11,{**viewer,**extra})
        db.query(RateLimit).one().last_action_at -= timedelta(seconds=100)
        assert not launch_matches(db,-11,viewer)
