"""Datenmodell.

Ein Eintrag belegt genau eine Stunde einer Person. Mit Fachgruppe ist er im
Fachgruppenplan verplant, ohne Fachgruppe ist er eine fixe Stunde (z.B. aus
einer anderen Abteilung). Beides zählt gegen die Wochenstunden, Stunden nur in
Woche A oder B zählen halb. Präsenz (Anwesenheit ohne Unterricht) ist ein
Eintrag ohne Fachgruppe mit praesenz=True: Sie belegt den Termin, zählt aber nicht.

Eine Doppelstunde (1/2, 3/4, 5/6, 7/8) sind zwei Einträge derselben Person in
derselben Fachgruppe und Woche. So lässt sich jede Hälfte einzeln ändern.

Das Fach eines Feldes im Plan der Fachgruppe gilt für alle darin, die kein
eigenes Fach haben (siehe fach_von). "Vakant" (Krankheit, Vertretung) wird wie ein
Fach gesetzt oder gilt über Kuk.vakant für alle Stunden einer Person.

Eine Fachgruppe ist pro Schuljahr ein- oder zweizügig (Zuegigkeit). Zweizügig ist
jedes Feld in Zug a (links) und b (rechts) geteilt, das Fach gilt für beide.
Jeder Eintrag merkt sich seinen Zug, in einzügigen Fachgruppen zählt er nicht.

Räume gehören wie das Fach zum Feld, zweizügig je Zug (einzügig immer Zug a).
Ein Raum steht zur selben Zeit nur in einem Feld. Die Abteilungsräume sind die
Vorgabe eines Schuljahres, aus der man Räume in die Felder zieht.

Schuljahre werden durch das Jahr bezeichnet, in dem sie beginnen: 2026 = 2026/27.
KuK gibt es pro Schuljahr, Einträge gehören über die KuK zum Schuljahr.
"""
import re
from datetime import date

from sqlalchemy.orm import selectinload

from .extensions import db

TAGE = ["Mo", "Di", "Mi", "Do", "Fr"]
STUNDEN = list(range(1, 9))
WOCHEN = {"": "jede Woche", "A": "Woche A", "B": "Woche B"}
# Schlüssel stehen in der Datenbank und als Klasse fach-... in app.css
ZUEGE = ("a", "b")
FAECHER = {
    "": "ohne Angabe", "LF": "Lernfeld", "KOM": "Kommunikation",
    "EN": "Englisch", "WIPO": "WiPo", "VAK": "Vakant",
}
ANZAHL_FACHGRUPPEN = 4
MAX_RAUM = 12  # Zeichen


def partner_stunde(stunde):
    """Die andere Hälfte der Doppelstunde: 1<->2, 3<->4, 5<->6, 7<->8."""
    return stunde + 1 if stunde % 2 else stunde - 1


def jahr_name(jahr):
    return f"{jahr}/{(jahr + 1) % 100:02}"


def heutiges_schuljahr():
    """Das Schuljahr beginnt am 1. August."""
    heute = date.today()
    return heute.year if heute.month >= 8 else heute.year - 1


class Schuljahr(db.Model):
    beginn = db.Column(db.Integer, primary_key=True, autoincrement=False)


class Fachgruppe(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), nullable=False)


class Kuk(db.Model):
    # IDs nie wiederverwenden: sonst zeigen alte Lesezeichen und alte Versionen
    # nach dem Löschen irgendwann auf eine andere Person.
    __table_args__ = (
        db.UniqueConstraint("schuljahr", "kuerzel", name="uq_schuljahr_kuerzel"),
        {"sqlite_autoincrement": True},
    )

    id = db.Column(db.Integer, primary_key=True)
    schuljahr = db.Column(db.ForeignKey("schuljahr.beginn"), nullable=False)
    vorname = db.Column(db.String(60), nullable=False)
    nachname = db.Column(db.String(60), nullable=False)
    kuerzel = db.Column(db.String(6), nullable=False)
    wochenstunden = db.Column(db.Float, nullable=False)
    # Alle Stunden sind vakant. Die Fächer der Einträge bleiben dabei erhalten.
    vakant = db.Column(db.Boolean, nullable=False, default=False, server_default="0")

    eintraege = db.relationship(
        "Eintrag", back_populates="kuk", cascade="all, delete-orphan"
    )

    @property
    def name(self):
        return f"{self.vorname} {self.nachname}"

    @property
    def fix(self):
        return sum(e.wert for e in self.eintraege if e.ist_fix)

    @property
    def verplant(self):
        return sum(e.wert for e in self.eintraege if e.ist_verplant)

    @property
    def praesenz(self):
        """Präsenzstunden, zählen nicht gegen die Wochenstunden."""
        return sum(e.wert for e in self.eintraege if e.praesenz)

    @property
    def rest(self):
        return self.wochenstunden - self.fix - self.verplant

    def am(self, tag, stunde):
        """Einträge zu einem Termin: keiner, einer oder je einer in Woche A und B."""
        return sorted(
            (e for e in self.eintraege if (e.tag, e.stunde) == (tag, stunde)),
            key=lambda e: e.woche,
        )

    def konflikt(self, tag, stunde, woche, ausser=()):
        """Der Eintrag, der einem Einsatz zu diesem Termin im Weg steht."""
        for e in self.am(tag, stunde):
            if e not in ausser and (not e.woche or not woche or e.woche == woche):
                return e
        return None

    def freie_woche(self, tag, stunde):
        """"" = ganz frei, "A"/"B" = nur diese Woche frei, None = belegt."""
        for woche in WOCHEN:
            if not self.konflikt(tag, stunde, woche):
                return woche
        return None


