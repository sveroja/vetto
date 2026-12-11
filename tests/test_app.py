import io
import json
import sqlite3
from datetime import date, datetime

import openpyxl
import pytest

from flask.testing import FlaskClient
from sqlalchemy import inspect

from app import create_app as echte_app, models, versionen
from app.extensions import db
from app.models import Eintrag, Kuk


class Client(FlaskClient):
    """Setzt das Schuljahr vor jede Adresse, damit die Tests kurz bleiben."""

    jahr = "/2026"

    def open(self, *args, **kwargs):
        if args and isinstance(args[0], str) and not kwargs.pop("ohne_jahr", False):
            args = (self.jahr + args[0], *args[1:])
        return super().open(*args, **kwargs)


def create_app(**optionen):
    app = echte_app(**optionen)
    app.test_client_class = Client
    return app


@pytest.fixture(autouse=True)
def schuljahr_2026(monkeypatch):
    monkeypatch.setattr(models, "heutiges_schuljahr", lambda: 2026)


@pytest.fixture
def app(tmp_path):
    app = create_app(instance_dir=tmp_path, TESTING=True, WTF_CSRF_ENABLED=False)
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


def anlegen(client, kuerzel="AHO", stunden="2,5"):
    return client.post("/einstellungen/kuk", data={
        "vorname": "Anna", "nachname": "Ahorn", "kuerzel": kuerzel,
        "wochenstunden": stunden,
    })


def setzen(client, kuk=1, fg=1, tag=0, stunde=1):
    return client.post("/api/eintraege", json={
        "kuk_id": kuk, "fachgruppe_id": fg, "tag": tag, "stunde": stunde})


def rest(client):
    return client.get("/api/plan").json["kuk"][0]["rest"]


def test_uebersicht_hat_vier_plaene(client):
    html = client.get("/").text
    assert html.count('<table class="plan">') == 4
    assert html.count('class="zelle"') == 4 * 5 * 8


def termine(client):
    return sorted((e["fachgruppe_id"] or 0, e["tag"], e["stunde"])
                  for e in client.get("/api/plan").json["eintraege"])


def eintrag_id(client, stunde):
    return next(e["id"] for e in client.get("/api/plan").json["eintraege"]
                if e["stunde"] == stunde)


def test_ziehen_setzt_doppelstunde_und_zaehlt_herunter(client):
    anlegen(client)
    assert setzen(client, stunde=4).json["kuk"][0]["rest"] == 0.5
    assert termine(client) == [(1, 0, 3), (1, 0, 4)]
    assert setzen(client, stunde=7).status_code == 201
    assert rest(client) == -1.5


def test_nur_eine_stunde_wenn_andere_haelfte_belegt(client):
    anlegen(client)
    client.post("/kuk/1/fix", data={"tag": 0, "stunde": 1})
    assert setzen(client, stunde=2).status_code == 201
    assert termine(client) == [(0, 0, 1), (1, 0, 2)]


def test_keine_doppelbelegung(client):
    anlegen(client)
    setzen(client)
    assert setzen(client, fg=2).status_code == 409
    client.post("/kuk/1/fix", data={"tag": 1, "stunde": 1, "text": "Metall"})
    antwort = setzen(client, tag=1)
    assert antwort.status_code == 409 and "Metall" in antwort.json["fehler"]
    # Fixe Stunde auf verplanten Termin
    antwort = client.post("/kuk/1/fix", data={"tag": 0, "stunde": 1},
                          follow_redirects=True)
    assert "schon belegt" in antwort.text
    assert len(termine(client)) == 3


def test_mehrere_kuk_im_selben_feld(client):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    assert setzen(client, kuk=1).status_code == 201
    assert setzen(client, kuk=2).status_code == 201


def test_doppelstunde_verschieben(client):
    anlegen(client)
    setzen(client)
    eid = eintrag_id(client, 1)
    ziel = {"fachgruppe_id": 3, "tag": 4, "stunde": 8, "doppelstunde": True}
    client.patch(f"/api/eintraege/{eid}", json=ziel)
    assert termine(client) == [(3, 4, 7), (3, 4, 8)]
    # Gleicher Termin, andere Fachgruppe: kein Konflikt mit sich selbst
    assert client.patch(f"/api/eintraege/{eid}",
                        json={**ziel, "fachgruppe_id": 1}).status_code == 200
    # Ist eine Hälfte des Ziels belegt, bleibt alles, wo es war
    client.post("/kuk/1/fix", data={"tag": 2, "stunde": 4})
    assert client.patch(f"/api/eintraege/{eid}",
                        json={**ziel, "tag": 2, "stunde": 3}).status_code == 409
    assert termine(client) == [(0, 2, 4), (1, 4, 7), (1, 4, 8)]


def test_einzelne_stunde_loeschen_und_verschieben(client):
    anlegen(client)
    setzen(client, stunde=3)
    client.delete(f"/api/eintraege/{eintrag_id(client, 4)}?doppelstunde=0")
    assert termine(client) == [(1, 0, 3)]
    client.patch(f"/api/eintraege/{eintrag_id(client, 3)}", json={
        "fachgruppe_id": 1, "tag": 0, "stunde": 6, "doppelstunde": True})
    assert termine(client) == [(1, 0, 6)]


def test_doppelstunde_loeschen(client):
    anlegen(client)
    setzen(client)
    client.delete(f"/api/eintraege/{eintrag_id(client, 2)}?doppelstunde=1")
    assert termine(client) == []


def test_woche_a_b_zaehlt_halb(client):
    anlegen(client, stunden="10")
    setzen(client)
    url = f"/api/eintraege/{eintrag_id(client, 1)}"
    daten = {"text": "IT24a", "woche": "A", "doppelstunde": True}
    assert client.patch(url, json=daten).json["kuk"][0]["rest"] == 9
    seite = client.get("/kuk/1").text
    assert seite.count("<em>Woche A</em>") == 2 and "IT24a" in seite
    assert client.patch(url, json={"woche": "C"}).status_code == 400


def test_andere_fachgruppe_in_der_anderen_woche(client):
    anlegen(client, stunden="10")
    setzen(client)
    url = f"/api/eintraege/{eintrag_id(client, 1)}"
    client.patch(url, json={"woche": "A", "doppelstunde": True})
    # Ziehen auf den halb belegten Termin nimmt automatisch Woche B
    plan = setzen(client, fg=2).json
    assert sorted((e["fachgruppe_id"], e["stunde"], e["woche"]) for e in plan["eintraege"]) == [
        (1, 1, "A"), (1, 2, "A"), (2, 1, "B"), (2, 2, "B")]
    assert plan["kuk"][0]["rest"] == 8
    # Jetzt ist der Termin voll, und A lässt sich nicht auf jede Woche oder B stellen
    assert setzen(client, fg=3).status_code == 409
    for woche in ("", "B"):
        assert client.patch(url, json={"woche": woche, "doppelstunde": True}).status_code == 409
    assert client.get("/kuk/1").status_code == 200


def test_fixe_stunden_aendern_und_loeschen(client):
    anlegen(client)
    client.post("/kuk/1/fix", data={
        "tag": 0, "stunde": 1, "text": "Metall", "doppelstunde": "on"})
    client.post("/kuk/1/fix", data={
        "eintrag_id": eintrag_id(client, 1), "text": "Elektro", "woche": "B",
        "doppelstunde": "on"})
    eintraege = client.get("/api/plan").json["eintraege"]
    assert [(e["text"], e["woche"]) for e in eintraege] == [("Elektro", "B")] * 2
    # Über die Übersicht nicht löschbar
    assert client.delete(f"/api/eintraege/{eintraege[0]['id']}").status_code == 404
    client.post("/kuk/1/fix/loeschen", data={"eintrag_id": eintrag_id(client, 1)})
    assert termine(client) == [(0, 0, 2)]


def test_fixe_stunde_anderer_person_nicht_aenderbar(client):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    client.post("/kuk/1/fix", data={"tag": 0, "stunde": 1})
    client.post("/kuk/2/fix/loeschen", data={"eintrag_id": eintrag_id(client, 1)})
    assert termine(client) == [(0, 0, 1)]


@pytest.fixture
def uhr(monkeypatch):
    def stellen(*zeit):
        monkeypatch.setattr(versionen, "jetzt", lambda: datetime(2026, *zeit))
    stellen(12, 7, 10, 0)
    return stellen


def version(client):
    return client.get("/api/plan").json["stand"]["version"]


def test_versionen_nach_pause_und_tag(client, uhr):
    anlegen(client)
    assert version(client) == ""
    setzen(client)
    assert client.get("/api/plan").json["stand"] == {
        "version": "07.12-1", "zuletzt": "Mo, 07.12.2026 um 10:00 Uhr"}
    uhr(12, 7, 10, 20)
    setzen(client, tag=1)
    assert version(client) == "07.12-1"
    uhr(12, 7, 11, 0)
    # Ohne Änderung am Plan keine neue Version
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={"text": ""})
    assert version(client) == "07.12-1"
    setzen(client, tag=2)
    assert version(client) == "07.12-2"
    uhr(12, 8, 8, 0)
    setzen(client, tag=3)
    assert version(client) == "08.12-1"
    assert client.get("/versionen").text.count("ansehen</a>") == 2


