import re
from collections import Counter

from flask import (
    Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template,
    request, url_for,
)
from sqlalchemy.exc import IntegrityError
from werkzeug.utils import secure_filename

from . import export, export_excel, schuljahre, versionen
from .extensions import db
from .models import (
    FAECHER, MAX_RAUM, STUNDEN, TAGE, WOCHEN, ZUEGE, Abteilungsraum, Eintrag, Fachgruppe, Feld,
    Kuk, Raum, Schuljahr, Version, Zuegigkeit, abteilungsraeume, alle_fachgruppen, alle_felder,
    alle_kuk, alle_raeume, alle_zuege, fach_text, fach_von, jahr_name, partner_stunde,
    raum_von, zuege_von,
)

# Das Schuljahr steht in jeder Adresse (/2026/...). So kann man zwei Jahre in zwei
# Tabs öffnen, ohne dass eine Änderung im falschen landet.
bp = Blueprint("main", __name__, url_prefix="/<int:jahr>")
start = Blueprint("start", __name__)

MAX_TEXT = 60
TAGE_LANG = TAGE + ["Sa", "So"]


class Eingabefehler(Exception):
    def __init__(self, meldung, status=400):
        super().__init__(meldung)
        self.status = status


# --- gemeinsame Logik -----------------------------------------------------

@bp.url_value_preprocessor
def _jahr_lesen(endpoint, values):
    g.jahr = values.pop("jahr")


@bp.url_defaults
def _jahr_ergaenzen(endpoint, values):
    if "jahr" in g:
        values.setdefault("jahr", g.jahr)


@bp.before_request
def _schreibsperre():
    """Änderungen laufen nacheinander: Zwischen Konfliktprüfung und Speichern
    kann niemand anderes denselben Termin belegen."""
    if (request.method not in ("GET", "HEAD", "OPTIONS")
            and request.endpoint != "main.jetzt_sichern"):
        db.session.execute(db.text("BEGIN IMMEDIATE"))


@bp.before_request
def _jahr_pruefen():
    if db.session.get(Schuljahr, g.jahr) is None:
        abort(404)


def _aus_diesem_jahr(modell, id_):
    objekt = db.get_or_404(modell, id_)
    if objekt.schuljahr != g.jahr:
        abort(404)
    return objekt


def _ganzzahl(wert):
    try:
        return int(wert)
    except (TypeError, ValueError):
        raise Eingabefehler("Ungültige Eingabe.")


def _termin(daten):
    tag, stunde = _ganzzahl(daten.get("tag")), _ganzzahl(daten.get("stunde"))
    if tag not in range(len(TAGE)) or stunde not in STUNDEN:
        raise Eingabefehler("Diesen Termin gibt es nicht.")
    return tag, stunde


def _text(daten):
    return str(daten.get("text") or "").strip()[:MAX_TEXT]


def _fachgruppe(daten):
    fg = db.session.get(Fachgruppe, _ganzzahl(daten.get("fachgruppe_id")))
    if fg is None:
        raise Eingabefehler("Diese Fachgruppe gibt es nicht.", 404)
    return fg


def _woche(daten):
    woche = daten.get("woche") or ""
    if woche not in WOCHEN:
        raise Eingabefehler("Diese Woche gibt es nicht.")
    return woche


def _fach(daten):
    fach = daten.get("fach") or ""
    if fach not in FAECHER:
        raise Eingabefehler("Dieses Fach gibt es nicht.")
    return fach


def _zug(daten, fachgruppe):
    """Zug aus der Eingabe. Einzügige Fachgruppen haben nur Zug a."""
    zug = daten.get("zug") or "a"
    if zug not in ZUEGE:
        raise Eingabefehler("Diesen Zug gibt es nicht.")
    return zug if zuege_von(g.jahr, fachgruppe.id) == 2 else "a"


def _im_feld(fachgruppe, tag, stunde):
    """Einträge eines Feldes in der angezeigten Reihenfolge (wie in uebersicht.js)."""
    return sorted(
        (e for k in alle_kuk(g.jahr) for e in k.am(tag, stunde)
         if e.fachgruppe_id == fachgruppe.id),
        key=lambda e: (e.position, e.woche),
    )


def _letzte_position(fachgruppe, tag, stunde):
    """Wer neu in ein Feld kommt, steht am Ende. Fixe Stunden haben keine Reihenfolge."""
    if fachgruppe is None:
        return 0
    return max((e.position for e in _im_feld(fachgruppe, tag, stunde)), default=-1) + 1


def _feld_setzen(fachgruppe, tag, stunde, fach):
    """Das Fach gilt für alle im Feld, eigene Fächer einzelner KuK entfallen."""
    for e in _im_feld(fachgruppe, tag, stunde):
        e.fach = ""
    feld = db.session.get(Feld, (g.jahr, fachgruppe.id, tag, stunde))
    if feld and fach:
        feld.fach = fach
    elif feld:
        db.session.delete(feld)
    elif fach:
        db.session.add(Feld(
            schuljahr=g.jahr, fachgruppe_id=fachgruppe.id, tag=tag, stunde=stunde, fach=fach,
        ))


