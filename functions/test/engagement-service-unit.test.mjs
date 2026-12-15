import assert from "node:assert/strict";
import { Timestamp } from "firebase-admin/firestore";
import { createEngagementService } from "../engagement-service.js";

function cloneValue(value) {
  if (Array.isArray(value)) return value.map(cloneValue);
  if (value && typeof value === "object") {
    if (Object.getPrototypeOf(value) !== Object.prototype) return value;
    const result = {};
    for (const [key, item] of Object.entries(value)) result[key] = cloneValue(item);
    return result;
  }
  return value;
}

class FakeFirestore {
  documents = new Map();

  doc(path) {
    return { path: String(path).replace(/^\/+|\/+$/g, "") };
  }

  seed(path, value) {
    this.documents.set(path, cloneValue(value));
  }

  async runTransaction(callback) {
    const writes = [];
    const transaction = {
      get: async (ref) => {
        const value = this.documents.get(ref.path);
        return {
          exists: value !== undefined,
          data: () => value === undefined ? undefined : cloneValue(value),
        };
      },
      set: (ref, value, options = {}) => writes.push({ kind: "set", path: ref.path, value, merge: options.merge === true }),
      update: (ref, value) => writes.push({ kind: "update", path: ref.path, value }),
    };
    const result = await callback(transaction);
    for (const write of writes) {
      if (write.kind === "set") {
        const current = write.merge ? this.documents.get(write.path) || {} : {};
        this.documents.set(write.path, { ...cloneValue(current), ...cloneValue(write.value) });
      } else {
        const current = this.documents.get(write.path);
        if (!current) throw new Error(`Missing fake document: ${write.path}`);
        this.documents.set(write.path, { ...cloneValue(current), ...cloneValue(write.value) });
      }
    }
    return result;
  }
}

const day = 24 * 60 * 60 * 1000;
let now = Date.parse("2026-12-20T10:00:00.000Z");
let referralSequence = 0;
let promoSequence = 0;
const db = new FakeFirestore();
const service = createEngagementService({
  db,
  now: () => now,
  generateReferralCode: () => `FED-${String(++referralSequence).padStart(6, "0")}`,
  generatePromoCode: () => `STREAK${String(++promoSequence).padStart(10, "0")}`,
});

function makeProfile(uid, createdAt = now) {
  return {
    id: uid,
    role: "user",
    blocked: false,
    balance: 0,
    createdAt: Timestamp.fromMillis(createdAt),
    referralCode: "",
    referralCount: 0,
    referredUsers: [],
    referralEarned: 0,
    streakDays: 0,
    lastStreakClaimDate: "",
    lastStreakClaimAt: null,
    dailyStreakPromoCode: "",
    dailyStreakPromoExpiresAt: null,
    wheelBonusSpins: {},
  };
}

db.seed("users/inviter", makeProfile("inviter", now - day));
const inviter = await service.initializeReferral({ uid: "inviter" });
assert.match(inviter.referralCode, /^FED-[A-Z0-9]{6}$/);
assert.equal(db.documents.get(`referralCodes/${inviter.referralCode}`).uid, "inviter");
assert.equal((await service.initializeReferral({ uid: "inviter" })).referralCode, inviter.referralCode);

db.seed("users/invitee", makeProfile("invitee", now - 1_000));
const attributed = await service.initializeReferral({ uid: "invitee", body: { referralCode: inviter.referralCode } });
assert.equal(attributed.referralApplied, true);
assert.equal(attributed.rewardAmount, 25);
assert.equal(db.documents.get("users/inviter").balance, 25);
assert.equal(db.documents.get("users/inviter").referralCount, 1);
assert.equal((await service.initializeReferral({ uid: "invitee", body: { referralCode: inviter.referralCode } })).rewardAmount, 0);
assert.equal(db.documents.get("users/inviter").balance, 25, "retries cannot pay the same referral twice");

db.seed("users/streak", makeProfile("streak"));
let promoCode = "";
let promoExpiresAt = 0;
for (let dayNumber = 1; dayNumber <= 7; dayNumber += 1) {
  const claim = await service.claimDailyStreak({ uid: "streak" });
  assert.equal(claim.day, dayNumber);
  if (dayNumber === 5) {
    promoCode = claim.reward.promoCode;
    const promoId = Buffer.from(promoCode, "utf8").toString("base64url");
    const promo = db.documents.get(`promoCodes/${promoId}`);
    assert.equal(promo.assignedUserId, "streak");
    assert.equal(promo.amount, 10);
    promoExpiresAt = now + 30 * day;
    assert.equal(promo.expiresAt, promoExpiresAt);
  }
  now += day;
}
const streak = db.documents.get("users/streak");
assert.equal(streak.balance, 85);
assert.equal(streak.wheelBonusSpins.wheel_free, 1);
assert.equal(streak.wheelBonusSpins.wheel_paid_20, 1);
assert.equal(streak.dailyStreakPromoCode, promoCode);
assert.equal(streak.dailyStreakPromoExpiresAt, promoExpiresAt);

console.log("Engagement service unit tests passed: trusted referral creation and idempotent payout, seven daily rewards, assigned promo expiry, and bonus-spin credits.");
