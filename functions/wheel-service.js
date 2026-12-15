import { createHash, randomBytes, randomInt as cryptoRandomInt } from "node:crypto";
import { FieldValue, Timestamp } from "firebase-admin/firestore";
import {
  WheelError,
  assertWheelOpen,
  chooseWeightedSector,
  fail,
  normalizeAccessMode,
  normalizeWheelId,
  prepareSpin,
  profileMap,
  publicWheelSector,
  safeNonnegativeInteger,
  timestampMillis,
  validateSpinCount,
} from "./wheel-engine.js";
import { DEFAULT_WHEEL_STORE } from "./wheel-seed.js";

const PRIVATE_STORE_REF = ["config", "store"];
const PUBLIC_STORE_REF = ["public", "store"];
const ALLOWED_PRIZES = new Set(["nothing", "balance", "rank", "free_item", "discount_promo", "balance_promo", "promo"]);

function sha256(value) {
  return createHash("sha256").update(String(value)).digest("hex");
}

function promoDocumentId(code) {
  return Buffer.from(String(code || "").trim().toUpperCase(), "utf8").toString("base64url");
}

function mapCount(map, key) {
  return safeNonnegativeInteger(profileMap(map)[key], 0, 1_000_000_000);
}

function safeRankPriority(ranks, rankId) {
  const index = ranks.findIndex((rank) => String(rank?.id) === String(rankId));
  const discount = Math.max(0, Number(ranks[index]?.discount) || 0);
  return [discount, index];
}

function sortRankQueue(queue, ranks) {
  return queue.sort((left, right) => {
    const leftPriority = safeRankPriority(ranks, left.rankId);
    const rightPriority = safeRankPriority(ranks, right.rankId);
    return rightPriority[0] - leftPriority[0] || rightPriority[1] - leftPriority[1];
  });
}

function publicRankQueue(queue) {
  return queue.map((entry) => ({
    ...entry,
    startsAt: timestampMillis(entry.startsAt) || null,
    endsAt: timestampMillis(entry.endsAt) || null,
  }));
}

function makeRankQueueEntry(rank, days, now, startsAt) {
  const remainingMs = days === null ? null : days * 86_400_000;
  const start = startsAt || null;
  return {
    rankId: String(rank.id),
    title: String(rank.title || rank.id),
    discount: Math.max(0, Number(rank.discount) || 0),
    remainingMs,
    remainingDays: days,
    startsAt: start,
    endsAt: start && remainingMs !== null ? start + remainingMs : null,
    createdAt: now,
  };
}

function incrementRankQueue(user, rank, days, now, ranks) {
  const queue = Array.isArray(user.rankQueue) ? user.rankQueue.map((entry) => ({ ...entry })) : [];
  const existing = queue.find((entry) => String(entry.rankId || entry.rank) === String(rank.id));
  if (existing) {
    const addedMs = days === null ? null : days * 86_400_000;
    if (existing.remainingMs === null || addedMs === null) {
      existing.remainingMs = null;
      existing.remainingDays = null;
      existing.endsAt = null;
    } else {
      existing.remainingMs = safeNonnegativeInteger(existing.remainingMs, 0) + addedMs;
      existing.remainingDays = Math.max(1, Math.ceil(existing.remainingMs / 86_400_000));
      const startsAt = timestampMillis(existing.startsAt);
      existing.endsAt = startsAt ? startsAt + existing.remainingMs : null;
    }
  } else {
    const activeExpiresAt = timestampMillis(user.rankExpiresAt);
    queue.push(makeRankQueueEntry(rank, days, now, activeExpiresAt || null));
  }
  sortRankQueue(queue, ranks);
  user.rankQueue = queue;
  return queue;
}

