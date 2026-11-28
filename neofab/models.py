from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from sqlalchemy.orm import validates
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


# --- User-Modell -------------------------------------------------------------

class User(UserMixin, db.Model):
    """
    Benutzerkonto mit Login-Daten, Rolle und einigen Profilfeldern.
    """
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(50), nullable=False, default="user")
    language = db.Column(db.String(5), nullable=False, default="en")
    theme_mode = db.Column(db.String(10), nullable=False, default="light")
    dashboard_hide_completed = db.Column(db.Boolean, nullable=False, default=False)
    status_email_enabled = db.Column(db.Boolean, nullable=False, default=True)
    chat_email_enabled = db.Column(db.Boolean, nullable=False, default=True)
    pickup_hours_enabled = db.Column(db.Boolean, nullable=False, default=False)
    pickup_hours_text = db.Column(db.Text)
    pickup_contact_enabled = db.Column(db.Boolean, nullable=False, default=False)
    pickup_contact_text = db.Column(db.Text)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    deleted_at = db.Column(db.DateTime, nullable=True)

    # Zusatzfelder
    salutation = db.Column(db.String(50))   # Anrede
    first_name = db.Column(db.String(100))  # Vorname
    last_name = db.Column(db.String(100))   # Nachname
    address = db.Column(db.String(255))     # Adresse
    position = db.Column(db.String(100))    # Position / Funktion
    cost_center = db.Column(db.String(100)) # Kostenstelle
    study_program = db.Column(db.String(150))  # Studiengang
    note = db.Column(db.Text)              # Freitext / Bemerkung

    # Timestamps
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    last_login_at = db.Column(db.DateTime, nullable=True)

    # Beziehung zu Aufträgen
    orders = db.relationship("Order", back_populates="user", lazy=True)

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class UserActivationToken(db.Model):
    __tablename__ = "user_activation_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    source = db.Column(db.String(50))
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    user = db.relationship("User")


class UserPasswordResetToken(db.Model):
    __tablename__ = "user_password_reset_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    user = db.relationship("User")


# --- Order-Modell ------------------------------------------------------------

class Order(db.Model):
    """
    Auftragskopf: Titel, Beschreibung, Status, Owner,
    optional Material/Farbe, Nachrichten & Dateien.
    """
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)

    title = db.Column(db.String(200), nullable=False)
    new_order_notified_at = db.Column(db.DateTime, nullable=True)
    description = db.Column(db.Text, nullable=True)

    # Oeffentlichkeits-/Projektfelder
    public_allow_poster = db.Column(db.Boolean, nullable=False, default=True)
    public_allow_web = db.Column(db.Boolean, nullable=False, default=True)
    public_allow_social = db.Column(db.Boolean, nullable=False, default=True)
    public_display_name = db.Column(db.String(200))

    summary_short = db.Column(db.String(255))
    summary_long = db.Column(db.Text)
    project_group = db.Column(db.String(255))
    project_purpose = db.Column(db.String(255))
    project_use_case = db.Column(db.String(255))
    learning_points = db.Column(db.Text)
    background_info = db.Column(db.Text)
    project_url = db.Column(db.String(500))

    # Status: "new", "in_progress", "on_hold", "completed", "cancelled"
    status = db.Column(db.String(50), nullable=False, default="new")
    has_reupload = db.Column(db.Boolean, nullable=False, default=False)

    # Material & Farbe (FK)
    category_id = db.Column(db.Integer, db.ForeignKey("order_categories.id"), nullable=True)
    area_id = db.Column(db.Integer, db.ForeignKey("order_areas.id"), nullable=True)
    material_id = db.Column(db.Integer, db.ForeignKey("materials.id"), nullable=True)
    color_id = db.Column(db.Integer, db.ForeignKey("colors.id"), nullable=True)
    cost_center_id = db.Column(db.Integer, db.ForeignKey("cost_centers.id"), nullable=True)
    printer_profile_id = db.Column(db.Integer, db.ForeignKey("printer_profiles.id"), nullable=True)
    filament_material_id = db.Column(db.Integer, db.ForeignKey("filament_materials.id"), nullable=True)

    # Druckschätzung (vorbereitet, noch ohne Logik)
    est_filament_m = db.Column(db.Float, nullable=True)
    est_filament_g = db.Column(db.Float, nullable=True)
    est_time_s = db.Column(db.Integer, nullable=True)
    est_time_s_with_margin = db.Column(db.Integer, nullable=True)
    est_method = db.Column(db.String(50), nullable=True)

    # Besitzer (User)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)

    # Timestamps
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_archived = db.Column(db.Boolean, nullable=False, default=False)
    archived_at = db.Column(db.DateTime, nullable=True)

    # Beziehungen
    user = db.relationship("User", back_populates="orders")
    category = db.relationship("OrderCategory")
    area = db.relationship("OrderArea")
    material = db.relationship("Material")
    color = db.relationship("Color")
    cost_center = db.relationship("CostCenter")
    printer_profile = db.relationship("PrinterProfile")
    filament_material = db.relationship("FilamentMaterial")
    print_jobs = db.relationship("OrderPrintJob", back_populates="order", lazy=True)
    poster_files = db.relationship("OrderPosterFile", back_populates="order", lazy=True)
    procurement_articles = db.relationship("OrderProcurementArticle", back_populates="order", lazy=True)
    messages = db.relationship("OrderMessage", back_populates="order", lazy=True)
    appointment_requests = db.relationship("OrderAppointmentRequest", back_populates="order", lazy=True, order_by="OrderAppointmentRequest.created_at.desc()")
    files = db.relationship("OrderFile", back_populates="order", lazy=True)
    images = db.relationship("OrderImage", back_populates="order", lazy=True)
    videos = db.relationship("OrderVideo", back_populates="order", lazy=True)
    tags_entry = db.relationship("OrderTag", back_populates="order", uselist=False)

    @validates("status")
    def clear_reupload_on_close(self, key, status):
        if status in {"completed", "cancelled"}:
            self.has_reupload = False
        return status

    def reopen_for_new_content(self, previous_status: str | None = None) -> bool:
        """Reopen a completed order after new content has been saved successfully."""
        if (self.status if previous_status is None else previous_status) != "completed":
            return False
        self.status = "in_progress"
        self.has_reupload = True
        return True


