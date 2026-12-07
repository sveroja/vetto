"""Application Factory des Stundenplantools."""
import os
import secrets
from pathlib import Path

from flask import Flask, g

from .extensions import csrf, db

APP_NAME = "VETTO"
APP_LANGNAME = "Vocational Education Timetable Organizer"

BASE_DIR = Path(__file__).resolve().parent.parent


def _secret_key(instance_dir: Path) -> str:
    """SECRET_KEY aus der Umgebung, sonst einmalig erzeugt in instance/."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    datei = instance_dir / "secret_key"
    if not datei.exists():
        datei.write_text(secrets.token_hex(32), encoding="ascii")
    return datei.read_text(encoding="ascii")


def create_app(instance_dir=None, **config) -> Flask:
    # Alles Veränderliche liegt in instance/ (später das Docker-Volume).
    instance_dir = Path(instance_dir or BASE_DIR / "instance")
    instance_dir.mkdir(parents=True, exist_ok=True)

    app = Flask(__name__, instance_path=str(instance_dir.resolve()))
    app.config.update(
        SECRET_KEY=_secret_key(instance_dir),
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(instance_dir / 'stundenplan.db').resolve()}",
        SESSION_COOKIE_SAMESITE="Lax",
        # Die Übersicht bleibt beim Planen lange offen: Token nicht ablaufen lassen.
        WTF_CSRF_TIME_LIMIT=None,
        BACKUP_DIR="",
        BACKUP_ANZAHL=30,
    )
    app.config.update(config)

    db.init_app(app)
    csrf.init_app(app)

    from . import migration, models, schuljahre, versionen
    from .cli import register_cli
    from .routes import bp, start
    from .sicherung import Sicherung

    app.register_blueprint(start)
    app.register_blueprint(bp)
    register_cli(app)

    with app.app_context():
        migration.aktualisieren()
        db.create_all()
        models.fachgruppen_anlegen()
        schuljahre.erstes_anlegen()
        versionen.erste_version_anlegen(schuljahre.alle_jahre())

    sicherung = app.extensions["sicherung"] = Sicherung(
        instance_dir, app.config["BACKUP_DIR"], max(1, app.config["BACKUP_ANZAHL"])
    )

    @app.template_filter("stunden")
    def stunden_filter(wert):
        """25.0 -> 25, 25.5 -> 25,5"""
        return f"{wert:g}".replace(".", ",")

    app.add_template_filter(models.jahr_name)

    @app.context_processor
    def _navigation():
        return {
            "app_name": APP_NAME,
            "app_langname": APP_LANGNAME,
            "nav_kuk": models.alle_kuk(g.jahr),
            "jahr": g.jahr,
            "alle_jahre": schuljahre.alle_jahre(),
            "aktuelles_jahr": schuljahre.aktuelles_jahr(),
            "wochen": models.WOCHEN,
            "faecher": models.FAECHER,
            "sicherung": sicherung,
        }

    @app.after_request
    def _no_cache(response):
        # Der Plan ändert sich laufend, F5 soll immer den aktuellen Stand zeigen.
        response.headers["Cache-Control"] = "no-store"
        return response

    return app
