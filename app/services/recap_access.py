"""Short-lived proof for a read-only recap opened inside its private group.

Telegram can return PARTICIPANT_ID_INVALID for non-admin bots. Only in that
case, match a fresh, in-group callback on the viewer's own /stats to the
Telegram-signed WebApp chat_instance. Never use this for journal access.
"""
import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects.postgresql import insert

from app.db.models import RateLimit
from app.services.command_message_service import get_command_message_id

PROOF_TTL = timedelta(seconds=90)


def _scope(instance):
    return 'recap:' + hashlib.sha256(instance.encode()).hexdigest()[:24]


def remember_launch(db, cb, today):
    msg = cb.message
    if (cb.data != 'stats:open:recap' or msg.chat.type not in {'group', 'supergroup'}
            or msg.chat.username or msg.forward_origin or not cb.chat_instance
            or get_command_message_id(db, msg.chat.id, cb.from_user.id, 'stats', today) != msg.message_id):
        return
    now = datetime.now(UTC)
    db.execute(insert(RateLimit).values(
        chat_id=msg.chat.id, user_id=cb.from_user.id, scope=_scope(cb.chat_instance), last_action_at=now,
    ).on_conflict_do_update(index_elements=['chat_id', 'user_id', 'scope'], set_={'last_action_at': now}))


def launch_matches(db, chat_id, identity):
    instance = identity.get('chat_instance')
    if not instance or identity.get('chat_type') not in {'group', 'supergroup'} or chat_id >= 0:
        return False
    receipt = db.get(RateLimit, (chat_id, identity['user']['id'], _scope(instance)))
    if not receipt:
        return False
    clicked = receipt.last_action_at
    if clicked.tzinfo is None:
        clicked = clicked.replace(tzinfo=UTC)
    issued = datetime.fromtimestamp(identity['auth_date'], UTC)
    return (timedelta(0) <= datetime.now(UTC) - clicked <= PROOF_TTL
            and clicked - timedelta(seconds=5) <= issued <= clicked + PROOF_TTL)
