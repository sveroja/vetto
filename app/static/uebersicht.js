// Übersicht: KuK per Drag and Drop in die vier Fachgruppenpläne setzen.
// Maßgeblich ist der Server: Jede Änderung liefert den kompletten Plan
// zurück, und die Seite wird daraus neu gezeichnet.
"use strict";

const planDaten = document.getElementById("plan-daten");
const API = planDaten.dataset.api; // enthält das Schuljahr
const nurLesen = Boolean(planDaten.dataset.nurLesen); // alte Version ansehen
let plan = JSON.parse(planDaten.textContent);
// Während des Ziehens: eine Person { kuk_id, eintrag_id?, partner_id?, woche?, zelle? }
// oder ein Raum { raum, von? }, von = Feld und Zug, aus dem er kommt.
let gezogen = null;
let offen = null; // Eintrag im Dialog
let offenesFeld = null; // Feld im Dialog: { fachgruppe_id, tag, stunde }

const pool = document.getElementById("pool");
const poolListe = document.getElementById("pool-liste");
const raumListe = document.getElementById("raum-liste"); // fehlt beim Ansehen alter Versionen
const raumLeer = document.getElementById("raum-leer");
const zellen = [...document.querySelectorAll(".zelle")];
const modalEl = document.getElementById("eintrag-modal");
const modal = new bootstrap.Modal(modalEl);
const formular = document.getElementById("eintrag-form");
const doppelBox = document.getElementById("eintrag-doppel");
const feldModal = new bootstrap.Modal(document.getElementById("feld-modal"));
const feldFormular = document.getElementById("feld-form");
const feldDoppelBox = document.getElementById("feld-doppel");
const textfeld = document.getElementById("eintrag-text");
const meldung = new bootstrap.Toast(document.getElementById("meldung"));

// --- Zeichnen ---------------------------------------------------------------

function el(tag, klasse, text) {
  const e = document.createElement(tag);
  e.className = klasse;
  if (text !== undefined) e.textContent = text;
  return e;
}

// Die andere Hälfte der Doppelstunde: 1<->2, 3<->4, 5<->6, 7<->8
const partnerStunde = (s) => (s % 2 ? s + 1 : s - 1);

const partnerVon = (e) => plan.eintraege.find((p) =>
  p.kuk_id === e.kuk_id && p.fachgruppe_id === e.fachgruppe_id &&
  p.woche === e.woche && p.tag === e.tag && p.stunde === partnerStunde(e.stunde));

const fachVon = ({ fachgruppe_id, tag, stunde }) => plan.felder.find((f) =>
  f.fachgruppe_id === fachgruppe_id && f.tag === tag && f.stunde === stunde)?.fach ?? "";

// Name eines Fachs aus der Beschriftung im Feld-Dialog
const fachName = (fach) =>
  document.querySelector(`label[for="feld-fach-${fach || "ohne"}"]`).textContent.trim();

// Eigenes Fach der Person. Vakante KuK sind es in allen Stunden.
const eigenesFach = (e, kuk) => (kuk.vakant ? "VAK" : e.fach);

// Wie fach_text() auf dem Server: bei vakanten Stunden samt dem, was zu vertreten ist
function fachText(e, kuk) {
  const fach = eigenesFach(e, kuk) || fachVon(e);
  const vertreten = fach === "VAK" && [e.fach, fachVon(e)].find((f) => f && f !== "VAK");
  if (!fach) return "";
  return fachName(fach) + (vertreten ? ` (${fachName(vertreten)})` : "");
}

const andereHaelfte = (feld) => ({ ...feld, stunde: partnerStunde(feld.stunde) });

const ZUEGE = ["a", "b"];
const zweizuegig = (fachgruppeId) => plan.zuege[fachgruppeId] === 2;
// Zug unter dem Mauszeiger: linke Hälfte a, rechte b, einzügig immer a
const zugVon = (ev) => ev.target.closest?.(".zug-haelfte")?.dataset.zug ?? "a";

const gleicherRaum = (a, b) => a.toLocaleLowerCase("de") === b.toLocaleLowerCase("de");

const raumVon = ({ fachgruppe_id, tag, stunde }, zug) => plan.raeume.find((r) =>
  r.fachgruppe_id === fachgruppe_id && r.tag === tag && r.stunde === stunde && r.zug === zug)?.raum ?? "";

