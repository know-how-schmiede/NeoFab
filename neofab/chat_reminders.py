"""Read receipts and delayed, personal digests for order chats."""
from datetime import datetime, timedelta
from email.message import EmailMessage
from urllib.parse import urlsplit

from itsdangerous import URLSafeTimedSerializer, BadSignature
from sqlalchemy import func, or_, text

from models import (db, User, Order, OrderMessage, OrderReadStatus,
                    UserOrderCategoryPermission, UserOrderAreaPreference,
                    ChatReminderState, ChatEmailDelivery)


def normalize_public_url(value):
    value = str(value or "").strip().rstrip("/")
    try:
        parts = urlsplit(value)
        if (parts.scheme not in {"http", "https"} or not parts.hostname
                or parts.username or parts.password or parts.query or parts.fragment
                or any(char.isspace() for char in value)):
            return ""
        parts.port  # Validate malformed/out-of-range ports.
    except ValueError:
        return ""
    return value


def create_chat_read_token(app, order_id, user_id, message_id):
    return URLSafeTimedSerializer(app.secret_key, salt="chat-read").dumps(
        [order_id, user_id, message_id])


def mark_chat_read(app, order_id, user_id, token):
    """Only acknowledge the rendered snapshot, never a newer message."""
    try:
        bound_order, bound_user, message_id = URLSafeTimedSerializer(
            app.secret_key, salt="chat-read").loads(token, max_age=86400)
    except (BadSignature, ValueError, TypeError):
        return False
    if bound_order != order_id or bound_user != user_id:
        return False
    message = db.session.get(OrderMessage, message_id)
    if message is None or message.order_id != order_id:
        return False
    db.session.execute(text("""
        INSERT INTO order_read_status (order_id, user_id, last_read_at, last_read_message_id)
        VALUES (:order_id, :user_id, :created_at, :message_id)
        ON CONFLICT(order_id, user_id) DO UPDATE SET
            last_read_at = CASE WHEN excluded.last_read_message_id > last_read_message_id
                               THEN excluded.last_read_at ELSE last_read_at END,
            last_read_message_id = MAX(last_read_message_id, excluded.last_read_message_id)
    """), dict(order_id=order_id, user_id=user_id, created_at=message.created_at, message_id=message.id))
    db.session.commit()
    return True


def unread_chat_times(user_id, order_ids):
    """Dashboard badges share the same watermark as reminder selection."""
    result = {order_id: None for order_id in order_ids}
    if order_ids:
        rows = (db.session.query(OrderMessage.order_id, func.max(OrderMessage.created_at))
                .outerjoin(OrderReadStatus, (OrderReadStatus.order_id == OrderMessage.order_id)
                           & (OrderReadStatus.user_id == user_id))
                .filter(OrderMessage.order_id.in_(order_ids), OrderMessage.user_id != user_id,
                        OrderMessage.id > func.coalesce(OrderReadStatus.last_read_message_id, 0))
                .group_by(OrderMessage.order_id).all())
        result.update(dict(rows))
    return result


def due_chat_messages(user, now, delay_minutes=None):
    """Current recipient filters mirror new-order category/area notifications."""
    from config import DEFAULT_SETTINGS, parse_chat_reminder_delay_minutes
    delay_minutes = parse_chat_reminder_delay_minutes(delay_minutes) or DEFAULT_SETTINGS["chat_reminder_delay_minutes"]
    state = db.session.get(ChatReminderState, 1)
    if not state or not user.is_active or user.deleted_at or not user.chat_email_enabled:
        return []
    permission = db.session.query(UserOrderCategoryPermission.id).filter(
        UserOrderCategoryPermission.user_id == user.id,
        UserOrderCategoryPermission.category_id == Order.category_id,
        UserOrderCategoryPermission.can_manage.is_(True),
    ).exists()
    areas = db.session.query(UserOrderAreaPreference.id).filter(
        UserOrderAreaPreference.user_id == user.id)
    matching_area = or_(~areas.exists(), areas.filter(UserOrderAreaPreference.area_id == Order.area_id).exists())
    staff = permission & matching_area if user.role in {"admin", "worker"} else False
    read = db.session.query(OrderReadStatus.last_read_message_id).filter(
        OrderReadStatus.user_id == user.id, OrderReadStatus.order_id == OrderMessage.order_id,
    ).scalar_subquery()
    delivered = db.session.query(ChatEmailDelivery.user_id).filter(
        ChatEmailDelivery.user_id == user.id, ChatEmailDelivery.message_id == OrderMessage.id,
    ).exists()
    return (OrderMessage.query.join(Order, Order.id == OrderMessage.order_id)
            .filter(Order.is_archived.is_(False),
                    or_(Order.user_id == user.id, staff), OrderMessage.user_id != user.id,
                    OrderMessage.created_at >= state.introduced_at,
                    OrderMessage.created_at <= now - timedelta(minutes=delay_minutes),
                    OrderMessage.id > func.coalesce(read, 0), ~delivered)
            .order_by(Order.id, OrderMessage.created_at, OrderMessage.id).all())


