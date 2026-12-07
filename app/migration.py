"""Bringt ältere Datenbanken auf das aktuelle Schema (create_all ändert keine Tabellen)."""
import json
import sqlite3
from collections import Counter
from contextlib import closing

from sqlalchemy import inspect, text

from .extensions import db
from .models import Eintrag, Feld


def aktualisieren():
    eintrag_mit_woche()
    fach_ins_feld()


def _spalten(tabelle):
    pruefer = inspect(db.engine)
    if not pruefer.has_table(tabelle):
        return None
    return {s["name"] for s in pruefer.get_columns(tabelle)}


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


def _felder_aus(eintraege):
    """Früher hatte jeder Eintrag ein Fach. Bei Uneinigkeit im Feld zählt die Mehrheit."""
    stimmen = {}
    for e in eintraege:
        if e.get("fach") and e["fachgruppe_id"] is not None:
            feld = (e["fachgruppe_id"], e["tag"], e["stunde"])
            stimmen.setdefault(feld, Counter())[e["fach"]] += 1
    return [
        {"fachgruppe_id": fg, "tag": tag, "stunde": stunde, "fach": z.most_common(1)[0][0]}
        for (fg, tag, stunde), z in sorted(stimmen.items())
    ]


def fach_ins_feld():
    """Das Fach gehört zum Feld im Plan statt zur einzelnen Person."""
    eintrag, version = _spalten("eintrag"), _spalten("version")
    fach_am_eintrag = eintrag is not None and "fach" in eintrag
    version_ohne_felder = version is not None and "felder" not in version
    if not (fach_am_eintrag or version_ohne_felder):
        return
    _sichern("fach-im-feld")

    with db.engine.connect() as conn:
        conn.execute(text("BEGIN IMMEDIATE"))
        if fach_am_eintrag:
            Feld.__table__.create(conn, checkfirst=True)
            zeilen = conn.execute(text(
                "SELECT fachgruppe_id, tag, stunde, fach FROM eintrag ORDER BY id"
            )).mappings()
            for feld in _felder_aus(zeilen):
                conn.execute(Feld.__table__.insert().values(feld))
            conn.execute(text("ALTER TABLE eintrag DROP COLUMN fach"))
        if version_ohne_felder:
            conn.execute(text("ALTER TABLE version ADD COLUMN felder JSON NOT NULL DEFAULT '[]'"))
            for nr, inhalt in conn.execute(text("SELECT id, eintraege FROM version")).all():
                eintraege = json.loads(inhalt)
                felder = _felder_aus(eintraege)
                for e in eintraege:
                    e.pop("fach", None)
                conn.execute(
                    text("UPDATE version SET eintraege = :e, felder = :f WHERE id = :id"),
                    {"e": json.dumps(eintraege), "f": json.dumps(felder), "id": nr},
                )
        conn.commit()
