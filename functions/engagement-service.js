import { randomBytes } from "node:crypto";
import { FieldValue, Timestamp } from "firebase-admin/firestore";
import { fail, profileMap, safeNonnegativeInteger, timestampMillis } from "./wheel-engine.js";
import {
  referralRewardForCount,
  resolveStreakClaimDay,
  streakReward,
} from "./engagement-engine.js";

const REFERRAL_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const REFERRAL_REGISTRATION_WINDOW_MS = 48 * 60 * 60 * 1000;
const STREAK_PROMO_LIFETIME_MS = 30 * 24 * 60 * 60 * 1000;

class CodeCollisionError extends Error {
  constructor(kind) {
    super(`${kind} collision`);
    this.code = "engagement/code-collision";
  }
}

function makeReferralCode(randomBytesFn) {
  const bytes = randomBytesFn(6);
  let suffix = "";
  for (const value of bytes) suffix += REFERRAL_CODE_ALPHABET[value % REFERRAL_CODE_ALPHABET.length];
  return `FED-${suffix}`;
}

function makeStreakPromoCode(randomBytesFn) {
  return `STREAK${randomBytesFn(5).toString("hex").toUpperCase()}`;
}

function promoDocumentId(code) {
  return Buffer.from(String(code || "").trim().toUpperCase(), "utf8").toString("base64url");
}

function safeReferralCount(value, fallback = 0) {
  return safeNonnegativeInteger(value, fallback, 1_000_000_000);
}

function validReferralCode(value) {
  const code = String(value || "").trim().toUpperCase();
  return /^FED-[A-Z0-9]{6}$/.test(code) ? code : "";
}

function safeBalance(profile) {
  const value = Number(profile?.balance ?? 0);
  if (!Number.isFinite(value) || value < 0 || value > Number.MAX_SAFE_INTEGER) {
    fail(409, "Баланс аккаунта содержит некорректные данные.");
  }
  return Math.floor(value);
}

function incrementWheelBonus(profile, wheelId, count) {
  const bonuses = profileMap(profile.wheelBonusSpins);
  const previous = safeNonnegativeInteger(bonuses[wheelId], 0, 1_000_000_000);
  const next = previous + count;
  if (!Number.isSafeInteger(next)) fail(409, "Количество бонусных прокрутов превышает допустимое значение.");
  bonuses[wheelId] = next;
  return bonuses;
}

function referralProfileState(profile, uid) {
  return {
    id: uid,
    balance: safeBalance(profile),
    referralCode: String(profile.referralCode || ""),
    referralCount: safeReferralCount(profile.referralCount),
    referralEarned: safeReferralCount(profile.referralEarned),
    streakDays: safeNonnegativeInteger(profile.streakDays, 0, 7),
    lastStreakClaimDate: String(profile.lastStreakClaimDate || ""),
    lastStreakClaimAt: timestampMillis(profile.lastStreakClaimAt) || null,
    dailyStreakPromoCode: String(profile.dailyStreakPromoCode || ""),
    dailyStreakPromoExpiresAt: timestampMillis(profile.dailyStreakPromoExpiresAt) || null,
  };
}

function streakProfileState(profile, uid) {
  return {
    id: uid,
    balance: safeBalance(profile),
    streakDays: safeNonnegativeInteger(profile.streakDays, 0, 7),
    lastStreakClaimDate: String(profile.lastStreakClaimDate || ""),
    lastStreakClaimAt: timestampMillis(profile.lastStreakClaimAt) || null,
    wheelBonusSpins: profileMap(profile.wheelBonusSpins),
    dailyStreakPromoCode: String(profile.dailyStreakPromoCode || ""),
    dailyStreakPromoExpiresAt: timestampMillis(profile.dailyStreakPromoExpiresAt) || null,
  };
}

