// Präsenz im Plan einer Person per Drag and Drop setzen, verschieben und entfernen.
// Jede Aktion schickt ein Formular, die Seite wird danach neu geladen.
"use strict";

(() => {
  const adressen = JSON.parse(document.getElementById("praesenz-adressen").textContent);
  const ablage = document.getElementById("praesenz-ablage");
  let gezogen = null; // "" = neue Präsenz, sonst ID des Eintrags

  function senden(url, felder) {
    const form = document.createElement("form");
    form.method = "post";
    form.action = url;
    felder.csrf_token = document.querySelector('meta[name="csrf-token"]').content;
    for (const [name, wert] of Object.entries(felder)) {
      const feld = document.createElement("input");
      feld.type = "hidden";
      feld.name = name;
      feld.value = wert;
      form.append(feld);
    }
    document.body.append(form);
    form.submit();
  }

  function markieren(element) {
    document.querySelectorAll(".ziel").forEach((e) => e.classList.remove("ziel"));
    if (element) element.classList.add("ziel");
  }

  function ziel(element, erlaubt, ablegen) {
    element.addEventListener("dragover", (ev) => {
      if (gezogen === null || !erlaubt()) return;
      ev.preventDefault();
      ev.dataTransfer.dropEffect = "move";
      markieren(element);
    });
    element.addEventListener("dragleave", (ev) => {
      if (!element.contains(ev.relatedTarget)) element.classList.remove("ziel");
    });
    element.addEventListener("drop", (ev) => {
      if (gezogen === null || !erlaubt()) return;
      ev.preventDefault();
      const eintrag = gezogen;
      gezogen = null;
      markieren(null);
      ablegen(eintrag);
    });
  }

  for (const block of document.querySelectorAll("[data-praesenz-ziehen]")) {
    block.addEventListener("dragstart", (ev) => {
      gezogen = block.dataset.eintrag;
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", "Präsenz");
    });
    block.addEventListener("dragend", () => {
      gezogen = null;
      markieren(null);
    });
    // Mit der Tastatur öffnet Enter den Dialog wie ein Klick.
    if (block.dataset.eintrag) {
      block.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          block.click();
        }
      });
    }
  }

  // Ist der Termin belegt, lehnt der Server ab und nennt den Grund.
  for (const zelle of document.querySelectorAll("td.termin")) {
    ziel(zelle, () => true, (eintrag) => senden(adressen.setzen, {
      tag: zelle.dataset.tag, stunde: zelle.dataset.stunde, eintrag_id: eintrag,
    }));
  }
  ziel(ablage, () => gezogen !== "", (eintrag) => senden(adressen.loeschen, {
    eintrag_id: eintrag, doppelstunde: "on",
  }));
})();
