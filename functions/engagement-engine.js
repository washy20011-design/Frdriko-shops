import { timestampMillis } from "./wheel-engine.js";

export const STREAK_WINDOW_MS = 48 * 60 * 60 * 1000;
export const DAILY_STREAK_REWARDS = Object.freeze([
  Object.freeze({ day: 1, type: "balance", balance: 5, title: "+5 ₽ на баланс" }),
  Object.freeze({ day: 2, type: "balance", balance: 10, title: "+10 ₽ на баланс" }),
  Object.freeze({ day: 3, type: "spins", wheelId: "wheel_free", spins: 1, title: "1 бесплатный прокрут обычного колеса" }),
  Object.freeze({ day: 4, type: "balance", balance: 15, title: "+15 ₽ на баланс" }),
  Object.freeze({ day: 5, type: "promo", discount: 10, title: "Скидка 10% (промокод)" }),
  Object.freeze({ day: 6, type: "balance", balance: 25, title: "+25 ₽ на баланс" }),
  Object.freeze({ day: 7, type: "combined", balance: 30, wheelId: "wheel_paid_20", spins: 1, title: "1 прокрут Премиум-колеса + 30 ₽ на баланс" }),
]);

export function utcDateString(value) {
  const date = new Date(Number(value));
  if (!Number.isFinite(date.getTime())) throw new TypeError("A finite timestamp is required.");
  return date.toISOString().slice(0, 10);
}

export function resolveStreakClaimDay({ streakDays, lastStreakClaimDate, lastStreakClaimAt, now }) {
  const today = utcDateString(now);
  const lastDate = String(lastStreakClaimDate || "").slice(0, 10);
  if (lastDate === today) {
    return { alreadyClaimedToday: true, today, day: Math.max(0, Math.min(7, Math.floor(Number(streakDays) || 0))) };
  }

  let lastAt = timestampMillis(lastStreakClaimAt);
  if (!lastAt && /^\d{4}-\d{2}-\d{2}$/.test(lastDate)) {
    const parsed = Date.parse(`${lastDate}T12:00:00.000Z`);
    if (Number.isFinite(parsed)) lastAt = parsed;
  }
  const previousDay = Math.max(0, Math.min(7, Math.floor(Number(streakDays) || 0)));
  const reset = !lastDate || !lastAt || lastAt > now || now - lastAt > STREAK_WINDOW_MS;
  const day = reset || previousDay >= 7 ? 1 : Math.max(1, previousDay + 1);
  return { alreadyClaimedToday: false, reset, today, day };
}

export function streakReward(day) {
  const reward = DAILY_STREAK_REWARDS[Number(day) - 1];
  if (!reward) throw new RangeError("Streak day must be between 1 and 7.");
  return { ...reward };
}

export function referralRewardForCount(count) {
  const referralCount = Math.floor(Number(count));
  if (!Number.isSafeInteger(referralCount) || referralCount < 1) throw new RangeError("Referral count must be a positive integer.");
  if (referralCount === 1) return 25;
  if (referralCount === 2) return 50;
  if (referralCount === 3) return 100;
  if (referralCount === 4) return 200;
  return 250;
}
