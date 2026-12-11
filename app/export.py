"""Export der Pläne als CSV (Liste) und PDF (zum Aushängen). Excel: export_excel.py"""
import csv
import io
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import KeepInFrame, Paragraph, Spacer, Table

from .models import FAECHER, STUNDEN, TAGE, WOCHEN, ZUEGE, fach_text, fach_von, raum_von

# Eigene Schrift: Die PDF-Standardschriften können z.B. kein ł, ş oder ı.
SCHRIFT, FETT = "DejaVu", "DejaVu-Bold"
_FONTS = Path(__file__).parent / "fonts"
pdfmetrics.registerFont(TTFont(SCHRIFT, _FONTS / "DejaVuSansCondensed.ttf"))
pdfmetrics.registerFont(TTFont(FETT, _FONTS / "DejaVuSansCondensed-Bold.ttf"))
pdfmetrics.registerFontFamily(SCHRIFT, normal=SCHRIFT, bold=FETT, italic=SCHRIFT, boldItalic=FETT)

BLAU, LINIE, GRAU = HexColor("#005296"), HexColor("#b8c4d0"), HexColor("#5a6b7b")
# (Fläche, Schrift) wie .fach-... in app.css
FARBEN = {
    "": (HexColor("#e9ecef"), HexColor("#1d2b38")),
    "LF": (HexColor("#237a3b"), white),
    "KOM": (HexColor("#8a5a2b"), white),
    "EN": (HexColor("#b5e0fb"), HexColor("#1d2b38")),
    "WIPO": (HexColor("#1c3f94"), white),
    "VAK": (HexColor("#d6202a"), white),
    "PRAES": (HexColor("#dcf0f2"), HexColor("#1d2b38")),  # wie .block-praesenz
}
SEITE = landscape(A4)
RAND = 10 * mm
INNEN = SEITE[0] - 2 * RAND


@dataclass
class Auswahl:
    """Was in PDF oder Excel soll, samt den Daten dafür."""

    uebersicht: bool
    fachgruppen: list
    kuk: list
    alle_fachgruppen: list
    eintraege: list  # alle verplanten Einträge, sortiert
    felder: dict
    stand: str
    kuk_zeile: Callable  # Unterzeile für eine Person
    praesenz: bool = False  # Blatt mit der Präsenz aller KuK
    praesenz_eintraege: list = ()
    zuege: dict = field(default_factory=dict)  # {fachgruppe_id: 1 oder 2}
    raeume: dict = field(default_factory=dict)  # wie aus alle_raeume()

    def raum(self, fg, tag, zug, stunde):
        """Raum eines Feldes, zug wie aus spalten(): None bei einzügigen Fachgruppen."""
        return self.raeume.get((fg.id, tag, stunde, zug or "a"), "")

    def eintraege_von_gruppe(self, fg):
        return [e for e in self.eintraege if e.fachgruppe_id == fg.id]

    def eintraege_von_kuk(self, kuk):
        return sorted(kuk.eintraege, key=lambda e: (e.tag, e.stunde, e.woche))


def text_uebersicht(e):
    woche = f" ({e.woche})" if e.woche else ""
    return f"{e.kuk.kuerzel}{woche} {e.text}".strip()


def spalten(zuege=1):
    """Spalten eines Plans: (Tag, Zug, Überschrift). Zweizügig hat jeder Tag a und b."""
    if zuege == 2:
        return [(tag, zug, f"{name} {zug}") for tag, name in enumerate(TAGE) for zug in ZUEGE]
    return [(tag, None, name) for tag, name in enumerate(TAGE)]


def in_spalte(e, tag, zug, stunde):
    return (e.tag, e.stunde) == (tag, stunde) and zug in (None, e.zug)


def farbschluessel(e, felder):
    """Schlüssel in FARBEN: Präsenz hat ihre eigene Farbe, sonst das Fach."""
    return "PRAES" if e.praesenz else fach_von(e, felder)


def raum_text(raum):
    return f"Raum {raum}" if raum else ""