# --- OrderCategory -----------------------------------------------------------


class NewOrderEmailDelivery(db.Model):
    __tablename__ = "new_order_email_deliveries"

    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), primary_key=True)
    email = db.Column(db.String(255), primary_key=True)


class OrderCategory(db.Model):
    __tablename__ = "order_categories"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    enabled_tabs = db.Column(db.String(255), nullable=False, default="general,files,communication")
    allowed_worker_roles = db.Column(db.String(255), nullable=False, default="admin")
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    def tab_keys(self) -> list[str]:
        return [item.strip() for item in (self.enabled_tabs or "").split(",") if item.strip()]

    def worker_roles(self) -> set[str]:
        roles = {item.strip() for item in (self.allowed_worker_roles or "").split(",") if item.strip()}
        roles.add("admin")
        return roles


class OrderWorkJob(db.Model):
    __tablename__ = "order_work_jobs"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("order_categories.id"), nullable=True)
    status = db.Column(db.String(50), nullable=False, default="upload")
    machine_name = db.Column(db.String(100))
    material_note = db.Column(db.String(255))
    cost_amount = db.Column(db.Float)
    note = db.Column(db.String(255))
    started_at = db.Column(db.DateTime)
    duration_min = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    order = db.relationship("Order")
    category = db.relationship("OrderCategory")


class UserOrderCategoryPermission(db.Model):
    __tablename__ = "user_order_category_permissions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("order_categories.id"), nullable=False)
    can_manage = db.Column(db.Boolean, nullable=False, default=True)

    user = db.relationship("User")
    category = db.relationship("OrderCategory")

    __table_args__ = (
        db.UniqueConstraint("user_id", "category_id", name="uq_user_order_category_permission"),
    )