def _termin_pruefen(kuk, tag, stunde, woche, ausser=()):
    e = kuk.konflikt(tag, stunde, woche, ausser)
    if e:
        wo = e.art
        if e.woche:
            wo += f", {WOCHEN[e.woche]}"
        if e.text:
            wo += f": {e.text}"
        raise Eingabefehler(
            f"{kuk.kuerzel} ist {TAGE[tag]}, {stunde}. Stunde schon belegt ({wo}).", 409
        )


def _eintragen(kuk, fachgruppe, tag, stunde, woche, text="", doppelstunde=True, praesenz=False,
               zug="a"):
    """Neuer Einsatz. Ist die andere Hälfte der Doppelstunde belegt, nur die eine."""
    _termin_pruefen(kuk, tag, stunde, woche)
    stunden = [stunde]
    if doppelstunde and not kuk.konflikt(tag, partner_stunde(stunde), woche):
        stunden.append(partner_stunde(stunde))
    for s in stunden:
        kuk.eintraege.append(Eintrag(
            fachgruppe=fachgruppe, tag=tag, stunde=s, woche=woche, text=text, praesenz=praesenz, zug=zug,
            position=_letzte_position(fachgruppe, tag, s),
        ))


def _zielstunden(betroffen, stunde):
    """Wohin verschoben wird. Eine Doppelstunde bleibt im Raster: erste Hälfte auf 1, 3, 5 oder 7."""
    if len(betroffen) == 2:
        erste = min(stunde, partner_stunde(stunde))
        return [erste + (b.stunde - 1) % 2 for b in betroffen]
    return [stunde]


def _mit_partner(eintrag, doppelstunde):
    """Der Eintrag, auf Wunsch samt der anderen Hälfte der Doppelstunde."""
    partner = eintrag.partner if doppelstunde else None
    return [eintrag, partner] if partner else [eintrag]


def _speichern():
    try:
        versionen.festhalten(g.jahr)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise Eingabefehler("Der Termin wurde gerade anderweitig belegt.", 409)


def _zeitpunkt(zeit):
    return f"{TAGE_LANG[zeit.weekday()]}, {zeit:%d.%m.%Y um %H:%M} Uhr"


def _stand():
    version = versionen.aktuelle_version(g.jahr)
    if version is None:
        return {"version": "", "zuletzt": ""}
    return {"version": version.name, "zuletzt": _zeitpunkt(version.zuletzt)}


def _plan(version=None):
    """Aktueller Plan oder der einer alten Version, passend für uebersicht.js."""
    kuk = alle_kuk(g.jahr)
    if version:
        eintraege = [
            {"id": nr, **e} for nr, e in enumerate(versionen.wiederherstellbar(version))
        ]
    else:
        eintraege = [
            {"id": e.id, "kuk_id": k.id, "fachgruppe_id": e.fachgruppe_id,
             "tag": e.tag, "stunde": e.stunde, "woche": e.woche, "text": e.text,
             "fach": e.fach, "position": e.position, "praesenz": e.praesenz, "zug": e.zug}
            for k in kuk for e in k.eintraege
        ]
    felder = version.felder if version else [
        {"fachgruppe_id": fg, "tag": tag, "stunde": stunde, "fach": fach}
        for (fg, tag, stunde), fach in alle_felder(g.jahr).items()
    ]
    raeume = versionen.inhalt(version)[2] if version else [
        {"fachgruppe_id": fg, "tag": tag, "stunde": stunde, "zug": zug, "raum": raum}
        for (fg, tag, stunde, zug), raum in alle_raeume(g.jahr).items()
    ]
    belegt = Counter()
    for e in eintraege:
        if not e["praesenz"]:
            belegt[e["kuk_id"]] += 0.5 if e["woche"] else 1
    return {
        "kuk": [
            {"id": k.id, "name": k.name, "kuerzel": k.kuerzel,
             "rest": k.wochenstunden - belegt[k.id], "wochenstunden": k.wochenstunden,
             "vakant": k.vakant,
             "url": url_for("main.kuk_plan", kuk_id=k.id)}
            for k in kuk
        ],
        "eintraege": eintraege,
        "felder": felder,
        "raeume": raeume,
        "abteilungsraeume": abteilungsraeume(g.jahr),
        "zuege": alle_zuege(g.jahr),
        "stand": _stand(),
    }


# --- Adressen ohne Schuljahr ----------------------------------------------

@start.get("/")
def index():
    return redirect(url_for("main.uebersicht", jahr=schuljahre.aktuelles_jahr()))


@start.get("/kuk/<int:kuk_id>")
def altes_lesezeichen(kuk_id):
    kuk = db.get_or_404(Kuk, kuk_id)
    return redirect(url_for("main.kuk_plan", jahr=kuk.schuljahr, kuk_id=kuk.id))


