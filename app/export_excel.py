"""Excel-Export: ein Tabellenblatt mit Stundenplan pro Fachgruppe und pro Person."""
import io
import math
import re

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .export import (
    FARBEN, farbschluessel, in_spalte, raum_text, spalten, text_person, text_uebersicht,
)
from .models import FAECHER, STUNDEN

SPALTENBREITE = 26  # Zeichen, zweizügig je Zug SPALTENBREITE_ZUG
SPALTENBREITE_ZUG = 16
ZEILENHOEHE = 15  # Punkt pro Textzeile
BLAU, GRAU = "005296", "5A6B7B"
DUENN, DICK = Side(style="thin", color="D6DEE7"), Side(style="medium", color="8595A5")


def _hex(farbe):
    return farbe.hexval()[2:].upper()


def _schreiben(ws, zeile, spalte, wert, **stil):
    zelle = ws.cell(zeile, spalte)
    if isinstance(wert, str):
        wert = ILLEGAL_CHARACTERS_RE.sub("", wert)
    zelle.value = wert
    if isinstance(wert, str) and wert:
        zelle.data_type = "s"  # Eingaben wie "=1+1" bleiben Text und werden keine Formel
    for name, w in stil.items():
        setattr(zelle, name, w)
    return zelle


def _blattname(wb, name):
    """Excel erlaubt 31 Zeichen, manche Sonderzeichen nicht und keine Dopplungen."""
    name = re.sub(r"[\[\]:*?/\\]", "-", ILLEGAL_CHARACTERS_RE.sub("", name)).strip(" '") or "Blatt"
    vorhanden = {ws.title.casefold() for ws in wb} | {"history"}
    kandidat, nr = name[:31], 2
    while kandidat.casefold() in vorhanden:
        zusatz = f" ({nr})"
        kandidat, nr = name[:31 - len(zusatz)] + zusatz, nr + 1
    return kandidat


def _blatt(wb, blattname, titel, unterzeile, eintraege, text, felder, fachgruppe=None, legende=True,
           zuege=1, raum=None):
    """raum(tag, zug, stunde): Raum eines Feldes, steht in einer eigenen Zeile über den KuK."""
    ws = wb.create_sheet(_blattname(wb, blattname))
    _schreiben(ws, 1, 1, titel, font=Font(bold=True, size=14, color=BLAU))
    _schreiben(ws, 2, 1, unterzeile, font=Font(size=9, color=GRAU))
    for spalte, fach in enumerate((f for f in FAECHER if f and legende), start=2):
        flaeche, schrift = FARBEN[fach]
        _schreiben(ws, 3, spalte, FAECHER[fach], font=Font(size=9, color=_hex(schrift)),
                   fill=PatternFill("solid", fgColor=_hex(flaeche)),
                   alignment=Alignment(horizontal="center"))

    ws.column_dimensions["A"].width = 6
    kopf = {"font": Font(bold=True, color="FFFFFF"), "fill": PatternFill("solid", fgColor=BLAU),
            "alignment": Alignment(horizontal="center")}
    _schreiben(ws, 5, 1, "Std.", **kopf)
    plan = spalten(zuege)
    breite = SPALTENBREITE_ZUG if zuege == 2 else SPALTENBREITE
    for nr, (_, _, name) in enumerate(plan):
        ws.column_dimensions[get_column_letter(nr + 2)].width = breite
        _schreiben(ws, 5, nr + 2, name, **kopf)

    zeile = 6
    for stunde in STUNDEN:
        # Jede Person bekommt eine eigene Zelle, damit jede ihre Fachfarbe haben kann.
        inhalte = [[e for e in eintraege if in_spalte(e, tag, zug, stunde)] for tag, zug, _ in plan]
        raeume = [raum(tag, zug, stunde) if raum else "" for tag, zug, _ in plan]
        if any(raeume):
            inhalte = [[raum_text(r)] + inhalt for r, inhalt in zip(raeume, inhalte)]
        anzahl = max(1, *(len(s) for s in inhalte))
        for nr in range(anzahl):
            oben = DICK if nr == 0 else None
            unten = DICK if nr == anzahl - 1 else None
            zeilen_text = 2 if anzahl == 1 else 1
            ws.cell(zeile + nr, 1).border = Border(top=oben, bottom=unten, left=DICK, right=DICK)
            for spalte, ((tag, zug, _), inhalt) in enumerate(zip(plan, inhalte), start=2):
                e = inhalt[nr] if nr < len(inhalt) else None
                schrift_stil = {}
                if isinstance(e, str):  # Raum, in der Farbe des Feldes
                    fach, wert = felder.get((fachgruppe, tag, stunde), ""), e or None
                    schrift_stil = {"size": 9, "italic": True}
                elif e:
                    fach, wert = farbschluessel(e, felder), text(e)
                    zeilen_text = max(zeilen_text, sum(
                        math.ceil(len(z) / (breite - 3)) or 1 for z in wert.split("\n")
                    ))
                else:
                    # Rest des Feldes in der Farbe des Feldes
                    fach, wert = felder.get((fachgruppe, tag, stunde), ""), None
                flaeche, schrift = FARBEN[fach]
                # Zwischen a und b nur eine dünne Linie: beide gehören zum selben Feld
                zelle = _schreiben(
                    ws, zeile + nr, spalte, wert, font=Font(color=_hex(schrift), **schrift_stil),
                    alignment=Alignment(wrap_text=True, vertical="top"),
                    border=Border(top=oben or DUENN, bottom=unten or DUENN,
                                  left=DUENN if zug == "b" else DICK,
                                  right=DUENN if zug == "a" else DICK),
                )
                if e or fach:
                    zelle.fill = PatternFill("solid", fgColor=_hex(flaeche))
            ws.row_dimensions[zeile + nr].height = zeilen_text * ZEILENHOEHE
        _schreiben(ws, zeile, 1, stunde, font=Font(bold=True, color=GRAU),
                   alignment=Alignment(horizontal="center", vertical="center"))
        if anzahl > 1:
            ws.merge_cells(start_row=zeile, end_row=zeile + anzahl - 1, start_column=1, end_column=1)
        zeile += anzahl

    ws.sheet_view.showGridLines = False
    ws.freeze_panes = "B6"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def excel(auswahl):
    wb = Workbook()
    wb.remove(wb.active)
    for fg in auswahl.fachgruppen:
        _blatt(wb, fg.name, fg.name, auswahl.stand, auswahl.eintraege_von_gruppe(fg),
               text_uebersicht, auswahl.felder, fachgruppe=fg.id, zuege=auswahl.zuege.get(fg.id, 1),
               raum=lambda tag, zug, stunde, fg=fg: auswahl.raum(fg, tag, zug, stunde))
    if auswahl.praesenz:
        _blatt(wb, "Präsenz", "Präsenz aller KuK", auswahl.stand, auswahl.praesenz_eintraege,
               text_uebersicht, {}, legende=False)
    for k in auswahl.kuk:
        _blatt(wb, f"{k.kuerzel} {k.nachname}", f"{k.name} ({k.kuerzel})", auswahl.kuk_zeile(k),
               auswahl.eintraege_von_kuk(k),
               lambda e: text_person(e, auswahl.felder, auswahl.raeume), auswahl.felder)
    puffer = io.BytesIO()
    wb.save(puffer)
    return puffer.getvalue()
