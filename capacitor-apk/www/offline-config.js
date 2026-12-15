export const WINTER_MODES = Object.freeze(["off", "light", "normal", "snowfall", "blizzard"]);
export const WINTER_INTENSITIES = Object.freeze({
  off: 0,
  light: 1,
  normal: 2,
  snowfall: 3,
  blizzard: 4,
});

const DEFAULT_ADVENT_REWARDS = Object.freeze([
  { type: "spins", amount: 1, wheelId: "wheel_paid_20", title: "Прокрутка Премиум-колеса" },
  { type: "balance", amount: 10, title: "10 ₽ на баланс" },
  { type: "spins", amount: 1, wheelId: "wheel_ranks_basic", title: "Прокрутка колеса званий" },
  { type: "balance", amount: 15, title: "15 ₽ на баланс" },
  { type: "spins", amount: 1, wheelId: "wheel_paid_20", title: "Прокрутка Премиум-колеса" },
  { type: "balance", amount: 20, title: "20 ₽ на баланс" },
  { type: "spins", amount: 1, wheelId: "wheel_ranks_basic", title: "Прокрутка колеса званий" },
  { type: "balance", amount: 25, title: "25 ₽ на баланс" },
  { type: "spins", amount: 2, wheelId: "wheel_paid_20", title: "Две прокрутки Премиум-колеса" },
  { type: "balance", amount: 30, title: "30 ₽ на баланс" },
  { type: "spins", amount: 1, wheelId: "wheel_ranks_basic", title: "Прокрутка колеса званий" },
  { type: "balance", amount: 50, title: "50 ₽ на баланс" },
  { type: "spins", amount: 2, wheelId: "wheel_paid_20", title: "Две прокрутки Премиум-колеса" },
  { type: "balance", amount: 40, title: "40 ₽ на баланс" },
  { type: "spins", amount: 2, wheelId: "wheel_ranks_basic", title: "Две прокрутки колеса званий" },
  { type: "balance", amount: 60, title: "60 ₽ на баланс" },
  { type: "balance", amount: 100, title: "Главный подарок: 100 ₽ на баланс" },
]);

function trimString(value, max = 100) {
  return String(value ?? "").trim().slice(0, max);
}

export function normalizeWinterMode(value) {
  if (typeof value === "number" || /^\d+$/.test(String(value ?? ""))) {
    const index = Number(value);
    if (Number.isInteger(index) && index >= 0 && index < WINTER_MODES.length) return WINTER_MODES[index];
  }
  const mode = String(value ?? "").trim().toLowerCase();
  if (WINTER_MODES.includes(mode)) return mode;
  throw new Error("Выберите один из режимов снега: off, light, normal, snowfall или blizzard.");
}

export function winterIntensity(value) {
  return WINTER_INTENSITIES[normalizeWinterMode(value)];
}

export function timestampMillis(value) {
  if (value && typeof value.toMillis === "function") return value.toMillis();
  if (value instanceof Date) return value.getTime();
  if (value && Number.isFinite(Number(value.seconds))) {
    return Number(value.seconds) * 1000 + Number(value.nanoseconds || 0) / 1e6;
  }
  const number = Number(value);
  return Number.isFinite(number) ? number : 0;
}

function assertTimeZone(timeZone) {
  const value = trimString(timeZone, 64) || "Europe/Samara";
  try {
    new Intl.DateTimeFormat("en", { timeZone: value }).format(0);
  } catch (_) {
    throw new Error("Укажите действительный часовой пояс IANA, например Europe/Samara.");
  }
  return value;
}

