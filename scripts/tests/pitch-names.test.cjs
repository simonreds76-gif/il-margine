const test = require("node:test");
const assert = require("node:assert/strict");
const { familyName, pitchLabels } = require("../../src/components/fair-odds-lab/pitch-names.ts");

test("every starter is labelled by the same rule, whatever the size of the line", () => {
  const monza = ["Noel Törnqvist", "Eddy Kouadio", "Saba Goglichidze", "Andrea Carboni", "Samuele Birindelli",
    "Ebenezer Akinsanmiro", "Matteo Pessina", "Ricardo Mangas", "Jay Robinson", "Dany Mota", "Gustavo Varela"];
  assert.deepEqual(pitchLabels(monza), ["Törnqvist", "Kouadio", "Goglichidze", "Carboni", "Birindelli",
    "Akinsanmiro", "Pessina", "Mangas", "Robinson", "Mota", "Varela"]);
  // The same three forwards read the same alone as they do inside the full XI.
  assert.deepEqual(pitchLabels(monza.slice(8)), ["Robinson", "Mota", "Varela"]);
});

test("a family name keeps its particle and a single name stays whole", () => {
  assert.equal(familyName("Virgil van Dijk"), "van Dijk");
  assert.equal(familyName("Donny van de Beek"), "van de Beek");
  assert.equal(familyName("Lucas Da Cunha"), "Da Cunha");
  assert.equal(familyName("Said El Mala"), "El Mala");
  assert.equal(familyName("Alexis Mac Allister"), "Mac Allister");
  assert.equal(familyName("Marc-André ter Stegen"), "ter Stegen");
  assert.equal(familyName("Kaiki"), "Kaiki");
  assert.equal(familyName("Alisson"), "Alisson");
  assert.equal(familyName("  Nico   Paz "), "Paz");
});

test("a given name that looks like a particle is not mistaken for one", () => {
  assert.equal(familyName("Ben White"), "White");
  assert.equal(familyName("Vinícius Júnior"), "Vinícius Júnior");
});

test("two starters sharing a family name are told apart, the rest are unchanged", () => {
  assert.deepEqual(pitchLabels(["Emiliano Martínez", "Lisandro Martínez", "Cole Palmer"]),
    ["E. Martínez", "L. Martínez", "Palmer"]);
  // The same initial cannot separate them, so both keep their full name.
  assert.deepEqual(pitchLabels(["Enzo Fernández", "Ezequiel Fernández"]), ["Enzo Fernández", "Ezequiel Fernández"]);
});