const feldVon = (z) => ({
  fachgruppe_id: +z.dataset.fachgruppe, tag: +z.dataset.tag, stunde: +z.dataset.stunde,
});

const zahl = (n) => n.toLocaleString("de-DE");

function restBadge(kuk) {
  const klasse = kuk.rest < 0 ? " drueber" : kuk.rest === 0 ? " voll" : "";
  return el("span", "rest" + klasse, zahl(kuk.rest));
}

function ziehbar(chip, daten) {
  if (nurLesen) return;
  chip.draggable = true;
  chip.addEventListener("dragstart", (ev) => {
    gezogen = daten;
    ev.dataTransfer.effectAllowed = "copyMove";
    ev.dataTransfer.setData("text/plain", chip.textContent);
    chip.classList.add("zieht");
    belegteMarkieren();
  });
  chip.addEventListener("dragend", ziehenBeenden);
}

function raumZiehbar(element, daten) {
  if (nurLesen) return;
  element.draggable = true;
  element.addEventListener("dragstart", (ev) => {
    gezogen = daten;
    ev.dataTransfer.effectAllowed = "copyMove";
    ev.dataTransfer.setData("text/plain", daten.raum);
    element.classList.add("zieht");
    raumBelegtMarkieren();
  });
  element.addEventListener("dragend", ziehenBeenden);
}

// Raum im Feld, zweizügig je Zug. Steht vor den KuK und rechts oben (float in app.css).
function raumSchild(feld, zug) {
  const raum = raumVon(feld, zug);
  if (!raum) return [];
  const schild = el("div", "raum", raum);
  schild.title = `Raum ${raum}` + (nurLesen ? "" : ": in ein anderes Feld ziehen oder zum Entfernen auf die Liste links");
  raumZiehbar(schild, { raum, von: { ...feld, zug } });
  return [schild];
}