def test_version_wiederherstellen(client, uhr):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    setzen(client, kuk=1)
    setzen(client, kuk=2, tag=1)
    uhr(12, 7, 12, 0)
    client.post("/einstellungen/kuk/2/loeschen")
    setzen(client, kuk=1, tag=4)
    assert version(client) == "07.12-2"
    assert "2 Stunden inzwischen gelöschter KuK fehlen" in client.get("/versionen/1").text
    client.post("/versionen/1/wiederherstellen")
    assert termine(client) == [(1, 0, 1), (1, 0, 2)]
    assert version(client) == "07.12-3"
    # Auch das Wiederherstellen lässt sich rückgängig machen
    client.post("/versionen/2/wiederherstellen")
    assert termine(client) == [(1, 0, 1), (1, 0, 2), (1, 4, 1), (1, 4, 2)]


@pytest.mark.parametrize("mit_spalte", [False, True])
def test_alte_datenbank_wird_umgestellt(tmp_path, mit_spalte):
    extra = ", zweiwoechentlich BOOLEAN DEFAULT 0 NOT NULL" if mit_spalte else ""
    con = sqlite3.connect(tmp_path / "stundenplan.db")
    con.executescript(f"""
        CREATE TABLE fachgruppe (id INTEGER NOT NULL PRIMARY KEY, name VARCHAR(60) NOT NULL);
        CREATE TABLE kuk (id INTEGER PRIMARY KEY AUTOINCREMENT, vorname VARCHAR(60) NOT NULL,
            nachname VARCHAR(60) NOT NULL, kuerzel VARCHAR(6) NOT NULL UNIQUE, wochenstunden FLOAT NOT NULL);
        CREATE TABLE eintrag (id INTEGER NOT NULL PRIMARY KEY, kuk_id INTEGER NOT NULL REFERENCES kuk (id),
            fachgruppe_id INTEGER REFERENCES fachgruppe (id), tag INTEGER NOT NULL, stunde INTEGER NOT NULL,
            text VARCHAR(60) NOT NULL{extra},
            CONSTRAINT uq_kuk_termin UNIQUE (kuk_id, tag, stunde));
        INSERT INTO fachgruppe VALUES (1, 'IT'), (2, 'b'), (3, 'c'), (4, 'd');
        INSERT INTO kuk VALUES (1, 'Anna', 'Ahorn', 'AHO', 10);
        INSERT INTO eintrag (id, kuk_id, fachgruppe_id, tag, stunde, text)
            VALUES (5, 1, 1, 0, 1, 'x'), (6, 1, NULL, 0, 2, '');
    """)
    if mit_spalte:
        con.execute("UPDATE eintrag SET zweiwoechentlich = 1 WHERE id = 5")
    con.commit()
    con.close()
    for _ in range(2):  # zweiter Start ändert nichts mehr
        app = create_app(instance_dir=tmp_path, WTF_CSRF_ENABLED=False)
        c = app.test_client()
        plan = c.get("/api/plan").json
        assert [(e["id"], e["text"], e["woche"]) for e in plan["eintraege"]] == [
            (5, "x", "A" if mit_spalte else ""), (6, "", "")]
        assert plan["stand"]["version"].endswith("-1")
        with app.app_context():
            db.engine.dispose()
    assert (tmp_path / "stundenplan.db.vor-woche-ab.bak").exists()
    # Die erste Änderung überschreibt den gesicherten Ausgangsstand nicht
    setzen(c, tag=3)
    assert version(c).endswith("-2")
    with app.app_context():
        db.engine.dispose()


@pytest.mark.parametrize("stunden", ["", "abc", "nan", "-1", "41"])
def test_ungueltige_wochenstunden(client, stunden):
    assert anlegen(client, stunden=stunden).status_code == 400
    assert client.get("/api/plan").json["kuk"] == []


def test_kuerzel_eindeutig(client):
    anlegen(client)
    assert anlegen(client, kuerzel="aho").status_code == 400


@pytest.mark.parametrize("tag,stunde", [(5, 1), (-1, 1), (0, 0), (0, 9), (None, 1)])
def test_ungueltiger_termin(client, tag, stunde):
    anlegen(client)
    assert setzen(client, tag=tag, stunde=stunde).status_code == 400


def test_kuk_bearbeiten_und_loeschen(client, app):
    anlegen(client)
    setzen(client)
    assert client.get("/einstellungen/kuk/1").status_code == 200
    client.post("/einstellungen/kuk/1", data={
        "vorname": "Anna", "nachname": "Neu", "kuerzel": "NEU", "wochenstunden": "20"})
    assert client.get("/api/plan").json["kuk"][0]["rest"] == 18
    client.post("/einstellungen/kuk/1/loeschen")
    with app.app_context():
        assert db.session.query(Kuk).count() == db.session.query(Eintrag).count() == 0
    # IDs werden nicht wiederverwendet
    anlegen(client)
    assert client.get("/kuk/1").status_code == 404
    assert client.get("/kuk/2").status_code == 200


def test_fachgruppen_umbenennen(client):
    client.post("/einstellungen/fachgruppen",
                data={f"name_{i}": f"Gruppe {i}" for i in range(1, 5)})
    assert "Gruppe 4" in client.get("/").text


def test_csrf_schutz(tmp_path):
    app = create_app(instance_dir=tmp_path)
    assert anlegen(app.test_client()).status_code == 400
    with app.app_context():
        db.engine.dispose()


def faecher(client):
    return {(f["fachgruppe_id"], f["tag"], f["stunde"]): f["fach"]
            for f in client.get("/api/plan").json["felder"]}


def feld_setzen(client, fach, stunde=1, **extra):
    return client.put("/api/felder", json={
        "fachgruppe_id": 1, "tag": 0, "stunde": stunde, "fach": fach, **extra})


def test_fach_gehoert_zum_feld(client):
    # Auch ohne KuK setzbar
    assert feld_setzen(client, "LF", stunde=2, doppelstunde=True).status_code == 200
    assert faecher(client) == {(1, 0, 1): "LF", (1, 0, 2): "LF"}
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    setzen(client, kuk=1)
    setzen(client, kuk=2)
    for kuk in (1, 2):
        assert client.get(f"/kuk/{kuk}").text.count('class="block fach-LF"') == 2
    # Beim Verschieben einer Person bleibt das Fach im Feld
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={
        "fachgruppe_id": 2, "tag": 1, "stunde": 1, "doppelstunde": True})
    assert faecher(client) == {(1, 0, 1): "LF", (1, 0, 2): "LF"}
    assert client.get("/kuk/1").text.count('class="block fach-ohne"') == 2
    feld_setzen(client, "", stunde=2)
    assert faecher(client) == {(1, 0, 1): "LF"}
    assert feld_setzen(client, "Sport").status_code == 400


def test_eigenes_fach_einer_person(client):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    setzen(client, kuk=1)
    setzen(client, kuk=2)
    setzen(client, kuk=2, fg=2, tag=3)
    feld_setzen(client, "LF", doppelstunde=True)
    url = f"/api/eintraege/{eintrag_id(client, 1)}"
    client.patch(url, json={"fach": "WIPO", "doppelstunde": True})

    def bloecke(kuk, fach):
        return client.get(f"/kuk/{kuk}").text.count(f'class="block fach-{fach}"')

    # Nur diese Person, das Feld und die andere Person bleiben bei Lernfeld
    assert (bloecke(1, "WIPO"), bloecke(2, "LF")) == (2, 2)
    assert set(faecher(client).values()) == {"LF"}
    zeilen = client.get("/export/uebersicht.csv").data.decode("utf-8-sig").splitlines()
    assert [z.split(";")[7] for z in zeilen[1:3]] == ["WiPo", "Lernfeld"]
    assert client.get("/export/auswahl.pdf?uebersicht=1&fg=1&fg=2&fg=3&fg=4").status_code == 200
    # Das eigene Fach zieht mit um
    client.patch(url, json={"fachgruppe_id": 1, "tag": 4, "stunde": 1, "doppelstunde": True})
    assert bloecke(1, "WIPO") == 2
    client.patch(url, json={"fachgruppe_id": 1, "tag": 0, "stunde": 1, "doppelstunde": True})
    # Feld gesetzt: gilt für alle darin, aber nur in diesem Feld
    feld_setzen(client, "EN")
    assert (bloecke(1, "EN"), bloecke(1, "WIPO"), bloecke(2, "EN"), bloecke(2, "LF")) == (1, 1, 1, 1)
    # Eigenes Fach zurücknehmen
    client.patch(f"/api/eintraege/{eintrag_id(client, 2)}", json={"fach": ""})
    assert bloecke(1, "LF") == 1
    assert client.patch(url, json={"fach": "Sport"}).status_code == 400


