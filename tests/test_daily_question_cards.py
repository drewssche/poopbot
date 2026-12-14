import asyncio
from datetime import date, timedelta, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from app.db.base import Base
from app.db.models import Chat, User, ChatMember, PoopEvent, Session as DaySession, SessionMessage, WeeklyReport
from app.services.q1_card_service import edit_question
from app.services.q1_card_state import question_caption, units, queue_photo_questions, plain_text
from app.services.scheduler_service import _post_q1, _lock_q1
from app.services.weekly_reports import ReportWorker
from app.services.mini_app_message import current_messages
from app.bot.keyboards.q2 import q2_keyboard
from app.bot.keyboards.q1 import q1_keyboard
from app.services.time_service import SessionWindow

DAY = date(2026, 10, 20)


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(f'sqlite:///{tmp_path}/daily.db')
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    bot = SimpleNamespace(**{name: AsyncMock() for name in (
        'send_photo', 'send_message', 'edit_message_media', 'edit_message_caption', 'edit_message_text')})
    bot.send_photo.side_effect = [SimpleNamespace(message_id=n) for n in range(100, 120)]
    bot.send_message.side_effect = [SimpleNamespace(message_id=n) for n in range(200, 220)]
    bot.get_chat = AsyncMock(return_value=SimpleNamespace(title='Тестовый чат'))
    with factory.begin() as db:
        db.add_all([Chat(chat_id=-1), Chat(chat_id=1), User(user_id=1, first_name='Аня')])
        db.flush()
        db.add(ChatMember(chat_id=-1, user_id=1))
    monkeypatch.setattr('app.services.time_service.now_in_tz', lambda _: datetime(2026, 10, 21, 12))
    monkeypatch.setattr('app.services.scheduler_service.now_in_tz', lambda _: datetime(2026, 10, 21, 12))
    monkeypatch.setattr('app.services.mini_app_message.get_session_window', lambda _: SessionWindow(DAY, False, True))
    yield factory, bot, ReportWorker(bot, factory, 'unused')
    engine.dispose()