# --- Übersicht ------------------------------------------------------------

@bp.get("/")
def uebersicht():
    return render_template(
        "uebersicht.html", fachgruppen=alle_fachgruppen(), plan=_plan(),
        tage=TAGE, stunden=STUNDEN, max_text=MAX_TEXT, version=None, zuege=alle_zuege(g.jahr),
    )


@bp.get("/praesenz")
def praesenz_uebersicht():
    """Wer wann anwesend ist, aus den Präsenzzeiten der Personen."""
    termine = {}
    for e in _praesenz_eintraege():
        termine.setdefault((e.tag, e.stunde), []).append(e)
    return render_template(
        "praesenz.html", termine=termine, tage=TAGE, stunden=STUNDEN,
        ohne=[k for k in alle_kuk(g.jahr) if not k.praesenz],
    )


# --- Export ---------------------------------------------------------------

def _download(inhalt, name, endung):
    jahr = jahr_name(g.jahr).replace("/", "-")
    version = _stand()["version"]
    stand = f"Version_{version}" if version else "ohne_Version"  # noch nichts geplant
    datei = secure_filename(f"Stundenplan_{jahr}_{name}_{stand}") + f".{endung}"
    typ = {
        "csv": "text/csv; charset=utf-8", "pdf": "application/pdf",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }[endung]
    return Response(inhalt, content_type=typ, headers={
        "Content-Disposition": f'attachment; filename="{datei}"'})


def _standzeile():
    stand, jahr = _stand(), f"Schuljahr {jahr_name(g.jahr)}"
    if not stand["version"]:
        return f"{jahr} · noch keine Einträge"
    return f"{jahr} · Version {stand['version']} · zuletzt bearbeitet: {stand['zuletzt']}"


def _kuk_zeile(kuk):
    werte = (("Wochenstunden", kuk.wochenstunden), ("fix", kuk.fix),
             ("verplant", kuk.verplant), ("frei", kuk.rest))
    if kuk.praesenz:
        werte += (("Präsenz", kuk.praesenz),)
    summen = " · ".join(f"{n}: {w:g}".replace(".", ",") for n, w in werte)
    return f"{'Vakant · ' if kuk.vakant else ''}{summen} · {_standzeile()}"


def _verplante_eintraege():
    return sorted(
        (e for k in alle_kuk(g.jahr) for e in k.eintraege if e.ist_verplant),
        key=lambda e: (e.fachgruppe_id, e.tag, e.stunde, e.zug_name, e.position, e.woche),
    )


def _praesenz_eintraege():
    """Präsenz aller KuK, im Feld nach Woche und dann wie die KuK-Liste."""
    return sorted(
        (e for k in alle_kuk(g.jahr) for e in k.eintraege if e.praesenz),
        key=lambda e: (e.tag, e.stunde, e.woche),
    )


@bp.get("/export/uebersicht.csv")
def export_uebersicht_csv():
    """Alle verplanten Stunden der Fachgruppen, ohne fixe Stunden."""
    inhalt = export.uebersicht_csv(
        alle_fachgruppen(), _verplante_eintraege(), alle_felder(g.jahr), alle_raeume(g.jahr))
    return _download(inhalt, "Uebersicht", "csv")


@bp.get("/export/kuk/<int:kuk_id>.csv")
def export_kuk_csv(kuk_id):
    """Plan einer Person mit fixen Stunden."""
    kuk = _aus_diesem_jahr(Kuk, kuk_id)
    eintraege = sorted(kuk.eintraege, key=lambda e: (e.tag, e.stunde, e.woche))
    inhalt = export.kuk_csv(eintraege, alle_felder(g.jahr), alle_raeume(g.jahr))
    return _download(inhalt, kuk.kuerzel, "csv")


@bp.get("/export/auswahl.<any(pdf, xlsx):endung>")
def export_auswahl(endung):
    """Gewählte Blätter: ?uebersicht=1&fg=1&fg=2&kuk=5 (Übersicht nur im PDF)"""
    fachgruppen = alle_fachgruppen()
    fg_ids, kuk_ids = request.args.getlist("fg"), request.args.getlist("kuk")
    auswahl = export.Auswahl(
        uebersicht=endung == "pdf" and "uebersicht" in request.args,
        fachgruppen=[fg for fg in fachgruppen if str(fg.id) in fg_ids],
        kuk=[k for k in alle_kuk(g.jahr) if str(k.id) in kuk_ids],
        alle_fachgruppen=fachgruppen, eintraege=_verplante_eintraege(),
        felder=alle_felder(g.jahr), stand=_standzeile(), kuk_zeile=_kuk_zeile,
        zuege=alle_zuege(g.jahr), praesenz="praesenz" in request.args, praesenz_eintraege=_praesenz_eintraege(),
        raeume=alle_raeume(g.jahr),
    )
    blaetter = auswahl.fachgruppen + auswahl.kuk + (["Präsenz"] if auswahl.praesenz else [])
    if not (blaetter or auswahl.uebersicht):
        raise Eingabefehler("Bitte mindestens ein Blatt für den Export auswählen.")
    name = "Auswahl"
    if len(blaetter) == 1 and not auswahl.uebersicht:
        name = (auswahl.kuk[0].kuerzel if auswahl.kuk
                else auswahl.fachgruppen[0].name if auswahl.fachgruppen else "Praesenz")
    inhalt = export.pdf(auswahl) if endung == "pdf" else export_excel.excel(auswahl)
    return _download(inhalt, name, endung)


