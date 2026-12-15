import { randomInt as cryptoRandomInt } from "node:crypto";

export class WheelError extends Error {
  constructor(status, message, extra = {}) {
    super(message);
    this.name = "WheelError";
    this.status = status;
    Object.assign(this, extra);
  }
}

export function fail(status, message, extra) {
  throw new WheelError(status, message, extra);
}

export function timestampMillis(value) {
  if (value == null || value === "") return 0;
  if (typeof value?.toMillis === "function") return value.toMillis();
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? parsed : 0;
  }
  if (typeof value === "object" && Number.isFinite(Number(value.seconds))) {
    return Number(value.seconds) * 1000 + Math.floor(Number(value.nanoseconds || 0) / 1e6);
  }
  return 0;
}

export function safeNonnegativeInteger(value, fallback = 0, maximum = Number.MAX_SAFE_INTEGER) {
  const number = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(number) || number < 0) return fallback;
  return Math.min(maximum, Math.floor(number));
}

export function profileMap(value) {
  return value && typeof value === "object" && !Array.isArray(value) ? { ...value } : {};
}

export function normalizeWheelId(value) {
  const id = String(value ?? "").trim();
  if (!/^[A-Za-z0-9_-]{1,120}$/.test(id)) fail(400, "Укажите корректный wheelId.");
  return id;
}

export function validateSpinCount(value) {
  if (!Number.isInteger(value) || value < 1 || value > 20) {
    fail(400, "Количество вращений должно быть целым числом от 1 до 20.");
  }
  return value;
}

export function normalizeAccessMode(wheel, requestedKind = "") {
  const mode = String(wheel?.accessMode || "").toLowerCase();
  if (wheel?.legacyDualMode && requestedKind) {
    if (!["free", "paid"].includes(requestedKind)) fail(400, "Неизвестный тип попытки.");
    return requestedKind;
  }
  if (["free", "paid", "promo"].includes(mode)) return mode;
  return safeNonnegativeInteger(wheel?.price ?? wheel?.paidCost, 0) > 0 ? "paid" : "free";
}

export function assertWheelOpen(wheel, now) {
  if (!wheel || wheel.active === false || wheel.enabled === false || !(wheel.active === true || wheel.enabled === true)) {
    fail(404, "Активное колесо не найдено.");
  }
  const startsAt = timestampMillis(wheel.startsAt);
  const expiresAt = timestampMillis(wheel.expiresAt);
  if (wheel.durationType === "temporary" && !expiresAt) fail(409, "У временного колеса не настроена дата окончания.");
  if (wheel.durationType === "temporary" && now >= expiresAt) {
    fail(410, "Время действия этого колеса закончилось.");
  }
  if (startsAt && now < startsAt) fail(409, "Событие ещё не началось.");
  return { startsAt, expiresAt };
}