def post_legacy_photo(factory, bot, chat=-1, day=DAY):
    """Seed the photo format sent before the switch back to text questions."""
    from hashlib import sha256
    import json
    from app.services.report_image_cache import shared_image, visual_fingerprint
    from app.services.stats_common import period_to_range
    from app.services.weekly_report_card import project_card
    from app.services.mini_app_message import session_question
    with factory.begin() as db:
        sess = DaySession(chat_id=chat, session_date=day, status='active')
        db.add(sess); db.flush()
        period = period_to_range(day, 'week')
        card = project_card(db, chat, period.start, period.end, 'Тестовый чат', 'Текущая неделя')
        fingerprint = visual_fingerprint(card)
        picture = shared_image(chat, card, fingerprint)
        db.add(SessionMessage(session_id=sess.session_id, kind='Q1', message_id=99+sess.session_id))
        db.flush()
        payload = session_question(db, db.get(Chat, chat), sess, chat, date(2026,10,21))
        caption = question_caption(payload['text'])
        markup = payload['reply_markup']
        sent = asyncio.run(bot.send_photo(chat_id=chat, photo=picture, caption=caption, reply_markup=markup))
        row = WeeklyReport(delivery_key=f'q1:{sess.session_id}', source_chat_id=chat,
            destination_chat_id=chat, q1_session_id=sess.session_id, report_period='week',
            previous_period_start=period.start, period_start=period.start, period_end=period.end,
            anchor_date=day, chat_title=card.chat_title, label=card.label,
            photo_message_id=sent.message_id, card_hash=sha256(picture).hexdigest(),
            visual_hash=fingerprint,
            caption_hash=sha256(json.dumps([caption, markup], ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
            revision=1, delivered_revision=1)
        db.add(row)
        assert db.get(SessionMessage, (sess.session_id, 'Q1')).message_id == sent.message_id
        db.flush()
        return row.id, sess.session_id, sent.message_id


def post(factory, bot, chat=-1, day=DAY):
    with factory.begin() as db:
        sess = DaySession(chat_id=chat, session_date=day, status='active')
        db.add(sess); db.flush()
        asyncio.run(_post_q1(bot, db, chat, sess.session_id, day, False))
        db.flush()
        row = db.scalar(select(WeeklyReport).where(WeeklyReport.q1_session_id == sess.session_id))
        assert db.get(SessionMessage, (sess.session_id, 'Q1')).message_id == row.photo_message_id
        return row.id, sess.session_id, row.photo_message_id


@pytest.mark.parametrize('chat', [-1, 1])
def test_new_days_have_low_cards_and_working_buttons(env, chat):
    from io import BytesIO
    from PIL import Image
    factory, bot, worker = env
    ids = [post(factory, bot, chat, day) for day in (DAY, DAY+timedelta(days=1), DAY+timedelta(days=6))]
    assert len({mid for _, _, mid in ids}) == 3
    assert [worker.get(rid).period_start for rid, _, _ in ids] == [
        date(2026,10,19), date(2026,10,19), date(2026,10,26)]
    assert bot.send_photo.await_count == 3
    bot.send_message.assert_not_awaited()
    bot.get_chat.assert_not_awaited()
    for call in bot.send_photo.await_args_list:
        assert Image.open(BytesIO(call.kwargs['photo'].data)).size == (840, 328)
        assert any(b.callback_data == 'q1:plus' for row in call.kwargs['reply_markup'].inline_keyboard for b in row)
        assert [b.callback_data for b in call.kwargs['reply_markup'].inline_keyboard[1]] == ['q1:yesterday']
        assert units(call.kwargs['caption']) <= 1024


def test_same_photo_refreshes_marks_and_closed_buttons(env):
    factory, bot, worker = env
    rid, sid, mid = post(factory, bot)
    with factory.begin() as db:
        db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=-1, event_n=1))
        db.get(WeeklyReport, rid).revision += 1
    asyncio.run(worker.deliver(rid))
    media = bot.edit_message_media.await_args.kwargs
    assert media['message_id'] == mid and media['media'].parse_mode == 'HTML'
    assert 'Кто сегодня какал?' in media['media'].caption
    assert any(b.callback_data == 'q1:plus' for row in media['reply_markup'].inline_keyboard for b in row)
    with factory.begin() as db:
        db.get(DaySession, sid).status = 'closed'
        asyncio.run(_lock_q1(bot, db, -1, sid))
    asyncio.run(worker.deliver(rid))
    payload = bot.edit_message_caption.await_args.kwargs
    assert 'Сессия закрыта' in payload['caption']
    assert payload['reply_markup'].inline_keyboard[0][0].callback_data == 'q1:forgot'
    assert bot.send_photo.await_count == 1
    bot.edit_message_text.assert_not_awaited()


def test_daily_counter_is_sent_before_calendar_render_and_upload(env, monkeypatch):
    from app.services import weekly_reports
    factory, bot, worker = env
    rid, sid, mid = post(factory, bot)
    with factory.begin() as db:
        db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=-1, event_n=1, source='restored'))
        db.get(WeeklyReport, rid).revision += 1
    order = []
    render = weekly_reports.shared_image

    async def caption(**kwargs):
        assert kwargs['message_id'] == mid
        assert '💩(1)' in kwargs['caption']
        order.append('caption')

    def image(*args):
        assert order == ['caption']
        assert worker.get(rid).delivered_revision == 1
        order.append('render')
        return render(*args)

    async def media(**kwargs):
        assert kwargs['message_id'] == mid
        assert kwargs['media'].caption == bot.edit_message_caption.await_args.kwargs['caption']
        order.append('media')

    bot.edit_message_caption.side_effect = caption
    bot.edit_message_media.side_effect = media
    monkeypatch.setattr(weekly_reports, 'shared_image', image)
    asyncio.run(worker.deliver(rid))
    assert order == ['caption', 'render', 'media']
    assert worker.get(rid).delivered_revision == worker.get(rid).revision