def test_version_enthaelt_faecher(client, uhr):
    feld_setzen(client, "EN")
    assert version(client) == "07.12-1"
    uhr(12, 7, 12, 0)
    feld_setzen(client, "EN")  # unverändert
    assert version(client) == "07.12-1"
    feld_setzen(client, "KOM")
    assert version(client) == "07.12-2"
    assert client.get("/versionen/1").status_code == 200
    client.post("/versionen/1/wiederherstellen")
    assert faecher(client) == {(1, 0, 1): "EN"}


def test_stundenverteilung(client):
    assert client.get("/stunden").status_code == 200
    anlegen(client, stunden="10")
    setzen(client, fg=1)
    setzen(client, fg=3, tag=1)
    plan = setzen(client, fg=3, tag=2).json
    eid = next(e["id"] for e in plan["eintraege"] if e["tag"] == 2)
    client.patch(f"/api/eintraege/{eid}", json={"woche": "A"})
    client.post("/kuk/1/fix", data={"tag": 4, "stunde": 1})
    html = client.get("/stunden").text
    fuss = html[html.index("<tfoot>"):]
    werte = [t.split("</td>")[0] for t in fuss.split('<td class="text-end">')[1:]]
    assert werte == ["2", "0", "3,5", "0", "1", "6,5", "10", "3,5"]


def alte_datenbank(pfad, stand):
    """Die drei Schemata, die vor den Schuljahren veröffentlicht waren."""
    fach = ", fach VARCHAR(4) DEFAULT '' NOT NULL" if stand == "fach am eintrag" else ""
    felder = ", felder JSON NOT NULL" if stand == "fach am feld" else ""
    con = sqlite3.connect(pfad)
    con.executescript(f"""
        CREATE TABLE fachgruppe (id INTEGER NOT NULL PRIMARY KEY, name VARCHAR(60) NOT NULL);
        CREATE TABLE kuk (id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, vorname VARCHAR(60) NOT NULL,
            nachname VARCHAR(60) NOT NULL, kuerzel VARCHAR(6) NOT NULL, wochenstunden FLOAT NOT NULL,
            UNIQUE (kuerzel));
        CREATE TABLE eintrag (id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, kuk_id INTEGER NOT NULL,
            fachgruppe_id INTEGER, tag INTEGER NOT NULL, stunde INTEGER NOT NULL,
            woche VARCHAR(1) NOT NULL, text VARCHAR(60) NOT NULL{fach},
            CONSTRAINT uq_kuk_termin_woche UNIQUE (kuk_id, tag, stunde, woche),
            FOREIGN KEY(kuk_id) REFERENCES kuk (id), FOREIGN KEY(fachgruppe_id) REFERENCES fachgruppe (id));
        CREATE TABLE version (id INTEGER NOT NULL PRIMARY KEY, beginn DATETIME NOT NULL,
            zuletzt DATETIME NOT NULL, nummer INTEGER NOT NULL, offen BOOLEAN NOT NULL,
            notiz VARCHAR(100) NOT NULL, eintraege JSON NOT NULL{felder});
        INSERT INTO fachgruppe VALUES (1, 'IT'), (2, 'b'), (3, 'c'), (4, 'd');
        INSERT INTO kuk VALUES (1, 'V', 'A', 'A', 10), (2, 'V', 'B', 'B', 10), (3, 'V', 'C', 'C', 10),
            (9, 'V', 'weg', 'X', 10);
        DELETE FROM kuk WHERE id = 9;
        INSERT INTO eintrag (kuk_id, fachgruppe_id, tag, stunde, woche, text)
            VALUES (1, 1, 0, 1, '', 'x'), (2, 1, 0, 1, '', ''), (3, 1, 0, 1, '', ''), (3, NULL, 1, 1, 'A', '');
    """)
    if fach:
        con.execute("UPDATE eintrag SET fach = CASE kuk_id WHEN 1 THEN 'EN' ELSE 'LF' END "
                    "WHERE fachgruppe_id = 1")
    if felder:
        con.executescript("""
            CREATE TABLE feld (fachgruppe_id INTEGER NOT NULL, tag INTEGER NOT NULL,
                stunde INTEGER NOT NULL, fach VARCHAR(4) NOT NULL,
                PRIMARY KEY (fachgruppe_id, tag, stunde),
                FOREIGN KEY(fachgruppe_id) REFERENCES fachgruppe (id));
            INSERT INTO feld VALUES (1, 0, 1, 'LF');
        """)
    con.row_factory = sqlite3.Row
    zeilen = [dict(z) for z in con.execute("SELECT * FROM eintrag ORDER BY kuk_id, tag, stunde")]
    for z in zeilen:
        del z["id"]
    werte = ["2026-12-07 10:00:00.000000"] * 2 + [1, 1, "", json.dumps(zeilen)]
    if felder:
        werte.append(json.dumps([{"fachgruppe_id": 1, "tag": 0, "stunde": 1, "fach": "LF"}]))
    con.execute(f"INSERT INTO version VALUES (1, {', '.join('?' * len(werte))})", werte)
    con.commit()
    con.close()


def schema(app):
    with app.app_context():
        pruefer = inspect(db.engine)
        ergebnis = {
            t: (sorted((c["name"], str(c["type"]), c["nullable"]) for c in pruefer.get_columns(t)),
                pruefer.get_pk_constraint(t)["constrained_columns"],
                sorted(u["column_names"] for u in pruefer.get_unique_constraints(t)))
            for t in pruefer.get_table_names()
        }
        db.engine.dispose()
    return ergebnis


@pytest.mark.parametrize("stand", ["ohne fach", "fach am eintrag", "fach am feld"])
def test_veroeffentlichte_datenbanken_werden_umgestellt(tmp_path, stand):
    alt = tmp_path / "alt"
    alt.mkdir()
    alte_datenbank(alt / "stundenplan.db", stand)
    erwartet = {(1, 0, 1): "LF"} if stand == "fach am feld" else {}
    eigene = ["EN", "LF", "LF", ""] if stand == "fach am eintrag" else [""] * 4
    for _ in range(2):  # zweiter Start ändert nichts mehr
        app = create_app(instance_dir=alt, WTF_CSRF_ENABLED=False)
        c = app.test_client()
        plan = c.get("/api/plan").json
        assert [(k["id"], k["kuerzel"], k["rest"]) for k in plan["kuk"]] == [
            (1, "A", 9), (2, "B", 9), (3, "C", 8.5)]
        assert faecher(c) == erwartet
        assert [e["fach"] for e in plan["eintraege"]] == eigene
        assert plan["stand"]["version"] == "07.12-1"
        with app.app_context():
            v = versionen.aktuelle_version(2026)
            assert versionen.inhalt(v) == versionen._schnappschuss(2026)
    assert schema(app) == schema(create_app(instance_dir=tmp_path / "neu"))
    assert (alt / "stundenplan.db.vor-schuljahr.bak").exists()
    # IDs gelöschter KuK werden auch nach der Umstellung nicht wiederverwendet
    anlegen(c, kuerzel="NEU")
    assert max(k["id"] for k in c.get("/api/plan").json["kuk"]) == 10
    with app.app_context():
        db.engine.dispose()


def test_export_dateiname_ohne_version(client):
    kopf = client.get("/export/uebersicht.csv").headers["Content-Disposition"]
    assert '"Stundenplan_2026-27_Uebersicht_ohne_Version.csv"' in kopf


def test_export_csv(client):
    anlegen(client)
    setzen(client)
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={
        "text": "=1+1;ü", "fach": "EN", "woche": "B"})
    feld_setzen(client, "LF", stunde=5)
    client.post("/kuk/1/fix", data={"tag": 4, "stunde": 1, "text": "Metall"})
    version = client.get("/api/plan").json["stand"]["version"]
    assert version
    antwort = client.get("/export/uebersicht.csv")
    assert f'"Stundenplan_2026-27_Uebersicht_Version_{version}.csv"' in antwort.headers["Content-Disposition"]
    assert antwort.data.startswith(b"\xef\xbb\xbf")
    zeilen = antwort.data.decode("utf-8-sig").splitlines()
    assert zeilen[1:] == [
        'Fachgruppe 1;Mo;1;Woche B;AHO;Ahorn;Anna;Englisch;;"\'=1+1;ü"',
        "Fachgruppe 1;Mo;2;jede Woche;AHO;Ahorn;Anna;;;",
        "Fachgruppe 1;Mo;5;;;;;Lernfeld;;",
    ]
    person = client.get("/export/kuk/1.csv").data.decode("utf-8-sig").splitlines()
    assert len(person) == 4 and person[3] == "fix;Fr;1;jede Woche;AHO;Ahorn;Anna;;;Metall"