def text_person(e, felder, raeume=None):
    kopf = e.art
    woche = f", {WOCHEN[e.woche]}" if e.woche else ""
    raum = raum_text(raum_von(e, raeume or {}))
    details = " · ".join(t for t in (fach_text(e, felder), raum, e.text) if t)
    return f"{kopf}{woche}" + (f"\n{details}" if details else "")


# --- CSV ------------------------------------------------------------------

def _zelle(wert):
    """Excel würde Text, der mit = + - @ beginnt, als Formel ausführen."""
    return f"'{wert}" if wert[:1] in ("=", "+", "-", "@", "\t", "\r") else wert


def _csv(zeilen):
    puffer = io.StringIO()
    # Semikolon und BOM, damit deutsches Excel Spalten und Umlaute erkennt
    schreiber = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
    schreiber.writerow(
        ["Fachgruppe", "Tag", "Stunde", "Woche", "Kürzel", "Nachname", "Vorname", "Fach", "Raum",
         "Text"]
    )
    schreiber.writerows(zeilen)
    return puffer.getvalue().encode("utf-8-sig")


def _csv_zeile(e, felder, raeume):
    return [
        _zelle(e.art),
        TAGE[e.tag], e.stunde, WOCHEN[e.woche],
        _zelle(e.kuk.kuerzel), _zelle(e.kuk.nachname), _zelle(e.kuk.vorname),
        fach_text(e, felder), _zelle(raum_von(e, raeume)), _zelle(e.text),
    ]


def kuk_csv(eintraege, felder, raeume):
    return _csv(_csv_zeile(e, felder, raeume) for e in eintraege)


def uebersicht_csv(fachgruppen, eintraege, felder, raeume):
    """Felder mit Fach oder Raum, aber ohne KuK, stehen mit leerem Namen in der Liste."""
    namen = {fg.id: fg.name for fg in fachgruppen}
    zeilen = [((e.fachgruppe_id, e.tag, e.stunde), _csv_zeile(e, felder, raeume))
              for e in eintraege]
    besetzt = {feld for feld, _ in zeilen}
    leer = set(felder) | {(fg, tag, stunde) for fg, tag, stunde, _ in raeume}
    for feld in sorted(leer - besetzt):
        fg, tag, stunde = feld
        raum = " / ".join(r for z in ZUEGE if (r := raeume.get((*feld, z))))
        zeilen.append((feld, [
            _zelle(namen[fg]), TAGE[tag], stunde, "", "", "", "",
            FAECHER[felder[feld]] if feld in felder else "",
            _zelle(raum), "",
        ]))
    zeilen.sort(key=lambda z: z[0])
    return _csv(zeile for _, zeile in zeilen)


# --- PDF ------------------------------------------------------------------

def _stil(groesse, **optionen):
    return ParagraphStyle(
        "", fontName=SCHRIFT, fontSize=groesse, leading=groesse * 1.25, **optionen
    )


def _kaertchen(inhalt, breite, groesse, farben):
    flaeche, schrift = farben
    return Table(
        [[Paragraph(inhalt, _stil(groesse, textColor=schrift))]], colWidths=[breite],
        style=[
            ("BACKGROUND", (0, 0), (-1, -1), flaeche),
            ("BOX", (0, 0), (-1, -1), 0.8, HexColor("#c5ced6")),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ],
    )