@pytest.mark.parametrize('failure_stage', ['render', 'upload'])
def test_calendar_failure_keeps_published_counter_and_retries_only_image(env, monkeypatch, failure_stage):
    from app.services import weekly_reports
    factory, bot, worker = env
    rid, sid, _ = post(factory, bot)
    old = worker.get(rid)
    with factory.begin() as db:
        db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=-1, event_n=1, source='restored'))
        db.get(WeeklyReport, rid).revision += 1
    render = weekly_reports.shared_image

    def broken_render(*args):
        raise RuntimeError('test renderer unavailable')

    if failure_stage == 'render':
        monkeypatch.setattr(weekly_reports, 'shared_image', broken_render)
    else:
        bot.edit_message_media.side_effect = TimeoutError('test upload timeout')
    asyncio.run(worker.deliver(rid))
    row = worker.get(rid)
    assert row.caption_hash != old.caption_hash
    assert row.visual_hash == old.visual_hash and row.card_hash == old.card_hash
    assert row.delivered_revision == old.delivered_revision < row.revision
    assert row.attempts == 1 and not row.disabled
    assert '💩(1)' in bot.edit_message_caption.await_args.kwargs['caption']
    monkeypatch.setattr(weekly_reports, 'shared_image', render)
    bot.edit_message_media.side_effect = None
    asyncio.run(worker.deliver(rid))
    bot.edit_message_caption.assert_awaited_once()
    bot.send_photo.assert_awaited_once()
    assert worker.get(rid).delivered_revision == worker.get(rid).revision
    assert worker.get(rid).attempts == 0


@pytest.mark.parametrize('change_stage', ['caption', 'render'])
def test_new_mark_between_caption_and_image_skips_stale_media(env, monkeypatch, change_stage):
    from app.services import weekly_reports
    factory, bot, worker = env
    rid, sid, _ = post(factory, bot)
    with factory.begin() as db:
        db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=-1, event_n=1, source='restored'))
        db.get(WeeklyReport, rid).revision += 1
    render = weekly_reports.shared_image

    def add_second_mark():
        with factory.begin() as db:
            db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=-1, event_n=2, source='restored'))
            db.get(WeeklyReport, rid).revision += 1

    async def caption(**kwargs):
        add_second_mark()

    def delayed_render(*args):
        add_second_mark()
        return render(*args)

    if change_stage == 'caption':
        bot.edit_message_caption.side_effect = caption
    else:
        monkeypatch.setattr(weekly_reports, 'shared_image', delayed_render)
    asyncio.run(worker.deliver(rid))
    bot.edit_message_media.assert_not_awaited()
    assert worker.pending()[0] == [rid]
    assert worker.wake.is_set()
    assert worker.get(rid).delivered_revision == 1
    bot.edit_message_caption.side_effect = None
    monkeypatch.setattr(weekly_reports, 'shared_image', render)
    asyncio.run(worker.deliver(rid))
    assert '💩(2)' in bot.edit_message_caption.await_args.kwargs['caption']
    assert '💩(2)' in bot.edit_message_media.await_args.kwargs['media'].caption
    assert worker.get(rid).delivered_revision == worker.get(rid).revision


def test_private_questions_survive_card_refresh_then_return_to_overview(env):
    factory, bot, worker = env
    rid, sid, mid = post(factory, bot, 1)
    with factory.begin() as db:
        asyncio.run(edit_question(bot, db, chat_id=1, message_id=mid, text='Консистенция?',
                                  reply_markup=q2_keyboard(private_flow=True, event_n=1)))
    asyncio.run(worker.deliver(rid))
    assert bot.edit_message_caption.await_args.kwargs['caption'] == 'Консистенция?'
    with factory.begin() as db:
        db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=1, event_n=1))
        db.get(WeeklyReport, rid).revision += 1
    asyncio.run(worker.deliver(rid))
    payload = bot.edit_message_media.await_args.kwargs
    assert payload['media'].caption == 'Консистенция?'
    assert payload['reply_markup'].inline_keyboard[0][0].callback_data.startswith('q2:set:')
    with factory.begin() as db:
        # Mini App returns the personal message to Q1, via the same durable publisher.
        assert queue_photo_questions(db, current_messages(db, 1, 1)) == []
    asyncio.run(worker.deliver(rid))
    assert 'Твоя личная сессия' in bot.edit_message_caption.await_args.kwargs['caption']
    assert worker.get(rid).q1_flow_text is None