function zeichnen() {
  const stand = document.getElementById("stand");
  if (stand && plan.stand.version) {
    stand.replaceChildren(
      el("strong", "", `Version ${plan.stand.version}`),
      ` · zuletzt bearbeitet: ${plan.stand.zuletzt}`);
  }

  // Stunden pro Person und Fachgruppe, Woche A/B zählt halb
  const inGruppe = new Map();
  for (const e of plan.eintraege) {
    const schluessel = `${e.kuk_id}-${e.fachgruppe_id}`;
    inGruppe.set(schluessel, (inGruppe.get(schluessel) ?? 0) + (e.woche ? 0.5 : 1));
  }

  const kukNachId = new Map(plan.kuk.map((k) => [k.id, k]));

  poolListe.replaceChildren(...plan.kuk.map((k) => {
    const chip = el("div", k.vakant ? "chip fach-VAK" : "chip");
    chip.title = `${k.name}${k.vakant ? " (vakant)" : ""}: ${zahl(k.rest)} von ${zahl(k.wochenstunden)} Wochenstunden frei`;
    chip.append(el("strong", "", k.kuerzel), el("span", k.vakant ? "chip-name" : "chip-name text-muted", k.name), restBadge(k));
    ziehbar(chip, { kuk_id: k.id });
    return chip;
  }));

  if (raumListe) {
    raumListe.replaceChildren(...plan.abteilungsraeume.map((raum) => {
      const vorlage = el("div", "raum raum-vorlage", raum);
      vorlage.title = `Raum ${raum} in ein Feld ziehen`;
      raumZiehbar(vorlage, { raum });
      return vorlage;
    }));
    raumLeer.hidden = plan.abteilungsraeume.length > 0;
  }

  for (const z of zellen) {
    const feld = feldVon(z);
    const fach = fachVon(feld);
    const geteilt = zweizuegig(feld.fachgruppe_id);
    z.className = (fach ? `zelle fach-${fach}` : "zelle") + (geteilt ? " zweizuegig" : "");
    const hier = plan.eintraege.filter((e) => e.fachgruppe_id === feld.fachgruppe_id &&
      e.tag === feld.tag && e.stunde === feld.stunde)
      .sort((a, b) => a.position - b.position || a.woche.localeCompare(b.woche));
    const chips = hier.map((e) => {
      const k = kukNachId.get(e.kuk_id);
      // div statt button: Firefox kann Buttons nicht ziehen.
      const eigenes = eigenesFach(e, k);
      const chip = el("div", eigenes ? `chip eigenes-fach fach-${eigenes}` : "chip");
      const anzahl = zahl(inGruppe.get(`${k.id}-${e.fachgruppe_id}`));
      const fachInfo = fachText(e, k);
      chip.title = `${k.name}${geteilt ? ", Zug " + e.zug : ""}${fachInfo ? ", " + fachInfo : ""}${e.text ? " – " + e.text : ""}${e.woche ? ", Woche " + e.woche : ""} (${anzahl} Std. in dieser Fachgruppe, ${zahl(k.rest)} frei)`;
      chip.dataset.zug = e.zug;
      chip.append(el("strong", "", k.kuerzel));
      if (e.woche) chip.append(el("span", "woche", e.woche));
      if (e.text) chip.append(el("span", "chip-name", e.text));
      chip.append(el("span", "anzahl", anzahl));
      if (nurLesen) return chip;
      chip.tabIndex = 0;
      chip.setAttribute("role", "button");
      chip.addEventListener("click", () => dialogOeffnen(e, k));
      chip.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          dialogOeffnen(e, k);
        }
      });
      ziehbar(chip, {
        kuk_id: k.id, eintrag_id: e.id, partner_id: partnerVon(e)?.id, woche: e.woche, zelle: z,
      });
      // Auf eine andere Person im selben Feld gezogen: Plätze tauschen
      ablageziel(chip, () => gezogen.zelle === z && gezogen.eintrag_id !== e.id, () => [chip],
        ({ eintrag_id }) => aendern("POST", `${API}/eintraege/${eintrag_id}/tauschen`, { mit: e.id }));
      return chip;
    });
    if (!geteilt) {
      z.replaceChildren(...raumSchild(feld, "a"), ...chips);
      continue;
    }
    // Zweizügig: links Zug a, rechts Zug b
    const haelften = ZUEGE.map((zug) => {
      const haelfte = el("div", "zug-haelfte");
      haelfte.dataset.zug = zug;
      haelfte.append(...raumSchild(feld, zug), ...chips.filter((c) => c.dataset.zug === zug));
      return haelfte;
    });
    const zuege = el("div", "zuege");
    zuege.append(...haelften);
    z.replaceChildren(zuege);
  }
}

// --- Server -----------------------------------------------------------------

async function aendern(methode, url, daten) {
  try {
    const antwort = await fetch(url, {
      method: methode,
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": document.querySelector('meta[name="csrf-token"]').content,
      },
      body: daten && JSON.stringify(daten),
    });
    const json = await antwort.json().catch(() => ({}));
    if (!antwort.ok) {
      throw new Error(json.fehler || "Das hat nicht geklappt. Bitte die Seite neu laden.");
    }
    plan = json;
    zeichnen();
    return true;
  } catch (fehler) {
    document.getElementById("meldung-text").textContent =
      fehler instanceof TypeError ? "Der Server ist nicht erreichbar." : fehler.message;
    meldung.show();
    // Abgelehnt heißt oft: Jemand anderes hat inzwischen etwas geändert.
    aktualisieren();
    return false;
  }
}

async function aktualisieren() {
  const antwort = await fetch(`${API}/plan`).catch(() => null);
  if (!antwort || !antwort.ok) return;
  const neu = await antwort.json();
  if (gezogen) return; // nicht mitten im Ziehen neu zeichnen
  plan = neu;
  zeichnen();
}

// --- Drag and Drop ----------------------------------------------------------

// Welche Woche bekäme der gezogene Einsatz hier? null = Termin ist belegt.
// Neue Einsätze weichen auf die freie Woche aus, vorhandene behalten ihre.
// Gleiche Regel wie Kuk.konflikt() auf dem Server.
function moeglicheWoche(tag, stunde) {
  const wochen = plan.eintraege
    .filter((e) => e.kuk_id === gezogen.kuk_id && e.tag === tag && e.stunde === stunde &&
      e.id !== gezogen.eintrag_id && e.id !== gezogen.partner_id)
    .map((e) => e.woche);
  const frei = (w) => wochen.every((b) => b && w && b !== w);
  const kandidaten = gezogen.eintrag_id ? [gezogen.woche] : ["", "A", "B"];
  return kandidaten.find(frei) ?? null;
}

