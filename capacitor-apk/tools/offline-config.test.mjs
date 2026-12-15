import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const source = await readFile(resolve(HERE, "../www/offline-config.js"), "utf8");
const configModule = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const { buildAdventConfig, createDefaultAdventConfig } = configModule;

const config = createDefaultAdventConfig({ startYear: 2026 });
const expectedRewards = [
  ["balance", 20, "+20 ₽ на баланс", "star", "red"],
  ["balance", 10, "+10 ₽ на баланс", "star", "green"],
  ["credit", 1, "Бесплатный скин", "card", "blue"],
  ["credit", 1, "Бесплатная аватарка", "card", "orange"],
  ["spins", 1, "Прокрут Премиум", "star", "purple"],
  ["spins", 1, "Прокрут колеса званий", "star", "red"],
  ["balance", 15, "+15 ₽ на баланс", "star", "green"],
  ["credit", 2, "2 бесплатных скина", "card", "blue"],
  ["credit", 3, "3 бесплатные аватарки", "card", "orange"],
  ["spins", 2, "2 прокрута Премиум", "star", "purple"],
  ["rank", 3, "Fedriko Status на 3 дня", "status", "red"],
  ["balance", 5, "+5 ₽ на баланс", "star", "green"],
  ["credit", 1, "Бесплатный ресурс-пак", "card", "blue"],
  ["discount", 15, "Скидка 15% на следующую покупку", "card", "orange"],
  ["credit", 1, "Бесплатный скин", "card", "purple"],
  ["disabled", 0, "Награда дня 16 — настройте в панели", "card", "red"],
  ["disabled", 0, "Награда дня 17 — настройте в панели", "card", "green"],
];

assert.equal(config.days.length, 17, "the Advent season has exactly 17 days");
assert.equal(config.seasonStartDate, "2026-12-20");
assert.equal(config.seasonEndDate, "2027-01-05");
assert.deepEqual(
  config.days.map(({ type, amount, title, icon, tone }) => [type, amount, title, icon, tone]),
  expectedRewards,
  "default reward names, amounts, icon types, and original-site colors match the calendar",
);
assert.deepEqual(config.days.filter((day) => day.wide).map((day) => day.day), [12], "only day 12 spans the full grid");
assert.deepEqual(config.days.filter((day) => !day.claimable).map((day) => day.day), [16, 17]);
assert.equal(config.days[11].date, "2026-12-31");
assert.equal(config.days[12].date, "2027-01-01");
assert.equal(config.days[15].enabled, true, "placeholder rewards remain configurable while unavailable to claim");

const configurablePlaceholder = buildAdventConfig({
  enabled: true,
  seasonStartYear: 2026,
  timezone: "Europe/Samara",
  days: config.days.map((day) => ({
    ...day,
    ...(day.day === 16 ? { type: "credit", amount: 4, creditType: "avatars", title: "4 аватарки" } : {}),
  })),
});
assert.equal(configurablePlaceholder.days[15].type, "credit");
assert.equal(configurablePlaceholder.days[15].claimable, false, "admin-configured day 16 remains non-claimable");

const invalidConfig = (patchDay, patch, message) => {
  const days = config.days.map((day) => (day.day === patchDay ? { ...day, ...patch } : day));
  assert.throws(() => buildAdventConfig({ ...config, days }), message);
};
invalidConfig(3, { creditType: "unknown" }, /тип бесплатного товара/);
invalidConfig(5, { wheelId: "wheel_admin" }, /доступное колесо/);
invalidConfig(11, { rankId: "owner" }, /доступное звание/);
invalidConfig(14, { amount: 101 }, /количество награды/);
invalidConfig(1, { type: "disabled", amount: 0 }, /поддерживаемый тип награды/);

console.log("Advent config tests passed: 17 original-site rewards, season dates, tones/icons, wide day 12, non-claimable configurable days 16–17, and type validation.");