def test_legacy_text_messages_keep_their_transport(env):
    factory, bot, _ = env
    with factory.begin() as db:
        asyncio.run(edit_question(bot, db, chat_id=-1, message_id=999, text='Текст',
                                  reply_markup=q1_keyboard(True)))
        payloads = [{'chat_id': -1, 'message_id': 999, 'text': 'Текст'}]
        assert queue_photo_questions(db, payloads) == payloads
    bot.edit_message_text.assert_awaited_once()
    bot.send_photo.assert_not_awaited()


def test_large_caption_preserves_mentions_and_handles_unicode():
    text = '💩 Кто сегодня какал?\nУчастники:\n' + '\n'.join(
        f'<a href="tg://user?id={n}">Участник 💩 &amp; друг {n}</a> — 💩(123) | стрик 365 дн.' for n in range(100))
    caption = question_caption(text)
    assert units(caption) <= 1024
    assert caption.count('<a ') == caption.count('</a>')
    assert caption.endswith('Полный список и отметки: /app')
    assert 'Участник 💩 & друг 0' in plain_text(caption)
    assert units(question_caption('<b>' + '💩'*2000 + '</b>')) <= 1024


def test_seven_daily_messages_share_one_render_per_visual_change(env, monkeypatch):
    from unittest.mock import Mock
    from app.services import report_image_cache as cache
    cache.clear_image_cache()
    render = Mock(wraps=cache.renderer.render_card)
    monkeypatch.setattr(cache.renderer, 'render_card', render)
    factory, bot, worker = env
    monday = DAY - timedelta(days=DAY.weekday())
    posts = [post(factory, bot, day=monday+timedelta(days=n)) for n in range(7)]
    assert render.call_count == 1
    with factory.begin() as db:
        db.add(PoopEvent(session_id=posts[0][1], user_id=1, origin_chat_id=-1, event_n=1))
        for rid, _, _ in posts:
            db.get(WeeklyReport, rid).revision += 1
    for rid, _, _ in posts:
        asyncio.run(worker.deliver(rid))
    assert render.call_count == 2
    assert bot.edit_message_media.await_count == 7
    calls = [c.kwargs for c in bot.edit_message_media.await_args_list]
    assert len({c['media'].media.data for c in calls}) == 1
    assert len({c['media'].caption for c in calls}) == 7
    assert {c['message_id'] for c in calls} == {mid for _, _, mid in posts}
    assert all(worker.get(rid).revision == worker.get(rid).delivered_revision for rid, _, _ in posts)


def test_private_caption_change_skips_render_after_cache_loss(env, monkeypatch):
    from unittest.mock import Mock
    from app.services import report_image_cache as cache
    factory, bot, worker = env
    rid, _, mid = post(factory, bot, 1)
    cache.clear_image_cache()
    render = Mock(side_effect=AssertionError('Caption-only refresh must not render'))
    monkeypatch.setattr(cache.renderer, 'render_card', render)
    with factory.begin() as db:
        asyncio.run(edit_question(bot, db, chat_id=1, message_id=mid, text='Самочувствие?',
                                  reply_markup=q2_keyboard(private_flow=True, event_n=1)))
    worker = ReportWorker(bot, factory, 'unused')
    asyncio.run(worker.deliver(rid))
    render.assert_not_called()
    bot.edit_message_media.assert_not_awaited()
    assert bot.edit_message_caption.await_args.kwargs['caption'] == 'Самочувствие?'
    assert worker.get(rid).revision == worker.get(rid).delivered_revision


