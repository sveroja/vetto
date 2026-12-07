"""Automatische Versionierung des Plans.

Jede Änderung schreibt die laufende Version fort. Nach einer Pause oder an
einem neuen Tag beginnt die nächste. Name: Tag.Monat-Nummer, z.B. 07.12-2.
"""
from datetime import datetime, timedelta

from .extensions import db
from .models import Eintrag, Kuk, Version

PAUSE = timedelta(minutes=30)
FELDER = ("kuk_id", "fachgruppe_id", "tag", "stunde", "woche", "text", "fach")


def jetzt():
    return datetime.now().replace(microsecond=0)


def aktuelle_version():
    return db.session.scalar(db.select(Version).order_by(Version.id.desc()).limit(1))


def eintraege_von(version):
    """Einträge der Version. In älteren Versionen gab es noch kein Fach."""
    return [{"fach": "", **e} for e in version.eintraege]


def _schnappschuss():
    spalten = [getattr(Eintrag, f) for f in FELDER]
    zeilen = [dict(zip(FELDER, z)) for z in db.session.execute(db.select(*spalten))]
    return _sortiert(zeilen)


def _sortiert(zeilen):
    return sorted(zeilen, key=lambda z: (z["kuk_id"], z["tag"], z["stunde"], z["woche"]))


def festhalten(notiz="", neu=False, offen=True):
    """Hält den aktuellen Stand fest. Der Aufrufer macht den Commit."""
    db.session.flush()
    stand, zeit, letzte = _schnappschuss(), jetzt(), aktuelle_version()
    if stand == (eintraege_von(letzte) if letzte else []):
        return  # nichts am Plan geändert
    if (letzte and letzte.offen and not neu
            and letzte.beginn.date() == zeit.date() and zeit - letzte.zuletzt < PAUSE):
        letzte.eintraege, letzte.zuletzt = stand, zeit
        return
    nummer = 1
    if letzte and letzte.beginn.date() == zeit.date():
        nummer = letzte.nummer + 1
    db.session.add(Version(
        beginn=zeit, zuletzt=zeit, nummer=nummer, offen=offen, notiz=notiz, eintraege=stand,
    ))


def wiederherstellbar(version):
    """Einträge der Version ohne die inzwischen gelöschter KuK."""
    vorhanden = set(db.session.scalars(db.select(Kuk.id)))
    return [e for e in eintraege_von(version) if e["kuk_id"] in vorhanden]


def wiederherstellen(version):
    """Ersetzt den Plan. Der bisherige Stand bleibt als eigene Version erhalten."""
    eintraege = wiederherstellbar(version)
    db.session.execute(db.delete(Eintrag))
    db.session.add_all(Eintrag(**e) for e in eintraege)
    festhalten(notiz=f"Wiederhergestellt aus {version.name}", neu=True)
    return len(version.eintraege) - len(eintraege)


def erste_version_anlegen():
    """Sichert den Plan aus der Zeit vor der Versionierung."""
    if aktuelle_version() is None:
        festhalten(notiz="Stand bei Einführung der Versionen", offen=False)
        db.session.commit()