export function prepareSpin({ wheel, user, wheelId, count, now, requestedKind = "" }) {
  assertWheelOpen(wheel, now);
  const accessMode = normalizeAccessMode(wheel, requestedKind);
  const cooldownSeconds = Math.max(0, Math.min(31_536_000, safeNonnegativeInteger(
    wheel.cooldownSeconds ?? Number(wheel.cooldownHours || 0) * 3600,
    0,
  )));
  const cooldownMs = cooldownSeconds * 1000;
  const usageMap = profileMap(user.wheelUsage);
  const previousUsage = usageMap[wheelId] && typeof usageMap[wheelId] === "object" ? usageMap[wheelId] : {};
  const lastSpinAt = safeNonnegativeInteger(previousUsage.lastSpinAt, 0);
  const currentNextSpinAt = cooldownMs && lastSpinAt ? lastSpinAt + cooldownMs : 0;
  const bonusSpins = profileMap(user.wheelBonusSpins);
  const promoSpins = profileMap(user.wheelPromoSpins);
  const remainingBonusBefore = safeNonnegativeInteger(bonusSpins[wheelId], 0, 1_000_000_000);
  const remainingPromoBefore = safeNonnegativeInteger(promoSpins[wheelId], 0, 1_000_000_000);
  const bonusCanBypassFreeCooldown = accessMode === "free" && remainingBonusBefore > 0;
  if (count > 1 && cooldownSeconds > 0) {
    fail(400, accessMode === "free"
      ? "Бесплатное колесо с перезарядкой можно крутить по 1 разу."
      : "Колесо с перезарядкой можно крутить по 1 разу.");
  }
  if (currentNextSpinAt > now && !bonusCanBypassFreeCooldown) {
    fail(429, "Колесо пока на перезарядке.", { nextSpinAt: currentNextSpinAt });
  }
  if (accessMode === "free" && !wheel.legacyDualMode && count > 1) {
    fail(400, "Бесплатное колесо можно крутить по 1 разу.");
  }
  const rawBalance = Number(user.balance ?? 0);
  if (!Number.isFinite(rawBalance) || rawBalance < 0 || rawBalance > Number.MAX_SAFE_INTEGER) {
    fail(409, "Баланс аккаунта содержит некорректные данные.");
  }
  const initialBalance = Math.floor(rawBalance);
  let bonusUsed = 0;
  let totalCost = 0;
  let balanceAfterCost = initialBalance;
  let remainingBonusSpins = remainingBonusBefore;
  let remainingPromoSpins = remainingPromoBefore;
  let nextFreeUsage = null;

  if (accessMode === "promo") {
    if (remainingPromoBefore < count) {
      fail(409, `Недостаточно промо-вращений: нужно ${count}, доступно ${remainingPromoBefore}.`);
    }
    remainingPromoSpins -= count;
  } else if (accessMode === "free") {
    bonusUsed = Math.min(count, remainingBonusBefore);
    remainingBonusSpins -= bonusUsed;
    if (wheel.legacyDualMode && bonusUsed < count) {
      const freeLimit = Math.max(0, Math.min(100, safeNonnegativeInteger(wheel.freeAttempts, 1)));
      const utcDate = new Date(now).toISOString().slice(0, 10);
      const freeUsed = previousUsage.freeDate === utcDate ? safeNonnegativeInteger(previousUsage.freeUsed, 0) : 0;
      const regularFreeSpins = count - bonusUsed;
      if (freeUsed + regularFreeSpins > freeLimit) fail(409, "Бесплатные попытки на сегодня закончились.");
      nextFreeUsage = { freeDate: utcDate, freeUsed: freeUsed + regularFreeSpins };
    }
  } else {
    const price = safeNonnegativeInteger(wheel.price ?? wheel.paidCost, 0, 1_000_000);
    if (price <= 0) fail(400, "Платная попытка не настроена.");
    bonusUsed = Math.min(count, remainingBonusBefore);
    totalCost = price * (count - bonusUsed);
    if (!Number.isSafeInteger(totalCost)) fail(400, "Некорректная стоимость серии вращений.");
    if (initialBalance < totalCost) {
      fail(409, `Недостаточно средств для ${count} вращений (нужно ${totalCost} ₽).`);
    }
    balanceAfterCost = initialBalance - totalCost;
    remainingBonusSpins -= bonusUsed;
  }

  const preserveCooldownForBonus = accessMode === "free" && bonusUsed > 0;
  const nextSpinAt = preserveCooldownForBonus
    ? currentNextSpinAt
    : cooldownMs
      ? now + cooldownMs
      : 0;
  usageMap[wheelId] = {
    ...previousUsage,
    lastSpinAt: preserveCooldownForBonus ? lastSpinAt : now,
    nextSpinAt,
    ...(nextFreeUsage || {}),
  };
  return {
    accessMode,
    initialBalance,
    balanceAfterCost,
    totalCost,
    bonusUsed,
    remainingBonusSpins,
    remainingPromoSpins,
    cooldownMs,
    nextSpinAt,
    usageMap,
  };
}

export function chooseWeightedSector(sectors, randomInt = cryptoRandomInt) {
  if (!Array.isArray(sectors) || sectors.length < 2 || sectors.length > 24) {
    fail(409, "Колесо настроено некорректно.");
  }
  const weights = sectors.map((sector) => {
    const weight = Number(sector?.weight);
    if (!Number.isFinite(weight) || weight <= 0 || weight > 100_000) fail(409, "Колесо настроено некорректно.");
    return Math.max(1, Math.round(weight * 1000));
  });
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  if (!Number.isSafeInteger(total) || total <= 0 || total >= 2 ** 48) fail(409, "Колесо настроено некорректно.");
  let ticket;
  try {
    ticket = randomInt(total);
  } catch (_) {
    fail(500, "Не удалось определить результат вращения.");
  }
  if (!Number.isInteger(ticket) || ticket < 0 || ticket >= total) fail(500, "Не удалось определить результат вращения.");
  for (let index = 0; index < weights.length; index++) {
    if (ticket < weights[index]) return index;
    ticket -= weights[index];
  }
  return weights.length - 1;
}

export function publicWheelSector(sector) {
  return {
    id: String(sector?.id || ""),
    label: String(sector?.label || "Приз"),
    weight: Number(sector?.weight) || 0,
    color: String(sector?.color || "#6D28D9"),
    textColor: String(sector?.textColor || "#ffffff"),
    image: String(sector?.image || ""),
    prizeType: String(sector?.prizeType || "nothing"),
  };
}