function belegteMarkieren() {
  for (const z of zellen) {
    z.classList.toggle("belegt", moeglicheWoche(+z.dataset.tag, +z.dataset.stunde) === null);
  }
}

// Termine, zu denen der gezogene Raum schon in einem anderen Feld steht.
// Gleiche Regel wie _raum_belegt() auf dem Server.
function raumBelegtMarkieren() {
  const { raum, von } = gezogen;
  const herkunft = (r) => von && r.fachgruppe_id === von.fachgruppe_id && r.zug === von.zug &&
    r.tag === von.tag && [von.stunde, partnerStunde(von.stunde)].includes(r.stunde);
  for (const z of zellen) {
    z.classList.toggle("belegt", plan.raeume.some((r) => gleicherRaum(r.raum, raum) && !herkunft(r) &&
      r.tag === +z.dataset.tag && r.stunde === +z.dataset.stunde &&
      r.fachgruppe_id !== +z.dataset.fachgruppe));
  }
}

function ziehenBeenden() {
  gezogen = null;
  document.querySelectorAll(".belegt, .ziel, .zieht")
    .forEach((e) => e.classList.remove("belegt", "ziel", "zieht"));
}

function zielMarkieren(elemente) {
  document.querySelectorAll(".ziel").forEach((e) => e.classList.remove("ziel"));
  elemente.forEach((e) => e.classList.add("ziel"));
}

// Felder, die beim Loslassen belegt werden: Doppelstunde, außer beim
// Verschieben einer einzelnen Stunde oder wenn die andere Hälfte belegt ist.
// Zweizügig nur die Hälfte des Zuges.
function zielfelder(z, zug) {
  const partner = zellen.find((p) => p.dataset.fachgruppe === z.dataset.fachgruppe &&
    p.dataset.tag === z.dataset.tag && +p.dataset.stunde === partnerStunde(+z.dataset.stunde));
  const einzeln = gezogen.eintrag_id && !gezogen.partner_id;
  const felder = einzeln || partner.classList.contains("belegt") ? [z] : [z, partner];
  return felder.map((f) => f.querySelector(`.zug-haelfte[data-zug="${zug}"]`) ?? f);
}

function ablageziel(element, erlaubt, markieren, ablegen) {
  element.addEventListener("dragover", (ev) => {
    if (!gezogen || !erlaubt()) return;
    ev.preventDefault();
    ev.stopPropagation(); // Chips liegen in Zellen, es gilt das innere Ziel
    ev.dataTransfer.dropEffect = gezogen.eintrag_id ? "move" : "copy";
    zielMarkieren(markieren(ev));
  });
  element.addEventListener("dragleave", (ev) => {
    if (!element.contains(ev.relatedTarget)) zielMarkieren([]);
  });
  element.addEventListener("drop", (ev) => {
    if (!gezogen || !erlaubt()) return;
    ev.preventDefault();
    ev.stopPropagation();
    const daten = gezogen;
    // Schon hier aufräumen: Wird der Chip neu gezeichnet, kommt kein dragend mehr.
    ziehenBeenden();
    ablegen(daten, ev);
  });
}

for (const z of zellen) {
  // Belegte Termine lehnt der Server ab und nennt dabei den Grund.
  ablageziel(z, () => !gezogen.raum, (ev) => zielfelder(z, zugVon(ev)), ({ kuk_id, eintrag_id }, ev) => {
    const ziel = { ...feldVon(z), zug: zugVon(ev) };
    if (eintrag_id) aendern("PATCH", `${API}/eintraege/${eintrag_id}`, { ...ziel, doppelstunde: true });
    else aendern("POST", `${API}/eintraege`, { kuk_id, ...ziel });
  });
}
ablageziel(pool, () => Boolean(gezogen.eintrag_id), () => [pool], ({ eintrag_id }) => {
  aendern("DELETE", `${API}/eintraege/${eintrag_id}?doppelstunde=1`);
});