def test_export_pdf(client):
    # Leer, mit Sonderzeichen und mit sehr vollen Feldern
    assert client.get("/export/auswahl.pdf?uebersicht=1&fg=1&fg=2&fg=3&fg=4").data.startswith(b"%PDF")
    for nr in range(1, 16):
        anlegen(client, kuerzel=f"<K{nr}>")
        eid = next(e["id"] for e in setzen(client, kuk=nr).json["eintraege"]
                   if e["kuk_id"] == nr)
        client.patch(f"/api/eintraege/{eid}", json={
            "text": "<b>& " + "x" * 50, "fach": "LF", "doppelstunde": True})
    for url in ("/export/auswahl.pdf?uebersicht=1&fg=1&fg=2&fg=3&fg=4", "/export/auswahl.pdf?kuk=1"):
        antwort = client.get(url)
        assert antwort.status_code == 200 and antwort.data.startswith(b"%PDF")
    assert client.get("/export/kuk/99.csv").status_code == 404
    assert client.get("/export/auswahl.exe?fg=1").status_code == 404


@pytest.fixture
def mit_sicherung(tmp_path):
    ordner = tmp_path / "nas"
    ordner.mkdir()
    app = create_app(instance_dir=tmp_path / "instance", WTF_CSRF_ENABLED=False,
                     BACKUP_DIR=str(ordner), BACKUP_ANZAHL=2)
    yield app.test_client(), app.extensions["sicherung"], ordner
    with app.app_context():
        db.engine.dispose()


def dateien(ordner):
    return sorted(d.name for d in ordner.iterdir())


def test_sicherung(mit_sicherung, monkeypatch):
    client, sicherung, ordner = mit_sicherung

    def tag(nr):
        monkeypatch.setattr("app.sicherung.jetzt", lambda: datetime(2026, 12, nr, 10, 0))

    tag(7)
    sicherung.sichern()
    assert dateien(ordner) == []  # leere Datenbank wird nicht gesichert
    anlegen(client)
    (ordner / "fremd.db").write_text("x")
    for nr in (7, 8, 9):
        tag(nr)
        setzen(client, tag=nr - 7)
        sicherung.sichern()
    assert dateien(ordner) == ["fremd.db", "vetto_2026-12-08.db", "vetto_2026-12-09.db"]
    con = sqlite3.connect(ordner / "vetto_2026-12-09.db")
    assert con.execute("SELECT count(*) FROM eintrag").fetchone() == (6,)
    con.close()
    # Ohne Änderung keine neue Datei
    tag(10)
    sicherung.sichern()
    assert len(dateien(ordner)) == 3
    assert not list(sicherung.instance_dir.glob("*.tmp"))


def test_sicherung_meldet_fehler_und_erholt_sich(mit_sicherung):
    client, sicherung, ordner = mit_sicherung
    anlegen(client)
    weg = ordner.rename(ordner.with_name("weg"))
    client.post("/einstellungen/sichern")
    assert "Die Sicherungskopie klappt gerade nicht" in client.get("/").text
    assert not ordner.exists()
    weg.rename(ordner)
    client.post("/einstellungen/sichern")
    assert "klappt gerade nicht" not in client.get("/").text
    assert len(dateien(ordner)) == 1


def test_sicherung_nimmt_umstellungskopien_mit(mit_sicherung):
    _, sicherung, ordner = mit_sicherung
    (sicherung.instance_dir / "stundenplan.db.vor-woche-ab.bak").write_text("alt")
    sicherung.sichern()
    assert dateien(ordner) == ["stundenplan.db.vor-woche-ab.bak"]


def test_ohne_sicherungsordner(client):
    assert "Nicht eingerichtet" in client.get("/einstellungen").text
    assert client.post("/einstellungen/sichern").status_code == 302


def neues_jahr(client, jahr=2027, umfang="kuk"):
    return client.post("/einstellungen/schuljahr", data={"neu": jahr, "umfang": umfang})


@pytest.fixture
def client27(app):
    client = app.test_client()
    client.jahr = "/2027"
    return client


def plan_inhalt(client):
    plan = client.get("/api/plan").json
    kuerzel = {k["id"]: k["kuerzel"] for k in plan["kuk"]}
    return sorted((kuerzel[e["kuk_id"]], e["fachgruppe_id"] or 0, e["tag"], e["stunde"],
                   e["woche"], e["text"], e["fach"]) for e in plan["eintraege"])


def test_adressen_ohne_schuljahr(client):
    anlegen(client)
    assert client.get("/", ohne_jahr=True).location == "/2026/"
    assert client.get("/kuk/1", ohne_jahr=True).location == "/2026/kuk/1"
    assert client.get("/2031/", ohne_jahr=True).status_code == 404


def test_neues_schuljahr_nur_kuk(client, client27):
    anlegen(client)
    setzen(client)
    feld_setzen(client, "LF")
    assert neues_jahr(client).location == "/2027/"
    plan = client27.get("/api/plan").json
    assert [(k["kuerzel"], k["rest"]) for k in plan["kuk"]] == [("AHO", 2.5)]
    assert plan["eintraege"] == plan["felder"] == [] and plan["stand"]["version"] == ""
    # Ohne Angabe öffnet sich weiter das laufende Schuljahr
    assert client.get("/", ohne_jahr=True).location == "/2026/"
    neues_jahr(client)  # gibt es schon
    assert len(client27.get("/api/plan").json["kuk"]) == 1


def test_neues_schuljahr_als_kopie(client, client27):
    anlegen(client)
    setzen(client)
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={
        "text": "IT25", "woche": "B", "fach": "EN", "doppelstunde": True})
    client.post("/kuk/1/fix", data={"tag": 4, "stunde": 1, "text": "Metall"})
    vorher = plan_inhalt(client)
    neues_jahr(client, umfang="alles")
    assert plan_inhalt(client27) == vorher and faecher(client27) == faecher(client)
    assert "Kopie von 2026/27" in client27.get("/versionen").text


def test_schuljahre_sind_unabhaengig(client, client27, uhr):
    anlegen(client)
    setzen(client)
    feld_setzen(client, "LF")
    neues_jahr(client, umfang="alles")
    vorher = client.get("/api/plan").json
    uhr(12, 7, 12, 0)
    # Deputat ändern, planen, Fach ändern, Version zurückholen, Person löschen
    client27.post("/einstellungen/kuk/2", data={
        "vorname": "Anna", "nachname": "Neu", "kuerzel": "AHO", "wochenstunden": "20"})
    setzen(client27, kuk=2, tag=3)
    feld_setzen(client27, "WIPO")
    client27.post("/versionen/2/wiederherstellen")
    assert faecher(client27) == {(1, 0, 1): "LF"} and len(termine(client27)) == 2
    client27.post("/einstellungen/kuk/2/loeschen")
    assert client27.get("/api/plan").json["kuk"] == []
    assert client.get("/api/plan").json == vorher


def test_kein_zugriff_ueber_das_falsche_schuljahr(client, client27):
    anlegen(client)
    setzen(client)
    neues_jahr(client)
    eid = eintrag_id(client, 1)
    assert setzen(client27, kuk=1, tag=2).status_code == 404
    assert client27.patch(f"/api/eintraege/{eid}", json={"text": "x"}).status_code == 404
    assert client27.delete(f"/api/eintraege/{eid}").status_code == 404
    for url in ("/kuk/1", "/einstellungen/kuk/1", "/versionen/1", "/export/kuk/1.csv"):
        assert client.get(url).status_code == 200
        assert client27.get(url).status_code == 404
    assert client27.post("/versionen/1/wiederherstellen").status_code == 404
    assert client27.post("/einstellungen/kuk/1/loeschen").status_code == 404
    assert len(termine(client)) == 2


def test_schuljahr_loeschen(client, client27, app):
    anlegen(client)
    setzen(client)
    vorher = client.get("/api/plan").json
    client.post("/einstellungen/schuljahr/loeschen", data={"bestaetigung": "2026/27"})
    assert client.get("/").status_code == 200  # das einzige bleibt
    neues_jahr(client, umfang="alles")
    client27.post("/einstellungen/schuljahr/loeschen", data={"bestaetigung": "ja"})
    assert client27.get("/").status_code == 200
    client27.post("/einstellungen/schuljahr/loeschen", data={"bestaetigung": "2027/28"})
    assert client27.get("/").status_code == 404
    assert client.get("/api/plan").json == vorher
    with app.app_context():
        assert db.session.query(Kuk).count() == 1 and db.session.query(Eintrag).count() == 2


def test_schuljahr_beginnt_im_august(monkeypatch):
    monkeypatch.undo()
    for tag, jahr in ((date(2027, 7, 31), 2026), (date(2027, 8, 1), 2027)):
        monkeypatch.setattr(models, "date", type("D", (), {"today": staticmethod(lambda t=tag: t)}))
        assert models.heutiges_schuljahr() == jahr
    assert models.jahr_name(2099) == "2099/00"


