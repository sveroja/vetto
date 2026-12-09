// Auswahlfenster für PDF und Excel auf der Übersicht.
"use strict";

{
  const modalEl = document.getElementById("export-modal");
  const form = document.getElementById("export-form");
  const knopf = form.querySelector("[type=submit]");
  const uebersicht = form.elements.uebersicht;
  const kaestchen = [...form.querySelectorAll("input[type=checkbox]")];
  const gruppe = (name) => kaestchen.filter((k) => k.name === name);

  const pruefen = () => {
    knopf.disabled = !kaestchen.some((k) => k.checked && !k.disabled);
  };

  modalEl.addEventListener("show.bs.modal", (ev) => {
    const excel = ev.relatedTarget.dataset.format === "excel";
    const name = excel ? "Excel" : "PDF";
    form.action = ev.relatedTarget.dataset.url;
    document.getElementById("export-titel").textContent = `${name}-Export`;
    knopf.textContent = `${name} herunterladen`;
    // Die Übersicht aller vier Pläne auf einer Seite gibt es nur als PDF.
    uebersicht.disabled = excel;
    document.getElementById("export-uebersicht-zeile").hidden = excel;
    // Vorauswahl: PDF wie bisher ohne KuK, Excel mit allen
    uebersicht.checked = !excel;
    form.elements.praesenz.checked = false;
    gruppe("fg").forEach((k) => { k.checked = true; });
    gruppe("kuk").forEach((k) => { k.checked = excel; });
    pruefen();
  });

  form.addEventListener("change", pruefen);
  for (const b of form.querySelectorAll("[data-gruppe]")) {
    b.addEventListener("click", () => {
      gruppe(b.dataset.gruppe).forEach((k) => { k.checked = Boolean(b.dataset.an); });
      pruefen();
    });
  }
  form.addEventListener("submit", () => bootstrap.Modal.getInstance(modalEl).hide());
}