class Eintrag(db.Model):
    # "Jede Woche" neben "Woche A" verhindert Kuk.konflikt(), die Datenbank
    # sichert nur gleiche Wochen ab. IDs nicht wiederverwenden: ein noch offener
    # Tab könnte sonst einen fremden Eintrag ändern.
    __table_args__ = (
        db.UniqueConstraint("kuk_id", "tag", "stunde", "woche", name="uq_kuk_termin_woche"),
        {"sqlite_autoincrement": True},
    )

    id = db.Column(db.Integer, primary_key=True)
    kuk_id = db.Column(db.ForeignKey("kuk.id"), nullable=False)
    fachgruppe_id = db.Column(db.ForeignKey("fachgruppe.id"))  # None = fix
    tag = db.Column(db.Integer, nullable=False)  # 0 = Montag
    stunde = db.Column(db.Integer, nullable=False)  # 1-8
    woche = db.Column(db.String(1), nullable=False, default="")  # "", "A" oder "B"
    text = db.Column(db.String(60), nullable=False, default="")
    # Eigenes Fach der Person, leer = Fach des Feldes
    fach = db.Column(db.String(4), nullable=False, default="", server_default="")
    # Reihenfolge im Feld der Fachgruppe, bei Gleichstand nach Woche und Name
    position = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    zug = db.Column(db.String(1), nullable=False, default="a", server_default="a")  # "a" oder "b"
    # Anwesenheit ohne Unterricht, immer ohne Fachgruppe
    praesenz = db.Column(db.Boolean, nullable=False, default=False, server_default="0")

    kuk = db.relationship("Kuk", back_populates="eintraege")
    fachgruppe = db.relationship("Fachgruppe")

    @property
    def ist_fix(self):
        return self.fachgruppe_id is None and not self.praesenz

    @property
    def ist_verplant(self):
        return self.fachgruppe_id is not None

    @property
    def art(self):
        """Bezeichnung in Plänen, Meldungen und Exporten."""
        if self.praesenz:
            return "Präsenz"
        if self.ist_fix:
            return "fix"
        return f"{self.fachgruppe.name} {self.zug_name}".strip()

    @property
    def zug_name(self):
        """Zug in zweizügigen Fachgruppen, sonst ""."""
        if self.ist_verplant and zuege_von(self.kuk.schuljahr, self.fachgruppe_id) == 2:
            return self.zug
        return ""

    @property
    def eigenes_fach(self):
        """Abweichung vom Fach des Feldes, "" = keine. Präsenz ist nie vakant."""
        return "VAK" if self.kuk.vakant and not self.praesenz else self.fach

    @property
    def wert(self):
        """Anrechnung auf die Wochenstunden."""
        return 0.5 if self.woche else 1

    @property
    def partner(self):
        """Die andere Hälfte der Doppelstunde, falls vorhanden."""
        for e in self.kuk.am(self.tag, partner_stunde(self.stunde)):
            if (e.fachgruppe_id, e.woche, e.praesenz) == (self.fachgruppe_id, self.woche, self.praesenz):
                return e
        return None


class Feld(db.Model):
    """Fach eines Feldes. Felder ohne Fach haben keine Zeile."""

    schuljahr = db.Column(db.ForeignKey("schuljahr.beginn"), primary_key=True)
    fachgruppe_id = db.Column(db.ForeignKey("fachgruppe.id"), primary_key=True)
    tag = db.Column(db.Integer, primary_key=True, autoincrement=False)
    stunde = db.Column(db.Integer, primary_key=True, autoincrement=False)
    fach = db.Column(db.String(4), nullable=False)


class Zuegigkeit(db.Model):
    """Zweizügige Fachgruppen eines Schuljahres. Ohne Zeile ist eine Fachgruppe einzügig."""

    schuljahr = db.Column(db.ForeignKey("schuljahr.beginn"), primary_key=True)
    fachgruppe_id = db.Column(db.ForeignKey("fachgruppe.id"), primary_key=True)
    zuege = db.Column(db.Integer, nullable=False)  # 1 oder 2


def zuege_von(jahr, fachgruppe_id):
    z = db.session.get(Zuegigkeit, (jahr, fachgruppe_id))
    return z.zuege if z else 1