def test_datenbank_mit_schuljahr_ohne_eigenes_fach(tmp_path):
    """Letzter veröffentlichter Stand: Fach nur am Feld."""
    optionen = {"instance_dir": tmp_path, "WTF_CSRF_ENABLED": False}
    app = create_app(**optionen)
    c = app.test_client()
    anlegen(c)
    setzen(c)
    feld_setzen(c, "LF")
    with app.app_context():
        v = versionen.aktuelle_version(2026)
        v.eintraege = [{k: w for k, w in e.items() if k != "fach"} for e in v.eintraege]
        db.session.commit()
        db.session.execute(db.text("ALTER TABLE eintrag DROP COLUMN fach"))
        db.session.commit()
        db.engine.dispose()
    for _ in range(2):
        app = create_app(**optionen)
        c = app.test_client()
        assert faecher(c) == {(1, 0, 1): "LF"} and len(termine(c)) == 2
        with app.app_context():
            assert versionen.inhalt(versionen.aktuelle_version(2026)) == versionen._schnappschuss(2026)
            db.engine.dispose()
    c.post("/versionen/1/wiederherstellen")
    assert faecher(c) == {(1, 0, 1): "LF"} and len(termine(c)) == 2
    with app.app_context():
        db.engine.dispose()


def seitenzahl(antwort):
    assert antwort.status_code == 200, antwort.location
    return antwort.data.count(b"/Type /Page\n")


def test_pdf_auswahl(client, client27):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    setzen(client)
    assert seitenzahl(client.get("/export/auswahl.pdf?uebersicht=1&fg=2&kuk=1&kuk=2")) == 4
    antwort = client.get("/export/auswahl.pdf?kuk=2")
    assert seitenzahl(antwort) == 1
    version = client.get("/api/plan").json["stand"]["version"]
    for endung in ("pdf", "xlsx"):
        kopf = client.get(f"/export/auswahl.{endung}?kuk=2").headers["Content-Disposition"]
        assert f'"Stundenplan_2026-27_BIR_Version_{version}.{endung}"' in kopf
    # Nichts oder nur Unbekanntes gewählt
    for frage in ("", "?kuk=99&fg=x"):
        antwort = client.get(f"/export/auswahl.pdf{frage}", follow_redirects=False)
        assert antwort.status_code == 302 and antwort.location == "/2026/"
    neues_jahr(client)
    assert client27.get("/export/auswahl.pdf?kuk=1").status_code == 302


def excel(client, frage):
    antwort = client.get(f"/export/auswahl.xlsx?{frage}")
    assert antwort.status_code == 200
    return openpyxl.load_workbook(io.BytesIO(antwort.data))


def test_excel_blaetter_und_inhalt(client):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    setzen(client, kuk=1)
    setzen(client, kuk=2)
    feld_setzen(client, "LF", doppelstunde=True)
    feld_setzen(client, "EN", stunde=5)  # noch ohne KuK
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={
        "text": "=1+1", "woche": "A", "fach": "WIPO"})
    client.post("/kuk/1/fix", data={"tag": 4, "stunde": 8, "text": "Metall"})
    wb = excel(client, "uebersicht=1&fg=1&fg=2&kuk=1&kuk=2")
    assert wb.sheetnames == ["Fachgruppe 1", "Fachgruppe 2", "AHO Ahorn", "BIR Ahorn"]

    ws = wb["Fachgruppe 1"]
    assert [z.value for z in ws[5]] == ["Std.", "Mo", "Di", "Mi", "Do", "Fr"]
    # Stunde 1 und 2 haben je zwei Personen und damit zwei Zeilen
    assert [ws.cell(z, 1).value for z in range(6, 16)] == [1, None, 2, None, 3, 4, 5, 6, 7, 8]
    assert [ws.cell(z, 2).value for z in range(6, 10)] == ["AHO (A) =1+1", "BIR", "AHO", "BIR"]
    farbe = [ws.cell(z, 2).fill.fgColor.rgb[2:] for z in (6, 7, 12)]
    assert farbe == ["1C3F94", "237A3B", "B5E0FB"]  # eigenes Fach, Fach des Feldes, leeres Feld

    ws = wb["AHO Ahorn"]
    assert ws["B6"].value == "Fachgruppe 1, Woche A\nWiPo · =1+1"
    assert ws["F13"].value == "fix\nMetall"


def test_excel_blattnamen_und_formeln(client):
    namen = ["=1+1", "A/B: [x]?*", "a/b: [X]?*", "Sehr langer Name einer Fachgruppe im Haus"]
    client.post("/einstellungen/fachgruppen",
                data={f"name_{nr}": name for nr, name in enumerate(namen, start=1)})
    wb = excel(client, "fg=1&fg=2&fg=3&fg=4")
    assert wb.sheetnames == ["=1+1", "A-B- -x---", "a-b- -X--- (2)", "Sehr langer Name einer Fachgrup"]
    assert (wb["=1+1"]["A1"].value, wb["=1+1"]["A1"].data_type) == ("=1+1", "s")


def vakant(client, an=True, kuk=1):
    return client.post(f"/einstellungen/kuk/{kuk}/vakant", data={"vakant": "on"} if an else {})


def test_vakant_fuer_einzelne_stunde_und_feld(client):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    setzen(client, kuk=1)
    setzen(client, kuk=2)
    feld_setzen(client, "LF", doppelstunde=True)
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={"fach": "VAK"})
    zeilen = client.get("/export/uebersicht.csv").data.decode("utf-8-sig").splitlines()
    assert [z.split(";")[7] for z in zeilen[1:]] == ["Vakant (Lernfeld)"] + ["Lernfeld"] * 3
    feld_setzen(client, "VAK")
    assert client.get("/kuk/2").text.count('class="block fach-VAK"') == 1


def test_vakant_fuer_ganze_person(client, client27):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    setzen(client, kuk=1)
    setzen(client, kuk=2)
    feld_setzen(client, "LF", doppelstunde=True)
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={"fach": "WIPO"})
    client.post("/kuk/1/fix", data={"tag": 4, "stunde": 8, "text": "Metall"})
    vorher = client.get("/api/plan").json

    assert vakant(client).location == "/2026/einstellungen#kuk-1"
    plan = client.get("/api/plan").json
    assert [k["vakant"] for k in plan["kuk"]] == [True, False]
    assert plan["eintraege"] == vorher["eintraege"]  # Fächer bleiben erhalten
    html = client.get("/kuk/1").text
    assert html.count('class="block fach-VAK"') == 3  # auch die fixe Stunde
    assert "Vakant (WiPo)" in html and "Vakant (Lernfeld)" in html and "Vakant · Metall" in html
    assert 'class="block fach-VAK"' not in client.get("/kuk/2").text
    wb = excel(client, "fg=1&kuk=1")
    farben = [wb["Fachgruppe 1"].cell(z, 2).fill.fgColor.rgb[2:] for z in (6, 7)]
    assert farben == ["D6202A", "237A3B"]
    assert wb["AHO Ahorn"]["F13"].value == "fix\nVakant · Metall"
    assert client.get("/export/auswahl.pdf?uebersicht=1&fg=1&kuk=1").status_code == 200
    # Name ändern lässt den Schalter in Ruhe
    client.post("/einstellungen/kuk/1", data={
        "vorname": "Anna", "nachname": "Ahorn", "kuerzel": "AHO", "wochenstunden": "9"})
    assert client.get("/api/plan").json["kuk"][0]["vakant"] is True

    neues_jahr(client)
    assert client27.get("/api/plan").json["kuk"][0]["vakant"] is False
    assert vakant(client27).status_code == 404  # Person aus dem anderen Schuljahr
    vakant(client, an=False)
    assert 'fach-VAK' not in client.get("/kuk/1").text


def test_datenbank_ohne_vakant(tmp_path):
    """Letzter veröffentlichter Stand."""
    optionen = {"instance_dir": tmp_path, "WTF_CSRF_ENABLED": False}
    app = create_app(**optionen)
    anlegen(app.test_client())
    with app.app_context():
        db.session.execute(db.text("ALTER TABLE kuk DROP COLUMN vakant"))
        db.session.commit()
        db.engine.dispose()
    app = create_app(**optionen)
    c = app.test_client()
    assert [k["vakant"] for k in c.get("/api/plan").json["kuk"]] == [False]
    vakant(c)
    assert [k["vakant"] for k in c.get("/api/plan").json["kuk"]] == [True]
    with app.app_context():
        db.engine.dispose()


def reihe(client, stunde=1, pfad="/export/uebersicht.csv"):
    zeilen = client.get(pfad).data.decode("utf-8-sig").splitlines()[1:]
    return [z.split(";")[4] for z in zeilen if z.startswith(f"Fachgruppe 1;Mo;{stunde};")]


