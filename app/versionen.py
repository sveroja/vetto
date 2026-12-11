"""Automatische Versionierung des Plans.

Jede Änderung schreibt die laufende Version fort. Nach einer Pause oder an
einem neuen Tag beginnt die nächste. Name: Tag.Monat-Nummer, z.B. 07.12-2.
"""
from datetime import datetime, timedelta

from .extensions import db
from .models import Eintrag, Feld, Kuk, Raum, Version

PAUSE = timedelta(minutes=30)
EINTRAG_SPALTEN = (
    "kuk_id", "fachgruppe_id", "tag", "stunde", "woche", "text", "fach", "position",
    "praesenz", "zug",
)
FELD_SPALTEN = ("fachgruppe_id", "tag", "stunde", "fach")
RAUM_SPALTEN = ("fachgruppe_id", "tag", "stunde", "zug", "raum")


def jetzt():
    return datetime.now().replace(microsecond=0)


def aktuelle_version(jahr):
    return db.session.scalar(
        db.select(Version).where(Version.schuljahr == jahr).order_by(Version.id.desc()).limit(1)
    )


def _eintraege_aus(jahr):
    return Eintrag.kuk_id.in_(db.select(Kuk.id).where(Kuk.schuljahr == jahr))


def _zeilen(modell, namen, bedingung, sortierung):
    abfrage = db.select(*(getattr(modell, n) for n in namen)).where(bedingung).order_by(
        *(getattr(modell, n) for n in sortierung)
    )
    return [dict(zip(namen, z)) for z in db.session.execute(abfrage)]


def _schnappschuss(jahr):
    return (
        _zeilen(Eintrag, EINTRAG_SPALTEN, _eintraege_aus(jahr),
                ("kuk_id", "tag", "stunde", "woche")),
        _zeilen(Feld, FELD_SPALTEN, Feld.schuljahr == jahr, ("fachgruppe_id", "tag", "stunde")),
        _zeilen(Raum, RAUM_SPALTEN, Raum.schuljahr == jahr,
                ("fachgruppe_id", "tag", "stunde", "zug")),
    )


def inhalt(version):
    """(Einträge, Felder, Räume). In älteren Versionen fehlen manche Spalten am Eintrag."""
    alt = {"fach": "", "position": 0, "praesenz": False, "zug": "a"}
    return [{**alt, **e} for e in version.eintraege], version.felder, version.raeume or []


def festhalten(jahr, notiz="", neu=False, offen=True):
    """Hält den aktuellen Stand des Schuljahres fest. Der Aufrufer macht den Commit."""
    db.session.flush()
    stand, zeit, letzte = _schnappschuss(jahr), jetzt(), aktuelle_version(jahr)
    if stand == (inhalt(letzte) if letzte else ([], [], [])):
        return  # nichts am Plan geändert
    if (letzte and letzte.offen and not neu
            and letzte.beginn.date() == zeit.date() and zeit - letzte.zuletzt < PAUSE):
        (letzte.eintraege, letzte.felder, letzte.raeume), letzte.zuletzt = stand, zeit
        return
    nummer = 1
    if letzte and letzte.beginn.date() == zeit.date():
        nummer = letzte.nummer + 1
    db.session.add(Version(
        schuljahr=jahr, beginn=zeit, zuletzt=zeit, nummer=nummer, offen=offen, notiz=notiz,
        eintraege=stand[0], felder=stand[1], raeume=stand[2],
    ))


def wiederherstellbar(version):
    """Einträge der Version ohne die inzwischen gelöschter KuK."""
    vorhanden = set(db.session.scalars(
        db.select(Kuk.id).where(Kuk.schuljahr == version.schuljahr)
    ))
    return [e for e in inhalt(version)[0] if e["kuk_id"] in vorhanden]


def wiederherstellen(version):
    """Ersetzt den Plan. Der bisherige Stand bleibt als eigene Version erhalten."""
    jahr, eintraege = version.schuljahr, wiederherstellbar(version)
    db.session.execute(
        db.delete(Eintrag).where(_eintraege_aus(jahr)),
        execution_options={"synchronize_session": False},
    )
    for modell in (Feld, Raum):
        db.session.execute(db.delete(modell).where(modell.schuljahr == jahr))
    db.session.add_all(Eintrag(**e) for e in eintraege)
    db.session.add_all(Feld(schuljahr=jahr, **f) for f in version.felder)
    db.session.add_all(Raum(schuljahr=jahr, **r) for r in inhalt(version)[2])
    festhalten(jahr, notiz=f"Wiederhergestellt aus {version.name}", neu=True)
    return len(version.eintraege) - len(eintraege)


def erste_version_anlegen(jahre):
    """Sichert den Plan aus der Zeit vor der Versionierung."""
    for jahr in jahre:
        if aktuelle_version(jahr) is None:
            festhalten(jahr, notiz="Stand bei Einführung der Versionen", offen=False)
    db.session.commit()
