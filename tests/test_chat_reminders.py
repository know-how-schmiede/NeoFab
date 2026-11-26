"""Unread chat digests and read snapshots, without the production app/database."""
import ast
from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask, abort, jsonify, redirect, request, url_for
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "neofab"))
from models import (db, User, Order, OrderCategory, OrderArea, OrderMessage, OrderReadStatus,
                    UserOrderCategoryPermission, UserOrderAreaPreference, ChatReminderState, ChatEmailDelivery)
from chat_reminders import (due_chat_messages, send_chat_reminders, build_chat_digest,
                            create_chat_read_token, mark_chat_read, normalize_public_url, unread_chat_times)
from schema_utils import ensure_chat_reminder_schema

NOW = datetime(2026, 11, 26, 12)
SETTINGS = dict(smtp_host="smtp.example.test", smtp_port=587, smtp_from_address="neofab@example.test",
                public_base_url="https://example.test/neofab", email_actions={"unread_chat": "enabled"})


class ChatReminderTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.log_folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.log_folder.cleanup)
        self.app.config.update(SECRET_KEY="test", SQLALCHEMY_DATABASE_URI="sqlite://", TESTING=True)
        self.app.config["NEOFAB_LOG_FOLDER"] = self.log_folder.name
        db.init_app(self.app)
        context = self.app.app_context()
        context.push()
        self.addCleanup(context.pop)
        self.addCleanup(db.engine.dispose)
        self.addCleanup(db.session.remove)
        db.create_all()
        self.owner = User(email="owner@example.test", password_hash="unused", language="de")
        self.worker = User(email="worker@example.test", password_hash="unused", role="worker")
        self.category = OrderCategory(key="3d", name="3D")
        self.area = OrderArea(name="A", short_name="A")
        self.order = Order(title="Print", user=self.owner, category=self.category, area=self.area)
        db.session.add_all([self.owner, self.worker, self.order,
                            ChatReminderState(id=1, introduced_at=NOW-timedelta(days=3))])
        db.session.flush()
        db.session.add(UserOrderCategoryPermission(user_id=self.worker.id, category_id=self.category.id))
        db.session.commit()

    def message(self, hours=25, *, author=None, order=None, content="Question"):
        message = OrderMessage(order=order or self.order, user=author or self.worker,
                               content=content, created_at=NOW-timedelta(hours=hours))
        db.session.add(message)
        db.session.commit()
        return message

    def send(self, settings=None, **kwargs):
        with patch("config.load_app_settings", return_value=settings or SETTINGS), patch("notifications._send_message") as smtp:
            result = send_chat_reminders(self.app, now=NOW, **kwargs)
        return result, smtp

    def test_24_hour_boundary_and_own_messages(self):
        self.message(23.999)
        due = self.message(24)
        older = self.message(24.001)
        self.message(author=self.owner)
        self.assertEqual([m.id for m in due_chat_messages(self.owner, NOW)], [older.id, due.id])

    def test_configurable_15_minute_boundary(self):
        self.message(14.99/60)
        due = self.message(15/60)
        older = self.message(15.01/60)
        self.assertEqual([m.id for m in due_chat_messages(self.owner, NOW, 15)], [older.id, due.id])
        self.assertEqual(due_chat_messages(self.owner, NOW), [])

    def test_dispatch_and_mail_text_use_configured_delay(self):
        self.message(15/60)
        result, smtp = self.send(settings={**SETTINGS, "chat_reminder_delay_minutes": 15})
        self.assertEqual(result["sent"], 1)
        self.assertIn("15 Minuten", smtp.call_args.args[1].get_content())

    def test_delay_config_roundtrip_defaults_and_validation(self):
        import config
        self.assertEqual(config.parse_chat_reminder_delay_minutes("15"), 15)
        self.assertEqual(config.parse_chat_reminder_delay_minutes(1440), 1440)
        for invalid in (0, -1, "", "15.5", 15.5, True, "text", 525601):
            self.assertIsNone(config.parse_chat_reminder_delay_minutes(invalid))
        with tempfile.TemporaryDirectory() as folder, \
             patch("config.SETTINGS_FILE", Path(folder)/"settings.json"), \
             patch("config._settings_cache", None), patch("config._settings_mtime", None):
            self.assertEqual(config.load_app_settings(self.app, force_reload=True)["chat_reminder_delay_minutes"], 1440)
            for value, expected in ((15, 15), (1440, 1440), (-1, 1440), ("15.5", 1440)):
                config.save_app_settings(self.app, {"chat_reminder_delay_minutes": value})
                self.assertEqual(config.load_app_settings(self.app, force_reload=True)["chat_reminder_delay_minutes"], expected)

    def test_historical_archived_and_read_messages_are_excluded(self):
        self.message(73)
        current = self.message()
        token = create_chat_read_token(self.app, self.order.id, self.owner.id, current.id)
        self.assertTrue(mark_chat_read(self.app, self.order.id, self.owner.id, token))
        self.assertEqual(due_chat_messages(self.owner, NOW), [])
        self.message()
        self.order.is_archived = True
        db.session.commit()
        self.assertEqual(due_chat_messages(self.owner, NOW), [])

    def test_current_category_and_area_filters_for_workers_and_admins(self):
        self.message(author=self.owner)
        area_b = OrderArea(name="B", short_name="B")
        db.session.add(area_b)
        db.session.commit()
        for role in ("worker", "admin"):
            self.worker.role = role
            self.assertEqual(len(due_chat_messages(self.worker, NOW)), 1)
            preference = UserOrderAreaPreference(user_id=self.worker.id, area_id=area_b.id)
            db.session.add(preference)
            db.session.commit()
            self.assertEqual(due_chat_messages(self.worker, NOW), [])
            preference.area_id = self.area.id
            db.session.commit()
            self.assertEqual(len(due_chat_messages(self.worker, NOW)), 1)
            self.order.area_id = None
            db.session.commit()
            self.assertEqual(due_chat_messages(self.worker, NOW), [])
            db.session.delete(preference)
            self.order.area_id = self.area.id
            db.session.commit()
        UserOrderCategoryPermission.query.delete()
        db.session.commit()
        self.assertEqual(due_chat_messages(self.worker, NOW), [])

    def test_inactive_deleted_and_opted_out_users(self):
        self.message()
        for key, value in (("is_active", False), ("deleted_at", NOW), ("chat_email_enabled", False)):
            original = getattr(self.owner, key)
            setattr(self.owner, key, value)
            self.assertEqual(due_chat_messages(self.owner, NOW), [])
            setattr(self.owner, key, original)

    def test_one_personal_digest_across_orders_and_no_repeat(self):
        self.message()
        other = Order(title="Other", user=self.owner, category=self.category)
        db.session.add(other)
        db.session.commit()
        self.message(order=other)
        result, smtp = self.send()
        self.assertEqual((result["sent"], result["messages"]), (1, 2))
        email = smtp.call_args.args[1]
        self.assertEqual(email["To"], self.owner.email)
        self.assertIn("Ungelesene", email["Subject"])
        self.assertIn(f"/orders/{other.id}?tab=communication", email.get_content())
        self.assertEqual(ChatEmailDelivery.query.count(), 2)
        result, smtp = self.send()
        smtp.assert_not_called()
        self.assertEqual(result["sent"], 0)
        self.message(24)
        result, smtp = self.send()
        self.assertEqual((result["sent"], result["messages"]), (1, 1))

    def test_failure_is_retried_without_resending_successful_users(self):
        self.message()
        self.message(author=self.owner)
        def fail_owner(settings, email):
            if email["To"] == self.owner.email:
                raise OSError("SMTP unavailable")
        with patch("config.load_app_settings", return_value=SETTINGS), \
             patch("notifications._send_message", side_effect=fail_owner):
            result = send_chat_reminders(self.app, now=NOW)
        self.assertEqual((result["sent"], result["failed"]), (1, 1))
        result, smtp = self.send()
        self.assertEqual(result["sent"], 1)
        self.assertEqual(smtp.call_args.args[1]["To"], self.owner.email)

    def test_disabled_or_missing_configuration_and_dry_run(self):
        self.message()
        for change in ({"smtp_host": ""}, {"public_base_url": ""},
                       {"public_base_url": "javascript:alert(1)"}, {"email_actions": {"unread_chat": "disabled"}}):
            with patch("config.load_app_settings", return_value={**SETTINGS, **change}), \
                 patch("notifications._send_message") as smtp:
                result = send_chat_reminders(self.app, now=NOW)
                self.assertTrue(result["skipped"])
                smtp.assert_not_called()
        result, smtp = self.send(dry_run=True)
        self.assertEqual(result["messages"], 1)
        smtp.assert_not_called()
        self.assertEqual(ChatEmailDelivery.query.count(), 0)

    def test_read_snapshot_is_monotonic_and_does_not_read_newer_messages(self):
        first = self.message()
        token = create_chat_read_token(self.app, self.order.id, self.owner.id, first.id)
        second = self.message()
        self.assertTrue(mark_chat_read(self.app, self.order.id, self.owner.id, token))
        self.assertEqual([m.id for m in due_chat_messages(self.owner, NOW)], [second.id])
        newest = create_chat_read_token(self.app, self.order.id, self.owner.id, second.id)
        self.assertTrue(mark_chat_read(self.app, self.order.id, self.owner.id, newest))
        self.assertTrue(mark_chat_read(self.app, self.order.id, self.owner.id, token))
        self.assertEqual(OrderReadStatus.query.one().last_read_message_id, second.id)
        self.assertFalse(mark_chat_read(self.app, self.order.id, self.worker.id, token))
        self.assertFalse(mark_chat_read(self.app, self.order.id, self.owner.id, "invalid"))

    def test_digest_languages_and_200_character_preview(self):
        message = self.message(content="x"*300 + " SECRET_END")
        for lang, title in (("de", "Ungelesene"), ("en", "Unread"), ("fr", "non lus")):
            self.owner.language = lang
            email = build_chat_digest(self.owner, [message], SETTINGS)
            self.assertIn(title, email["Subject"])
            self.assertIn("x"*199 + "…", email.get_content())
            self.assertNotIn("SECRET_END", email.get_content())

    def test_url_validation(self):
        for value in ("https://example.test/path/", "http://127.0.0.1:8080"):
            self.assertEqual(normalize_public_url(value), value.rstrip("/"))
        for value in ("ftp://host", "https://user:pass@host", "https://host?q=x", "https://host#x",
                      "https://host:bad", "https://bad host"):
            self.assertEqual(normalize_public_url(value), "")

    def test_dashboard_badges_share_receipts_and_ignore_own_messages(self):
        self.message(author=self.owner)
        self.assertIsNone(unread_chat_times(self.owner.id, [self.order.id])[self.order.id])
        message = self.message()
        self.assertEqual(unread_chat_times(self.owner.id, [self.order.id])[self.order.id], message.created_at)
        token = create_chat_read_token(self.app, self.order.id, self.owner.id, message.id)
        mark_chat_read(self.app, self.order.id, self.owner.id, token)
        self.assertIsNone(unread_chat_times(self.owner.id, [self.order.id])[self.order.id])
        self.assertEqual(unread_chat_times(self.owner.id, []), {})

    def test_migration_preserves_reads_and_initialization_time(self):
        message = self.message()
        db.session.add(OrderReadStatus(order_id=self.order.id, user_id=self.owner.id, last_read_at=NOW))
        db.session.commit()
        db.session.execute(text("ALTER TABLE order_read_status DROP COLUMN last_read_message_id"))
        db.session.execute(text("ALTER TABLE user DROP COLUMN chat_email_enabled"))
        ChatReminderState.query.delete()
        db.session.commit()
        ensure_chat_reminder_schema()
        db.session.expire_all()
        introduced = db.session.get(ChatReminderState, 1).introduced_at
        self.assertEqual(OrderReadStatus.query.one().last_read_message_id, message.id)
        ensure_chat_reminder_schema()
        self.assertEqual(db.session.get(ChatReminderState, 1).introduced_at, introduced)
        self.assertEqual(due_chat_messages(self.owner, NOW+timedelta(days=1)), [])

    def test_read_route_authorization_and_form_fallback(self):
        source = ast.parse((ROOT / "neofab/app.py").read_text(encoding="utf-8"))
        node = next(n for n in source.body if isinstance(n, ast.FunctionDef) and n.name == "order_messages_read")
        node.decorator_list = []
        namespace = dict(app=self.app, Order=Order, current_user=self.owner, request=request,
                         abort=abort, jsonify=jsonify, redirect=redirect, url_for=url_for,
                         mark_chat_read=mark_chat_read, can_view_order=lambda order, user: order.user_id == user.id)
        exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), namespace)
        self.app.add_url_rule("/orders/<int:order_id>/messages/read", "read", namespace["order_messages_read"], methods=["POST"])
        self.app.add_url_rule("/orders/<int:order_id>", "order_detail", lambda order_id: "")
        client = self.app.test_client()
        message = self.message()
        token = create_chat_read_token(self.app, self.order.id, self.owner.id, message.id)
        path = f"/orders/{self.order.id}/messages/read"
        self.assertEqual(client.post(path, json={"token": token}).status_code, 200)
        self.assertEqual(client.post(path, data={"token": token}).status_code, 302)
        self.assertEqual(client.post(path, json={"token": "invalid"}).status_code, 400)
        self.assertEqual(client.post(path, json=["invalid"]).status_code, 400)
        namespace["current_user"] = self.worker
        self.assertEqual(client.post(path, json={"token": token}).status_code, 403)

    def test_parallel_runs_deliver_each_message_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        with tempfile.TemporaryDirectory() as folder:
            app = Flask("parallel-chat")
            app.config.update(SECRET_KEY="test", SQLALCHEMY_DATABASE_URI="sqlite:///"+str(Path(folder)/"test.db"))
            db.init_app(app)
            with app.app_context():
                db.create_all()
                owner = User(email="owner@example.test", password_hash="unused")
                sender = User(email="sender@example.test", password_hash="unused")
                order = Order(title="Concurrent", user=owner)
                db.session.add_all([owner, sender, order, ChatReminderState(id=1, introduced_at=NOW-timedelta(days=3))])
                db.session.flush()
                db.session.add(OrderMessage(user=sender, order=order, content="Hello", created_at=NOW-timedelta(hours=25)))
                db.session.commit()
            barrier = Barrier(2)
            def run():
                with app.app_context():
                    barrier.wait(timeout=5)
                    return send_chat_reminders(app, now=NOW)
            try:
                with patch("config.load_app_settings", return_value=SETTINGS), patch("notifications._send_message") as smtp:
                    with ThreadPoolExecutor(max_workers=2) as executor:
                        results = list(executor.map(lambda _: run(), range(2)))
                    self.assertEqual(smtp.call_count, 1)
                    self.assertEqual(sum(r["sent"] for r in results), 1)
                    self.assertEqual(sum(r["failed"] for r in results), 0)
                with app.app_context():
                    self.assertEqual(ChatEmailDelivery.query.count(), 1)
            finally:
                with app.app_context():
                    db.session.remove()
                    db.engine.dispose()

    def test_read_and_permission_change_before_dispatch_are_respected(self):
        message = self.message()
        token = create_chat_read_token(self.app, self.order.id, self.owner.id, message.id)
        self.assertTrue(mark_chat_read(self.app, self.order.id, self.owner.id, token))
        self.message(author=self.owner)
        UserOrderCategoryPermission.query.delete()
        db.session.commit()
        result, smtp = self.send()
        smtp.assert_not_called()
        self.assertEqual(result["sent"], 0)

    def test_cli_dry_run_and_failed_exit(self):
        import click
        node = next(n for n in ast.parse((ROOT / "neofab/app.py").read_text(encoding="utf-8")).body
                    if isinstance(n, ast.FunctionDef) and n.name == "send_chat_reminders_command")
        node.decorator_list = []
        namespace = dict(app=self.app, click=click, send_chat_reminders=send_chat_reminders)
        exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), namespace)
        command = click.command("send-chat-reminders")(click.option("--dry-run", is_flag=True)(namespace["send_chat_reminders_command"]))
        self.app.cli.add_command(command)
        self.message()
        with patch("config.load_app_settings", return_value=SETTINGS), patch("notifications._send_message") as smtp:
            result = self.app.test_cli_runner().invoke(args=["send-chat-reminders", "--dry-run"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("'messages': 1", result.output)
            smtp.assert_not_called()
            smtp.side_effect = OSError("SMTP unavailable")
            result = self.app.test_cli_runner().invoke(args=["send-chat-reminders"])
            self.assertNotEqual(result.exit_code, 0)
        self.assertEqual(ChatEmailDelivery.query.count(), 0)

    def test_personal_preference_saved_independently_of_status_mail(self):
        from flask import session
        import models
        from test_profile_order_defaults import load_function
        namespace = vars(models).copy()
        namespace.update(current_user=self.owner, request=request, session=session,
                         inject_globals=lambda: {"t": lambda key: key}, flash=lambda *args: None,
                         redirect=redirect, url_for=lambda endpoint: "/"+endpoint,
                         SUPPORTED_LANGS=("de", "en", "fr"))
        profile = load_function("profile", namespace)
        for enabled in (True, False):
            data = dict(email=self.owner.email, status_email_enabled="on")
            if enabled:
                data["chat_email_enabled"] = "on"
            with self.app.test_request_context("/profile", method="POST", data=data):
                self.assertEqual(profile().status_code, 302)
                self.assertEqual(self.owner.chat_email_enabled, enabled)
                self.assertTrue(self.owner.status_email_enabled)

    def test_admin_url_validation_roundtrip_and_delivery_cleanup(self):
        from flask_login import LoginManager
        from routes.admin import create_admin_blueprint
        from config import DEFAULT_SETTINGS
        login = LoginManager(self.app)
        login.user_loader(lambda key: db.session.get(User, int(key)))
        self.owner.role = "admin"
        db.session.commit()
        self.app.register_blueprint(create_admin_blueprint(lambda: lambda key: key))
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["_user_id"] = str(self.owner.id)
            session["_fresh"] = True
        data = dict(form_type="email", smtp_host="smtp.test", smtp_port="587",
                    smtp_from_address="sender@example.test", public_base_url="https://example.test/neofab/",
                    chat_reminder_delay_minutes="15")
        with patch("routes.admin.load_app_settings", return_value={**DEFAULT_SETTINGS, **SETTINGS}), \
             patch("routes.admin.save_app_settings") as save:
            self.assertEqual(client.post("/admin/settings", data=data).status_code, 302)
            self.assertEqual(save.call_args.args[1]["public_base_url"], "https://example.test/neofab")
            self.assertEqual(save.call_args.args[1]["chat_reminder_delay_minutes"], 15)
            save.reset_mock()
            data["public_base_url"] = "https://user:pass@example.test"
            # An invalid POST renders the form; replace rendering to avoid unrelated layout setup.
            with patch("routes.admin.render_template", return_value="invalid"):
                self.assertEqual(client.post("/admin/settings", data=data).status_code, 200)
            save.assert_not_called()
            data["public_base_url"] = "https://example.test"
            for invalid in ("0", "-1", "15.5", "", "invalid", "525601"):
                data["chat_reminder_delay_minutes"] = invalid
                with patch("routes.admin.render_template", return_value="invalid"):
                    self.assertEqual(client.post("/admin/settings", data=data).status_code, 200)
                save.assert_not_called()
        message = self.message(author=self.owner)
        db.session.add(ChatEmailDelivery(user_id=self.worker.id, message_id=message.id, order_id=self.order.id))
        db.session.commit()
        self.assertEqual(client.post(f"/admin/users/{self.worker.id}/delete").status_code, 302)
        self.assertEqual(ChatEmailDelivery.query.count(), 0)
        db.session.add(ChatEmailDelivery(user_id=self.owner.id, message_id=message.id, order_id=self.order.id))
        db.session.commit()
        for key in ("UPLOAD_FOLDER", "IMAGE_UPLOAD_FOLDER", "VIDEO_UPLOAD_FOLDER", "GCODE_UPLOAD_FOLDER",
                    "POSTER_UPLOAD_FOLDER", "PROCUREMENT_NOTE_UPLOAD_FOLDER"):
            self.app.config[key] = str(Path(self.log_folder.name) / key)
        order_id = self.order.id
        self.assertEqual(client.post(f"/admin/orders/{order_id}/delete").status_code, 302)
        self.assertIsNone(db.session.get(Order, order_id))
        self.assertEqual(ChatEmailDelivery.query.count(), 0)

    def test_file_database_upgrade_creates_tables_in_same_transaction(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Flask("upgrade-chat")
            app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///"+str(Path(folder)/"legacy.db")
            db.init_app(app)
            with app.app_context():
                try:
                    db.create_all()
                    ChatEmailDelivery.__table__.drop(db.engine)
                    ChatReminderState.__table__.drop(db.engine)
                    db.session.execute(text("ALTER TABLE order_read_status DROP COLUMN last_read_message_id"))
                    db.session.execute(text("ALTER TABLE user DROP COLUMN chat_email_enabled"))
                    db.session.commit()
                    ensure_chat_reminder_schema()
                    ensure_chat_reminder_schema()
                    self.assertIsNotNone(db.session.get(ChatReminderState, 1))
                    self.assertEqual(ChatEmailDelivery.query.count(), 0)
                finally:
                    db.session.remove()
                    db.engine.dispose()

    def test_rendered_fragment_binds_receipt_to_latest_displayed_message(self):
        from flask import render_template
        from jinja2 import FileSystemLoader
        import re
        first = self.message()
        latest = self.message()
        self.app.jinja_loader = FileSystemLoader(str(ROOT / "neofab/templates"))
        self.app.jinja_env.filters["nl2br"] = lambda value: value
        self.app.jinja_env.globals.update(
            fmt_datetime=str, t=lambda key: key,
            chat_read_token=lambda order_id, message_id: create_chat_read_token(
                self.app, order_id, self.owner.id, message_id))
        self.app.add_url_rule("/orders/<int:order_id>/messages/read", "order_messages_read", lambda order_id: "")
        with self.app.test_request_context("/"):
            html = render_template("order_messages_fragment.html", order=self.order, messages=[latest, first])
        token = re.search(r'name="token" value="([^"]+)"', html).group(1)
        self.assertIn(f'data-last-message-id="{latest.id}"', html)
        self.assertTrue(mark_chat_read(self.app, self.order.id, self.owner.id, token))
        self.assertEqual(OrderReadStatus.query.one().last_read_message_id, latest.id)


if __name__ == "__main__":
    unittest.main()