def _raster(eintraege, beschriftung, farben, breite, hoehe, groesse, hintergrund=(), zuege=1,
            raum=None):
    """Tabelle Mo-Fr, 1.-8. Stunde, zweizügig mit a und b je Tag.
    hintergrund: (tag, stunde, fach) je gefärbtem Feld. raum(tag, zug, stunde): Raum des Feldes."""
    links = 7 * mm
    plan = spalten(zuege)
    spalte = (breite - links) / len(plan)
    kopf = _stil(groesse, alignment=1, textColor=GRAU)
    faecher = {(tag, stunde): fach for tag, stunde, fach in hintergrund}

    def raumzeile(tag, zug, stunde):
        name = raum(tag, zug, stunde) if raum else ""
        if not name:
            return []
        fach = faecher.get((tag, stunde))
        farbe = FARBEN[fach][1] if fach else GRAU
        return [Paragraph(escape(raum_text(name)), _stil(groesse * 0.85, alignment=2, textColor=farbe))]

    zeilen = [[""] + [Paragraph(f"<b>{escape(t)}</b>", kopf) for _, _, t in plan]]
    for stunde in STUNDEN:
        zeilen.append([Paragraph(f"<b>{stunde}</b>", kopf)] + [
            raumzeile(tag, zug, stunde) + [
                _kaertchen(beschriftung(e), spalte - 4, groesse, farben(e))
                for e in eintraege if in_spalte(e, tag, zug, stunde)]
            for tag, zug, _ in plan
        ])
    kopfhoehe = groesse * 1.25 + 4
    mindesthoehe = (hoehe - kopfhoehe) / len(STUNDEN) - 4  # ohne Innenabstand
    # Unsichtbarer Abstandhalter gibt leeren Zeilen ihre Höhe, volle dürfen wachsen
    for zeile in zeilen[1:]:
        zeile.append(Spacer(0, mindesthoehe))
    return Table(
        zeilen, colWidths=[links] + [spalte] * len(plan) + [0],
        style=[
            ("BACKGROUND", (tag * zuege + 1, stunde), ((tag + 1) * zuege, stunde), FARBEN[fach][0])
            for tag, stunde, fach in hintergrund
        ] + [
            ("GRID", (1, 1), (-2, -1), 0.5, LINIE),
        ] + [
            # Zwischen den Tagen kräftiger, damit a und b als ein Feld erkennbar bleiben
            ("LINEAFTER", (tag * zuege, 1), (tag * zuege, -1), 1.2, GRAU)
            for tag in range(1, len(TAGE)) if zuege == 2
        ] + [
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("VALIGN", (0, 0), (0, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 1), ("RIGHTPADDING", (0, 0), (-1, -1), 1),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ],
    )


def _einpassen(c, inhalt, x, oben, breite, hoehe):
    """Zeichnet den Inhalt und verkleinert ihn, falls er nicht passt."""
    rahmen = KeepInFrame(breite, hoehe, inhalt, mode="shrink")
    _, h = rahmen.wrapOn(c, breite, hoehe)
    rahmen.drawOn(c, x, oben - h)


def _seitenkopf(c, titel, unterzeile, legende=True):
    """Titel, Stand und Legende. Gibt die Oberkante für den Inhalt zurück."""
    breite, hoehe = SEITE
    y = hoehe - RAND - 10
    c.setFillColor(BLAU)
    c.setFont(FETT, 14)
    c.drawString(RAND, y, titel)
    c.setFillColor(GRAU)
    c.setFont(SCHRIFT, 8)
    c.drawString(RAND, y - 13, unterzeile)
    x = breite - RAND
    for fach in reversed([f for f in FAECHER if f and legende]):
        flaeche, schrift = FARBEN[fach]
        w = pdfmetrics.stringWidth(FAECHER[fach], SCHRIFT, 8) + 8
        x -= w + 3
        c.setFillColor(flaeche)
        c.roundRect(x, y - 2, w, 12, 2, stroke=0, fill=1)
        c.setFillColor(schrift)
        c.drawString(x + 4, y + 1, FAECHER[fach])
    return y - 20


def _markup(text, kopf):
    """Text für reportlab, der Anfang (kopf) steht fett."""
    return f"<b>{escape(kopf)}</b>" + escape(text[len(kopf):]).replace("\n", "<br/>")


def _gruppen_raster(fg, auswahl, breite, hoehe, groesse):
    # Das Fach färbt das ganze Feld. Personen stehen weiß darauf, mit eigenem Fach farbig.
    hintergrund = [(t, s, f) for (fg_id, t, s), f in auswahl.felder.items() if fg_id == fg.id]
    return _raster(
        auswahl.eintraege_von_gruppe(fg),
        lambda e: _markup(text_uebersicht(e), e.kuk.kuerzel),
        lambda e: FARBEN[e.eigenes_fach] if e.eigenes_fach else (white, HexColor("#1d2b38")),
        breite, hoehe, groesse, hintergrund, auswahl.zuege.get(fg.id, 1),
        lambda tag, zug, stunde: auswahl.raum(fg, tag, zug, stunde),
    )


def _seite_uebersicht(c, auswahl):
    """Alle Fachgruppen auf einer Seite."""
    oben = _seitenkopf(c, "Stundenplan Übersicht", auswahl.stand)
    abstand = 5 * mm
    breite = (INNEN - abstand) / 2
    hoehe = (oben - RAND - abstand) / 2
    for nr, fg in enumerate(auswahl.alle_fachgruppen):
        titel = Table(
            [[Paragraph(f"<b>{escape(fg.name)}</b>", _stil(8, textColor=white))]],
            colWidths=[breite], rowHeights=[14],
            style=[("BACKGROUND", (0, 0), (-1, -1), BLAU), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                   ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)],
        )
        _einpassen(
            c, [titel, _gruppen_raster(fg, auswahl, breite, hoehe - 16, 6.5)],
            RAND + (nr % 2) * (breite + abstand), oben - (nr // 2) * (hoehe + abstand),
            breite, hoehe,
        )


def _seite_gruppe(c, fg, auswahl):
    oben = _seitenkopf(c, fg.name, auswahl.stand)
    hoehe = oben - RAND
    _einpassen(c, [_gruppen_raster(fg, auswahl, INNEN, hoehe - 2, 9)], RAND, oben, INNEN, hoehe)


def _seite_kuk(c, kuk, auswahl):
    oben = _seitenkopf(c, f"{kuk.name} ({kuk.kuerzel})", auswahl.kuk_zeile(kuk))
    hoehe, felder = oben - RAND, auswahl.felder

    def text(e):
        return _markup(text_person(e, felder, auswahl.raeume), e.art)

    plan = _raster(auswahl.eintraege_von_kuk(kuk), text,
                   lambda e: FARBEN[farbschluessel(e, felder)], INNEN, hoehe - 2, 9)
    _einpassen(c, [plan], RAND, oben, INNEN, hoehe)


def _seite_praesenz(c, auswahl):
    oben = _seitenkopf(c, "Präsenz aller KuK", auswahl.stand, legende=False)
    hoehe = oben - RAND
    plan = _raster(auswahl.praesenz_eintraege, lambda e: _markup(text_uebersicht(e), e.kuk.kuerzel),
                   lambda e: FARBEN["PRAES"], INNEN, hoehe - 2, 9)
    _einpassen(c, [plan], RAND, oben, INNEN, hoehe)


def pdf(auswahl):
    """Eine Seite pro gewähltem Blatt, mit Lesezeichen."""
    seiten = [("Übersicht", lambda c: _seite_uebersicht(c, auswahl))] if auswahl.uebersicht else []
    seiten += [(fg.name, lambda c, fg=fg: _seite_gruppe(c, fg, auswahl)) for fg in auswahl.fachgruppen]
    if auswahl.praesenz:
        seiten.append(("Präsenz", lambda c: _seite_praesenz(c, auswahl)))
    seiten += [(k.name, lambda c, k=k: _seite_kuk(c, k, auswahl)) for k in auswahl.kuk]
    puffer = io.BytesIO()
    c = Canvas(puffer, pagesize=SEITE)
    c.setTitle(f"Stundenplan {seiten[0][0]}" if len(seiten) == 1 else "Stundenpläne")
    for nr, (titel, zeichnen) in enumerate(seiten):
        c.bookmarkPage(str(nr))
        c.addOutlineEntry(titel, str(nr))
        zeichnen(c)
        c.showPage()
    c.save()
    return puffer.getvalue()
