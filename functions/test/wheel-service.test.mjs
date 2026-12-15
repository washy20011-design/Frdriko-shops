import assert from "node:assert/strict";
import { deleteApp, initializeApp } from "firebase-admin/app";
import { getFirestore } from "firebase-admin/firestore";
import { WheelError } from "../wheel-engine.js";
import { createWheelService } from "../wheel-service.js";

assert.ok(process.env.FIRESTORE_EMULATOR_HOST, "Refusing to run wheel integration tests without the Firestore Emulator");
const PROJECT_ID = "demo-fedriko-shops";
const now = 1_800_000_000_000;
const app = initializeApp({ projectId: PROJECT_ID }, `wheel-service-test-${process.pid}`);
const db = getFirestore(app);
let promoSequence = 0;
const service = createWheelService({
  db,
  now: () => now,
  randomInt: () => 0,
  generatePromoCode: () => `WHEEL${String(++promoSequence).padStart(10, "0")}`,
});

const wheel = (id, accessMode, additions = {}) => ({
  id,
  title: id,
  active: true,
  enabled: true,
  accessMode,
  paidCost: accessMode === "paid" ? 20 : 0,
  price: accessMode === "paid" ? 20 : 0,
  cooldownSeconds: 0,
  durationType: "permanent",
  sectors: [
    { id: "win", label: "10 ₽ на баланс", weight: 1, prizeType: "balance", prizeValue: 10, color: "#14C765", textColor: "#fff" },
    { id: "empty", label: "Ничего", weight: 1, prizeType: "nothing", prizeValue: 0, color: "#E3262E", textColor: "#fff" },
  ],
  ...additions,
});

