# VETTO

**V**ocational **E**ducation **T**ime**t**able **O**rganizer: Stundenplanung für
eine Abteilung mit vier Fachgruppen (Mo–Fr, 1.–8. Stunde). Flask und SQLite, ohne Login.

## Einrichten und starten (PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python run.py
```

Danach <http://127.0.0.1:5050> öffnen. Anderer Port: vorher `$env:PORT = "5051"` setzen.

Die Datenbank wird beim ersten Start angelegt. Erfundene Beispiel-KuK (nur bei leerer Datenbank):

```powershell
.venv\Scripts\python -m flask --app run.py seed-demo
```

## Regeln

- Pro Feld sind mehrere KuK möglich, jeder Eintrag kann einen Text haben (Klasse, Fach, Raum).
- Eine Person kann pro Termin nur einmal eingesetzt sein. Fixe Stunden zählen mit.
- Ziehen setzt, verschiebt und entfernt ganze Doppelstunden (1/2, 3/4, 5/6, 7/8). Ist die andere
  Hälfte schon belegt, wird nur die eine Stunde gesetzt. Im Dialog lässt sich der Haken
  „ganze Doppelstunde“ entfernen, um nur eine Stunde zu ändern oder zu löschen.
- Stunden gelten jede Woche oder nur in Woche A bzw. B. A und B zählen halb, und eine Person kann
  zum selben Termin in Woche A und B verschieden eingesetzt sein. Ist nur eine der beiden Wochen
  frei, wählt das Ziehen sie automatisch.
- Verplante Stunden können ein Fach haben (Lernfeld, Kommunikation, Englisch, WiPo), das die Farbe bestimmt.
- Die Zahl an einem Eintrag im Plan sind die Stunden der Person in dieser Fachgruppe, links stehen die freien.
- Frei = Wochenstunden − fixe Stunden − verplante Stunden. Unter 0 ist erlaubt und wird rot.

## Export

Auf der Übersicht und auf jeder KuK-Seite gibt es CSV und PDF. Das CSV ist eine Liste (eine Zeile pro
Stunde) mit Semikolon für deutsches Excel. Das PDF der Übersicht enthält erst alle Fachgruppen auf einer
Seite, dann jede einzeln. Fixe Stunden stehen nur im Export der jeweiligen Person.

## Versionen

Jede Änderung an verplanten und fixen Stunden wird automatisch festgehalten. Nach 30 Minuten Pause
oder an einem neuen Tag beginnt eine neue Version, benannt nach Tag, Monat und laufender Nummer
(`07.12-2`). Unter „Versionen“ lassen sich alte Stände ansehen und wiederherstellen. KuK und
Fachgruppennamen gehören nicht dazu. Versionen ersetzen kein Backup, sie liegen in derselben Datenbank.

Die Uhrzeit kommt vom Rechner. In Docker muss deshalb die Zeitzone gesetzt werden (`TZ=Europe/Berlin`).

## Prod einrichten und aktualisieren

Erste Einrichtung, wenn es den Ordner `prod` noch nicht gibt oder er leer ist:

```powershell
git clone https://github.com/sveroja/vetto.git C:\Stundenplantool\prod
cd C:\Stundenplantool\prod
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

Wurde `prod` schon von Hand kopiert, wird der Ordner so mit dem Repo verbunden (Daten bleiben):

```powershell
cd C:\Stundenplantool\prod
git init -b main
git remote add origin https://github.com/sveroja/vetto.git
git fetch origin
git checkout -f -B main origin/main
```

Starten, mit eigenem Port neben DEV:

```powershell
$env:PORT = "5051"
.venv\Scripts\python run.py
```

Update: VETTO in Prod beenden (Strg + C), dann

```powershell
git pull
.venv\Scripts\python -m pip install -r requirements.txt
```

und wieder starten. In Prod nichts am Code ändern, nur pullen.

`instance/` (Datenbank und Secret-Key) ist nicht im Repo: Echte Daten verlassen Prod nicht und werden
von Updates nicht überschrieben. Ältere Datenbanken stellt die App beim Start selbst um und legt
vorher eine Sicherungskopie in `instance/` ab.

Backup: bei gestoppter App `instance/stundenplan.db` kopieren.

Es gibt keinen Login: Wer die App im Netz erreicht, kann alles sehen und ändern. `run.py`
lauscht deshalb nur auf dem eigenen Rechner.

## Tests

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

## Name ändern

`APP_NAME` und `APP_LANGNAME` in `app/__init__.py`.
