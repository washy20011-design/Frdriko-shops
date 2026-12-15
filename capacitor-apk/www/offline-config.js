export const WINTER_MODES = Object.freeze(["off", "light", "normal", "snowfall", "blizzard"]);
export const WINTER_INTENSITIES = Object.freeze({
  off: 0,
  light: 1,
  normal: 2,
  snowfall: 3,
  blizzard: 4,
});

const DEFAULT_ADVENT_REWARDS = Object.freeze([
  { type: "balance", amount: 20, title: "+20 ₽ на баланс", icon: "star", tone: "burgundy" },
  { type: "balance", amount: 10, title: "+10 ₽ на баланс", icon: "star", tone: "amber" },
  { type: "credit", amount: 1, creditType: "skins", title: "Бесплатный скин", icon: "tickets", tone: "blue" },
  { type: "credit", amount: 1, creditType: "avatars", title: "Бесплатная аватарка", icon: "mittens", tone: "teal" },
  { type: "spins", amount: 1, wheelId: "wheel_paid_20", title: "Прокрут Премиум", icon: "sparkle", tone: "purple" },
  { type: "spins", amount: 1, wheelId: "wheel_ranks_basic", title: "Прокрут колеса званий", icon: "gingerbread", tone: "ice" },
  { type: "balance", amount: 15, title: "+15 ₽ на баланс", icon: "star", tone: "emerald" },
  { type: "credit", amount: 2, creditType: "skins", title: "2 бесплатных скина", icon: "gift", tone: "navy" },
  { type: "credit", amount: 3, creditType: "avatars", title: "3 бесплатные аватарки", icon: "bell", tone: "gold" },
  { type: "spins", amount: 2, wheelId: "wheel_paid_20", title: "2 прокрута Премиум", icon: "santa", tone: "green" },
  { type: "rank", amount: 3, rankId: "silver", title: "Fedriko Status на 3 дня", icon: "star", tone: "purple" },
  { type: "balance", amount: 5, title: "+5 ₽ на баланс", icon: "calendar", tone: "fireworks" },
  { type: "credit", amount: 1, creditType: "packs", title: "Бесплатный ресурс-пак", icon: "pack", tone: "red" },
  { type: "discount", amount: 15, title: "Скидка 15% на следующую покупку", icon: "sparkle", tone: "turquoise" },
  { type: "credit", amount: 1, creditType: "skins", title: "Бесплатный скин", icon: "tickets", tone: "green" },
  { type: "disabled", amount: 0, title: "Награда дня 16 — настройте в панели", icon: "star", tone: "wine" },
  { type: "disabled", amount: 0, title: "Награда дня 17 — настройте в панели", icon: "gift", tone: "orange" },
]);

const ADVENT_DAY_TONES = Object.freeze([
  "burgundy", "amber", "blue", "teal", "purple", "ice", "emerald", "navy", "gold",
  "green", "plum", "fireworks", "red", "turquoise", "mint", "wine", "orange",
]);
const ADVENT_REWARD_TYPES = Object.freeze(["balance", "credit", "spins", "rank", "discount", "disabled"]);
const ADVENT_CREDIT_TYPES = Object.freeze(["skins", "avatars", "packs"]);
const ADVENT_RANK_IDS = Object.freeze(["bronze", "silver", "gold", "diamond", "platinum"]);
const ADVENT_ICON_TYPES = Object.freeze([
  "star", "card", "status", "tickets", "mittens", "sparkle", "gingerbread", "gift", "bell", "santa", "calendar", "pack",
]);

function defaultAdventIcon(type) {
  if (type === "balance" || type === "spins" || type === "rank") return "star";
  if (type === "credit") return "gift";
  return "star";
}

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
    if (!ADVENT_REWARD_TYPES.includes(type) || (type === "disabled" && day <= 15)) {
      throw new Error(`Для дня ${day} выберите поддерживаемый тип награды.`);
    }
    const amount = type === "disabled" ? 0 : Number(type === "discount" ? (source.amount ?? source.percent) : source.amount);
    const maxAmount = {
      balance: 100000,
      credit: 100,
      spins: 100,
      rank: 365,
      discount: 100,
      disabled: 0,
    }[type];
    if (type !== "disabled" && (!Number.isInteger(amount) || amount < 1 || amount > maxAmount)) {
      throw new Error(`Проверьте количество награды в дне ${day}.`);
    }

    const wheelId = type === "spins" ? String(source.wheelId || "") : null;
    if (type === "spins" && !["wheel_paid_20", "wheel_ranks_basic"].includes(wheelId)) {
      throw new Error(`Для дня ${day} выберите доступное колесо.`);
    }
    const creditType = type === "credit" ? String(source.creditType || "") : null;
    if (type === "credit" && !ADVENT_CREDIT_TYPES.includes(creditType)) {
      throw new Error(`Для дня ${day} выберите тип бесплатного товара.`);
    }
    const rankId = type === "rank" ? String(source.rankId || "") : null;
    if (type === "rank" && !ADVENT_RANK_IDS.includes(rankId)) {
      throw new Error(`Для дня ${day} выберите доступное звание.`);
    }
    const icon = trimString(source.icon, 16) || defaultAdventIcon(type);
    if (!ADVENT_ICON_TYPES.includes(icon)) throw new Error(`Для дня ${day} выберите доступную иконку.`);

    const date = dates[index];
    const nextDate = dateForAdventDay(startYear, day + 1);
    const opensAtMillis = zonedMidnightMillis(date, timezone);
    const closesAtMillis = zonedMidnightMillis(nextDate, timezone);
    const fallbackTitle = type === "balance"
      ? `${amount} ₽ на баланс`
      : type === "spins"
        ? `${amount} прокрут. колеса`
        : type === "credit"
          ? `Бесплатный товар: ${creditType}`
          : type === "rank"
            ? `Звание ${rankId} на ${amount} дн.`
            : type === "discount"
              ? `Скидка ${amount}% на следующую покупку`
              : `Награда дня ${day} — настройте в панели`;
    return {
      day,
      date,
      opensAt: timestampFromMillis(opensAtMillis),
      closesAt: timestampFromMillis(closesAtMillis),
      title: trimString(source.title, 100) || fallbackTitle,
      type,
      amount,
      ...(type === "discount" ? { percent: amount } : {}),
      wheelId,
      creditType,
      rankId,
      icon,
      tone: ADVENT_DAY_TONES[index],
      enabled: source.enabled !== false,
      claimable: type !== "disabled",
      wide: [6, 10, 12, 14].includes(day),
      tall: day === 11,
      feature: day === 12,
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
    ...(reward.creditType ? { creditType: reward.creditType } : {}),
    ...(reward.rankId ? { rankId: reward.rankId } : {}),
    icon: reward.icon,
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

export function tryNormalizeAdventConfig(raw) {
  if (!raw || typeof raw !== "object" || !Array.isArray(raw.days) || raw.days.length === 0) return null;
  try {
    return normalizeAdventConfig(raw);
  } catch (_) {
    return null;
  }
}