class OrderArea(db.Model):
    __tablename__ = "order_areas"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    short_name = db.Column(db.String(30), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class UserOrderAreaPreference(db.Model):
    __tablename__ = "user_order_area_preferences"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    area_id = db.Column(db.Integer, db.ForeignKey("order_areas.id"), nullable=False)

    user = db.relationship("User")
    area = db.relationship("OrderArea")

    __table_args__ = (
        db.UniqueConstraint("user_id", "area_id", name="uq_user_order_area_preference"),
    )


class UserEmailFavorite(db.Model):
    __tablename__ = "user_email_favorites"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    email = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    user = db.relationship("User")

    __table_args__ = (
        db.UniqueConstraint("user_id", "email", name="uq_user_email_favorite"),
    )


class OrderPosterFile(db.Model):
    __tablename__ = "order_poster_files"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    plotter_type_id = db.Column(db.Integer, db.ForeignKey("plotter_types.id"), nullable=True)
    plotter_paper_id = db.Column(db.Integer, db.ForeignKey("plotter_papers.id"), nullable=True)
    poster_size = db.Column(db.String(5), nullable=False, default="A1")
    original_name = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False)
    file_type = db.Column(db.String(20))
    filesize = db.Column(db.Integer)
    note = db.Column(db.String(255))
    status = db.Column(db.String(50), nullable=False, default="open")
    quantity = db.Column(db.Integer, nullable=False, default=1)
    due_date = db.Column(db.Date)
    thumb_path = db.Column(db.String(255))
    coverage_percent = db.Column(db.Float)
    uploaded_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    order = db.relationship("Order", back_populates="poster_files")
    plotter_type = db.relationship("PlotterType")
    plotter_paper = db.relationship("PlotterPaper")


class OrderProcurementArticle(db.Model):
    __tablename__ = "order_procurement_articles"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    article_name = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(50), nullable=False, default="open")
    article_description = db.Column(db.Text)
    supplier = db.Column(db.String(255))
    article_url = db.Column(db.String(1000))
    position_number = db.Column(db.Integer)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    price_per_unit_incl_vat = db.Column(db.Float)
    note_file_original_name = db.Column(db.String(255))
    note_file_stored_name = db.Column(db.String(255))
    note_file_type = db.Column(db.String(20))
    note_file_size = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    order = db.relationship("Order", back_populates="procurement_articles")


# --- OrderMessage (Chat-/Kommunikationseintrag) ------------------------------

class OrderMessage(db.Model):
    __tablename__ = "order_messages"
    __table_args__ = (db.Index("ix_order_messages_chat_due", "created_at", "order_id"),)

    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)

    order = db.relationship("Order", back_populates="messages")
    user = db.relationship("User")


class OrderAppointmentRequest(db.Model):
    __tablename__ = "order_appointment_requests"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    requested_at = db.Column(db.DateTime, nullable=False)
    note = db.Column(db.Text)
    response_note = db.Column(db.Text)
    response_by_user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    proposed_times = db.Column(db.Text)
    proposed_durations = db.Column(db.Text)
    selected_time = db.Column(db.DateTime)
    no_proposal_possible = db.Column(db.Boolean, nullable=False, default=False)
    confirmed_at = db.Column(db.DateTime)
    confirmed_by_user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    order = db.relationship("Order", back_populates="appointment_requests")
    user = db.relationship("User", foreign_keys=[user_id])
    response_by = db.relationship("User", foreign_keys=[response_by_user_id])
    confirmed_by = db.relationship("User", foreign_keys=[confirmed_by_user_id])

    def proposal_datetimes(self):
        values = []
        for raw_value in (self.proposed_times or "").splitlines():
            try:
                values.append(datetime.fromisoformat(raw_value))
            except (TypeError, ValueError):
                continue
        return values

    def proposal_duration_values(self):
        return (self.proposed_durations or "").splitlines()

    def proposal_duration_for(self, index):
        values = self.proposal_duration_values()
        return values[index] if index < len(values) and values[index] else "30"


# --- OrderReadStatus (wann hat welcher User den Auftrag zuletzt gelesen) -----

class OrderReadStatus(db.Model):
    __tablename__ = "order_read_status"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    last_read_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    last_read_message_id = db.Column(db.Integer, nullable=False, default=0)

    order = db.relationship("Order")
    user = db.relationship("User")

    __table_args__ = (
        db.UniqueConstraint("order_id", "user_id", name="uq_order_user"),
    )


# --- Announcement (Mitteilungen) --------------------------------------------

class ChatReminderState(db.Model):
    __tablename__ = "chat_reminder_state"
    id = db.Column(db.Integer, primary_key=True)
    introduced_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class ChatEmailDelivery(db.Model):
    __tablename__ = "chat_email_deliveries"
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    message_id = db.Column(db.Integer, db.ForeignKey("order_messages.id"), primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    delivered_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)



class Announcement(db.Model):
    __tablename__ = "announcements"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(20), nullable=False, default="info")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    updated_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))

    created_by = db.relationship("User", foreign_keys=[created_by_id])
    updated_by = db.relationship("User", foreign_keys=[updated_by_id])
    reads = db.relationship("AnnouncementRead", back_populates="announcement", lazy=True)


# --- AnnouncementRead (per-user archive status) -----------------------------