def test_reihenfolge_im_feld(client, client27, uhr):
    for kuerzel in ("AHO", "BIR", "CED"):
        anlegen(client, kuerzel=kuerzel)
    for kuk in (3, 1, 2):
        setzen(client, kuk=kuk)
    assert reihe(client) == ["CED", "AHO", "BIR"]  # wie gesetzt

    def eid(kuk, stunde=1):
        return next(e["id"] for e in client.get("/api/plan").json["eintraege"]
                    if (e["kuk_id"], e["stunde"]) == (kuk, stunde))

    def tauschen(a, b):
        return client.post(f"/api/eintraege/{a}/tauschen", json={"mit": b}).status_code

    uhr(12, 7, 14, 0)
    assert tauschen(eid(3), eid(2)) == 200
    assert reihe(client) == ["BIR", "AHO", "CED"]
    assert reihe(client, stunde=2) == ["CED", "AHO", "BIR"]  # nur die eine Stunde
    ws = excel(client, "fg=1")["Fachgruppe 1"]
    assert [ws.cell(z, 2).value for z in (6, 7, 8)] == ["BIR", "AHO", "CED"]

    # Nur innerhalb eines Feldes
    assert tauschen(eid(1), eid(2, stunde=2)) == 409
    assert tauschen(eid(1), 999) == 404
    # Text ändern behält den Platz, Wegziehen und Zurückkommen stellt ans Ende
    client.patch(f"/api/eintraege/{eid(2)}", json={"text": "R1", "doppelstunde": True})
    assert reihe(client) == ["BIR", "AHO", "CED"]
    neues_jahr(client, umfang="alles")
    assert reihe(client27) == ["BIR", "AHO", "CED"]
    for tag in (1, 0):
        client.patch(f"/api/eintraege/{eid(2)}", json={
            "fachgruppe_id": 1, "tag": tag, "stunde": 1, "doppelstunde": True})
    assert reihe(client) == ["AHO", "CED", "BIR"]
    # Die Reihenfolge gehört zur Version
    assert version(client) == "07.12-2"
    client.post("/versionen/1/wiederherstellen")
    assert reihe(client) == ["CED", "AHO", "BIR"]


def test_datenbank_ohne_position(tmp_path):
    optionen = {"instance_dir": tmp_path, "WTF_CSRF_ENABLED": False}
    app = create_app(**optionen)
    c = app.test_client()
    anlegen(c)
    anlegen(c, kuerzel="BIR")
    setzen(c, kuk=1)
    setzen(c, kuk=2)
    with app.app_context():
        v = versionen.aktuelle_version(2026)
        v.eintraege = [{k: w for k, w in e.items() if k != "position"} for e in v.eintraege]
        db.session.commit()
        db.session.execute(db.text("ALTER TABLE eintrag DROP COLUMN position"))
        db.session.commit()
        db.engine.dispose()
    app = create_app(**optionen)
    c = app.test_client()
    assert reihe(c) == ["AHO", "BIR"]
    with app.app_context():
        assert versionen.inhalt(versionen.aktuelle_version(2026)) == versionen._schnappschuss(2026)
    ids = [e["id"] for e in c.get("/api/plan").json["eintraege"] if e["stunde"] == 1]
    assert c.post(f"/api/eintraege/{ids[0]}/tauschen", json={"mit": ids[1]}).status_code == 200
    assert reihe(c) == ["BIR", "AHO"]
    with app.app_context():
        db.engine.dispose()


def praesenz(client, kuk=1, **daten):
    return client.post(f"/kuk/{kuk}/praesenz", data=daten, follow_redirects=True)


def praesenzen(client):
    return sorted((e["tag"], e["stunde"], e["woche"], e["text"])
                  for e in client.get("/api/plan").json["eintraege"] if e["praesenz"])


def praesenz_id(client, stunde):
    return next(e["id"] for e in client.get("/api/plan").json["eintraege"]
                if e["praesenz"] and e["stunde"] == stunde)


def test_praesenz_setzen_zaehlt_nicht(client):
    anlegen(client)
    praesenz(client, tag=0, stunde=2)
    assert praesenzen(client) == [(0, 1, "", ""), (0, 2, "", "")]  # Doppelstunde
    assert rest(client) == 2.5
    html = client.get("/kuk/1").text
    assert "Präsenz: <strong>2</strong>" in html and "fix: <strong>0</strong>" in html
    # Nur in freie Stunden, in beide Richtungen
    antwort = setzen(client)
    assert antwort.status_code == 409 and "Präsenz" in antwort.json["fehler"]
    setzen(client, tag=1)
    assert "schon belegt" in praesenz(client, tag=1, stunde=1).text
    # Ist nur Woche B frei, dann Woche B
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={"woche": "A"})
    client.post("/kuk/1/fix", data={"tag": 3, "stunde": 1, "woche": "A"})
    praesenz(client, tag=3, stunde=1)
    assert (3, 1, "B", "") in praesenzen(client)


def test_praesenz_verschieben_aendern_entfernen(client):
    anlegen(client)
    praesenz(client, tag=0, stunde=1)
    praesenz(client, tag=2, stunde=3, eintrag_id=praesenz_id(client, 2))
    assert praesenzen(client) == [(2, 3, "", ""), (2, 4, "", "")]
    # Ändern über den Dialog der fixen Stunden, bleibt Präsenz
    client.post("/kuk/1/fix", data={
        "eintrag_id": praesenz_id(client, 3), "text": "Aufsicht", "woche": "A",
        "doppelstunde": "on"})
    assert praesenzen(client) == [(2, 3, "A", "Aufsicht"), (2, 4, "A", "Aufsicht")]
    # Fixe Stunden lassen sich nicht ziehen, Präsenz nicht über die Übersicht löschen
    client.post("/kuk/1/fix", data={"tag": 4, "stunde": 1})
    fix = next(e["id"] for e in client.get("/api/plan").json["eintraege"] if e["tag"] == 4)
    assert "nicht verschieben" in praesenz(client, tag=0, stunde=5, eintrag_id=fix).text
    assert client.delete(f"/api/eintraege/{praesenz_id(client, 3)}").status_code == 404
    client.post("/kuk/1/fix/loeschen", data={
        "eintrag_id": praesenz_id(client, 3), "doppelstunde": "on"})
    assert praesenzen(client) == []


def test_praesenz_uebersicht_und_exporte(client, client27):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    anlegen(client, kuerzel="CED")
    praesenz(client, tag=0, stunde=1)
    praesenz(client, kuk=2, tag=0, stunde=1)
    html = client.get("/praesenz").text
    assert html.count(">AHO</strong>") == 2 and html.count(">BIR</strong>") == 2
    assert "Noch ohne Präsenz" in html and ">CED</a>" in html
    assert 'class="nav-link active" href="/2026/praesenz"' in html
    # Vakant färbt Präsenz nicht, sie ist kein Unterricht
    vakant(client)
    assert client.get("/kuk/1").text.count("block block-praesenz") == 3  # zwei plus die Vorlage
    person = client.get("/export/kuk/1.csv").data.decode("utf-8-sig").splitlines()
    assert person[1] == "Präsenz;Mo;1;jede Woche;AHO;Ahorn;Anna;;;"
    assert len(client.get("/export/uebersicht.csv").data.decode("utf-8-sig").splitlines()) == 1
    assert excel(client, "kuk=1")["AHO Ahorn"]["B6"].value == "Präsenz"
    assert seitenzahl(client.get("/export/auswahl.pdf?kuk=1")) == 1
    # Präsenzplan als eigenes Blatt
    antwort = client.get("/export/auswahl.pdf?praesenz=1")
    assert seitenzahl(antwort) == 1 and "_Praesenz_" in antwort.headers["Content-Disposition"]
    assert seitenzahl(client.get("/export/auswahl.pdf?uebersicht=1&fg=1&praesenz=1&kuk=1")) == 4
    wb = excel(client, "fg=1&praesenz=1&kuk=2")
    assert wb.sheetnames == ["Fachgruppe 1", "Präsenz", "BIR Ahorn"]
    ws = wb["Präsenz"]
    assert [ws.cell(z, 2).value for z in range(6, 10)] == ["AHO", "BIR", "AHO", "BIR"]
    assert ws["B6"].fill.fgColor.rgb[2:] == "DCF0F2" and ws["B3"].value is None  # ohne Legende der Fächer
    assert ws["A2"].value.startswith("Schuljahr 2026/27")
    neues_jahr(client, umfang="alles")
    assert len(praesenzen(client27)) == 4


def test_praesenz_gehoert_zur_version(client, uhr):
    anlegen(client)
    praesenz(client, tag=0, stunde=1)
    uhr(12, 7, 14, 0)
    praesenz(client, tag=4, stunde=7, eintrag_id=praesenz_id(client, 1))
    assert version(client) == "07.12-2"
    client.post("/versionen/1/wiederherstellen")
    assert praesenzen(client) == [(0, 1, "", ""), (0, 2, "", "")]


def test_datenbank_ohne_praesenz(tmp_path):
    optionen = {"instance_dir": tmp_path, "WTF_CSRF_ENABLED": False}
    app = create_app(**optionen)
    c = app.test_client()
    anlegen(c)
    c.post("/kuk/1/fix", data={"tag": 0, "stunde": 1})
    with app.app_context():
        v = versionen.aktuelle_version(2026)
        v.eintraege = [{k: w for k, w in e.items() if k != "praesenz"} for e in v.eintraege]
        db.session.commit()
        db.session.execute(db.text("ALTER TABLE eintrag DROP COLUMN praesenz"))
        db.session.commit()
        db.engine.dispose()
    app = create_app(**optionen)
    c = app.test_client()
    assert praesenzen(c) == [] and rest(c) == 1.5
    with app.app_context():
        assert versionen.inhalt(versionen.aktuelle_version(2026)) == versionen._schnappschuss(2026)
    praesenz(c, tag=1, stunde=1)
    assert len(praesenzen(c)) == 2
    with app.app_context():
        db.engine.dispose()


