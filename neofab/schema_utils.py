from __future__ import annotations

from sqlalchemy import text

from models import db


def ensure_order_reupload_schema() -> None:
    """Add the pending reupload marker without changing historical order states."""
    columns = {row[1] for row in db.session.execute(text("PRAGMA table_info(orders)"))}
    if columns and "has_reupload" not in columns:
        db.session.execute(text("ALTER TABLE orders ADD COLUMN has_reupload BOOLEAN NOT NULL DEFAULT 0"))
        db.session.commit()


def ensure_chat_reminder_schema() -> None:
    """Preserve historical reads and exclude pre-upgrade messages, once only."""
    from datetime import datetime
    from models import ChatReminderState, ChatEmailDelivery

    columns = {row[1] for row in db.session.execute(text("PRAGMA table_info(user)"))}
    if "chat_email_enabled" not in columns:
        db.session.execute(text("ALTER TABLE user ADD COLUMN chat_email_enabled BOOLEAN NOT NULL DEFAULT 1"))
    columns = {row[1] for row in db.session.execute(text("PRAGMA table_info(order_read_status)"))}
    if "last_read_message_id" not in columns:
        db.session.execute(text("ALTER TABLE order_read_status ADD COLUMN last_read_message_id INTEGER NOT NULL DEFAULT 0"))
        db.session.execute(text("""
            UPDATE order_read_status SET last_read_message_id = COALESCE((
                SELECT MAX(id) FROM order_messages
                WHERE order_id = order_read_status.order_id
                  AND created_at <= order_read_status.last_read_at
            ), 0)
        """))
    connection = db.session.connection()
    ChatReminderState.__table__.create(connection, checkfirst=True)
    ChatEmailDelivery.__table__.create(connection, checkfirst=True)
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_order_messages_chat_due ON order_messages (created_at, order_id)"))
    db.session.execute(text("""
        INSERT INTO chat_reminder_state (id, introduced_at) VALUES (1, :now)
        ON CONFLICT(id) DO NOTHING
    """), {"now": datetime.utcnow()})
    db.session.commit()


def ensure_new_order_notification_schema() -> None:
    """Suppress historical orders and remember successful deliveries per address."""
    columns = {row[1] for row in db.session.execute(text("PRAGMA table_info(orders)"))}
    if "new_order_notified_at" not in columns:
        db.session.execute(text("ALTER TABLE orders ADD COLUMN new_order_notified_at DATETIME"))
        db.session.execute(text("UPDATE orders SET new_order_notified_at = CURRENT_TIMESTAMP"))
    db.session.execute(text("""
        CREATE TABLE IF NOT EXISTS new_order_email_deliveries (
            order_id INTEGER NOT NULL,
            email VARCHAR(255) NOT NULL,
            PRIMARY KEY (order_id, email)
        )
    """))
    db.session.commit()


def ensure_order_id_sequence_table() -> None:
    """
    Maintain a monotonic order id sequence independent of SQLite rowid reuse.
    Existing installations are initialized to the current maximum order id.
    """
    db.session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS order_id_sequence (
                name VARCHAR(50) PRIMARY KEY,
                last_id INTEGER NOT NULL DEFAULT 0
            )
            """
        )
    )
    max_order_id = db.session.execute(text("SELECT COALESCE(MAX(id), 0) FROM orders")).scalar() or 0
    db.session.execute(
        text(
            """
            INSERT INTO order_id_sequence (name, last_id)
            VALUES ('orders', :max_order_id)
            ON CONFLICT(name) DO UPDATE SET
                last_id = CASE
                    WHEN order_id_sequence.last_id < excluded.last_id THEN excluded.last_id
                    ELSE order_id_sequence.last_id
                END
            """
        ),
        {"max_order_id": int(max_order_id)},
    )
    db.session.commit()


def reserve_next_order_id() -> int:
    """
    Reserve the next order id. The caller commits it together with the order.
    """
    db.session.execute(
        text("UPDATE order_id_sequence SET last_id = last_id + 1 WHERE name = 'orders'")
    )
    next_id = db.session.execute(
        text("SELECT last_id FROM order_id_sequence WHERE name = 'orders'")
    ).scalar()
    if next_id is None:
        ensure_order_id_sequence_table()
        return reserve_next_order_id()
    return int(next_id)


def reset_order_id_sequence() -> None:
    """
    Reset order ids after every order has been deleted.
    """
    remaining_orders = db.session.execute(text("SELECT COUNT(*) FROM orders")).scalar() or 0
    if int(remaining_orders) != 0:
        raise ValueError("Cannot reset order id sequence while orders still exist.")
    db.session.execute(
        text(
            """
            INSERT INTO order_id_sequence (name, last_id)
            VALUES ('orders', 0)
            ON CONFLICT(name) DO UPDATE SET last_id = 0
            """
        )
    )


def ensure_training_playlist_schema() -> None:
    """
    Ensure the training_playlists table and playlist_id column exist.
    SQLite only; safe to call multiple times.
    """
    db.create_all()

    columns = db.session.execute(text("PRAGMA table_info(training_videos)")).fetchall()
    if any(row[1] == "playlist_id" for row in columns):
        return

    db.session.execute(text("ALTER TABLE training_videos ADD COLUMN playlist_id INTEGER"))
    db.session.commit()
