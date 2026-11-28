"""Regression tests for reopening orders through real upload and dashboard routes."""
import ast
from datetime import datetime
from io import BytesIO
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from jinja2 import ChoiceLoader, DictLoader
from sqlalchemy import func, or_, text
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import Forbidden
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "neofab"))
import config
import models
from gcode_metadata import extract_gcode_metadata
from schema_utils import ensure_order_reupload_schema
from status_messages import PRINT_JOB_STATUS_DEFS, build_status_context

TREE = ast.parse((ROOT / "neofab/app.py").read_text(encoding="utf-8"))
ACTIONS = {
    "upload_file": ("model_file", "part.stl", models.OrderFile, "3d_print"),
    "upload_image": ("image_file", "photo.png", models.OrderImage, "3d_print"),
    "upload_video": ("video_file", "clip.mp4", models.OrderVideo, "3d_print"),
    "upload_poster_file": ("poster_file", "poster.pdf", models.OrderPosterFile, "plotter"),
    "create_procurement_article": (None, None, models.OrderProcurementArticle, "procurement"),
    "upload_print_job": ("gcode_file", "part.gcode", models.OrderPrintJob, "3d_print"),
}


def load_function(name, namespace):
    node = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), namespace)
    return namespace[name]


class OrderReuploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Flask(__name__, template_folder=str(ROOT / "neofab/templates"))
        self.app.config.update(SECRET_KEY="test", SQLALCHEMY_DATABASE_URI="sqlite://")
        for key in ("UPLOAD_FOLDER", "IMAGE_UPLOAD_FOLDER", "VIDEO_UPLOAD_FOLDER",
                    "POSTER_UPLOAD_FOLDER", "GCODE_UPLOAD_FOLDER", "PROCUREMENT_NOTE_UPLOAD_FOLDER"):
            self.app.config[key] = self.temp.name
        for endpoint, rule in (("order_detail", "/orders/<int:order_id>"),
                               ("dashboard", "/dashboard"), ("new_order", "/orders/new")):
            self.app.add_url_rule(rule, endpoint, lambda **kwargs: "")
        self.app.jinja_loader = ChoiceLoader([
            DictLoader({"base.html": "{% block content %}{% endblock %}"}),
            self.app.jinja_loader,
        ])
        models.db.init_app(self.app)
        context = self.app.app_context()
        context.push()
        self.addCleanup(context.pop)
        self.addCleanup(models.db.engine.dispose)
        self.addCleanup(models.db.session.remove)
        models.db.create_all()
        self.user = models.User(email="worker@example.test", password_hash="unused", role="worker",
                                dashboard_hide_completed=True)
        self.categories = {key: models.OrderCategory(key=key, name=key)
                           for key in ("3d_print", "plotter", "procurement")}
        models.db.session.add_all([self.user, *self.categories.values()])
        models.db.session.commit()
        translations = json.loads((ROOT / "i18n/de.json").read_text(encoding="utf-8"))
        self.trans = lambda key: translations.get(key, key)
        self.ns = vars(models).copy()
        self.ns.update(
            app=self.app, current_user=self.user, request=request, session=session,
            redirect=redirect, url_for=url_for, flash=flash, abort=abort,
            os=os, Path=Path, datetime=datetime, math=math, func=func, or_=or_,
            secure_filename=secure_filename, can_view_order=lambda *args: True,
            get_visible_order_tabs=lambda *args: ["general", "files", "posters", "articles", "print-jobs"],
            inject_globals=lambda: {"t": self.trans},
            get_status_context=lambda trans: build_status_context({}, trans),
            update_order_file_preview=Mock(), save_image_thumbnail=Mock(),
            save_poster_thumbnail=lambda *args: False, analyze_poster_coverage=lambda *args: None,
            normalize_poster_size=lambda size: "A1", MAX_UPLOAD_SIZE_MB=10,
            write_audit_log=Mock(), _send_relevant_order_status_email=Mock(),
            send_admin_order_notification=Mock(), extract_gcode_metadata=extract_gcode_metadata,
            PRINT_JOB_STATUS_VALUES=[item["key"] for item in PRINT_JOB_STATUS_DEFS],
            current_print_start_time=datetime.utcnow,
            render_template=render_template, load_app_settings=lambda app: config.DEFAULT_SETTINGS,
            DASHBOARD_COLUMN_DEFS=config.DASHBOARD_COLUMN_DEFS,
            DASHBOARD_ROWS_PER_PAGE_OPTIONS=config.DASHBOARD_ROWS_PER_PAGE_OPTIONS,
            DEFAULT_SETTINGS=config.DEFAULT_SETTINGS,
            normalize_dashboard_columns=config.normalize_dashboard_columns,
            unread_chat_times=lambda *args: {}, ANNOUNCEMENT_PRIORITY_META={},
            _new_announcement_form_token=lambda: "test",
        )
        for name in ("get_order_category", "is_3d_print_order", "is_plotter_order", "is_procurement_order",
                     "sync_plotter_order_status_from_posters", "sync_procurement_order_status_from_articles",
                     "sync_3d_order_status_from_print_jobs", "ensure_procurement_article_position_numbers"):
            load_function(name, self.ns)
        self.route = load_function("order_detail", self.ns)
        self.dashboard = load_function("dashboard", self.ns)
        self.app.jinja_env.globals.update(t=self.trans, current_user=self.user,
                                         fmt_datetime=lambda value, fmt="%Y-%m-%d": value.strftime(fmt))

    def order(self, action, status="completed"):
        category = self.categories[ACTIONS[action][3]]
        order = models.Order(title="Reupload " + action, user=self.user, status=status, category=category)
        models.db.session.add(order)
        models.db.session.commit()
        return order

    def upload(self, order, action, invalid=False, **values):
        field, filename, _model, _category = ACTIONS[action]
        data = {"action": action}
        if field:
            data[field] = (BytesIO(b"test content"), "invalid.exe" if invalid else filename)
        elif not invalid:
            data["article_name"] = "Additional paper"
        data.update(values)
        with self.app.test_request_context(f"/orders/{order.id}", method="POST", data=data):
            response = self.route(order.id)
            self.assertEqual(response.status_code, 302)
        models.db.session.expire_all()

    def dashboard_html(self, query=""):
        with self.app.test_request_context("/dashboard" + query):
            return self.dashboard()

    def test_all_new_content_types_reopen_and_persist(self):
        for action, (_field, _filename, model, _category) in ACTIONS.items():
            with self.subTest(action=action):
                order = self.order(action)
                self.upload(order, action)
                self.assertEqual(order.status, "in_progress")
                self.assertTrue(order.has_reupload)
                entry = model.query.filter_by(order_id=order.id).one()
                if action != "create_procurement_article":
                    path = Path(self.temp.name) / f"order_{order.id}" / entry.stored_name
                    self.assertEqual(path.read_bytes(), b"test content")
                mail = self.ns["_send_relevant_order_status_email"]
                self.assertEqual(mail.call_args.args[2], "completed")

    def test_new_content_after_finished_children(self):
        for action in ("upload_poster_file", "create_procurement_article", "upload_print_job"):
            with self.subTest(action=action):
                order = self.order(action)
                model = ACTIONS[action][2]
                values = dict(order_id=order.id)
                if action == "create_procurement_article":
                    values.update(article_name="Old paper", status="delivered")
                else:
                    values.update(original_name="old", stored_name="old",
                                  status="printed" if action == "upload_poster_file" else "finished")
                    if action == "upload_poster_file":
                        values["file_type"] = "pdf"
                models.db.session.add(model(**values))
                models.db.session.commit()
                self.upload(order, action)
                self.assertEqual(order.status, "in_progress")
                self.assertTrue(order.has_reupload)

    def test_even_finished_print_upload_reopens_completed_order(self):
        order = self.order("upload_print_job")
        self.upload(order, "upload_print_job", print_status="finished")
        self.assertEqual(models.OrderPrintJob.query.filter_by(order_id=order.id).one().status, "finished")
        self.assertEqual(order.status, "in_progress")
        self.assertTrue(order.has_reupload)

    def test_additional_posters_and_articles_keep_reopened_orders_in_progress(self):
        for action in ("upload_poster_file", "create_procurement_article"):
            with self.subTest(action=action):
                order = self.order(action)
                self.upload(order, action)
                self.upload(order, action)
                self.assertEqual(order.status, "in_progress")
                self.assertTrue(order.has_reupload)

    def test_invalid_uploads_do_not_reopen_or_create_entries(self):
        for action, (_field, _filename, model, _category) in ACTIONS.items():
            with self.subTest(action=action):
                order = self.order(action)
                self.upload(order, action, invalid=True)
                self.assertEqual(order.status, "completed")
                self.assertFalse(order.has_reupload)
                self.assertEqual(model.query.filter_by(order_id=order.id).count(), 0)

    def test_missing_files_do_not_reopen(self):
        for action, (field, *_rest) in ACTIONS.items():
            if not field:
                continue
            with self.subTest(action=action):
                order = self.order(action)
                with self.app.test_request_context("/orders/1", method="POST", data={"action": action}):
                    self.assertEqual(self.route(order.id).status_code, 302)
                self.assertEqual(order.status, "completed")
                self.assertFalse(order.has_reupload)

    def test_uploads_to_other_states_do_not_get_reupload_badge(self):
        for action in ACTIONS:
            for status in ("new", "in_progress", "on_hold", "cancelled"):
                with self.subTest(action=action, status=status):
                    order = self.order(action, status)
                    self.upload(order, action)
                    self.assertFalse(order.has_reupload)
                    if status == "cancelled":
                        self.assertEqual(order.status, "cancelled")

    def test_save_failure_does_not_reopen(self):
        order = self.order("upload_file")
        with patch.object(FileStorage, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.upload(order, "upload_file")
        models.db.session.rollback()
        self.assertEqual(order.status, "completed")
        self.assertFalse(order.has_reupload)
        self.assertEqual(models.OrderFile.query.count(), 0)

    def test_forbidden_upload_does_not_reopen(self):
        order = self.order("upload_file")
        self.ns["can_view_order"] = lambda *args: False
        with self.assertRaises(Forbidden):
            self.upload(order, "upload_file")
        self.assertEqual(order.status, "completed")
        self.assertFalse(order.has_reupload)

    def test_repeated_uploads_keep_badge_and_closing_clears_it(self):
        for terminal_status in ("completed", "cancelled"):
            with self.subTest(status=terminal_status):
                order = self.order("upload_file")
                self.upload(order, "upload_file")
                self.upload(order, "upload_image")
                self.assertTrue(order.has_reupload)
                order.status = "on_hold"
                models.db.session.commit()
                self.assertTrue(order.has_reupload)
                order.status = terminal_status
                models.db.session.commit()
                models.db.session.expire_all()
                self.assertFalse(order.has_reupload)
                if terminal_status == "completed":
                    self.upload(order, "upload_file")
                    self.assertTrue(order.has_reupload)

    def test_automatic_completion_clears_badge(self):
        for action, sync, finished_status in (
            ("upload_poster_file", "sync_plotter_order_status_from_posters", "printed"),
            ("create_procurement_article", "sync_procurement_order_status_from_articles", "delivered"),
            ("upload_print_job", "sync_3d_order_status_from_print_jobs", "finished"),
        ):
            with self.subTest(action=action):
                order = self.order(action)
                self.upload(order, action)
                ACTIONS[action][2].query.filter_by(order_id=order.id).one().status = finished_status
                self.ns[sync](order)
                models.db.session.commit()
                models.db.session.expire_all()
                self.assertEqual(order.status, "completed")
                self.assertFalse(order.has_reupload)

    def test_dashboard_hides_completed_and_shows_reupload_for_staff(self):
        order = self.order("upload_file")
        for role in ("worker", "admin"):
            self.user.role = role
            models.db.session.commit()
            self.assertNotIn(order.title, self.dashboard_html())
        self.upload(order, "upload_file")
        for role in ("worker", "admin"):
            with self.subTest(role=role):
                self.user.role = role
                models.db.session.commit()
                html = self.dashboard_html()
                self.assertIn(order.title, html)
                self.assertIn("Nachtrag", html)
                self.assertIn(self.trans("order_reupload_hint"), html)
                self.assertIn(order.title, self.dashboard_html("?hide_completed=1&status=in_progress"))
        order.status = "completed"
        models.db.session.commit()
        self.assertNotIn(order.title, self.dashboard_html())
        self.assertNotIn("Nachtrag", self.dashboard_html("?hide_completed=0"))

    def test_existing_database_migration_is_repeatable(self):
        order = self.order("upload_file")
        models.db.session.execute(text("ALTER TABLE orders DROP COLUMN has_reupload"))
        models.db.session.commit()
        ensure_order_reupload_schema()
        ensure_order_reupload_schema()
        models.db.session.expire_all()
        self.assertEqual(order.status, "completed")
        self.assertFalse(order.has_reupload)
        self.upload(order, "upload_file")
        ensure_order_reupload_schema()
        models.db.session.expire_all()
        self.assertTrue(order.has_reupload)
        self.assertEqual(order.status, "in_progress")

    def test_migration_before_first_database_initialization(self):
        models.db.session.execute(text("DROP TABLE orders"))
        models.db.session.commit()
        ensure_order_reupload_schema()
        models.db.create_all()
        order = self.order("upload_file", "new")
        self.assertFalse(order.has_reupload)


if __name__ == "__main__":
    unittest.main()