def zuegigkeit(client, **zuege):
    """zuegigkeit(client, fg1=2): Namen bleiben, nur die Zügigkeit ändert sich."""
    daten = {f"name_{nr}": f"Fachgruppe {nr}" for nr in range(1, 5)}
    daten.update({f"zuege_{k[2:]}": str(v) for k, v in zuege.items()})
    return client.post("/einstellungen/fachgruppen", data=daten)


def zuege_im_plan(client, fg=1):
    """{(tag, stunde): [(kuerzel, zug), ...]} in der Reihenfolge im Feld"""
    plan = client.get("/api/plan").json
    kuerzel = {k["id"]: k["kuerzel"] for k in plan["kuk"]}
    felder = {}
    for e in sorted(plan["eintraege"], key=lambda e: (e["position"], e["woche"])):
        if e["fachgruppe_id"] == fg:
            felder.setdefault((e["tag"], e["stunde"]), []).append((kuerzel[e["kuk_id"]], e["zug"]))
    return felder


def eintrag_von(client, kuk, stunde):
    return next(e["id"] for e in client.get("/api/plan").json["eintraege"]
                if (e["kuk_id"], e["stunde"]) == (kuk, stunde))


def test_zweizuegig_setzen_und_verschieben(client):
    for kuerzel in ("AHO", "BIR", "CED"):
        anlegen(client, kuerzel=kuerzel)
    zuegigkeit(client, fg1=2)
    assert client.get("/api/plan").json["zuege"] == {"1": 2, "2": 1, "3": 1, "4": 1}
    html = client.get("/").text
    assert html.count('class="zug-kopf"') == 1 and "· zweizügig" in html
    assert 'value="2" selected' in client.get("/einstellungen").text
    # Mehrere KuK in einem Zug
    client.post("/api/eintraege", json={"kuk_id": 1, "fachgruppe_id": 1, "tag": 0, "stunde": 1, "zug": "a"})
    client.post("/api/eintraege", json={"kuk_id": 2, "fachgruppe_id": 1, "tag": 0, "stunde": 1, "zug": "a"})
    client.post("/api/eintraege", json={"kuk_id": 3, "fachgruppe_id": 1, "tag": 0, "stunde": 1, "zug": "b"})
    assert zuege_im_plan(client)[(0, 1)] == [("AHO", "a"), ("BIR", "a"), ("CED", "b")]
    assert zuege_im_plan(client)[(0, 2)] == [("AHO", "a"), ("BIR", "a"), ("CED", "b")]
    # Einzügige Fachgruppen kennen nur a, unbekannte Züge gibt es nicht
    client.post("/api/eintraege", json={"kuk_id": 1, "fachgruppe_id": 2, "tag": 1, "stunde": 1, "zug": "b"})
    assert zuege_im_plan(client, fg=2)[(1, 1)] == [("AHO", "a")]
    antwort = client.post("/api/eintraege", json={
        "kuk_id": 2, "fachgruppe_id": 1, "tag": 2, "stunde": 1, "zug": "c"})
    assert antwort.status_code == 400
    # In den anderen Zug ziehen: ganze Doppelstunde, dort am Ende
    client.patch(f"/api/eintraege/{eintrag_von(client, 1, 1)}", json={
        "fachgruppe_id": 1, "tag": 0, "stunde": 1, "zug": "b", "doppelstunde": True})
    assert zuege_im_plan(client)[(0, 2)] == [("BIR", "a"), ("CED", "b"), ("AHO", "b")]
    assert "Fachgruppe 1 b" in client.get("/kuk/1").text
    # Text ändern behält den Zug
    client.patch(f"/api/eintraege/{eintrag_von(client, 1, 1)}", json={"text": "R1"})
    assert ("AHO", "b") in zuege_im_plan(client)[(0, 1)]


def test_tausch_zwischen_den_zuegen(client, uhr):
    for kuerzel in ("AHO", "BIR", "CED"):
        anlegen(client, kuerzel=kuerzel)
    zuegigkeit(client, fg1=2)
    for kuk, zug in ((1, "a"), (2, "a"), (3, "b")):
        client.post("/api/eintraege", json={
            "kuk_id": kuk, "fachgruppe_id": 1, "tag": 0, "stunde": 1, "zug": zug})

    def tauschen(a, b, stunde=1):
        return client.post(f"/api/eintraege/{eintrag_von(client, a, stunde)}/tauschen",
                           json={"mit": eintrag_von(client, b, stunde)}).status_code

    # Zwischen a und b: ganze Doppelstunde
    uhr(12, 7, 14, 0)
    assert tauschen(2, 3) == 200
    erwartet = [("AHO", "a"), ("CED", "a"), ("BIR", "b")]
    assert zuege_im_plan(client)[(0, 1)] == erwartet == zuege_im_plan(client)[(0, 2)]
    # Im selben Zug wie bisher nur diese Stunde
    assert tauschen(1, 3) == 200
    assert zuege_im_plan(client)[(0, 1)] == [("CED", "a"), ("AHO", "a"), ("BIR", "b")]
    assert zuege_im_plan(client)[(0, 2)] == erwartet
    # Steht eine Person in der anderen Stunde nicht im Feld, nur diese Stunde
    client.delete(f"/api/eintraege/{eintrag_von(client, 2, 2)}?doppelstunde=0")
    assert tauschen(1, 2) == 200
    assert zuege_im_plan(client)[(0, 1)] == [("CED", "a"), ("BIR", "a"), ("AHO", "b")]
    assert zuege_im_plan(client)[(0, 2)] == [("AHO", "a"), ("CED", "a")]
    # Gehört zur Version
    client.post("/versionen/1/wiederherstellen")
    assert zuege_im_plan(client)[(0, 1)] == [("AHO", "a"), ("BIR", "a"), ("CED", "b")]


def test_zweizuegig_exporte(client):
    anlegen(client)
    anlegen(client, kuerzel="BIR")
    zuegigkeit(client, fg1=2)
    client.post("/api/eintraege", json={"kuk_id": 1, "fachgruppe_id": 1, "tag": 0, "stunde": 1, "zug": "a"})
    client.post("/api/eintraege", json={"kuk_id": 2, "fachgruppe_id": 1, "tag": 0, "stunde": 1, "zug": "b"})
    feld_setzen(client, "LF")
    zeilen = client.get("/export/uebersicht.csv").data.decode("utf-8-sig").splitlines()
    assert zeilen[1:3] == ["Fachgruppe 1 a;Mo;1;jede Woche;AHO;Ahorn;Anna;Lernfeld;;",
                           "Fachgruppe 1 b;Mo;1;jede Woche;BIR;Ahorn;Anna;Lernfeld;;"]
    wb = excel(client, "fg=1&fg=2&kuk=2")
    ws = wb["Fachgruppe 1"]
    assert [z.value for z in ws[5]][:5] == ["Std.", "Mo a", "Mo b", "Di a", "Di b"]
    assert (ws["B6"].value, ws["C6"].value) == ("AHO", "BIR")
    assert ws["C6"].fill.fgColor.rgb[2:] == "237A3B"  # Fach des Feldes auch in b
    assert [z.value for z in wb["Fachgruppe 2"][5]] == ["Std.", "Mo", "Di", "Mi", "Do", "Fr"]
    assert wb["BIR Ahorn"]["B6"].value == "Fachgruppe 1 b\nLernfeld"
    assert seitenzahl(client.get("/export/auswahl.pdf?uebersicht=1&fg=1&kuk=1")) == 3


def test_zurueck_auf_einzuegig(client, client27, uhr):
    for kuerzel in ("AHO", "BIR", "CED"):
        anlegen(client, kuerzel=kuerzel)
    zuegigkeit(client, fg1=2)
    for kuk, zug in ((3, "b"), (1, "a"), (2, "b")):
        client.post("/api/eintraege", json={
            "kuk_id": kuk, "fachgruppe_id": 1, "tag": 0, "stunde": 1, "zug": zug})
    # Ein neues Schuljahr übernimmt die Zügigkeit, auch ohne Plan
    neues_jahr(client)
    assert client27.get("/api/plan").json["zuege"]["1"] == 2
    uhr(12, 7, 14, 0)
    zuegigkeit(client, fg1=1)
    assert zuege_im_plan(client)[(0, 1)] == [("AHO", "a"), ("CED", "a"), ("BIR", "a")]
    assert version(client) == "07.12-2"
    # Das andere Schuljahr bleibt, wie es war
    assert client27.get("/api/plan").json["zuege"]["1"] == 2
    assert zuegigkeit(client, fg1=3).status_code == 302
    assert "ein- oder zweizügig" in client.get("/einstellungen").text


