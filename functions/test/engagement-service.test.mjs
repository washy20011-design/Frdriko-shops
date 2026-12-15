import assert from "node:assert/strict";
import { deleteApp, initializeApp } from "firebase-admin/app";
import { getFirestore, Timestamp } from "firebase-admin/firestore";
import { createEngagementService } from "../engagement-service.js";

assert.ok(process.env.FIRESTORE_EMULATOR_HOST, "Refusing to run engagement integration tests without the Firestore Emulator");
const PROJECT_ID = "demo-fedriko-shops";
let now = Date.parse("2026-12-20T10:00:00.000Z");
const day = 24 * 60 * 60 * 1000;
const app = initializeApp({ projectId: PROJECT_ID }, `engagement-service-test-${process.pid}`);
const db = getFirestore(app);
const prefix = `engagement_${process.pid}_`;
let referralSequence = 0;
let promoSequence = 0;
const service = createEngagementService({
  db,
  now: () => now,
  generateReferralCode: () => `FED-${String(++referralSequence).padStart(6, "0")}`,
  generatePromoCode: () => `STREAK${String(++promoSequence).padStart(10, "0")}`,
});

function profile(uid, { createdAt = now, balance = 0, blocked = false, role = "user" } = {}) {
  return {
    id: uid,
    role,
    blocked,
    balance,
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

function userRef(key) {
  return db.doc(`users/${prefix}${key}`);
}
function expectedStatus(status) {
  return (error) => error?.status === status;
}

try {
  const inviterId = `${prefix}inviter`;
  await userRef("inviter").set(profile(inviterId, { createdAt: now - day }));
  const inviterInit = await service.initializeReferral({ uid: inviterId });
  assert.match(inviterInit.referralCode, /^FED-[A-Z0-9]{6}$/);
  assert.equal((await db.doc(`referralCodes/${inviterInit.referralCode}`).get()).data().uid, inviterId);

  const repeatInit = await service.initializeReferral({ uid: inviterId });
  assert.equal(repeatInit.referralCode, inviterInit.referralCode, "referral initialization is idempotent");
  assert.equal((await userRef("inviter").get()).data().referralCount, 0);

  const payoutSteps = [25, 50, 100, 200, 250, 250];
  for (let index = 1; index <= payoutSteps.length; index += 1) {
    const key = `invitee_${index}`;
    const uid = `${prefix}${key}`;
    await userRef(key).set(profile(uid, { createdAt: now - 60_000 }));
    const attributed = await service.initializeReferral({ uid, body: { referralCode: inviterInit.referralCode.toLowerCase() } });
    assert.equal(attributed.referralApplied, true, `invitee ${index} is attributed`);
    assert.equal(attributed.rewardAmount, payoutSteps[index - 1], `invitee ${index} uses the configured payout step`);
    const duplicate = await service.initializeReferral({ uid, body: { referralCode: inviterInit.referralCode } });
    assert.equal(duplicate.rewardAmount, 0, "retrying attribution cannot pay the inviter twice");
  }
  const inviter = (await userRef("inviter").get()).data();
  assert.equal(inviter.referralCount, 6);
  assert.equal(inviter.referredUsers.length, 6);
  assert.equal(inviter.referralEarned, 875);
  assert.equal(inviter.balance, 875, "referral credits are applied to the inviter atomically");

  const selfId = `${prefix}self`;
  await userRef("self").set(profile(selfId, { createdAt: now - 1_000 }));
  const selfInit = await service.initializeReferral({ uid: selfId });
  const selfAttempt = await service.initializeReferral({ uid: selfId, body: { referralCode: selfInit.referralCode } });
  assert.equal(selfAttempt.referralApplied, false);
  assert.match(selfAttempt.referralMessage, /собственный/i);
  assert.equal((await userRef("self").get()).data().referralCount, 0);

  const unknownId = `${prefix}unknown`;
  await userRef("unknown").set(profile(unknownId, { createdAt: now - 1_000 }));
  const unknown = await service.initializeReferral({ uid: unknownId, body: { referralCode: "FED-XYZ987" } });
  assert.equal(unknown.referralApplied, false);
  assert.match(unknown.referralMessage, /не найден|истёк/i);
  assert.equal((await userRef("inviter").get()).data().referralCount, 6);

  const expiredId = `${prefix}expired`;
  await userRef("expired").set(profile(expiredId, { createdAt: now - 49 * 60 * 60 * 1000 }));
  const expired = await service.initializeReferral({ uid: expiredId, body: { referralCode: inviterInit.referralCode } });
  assert.equal(expired.referralApplied, false);
  assert.equal((await userRef("inviter").get()).data().referralCount, 6);

  const blockedId = `${prefix}blocked`;
  await userRef("blocked").set(profile(blockedId, { blocked: true }));
  await assert.rejects(service.initializeReferral({ uid: blockedId }), expectedStatus(403));

  const streakId = `${prefix}streak`;
  await userRef("streak").set(profile(streakId));
  const rewards = [5, 10, 0, 15, 0, 25, 30];
  let lastPromoCode = "";
  for (let dayNumber = 1; dayNumber <= 7; dayNumber += 1) {
    const claim = await service.claimDailyStreak({ uid: streakId });
    assert.equal(claim.day, dayNumber);
    assert.equal(claim.state.streakDays, dayNumber);
    assert.equal(claim.state.lastStreakClaimDate, new Date(now).toISOString().slice(0, 10));
    if (dayNumber === 1) {
      await assert.rejects(service.claimDailyStreak({ uid: streakId }), expectedStatus(409));
    }
    if (dayNumber === 5) {
      lastPromoCode = claim.reward.promoCode;
      assert.match(lastPromoCode, /^STREAK[A-F0-9]+$/);
      const promoId = Buffer.from(lastPromoCode, "utf8").toString("base64url");
      const promo = (await db.doc(`promoCodes/${promoId}`).get()).data();
      assert.equal(promo.assignedUserId, streakId);
      assert.equal(promo.public, false);
      assert.equal(promo.type, "discount");
      assert.equal(promo.amount, 10);
      assert.equal(promo.maxUses, 1);
      assert.equal(promo.expiresAt, now + 30 * day);
      assert.equal(claim.state.dailyStreakPromoCode, lastPromoCode);
      assert.equal(claim.state.dailyStreakPromoExpiresAt, promo.expiresAt);
    }
    now += day;
  }
  const streakProfile = (await userRef("streak").get()).data();
  assert.equal(streakProfile.balance, rewards.reduce((sum, value) => sum + value, 0));
  assert.equal(streakProfile.wheelBonusSpins.wheel_free, 1, "day three awards a bonus free-wheel spin");
  assert.equal(streakProfile.wheelBonusSpins.wheel_paid_20, 1, "day seven awards a premium-wheel spin");
  assert.equal(streakProfile.dailyStreakPromoCode, lastPromoCode, "later claims retain the live personal promo code");

  now += day;
  const nextCycle = await service.claimDailyStreak({ uid: streakId });
  assert.equal(nextCycle.day, 1, "a completed seven-day series starts a new cycle");

  const gapId = `${prefix}gap`;
  await userRef("gap").set(profile(gapId));
  assert.equal((await service.claimDailyStreak({ uid: gapId })).day, 1);
  now += 49 * 60 * 60 * 1000;
  assert.equal((await service.claimDailyStreak({ uid: gapId })).day, 1, "a gap over 48 hours resets the streak");

  const concurrentId = `${prefix}concurrent`;
  await userRef("concurrent").set(profile(concurrentId));
  const concurrent = await Promise.allSettled([
    service.claimDailyStreak({ uid: concurrentId }),
    service.claimDailyStreak({ uid: concurrentId }),
  ]);
  assert.equal(concurrent.filter((result) => result.status === "fulfilled").length, 1);
  assert.equal(concurrent.filter((result) => result.status === "rejected" && result.reason?.status === 409).length, 1,
    "concurrent claims cannot issue duplicate daily rewards");
  assert.equal((await userRef("concurrent").get()).data().balance, 5);

  console.log("Engagement Firestore integration tests passed: idempotent referral codes and payouts, registration-window/self-referral checks, atomic daily rewards, promo ownership/expiry, streak cycling, and concurrent claim protection.");
} finally {
  await deleteApp(app);
}
