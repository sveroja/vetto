"use strict";

// Radio-Auswahl setzen. Nicht über elements.name.value: Browser ignorieren dort
// den leeren Wert ("jede Woche"), und die Auswahl des vorigen Eintrags bliebe stehen.
function auswaehlen(formular, name, wert) {
  for (const radio of formular.elements[name]) radio.checked = radio.value === wert;
}
