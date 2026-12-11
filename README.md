# VETTO

**V**ocational **E**ducation **T**ime**t**able **O**rganizer: Stundenplanung für
eine Abteilung mit vier Fachgruppen (Mo–Fr, 1.–8. Stunde). Flask und SQLite, ohne Login.

## Einrichten und starten (PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python run.py
```

Danach <http://127.0.0.1:5050> öffnen. Anderer Port: `PORT` in der `.env`, siehe unten.

Die Datenbank wird beim ersten Start angelegt. Erfundene Beispiel-KuK (nur bei leerer Datenbank):

```powershell
.venv\Scripts\python -m flask --app run.py seed-demo
```

## Schuljahre

Jedes Schuljahr steht für sich und hat eigene KuK, Wochenstunden, Pläne, Fächer und Versionen. Wer die
Schule verlässt, wird nur im neuen Schuljahr gelöscht, alte Pläne bleiben erhalten. Nur die Namen der
Fachgruppen gelten für alle Jahre. Neue Schuljahre entstehen unter „Einstellungen“ auf Grundlage des
geöffneten: nur mit den KuK oder als vollständige Kopie. Das Schuljahr steht in der Adresse
(`/2026/` = 2026/27), ohne Angabe öffnet sich das laufende. Stichtag ist der 1. August.

## Regeln

- Pro Feld sind mehrere KuK möglich, jeder Eintrag kann einen Text haben (Klasse, Fach, Raum).
- Eine Person kann pro Termin nur einmal eingesetzt sein. Fixe Stunden zählen mit.
- Ziehen setzt, verschiebt und entfernt ganze Doppelstunden (1/2, 3/4, 5/6, 7/8). Ist die andere
  Hälfte schon belegt, wird nur die eine Stunde gesetzt. Im Dialog lässt sich der Haken
  „ganze Doppelstunde“ entfernen, um nur eine Stunde zu ändern oder zu löschen.
- Stunden gelten jede Woche oder nur in Woche A bzw. B. A und B zählen halb, und eine Person kann
  zum selben Termin in Woche A und B verschieden eingesetzt sein. Ist nur eine der beiden Wochen
  frei, wählt das Ziehen sie automatisch.
- Das Fach (Lernfeld, Kommunikation, Englisch, WiPo) gilt für das ganze Feld und lässt sich auch in leeren
  Feldern setzen. Einzelne KuK können davon abweichen und ein eigenes Fach haben. Beim Verschieben nehmen
  sie es mit. Wird das Fach des Feldes neu gesetzt, gilt es wieder für alle darin.
- „Vakant“ (rot, bei Krankheit und Vertretung) lässt sich wie ein Fach für ein Feld oder eine Person setzen.
  Der Schalter in den Einstellungen gilt für alle Stunden einer Person samt fixen. Ihre Fächer bleiben
  gespeichert und sind nach dem Ausschalten wieder da. Der Schalter gehört nicht zu den Versionen.
- Die Reihenfolge in einem Feld ist frei, z.B. für einen Differenzierungsplan: eine Person auf eine andere im
  selben Feld ziehen, dann tauschen beide die Plätze. Das gilt nur für diese eine Stunde, nicht für die
  Doppelstunde, und auch in allen Exporten. Neu Dazugekommene stehen am Ende.
- Die Zahl an einem Eintrag im Plan sind die Stunden der Person in dieser Fachgruppe, links stehen die freien.
- Frei = Wochenstunden − fixe Stunden − verplante Stunden. Unter 0 ist erlaubt und wird rot.

## Mehrzügigkeit

Jede Fachgruppe ist in den Einstellungen ein- oder zweizügig, das gilt nur für das geöffnete Schuljahr.
Ein neues Schuljahr übernimmt die Zügigkeit der Vorlage.

- Zweizügig ist jedes Feld durch einen senkrechten Strich geteilt: links Zug a, rechts Zug b. In jedem Zug
  können mehrere KuK stehen. Das Fach des Feldes gilt für beide Züge.
- Beim Ziehen entscheidet die Hälfte, in der man loslässt, über den Zug.
- Eine Person auf eine andere im anderen Zug ziehen: Beide tauschen Zug und Platz für die ganze Doppelstunde,
  sofern sie auch in der anderen Stunde so im Feld stehen, sonst nur in dieser Stunde.
- Zurück auf einzügig: Alle rücken in eine Spalte (erst a, dann b), die Einteilung geht verloren. Der Stand
  davor bleibt als Version erhalten.
- In den Exporten hat jeder Tag zwei Spalten („Mo a“, „Mo b“). In CSV und in den Plänen der Personen steht der
  Zug hinter der Fachgruppe, z.B. „Fachgruppe 1 b“.

## Räume

Die Abteilungsräume stehen in den Einstellungen (durch Komma oder Zeilenumbruch getrennt). Sie gelten für das
geöffnete Schuljahr, ein neues Schuljahr übernimmt sie. In der Übersicht stehen sie links über den KuK.

- Einen Raum in ein Feld ziehen setzt ihn für die Doppelstunde, zweizügig in den Zug der Hälfte, in der man
  loslässt. Im Feld steht er gelb gestrichelt rechts oben.
- Einen Raum im Plan in ein anderes Feld ziehen verschiebt ihn, auf die Liste links zurückziehen entfernt ihn.
- Ein Raum steht zur selben Zeit nur in einem Feld. Beim Ziehen sind belegte Termine schraffiert, der Server
  lehnt sie ab. Ist nur die andere Stunde der Doppelstunde belegt, gilt der Raum nur für diese eine.
- Räume gehören zu den Versionen und werden beim Kopieren eines Schuljahres mit Plan mitgenommen. Aus der Liste
  gelöschte Abteilungsräume bleiben in den Feldern stehen.
- Zurück auf einzügig: Der Raum aus Zug b bleibt nur, wenn in a keiner steht.
- In den Exporten steht der Raum im Feld (PDF), in einer eigenen Zeile über den KuK (Excel), als Spalte
  „Raum“ (CSV) und in den Plänen der Personen hinter dem Fach.

## Präsenz

Präsenz ist Anwesenheit ohne Unterricht. Sie wird im Plan der einzelnen Person gesetzt: das Feld „Präsenz“
in eine freie Stunde ziehen (setzt die Doppelstunde), im Plan verschieben oder zum Entfernen zurückziehen.
Anklicken ändert Woche A/B, Text und Doppelstunde.

- Präsenz zählt nicht zu den Wochenstunden, belegt aber den Termin: Unterricht und Präsenz schließen sich aus.
- Sie gehört zu den Versionen und wird beim Kopieren eines Schuljahres mit Plan mitgenommen.
- „Vakant“ färbt Präsenz nicht rot.
- Unter Übersicht → Reiter „Präsenz“ stehen die Kürzel aller Anwesenden pro Stunde, auch als eigenes Blatt
  im PDF- und Excel-Export (Haken „Präsenz“). In den Exporten einer Person steht sie als „Präsenz“,
  in denen der Fachgruppen nicht.

## Export

- **PDF und Excel** auf der Übersicht: In einem Auswahlfenster werden die Blätter angehakt, also einzelne
  Fachgruppen und KuK, im PDF auch die Übersicht aller Fachgruppen auf einer Seite. In Excel ist jedes Blatt
  ein eigenes Tabellenblatt mit Stundenplan. Auf der Seite einer Person gibt es beides nur für sie.
- **CSV** ist eine Liste mit einer Zeile pro Stunde und Semikolon für deutsches Excel. Felder mit Fach oder
  Raum, aber ohne KuK, stehen mit leerem Namen darin.

Fixe Stunden stehen nur in den Blättern und Listen der jeweiligen Person.
Der Dateiname nennt die Version des Plans, z.B. `Stundenplan_2026-27_Uebersicht_Version_07.12-2.csv`.

## Versionen

Jede Änderung an verplanten und fixen Stunden und an den Fächern wird automatisch festgehalten. Nach 30 Minuten Pause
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

In der `.env` einen eigenen Port neben DEV (`PORT=5051`) und `BACKUP_DIR` eintragen, siehe unten. Dann starten:

```powershell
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

