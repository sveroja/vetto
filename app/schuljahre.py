"""Schuljahre anlegen, kopieren und löschen.

Jedes Schuljahr steht für sich: eigene KuK, Wochenstunden, Pläne, Fächer und
Versionen. Nur die Namen der Fachgruppen gelten für alle.
"""
from . import models, versionen
from .extensions import db
from .models import (
    Abteilungsraum, Eintrag, Feld, Kuk, Raum, Schuljahr, Version, Zuegigkeit, alle_felder, alle_kuk,
    alle_raeume, jahr_name,
)


def alle_jahre():
    return list(db.session.scalars(db.select(Schuljahr.beginn).order_by(Schuljahr.beginn)))


def aktuelles_jahr():
    """Das laufende Schuljahr oder, falls nicht angelegt, das nächstliegende."""
    jahre, heute = alle_jahre(), models.heutiges_schuljahr()
    return max((j for j in jahre if j <= heute), default=jahre[0])


def moegliche_jahre():
    """Jahre, die sich neu anlegen lassen."""
    jahre = alle_jahre()
    return [j for j in range(jahre[0] - 1, jahre[-1] + 3) if j not in jahre]


def erstes_anlegen():
    if not alle_jahre():
        db.session.add(Schuljahr(beginn=models.heutiges_schuljahr()))
        db.session.commit()


def anlegen(jahr, vorlage, mit_plan):
    """Neues Schuljahr mit den KuK der Vorlage, auf Wunsch auch mit deren Plan."""
    db.session.add(Schuljahr(beginn=jahr))
    for k in alle_kuk(vorlage):
        neu = Kuk(
            schuljahr=jahr, vorname=k.vorname, nachname=k.nachname,
            kuerzel=k.kuerzel, wochenstunden=k.wochenstunden,
            vakant=mit_plan and k.vakant,
        )
        if mit_plan:
            neu.eintraege = [
                Eintrag(fachgruppe_id=e.fachgruppe_id, tag=e.tag, stunde=e.stunde,
                        woche=e.woche, text=e.text, fach=e.fach, position=e.position,
                        praesenz=e.praesenz, zug=e.zug)
                for e in k.eintraege
            ]
        db.session.add(neu)
    # Zügigkeit und Abteilungsräume gehören zum Aufbau des Jahres und kommen immer mit.
    db.session.add_all(
        Zuegigkeit(schuljahr=jahr, fachgruppe_id=z.fachgruppe_id, zuege=z.zuege)
        for z in db.session.scalars(db.select(Zuegigkeit).where(Zuegigkeit.schuljahr == vorlage))
    )
    db.session.add_all(
        Abteilungsraum(schuljahr=jahr, name=r.name)
        for r in db.session.scalars(db.select(Abteilungsraum).where(Abteilungsraum.schuljahr == vorlage))
    )
    if mit_plan:
        db.session.add_all(
            Feld(schuljahr=jahr, fachgruppe_id=fg, tag=tag, stunde=stunde, fach=fach)
            for (fg, tag, stunde), fach in alle_felder(vorlage).items()
        )
        db.session.add_all(
            Raum(schuljahr=jahr, fachgruppe_id=fg, tag=tag, stunde=stunde, zug=zug, raum=raum)
            for (fg, tag, stunde, zug), raum in alle_raeume(vorlage).items()
        )
    versionen.festhalten(jahr, notiz=f"Kopie von {jahr_name(vorlage)}")


def loeschen(jahr):
    db.session.execute(db.delete(Eintrag).where(Eintrag.kuk_id.in_(
        db.select(Kuk.id).where(Kuk.schuljahr == jahr)
    )), execution_options={"synchronize_session": False})
    for modell in (Kuk, Feld, Raum, Abteilungsraum, Version, Zuegigkeit):
        db.session.execute(db.delete(modell).where(modell.schuljahr == jahr))
    db.session.execute(db.delete(Schuljahr).where(Schuljahr.beginn == jahr))