# --- Stundenverteilung ----------------------------------------------------

@bp.get("/stunden")
def stunden():
    fachgruppen = alle_fachgruppen()
    zeilen = [
        {"kuk": k, "gruppen": [
            sum(e.wert for e in k.eintraege if e.fachgruppe_id == fg.id)
            for fg in fachgruppen
        ]}
        for k in alle_kuk(g.jahr)
    ]
    return render_template("stunden.html", zeilen=zeilen, fachgruppen=fachgruppen)


# --- Versionen ------------------------------------------------------------

@bp.get("/versionen")
def versionen_liste():
    alle = db.session.scalars(
        db.select(Version).where(Version.schuljahr == g.jahr).order_by(Version.id.desc())
    ).all()
    return render_template("versionen.html", versionen=alle, zeitpunkt=_zeitpunkt)


@bp.get("/versionen/<int:version_id>")
def version_ansehen(version_id):
    version = _aus_diesem_jahr(Version, version_id)
    return render_template(
        "uebersicht.html", fachgruppen=alle_fachgruppen(), plan=_plan(version),
        tage=TAGE, stunden=STUNDEN, max_text=MAX_TEXT, version=version,
        version_zeit=_zeitpunkt(version.zuletzt), zuege=alle_zuege(g.jahr),
        fehlend=len(version.eintraege) - len(versionen.wiederherstellbar(version)),
    )


@bp.post("/versionen/<int:version_id>/wiederherstellen")
def version_wiederherstellen(version_id):
    version = _aus_diesem_jahr(Version, version_id)
    name = version.name
    fehlend = versionen.wiederherstellen(version)
    db.session.commit()
    meldung = f"Version {name} wurde wiederhergestellt."
    if fehlend:
        meldung += f" {fehlend} Stunden inzwischen gelöschter KuK fehlen."
    flash(meldung, "success")
    return redirect(url_for("main.uebersicht"))


# --- API für Drag and Drop (antwortet immer mit dem kompletten Plan) ------

def _json():
    daten = request.get_json(silent=True)
    if not isinstance(daten, dict):
        raise Eingabefehler("Ungültige Eingabe.")
    return daten


def _geplanter_eintrag(eintrag_id):
    # Fixe Stunden werden nur auf der Seite der Person bearbeitet.
    e = db.session.get(Eintrag, eintrag_id)
    if e is None or not e.ist_verplant or e.kuk.schuljahr != g.jahr:
        raise Eingabefehler("Der Eintrag wurde inzwischen gelöscht.", 404)
    return e


@bp.errorhandler(Eingabefehler)
def _eingabefehler(fehler):
    db.session.rollback()
    if request.endpoint.startswith("main.api_"):
        return jsonify(fehler=str(fehler)), fehler.status
    flash(str(fehler), "error")
    return redirect(_zurueck())


def _zurueck():
    """Seite, auf der das fehlerhafte Formular stand."""
    if request.endpoint in ("main.fix_speichern", "main.fix_loeschen", "main.praesenz_setzen"):
        return url_for("main.kuk_plan", kuk_id=request.view_args["kuk_id"])
    if request.endpoint == "main.kuk_bearbeiten":
        return request.path
    if request.endpoint == "main.export_auswahl":
        return url_for("main.uebersicht")
    return url_for("main.einstellungen")


@bp.get("/api/plan")
def api_plan():
    return jsonify(_plan())


@bp.post("/api/eintraege")
def api_anlegen():
    """Setzt die Doppelstunde. Ist zum Termin nur Woche A oder B frei, dann diese."""
    daten = _json()
    kuk = db.session.get(Kuk, _ganzzahl(daten.get("kuk_id")))
    if kuk is None or kuk.schuljahr != g.jahr:
        raise Eingabefehler("Diese Person gibt es nicht mehr.", 404)
    fg = _fachgruppe(daten)
    tag, stunde = _termin(daten)
    _eintragen(kuk, fg, tag, stunde, kuk.freie_woche(tag, stunde) or "", zug=_zug(daten, fg))
    _speichern()
    return jsonify(_plan()), 201


