"""Sicherungskopien der Datenbank in einen eigenen Ordner, z.B. auf dem NAS.

Eine Datei pro Tag, die nach Änderungen aktualisiert wird. Läuft in einem
eigenen Thread, damit ein langsames oder fehlendes NAS die App nicht aufhält.
"""
import logging
import os
import re
import shutil
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from .versionen import jetzt

INTERVALL = 5 * 60  # Sekunden
MUSTER = re.compile(r"vetto_\d{4}-\d{2}-\d{2}\.db")
log = logging.getLogger(__name__)


class Sicherung:
    def __init__(self, instance_dir, ordner, anzahl):
        self.instance_dir = Path(instance_dir)
        self.datenbank = self.instance_dir / "stundenplan.db"
        self.ordner = Path(ordner) if ordner else None
        self.anzahl = anzahl
        self.zuletzt = None  # Zeitpunkt der letzten Sicherung seit dem Start
        self.fehler = ""
        self._stand = None  # Änderungszeit der zuletzt gesicherten Datenbank
        self._sperre = threading.Lock()

    def sichern(self):
        """Sichert, falls sich etwas geändert hat. Fehler landen in self.fehler."""
        if self.ordner is None:
            return
        with self._sperre:
            try:
                # Nicht selbst anlegen: Ist das NAS nicht verbunden, würde sonst
                # unbemerkt auf die eigene Platte gesichert.
                if not self.ordner.is_dir():
                    raise OSError(f"Ordner nicht erreichbar: {self.ordner}")
                stand = self.datenbank.stat().st_mtime_ns
                if stand != self._stand:
                    self._tagessicherung()
                    self._aufraeumen()
                    self._stand = stand
                self._umstellungskopien()
                self.fehler = ""
            except (OSError, sqlite3.Error) as fehler:
                self.fehler = str(fehler)
                log.error("Sicherung fehlgeschlagen: %s", fehler)

    def _tagessicherung(self):
        # Erst lokal einen sauberen Stand ziehen, SQLite auf Netzlaufwerken ist heikel.
        lokal = self.instance_dir / f"sicherung-{os.getpid()}.tmp"
        try:
            with closing(sqlite3.connect(self.datenbank)) as quelle, \
                    closing(sqlite3.connect(lokal)) as ziel:
                quelle.backup(ziel)
                leer = not ziel.execute("SELECT EXISTS (SELECT 1 FROM kuk)").fetchone()[0]
            if leer:
                return  # eine leere Datenbank darf keine gute Sicherung ersetzen
            self._ablegen(lokal, f"vetto_{jetzt():%Y-%m-%d}.db")
            self.zuletzt = jetzt()
        finally:
            lokal.unlink(missing_ok=True)

    def _ablegen(self, quelle, name):
        """Erst vollständig kopieren, dann umbenennen: nie eine halbe Sicherung."""
        zwischen = self.ordner / f"{name}.{os.getpid()}.tmp"
        try:
            shutil.copyfile(quelle, zwischen)
            os.replace(zwischen, self.ordner / name)
        finally:
            zwischen.unlink(missing_ok=True)

    def _aufraeumen(self):
        """Behält die neuesten Tagessicherungen. Fremde Dateien bleiben unberührt."""
        dateien = sorted(d for d in self.ordner.iterdir() if MUSTER.fullmatch(d.name))
        for alt in dateien[:-self.anzahl]:
            alt.unlink()

    def _umstellungskopien(self):
        """Kopien, die migration.py vor einer Umstellung in instance/ ablegt."""
        for kopie in self.instance_dir.glob("*.bak"):
            if not (self.ordner / kopie.name).exists():
                self._ablegen(kopie, kopie.name)

    def starten(self):
        """Sichert sofort und danach regelmäßig im Hintergrund."""
        if self.ordner is None:
            return

        def schleife():
            pause = threading.Event()
            while True:
                try:
                    self.sichern()
                except Exception:  # der Thread darf nie still enden
                    self.fehler = "Unerwarteter Fehler, siehe Ausgabe im Terminal"
                    log.exception("Sicherung fehlgeschlagen")
                pause.wait(INTERVALL)

        threading.Thread(target=schleife, name="sicherung", daemon=True).start()