function applyRankPrize(user, store, sector, now, spinId) {
  const ranks = Array.isArray(store.ranks) ? store.ranks.filter((rank) => rank && typeof rank === "object") : [];
  const meta = sector.prizeMeta && typeof sector.prizeMeta === "object" ? sector.prizeMeta : {};
  const value = sector.prizeValue;
  const valueObject = value && typeof value === "object" ? value : {};
  const rankId = String(meta.rankId || valueObject.rankId || (typeof value === "string" ? value : "")).trim();
  const rank = ranks.find((item) => String(item.id) === rankId && ["active", "beta", undefined].includes(item.status));
  if (!rank) fail(409, "Ошибка настройки сектора: не удалось выдать звание. Обратитесь к администратору.");

  const rawDays = Object.hasOwn(meta, "days") ? meta.days : Object.hasOwn(valueObject, "days") ? valueObject.days : value;
  const forever = meta.forever === true || rawDays == null || rawDays === 0 || rawDays === "forever";
  let days = null;
  if (!forever) {
    const parsed = Number(rawDays);
    if (!Number.isFinite(parsed) || parsed <= 0) fail(409, "У сектора звания настроен некорректный срок.");
    days = Math.max(1, Math.min(3650, Math.floor(parsed)));
  }

  const currentRank = String(user.rank || "none");
  const currentExpiry = timestampMillis(user.rankExpiresAt);
  const currentIsActive = currentRank !== "none" && (!currentExpiry || currentExpiry > now);
  const duration = days === null ? null : days * 86_400_000;
  let action = "activated";
  let expiresAt = days === null ? null : now + duration;

  if (!currentIsActive || currentRank === "none") {
    user.rank = rank.id;
    user.rankDiscount = Math.max(0, Number(rank.discount) || 0);
    user.rankUnlimitedDiscount = true;
    user.rankUsesLeft = Math.max(0, Number(rank.limitPerMonth) || 0);
    user.rankExpiresAt = expiresAt === null ? null : Timestamp.fromMillis(expiresAt);
    user.freeContentResetAt = Timestamp.fromMillis(now);
    user.freeContentUsed = 0;
    user.freeSkinsUsed = 0;
    user.freeAvatarsUsed = 0;
    user.freeContentRank = rank.id;
    action = "activated";
  } else if (currentRank === String(rank.id)) {
    if (currentExpiry === 0 || days === null) {
      expiresAt = null;
      user.rankExpiresAt = null;
    } else {
      expiresAt = Math.max(now, currentExpiry) + duration;
      user.rankExpiresAt = Timestamp.fromMillis(expiresAt);
    }
    user.rank = rank.id;
    user.rankDiscount = Math.max(0, Number(rank.discount) || 0);
    user.rankUnlimitedDiscount = true;
    user.rankUsesLeft = Math.max(0, Number(user.rankUsesLeft ?? rank.limitPerMonth) || 0);
    action = "stacked";
  } else {
    incrementRankQueue(user, rank, days, now, ranks);
    action = "queued";
    expiresAt = null;
  }

  const title = String(rank.title || rank.id || "Звание");
  const durationLabel = days === null ? "навсегда" : `на ${days} дн.`;
  const resultText = action === "queued"
    ? `Звание «${title}» (${durationLabel}) добавлено в резерв — начнётся после окончания текущего статуса.`
    : action === "stacked"
      ? (expiresAt === null ? `Звание «${title}» уже действует навсегда.` : `Звание «${title}» продлено на ${days} дн.`)
      : `Активировано звание «${title}» ${durationLabel}.`;
  const rewardResult = {
    rankId: rank.id,
    title,
    days,
    action,
    expiresAt,
    spinId,
  };
  return { rewardResult, rankResultText: resultText };
}

