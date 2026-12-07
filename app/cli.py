import click

from .extensions import db
from .models import Eintrag, Kuk, alle_fachgruppen, alle_kuk
from .schuljahre import aktuelles_jahr
from .versionen import festhalten

# Frei erfundene Personen
DEMO_KUK = [
    ("Anna", "Ahorn", "AHO", 25),
    ("Bernd", "Birke", "BIR", 27),
    ("Clara", "Distel", "DIS", 13.5),
    ("David", "Eiche", "EIC", 25),
    ("Emine", "Farn", "FAR", 18),
    ("Frank", "Ginster", "GIN", 4),
    ("Greta", "Hasel", "HAS", 20),
    ("Henning", "Kiefer", "KIE", 25),
]


def register_cli(app):
    @app.cli.command("seed-demo")
    def seed_demo():
        """Erfundene KuK zum Ausprobieren anlegen (nur wenn das Schuljahr leer ist)."""
        jahr = aktuelles_jahr()
        if alle_kuk(jahr):
            raise click.ClickException("Es gibt schon KuK, es wurde nichts geändert.")
        kuk = [
            Kuk(schuljahr=jahr, vorname=v, nachname=n, kuerzel=k, wochenstunden=w)
            for v, n, k, w in DEMO_KUK
        ]
        db.session.add_all(kuk)
        fg = alle_fachgruppen()
        for person, gruppe, tag, stunde, text in [
            (0, None, 0, 1, "Abt. Metall"),
            (0, None, 0, 2, "Abt. Metall"),
            (5, None, 4, 1, "Personalrat"),
            (0, 0, 1, 1, "IT24a"),
            (0, 0, 1, 2, "IT24a"),
            (1, 0, 1, 1, "IT24b"),
            (2, 1, 2, 3, ""),
            (3, 2, 3, 5, "Labor 2"),
            (4, 3, 4, 2, ""),
        ]:
            kuk[person].eintraege.append(
                Eintrag(
                    fachgruppe=None if gruppe is None else fg[gruppe],
                    tag=tag, stunde=stunde, text=text,
                )
            )
        festhalten(jahr, notiz="Demo-Daten")
        db.session.commit()
        click.echo(f"{len(kuk)} Demo-KuK angelegt.")
