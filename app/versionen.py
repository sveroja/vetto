"""Automatische Versionierung des Plans.

Jede Änderung schreibt die laufende Version fort. Nach einer Pause oder an
einem neuen Tag beginnt die nächste. Name: Tag.Monat-Nummer, z.B. 07.12-2.
"""
from datetime import datetime, timedelta

from .extensions import db
from .models import Eintrag, Feld, Kuk, Version

PAUSE = timedelta(minutes=30)
EINTRAG_SPALTEN = ("kuk_id", "fachgruppe_id", "tag", "stunde", "woche", "text")
FELD_SPALTEN = ("fachgruppe_id", "tag", "stunde", "fach")


def jetzt():
    return datetime.now().replace(microsecond=0)


def aktuelle_version():
    return db.session.scalar(db.select(Version).order_by(Version.id.desc()).limit(1))


def _zeilen(modell, namen, sortierung):
    abfrage = db.select(*(getattr(modell, n) for n in namen)).order_by(
        *(getattr(modell, n) for n in sortierung)
    )
    return [dict(zip(namen, z)) for z in db.session.execute(abfrage)]


def _schnappschuss():
    return (
        _zeilen(Eintrag, EINTRAG_SPALTEN, ("kuk_id", "tag", "stunde", "woche")),
        _zeilen(Feld, FELD_SPALTEN, ("fachgruppe_id", "tag", "stunde")),
    )


def festhalten(notiz="", neu=False, offen=True):
    """Hält den aktuellen Stand fest. Der Aufrufer macht den Commit."""
    db.session.flush()
    stand, zeit, letzte = _schnappschuss(), jetzt(), aktuelle_version()
    if stand == ((letzte.eintraege, letzte.felder) if letzte else ([], [])):
        return  # nichts am Plan geändert
    if (letzte and letzte.offen and not neu
            and letzte.beginn.date() == zeit.date() and zeit - letzte.zuletzt < PAUSE):
        (letzte.eintraege, letzte.felder), letzte.zuletzt = stand, zeit
        return
    nummer = 1
    if letzte and letzte.beginn.date() == zeit.date():
        nummer = letzte.nummer + 1
    db.session.add(Version(
        beginn=zeit, zuletzt=zeit, nummer=nummer, offen=offen, notiz=notiz,
        eintraege=stand[0], felder=stand[1],
    ))


def wiederherstellbar(version):
    """Einträge der Version ohne die inzwischen gelöschter KuK."""
    vorhanden = set(db.session.scalars(db.select(Kuk.id)))
    return [e for e in version.eintraege if e["kuk_id"] in vorhanden]


def wiederherstellen(version):
    """Ersetzt den Plan. Der bisherige Stand bleibt als eigene Version erhalten."""
    eintraege = wiederherstellbar(version)
    db.session.execute(db.delete(Eintrag))
    db.session.execute(db.delete(Feld))
    db.session.add_all(Eintrag(**e) for e in eintraege)
    db.session.add_all(Feld(**f) for f in version.felder)
    festhalten(notiz=f"Wiederhergestellt aus {version.name}", neu=True)
    return len(version.eintraege) - len(eintraege)


def erste_version_anlegen():
    """Sichert den Plan aus der Zeit vor der Versionierung."""
    if aktuelle_version() is None:
        festhalten(notiz="Stand bei Einführung der Versionen", offen=False)
        db.session.commit()