function resolvePromoPrize(sector, store, now, uid, generatePromoCode) {
  const prizeType = String(sector.prizeType || "nothing");
  const spec = sector.prizeValue;
  let template = null;
  let type;
  let amount;
  let days = 30;
  if (spec && typeof spec === "object") {
    type = spec.type || (prizeType === "balance_promo" ? "balance" : "discount");
    amount = Number(spec.amount);
    days = Number(spec.days || 30);
  } else {
    const sourceCode = String(spec || "").trim().toLowerCase();
    template = (Array.isArray(store.promos) ? store.promos : []).find(
      (promo) => String(promo?.code || "").trim().toLowerCase() === sourceCode,
    );
    if (!template) fail(409, "Ошибка настройки сектора: промокод-награда не найден.");
    type = template.type === "balance" ? "balance" : "discount";
    amount = Number(template.amount ?? template.balanceAmount ?? template.discount);
  }
  type = type === "balance" ? "balance" : "discount";
  const maximum = type === "balance" ? 1_000_000 : 100;
  if (!Number.isInteger(amount) || amount < 1 || amount > maximum) {
    fail(409, "Ошибка настройки сектора: некорректный размер промокода.");
  }
  if (!Number.isFinite(days) || days < 1) days = 30;
  days = Math.max(1, Math.min(3650, Math.floor(days)));
  if (type === "balance") return { type, amount, days };
  const code = String(generatePromoCode()).trim().toUpperCase();
  if (!/^WHEEL[A-F0-9]{10,32}$/.test(code)) fail(500, "Не удалось создать промокод-награду.");
  const promo = {
    id: `wheel_${sha256(code).slice(0, 16)}`,
    code,
    type,
    amount,
    discount: amount,
    active: true,
    public: false,
    assignedUserId: uid,
    maxUses: 1,
    usageCount: 0,
    oncePerUser: true,
    expiresAt: now + days * 86_400_000,
    usedBy: [],
    createdAt: now,
    ...(template?.description ? { description: String(template.description).slice(0, 500) } : {}),
  };
  return { type, amount, days, promo, code, expiresAt: promo.expiresAt };
}

function processPrize({ sector, user, store, uid, now, spinId, generatePromoCode }) {
  const type = String(sector.prizeType || "nothing");
  const value = sector.prizeValue ?? null;
  if (!ALLOWED_PRIZES.has(type)) fail(409, "Колесо настроено некорректно: неизвестный тип награды.");
  const reward = { type, value };
  let rewardResult = null;
  let rankResultText = null;
  let freeItemResultText = null;
  let promoDoc = null;

  if (type === "balance") {
    const amount = safeNonnegativeInteger(value, -1, 1_000_000);
    if (amount < 0) fail(409, "У сектора баланса настроена некорректная сумма.");
    const balance = safeNonnegativeInteger(user.balance, 0);
    if (!Number.isSafeInteger(balance + amount)) fail(409, "Баланс аккаунта содержит некорректные данные.");
    user.balance = balance + amount;
    rewardResult = { credited: amount, balance: user.balance };
  } else if (type === "rank") {
    const result = applyRankPrize(user, store, sector, now, spinId);
    rewardResult = result.rewardResult;
    rankResultText = result.rankResultText;
  } else if (type === "free_item") {
    const meta = sector.prizeMeta && typeof sector.prizeMeta === "object" ? sector.prizeMeta : {};
    const quantityValue = Number(meta.quantity ?? value ?? 1);
    if (!Number.isFinite(quantityValue) || quantityValue < 1) fail(409, "У сектора бесплатного товара настроено некорректное количество.");
    const quantity = Math.min(100, Math.floor(quantityValue));
    const productId = String(meta.productId || "skins").trim().slice(0, 80) || "skins";
    const products = Array.isArray(store.products) ? store.products : [];
    const product = products.find((item) => String(item?.id) === productId);
    const productTitle = String(product?.title || (productId === "skins" ? "Бесплатные скины" : productId));
    const credits = profileMap(user.wheelItemCredits);
    const previous = safeNonnegativeInteger(credits[productId], 0, 1_000_000_000);
    if (!Number.isSafeInteger(previous + quantity)) fail(409, "Количество бесплатных товаров превышает допустимое значение.");
    credits[productId] = previous + quantity;
    user.wheelItemCredits = credits;
    const itemTitle = `${productTitle} (${quantity} шт.)`;
    rewardResult = { productId, productTitle, quantity, totalAvailable: credits[productId], itemTitle };
    freeItemResultText = `Вы выиграли ${itemTitle}. Приз сохранён в вашем профиле.`;
  } else if (["promo", "discount_promo", "balance_promo"].includes(type)) {
    const result = resolvePromoPrize(sector, store, now, uid, generatePromoCode);
    if (result.type === "balance") {
      const balance = safeNonnegativeInteger(user.balance, 0);
      if (!Number.isSafeInteger(balance + result.amount)) fail(409, "Баланс аккаунта содержит некорректные данные.");
      user.balance = balance + result.amount;
      rewardResult = { credited: result.amount, balance: user.balance };
      reward.type = "balance";
      reward.value = result.amount;
    } else {
      promoDoc = result.promo;
      rewardResult = { code: result.code, type: result.type, amount: result.amount, expiresAt: result.expiresAt };
      reward.type = "promo";
      reward.value = result.code;
    }
  }

  return { reward, rewardResult, rankResultText, freeItemResultText, promoDoc };
}