def build_chat_digest(user, messages, settings):
    from config import DEFAULT_SETTINGS, parse_chat_reminder_delay_minutes
    from notifications import _normalize_language, _notification_footer, _user_display_name
    from time_utils import format_app_datetime
    language = _normalize_language(user.language)
    minutes = (parse_chat_reminder_delay_minutes(settings.get("chat_reminder_delay_minutes"))
               or DEFAULT_SETTINGS["chat_reminder_delay_minutes"])
    labels = {
        "de": ("NeoFab: Ungelesene Chat-Nachrichten", f"Diese Nachrichten sind seit mindestens {minutes} Minuten ungelesen.", "Auftrag", "Chat öffnen"),
        "en": ("NeoFab: Unread chat messages", f"These messages have been unread for at least {minutes} minutes.", "Order", "Open chat"),
        "fr": ("NeoFab : Messages non lus", f"Ces messages sont non lus depuis au moins {minutes} minutes.", "Commande", "Ouvrir le chat"),
    }[language]
    email = EmailMessage()
    email["Subject"], email["From"], email["To"] = labels[0], settings["smtp_from_address"], user.email
    lines = [labels[1]]
    previous = None
    for message in messages:
        if message.order_id != previous:
            previous = message.order_id
            link = settings["public_base_url"] + f"/orders/{previous}?tab=communication"
            lines.extend(["", f"{labels[2]} #{previous}: {message.order.title}", f"{labels[3]}: {link}"])
        preview = " ".join(message.content.split())
        if len(preview) > 200:
            preview = preview[:199] + "…"
        lines.extend([f"{_user_display_name(message.user)} — {format_app_datetime(message.created_at, settings)}", preview])
    lines.extend(_notification_footer(settings, settings["public_base_url"], language))
    email.set_content("\n".join(lines))
    return email


def send_chat_reminders(app, *, dry_run=False, now=None):
    from config import load_app_settings, is_email_action_enabled
    from notifications import _send_message
    now = now or datetime.utcnow()
    result = dict(users=0, messages=0, sent=0, failed=0, skipped="")
    settings = load_app_settings(app, force_reload=True)
    if not is_email_action_enabled(settings, "unread_chat"):
        result["skipped"] = "disabled"
    elif not normalize_public_url(settings.get("public_base_url")):
        result["skipped"] = "public_base_url missing or invalid"
    elif not all(settings.get(key) for key in ("smtp_host", "smtp_port", "smtp_from_address")):
        result["skipped"] = "SMTP not configured"
    if result["skipped"]:
        app.logger.warning("Chat reminders skipped: %s", result["skipped"])
        return result
    user_ids = [row[0] for row in db.session.query(User.id).filter(
        User.is_active.is_(True), User.deleted_at.is_(None), User.chat_email_enabled.is_(True)).all()]
    db.session.rollback()
    for user_id in user_ids:
        try:
            if not dry_run:
                # As with new-order mail: serialize selection + SMTP + receipts
                # with SQLite's write lock, including concurrent CLI runs.
                db.session.execute(text("UPDATE user SET id = id WHERE id = :id"), {"id": user_id})
            db.session.expire_all()
            user = db.session.get(User, user_id)
            settings = load_app_settings(app, force_reload=True)
            if (not user or not is_email_action_enabled(settings, "unread_chat")
                    or not normalize_public_url(settings.get("public_base_url"))
                    or not all(settings.get(k) for k in ("smtp_host", "smtp_port", "smtp_from_address"))):
                db.session.rollback()
                continue
            settings = dict(settings, public_base_url=normalize_public_url(settings["public_base_url"]))
            messages = due_chat_messages(user, now, settings.get("chat_reminder_delay_minutes"))
            if not messages:
                db.session.rollback()
                continue
            result["users"] += 1
            result["messages"] += len(messages)
            if dry_run:
                db.session.rollback()
                continue
            _send_message(settings, build_chat_digest(user, messages, settings))
            for message in messages:
                db.session.add(ChatEmailDelivery(user_id=user.id, message_id=message.id,
                                                order_id=message.order_id, delivered_at=now))
            db.session.commit()
            result["sent"] += 1
        except Exception:
            db.session.rollback()
            result["failed"] += 1
            app.logger.exception("Chat reminder failed for user %s", user_id)
    app.logger.info("Chat reminders: %s (dry_run=%s)", result, dry_run)
    return result
