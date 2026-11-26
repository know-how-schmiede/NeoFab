"""Print-file uploads using the real route and an isolated database."""
import ast
from datetime import datetime
from io import BytesIO
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

from flask import Flask, abort, flash, redirect, request, url_for
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "neofab"))
import models
from gcode_metadata import extract_gcode_metadata
from test_gcode_metadata import BAMBU_STATS, archive_data, slice_plate


class PrintJobUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Flask(__name__)
        self.app.config.update(SECRET_KEY="test", SQLALCHEMY_DATABASE_URI="sqlite://",
                               GCODE_UPLOAD_FOLDER=self.temp.name)
        self.app.add_url_rule("/orders/<int:order_id>", "order_detail", lambda order_id: "")
        models.db.init_app(self.app)
        context = self.app.app_context()
        context.push()
        self.addCleanup(context.pop)
        self.addCleanup(models.db.engine.dispose)
        self.addCleanup(models.db.session.remove)
        models.db.create_all()
        self.user = models.User(email="worker@example.test", password_hash="unused", role="worker")
        self.order = models.Order(title="Bambu print", user=self.user, status="new")
        self.printer = models.PrinterProfile(name="Bambu Lab", machine_hourly_rate=2)
        self.material = models.FilamentMaterial(name="PLA", density_g_cm3=1.24, price_per_kg=20)
        models.db.session.add_all([self.user, self.order, self.printer, self.material])
        models.db.session.commit()
        namespace = vars(models).copy()
        namespace.update(
            app=self.app, current_user=self.user, request=request, redirect=redirect,
            url_for=url_for, flash=flash, abort=abort, os=os, Path=Path, datetime=datetime,
            secure_filename=secure_filename, can_view_order=lambda *args: True,
            get_visible_order_tabs=lambda *args: ["general", "print-jobs"],
            inject_globals=lambda: {"t": lambda key: key}, is_3d_print_order=lambda order: True,
            PRINT_JOB_STATUS_VALUES=["upload", "started", "completed"],
            extract_gcode_metadata=extract_gcode_metadata,
            sync_3d_order_status_from_print_jobs=Mock(), get_status_context=lambda trans: {},
            _send_relevant_order_status_email=Mock(), write_audit_log=Mock(),
        )
        tree = ast.parse((ROOT / "neofab/app.py").read_text(encoding="utf-8"))
        for name in ("order_detail", "apply_gcode_metadata_to_job"):
            node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
            node.decorator_list = []
            exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), namespace)
        self.route = namespace["order_detail"]
        self.backfill = namespace["apply_gcode_metadata_to_job"]
        self.payload = archive_data({"Metadata/slice_info.config": '<config>' + slice_plate() + '</config>',
                                     "Metadata/plate_1.gcode": BAMBU_STATS})

    def upload(self, filename, payload=None, **values):
        data = dict(action="upload_print_job", printer_profile_id=str(self.printer.id),
                    filament_material_id=str(self.material.id),
                    gcode_file=(BytesIO(self.payload if payload is None else payload), filename))
        data.update(values)
        with self.app.test_request_context("/orders/1", method="POST", data=data):
            response = self.route(self.order.id)
            self.assertEqual(response.status_code, 302)
        return models.OrderPrintJob.query.order_by(models.OrderPrintJob.id.desc()).first()

    def test_3mf_upload_preserves_file_and_cost_inputs(self):
        for filename in ("Bambu.gcode.3mf", "Orca.3mf", "Bambu.GCODE.3MF"):
            with self.subTest(filename=filename):
                job = self.upload(filename)
                self.assertEqual(job.original_name, filename)
                path = Path(self.temp.name) / f"order_{self.order.id}" / job.stored_name
                self.assertEqual(path.read_bytes(), self.payload)
                self.assertEqual(job.filesize, len(self.payload))
                self.assertEqual((job.duration_min, job.filament_m, job.filament_g), (29, 3.36, 10.18))
                self.assertEqual(job.printer_profile_id, self.printer.id)
                self.assertEqual(job.filament_material_id, self.material.id)

    def test_manual_values_take_priority(self):
        job = self.upload("Bambu.gcode.3mf", print_duration_min="60",
                          print_filament_m="5.5", print_filament_g="20")
        self.assertEqual((job.duration_min, job.filament_m, job.filament_g), (60, 5.5, 20))

    def test_unsliced_project_can_be_documented_with_manual_values(self):
        job = self.upload("Project.3mf", archive_data({"3D/3dmodel.model": "model"}),
                          print_duration_min="42", print_filament_g="15")
        self.assertEqual((job.duration_min, job.filament_m, job.filament_g), (42, None, 15))

    def test_existing_text_upload_and_invalid_extension(self):
        job = self.upload("Legacy.gcode", BAMBU_STATS)
        self.assertEqual(job.duration_min, 29)
        self.upload("archive.zip")
        self.assertEqual(models.OrderPrintJob.query.count(), 1)

    def test_backfill_reads_3mf_and_preserves_manual_value(self):
        job = self.upload("Bambu.gcode.3mf")
        job.duration_min, job.filament_m, job.filament_g = 90, None, None
        path = Path(self.temp.name) / f"order_{self.order.id}" / job.stored_name
        self.assertTrue(self.backfill(job, path))
        self.assertEqual((job.duration_min, job.filament_m, job.filament_g), (90, 3.36, 10.18))
        self.assertFalse(self.backfill(job, path))


if __name__ == "__main__":
    unittest.main()