try {
  await db.doc("config/store").set({
    wheels: [
      wheel("wheel_test_paid", "paid"),
      wheel("wheel_test_promo", "promo", {
        accessPromoCodes: [{ code: "PROMO-123", spins: 2, maxActivations: 1 }],
      }),
      wheel("wheel_test_concurrent", "paid", {
        paidCost: 10,
        price: 10,
        sectors: [{ id: "empty", label: "Ничего", weight: 1, prizeType: "nothing", prizeValue: 0, color: "#E3262E", textColor: "#fff" }],
      }),
      wheel("wheel_test_free", "free", { cooldownSeconds: 60 }),
    ],
    ranks: [
      { id: "bronze", title: "Bronze", discount: 8, limitPerMonth: 3, status: "active" },
      { id: "silver", title: "Silver", discount: 15, limitPerMonth: 3, status: "active" },
    ],
    products: [{ id: "skins", title: "Скины" }],
    promos: [],
  });
  await Promise.all([
    db.doc("users/wheel_user").set({ role: "user", balance: 100, wheelBonusSpins: { wheel_test_paid: 1 }, rank: "none" }),
    db.doc("users/promo_user").set({ role: "user", balance: 0, rank: "none" }),
    db.doc("users/promo_other").set({ role: "user", balance: 0, rank: "none" }),
    db.doc("users/concurrent_user").set({ role: "user", balance: 0, wheelBonusSpins: { wheel_test_concurrent: 1 }, rank: "none" }),
    db.doc("users/free_user").set({ role: "user", balance: 0, rank: "none" }),
    db.doc("users/free_bonus_user").set({
      role: "user", balance: 0, rank: "none", wheelBonusSpins: { wheel_test_free: 1 },
      wheelUsage: { wheel_test_free: { lastSpinAt: now - 10_000, nextSpinAt: now + 50_000 } },
    }),
  ]);

  const paidResult = await service.spin({
    uid: "wheel_user",
    body: { wheelId: "wheel_test_paid", count: 2 },
  });
  assert.equal(paidResult.success, true);
  assert.equal(paidResult.totalCost, 20, "the bonus attempt is consumed before charging the profile balance");
  assert.equal(paidResult.balanceAfterCost, 80);
  assert.equal(paidResult.balance, 100, "the selected balance prize is credited in the same transaction");
  assert.equal(paidResult.remainingBonusSpins, 0);
  assert.equal(paidResult.spins.length, 2);
  const paidProfile = (await db.doc("users/wheel_user").get()).data();
  assert.equal(paidProfile.balance, 100);
  assert.equal(paidProfile.wheelBonusSpins.wheel_test_paid, 0);
  assert.equal(paidProfile.wheelSpinHistory.length, 2);

  const unlockResult = await service.unlock({
    uid: "promo_user",
    body: { wheelId: "wheel_test_promo", code: "promo-123" },
  });
  assert.equal(unlockResult.remaining, 2);
  await assert.rejects(
    service.unlock({ uid: "promo_user", body: { wheelId: "wheel_test_promo", code: "PROMO-123" } }),
    (error) => error instanceof WheelError && error.status === 409,
  );
  await assert.rejects(
    service.unlock({ uid: "promo_other", body: { wheelId: "wheel_test_promo", code: "PROMO-123" } }),
    (error) => error instanceof WheelError && error.status === 409,
  );
  const promoResult = await service.spin({ uid: "promo_user", body: { wheelId: "wheel_test_promo", count: 2 } });
  assert.equal(promoResult.totalCost, 0);
  assert.equal(promoResult.remainingPromoSpins, 0);
  assert.equal((await db.doc("users/promo_user").get()).data().wheelPromoSpins.wheel_test_promo, 0);

  const freeBonusResult = await service.spin({ uid: "free_bonus_user", body: { wheelId: "wheel_test_free", count: 1 } });
  assert.equal(freeBonusResult.remainingBonusSpins, 0, "a free-wheel bonus can be used during the ordinary cooldown");
  assert.equal(freeBonusResult.nextSpinAt, now + 50_000, "the bonus spin preserves the active ordinary cooldown");
  const freeBonusProfile = (await db.doc("users/free_bonus_user").get()).data();
  assert.equal(freeBonusProfile.wheelBonusSpins.wheel_test_free, 0);
  assert.equal(freeBonusProfile.wheelUsage.wheel_test_free.lastSpinAt, now - 10_000);
  await assert.rejects(
    service.spin({ uid: "free_bonus_user", body: { wheelId: "wheel_test_free", count: 1 } }),
    (error) => error instanceof WheelError && error.status === 429,
  );

  const freeResult = await service.spin({ uid: "free_user", body: { wheelId: "wheel_test_free", count: 1 } });
  assert.equal(freeResult.nextSpinAt, now + 60_000);
  await assert.rejects(
    service.spin({ uid: "free_user", body: { wheelId: "wheel_test_free", count: 1 } }),
    (error) => error instanceof WheelError && error.status === 429,
  );

  const concurrent = await Promise.allSettled([
    service.spin({ uid: "concurrent_user", body: { wheelId: "wheel_test_concurrent", count: 1 } }),
    service.spin({ uid: "concurrent_user", body: { wheelId: "wheel_test_concurrent", count: 1 } }),
  ]);
  const concurrentOutcomes = concurrent.map((result) => result.status === "fulfilled"
    ? { status: result.status, totalCost: result.value.totalCost, remainingBonusSpins: result.value.remainingBonusSpins }
    : { status: result.status, errorStatus: result.reason?.status, code: result.reason?.code, message: result.reason?.message });
  assert.equal(
    concurrent.filter((result) => result.status === "fulfilled").length,
    1,
    `concurrent requests cannot spend one bonus attempt twice: ${JSON.stringify(concurrentOutcomes)}`,
  );
  assert.equal(concurrent.filter((result) => result.status === "rejected" && result.reason?.status === 409).length, 1);
  assert.equal((await db.doc("users/concurrent_user").get()).data().wheelBonusSpins.wheel_test_concurrent, 0);

  console.log("Wheel Firestore integration tests passed: profile payouts, bonus/promo consumption, cooldown, and concurrent double-spend prevention.");
} finally {
  await deleteApp(app);
}