def test_datenbank_ohne_zug(tmp_path):
    optionen = {"instance_dir": tmp_path, "WTF_CSRF_ENABLED": False}
    app = create_app(**optionen)
    c = app.test_client()
    anlegen(c)
    setzen(c)
    with app.app_context():
        v = versionen.aktuelle_version(2026)
        v.eintraege = [{k: w for k, w in e.items() if k != "zug"} for e in v.eintraege]
        db.session.commit()
        db.session.execute(db.text("ALTER TABLE eintrag DROP COLUMN zug"))
        db.session.execute(db.text("DROP TABLE zuegigkeit"))
        db.session.commit()
        db.engine.dispose()
    app = create_app(**optionen)
    c = app.test_client()
    assert zuege_im_plan(c)[(0, 1)] == [("AHO", "a")]
    with app.app_context():
        assert versionen.inhalt(versionen.aktuelle_version(2026)) == versionen._schnappschuss(2026)
        db.engine.dispose()


def raeume_vorgeben(client, text):
    return client.post("/einstellungen/raeume", data={"raeume": text})


def raum(client, name, fg=1, tag=0, stunde=1, zug="a", **extra):
    return client.put("/api/raeume", json={
        "fachgruppe_id": fg, "tag": tag, "stunde": stunde, "zug": zug, "raum": name, **extra})


def raeume(client):
    """{(fachgruppe_id, tag, stunde, zug): raum}"""
    return {(r["fachgruppe_id"], r["tag"], r["stunde"], r["zug"]): r["raum"]
            for r in client.get("/api/plan").json["raeume"]}


def test_abteilungsraeume_vorgeben(client, client27):
    assert "Abteilungsräume festlegen" in client.get("/").text
    raeume_vorgeben(client, "B 10, a 9;\r\nB 9\r\n, A 9 ,, b  10")
    assert client.get("/api/plan").json["abteilungsraeume"] == ["a 9", "B 9", "B 10"]
    assert "a 9, B 9, B 10</textarea>" in client.get("/einstellungen").text
    # Zu lang: nichts geändert
    assert raeume_vorgeben(client, "A1, " + "x" * 13).status_code == 302
    assert "höchstens 12 Zeichen" in client.get("/einstellungen").text
    assert client.get("/api/plan").json["abteilungsraeume"] == ["a 9", "B 9", "B 10"]
    # Ein neues Schuljahr übernimmt sie, auch ohne Plan
    neues_jahr(client)
    assert client27.get("/api/plan").json["abteilungsraeume"] == ["a 9", "B 9", "B 10"]
    raeume_vorgeben(client27, "")
    assert client27.get("/api/plan").json["abteilungsraeume"] == []
    assert len(client.get("/api/plan").json["abteilungsraeume"]) == 3


def test_raum_setzen_verschieben_entfernen(client, app):
    # Ganze Doppelstunde, einzügig immer Zug a
    assert raum(client, " A1 ").status_code == 200
    raum(client, "A2", fg=2, zug="b")
    assert raeume(client) == {(1, 0, 1, "a"): "A1", (1, 0, 2, "a"): "A1",
                              (2, 0, 1, "a"): "A2", (2, 0, 2, "a"): "A2"}
    # Zur selben Zeit nur in einem Feld, auch in anderer Schreibweise
    antwort = raum(client, "a1", fg=3, stunde=2)
    assert antwort.status_code == 409
    assert antwort.json["fehler"] == "Raum A1 ist Mo, 2. Stunde schon belegt (Fachgruppe 1)."
    assert raum(client, "x" * 13, fg=3).status_code == 400
    # Ist der Raum nur in der anderen Stunde belegt, nur diese eine
    with app.app_context():
        db.session.add(models.Raum(schuljahr=2026, fachgruppe_id=4, tag=1, stunde=2, zug="a", raum="R9"))
        db.session.commit()
    raum(client, "R9", tag=1, stunde=1)
    assert (1, 1, 1, "a") in raeume(client) and (1, 1, 2, "a") not in raeume(client)
    # Verschieben nimmt die Doppelstunde mit
    von = {"fachgruppe_id": 1, "tag": 0, "stunde": 2, "zug": "a"}
    assert raum(client, "A1", fg=3, tag=2, stunde=6, von=von).status_code == 200
    assert raeume(client)[(3, 2, 5, "a")] == raeume(client)[(3, 2, 6, "a")] == "A1"
    assert (1, 0, 1, "a") not in raeume(client)
    # Abgelehnt: alles bleibt, wo es war
    vorher = raeume(client)
    assert raum(client, "A1", fg=2, von={**von, "fachgruppe_id": 3, "tag": 2, "stunde": 5}).status_code == 200
    assert raum(client, "R9", fg=2, tag=1, stunde=1,
                von={"fachgruppe_id": 2, "tag": 0, "stunde": 1, "zug": "a"}).status_code == 409
    assert raeume(client)[(2, 0, 1, "a")] == "A1" and vorher != raeume(client)
    # Entfernen: beide Stunden mit demselben Raum
    raum(client, "", fg=2, stunde=2)
    assert raeume(client) == {(1, 1, 1, "a"): "R9", (4, 1, 2, "a"): "R9"}


def test_raeume_in_zuegen(client, uhr):
    zuegigkeit(client, fg1=2)
    raum(client, "B1", tag=1, zug="b")
    assert raum(client, "B1", tag=1, zug="a").status_code == 409
    raum(client, "C1", tag=1, stunde=3, zug="a")
    raum(client, "C2", tag=1, stunde=3, zug="b")
    assert raeume(client)[(1, 1, 3, "b")] == "C2"
    # Zurück auf einzügig: b rückt nach a, wenn dort kein Raum steht
    uhr(12, 7, 14, 0)
    zuegigkeit(client, fg1=1)
    assert raeume(client) == {(1, 1, 1, "a"): "B1", (1, 1, 2, "a"): "B1",
                              (1, 1, 3, "a"): "C1", (1, 1, 4, "a"): "C1"}
    # Räume gehören zur Version
    assert version(client) == "07.12-2"
    client.post("/versionen/1/wiederherstellen")
    assert raeume(client)[(1, 1, 3, "b")] == "C2"
    assert client.get("/versionen/1").status_code == 200


def test_raeume_in_exporten_und_kopie(client, client27):
    anlegen(client)
    setzen(client)
    feld_setzen(client, "LF")
    raum(client, "A1")
    raum(client, "Z9", fg=2, tag=3, stunde=7)
    assert "Lernfeld · Raum A1" in client.get("/kuk/1").text
    zeilen = client.get("/export/uebersicht.csv").data.decode("utf-8-sig").splitlines()
    assert zeilen[0].endswith(";Fach;Raum;Text")
    assert zeilen[1:] == ["Fachgruppe 1;Mo;1;jede Woche;AHO;Ahorn;Anna;Lernfeld;A1;",
                          "Fachgruppe 1;Mo;2;jede Woche;AHO;Ahorn;Anna;;A1;",
                          "Fachgruppe 2;Do;7;;;;;;Z9;",
                          "Fachgruppe 2;Do;8;;;;;;Z9;"]
    person = client.get("/export/kuk/1.csv").data.decode("utf-8-sig").splitlines()
    assert person[1] == "Fachgruppe 1;Mo;1;jede Woche;AHO;Ahorn;Anna;Lernfeld;A1;"
    wb = excel(client, "fg=1&kuk=1")
    ws = wb["Fachgruppe 1"]
    assert [ws.cell(z, 2).value for z in range(6, 10)] == ["Raum A1", "AHO", "Raum A1", "AHO"]
    assert ws["B6"].fill.fgColor.rgb[2:] == "237A3B" and ws["B6"].font.i
    assert ws["C6"].value is None and ws["A10"].value == 3
    assert wb["AHO Ahorn"]["B6"].value == "Fachgruppe 1\nLernfeld · Raum A1"
    assert seitenzahl(client.get("/export/auswahl.pdf?uebersicht=1&fg=1&fg=2&kuk=1")) == 4
    # Kopie mit Plan nimmt die Räume mit
    neues_jahr(client, umfang="alles")
    assert raeume(client27) == raeume(client)


def test_datenbank_ohne_raeume(tmp_path):
    optionen = {"instance_dir": tmp_path, "WTF_CSRF_ENABLED": False}
    app = create_app(**optionen)
    c = app.test_client()
    anlegen(c)
    setzen(c)
    with app.app_context():
        db.session.execute(db.text("ALTER TABLE version DROP COLUMN raeume"))
        db.session.execute(db.text("DROP TABLE raum"))
        db.session.execute(db.text("DROP TABLE abteilungsraum"))
        db.session.commit()
        db.engine.dispose()
    app = create_app(**optionen)
    c = app.test_client()
    assert raeume(c) == {} and c.get("/api/plan").json["abteilungsraeume"] == []
    with app.app_context():
        assert versionen.inhalt(versionen.aktuelle_version(2026)) == versionen._schnappschuss(2026)
    raum(c, "A1")
    assert len(raeume(c)) == 2
    with app.app_context():
        db.engine.dispose()