function spinScore(outcome, store) {
  const sector = outcome.sector;
  const type = String(sector.prizeType || "nothing");
  const value = sector.prizeValue;
  if (type === "rank") {
    const rankId = String(sector.prizeMeta?.rankId || "");
    const rankIds = (Array.isArray(store.ranks) ? store.ranks : []).map((rank) => String(rank?.id || ""));
    return 1000 + Math.max(0, rankIds.indexOf(rankId));
  }
  if (type === "free_item") return 500 + Math.max(1, Number(sector.prizeMeta?.quantity || value || 1));
  if (type === "promo" || type === "discount_promo" || type === "balance_promo") return 100;
  const number = Number(value);
  return Number.isFinite(number) ? Math.max(0, Math.floor(number)) : 0;
}

function rarityKey(outcome, store) {
  const empty = String(outcome.sector.prizeType || "nothing") === "nothing";
  const weight = Math.max(0.0001, Number(outcome.sector.weight) || 0);
  return [empty ? 1 : 0, weight, -spinScore(outcome, store), outcome.sectorIndex];
}

function groupOutcomes(outcomes, store) {
  const grouped = new Map();
  for (const outcome of outcomes) {
    const sector = outcome.sector;
    const key = [String(sector.id || outcome.sectorIndex), String(sector.label || "Приз"), String(sector.prizeType || "nothing")].join("\u0000");
    const entry = grouped.get(key) || {
      sectorId: sector.id,
      label: String(sector.label || "Приз"),
      prizeType: String(sector.prizeType || "nothing"),
      count: 0,
      weight: Math.max(0.0001, Number(sector.weight) || 0),
      score: spinScore(outcome, store),
    };
    entry.count++;
    grouped.set(key, entry);
  }
  const values = [...grouped.values()].sort((left, right) =>
    Number(left.prizeType === "nothing") - Number(right.prizeType === "nothing")
    || left.weight - right.weight
    || right.score - left.score
    || left.label.localeCompare(right.label),
  );
  return values.map(({ sectorId, label, prizeType, count }) => ({ sectorId, label, prizeType, count }));
}

function publicUserState(user) {
  const state = {};
  for (const field of [
    "balance", "rank", "rankDiscount", "rankUsesLeft", "rankUnlimitedDiscount", "rankQueue",
    "rankExpiresAt", "freeContentMonth", "freeContentResetAt", "freeContentUsed", "freeSkinsUsed",
    "freeAvatarsUsed", "freePackLastAt", "wheelBonusSpins", "wheelPromoSpins", "wheelUsage", "wheelItemCredits",
  ]) {
    if (user[field] === undefined) continue;
    state[field] = user[field];
  }
  if (state.rankExpiresAt !== undefined) state.rankExpiresAt = timestampMillis(state.rankExpiresAt) || null;
  if (state.freeContentResetAt !== undefined) state.freeContentResetAt = timestampMillis(state.freeContentResetAt) || null;
  if (Array.isArray(state.rankQueue)) state.rankQueue = publicRankQueue(state.rankQueue);
  return state;
}

function makeSpinHistoryRecord({ spinId, wheelId, uid, sector, accessMode, reward, rewardResult, now }) {
  const safeResult = rewardResult ? JSON.parse(JSON.stringify(rewardResult)) : null;
  return {
    id: spinId,
    wheelId,
    userId: uid,
    sectorId: sector.id ?? null,
    sectorLabel: String(sector.label || "Приз"),
    kind: accessMode,
    reward: { type: reward.type, value: reward.value ?? null },
    rewardResult: safeResult,
    createdAt: now,
  };
}