@bp.patch("/api/eintraege/<int:eintrag_id>")
def api_aendern(eintrag_id):
    """Ändert Text, Woche und eigenes Fach oder verschiebt, auf Wunsch die ganze
    Doppelstunde. Das Fach des Feldes ändert api_feld."""
    e = _geplanter_eintrag(eintrag_id)
    daten = _json()
    betroffen = _mit_partner(e, daten.get("doppelstunde") is True)
    woche = _woche(daten) if "woche" in daten else e.woche
    text = _text(daten) if "text" in daten else None
    fach = _fach(daten) if "fach" in daten else None
    fg, tag, ziele, zug = e.fachgruppe, e.tag, [b.stunde for b in betroffen], None
    if "tag" in daten:
        fg = _fachgruppe(daten)
        tag, stunde = _termin(daten)
        ziele = _zielstunden(betroffen, stunde)
        zug = _zug(daten, fg)
    for stunde in ziele:
        _termin_pruefen(e.kuk, tag, stunde, woche, ausser=betroffen)
    # Wer in ein anderes Feld oder in den anderen Zug kommt, steht dort am Ende.
    positionen = [
        b.position if (b.fachgruppe, b.tag, b.stunde, b.zug) == (fg, tag, stunde, zug or b.zug)
        else _letzte_position(fg, tag, stunde)
        for b, stunde in zip(betroffen, ziele)
    ]
    for b, stunde, position in zip(betroffen, ziele, positionen):
        b.fachgruppe, b.tag, b.stunde, b.woche = fg, tag, stunde, woche
        b.position, b.zug = position, zug or b.zug
        if text is not None:
            b.text = text
        if fach is not None:
            b.fach = fach
    _speichern()
    return jsonify(_plan())


def _plaetze_tauschen(a, b):
    """a und b tauschen Platz und Zug im Feld von a."""
    reihe = _im_feld(a.fachgruppe, a.tag, a.stunde)
    i, j = reihe.index(a), reihe.index(b)
    reihe[i], reihe[j] = b, a
    for nr, e in enumerate(reihe):
        e.position = nr
    a.zug, b.zug = b.zug, a.zug


@bp.post("/api/eintraege/<int:eintrag_id>/tauschen")
def api_tauschen(eintrag_id):
    """Zwei Einträge desselben Feldes tauschen die Plätze. Im selben Zug gilt das nur
    für diese eine Stunde. Zwischen den Zügen tauschen sie den Zug für die ganze
    Doppelstunde, wenn beide auch in der anderen Stunde so im Feld stehen."""
    a = _geplanter_eintrag(eintrag_id)
    b = _geplanter_eintrag(_ganzzahl(_json().get("mit")))
    if b not in _im_feld(a.fachgruppe, a.tag, a.stunde):
        raise Eingabefehler("Die beiden stehen nicht mehr im selben Feld.", 409)
    paare = [(a, b)]
    if a.zug_name and b.zug_name and a.zug != b.zug:
        pa, pb = a.partner, b.partner
        if pa and pb and (pa.zug, pb.zug) == (a.zug, b.zug):
            paare.append((pa, pb))
    for x, y in paare:
        _plaetze_tauschen(x, y)
    _speichern()
    return jsonify(_plan())


@bp.put("/api/felder")
def api_feld():
    """Setzt das Fach eines Feldes für alle darin, auch wenn noch niemand darin steht."""
    daten = _json()
    fg, (tag, stunde), fach = _fachgruppe(daten), _termin(daten), _fach(daten)
    _feld_setzen(fg, tag, stunde, fach)
    if daten.get("doppelstunde") is True:
        _feld_setzen(fg, tag, partner_stunde(stunde), fach)
    _speichern()
    return jsonify(_plan())


def _raum_ort(daten):
    """(Fachgruppe, Tag, Stunde, Zug) eines Raumes aus der Eingabe."""
    if not isinstance(daten, dict):
        raise Eingabefehler("Ungültige Eingabe.")
    fg = _fachgruppe(daten)
    return (fg, *_termin(daten), _zug(daten, fg))


def _raum_an(fg, tag, stunde, zug):
    return db.session.get(Raum, (g.jahr, fg.id, tag, stunde, zug))


def _raum_setzen(fg, tag, stunde, zug, raum):
    zeile = _raum_an(fg, tag, stunde, zug)
    if zeile and raum:
        zeile.raum = raum
    elif zeile:
        db.session.delete(zeile)
    elif raum:
        db.session.add(Raum(schuljahr=g.jahr, fachgruppe_id=fg.id, tag=tag, stunde=stunde,
                            zug=zug, raum=raum))
    db.session.flush()


def _raum_entfernen(fg, tag, stunde, zug):
    """Entfernt den Raum samt der anderen Hälfte der Doppelstunde, wenn dort derselbe steht."""
    zeile = _raum_an(fg, tag, stunde, zug)
    if zeile is None:
        return
    partner = _raum_an(fg, tag, partner_stunde(stunde), zug)
    if partner and partner.raum.casefold() == zeile.raum.casefold():
        db.session.delete(partner)
    db.session.delete(zeile)
    db.session.flush()