class AnnouncementRead(db.Model):
    __tablename__ = "announcement_reads"

    id = db.Column(db.Integer, primary_key=True)
    announcement_id = db.Column(db.Integer, db.ForeignKey("announcements.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    read_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    announcement = db.relationship("Announcement", back_populates="reads")
    user = db.relationship("User")

    __table_args__ = (
        db.UniqueConstraint("announcement_id", "user_id", name="uq_announcement_user"),
    )


# --- OrderFile (hochgeladene 3D-Modelle) ------------------------------------

class OrderFile(db.Model):
    """
    Einzelner Datei-Eintrag zu einem Auftrag (z.B. STL oder 3MF).
    """
    __tablename__ = "order_files"

    id = db.Column(db.Integer, primary_key=True)

    # Zugehöriger Auftrag
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)

    # Dateinamen
    original_name = db.Column(db.String(255), nullable=False)  # vom User hochgeladen
    stored_name = db.Column(db.String(255), nullable=False)    # technischer Name auf Platte (mit ID-Präfix)

    # Metadaten
    file_type = db.Column(db.String(20))   # z.B. 'stl' oder '3mf'
    material_id = db.Column(db.Integer, db.ForeignKey("materials.id"))
    color_id = db.Column(db.Integer, db.ForeignKey("colors.id"))
    filesize = db.Column(db.Integer)       # in Bytes
    note = db.Column(db.String(255))       # Bemerkung zum Modell
    quantity = db.Column(db.Integer, nullable=False, default=1)  # benötigte Anzahl
    thumb_sm_path = db.Column(db.String(255))
    thumb_lg_path = db.Column(db.String(255))
    has_3d_preview = db.Column(db.Boolean, nullable=False, default=False)
    preview_status = db.Column(db.String(50))
    uploaded_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    # Beziehung zurück zum Order
    order = db.relationship("Order", back_populates="files")
    material = db.relationship("Material")
    color = db.relationship("Color")


# --- OrderPrintJob (G-Code) --------------------------------------------------


class OrderPrintJob(db.Model):
    __tablename__ = "order_print_jobs"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    printer_profile_id = db.Column(db.Integer, db.ForeignKey("printer_profiles.id"), nullable=True)
    filament_material_id = db.Column(db.Integer, db.ForeignKey("filament_materials.id"), nullable=True)
    original_name = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False)
    note = db.Column(db.String(255))
    status = db.Column(db.String(50), nullable=False, default="upload")
    started_at = db.Column(db.DateTime)
    duration_min = db.Column(db.Integer)
    filament_m = db.Column(db.Float)
    filament_g = db.Column(db.Float)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    filesize = db.Column(db.Integer)
    uploaded_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    order = db.relationship("Order", back_populates="print_jobs")
    printer_profile = db.relationship("PrinterProfile")
    filament_material = db.relationship("FilamentMaterial")


# --- OrderImage ---------------------------------------------------------------


class OrderImage(db.Model):
    __tablename__ = "order_images"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    original_name = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False)
    filesize = db.Column(db.Integer)
    uploaded_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    note = db.Column(db.String(255))

    order = db.relationship("Order", back_populates="images")


# --- OrderVideo ---------------------------------------------------------------


class OrderVideo(db.Model):
    __tablename__ = "order_videos"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    original_name = db.Column(db.String(255), nullable=False)
    stored_name = db.Column(db.String(255), nullable=False)
    file_type = db.Column(db.String(20))
    filesize = db.Column(db.Integer)
    note = db.Column(db.String(255))
    uploaded_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    order = db.relationship("Order", back_populates="videos")


# --- OrderTag -----------------------------------------------------------------


class OrderTag(db.Model):
    __tablename__ = "order_tags"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, unique=True)
    tags = db.Column(db.String(300))

    order = db.relationship("Order", back_populates="tags_entry")


# --- Stammdaten: Material ----------------------------------------------------

class Material(db.Model):
    __tablename__ = "materials"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(255))  # Kurzbeschreibung / Notizen

    def __repr__(self):
        return f"<Material {self.name}>"


# --- Stammdaten: Color -------------------------------------------------------

class Color(db.Model):
    __tablename__ = "colors"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    hex_code = db.Column(db.String(7))  # z.B. '#FF0000'

    def __repr__(self):
        return f"<Color {self.name}>"


# --- Stammdaten: Cost Center -------------------------------------------------