function buildSpinResult({ wheelId, wheel, count, plan, outcomes, spinRecords, user, balanceAfterCost, totalBalanceWon, store }) {
  const primary = [...outcomes].sort((left, right) => {
    const a = rarityKey(left, store);
    const b = rarityKey(right, store);
    return a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || a[3] - b[3];
  })[0];
  const grouped = groupOutcomes(outcomes, store);
  const activeRank = (Array.isArray(store.ranks) ? store.ranks : []).find((rank) => String(rank?.id) === String(user.rank));
  const rankSummary = {
    activeRank: user.rank || "none",
    activeRankTitle: activeRank?.title || null,
    rankQueue: publicRankQueue(Array.isArray(user.rankQueue) ? user.rankQueue : []),
  };
  const batchSummary = {
    totalSpins: count,
    totalBalanceWon,
    items: grouped,
    promoCodes: outcomes.map((outcome) => outcome.rewardResult?.code).filter(Boolean),
    rankSummary,
  };
  const resultForText = primary.rewardResult;
  let resultText;
  if (count === 1) {
    resultText = primary.rankResultText
      || primary.freeItemResultText
      || (Number.isFinite(Number(resultForText?.credited)) ? `На баланс зачислено ${Number(resultForText.credited)} ₽.` : null)
      || (resultForText?.itemTitle ? `Вы выиграли ${resultForText.itemTitle}. Приз сохранён в вашем профиле.` : null)
      || (resultForText?.code ? `Ваш промокод: ${resultForText.code}` : null)
      || String(primary.sector.label || "Результат вращения");
  } else {
    const labels = grouped.slice(0, 4).map((item) => item.count > 1 ? `${item.label} ×${item.count}` : item.label);
    resultText = `Серия из ${count} вращений: ${labels.join("; ")}`;
    if (totalBalanceWon) resultText += `. На баланс выиграно ${totalBalanceWon} ₽`;
    resultText += ".";
  }
  const userState = publicUserState(user);
  return {
    success: true,
    count,
    totalCost: plan.totalCost,
    spin: spinRecords.at(-1),
    spins: spinRecords,
    sector: publicWheelSector(primary.sector),
    sectorIndex: primary.sectorIndex,
    rewardResult: primary.rewardResult,
    rewardResults: outcomes.map((outcome) => outcome.rewardResult).filter(Boolean),
    batchSummary,
    resultText,
    state: userState,
    nextSpinAt: plan.nextSpinAt,
    balanceAfterCost,
    balance: safeNonnegativeInteger(user.balance, 0),
    remainingPromoSpins: plan.remainingPromoSpins,
    remainingBonusSpins: plan.remainingBonusSpins,
    wheelId,
    wheelTitle: String(wheel.title || "Колесо фортуны"),
  };
}