def _raum_belegt(raum, tag, stunde):
    """Feld, in dem der Raum zu diesem Termin schon steht, sonst None."""
    return next((
        r for r in db.session.scalars(db.select(Raum).where(
            Raum.schuljahr == g.jahr, Raum.tag == tag, Raum.stunde == stunde))
        if r.raum.casefold() == raum.casefold()
    ), None)


@bp.put("/api/raeume")
def api_raum():
    """Setzt einen Raum in ein Feld (zweizügig in einen Zug), für die ganze Doppelstunde,
    wenn er in der anderen Stunde frei ist. Mit "von" zieht er aus einem anderen Feld um,
    mit leerem Raum wird er entfernt."""
    daten = _json()
    fg, tag, stunde, zug = _raum_ort(daten)
    raum = " ".join(str(daten.get("raum") or "").split())
    if len(raum) > MAX_RAUM:
        raise Eingabefehler(f"Ein Raum hat höchstens {MAX_RAUM} Zeichen.")
    if "von" in daten:
        _raum_entfernen(*_raum_ort(daten["von"]))
    if not raum:
        _raum_entfernen(fg, tag, stunde, zug)
    else:
        anderes = _raum_belegt(raum, tag, stunde)
        if anderes and (anderes.fachgruppe_id, anderes.zug) != (fg.id, zug):
            gruppe = db.session.get(Fachgruppe, anderes.fachgruppe_id).name
            if zuege_von(g.jahr, anderes.fachgruppe_id) == 2:
                gruppe += f" {anderes.zug}"
            raise Eingabefehler(
                f"Raum {anderes.raum} ist {TAGE[tag]}, {stunde}. Stunde schon belegt ({gruppe}).", 409)
        _raum_setzen(fg, tag, stunde, zug, raum)
        anderes = _raum_belegt(raum, tag, partner_stunde(stunde))
        if anderes is None or (anderes.fachgruppe_id, anderes.zug) == (fg.id, zug):
            _raum_setzen(fg, tag, partner_stunde(stunde), zug, raum)
    _speichern()
    return jsonify(_plan())


@bp.delete("/api/eintraege/<int:eintrag_id>")
def api_loeschen(eintrag_id):
    e = _geplanter_eintrag(eintrag_id)
    for b in _mit_partner(e, request.args.get("doppelstunde") == "1"):
        db.session.delete(b)
    _speichern()
    return jsonify(_plan())


# --- Plan einer Person mit fixen Stunden ----------------------------------

@bp.get("/kuk/<int:kuk_id>")
def kuk_plan(kuk_id):
    kuk = _aus_diesem_jahr(Kuk, kuk_id)
    return render_template(
        "kuk_plan.html", kuk=kuk, tage=TAGE, stunden=STUNDEN, max_text=MAX_TEXT,
        partner_stunde=partner_stunde, stand=_stand(), felder=alle_felder(g.jahr),
        raeume=alle_raeume(g.jahr), raum_von=raum_von,
        fach_von=fach_von, fach_text=fach_text,
    )


def _fixe_stunde(kuk):
    """Fixe Stunde oder Präsenz der Person, beides wird auf ihrer Seite bearbeitet."""
    e = db.session.get(Eintrag, _ganzzahl(request.form.get("eintrag_id")))
    if e is None or e.kuk is not kuk or e.ist_verplant:
        raise Eingabefehler("Der Eintrag wurde inzwischen gelöscht.", 404)
    return e


@bp.post("/kuk/<int:kuk_id>/fix")
def fix_speichern(kuk_id):
    """Fixe Stunde oder Doppelstunde anlegen, mit eintrag_id eine vorhandene ändern."""
    kuk = _aus_diesem_jahr(Kuk, kuk_id)
    woche, text = _woche(request.form), _text(request.form)
    doppelstunde = "doppelstunde" in request.form
    if request.form.get("eintrag_id"):
        betroffen = _mit_partner(_fixe_stunde(kuk), doppelstunde)
        for b in betroffen:
            _termin_pruefen(kuk, b.tag, b.stunde, woche, ausser=betroffen)
        for b in betroffen:
            b.woche, b.text = woche, text
    else:
        tag, stunde = _termin(request.form)
        _eintragen(kuk, None, tag, stunde, woche, text, doppelstunde)
    _speichern()
    return redirect(url_for("main.kuk_plan", kuk_id=kuk.id))


@bp.post("/kuk/<int:kuk_id>/fix/loeschen")
def fix_loeschen(kuk_id):
    kuk = _aus_diesem_jahr(Kuk, kuk_id)
    for b in _mit_partner(_fixe_stunde(kuk), "doppelstunde" in request.form):
        db.session.delete(b)
    _speichern()
    return redirect(url_for("main.kuk_plan", kuk_id=kuk.id))


