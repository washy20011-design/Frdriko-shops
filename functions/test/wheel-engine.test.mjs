import assert from "node:assert/strict";
import {
  WheelError,
  chooseWeightedSector,
  prepareSpin,
  validateSpinCount,
} from "../wheel-engine.js";

for (const count of [1, 2, 20]) assert.equal(validateSpinCount(count), count);
for (const count of [0, 21, 1.5, "1", true]) {
  assert.throws(() => validateSpinCount(count), WheelError);
}

const paidWheel = { id: "premium", active: true, accessMode: "paid", price: 20, cooldownSeconds: 0 };
const plan = prepareSpin({
  wheel: paidWheel,
  user: { balance: 50, wheelBonusSpins: { premium: 2 } },
  wheelId: "premium",
  count: 3,
  now: 1_000,
});
assert.equal(plan.bonusUsed, 2, "Advent bonus spins are spent before the profile balance");
assert.equal(plan.totalCost, 20, "only the remaining paid spin is charged");
assert.equal(plan.balanceAfterCost, 30);
assert.equal(plan.remainingBonusSpins, 0);

assert.throws(() => prepareSpin({
  wheel: paidWheel,
  user: { balance: 19, wheelBonusSpins: {} },
  wheelId: "premium",
  count: 1,
  now: 1_000,
}), (error) => error instanceof WheelError && error.status === 409);

assert.throws(() => prepareSpin({
  wheel: { ...paidWheel, cooldownSeconds: 60 },
  user: { balance: 100, wheelUsage: { premium: { lastSpinAt: 10_000 } } },
  wheelId: "premium",
  count: 1,
  now: 20_000,
}), (error) => error instanceof WheelError && error.status === 429 && error.nextSpinAt === 70_000);

const promoPlan = prepareSpin({
  wheel: { id: "promo", active: true, accessMode: "promo", cooldownSeconds: 0 },
  user: { wheelPromoSpins: { promo: 3 } },
  wheelId: "promo",
  count: 2,
  now: 1_000,
});
assert.equal(promoPlan.remainingPromoSpins, 1);

const freePlan = prepareSpin({
  wheel: { id: "free", active: true, accessMode: "free", cooldownSeconds: 86_400 },
  user: {},
  wheelId: "free",
  count: 1,
  now: 1_000,
});
assert.equal(freePlan.nextSpinAt, 86_401_000);
const freeBonusPlan = prepareSpin({
  wheel: { id: "free", active: true, accessMode: "free", cooldownSeconds: 60 },
  user: {
    wheelBonusSpins: { free: 2 },
    wheelUsage: { free: { lastSpinAt: 90_000, nextSpinAt: 150_000 } },
  },
  wheelId: "free",
  count: 1,
  now: 100_000,
});
assert.equal(freeBonusPlan.bonusUsed, 1, "a free-wheel bonus can bypass the active cooldown");
assert.equal(freeBonusPlan.remainingBonusSpins, 1, "only the spent bonus attempt is removed");
assert.equal(freeBonusPlan.usageMap.free.lastSpinAt, 90_000, "a bonus spin does not reset the ordinary cooldown");
assert.equal(freeBonusPlan.nextSpinAt, 150_000, "the original cooldown deadline is preserved");
assert.throws(() => prepareSpin({
  wheel: { id: "free", active: true, accessMode: "free", cooldownSeconds: 0 },
  user: {},
  wheelId: "free",
  count: 2,
  now: 1_000,
}), (error) => error instanceof WheelError && error.status === 400);

const sectors = [
  { id: "common", weight: 9 },
  { id: "rare", weight: 1 },
];
assert.equal(chooseWeightedSector(sectors, () => 0), 0);
assert.equal(chooseWeightedSector(sectors, (max) => max - 1), 1);
assert.throws(() => chooseWeightedSector([{ weight: 0 }, { weight: 1 }]), WheelError);

console.log("Wheel engine tests passed: input limits, bonus-first charging, promo/free tries, cooldowns, and weighted outcomes.");
