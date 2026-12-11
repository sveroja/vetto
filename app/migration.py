"""Bringt ältere Datenbanken auf das aktuelle Schema (create_all ändert keine Tabellen)."""
import sqlite3
from contextlib import closing

from sqlalchemy import inspect, text

from . import models
from .extensions import db
from .models import Eintrag


# Tabellen, deren Schlüssel sich mit dem Schuljahr ändern. Siehe models.py.
KUK_MIT_SCHULJAHR = """
    CREATE TABLE kuk_neu (
        id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
        schuljahr INTEGER NOT NULL REFERENCES schuljahr (beginn),
        vorname VARCHAR(60) NOT NULL, nachname VARCHAR(60) NOT NULL,
        kuerzel VARCHAR(6) NOT NULL, wochenstunden FLOAT NOT NULL,
        CONSTRAINT uq_schuljahr_kuerzel UNIQUE (schuljahr, kuerzel)
    )"""
FELD_MIT_SCHULJAHR = """
    CREATE TABLE feld_neu (
        schuljahr INTEGER NOT NULL REFERENCES schuljahr (beginn),
        fachgruppe_id INTEGER NOT NULL REFERENCES fachgruppe (id),
        tag INTEGER NOT NULL, stunde INTEGER NOT NULL, fach VARCHAR(4) NOT NULL,
        PRIMARY KEY (schuljahr, fachgruppe_id, tag, stunde)
    )"""


def aktualisieren():
    eintrag_mit_woche()
    version_mit_feldern()
    eintrag_mit_fach()
    eintrag_mit_position()
    schuljahr_einfuehren()
    kuk_mit_vakant()
    eintrag_mit_praesenz()
    eintrag_mit_zug()
    version_mit_raeumen()


def _spalten(tabelle):
    pruefer = inspect(db.engine)
    if not pruefer.has_table(tabelle):
        return None
    return {s["name"] for s in pruefer.get_columns(tabelle)}


def _ausfuehren(befehl):
    with db.engine.begin() as conn:
        conn.execute(text(befehl))


def _sichern(anlass):
    pfad = db.engine.url.database
    with closing(sqlite3.connect(pfad)) as quelle, \
            closing(sqlite3.connect(f"{pfad}.vor-{anlass}.bak")) as ziel:
        quelle.backup(ziel)


def eintrag_mit_woche():
    """Woche A/B einführen. SQLite kann den alten Unique-Constraint nicht ändern,
    darum wird die Tabelle neu aufgebaut."""
    spalten = _spalten("eintrag")
    if spalten is None or "woche" in spalten:
        return
    _sichern("woche-ab")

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


def version_mit_feldern():
    """Versionen halten auch die Fächer der Felder fest, ältere hatten noch keine."""
    spalten = _spalten("version")
    if spalten is not None and "felder" not in spalten:
        _ausfuehren("ALTER TABLE version ADD COLUMN felder JSON NOT NULL DEFAULT '[]'")


def eintrag_mit_fach():
    """Eigenes Fach der Person, leer = Fach des Feldes."""
    spalten = _spalten("eintrag")
    if spalten is not None and "fach" not in spalten:
        _ausfuehren("ALTER TABLE eintrag ADD COLUMN fach VARCHAR(4) NOT NULL DEFAULT ''")


def eintrag_mit_position():
    spalten = _spalten("eintrag")
    if spalten is not None and "position" not in spalten:
        _ausfuehren("ALTER TABLE eintrag ADD COLUMN position INTEGER NOT NULL DEFAULT 0")


def kuk_mit_vakant():
    spalten = _spalten("kuk")
    if spalten is not None and "vakant" not in spalten:
        _ausfuehren("ALTER TABLE kuk ADD COLUMN vakant BOOLEAN NOT NULL DEFAULT 0")


def eintrag_mit_praesenz():
    spalten = _spalten("eintrag")
    if spalten is not None and "praesenz" not in spalten:
        _ausfuehren("ALTER TABLE eintrag ADD COLUMN praesenz BOOLEAN NOT NULL DEFAULT 0")


def eintrag_mit_zug():
    spalten = _spalten("eintrag")
    if spalten is not None and "zug" not in spalten:
        _ausfuehren("ALTER TABLE eintrag ADD COLUMN zug VARCHAR(1) NOT NULL DEFAULT 'a'")


def version_mit_raeumen():
    """Versionen halten auch die Räume der Felder fest."""
    spalten = _spalten("version")
    if spalten is not None and "raeume" not in spalten:
        _ausfuehren("ALTER TABLE version ADD COLUMN raeume JSON NOT NULL DEFAULT '[]'")


def schuljahr_einfuehren():
    """Alles Bisherige gehört zum laufenden Schuljahr."""
    kuk = _spalten("kuk")
    if kuk is None or "schuljahr" in kuk:
        return
    _sichern("schuljahr")
    hat_feld, hat_version = _spalten("feld") is not None, _spalten("version") is not None
    jahr = int(models.heutiges_schuljahr())

    with db.engine.connect() as conn:
        conn.execute(text("BEGIN IMMEDIATE"))
        conn.execute(text("CREATE TABLE schuljahr (beginn INTEGER NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO schuljahr VALUES (:jahr)"), {"jahr": jahr})

        # Zählerstand mitnehmen: IDs gelöschter KuK stehen noch in alten Versionen.
        zaehler = conn.execute(text(
            "SELECT coalesce(max(seq), 0) FROM sqlite_sequence WHERE name = 'kuk'"
        )).scalar()
        # Neu anlegen, kopieren, umbenennen: so zeigen die Verweise aus eintrag weiter auf kuk.
        conn.execute(text(KUK_MIT_SCHULJAHR))
        conn.execute(text(
            "INSERT INTO kuk_neu (id, schuljahr, vorname, nachname, kuerzel, wochenstunden) "
            "SELECT id, :jahr, vorname, nachname, kuerzel, wochenstunden FROM kuk"
        ), {"jahr": jahr})
        conn.execute(text("DROP TABLE kuk"))
        conn.execute(text("ALTER TABLE kuk_neu RENAME TO kuk"))
        conn.execute(text("DELETE FROM sqlite_sequence WHERE name = 'kuk'"))
        conn.execute(
            text("INSERT INTO sqlite_sequence (name, seq) VALUES ('kuk', :seq)"), {"seq": zaehler}
        )

        if hat_feld:
            conn.execute(text(FELD_MIT_SCHULJAHR))
            conn.execute(text(
                "INSERT INTO feld_neu (schuljahr, fachgruppe_id, tag, stunde, fach) "
                "SELECT :jahr, fachgruppe_id, tag, stunde, fach FROM feld"
            ), {"jahr": jahr})
            conn.execute(text("DROP TABLE feld"))
            conn.execute(text("ALTER TABLE feld_neu RENAME TO feld"))
        if hat_version:
            conn.execute(text(
                "ALTER TABLE version ADD COLUMN schuljahr INTEGER "
                f"REFERENCES schuljahr (beginn) NOT NULL DEFAULT {jahr}"
            ))
        conn.commit()