// Räume: ins Feld (zweizügig in den Zug) für die Doppelstunde, zurück auf die Liste entfernt ihn.
for (const z of zellen) {
  ablageziel(z, () => Boolean(gezogen.raum), (ev) => zielfelder(z, zugVon(ev)), ({ raum, von }, ev) => {
    const ziel = { ...feldVon(z), zug: zweizuegig(+z.dataset.fachgruppe) ? zugVon(ev) : "a" };
    if (von && von.fachgruppe_id === ziel.fachgruppe_id && von.tag === ziel.tag &&
        von.stunde === ziel.stunde && von.zug === ziel.zug) return; // an Ort und Stelle losgelassen
    aendern("PUT", `${API}/raeume`, von ? { ...ziel, raum, von } : { ...ziel, raum });
  });
}
ablageziel(pool, () => Boolean(gezogen.raum && gezogen.von), () => [pool], ({ von }) => {
  aendern("PUT", `${API}/raeume`, { ...von, raum: "" });
});

// --- Dialog -----------------------------------------------------------------

function dialogOeffnen(eintrag, kuk) {
  offen = eintrag;
  document.getElementById("eintrag-titel").textContent = `${kuk.name} (${kuk.kuerzel}), ${eintrag.stunde}. Stunde`;
  document.getElementById("eintrag-link").href = kuk.url;
  document.getElementById("eintrag-vakant").hidden = !kuk.vakant;
  textfeld.value = eintrag.text;
  auswaehlen(formular, "fach", eintrag.fach);
  document.querySelector('label[for="eintrag-fach-ohne"]').textContent =
    `wie das Feld (${fachName(fachVon(eintrag))})`;
  auswaehlen(formular, "woche", eintrag.woche);
  // Bei unterschiedlichem Inhalt nicht vorauswählen, sonst würde er überschrieben.
  const partner = partnerVon(eintrag);
  document.getElementById("eintrag-doppel-zeile").hidden = !partner;
  doppelBox.checked = Boolean(partner) && partner.text === eintrag.text &&
    partner.fach === eintrag.fach;
  modal.show();
}
modalEl.addEventListener("shown.bs.modal", () => textfeld.focus());

formular.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const daten = {
    text: textfeld.value, fach: formular.elements.fach.value,
    woche: formular.elements.woche.value, doppelstunde: doppelBox.checked,
  };
  if (await aendern("PATCH", `${API}/eintraege/${offen.id}`, daten)) modal.hide();
});
document.getElementById("eintrag-loeschen").addEventListener("click", async () => {
  const url = `${API}/eintraege/${offen.id}?doppelstunde=${doppelBox.checked ? 1 : 0}`;
  if (await aendern("DELETE", url)) modal.hide();
});

function feldDialogOeffnen(z) {
  offenesFeld = feldVon(z);
  const gruppe = z.closest("section").querySelector("h2").textContent;
  const tag = z.closest("table").tHead.rows[0].cells[z.cellIndex].textContent;
  document.getElementById("feld-titel").textContent = `${gruppe}: ${tag}, ${offenesFeld.stunde}. Stunde`;
  const fach = fachVon(offenesFeld);
  auswaehlen(feldFormular, "fach", fach);
  // Bei verschiedenen Fächern nicht vorauswählen, sonst würde eins überschrieben.
  feldDoppelBox.checked = fachVon(andereHaelfte(offenesFeld)) === fach;
  const betroffen = [offenesFeld, andereHaelfte(offenesFeld)];
  document.getElementById("feld-hinweis").hidden = !plan.eintraege.some((e) => e.fach &&
    betroffen.some((f) => f.fachgruppe_id === e.fachgruppe_id && f.tag === e.tag && f.stunde === e.stunde));
  feldModal.show();
}
if (!nurLesen) {
  for (const z of zellen) {
    z.addEventListener("click", (ev) => {
      if (!ev.target.closest(".chip")) feldDialogOeffnen(z);
    });
  }
}
feldFormular.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const daten = {
    ...offenesFeld, fach: feldFormular.elements.fach.value, doppelstunde: feldDoppelBox.checked,
  };
  if (await aendern("PUT", `${API}/felder`, daten)) feldModal.hide();
});

document.body.classList.toggle("nur-lesen", nurLesen);

// Beim Zurückkehren in den Tab Änderungen anderer holen.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !nurLesen) aktualisieren();
});

zeichnen();