## Einstellungen in der .env

`.env.example` als `.env` kopieren und anpassen, danach VETTO neu starten:

```powershell
Copy-Item .env.example .env
notepad .env
```

| Name | Bedeutung |
|---|---|
| `PORT` | Port, Standard 5050 (für Prod z.B. 5051) |
| `BACKUP_DIR` | Ordner für Sicherungskopien, z.B. `\\nas\freigabe\VETTO`. Leer = keine Sicherung |
| `BACKUP_ANZAHL` | So viele Tagessicherungen bleiben erhalten, Standard 30 |

Die `.env` ist nicht im Repo. DEV und Prod dürfen nicht denselben `BACKUP_DIR` haben, sonst
überschreiben sie sich gegenseitig.

## Sicherungskopien

Mit `BACKUP_DIR` sichert VETTO beim Start, nach Änderungen spätestens alle 5 Minuten und beim Beenden
mit Strg + C. Pro Tag entsteht eine Datei `vetto_JJJJ-MM-TT.db`. Kopien, die vor einer Umstellung der
Datenbank entstehen (`*.bak`), kommen ebenfalls dorthin. Ist der Ordner nicht erreichbar, zeigt VETTO
auf jeder Seite einen Hinweis und versucht es weiter. Die Dateien enthalten personenbezogene Daten,
der Ordner sollte also nur für Berechtigte zugänglich sein.

Zurückspielen: VETTO beenden, die gewünschte Datei als `instance\stundenplan.db` kopieren, neu starten.

Es gibt keinen Login: Wer die App im Netz erreicht, kann alles sehen und ändern. `run.py`
lauscht deshalb nur auf dem eigenen Rechner.

## Tests

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

## Name ändern

`APP_NAME` und `APP_LANGNAME` in `app/__init__.py`.