export function createWheelService({ db, randomInt = cryptoRandomInt, now = Date.now, generatePromoCode } = {}) {
  if (!db) throw new TypeError("A Firestore Admin database instance is required.");
  const makeCode = generatePromoCode || (() => `WHEEL${randomBytes(5).toString("hex").toUpperCase()}`);

  async function spin({ uid, body = {} }) {
    const userId = String(uid || "").trim();
    if (!userId) fail(401, "Требуется авторизация.");
    const wheelId = normalizeWheelId(body.wheelId ?? body.id);
    const count = validateSpinCount(body.count ?? 1);
    const userRef = db.doc(`users/${userId}`);
    const configRef = db.doc(PRIVATE_STORE_REF.join("/"));
    const publicRef = db.doc(PUBLIC_STORE_REF.join("/"));
    let settled;

    await db.runTransaction(async (transaction) => {
      const [userSnapshot, configSnapshot, publicSnapshot] = await Promise.all([
        transaction.get(userRef),
        transaction.get(configRef),
        transaction.get(publicRef),
      ]);
      if (!userSnapshot.exists) fail(404, "Сначала завершите создание аккаунта.");
      const user = { id: userId, ...userSnapshot.data() };
      if (user.blocked === true || String(user.role || "").toLowerCase() === "banned") {
        fail(403, "Аккаунт заблокирован.");
      }
      const store = configSnapshot.exists
        ? { ...configSnapshot.data(), _privateConfigExists: true }
        : publicSnapshot.exists
          ? { ...publicSnapshot.data(), _privateConfigExists: false }
          : { ...DEFAULT_WHEEL_STORE, _privateConfigExists: false };
      const wheels = Array.isArray(store.wheels) ? store.wheels : DEFAULT_WHEEL_STORE.wheels;
      const wheel = wheels.find((item) => String(item?.id) === wheelId);
      if (!wheel) fail(404, "Активное колесо не найдено.");
      const currentTime = Number(now());
      assertWheelOpen(wheel, currentTime);
      const sectors = Array.isArray(wheel.sectors) ? wheel.sectors : [];
      if (sectors.some((sector) => !ALLOWED_PRIZES.has(String(sector?.prizeType || "nothing")))) {
        fail(409, "Колесо настроено некорректно: неизвестный тип награды.");
      }
      const plan = prepareSpin({
        wheel,
        user,
        wheelId,
        count,
        now: currentTime,
        requestedKind: String(body.kind || ""),
      });
      const startingProfile = userSnapshot.data();
      const updatedProfile = { ...startingProfile };
      const outcomes = [];
      const spinRecords = [];
      const promoDocs = [];
      let totalBalanceWon = 0;

      updatedProfile.balance = plan.balanceAfterCost;
      updatedProfile.wheelBonusSpins = profileMap(startingProfile.wheelBonusSpins);
      updatedProfile.wheelPromoSpins = profileMap(startingProfile.wheelPromoSpins);
      updatedProfile.wheelUsage = plan.usageMap;
      if (plan.accessMode === "paid" && plan.bonusUsed > 0) {
        updatedProfile.wheelBonusSpins[wheelId] = plan.remainingBonusSpins;
      }
      if (plan.accessMode === "promo") updatedProfile.wheelPromoSpins[wheelId] = plan.remainingPromoSpins;

      for (let number = 0; number < count; number++) {
        const sectorIndex = chooseWeightedSector(sectors, randomInt);
        const sector = sectors[sectorIndex];
        const spinId = `spin_${randomBytes(8).toString("hex")}`;
        const processed = processPrize({
          sector,
          user: updatedProfile,
          store,
          uid: userId,
          now: currentTime,
          spinId,
          generatePromoCode: makeCode,
        });
        if (processed.promoDoc) promoDocs.push(processed.promoDoc);
        if (processed.reward.type === "balance" && processed.rewardResult) {
          totalBalanceWon += safeNonnegativeInteger(processed.rewardResult.credited, 0);
        }
        const record = makeSpinHistoryRecord({
          spinId,
          wheelId,
          uid: userId,
          sector,
          accessMode: plan.accessMode,
          reward: processed.reward,
          rewardResult: processed.rewardResult,
          now: currentTime,
        });
        spinRecords.push(record);
        outcomes.push({ ...processed, sector, sectorIndex, reward: processed.reward });
      }

      const history = Array.isArray(startingProfile.wheelSpinHistory) ? startingProfile.wheelSpinHistory.slice(-100) : [];
      updatedProfile.wheelSpinHistory = [...history, ...spinRecords].slice(-100);
      updatedProfile.updatedAt = FieldValue.serverTimestamp();
      const balanceAfterCost = plan.balanceAfterCost;
      const balance = safeNonnegativeInteger(updatedProfile.balance, 0);
      const response = buildSpinResult({
        wheelId,
        wheel,
        count,
        plan,
        outcomes,
        spinRecords,
        user: updatedProfile,
        balanceAfterCost,
        totalBalanceWon,
        store,
      });
      for (const promo of promoDocs) {
        transaction.set(db.doc(`promoCodes/${promoDocumentId(promo.code)}`), promo);
      }
      transaction.update(userRef, updatedProfile);
      settled = { ...response, balance };
    });
    return settled;
  }

  async function unlock({ uid, body = {} }) {
    const userId = String(uid || "").trim();
    if (!userId) fail(401, "Требуется авторизация.");
    const wheelId = normalizeWheelId(body.wheelId ?? body.id);
    const code = String(body.code || "").trim().toUpperCase();
    if (!/^[A-Z0-9_-]{3,64}$/.test(code)) fail(400, "Промокод не найден.");
    const userRef = db.doc(`users/${userId}`);
    const configRef = db.doc(PRIVATE_STORE_REF.join("/"));
    const publicRef = db.doc(PUBLIC_STORE_REF.join("/"));
    const codeHash = sha256(code);
    const activationRef = db.doc(`wheelPromoActivations/${wheelId}_${codeHash}`);
    const redemptionRef = activationRef.collection("users").doc(userId);
    let settled;

    await db.runTransaction(async (transaction) => {
      const [userSnapshot, configSnapshot, publicSnapshot, activationSnapshot, redemptionSnapshot] = await Promise.all([
        transaction.get(userRef),
        transaction.get(configRef),
        transaction.get(publicRef),
        transaction.get(activationRef),
        transaction.get(redemptionRef),
      ]);
      if (!userSnapshot.exists) fail(404, "Аккаунт не найден.");
      const user = { id: userId, ...userSnapshot.data() };
      if (user.blocked === true || String(user.role || "").toLowerCase() === "banned") fail(403, "Аккаунт заблокирован.");
      const store = configSnapshot.exists
        ? configSnapshot.data()
        : publicSnapshot.exists
          ? publicSnapshot.data()
          : DEFAULT_WHEEL_STORE;
      const wheel = (Array.isArray(store.wheels) ? store.wheels : DEFAULT_WHEEL_STORE.wheels)
        .find((item) => String(item?.id) === wheelId);
      if (!wheel) fail(404, "Активное колесо не найдено.");
      const currentTime = Number(now());
      assertWheelOpen(wheel, currentTime);
      if (normalizeAccessMode(wheel) !== "promo") fail(400, "Это колесо не требует промокод.");
      const promo = (Array.isArray(wheel.accessPromoCodes) ? wheel.accessPromoCodes : [])
        .find((item) => String(item?.code || "").trim().toUpperCase() === code);
      if (!promo) fail(404, "Промокод не найден.");
      if (redemptionSnapshot.exists) {
        fail(409, "Этот промокод уже активирован в вашем аккаунте.", {
          remaining: mapCount(user.wheelPromoSpins, wheelId),
        });
      }
      const activated = profileMap(user.wheelPromoActivated);
      const perWheel = Array.isArray(activated[wheelId]) ? [...activated[wheelId]] : [];
      if (perWheel.includes(codeHash)) {
        fail(409, "Этот промокод уже активирован в вашем аккаунте.", {
          remaining: mapCount(user.wheelPromoSpins, wheelId),
        });
      }
      const activations = safeNonnegativeInteger(activationSnapshot.data()?.count, 0, 1_000_000_000);
      const maxActivations = safeNonnegativeInteger(promo.maxActivations, 0, 1_000_000);
      if (maxActivations > 0 && activations >= maxActivations) fail(409, "Лимит активаций этого промокода исчерпан.");
      const spins = safeNonnegativeInteger(promo.spins ?? wheel.spinsPerCode ?? 1, 0, 1000);
      if (spins < 1) fail(409, "У промокода настроено некорректное количество вращений.");
      const wheelPromoSpins = profileMap(user.wheelPromoSpins);
      const remaining = mapCount(wheelPromoSpins, wheelId) + spins;
      if (!Number.isSafeInteger(remaining)) fail(409, "Количество попыток превышает допустимое значение.");
      wheelPromoSpins[wheelId] = remaining;
      perWheel.push(codeHash);
      activated[wheelId] = perWheel.slice(-500);
      transaction.update(userRef, {
        wheelPromoSpins,
        wheelPromoActivated: activated,
        updatedAt: FieldValue.serverTimestamp(),
      });
      transaction.set(activationRef, {
        wheelId,
        codeHash,
        count: activations + 1,
        maxActivations,
        updatedAt: FieldValue.serverTimestamp(),
      });
      transaction.set(redemptionRef, {
        uid: userId,
        wheelId,
        codeHash,
        spins,
        activatedAt: FieldValue.serverTimestamp(),
      });
      settled = { success: true, wheelId, remaining };
    });
    return settled;
  }

  return { spin, unlock };
}

export { WheelError, promoDocumentId };