export function createEngagementService({
  db,
  now = Date.now,
  randomBytesFn = randomBytes,
  generateReferralCode,
  generatePromoCode,
} = {}) {
  if (!db) throw new TypeError("A Firestore Admin database instance is required.");
  const createReferralCode = generateReferralCode || (() => makeReferralCode(randomBytesFn));
  const createPromoCode = generatePromoCode || (() => makeStreakPromoCode(randomBytesFn));

  async function initializeReferral({ uid, body = {} }) {
    const userId = String(uid || "").trim();
    if (!userId) fail(401, "Требуется авторизация.");
    const submittedCode = String(body.referralCode || "").trim();
    const referralCode = validReferralCode(submittedCode);
    const userRef = db.doc(`users/${userId}`);
    const currentTime = Number(now());
    if (!Number.isFinite(currentTime)) throw new TypeError("The engagement clock must return a finite timestamp.");

    for (let attempt = 0; attempt < 8; attempt += 1) {
      const proposedCode = createReferralCode();
      if (!validReferralCode(proposedCode)) throw new TypeError("The generated referral code is invalid.");
      let result;
      try {
        await db.runTransaction(async (transaction) => {
          const userSnapshot = await transaction.get(userRef);
          if (!userSnapshot.exists) fail(404, "Профиль пользователя не найден.");
          const profile = userSnapshot.data() || {};
          if (profile.blocked === true || String(profile.role || "user").toLowerCase() === "banned") {
            fail(403, "Аккаунт заблокирован.");
          }

          const ownCode = validReferralCode(profile.referralCode) || proposedCode;
          const ownCodeRef = db.doc(`referralCodes/${ownCode}`);
          const ownCodeSnapshot = await transaction.get(ownCodeRef);
          if (ownCodeSnapshot.exists && String(ownCodeSnapshot.data()?.uid || "") !== userId) {
            if (!validReferralCode(profile.referralCode)) throw new CodeCollisionError("referral");
            fail(409, "Реферальный код профиля уже занят. Обратитесь в поддержку.");
          }

          const inviterCodeRef = referralCode ? db.doc(`referralCodes/${referralCode}`) : null;
          const inviterCodeSnapshot = inviterCodeRef ? await transaction.get(inviterCodeRef) : null;
          const inviterUid = inviterCodeSnapshot?.exists ? String(inviterCodeSnapshot.data()?.uid || "") : "";
          const inviterRef = inviterUid && inviterUid !== userId ? db.doc(`users/${inviterUid}`) : null;
          const inviterSnapshot = inviterRef ? await transaction.get(inviterRef) : null;
          const inviter = inviterSnapshot?.exists ? inviterSnapshot.data() || {} : null;

          const existingReferredUsers = Array.isArray(profile.referredUsers)
            ? [...new Set(profile.referredUsers.map((value) => String(value)).filter(Boolean))]
            : [];
          const existingReferralCount = safeReferralCount(profile.referralCount, existingReferredUsers.length);
          const existingReferralEarned = safeReferralCount(profile.referralEarned);
          const referralUpdate = {
            referralCode: ownCode,
            referralCount: Math.max(existingReferralCount, existingReferredUsers.length),
            referredUsers: existingReferredUsers.slice(-10_000),
            referralEarned: existingReferralEarned,
            streakDays: safeNonnegativeInteger(profile.streakDays, 0, 7),
            lastStreakClaimDate: String(profile.lastStreakClaimDate || ""),
            lastStreakClaimAt: profile.lastStreakClaimAt ?? null,
            dailyStreakPromoCode: String(profile.dailyStreakPromoCode || ""),
            dailyStreakPromoExpiresAt: profile.dailyStreakPromoExpiresAt ?? null,
            updatedAt: FieldValue.serverTimestamp(),
          };
          let referralApplied = false;
          let rewardAmount = 0;
          let referralMessage = "";
          const createdAt = timestampMillis(profile.createdAt);
          const registrationIsRecent = createdAt > 0
            && currentTime >= createdAt
            && currentTime - createdAt <= REFERRAL_REGISTRATION_WINDOW_MS;
          const alreadyAttributed = Boolean(profile.referredByUid);
          const inviterIsEligible = inviter
            && inviterRef
            && inviter.blocked !== true
            && String(inviter.role || "user").toLowerCase() !== "banned";

          if (submittedCode && !referralCode) {
            referralMessage = "Реферальный код имеет неверный формат.";
          } else if (referralCode && inviterUid === userId) {
            referralMessage = "Нельзя применить собственный реферальный код.";
          } else if (referralCode && alreadyAttributed) {
            referralMessage = "Реферальное приглашение для этого аккаунта уже учтено.";
          } else if (referralCode && (!registrationIsRecent || !inviterIsEligible)) {
            referralMessage = "Код не найден или срок его применения после регистрации истёк.";
          } else if (referralCode && inviterIsEligible) {
            const inviterReferredUsers = Array.isArray(inviter.referredUsers)
              ? [...new Set(inviter.referredUsers.map((value) => String(value)).filter(Boolean))]
              : [];
            if (inviterReferredUsers.includes(userId)) {
              referralApplied = true;
              referralMessage = "Приглашение уже было учтено.";
              referralUpdate.referredByUid = inviterUid;
            } else {
              if (inviterReferredUsers.length >= 10_000) fail(409, "Достигнут лимит приглашённых пользователей.");
              const inviterCount = Math.max(
                safeReferralCount(inviter.referralCount, inviterReferredUsers.length),
                inviterReferredUsers.length,
              );
              const nextCount = inviterCount + 1;
              rewardAmount = referralRewardForCount(nextCount);
              const inviterBalance = safeBalance(inviter);
              const inviterEarned = safeReferralCount(inviter.referralEarned);
              if (!Number.isSafeInteger(inviterBalance + rewardAmount) || !Number.isSafeInteger(inviterEarned + rewardAmount)) {
                fail(409, "Реферальное вознаграждение превышает допустимый размер баланса.");
              }
              transaction.update(inviterRef, {
                referralCount: nextCount,
                referredUsers: [...inviterReferredUsers, userId],
                referralEarned: inviterEarned + rewardAmount,
                balance: inviterBalance + rewardAmount,
                updatedAt: FieldValue.serverTimestamp(),
              });
              referralApplied = true;
              referralMessage = `Приглашение засчитано: пригласившему начислено ${rewardAmount} ₽.`;
              referralUpdate.referredByUid = inviterUid;
              referralUpdate.referralAttributionAt = FieldValue.serverTimestamp();
            }
          } else if (referralCode) {
            referralMessage = "Реферальный код не найден.";
          }

          if (!ownCodeSnapshot.exists) {
            transaction.set(ownCodeRef, { uid: userId, createdAt: FieldValue.serverTimestamp() });
          }
          transaction.set(userRef, referralUpdate, { merge: true });
          result = {
            success: true,
            referralApplied,
            rewardAmount,
            referralMessage,
            referralCode: ownCode,
            state: referralProfileState({
              ...profile,
              ...referralUpdate,
              referralCode: ownCode,
              referralCount: referralUpdate.referralCount,
              referredUsers: referralUpdate.referredUsers,
              referralEarned: referralUpdate.referralEarned,
            }, userId),
          };
        });
        return result;
      } catch (error) {
        if (error?.code === "engagement/code-collision") continue;
        throw error;
      }
    }
    fail(503, "Не удалось создать уникальный реферальный код. Повторите попытку.");
  }

  async function claimDailyStreak({ uid }) {
    const userId = String(uid || "").trim();
    if (!userId) fail(401, "Требуется авторизация.");
    const currentTime = Number(now());
    if (!Number.isFinite(currentTime)) throw new TypeError("The engagement clock must return a finite timestamp.");
    const today = new Date(currentTime).toISOString().slice(0, 10);
    const userRef = db.doc(`users/${userId}`);

    for (let attempt = 0; attempt < 8; attempt += 1) {
      const promoCode = createPromoCode();
      const promoRef = db.doc(`promoCodes/${promoDocumentId(promoCode)}`);
      let result;
      try {
        await db.runTransaction(async (transaction) => {
          const [userSnapshot, promoSnapshot] = await Promise.all([
            transaction.get(userRef),
            transaction.get(promoRef),
          ]);
          if (!userSnapshot.exists) fail(404, "Профиль пользователя не найден.");
          if (promoSnapshot.exists) throw new CodeCollisionError("promo");
          const profile = userSnapshot.data() || {};
          if (profile.blocked === true || String(profile.role || "user").toLowerCase() === "banned") {
            fail(403, "Аккаунт заблокирован.");
          }

          const claim = resolveStreakClaimDay({
            streakDays: profile.streakDays,
            lastStreakClaimDate: profile.lastStreakClaimDate,
            lastStreakClaimAt: profile.lastStreakClaimAt,
            now: currentTime,
          });
          if (claim.alreadyClaimedToday) fail(409, "Награду за сегодня вы уже забрали.");
          const reward = streakReward(claim.day);
          const balance = safeBalance(profile);
          let nextBalance = balance + Number(reward.balance || 0);
          if (!Number.isSafeInteger(nextBalance)) fail(409, "Баланс аккаунта превысил допустимое значение.");

          const patch = {
            streakDays: claim.day,
            lastStreakClaimDate: today,
            lastStreakClaimAt: Timestamp.fromMillis(currentTime),
            updatedAt: FieldValue.serverTimestamp(),
          };
          if (reward.balance) patch.balance = nextBalance;
          let nextBonusSpins = profileMap(profile.wheelBonusSpins);
          if (reward.spins && reward.wheelId) {
            nextBonusSpins = incrementWheelBonus(profile, reward.wheelId, reward.spins);
            patch.wheelBonusSpins = nextBonusSpins;
          }

          let issuedPromoCode = "";
          if (reward.type === "promo") {
            issuedPromoCode = promoCode;
            patch.dailyStreakPromoCode = issuedPromoCode;
            patch.dailyStreakPromoExpiresAt = currentTime + STREAK_PROMO_LIFETIME_MS;
            transaction.set(promoRef, {
              id: `streak_${promoDocumentId(issuedPromoCode).slice(0, 24)}`,
              code: issuedPromoCode,
              type: "discount",
              amount: reward.discount,
              discount: reward.discount,
              active: true,
              public: false,
              assignedUserId: userId,
              maxUses: 1,
              usageCount: 0,
              oncePerUser: true,
              expiresAt: currentTime + STREAK_PROMO_LIFETIME_MS,
              usedBy: [],
              createdAt: currentTime,
            });
          } else {
            // Keep the last personal streak code visible until another is issued.
            patch.dailyStreakPromoCode = String(profile.dailyStreakPromoCode || "");
            patch.dailyStreakPromoExpiresAt = profile.dailyStreakPromoExpiresAt ?? null;
          }

          transaction.update(userRef, patch);
          result = {
            success: true,
            day: claim.day,
            reward: { ...reward, promoCode: issuedPromoCode || undefined },
            state: streakProfileState({
              ...profile,
              ...patch,
              balance: nextBalance,
              streakDays: claim.day,
              lastStreakClaimDate: today,
              lastStreakClaimAt: currentTime,
              wheelBonusSpins: nextBonusSpins,
              dailyStreakPromoCode: patch.dailyStreakPromoCode,
            }, userId),
          };
        });
        return result;
      } catch (error) {
        if (error?.code === "engagement/code-collision") continue;
        throw error;
      }
    }
    fail(503, "Не удалось создать уникальный промокод. Повторите попытку.");
  }

  return { initializeReferral, claimDailyStreak };
}