class CostCenter(db.Model):
    __tablename__ = "cost_centers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    note = db.Column(db.Text)
    email = db.Column(db.Text)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    def __repr__(self):
        return f"<CostCenter {self.name}>"


# --- Stammdaten: Printer Profile --------------------------------------------


class PrinterProfile(db.Model):
    __tablename__ = "printer_profiles"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.Text)
    time_factor = db.Column(db.Float, nullable=False, default=1.0)
    time_offset_min = db.Column(db.Integer, nullable=False, default=0)
    machine_hourly_rate = db.Column(db.Float, nullable=False, default=0.0)
    maintenance_hourly_rate = db.Column(db.Float, nullable=False, default=0.0)
    setup_fee = db.Column(db.Float, nullable=False, default=0.0)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f"<PrinterProfile {self.name}>"


# --- Stammdaten: Filament Material ------------------------------------------


class FilamentMaterial(db.Model):
    __tablename__ = "filament_materials"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    filament_diameter_mm = db.Column(db.Float, nullable=False, default=1.75)
    density_g_cm3 = db.Column(db.Float, nullable=False)
    description = db.Column(db.Text)
    price_per_kg = db.Column(db.Float, nullable=False, default=0.0)
    markup_percent = db.Column(db.Float, nullable=False, default=0.0)
    drying_fee = db.Column(db.Float, nullable=False, default=0.0)
    handling_fee = db.Column(db.Float, nullable=False, default=0.0)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    @property
    def price_per_g(self) -> float:
        return (self.price_per_kg or 0.0) / 1000.0

    def __repr__(self):
        return f"<FilamentMaterial {self.name}>"


# --- Stammdaten: Plotter Papier ---------------------------------------------


class PlotterPaper(db.Model):
    __tablename__ = "plotter_papers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.Text)
    price_per_poster = db.Column(db.Float, nullable=False, default=0.0)
    price_per_cm2 = db.Column(db.Float, nullable=False, default=0.0)
    price_per_m2 = db.Column(db.Float, nullable=False, default=0.0)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f"<PlotterPaper {self.name}>"


# --- Stammdaten: Plotter Typ -------------------------------------------------


class PlotterType(db.Model):
    __tablename__ = "plotter_types"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.Text)
    default_paper_id = db.Column(db.Integer, db.ForeignKey("plotter_papers.id"), nullable=True)
    machine_cost_per_poster = db.Column(db.Float, nullable=False, default=0.0)
    maintenance_cost_per_poster = db.Column(db.Float, nullable=False, default=0.0)
    ink_cost_per_m2 = db.Column(db.Float, nullable=False, default=0.0)
    setup_fee = db.Column(db.Float, nullable=False, default=0.0)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    default_paper = db.relationship("PlotterPaper", foreign_keys=[default_paper_id])

    def __repr__(self):
        return f"<PlotterType {self.name}>"


# --- Training Videos (Tutorials) ---------------------------------------------


class TrainingVideo(db.Model):
    __tablename__ = "training_videos"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    youtube_url = db.Column(db.String(500), nullable=False)
    playlist_id = db.Column(db.Integer, db.ForeignKey("training_playlists.id"))
    pdf_filename = db.Column(db.String(255))
    pdf_original_name = db.Column(db.String(255))
    pdf_filesize = db.Column(db.Integer)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    playlist = db.relationship("TrainingPlaylist", backref="videos")

    def __repr__(self):
        return f"<TrainingVideo {self.title}>"


class TrainingPlaylist(db.Model):
    __tablename__ = "training_playlists"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    short_description = db.Column(db.Text)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f"<TrainingPlaylist {self.title}>"


__all__ = [
    "db",
    "User",
    "UserActivationToken",
    "UserPasswordResetToken",
    "Order",
    "NewOrderEmailDelivery",
    "OrderCategory",
    "OrderArea",
    "OrderWorkJob",
    "UserOrderCategoryPermission",
    "UserOrderAreaPreference",
    "UserEmailFavorite",
    "OrderPosterFile",
    "OrderProcurementArticle",
    "OrderMessage",
    "OrderReadStatus",
    "ChatReminderState",
    "ChatEmailDelivery",
    "Announcement",
    "AnnouncementRead",
    "OrderFile",
    "OrderPrintJob",
    "OrderImage",
    "OrderTag",
    "Material",
    "Color",
    "CostCenter",
    "PrinterProfile",
    "FilamentMaterial",
    "PlotterPaper",
    "PlotterType",
    "TrainingVideo",
    "TrainingPlaylist",
]