@bp.post("/kuk/<int:kuk_id>/praesenz")
def praesenz_setzen(kuk_id):
    """Präsenz per Drag and Drop: neu als Doppelstunde oder, mit eintrag_id, samt
    der anderen Hälfte verschieben. Nur in freie Stunden."""
    kuk = _aus_diesem_jahr(Kuk, kuk_id)
    tag, stunde = _termin(request.form)
    if request.form.get("eintrag_id"):
        e = _fixe_stunde(kuk)
        if not e.praesenz:
            raise Eingabefehler("Fixe Stunden lassen sich nicht verschieben.")
        betroffen = _mit_partner(e, True)
        ziele = _zielstunden(betroffen, stunde)
        for s in ziele:
            _termin_pruefen(kuk, tag, s, e.woche, ausser=betroffen)
        for b, s in zip(betroffen, ziele):
            b.tag, b.stunde = tag, s
    else:
        woche = kuk.freie_woche(tag, stunde)
        _eintragen(kuk, None, tag, stunde, woche or "", praesenz=True)
    _speichern()
    return redirect(url_for("main.kuk_plan", kuk_id=kuk.id))


# --- Einstellungen --------------------------------------------------------

def _kuk_aus_formular(kuk):
    f = request.form
    vorname, nachname, kuerzel = (
        f.get(feld, "").strip() for feld in ("vorname", "nachname", "kuerzel")
    )
    if not (vorname and nachname and kuerzel):
        raise Eingabefehler("Bitte Vorname, Nachname und Kürzel angeben.")
    if len(vorname) > 60 or len(nachname) > 60 or len(kuerzel) > 6:
        raise Eingabefehler("Name oder Kürzel ist zu lang.")
    try:
        wochenstunden = float(f.get("wochenstunden", "").strip().replace(",", "."))
    except ValueError:
        raise Eingabefehler("Bitte die Wochenstunden als Zahl angeben.")
    if not 0 <= wochenstunden <= 40:
        raise Eingabefehler("Die Wochenstunden müssen zwischen 0 und 40 liegen.")
    for andere in alle_kuk(g.jahr):
        if andere.id != kuk.id and andere.kuerzel.casefold() == kuerzel.casefold():
            raise Eingabefehler(
                f"Das Kürzel {kuerzel} ist schon an {andere.name} vergeben."
            )
    kuk.vorname, kuk.nachname = vorname, nachname
    kuk.kuerzel, kuk.wochenstunden = kuerzel, wochenstunden


def _einstellungen(**eingabe):
    return render_template(
        "einstellungen.html", kuk_liste=alle_kuk(g.jahr), fachgruppen=alle_fachgruppen(),
        zuege=alle_zuege(g.jahr), abteilungsraeume=abteilungsraeume(g.jahr), max_raum=MAX_RAUM,
        moegliche_jahre=schuljahre.moegliche_jahre(), **eingabe,
    )


@bp.get("/einstellungen")
def einstellungen():
    return _einstellungen()


@bp.post("/einstellungen/kuk")
def kuk_anlegen():
    kuk = Kuk(schuljahr=g.jahr)
    try:
        _kuk_aus_formular(kuk)
    except Eingabefehler as fehler:
        # Seite direkt ausliefern, damit die Eingaben erhalten bleiben.
        flash(str(fehler), "error")
        return _einstellungen(eingabe=request.form), 400
    db.session.add(kuk)
    db.session.commit()
    flash(f"{kuk.name} wurde angelegt.", "success")
    return redirect(url_for("main.einstellungen"))


@bp.route("/einstellungen/kuk/<int:kuk_id>", methods=["GET", "POST"])
def kuk_bearbeiten(kuk_id):
    kuk = _aus_diesem_jahr(Kuk, kuk_id)
    if request.method == "POST":
        _kuk_aus_formular(kuk)
        db.session.commit()
        flash(f"{kuk.name} wurde gespeichert.", "success")
        return redirect(url_for("main.einstellungen"))
    return render_template("kuk_bearbeiten.html", kuk=kuk)


@bp.post("/einstellungen/kuk/<int:kuk_id>/vakant")
def kuk_vakant(kuk_id):
    """Alle Stunden einer Person als vakant markieren oder wieder zurücknehmen."""
    kuk = _aus_diesem_jahr(Kuk, kuk_id)
    kuk.vakant = "vakant" in request.form
    db.session.commit()
    return redirect(url_for("main.einstellungen", _anchor=f"kuk-{kuk.id}"))


@bp.post("/einstellungen/kuk/<int:kuk_id>/loeschen")
def kuk_loeschen(kuk_id):
    kuk = _aus_diesem_jahr(Kuk, kuk_id)
    name = kuk.name
    db.session.delete(kuk)
    _speichern()
    flash(f"{name} wurde aus dem Schuljahr {jahr_name(g.jahr)} gelöscht.", "success")
    return redirect(url_for("main.einstellungen"))