function dateForAdventDay(startYear, day) {
  const date = new Date(Date.UTC(startYear, 11, 20 + day - 1));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}-${String(date.getUTCDate()).padStart(2, "0")}`;
}

export function zonedMidnightMillis(dateString, timeZone) {
  const match = String(dateString).match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) throw new Error("Некорректная дата календаря.");
  const [, yearText, monthText, dayText] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const targetUtc = Date.UTC(year, month - 1, day);
  const check = new Date(targetUtc);
  if (check.getUTCFullYear() !== year || check.getUTCMonth() + 1 !== month || check.getUTCDate() !== day) {
    throw new Error("Некорректная дата календаря.");
  }
  const formatter = new Intl.DateTimeFormat("en-US", {
    timeZone: assertTimeZone(timeZone),
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
  let guess = targetUtc;
  for (let attempt = 0; attempt < 4; attempt += 1) {
    const parts = Object.fromEntries(formatter.formatToParts(new Date(guess)).map(({ type, value }) => [type, value]));
    const representedUtc = Date.UTC(
      Number(parts.year),
      Number(parts.month) - 1,
      Number(parts.day),
      Number(parts.hour),
      Number(parts.minute),
      Number(parts.second),
    );
    const difference = targetUtc - representedUtc;
    guess += difference;
    if (difference === 0) break;
  }
  return guess;
}

export function buildAdventConfig(raw, { timestampFromMillis = (value) => value } = {}) {
  if (!raw || typeof raw !== "object") throw new Error("Некорректные настройки календаря.");
  const startYear = Number(raw.seasonStartYear ?? raw.startYear ?? 2026);
  if (!Number.isInteger(startYear) || startYear < 2020 || startYear > 2100) {
    throw new Error("Год начала сезона должен быть от 2020 до 2100.");
  }
  const timezone = assertTimeZone(raw.timezone || "Europe/Samara");
  const sourceDays = Array.isArray(raw.days) ? raw.days : [];
  if (sourceDays.length !== DEFAULT_ADVENT_REWARDS.length) {
    throw new Error("В подарочном календаре должно быть ровно 17 дней.");
  }
  const dates = sourceDays.map((_, index) => dateForAdventDay(startYear, index + 1));
  if (new Set(dates).size !== dates.length) throw new Error("Даты календаря должны быть уникальными.");

  const days = sourceDays.map((source, index) => {
    const day = index + 1;
    if (!source || Number(source.day) !== day) throw new Error("Дни календаря должны идти по порядку от 1 до 17.");
    const type = String(source.type || "");
    if (!["balance", "spins"].includes(type)) {
      throw new Error(`Для дня ${day} доступны только награды балансом или прокрутками.`);
    }
    const amount = Number(source.amount);
    const maxAmount = type === "balance" ? 100000 : 100;
    if (!Number.isInteger(amount) || amount < 1 || amount > maxAmount) {
      throw new Error(`Проверьте количество награды в дне ${day}.`);
    }
    const wheelId = type === "spins" ? String(source.wheelId || "") : null;
    if (type === "spins" && !["wheel_paid_20", "wheel_ranks_basic"].includes(wheelId)) {
      throw new Error(`Для дня ${day} выберите доступное колесо.`);
    }
    const date = dates[index];
    const nextDate = dateForAdventDay(startYear, day + 1);
    const opensAtMillis = zonedMidnightMillis(date, timezone);
    const closesAtMillis = zonedMidnightMillis(nextDate, timezone);
    const fallbackTitle = type === "balance" ? `${amount} ₽ на баланс` : `${amount} прокрут. колеса`;
    return {
      day,
      date,
      opensAt: timestampFromMillis(opensAtMillis),
      closesAt: timestampFromMillis(closesAtMillis),
      title: trimString(source.title, 100) || fallbackTitle,
      type,
      amount,
      wheelId,
      enabled: source.enabled !== false,
      wide: [10, 12, 17].includes(day),
    };
  });
  return {
    enabled: raw.enabled === true,
    startYear,
    seasonStartYear: startYear,
    seasonStartDate: dates[0],
    seasonEndDate: dates[dates.length - 1],
    timezone,
    testMode: raw.testMode === true,
    days,
  };
}

export function createDefaultAdventConfig({ timestampFromMillis = (value) => value, startYear = 2026 } = {}) {
  const days = DEFAULT_ADVENT_REWARDS.map((reward, index) => ({
    day: index + 1,
    title: reward.title,
    type: reward.type,
    amount: reward.amount,
    ...(reward.wheelId ? { wheelId: reward.wheelId } : {}),
    enabled: true,
  }));
  return buildAdventConfig(
    {
      enabled: true,
      testMode: false,
      startYear,
      seasonStartYear: startYear,
      timezone: "Europe/Samara",
      days,
    },
    { timestampFromMillis },
  );
}

export function normalizeAdventConfig(raw) {
  const normalized = buildAdventConfig(raw, { timestampFromMillis: (value) => value });
  return {
    ...normalized,
    days: normalized.days.map((day, index) => ({
      ...day,
      opensAt: timestampMillis(raw.days[index].opensAt) || day.opensAt,
      closesAt: timestampMillis(raw.days[index].closesAt) || day.closesAt,
    })),
  };
}