def test_old_photo_shrinks_on_next_refresh_without_reposting(env):
    from io import BytesIO
    from PIL import Image
    factory, bot, worker = env
    rid, sid, mid = post_legacy_photo(factory, bot)
    with factory.begin() as db:
        db.get(WeeklyReport, rid).revision += 1
    asyncio.run(worker.deliver(rid))
    payload = bot.edit_message_media.await_args.kwargs
    assert payload['message_id'] == mid
    assert Image.open(BytesIO(payload['media'].media.data)).size == (840, 328)
    assert worker.get(rid).delivered_revision == worker.get(rid).revision
    assert bot.send_photo.await_count == 1


def test_mark_during_render_does_not_publish_an_obsolete_empty_question(env, monkeypatch):
    factory, bot, worker = env
    rid, sid, mid = post(factory, bot)
    with factory.begin() as db:
        db.get(WeeklyReport, rid).revision += 1
    snapshot = worker.snapshot

    def delayed_snapshot(report_id):
        old = snapshot(report_id)
        # Another user's callback commits while the old view is being rendered.
        with factory.begin() as db:
            db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=-1, event_n=1,
                             source='restored'))
            db.get(WeeklyReport, rid).revision += 1
        return old

    monkeypatch.setattr(worker, 'snapshot', delayed_snapshot)
    asyncio.run(worker.deliver(rid))
    bot.edit_message_media.assert_not_awaited()
    bot.edit_message_caption.assert_not_awaited()
    assert worker.get(rid).delivered_revision == 1
    assert worker.get(rid).attempts == 0
    assert worker.pending()[0] == [rid]
    assert worker.wake.is_set()

    monkeypatch.setattr(worker, 'snapshot', snapshot)
    asyncio.run(worker.deliver(rid))
    payload = bot.edit_message_media.await_args.kwargs
    assert payload['message_id'] == mid
    assert '💩(1)' in payload['media'].caption
    assert worker.get(rid).delivered_revision == worker.get(rid).revision


def test_question_disabled_during_render_is_not_edited(env, monkeypatch):
    factory, bot, worker = env
    rid, sid, _ = post(factory, bot)
    with factory.begin() as db:
        db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=-1, event_n=1))
        db.get(WeeklyReport, rid).revision += 1
    snapshot = worker.snapshot

    def disabled_snapshot(report_id):
        old = snapshot(report_id)
        with factory.begin() as db:
            db.get(WeeklyReport, rid).disabled = True
        return old

    monkeypatch.setattr(worker, 'snapshot', disabled_snapshot)
    asyncio.run(worker.deliver(rid))
    bot.edit_message_media.assert_not_awaited()
    bot.edit_message_caption.assert_not_awaited()
    assert worker.get(rid).delivered_revision == 1


def test_closing_deleted_private_question_keeps_marks_without_owner_alert(env):
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import EditMessageCaption
    factory, bot, worker = env
    worker.owner_id = 99
    rid, sid, mid = post(factory, bot, 1)
    with factory.begin() as db:
        db.add(PoopEvent(session_id=sid, user_id=1, origin_chat_id=1, event_n=1))
        db.get(WeeklyReport, rid).revision += 1
    asyncio.run(worker.deliver(rid))
    with factory.begin() as db:
        db.get(DaySession, sid).status = 'closed'
        asyncio.run(_lock_q1(bot, db, 1, sid))
    bot.edit_message_caption.side_effect = TelegramBadRequest(
        method=EditMessageCaption(chat_id=1, message_id=mid),
        message='Bad Request: message to edit not found')
    asyncio.run(worker.deliver(rid))
    assert worker.get(rid).disabled
    assert worker.pending() == ([], None)
    bot.send_message.assert_not_awaited()
    bot.send_photo.assert_awaited_once()
    with factory() as db:
        assert db.scalar(select(PoopEvent.id).where(PoopEvent.session_id == sid)) is not None