@bp.post("/einstellungen/schuljahr")
def schuljahr_anlegen():
    """Neues Schuljahr auf Grundlage des gerade geöffneten."""
    neu = _ganzzahl(request.form.get("neu"))
    if neu not in schuljahre.moegliche_jahre():
        raise Eingabefehler("Dieses Schuljahr lässt sich nicht anlegen oder gibt es schon.")
    schuljahre.anlegen(neu, vorlage=g.jahr, mit_plan=request.form.get("umfang") == "alles")
    db.session.commit()
    flash(f"Das Schuljahr {jahr_name(neu)} wurde angelegt. Du bist jetzt darin.", "success")
    return redirect(url_for("main.uebersicht", jahr=neu))


@bp.post("/einstellungen/schuljahr/loeschen")
def schuljahr_loeschen():
    name = jahr_name(g.jahr)
    if request.form.get("bestaetigung", "").strip() != name:
        raise Eingabefehler(f"Nicht gelöscht: Bitte zur Bestätigung {name} eintippen.")
    if len(schuljahre.alle_jahre()) == 1:
        raise Eingabefehler("Das einzige Schuljahr lässt sich nicht löschen.")
    schuljahre.loeschen(g.jahr)
    db.session.commit()
    flash(f"Das Schuljahr {name} wurde gelöscht.", "success")
    return redirect(url_for("start.index"))


@bp.post("/einstellungen/sichern")
def jetzt_sichern():
    sicherung = current_app.extensions["sicherung"]
    sicherung.sichern()
    # Einen Fehler zeigt die Seite selbst an.
    if sicherung.ordner and not sicherung.fehler:
        flash("Die Sicherungskopie ist auf dem aktuellen Stand." if sicherung.zuletzt
              else "Noch nichts zu sichern: Es gibt keine KuK.", "success")
    return redirect(url_for("main.einstellungen"))


def _einzuegig_machen(fachgruppe):
    """Alle rücken in Zug a, erst die bisherigen aus a, dann die aus b.
    Der Raum aus b bleibt nur, wenn a keinen hat."""
    for r in db.session.scalars(db.select(Raum).where(
            Raum.schuljahr == g.jahr, Raum.fachgruppe_id == fachgruppe.id, Raum.zug == "b")):
        a = _raum_an(fachgruppe, r.tag, r.stunde, "a")
        db.session.delete(r)
        db.session.flush()
        if a is None:
            _raum_setzen(fachgruppe, r.tag, r.stunde, "a", r.raum)
    felder = {}
    for k in alle_kuk(g.jahr):
        for e in k.eintraege:
            if e.fachgruppe_id == fachgruppe.id:
                felder.setdefault((e.tag, e.stunde), []).append(e)
    for reihe in felder.values():
        reihe.sort(key=lambda e: (e.zug, e.position, e.woche))
        for nr, e in enumerate(reihe):
            e.position, e.zug = nr, "a"


@bp.post("/einstellungen/fachgruppen")
def fachgruppen_speichern():
    """Namen für alle Schuljahre, Zügigkeit nur für das geöffnete."""
    for fg in alle_fachgruppen():
        name = request.form.get(f"name_{fg.id}", "").strip()
        if not name or len(name) > 60:
            raise Eingabefehler("Jede Fachgruppe braucht einen Namen (max. 60 Zeichen).")
        fg.name = name
        zuege = request.form.get(f"zuege_{fg.id}", str(zuege_von(g.jahr, fg.id)))
        if zuege not in ("1", "2"):
            raise Eingabefehler("Eine Fachgruppe ist ein- oder zweizügig.")
        zeile = db.session.get(Zuegigkeit, (g.jahr, fg.id))
        if zuege == "2" and not zeile:
            db.session.add(Zuegigkeit(schuljahr=g.jahr, fachgruppe_id=fg.id, zuege=2))
        elif zuege == "1" and zeile:
            db.session.delete(zeile)
            _einzuegig_machen(fg)
    _speichern()
    flash("Fachgruppen wurden gespeichert.", "success")
    return redirect(url_for("main.einstellungen"))

@bp.post("/einstellungen/raeume")
def raeume_speichern():
    """Abteilungsräume des Schuljahres, durch Komma, Semikolon oder Zeilen getrennt.
    Räume, die schon in Feldern stehen, bleiben dort."""
    namen = {}
    for teil in re.split(r"[,;\n]", request.form.get("raeume", "")):
        name = " ".join(teil.split())
        if len(name) > MAX_RAUM:
            raise Eingabefehler(f"{name}: Ein Raum hat höchstens {MAX_RAUM} Zeichen.")
        if name:
            namen.setdefault(name.casefold(), name)
    db.session.execute(db.delete(Abteilungsraum).where(Abteilungsraum.schuljahr == g.jahr))
    db.session.add_all(Abteilungsraum(schuljahr=g.jahr, name=n) for n in namen.values())
    db.session.commit()
    flash(f"{len(namen)} Abteilungsräume wurden gespeichert.", "success")
    return redirect(url_for("main.einstellungen", _anchor="raeume"))
