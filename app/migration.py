"""Bringt ältere Datenbanken auf das aktuelle Schema (create_all ändert keine Tabellen)."""
import sqlite3
from contextlib import closing

from sqlalchemy import inspect, text

from .extensions import db
from .models import Eintrag


def aktualisieren():
    eintrag_mit_woche()
    eintrag_mit_fach()


def eintrag_mit_fach():
    pruefer = inspect(db.engine)
    if not pruefer.has_table("eintrag"):
        return
    if "fach" not in {s["name"] for s in pruefer.get_columns("eintrag")}:
        with db.engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE eintrag ADD COLUMN fach VARCHAR(4) NOT NULL DEFAULT ''"
            ))


def eintrag_mit_woche():
    """Woche A/B einführen. SQLite kann den alten Unique-Constraint nicht ändern,
    darum wird die Tabelle neu aufgebaut. Vorher entsteht eine Sicherungskopie."""
    pruefer = inspect(db.engine)
    if not pruefer.has_table("eintrag"):
        return
    spalten = {s["name"] for s in pruefer.get_columns("eintrag")}
    if "woche" in spalten:
        return

    pfad = db.engine.url.database
    with closing(sqlite3.connect(pfad)) as quelle, \
            closing(sqlite3.connect(f"{pfad}.vor-woche-ab.bak")) as ziel:
        quelle.backup(ziel)

    # Bisherige Stunden "alle zwei Wochen" werden zu Woche A.
    woche = "CASE WHEN zweiwoechentlich THEN 'A' ELSE '' END" \
        if "zweiwoechentlich" in spalten else "''"
    with db.engine.connect() as conn:
        conn.execute(text("BEGIN IMMEDIATE"))
        conn.execute(text("ALTER TABLE eintrag RENAME TO eintrag_alt"))
        Eintrag.__table__.create(conn)
        conn.execute(text(
            "INSERT INTO eintrag (id, kuk_id, fachgruppe_id, tag, stunde, woche, text) "
            f"SELECT id, kuk_id, fachgruppe_id, tag, stunde, {woche}, text FROM eintrag_alt"
        ))
        conn.execute(text("DROP TABLE eintrag_alt"))
        conn.commit()
