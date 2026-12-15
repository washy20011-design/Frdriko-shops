import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const source = await readFile(resolve(HERE, "../www/offline-config.js"), "utf8");
const configModule = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const { buildAdventConfig, createDefaultAdventConfig, tryNormalizeAdventConfig } = configModule;

const config = createDefaultAdventConfig({ startYear: 2026 });
assert.equal(tryNormalizeAdventConfig(config).days.length, 17, "a valid stored calendar is preserved");
assert.equal(tryNormalizeAdventConfig(null), null, "a missing document is treated as needing initialization");
assert.equal(tryNormalizeAdventConfig({ enabled: true, days: [] }), null, "an empty document is treated as needing initialization");
assert.equal(tryNormalizeAdventConfig({ ...config, days: config.days.slice(0, 16) }), null, "an incomplete calendar is treated as corrupt");
assert.equal(
  tryNormalizeAdventConfig({ ...config, days: config.days.map((day) => day.day === 3 ? { ...day, type: "unsupported" } : day) }),
  null,
  "a calendar with an invalid reward type is treated as corrupt",
);
const expectedRewards = [
  ["balance", 20, "+20 ₽ на баланс", "star", "burgundy"],
  ["balance", 10, "+10 ₽ на баланс", "star", "amber"],
  ["credit", 1, "Бесплатный скин", "tickets", "blue"],
  ["credit", 1, "Бесплатная аватарка", "mittens", "teal"],
  ["spins", 1, "Прокрут Премиум", "sparkle", "purple"],
  ["spins", 1, "Прокрут колеса званий", "gingerbread", "ice"],
  ["balance", 15, "+15 ₽ на баланс", "star", "emerald"],
  ["credit", 2, "2 бесплатных скина", "gift", "navy"],
  ["credit", 3, "3 бесплатные аватарки", "bell", "gold"],
  ["spins", 2, "2 прокрута Премиум", "santa", "green"],
  ["rank", 3, "Fedriko Status на 3 дня", "star", "plum"],
  ["balance", 5, "+5 ₽ на баланс", "calendar", "fireworks"],
  ["credit", 1, "Бесплатный ресурс-пак", "pack", "red"],
  ["discount", 15, "Скидка 15% на следующую покупку", "sparkle", "turquoise"],
  ["credit", 1, "Бесплатный скин", "tickets", "mint"],
  ["disabled", 0, "Награда дня 16 — настройте в панели", "star", "wine"],
  ["disabled", 0, "Награда дня 17 — настройте в панели", "gift", "orange"],
];

assert.equal(config.days.length, 17, "the Advent season has exactly 17 days");
assert.equal(config.seasonStartDate, "2026-12-20");
assert.equal(config.seasonEndDate, "2027-01-05");
assert.deepEqual(
  config.days.map(({ type, amount, title, icon, tone }) => [type, amount, title, icon, tone]),
  expectedRewards,
  "default reward names, amounts, icons, and the one-time 17-color palette match the calendar",
);
assert.equal(new Set(config.days.map((day) => day.tone)).size, 17, "each date has a distinct, non-cycling color");
assert.deepEqual(config.days.filter((day) => day.wide).map((day) => day.day), [6, 10, 12, 14], "the selected calendar days use wide cards");
assert.deepEqual(config.days.filter((day) => day.tall).map((day) => day.day), [11], "day 11 uses the tall rank card");
assert.deepEqual(config.days.filter((day) => day.feature).map((day) => day.day), [12], "day 12 uses the feature card");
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
    ...(day.day === 17 ? { type: "discount", amount: 10, title: "Скидка 10%" } : {}),
  })),
});
assert.equal(configurablePlaceholder.days[15].type, "credit");
assert.equal(configurablePlaceholder.days[15].claimable, true, "configured day 16 becomes claimable like the other enabled reward days");
assert.equal(configurablePlaceholder.days[16].type, "discount");
assert.equal(configurablePlaceholder.days[16].claimable, true, "configured day 17 becomes claimable like the other enabled reward days");

const invalidConfig = (patchDay, patch, message) => {
  const days = config.days.map((day) => (day.day === patchDay ? { ...day, ...patch } : day));
  assert.throws(() => buildAdventConfig({ ...config, days }), message);
};
invalidConfig(3, { creditType: "unknown" }, /тип бесплатного товара/);
invalidConfig(5, { wheelId: "wheel_admin" }, /доступное колесо/);
invalidConfig(11, { rankId: "owner" }, /доступное звание/);
invalidConfig(14, { amount: 101 }, /количество награды/);
invalidConfig(1, { type: "disabled", amount: 0 }, /поддерживаемый тип награды/);

console.log("Advent config tests passed: 17 defaults, season dates, distinct day colors, tile dimensions, claimable configured days, and type validation.");
