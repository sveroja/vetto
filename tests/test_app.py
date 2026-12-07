import sqlite3
from datetime import datetime

import pytest

from app import create_app, versionen
from app.extensions import db
from app.models import Eintrag, Kuk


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
    # Über eine Person geändert gilt es für das ganze Feld und damit für alle darin
    url = f"/api/eintraege/{eintrag_id(client, 1)}"
    client.patch(url, json={"fach": "WIPO", "doppelstunde": True})
    for kuk in (1, 2):
        assert client.get(f"/kuk/{kuk}").text.count('class="block fach-WIPO"') == 2
    # Beim Verschieben einer Person bleibt das Fach im Feld
    client.patch(url, json={"fachgruppe_id": 2, "tag": 1, "stunde": 1, "doppelstunde": True})
    assert faecher(client) == {(1, 0, 1): "WIPO", (1, 0, 2): "WIPO"}
    feld_setzen(client, "", stunde=2)
    assert faecher(client) == {(1, 0, 1): "WIPO"}
    assert feld_setzen(client, "Sport").status_code == 400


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


@pytest.mark.parametrize("mit_fach", [False, True])
def test_fach_wandert_von_eintrag_ins_feld(tmp_path, mit_fach):
    """Beide bisher veröffentlichten Stände: ohne Fach und mit Fach am Eintrag."""
    optionen = {"instance_dir": tmp_path, "WTF_CSRF_ENABLED": False}
    app = create_app(**optionen)
    c = app.test_client()
    for kuerzel in ("A", "B", "C"):
        anlegen(c, kuerzel=kuerzel)
    for kuk in (1, 2, 3):
        setzen(c, kuk=kuk)
    with app.app_context():
        for befehl in ("DROP TABLE feld", "ALTER TABLE version DROP COLUMN felder"):
            db.session.execute(db.text(befehl))
        if mit_fach:
            db.session.execute(db.text(
                "ALTER TABLE eintrag ADD COLUMN fach VARCHAR(4) NOT NULL DEFAULT ''"))
            db.session.execute(db.text(
                "UPDATE eintrag SET fach = CASE kuk_id WHEN 1 THEN 'EN' ELSE 'LF' END WHERE stunde = 1"))
            db.session.execute(db.text(
                "UPDATE version SET eintraege = (SELECT json_group_array(json_object("
                "'kuk_id', kuk_id, 'fachgruppe_id', fachgruppe_id, 'tag', tag, 'stunde', stunde,"
                "'woche', woche, 'text', text, 'fach', fach)) FROM "
                "(SELECT * FROM eintrag ORDER BY kuk_id, tag, stunde))"))
        db.session.commit()
        db.engine.dispose()
    for _ in range(2):  # zweiter Start ändert nichts mehr
        app = create_app(**optionen)
        c = app.test_client()
        assert faecher(c) == ({(1, 0, 1): "LF"} if mit_fach else {})  # Mehrheit
        assert len(termine(c)) == 6
        with app.app_context():
            v = versionen.aktuelle_version()
            assert v.id == 1 and "fach" not in v.eintraege[0]
            assert (v.eintraege, v.felder) == versionen._schnappschuss()
            db.engine.dispose()
    assert (tmp_path / "stundenplan.db.vor-fach-im-feld.bak").exists()


def test_export_csv(client):
    anlegen(client)
    setzen(client)
    client.patch(f"/api/eintraege/{eintrag_id(client, 1)}", json={
        "text": "=1+1;ü", "fach": "EN", "woche": "B"})
    feld_setzen(client, "LF", stunde=5)
    client.post("/kuk/1/fix", data={"tag": 4, "stunde": 1, "text": "Metall"})
    antwort = client.get("/export/uebersicht.csv")
    assert "Stundenplan_Uebersicht_" in antwort.headers["Content-Disposition"]
    assert antwort.data.startswith(b"\xef\xbb\xbf")
    zeilen = antwort.data.decode("utf-8-sig").splitlines()
    assert zeilen[1:] == [
        'Fachgruppe 1;Mo;1;Woche B;AHO;Ahorn;Anna;Englisch;"\'=1+1;ü"',
        "Fachgruppe 1;Mo;2;jede Woche;AHO;Ahorn;Anna;;",
        "Fachgruppe 1;Mo;5;;;;;Lernfeld;",
    ]
    person = client.get("/export/kuk/1.csv").data.decode("utf-8-sig").splitlines()
    assert len(person) == 4 and person[3] == "fix;Fr;1;jede Woche;AHO;Ahorn;Anna;;Metall"


def test_export_pdf(client):
    # Leer, mit Sonderzeichen und mit sehr vollen Feldern
    assert client.get("/export/uebersicht.pdf").data.startswith(b"%PDF")
    for nr in range(1, 16):
        anlegen(client, kuerzel=f"<K{nr}>")
        eid = next(e["id"] for e in setzen(client, kuk=nr).json["eintraege"]
                   if e["kuk_id"] == nr)
        client.patch(f"/api/eintraege/{eid}", json={
            "text": "<b>& " + "x" * 50, "fach": "LF", "doppelstunde": True})
    for url in ("/export/uebersicht.pdf", "/export/kuk/1.pdf"):
        antwort = client.get(url)
        assert antwort.status_code == 200 and antwort.data.startswith(b"%PDF")
    assert client.get("/export/kuk/99.pdf").status_code == 404
    assert client.get("/export/uebersicht.exe").status_code == 404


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