def alle_zuege(jahr):
    """{fachgruppe_id: 1 oder 2} für alle Fachgruppen"""
    zweizuegig = {
        z.fachgruppe_id: z.zuege
        for z in db.session.scalars(db.select(Zuegigkeit).where(Zuegigkeit.schuljahr == jahr))
    }
    return {fg.id: zweizuegig.get(fg.id, 1) for fg in alle_fachgruppen()}


class Raum(db.Model):
    """Raum eines Feldes, zweizügig je Zug. Felder ohne Raum haben keine Zeile."""

    schuljahr = db.Column(db.ForeignKey("schuljahr.beginn"), primary_key=True)
    fachgruppe_id = db.Column(db.ForeignKey("fachgruppe.id"), primary_key=True)
    tag = db.Column(db.Integer, primary_key=True, autoincrement=False)
    stunde = db.Column(db.Integer, primary_key=True, autoincrement=False)
    zug = db.Column(db.String(1), primary_key=True)
    raum = db.Column(db.String(MAX_RAUM), nullable=False)


class Abteilungsraum(db.Model):
    """Vorgegebene Räume eines Schuljahres, die sich in die Felder ziehen lassen."""

    schuljahr = db.Column(db.ForeignKey("schuljahr.beginn"), primary_key=True)
    name = db.Column(db.String(MAX_RAUM), primary_key=True)


def raum_sortierung(name):
    """Natürliche Reihenfolge: A 9 vor A 10"""
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", name)]


def abteilungsraeume(jahr):
    return sorted(db.session.scalars(
        db.select(Abteilungsraum.name).where(Abteilungsraum.schuljahr == jahr)
    ), key=raum_sortierung)


def alle_raeume(jahr):
    """{(fachgruppe_id, tag, stunde, zug): raum}"""
    return {
        (r.fachgruppe_id, r.tag, r.stunde, r.zug): r.raum
        for r in db.session.scalars(db.select(Raum).where(Raum.schuljahr == jahr))
    }


def raum_von(eintrag, raeume):
    """Raum des Feldes und Zuges, in dem der Eintrag steht. raeume wie aus alle_raeume()."""
    if not eintrag.ist_verplant:
        return ""
    return raeume.get((eintrag.fachgruppe_id, eintrag.tag, eintrag.stunde, eintrag.zug), "")


class Version(db.Model):
    """Stand aller Einträge und Felder. Enthält bewusst keine Namen, nur IDs der KuK."""

    id = db.Column(db.Integer, primary_key=True)
    schuljahr = db.Column(db.ForeignKey("schuljahr.beginn"), nullable=False)
    beginn = db.Column(db.DateTime, nullable=False)
    zuletzt = db.Column(db.DateTime, nullable=False)
    nummer = db.Column(db.Integer, nullable=False)  # laufend pro Tag
    offen = db.Column(db.Boolean, nullable=False, default=True)  # wird noch fortgeschrieben
    notiz = db.Column(db.String(100), nullable=False, default="")
    eintraege = db.Column(db.JSON, nullable=False)
    felder = db.Column(db.JSON, nullable=False)
    raeume = db.Column(db.JSON, nullable=False, default=list, server_default="[]")

    @property
    def name(self):
        return f"{self.beginn:%d.%m}-{self.nummer}"


def alle_kuk(jahr):
    kuk = db.session.scalars(
        db.select(Kuk).where(Kuk.schuljahr == jahr).options(selectinload(Kuk.eintraege))
    ).all()
    return sorted(kuk, key=lambda k: (k.nachname.casefold(), k.vorname.casefold()))


def alle_felder(jahr):
    """{(fachgruppe_id, tag, stunde): fach}"""
    return {
        (f.fachgruppe_id, f.tag, f.stunde): f.fach
        for f in db.session.scalars(db.select(Feld).where(Feld.schuljahr == jahr))
    }


def fach_von(eintrag, felder):
    """Eigenes Fach der Person, sonst das des Feldes. felder wie aus alle_felder()."""
    return eintrag.eigenes_fach or _fach_des_feldes(eintrag, felder)


def _fach_des_feldes(eintrag, felder):
    return felder.get((eintrag.fachgruppe_id, eintrag.tag, eintrag.stunde), "")


def fach_text(eintrag, felder):
    """Name des Fachs. Bei vakanten Stunden steht dabei, was zu vertreten ist."""
    fach = fach_von(eintrag, felder)
    if fach == "VAK":
        for f in (eintrag.fach, _fach_des_feldes(eintrag, felder)):
            if f not in ("", "VAK"):
                return f"{FAECHER[fach]} ({FAECHER[f]})"
    return FAECHER[fach] if fach else ""


def alle_fachgruppen():
    return db.session.scalars(db.select(Fachgruppe).order_by(Fachgruppe.id)).all()


def fachgruppen_anlegen():
    if not alle_fachgruppen():
        for nr in range(1, ANZAHL_FACHGRUPPEN + 1):
            db.session.add(Fachgruppe(name=f"Fachgruppe {nr}"))
        db.session.commit()
