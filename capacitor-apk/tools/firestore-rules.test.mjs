import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";
import {
  assertFails,
  assertSucceeds,
  initializeTestEnvironment,
} from "@firebase/rules-unit-testing";
import {
  collection,
  doc,
  getDoc,
  getDocs,
  limit,
  query,
  serverTimestamp,
  setDoc,
  Timestamp,
  updateDoc,
  writeBatch,
} from "firebase/firestore";

const PROJECT_ID = "demo-fedriko-shops";
const HERE = dirname(fileURLToPath(import.meta.url));
const RULES = await readFile(resolve(HERE, "../../firestore.rules"), "utf8");
const emulatorAddress = process.env.FIRESTORE_EMULATOR_HOST || "127.0.0.1:8080";
const separator = emulatorAddress.lastIndexOf(":");
const emulatorHost = emulatorAddress.slice(0, separator) || "127.0.0.1";
const emulatorPort = Number(emulatorAddress.slice(separator + 1)) || 8080;

const profiles = {
  customer: { role: "user", name: "Customer", email: "customer@example.test" },
  other: { role: "user", name: "Other customer", email: "other@example.test" },
  admin: { role: "admin", name: "Admin", email: "admin@example.test" },
  uppercaseAdmin: { role: "ADMIN", name: "Uppercase admin", email: "uppercase-admin@example.test" },
  creator: { role: "creator", name: "Creator", email: "creator@example.test" },
  moderator: { role: "moderator", name: "Moderator", email: "moderator@example.test" },
  support: { role: "support", name: "Support", email: "support@example.test" },
};

const env = await initializeTestEnvironment({
  projectId: PROJECT_ID,
  firestore: { host: emulatorHost, port: emulatorPort, rules: RULES },
});

function profileRecord(uid) {
  const profile = profiles[uid];
  return {
    id: uid,
    accountId: `F${uid.padEnd(8, "0").slice(0, 8)}`,
    email: profile.email,
    name: profile.name,
    avatarUrl: "",
    bio: "",
    balance: 0,
    rank: "none",
    role: profile.role,
    blocked: false,
  };
}

async function seedProfiles() {
  await env.withSecurityRulesDisabled(async (context) => {
    const db = context.firestore();
    await Promise.all(
      Object.keys(profiles).map((uid) => setDoc(doc(db, "users", uid), profileRecord(uid))),
    );
  });
}

function makeAdventConfig({ testMode = false } = {}) {
  const now = Date.now();
  const rewards = [
    { type: "balance", amount: 20, title: "+20 ₽ на баланс" },
    { type: "balance", amount: 10, title: "+10 ₽ на баланс" },
    { type: "credit", amount: 1, creditType: "skins", title: "Бесплатный скин" },
    { type: "credit", amount: 1, creditType: "avatars", title: "Бесплатная аватарка" },
    { type: "spins", amount: 1, wheelId: "wheel_paid_20", title: "Прокрут Премиум" },
    { type: "spins", amount: 1, wheelId: "wheel_ranks_basic", title: "Прокрут колеса званий" },
    { type: "balance", amount: 15, title: "+15 ₽ на баланс" },
    { type: "credit", amount: 2, creditType: "skins", title: "2 бесплатных скина" },
    { type: "credit", amount: 3, creditType: "avatars", title: "3 бесплатные аватарки" },
    { type: "spins", amount: 2, wheelId: "wheel_paid_20", title: "2 прокрута Премиум" },
    { type: "rank", amount: 3, rankId: "silver", title: "Fedriko Status на 3 дня" },
    { type: "balance", amount: 5, title: "+5 ₽ на баланс" },
    { type: "credit", amount: 1, creditType: "packs", title: "Бесплатный ресурс-пак" },
    { type: "discount", amount: 15, title: "Скидка 15% на следующую покупку" },
    { type: "credit", amount: 1, creditType: "skins", title: "Бесплатный скин" },
    { type: "disabled", amount: 0, title: "Награда дня 16 — настройте в панели" },
    { type: "disabled", amount: 0, title: "Награда дня 17 — настройте в панели" },
  ];
  return {
    enabled: true,
    startYear: 2026,
    seasonStartYear: 2026,
    seasonStartDate: "2026-12-20",
    seasonEndDate: "2027-01-05",
    timezone: "Europe/Samara",
    testMode,
    days: rewards.map((reward, index) => {
      const day = index + 1;
      return {
        ...reward,
        day,
        date: new Date(Date.UTC(2026, 11, 19 + day)).toISOString().slice(0, 10),
        opensAt: Timestamp.fromMillis(now - 60 * 60 * 1000),
        closesAt: Timestamp.fromMillis(now + 60 * 60 * 1000),
        wheelId: reward.wheelId || null,
        creditType: reward.creditType || null,
        rankId: reward.rankId || null,
        enabled: true,
        claimable: reward.type !== "disabled",
        wide: [6, 10, 12, 14].includes(day),
        tall: day === 11,
        feature: day === 12,
      };
    }),
  };
}


async function claimAdventDay(db, uid, dayNumber, { profileAmount, claimPatch = {} } = {}) {
  const configSnapshot = await getDoc(doc(db, "config", "advent"));
  const config = configSnapshot.data();
  const day = config.days[dayNumber - 1];
  const profileRef = doc(db, "users", uid);
  const profileSnapshot = await getDoc(profileRef);
  const profile = profileSnapshot.data();
  const claimRef = doc(db, "users", uid, "adventClaims", day.date);
  const claim = {
    uid,
    seasonStartYear: config.seasonStartYear,
    day: day.day,
    date: day.date,
    type: day.type,
    amount: day.amount,
    wheelId: day.wheelId ?? null,
    creditType: day.creditType ?? null,
    rankId: day.rankId ?? null,
    claimedAt: serverTimestamp(),
    ...claimPatch,
  };
  const rewardEntry = {
    seasonStartYear: config.seasonStartYear,
    day: day.day,
    date: day.date,
    title: day.title,
    type: day.type,
    amount: day.amount,
    wheelId: day.wheelId ?? null,
    creditType: day.creditType ?? null,
    rankId: day.rankId ?? null,
    claimedAt: serverTimestamp(),
  };
  const patch = {
    updatedAt: serverTimestamp(),
    adventLastClaimDate: day.date,
    adventLastClaimSeasonStartYear: config.seasonStartYear,
    adventRewards: { ...(profile.adventRewards || {}), [day.date]: rewardEntry },
  };
  const grantedAmount = profileAmount ?? day.amount;
  if (day.type === "balance") {
    patch.balance = Number(profile.balance || 0) + grantedAmount;
  } else if (day.type === "credit") {
    patch.adventCredits = {
      ...(profile.adventCredits || {}),
      [day.creditType]: Number(profile.adventCredits?.[day.creditType] || 0) + grantedAmount,
    };
  } else if (day.type === "spins") {
    patch.wheelBonusSpins = {
      ...(profile.wheelBonusSpins || {}),
      [day.wheelId]: Number(profile.wheelBonusSpins?.[day.wheelId] || 0) + grantedAmount,
    };
  } else if (day.type === "discount") {
    patch.adventDiscounts = {
      ...(profile.adventDiscounts || {}),
      [day.date]: { percent: day.amount, claimedAt: serverTimestamp() },
    };
  } else if (day.type === "rank") {
    const expiresAt = Timestamp.fromMillis(Date.now() + day.amount * 86400000);
    patch.adventRankRewards = {
      ...(profile.adventRankRewards || {}),
      [day.date]: { rankId: day.rankId, days: day.amount, claimedAt: serverTimestamp(), expiresAt },
    };
    if (!profile.rank || String(profile.rank) === "none") {
      patch.rank = day.rankId;
      patch.rankExpiresAt = expiresAt;
    }
  }
  const batch = writeBatch(db);
  batch.set(claimRef, claim);
  batch.update(profileRef, patch);
  return batch.commit();
}

function actorDb(uid) {
  return env.authenticatedContext(uid).firestore();
}

async function assertAdventSucceeds(label, operation) {
  try {
    return await assertSucceeds(operation);
  } catch (error) {
    const detail = error?.code || error?.message || String(error);
    throw new Error(`Advent Rules expected-success case failed (${label}): ${detail}`);
  }
}

async function createOrderRequest(db, ownerUid, { purpose = "order", suffix = "one", bundle = null } = {}) {
  const profile = profiles[ownerUid];
  const orderId = `${purpose}_${suffix}`;
  const chatId = `order_${orderId}`;
  const orderRef = doc(db, "orders", orderId);
  const chatRef = doc(db, "chats", chatId);
  const messageRef = doc(collection(db, "chats", chatId, "messages"));
  const isTopup = purpose === "topup";
  const amount = isTopup ? 50 : 0;
  const itemId = isTopup ? "topup" : bundle ? "bundle" : "skins";
  const itemTitle = isTopup ? "Пополнение баланса" : bundle ? "Комплект: Скин ×3" : "Скин на заказ (Обычный)";
  const tierName = isTopup ? "" : bundle ? "Сборка · 3 поз." : "Обычный";
  const status = isTopup ? "awaiting_payment" : "discussion";
  const text = isTopup ? "Заявка на пополнение создана." : "Прошу оформить заказ.";
  const order = {
    id: orderId,
    chatId,
    ownerUid,
    userId: ownerUid,
    userName: profile.name,
    userEmail: profile.email,
    itemId,
    itemTitle,
    tierName,
    approxPrice: isTopup ? "50 ₽" : "по договорённости",
    purpose,
    paymentMethod: "manual_transfer",
    amount,
    invoicePrice: isTopup ? amount : null,
    ...(bundle || {}),
    status,
    paid: false,
    createdAt: serverTimestamp(),
    updatedAt: serverTimestamp(),
  };
  const chat = {
    ownerUid,
    userId: ownerUid,
    userName: profile.name,
    userEmail: profile.email,
    clientId: chatId,
    isOrder: true,
    orderId,
    itemId,
    itemTitle,
    tierName,
    purpose,
    paymentMethod: "manual_transfer",
    amount,
    invoicePrice: isTopup ? amount : null,
    status,
    paid: false,
    createdAt: serverTimestamp(),
    lastMessageId: messageRef.id,
    lastMessageText: text,
    lastMessageFromAdmin: false,
    lastMessageTime: "12:00",
    lastMessageAt: serverTimestamp(),
    updatedAt: serverTimestamp(),
  };
  const message = {
    senderUid: ownerUid,
    senderName: profile.name,
    text,
    fromAdmin: false,
    time: "12:00",
    createdAt: serverTimestamp(),
  };
  const batch = writeBatch(db);
  batch.set(orderRef, order);
  batch.set(chatRef, chat);
  batch.set(messageRef, message);
  await batch.commit();
  return { orderId, chatId, orderRef, chatRef, ownerUid, purpose, amount, itemTitle };
}

async function createSupportChat(db, ownerUid) {
  const profile = profiles[ownerUid];
  await setDoc(doc(db, "chats", ownerUid), {
    ownerUid,
    userId: ownerUid,
    userName: profile.name,
    userEmail: profile.email,
    isOrder: false,
    title: "Поддержка / Мастер",
    itemTitle: "Поддержка / Мастер",
    status: "discussion",
    createdAt: serverTimestamp(),
    updatedAt: serverTimestamp(),
  });
}

async function sendMessage(db, chatId, senderUid, text, { fromAdmin = false, isSystem = false, senderName = profiles[senderUid].name, attachment } = {}) {
  const profile = profiles[senderUid];
  const chatRef = doc(db, "chats", chatId);
  const messageRef = doc(collection(db, "chats", chatId, "messages"));
  const message = {
    senderUid,
    senderName,
    text,
    fromAdmin,
    time: "12:01",
    createdAt: serverTimestamp(),
    ...(attachment ? { attachment } : {}),
    ...(isSystem ? { isSystem: true } : {}),
  };
  const batch = writeBatch(db);
  batch.update(chatRef, {
    lastMessageId: messageRef.id,
    lastMessageText: text,
    lastMessageFromAdmin: fromAdmin,
    lastMessageTime: "12:01",
    lastMessageAt: serverTimestamp(),
    updatedAt: serverTimestamp(),
  });
  batch.set(messageRef, message);
  await batch.commit();
}

async function issueInvoice(db, uid, order) {
  const profile = profiles[uid];
  const amount = 350;
  const orderRef = doc(db, "orders", order.orderId);
  const chatRef = doc(db, "chats", order.chatId);
  const messageRef = doc(collection(db, "chats", order.chatId, "messages"));
  const text = `Мастер выставил счёт на оплату: ${amount} ₽.`;
  const batch = writeBatch(db);
  batch.update(orderRef, {
    amount,
    invoicePrice: amount,
    status: "awaiting_payment",
    updatedAt: serverTimestamp(),
  });
  batch.update(chatRef, {
    amount,
    invoicePrice: amount,
    status: "awaiting_payment",
    paid: false,
    paymentMethod: "manual_transfer",
    updatedAt: serverTimestamp(),
    lastMessageId: messageRef.id,
    lastMessageText: text,
    lastMessageFromAdmin: true,
    lastMessageTime: "12:02",
    lastMessageAt: serverTimestamp(),
  });
  batch.set(messageRef, {
    senderUid: uid,
    senderName: profile.name,
    text,
    fromAdmin: true,
    time: "12:02",
    createdAt: serverTimestamp(),
    isSystem: true,
    isInvoice: true,
    invoiceAmount: amount,
    orderId: order.orderId,
    itemTitle: order.itemTitle,
  });
  await batch.commit();
}

async function confirmPayment(db, uid, order, { amountToCredit = 0 } = {}) {
  const profile = profiles[uid];
  const orderRef = doc(db, "orders", order.orderId);
  const chatRef = doc(db, "chats", order.chatId);
  const isTopup = order.purpose === "topup";
  const nextStatus = isTopup ? "ready" : "making";
  const amount = isTopup ? order.amount : 350;
  const text = isTopup ? `Перевод подтверждён: ${amount} ₽ зачислено на баланс.` : `Оплата ${amount} ₽ подтверждена.`;
  const messageRef = doc(collection(db, "chats", order.chatId, "messages"));
  const batch = writeBatch(db);
  if (isTopup) {
    batch.update(doc(db, "users", order.ownerUid), {
      balance: amountToCredit,
      updatedAt: serverTimestamp(),
    });
  }
  batch.update(orderRef, {
    paid: true,
    paidAt: serverTimestamp(),
    status: nextStatus,
    paymentMethod: "manual_transfer",
    updatedAt: serverTimestamp(),
  });
  batch.update(chatRef, {
    paid: true,
    paidAt: serverTimestamp(),
    status: nextStatus,
    paymentMethod: "manual_transfer",
    updatedAt: serverTimestamp(),
    lastMessageId: messageRef.id,
    lastMessageText: text,
    lastMessageFromAdmin: true,
    lastMessageTime: "12:03",
    lastMessageAt: serverTimestamp(),
  });
  batch.set(messageRef, {
    senderUid: uid,
    senderName: profile.name,
    text,
    fromAdmin: true,
    time: "12:03",
    createdAt: serverTimestamp(),
    isSystem: true,
  });
  await batch.commit();
}

async function main() {
  await env.clearFirestore();
  await seedProfiles();
  await env.withSecurityRulesDisabled(async (context) => {
    const db = context.firestore();
    await setDoc(doc(db, "config", "advent"), makeAdventConfig());
    await setDoc(doc(db, "config", "winter"), {
      mode: "off",
      intensity: 0,
      excavatorTriggeredAt: null,
      excavatorEventId: 0,
    });
  });
  const customerDb = actorDb("customer");
  const otherDb = actorDb("other");
  const creatorDb = actorDb("creator");
  const adminDb = actorDb("admin");
  const uppercaseAdminDb = actorDb("uppercaseAdmin");
  const moderatorDb = actorDb("moderator");
  const supportDb = actorDb("support");
  const freshDb = actorDb("freshEngagementProfile");
  const freshUid = "freshEngagementProfile";
  const freshAccountId = "FRESH123456";
  const freshProfileBatch = writeBatch(freshDb);
  freshProfileBatch.set(doc(freshDb, "accountIds", freshAccountId), {
    uid: freshUid,
    createdAt: serverTimestamp(),
  });
  freshProfileBatch.set(doc(freshDb, "users", freshUid), {
    id: freshUid,
    accountId: freshAccountId,
    email: "fresh@example.test",
    name: "Fresh customer",
    avatarUrl: "",
    bio: "",
    balance: 0,
    rank: "none",
    role: "user",
    blocked: false,
    referralCode: "",
    referralCount: 0,
    referredUsers: [],
    referralEarned: 0,
    streakDays: 0,
    lastStreakClaimDate: "",
    lastStreakClaimAt: null,
    dailyStreakPromoCode: "",
    dailyStreakPromoExpiresAt: null,
    createdAt: serverTimestamp(),
    updatedAt: serverTimestamp(),
  });
  await assertSucceeds(freshProfileBatch.commit());
  await env.withSecurityRulesDisabled(async (context) => {
    await updateDoc(doc(context.firestore(), "users", freshUid), {
      referredByUid: "trusted-inviter",
      referralAttributionAt: serverTimestamp(),
    });
  });
  await assertSucceeds(updateDoc(doc(adminDb, "users", freshUid), {
    balance: 10,
    updatedAt: serverTimestamp(),
  }));

  await assertSucceeds(getDoc(doc(customerDb, "config", "advent")));
  await assertSucceeds(getDoc(doc(customerDb, "config", "winter")));
  await assertSucceeds(getDoc(doc(customerDb, "config", "app_version")));
  await assertSucceeds(getDoc(doc(customerDb, "config", "broadcast_push")));
  await assertSucceeds(setDoc(doc(adminDb, "config", "app_version"), {
    webVersion: "1.6.7", apkVersion: "1.6.7", apkUrl: "https://updates.example.test/FedrikoShops.apk",
    releaseNotes: "Обновление приложения", updatedAt: serverTimestamp(),
  }));
  await assertFails(setDoc(doc(customerDb, "config", "app_version"), {
    webVersion: "9.9.9", apkVersion: "9.9.9", apkUrl: "", releaseNotes: "Подмена", updatedAt: serverTimestamp(),
  }));
  await assertFails(setDoc(doc(adminDb, "config", "app_version"), {
    webVersion: "not-a-version", apkVersion: "1.6.7", apkUrl: "http://updates.example.test/app.apk",
    releaseNotes: "Некорректная версия", updatedAt: serverTimestamp(),
  }));
  await assertSucceeds(setDoc(doc(adminDb, "config", "broadcast_push"), {
    title: "Новости Fedriko Shops", body: "Появилось обновление.", createdAt: serverTimestamp(),
  }));
  await assertSucceeds(getDoc(doc(customerDb, "config", "broadcast_push")));
  await assertFails(setDoc(doc(customerDb, "config", "broadcast_push"), {
    title: "Подмена", body: "Нельзя писать от имени администратора.", createdAt: serverTimestamp(),
  }));
  await assertFails(getDoc(doc(customerDb, "config", "store")));
  await assertFails(setDoc(doc(customerDb, "config", "winter"), { mode: "blizzard", intensity: 4 }));
  await assertFails(setDoc(doc(creatorDb, "config", "winter"), { mode: "blizzard", intensity: 4 }));
  await assertSucceeds(setDoc(doc(uppercaseAdminDb, "config", "winter"), { mode: "light", intensity: 1 }));
  await assertSucceeds(setDoc(doc(adminDb, "config", "winter"), { mode: "off", intensity: 0 }));

  const order = await createOrderRequest(customerDb, "customer", { suffix: "invoice-security" });
  await assertSucceeds(getDoc(order.orderRef));
  await assertFails(getDoc(doc(otherDb, "orders", order.orderId)));
  await assertFails(getDoc(doc(supportDb, "orders", order.orderId)));
  await assertFails(getDocs(query(collection(supportDb, "orders"), limit(10))));
  await assertSucceeds(getDoc(doc(moderatorDb, "orders", order.orderId)));
  await assertFails(getDoc(doc(otherDb, "chats", order.chatId)));
  await assertSucceeds(getDocs(collection(customerDb, "chats", order.chatId, "messages")));
  await assertFails(getDocs(collection(otherDb, "chats", order.chatId, "messages")));
  await assertSucceeds(sendMessage(customerDb, order.chatId, "customer", "Уточню детали заказа."));
  await assertFails(sendMessage(otherDb, order.chatId, "other", "Чужой чат."));
  await assertFails(sendMessage(customerDb, order.chatId, "customer", "Подтверждено", { fromAdmin: true }));
  await assertFails(sendMessage(customerDb, order.chatId, "customer", "Имя подменено.", { senderName: "Admin" }));
  await assertSucceeds(sendMessage(customerDb, order.chatId, "customer", "Чек прикреплён.", {
    attachment: { url: "data:image/png;base64,aGVsbG8=", name: "receipt.png", isImage: true },
  }));
  await assertFails(sendMessage(customerDb, order.chatId, "customer", "Ссылка приложена.", {
    attachment: { url: "https://example.com/receipt.png", name: "receipt.png", isImage: true },
  }));

  const bundleItems = [{ productId: "skins", title: "Скины", tierName: "Обычный", quantity: 3, unitPrice: 10 }];
  const bundleOrder = await createOrderRequest(customerDb, "customer", {
    suffix: "bundle-valid",
    bundle: { bundleItems, bundleSubtotal: 30, bundleDiscount: 3, bundleTotal: 27 },
  });
  await assertSucceeds(getDoc(bundleOrder.orderRef));
  await assertSucceeds(getDoc(bundleOrder.chatRef));
  assert.deepEqual((await getDoc(bundleOrder.orderRef)).data().bundleItems, bundleItems,
    "a single bundle order retains its selected lines alongside the associated chat");
  await assertFails(createOrderRequest(customerDb, "customer", {
    suffix: "bundle-bad-total",
    bundle: { bundleItems, bundleSubtotal: 30, bundleDiscount: 3, bundleTotal: 28 },
  }));
  await assertFails(createOrderRequest(customerDb, "customer", {
    suffix: "bundle-bad-subtotal",
    bundle: { bundleItems, bundleSubtotal: 300, bundleDiscount: 30, bundleTotal: 270 },
  }));
  await assertFails(createOrderRequest(customerDb, "customer", {
    suffix: "bundle-bad-discount",
    bundle: { bundleItems, bundleSubtotal: 30, bundleDiscount: 2, bundleTotal: 28 },
  }));
  await assertFails(createOrderRequest(customerDb, "customer", {
    suffix: "bundle-bad-line",
    bundle: { bundleItems: [{ ...bundleItems[0], unitPrice: 100001 }], bundleSubtotal: 30, bundleDiscount: 3, bundleTotal: 27 },
  }));
  await assertFails(createOrderRequest(customerDb, "customer", {
    suffix: "bundle-too-many-units",
    bundle: {
      bundleItems: [
        { productId: "skins", title: "Скины", tierName: "Обычный", quantity: 99, unitPrice: 10 },
        { productId: "packs", title: "Пак", tierName: "Обычный", quantity: 2, unitPrice: 10 },
      ],
      bundleSubtotal: 1010,
      bundleDiscount: 101,
      bundleTotal: 909,
    },
  }));

  await assertFails(updateDoc(order.orderRef, { status: "making", paid: true, updatedAt: serverTimestamp() }));
  await assertFails(updateDoc(order.chatRef, { status: "making", paid: true, updatedAt: serverTimestamp() }));
  await assertFails(updateDoc(doc(customerDb, "users", "customer"), { balance: 999 }));
  await assertFails(issueInvoice(customerDb, "customer", order));
  await assertFails(issueInvoice(moderatorDb, "moderator", order));
  await assertFails(issueInvoice(supportDb, "support", order));
  await assertSucceeds(issueInvoice(creatorDb, "creator", order));
  await assertFails(confirmPayment(customerDb, "customer", order));
  await assertFails(confirmPayment(moderatorDb, "moderator", order));
  await assertFails(confirmPayment(supportDb, "support", order));
  await assertSucceeds(confirmPayment(adminDb, "admin", order));
  await assertFails(updateDoc(order.orderRef, { status: "ready", updatedAt: serverTimestamp() }));

  const topup = await createOrderRequest(customerDb, "customer", { purpose: "topup", suffix: "balance-credit" });
  await assertFails(createOrderRequest(customerDb, "customer", {
    purpose: "topup",
    suffix: "bundle-forbidden",
    bundle: { bundleItems: [{ productId: "skins", title: "Скины", tierName: "Обычный", quantity: 1, unitPrice: 10 }], bundleSubtotal: 10, bundleDiscount: 0, bundleTotal: 10 },
  }));
  await assertFails(confirmPayment(customerDb, "customer", topup, { amountToCredit: topup.amount }));
  await assertSucceeds(confirmPayment(adminDb, "admin", topup, { amountToCredit: topup.amount }));
  await assertFails(confirmPayment(adminDb, "admin", topup, { amountToCredit: topup.amount * 2 }));
  const creditedUser = await getDoc(doc(customerDb, "users", "customer"));
  assert.equal(creditedUser.data().balance, topup.amount, "staff-confirmed top-up credits the owner's balance");

  const customerProfileRef = doc(customerDb, "users", "customer");
  for (const engagementPatch of [
    { referralCode: "FED-ABC234" },
    { referralCount: 1 },
    { referredUsers: ["other"] },
    { referralEarned: 25 },
    { streakDays: 1 },
    { lastStreakClaimDate: "2026-12-20" },
    { dailyStreakPromoCode: "STREAK0123456789" },
    { dailyStreakPromoExpiresAt: Date.now() + 86400000 },
  ]) {
    await assertFails(updateDoc(customerProfileRef, { ...engagementPatch, updatedAt: serverTimestamp() }));
  }
  await assertFails(getDoc(doc(customerDb, "referralCodes", "FED-ABC234")));
  await assertFails(getDocs(collection(customerDb, "referralCodes")));
  await assertFails(setDoc(doc(customerDb, "referralCodes", "FED-ABC234"), { uid: "customer" }));

  const privatePromoRef = doc(adminDb, "promoCodes", "private-streak-rule-test");
  await assertSucceeds(setDoc(privatePromoRef, {
    id: "streak_rule_test", code: "STREAKRULETEST", type: "discount", amount: 10, discount: 10,
    active: true, public: false, assignedUserId: "customer", maxUses: 1, usageCount: 0, oncePerUser: true,
  }));
  await assertSucceeds(getDoc(doc(customerDb, "promoCodes", "private-streak-rule-test")));
  await assertFails(getDoc(doc(otherDb, "promoCodes", "private-streak-rule-test")));
  await assertFails(setDoc(doc(customerDb, "promoCodes", "forged-streak-promo"), {
    code: "STREAKFORGED", type: "discount", amount: 100, active: true, assignedUserId: "customer",
  }));

  await assertAdventSucceeds("atomic balance claim", claimAdventDay(customerDb, "customer", 1));
  await assertSucceeds(getDocs(collection(customerDb, "users", "customer", "adventClaims")));
  await assertFails(claimAdventDay(customerDb, "customer", 1));
  await assertFails(setDoc(doc(customerDb, "users", "customer", "adventClaims", "2026-12-21"), {
    uid: "customer", seasonStartYear: 2026, day: 2, date: "2026-12-21",
    type: "balance", amount: 10, wheelId: null, creditType: null, rankId: null, claimedAt: serverTimestamp(),
  }));
  await assertFails(updateDoc(customerProfileRef, {
    balance: topup.amount + 40,
    updatedAt: serverTimestamp(),
    adventLastClaimDate: "2026-12-21",
    adventLastClaimSeasonStartYear: 2026,
  }));
  for (const directRewardPatch of [
    { adventCredits: { skins: 999 } },
    { adventDiscounts: { "2026-12-21": { percent: 100, claimedAt: serverTimestamp() } } },
    { adventRankRewards: { "2026-12-21": { rankId: "platinum", days: 365, claimedAt: serverTimestamp(), expiresAt: Timestamp.fromMillis(Date.now() + 365 * 86400000) } } },
    { adventRewards: { "2026-12-21": { type: "balance", amount: 100000 } } },
    { wheelBonusSpins: { wheel_paid_20: 999 } },
    { wheelPromoSpins: { wheel_paid_20: 999 } },
    { wheelPromoActivated: { wheel_paid_20: ["forged-code"] } },
    { wheelUsage: { wheel_paid_20: { lastSpinAt: Date.now() } } },
    { wheelSpinHistory: [{ id: "forged-spin", wheelId: "wheel_paid_20" }] },
    { wheelItemCredits: { skins: 999 } },
  ]) {
    await assertFails(updateDoc(customerProfileRef, { ...directRewardPatch, updatedAt: serverTimestamp() }));
  }
  await assertFails(setDoc(doc(customerDb, "users", "customer", "wheelState", "wheel_paid_20"), {
    spins: 999,
    balance: 0,
    updatedAt: serverTimestamp(),
  }));
  await assertAdventSucceeds("premium spin credited to the profile", claimAdventDay(customerDb, "customer", 5));
  await assertAdventSucceeds("repeat bonus spins accumulate on the profile", claimAdventDay(customerDb, "customer", 10));
  await assertAdventSucceeds("free skin credits accumulated atomically", claimAdventDay(customerDb, "customer", 3));
  await assertAdventSucceeds("rank reward and expiry are recorded atomically", claimAdventDay(customerDb, "customer", 11));
  await assertAdventSucceeds("discount is recorded atomically", claimAdventDay(customerDb, "customer", 14));
  await assertFails(claimAdventDay(customerDb, "customer", 8, { profileAmount: 1 }));
  await assertFails(claimAdventDay(customerDb, "customer", 4, { claimPatch: { creditType: "packs" } }));

  const rewardedUser = await getDoc(customerProfileRef);
  assert.equal(rewardedUser.data().balance, topup.amount + 20, "the Advent balance claim credits only the configured amount");
  assert.equal(rewardedUser.data().wheelBonusSpins.wheel_paid_20, 3, "spin claims accumulate in the matching profile counter");
  assert.equal(rewardedUser.data().adventCredits.skins, 1, "free-item claims increase the matching profile counter");
  assert.equal(rewardedUser.data().adventRankRewards["2026-12-30"].rankId, "silver", "rank claims are retained on the profile");
  assert.equal(rewardedUser.data().rank, "silver", "rank claims activate a profile without an existing rank");
  assert.equal(rewardedUser.data().adventDiscounts["2027-01-02"].percent, 15, "discount claims are retained on the profile");
  assert.deepEqual(Object.keys(rewardedUser.data().adventRewards).sort(), [
    "2026-12-20", "2026-12-22", "2026-12-24", "2026-12-29", "2026-12-30", "2027-01-02",
  ]);

  await env.withSecurityRulesDisabled(async (context) => {
    await updateDoc(doc(context.firestore(), "users", "other"), { rank: null });
  });
  await assertAdventSucceeds("rank reward activates a profile with a null rank", claimAdventDay(otherDb, "other", 11));
  assert.equal((await getDoc(doc(otherDb, "users", "other"))).data().rank, "silver");

  const testCalendar = makeAdventConfig({ testMode: true });
  await assertFails(setDoc(doc(creatorDb, "config", "advent"), testCalendar));
  await assertAdventSucceeds("admin writes test calendar", setDoc(doc(adminDb, "config", "advent"), testCalendar));
  await assertFails(claimAdventDay(customerDb, "customer", 6));
  await assertAdventSucceeds("admin can claim a premium spin in test mode", claimAdventDay(adminDb, "admin", 5));
  await assertFails(claimAdventDay(adminDb, "admin", 5));
  await assertAdventSucceeds("admin can claim a ranks-wheel spin in test mode", claimAdventDay(adminDb, "admin", 6));
  await assertAdventSucceeds("admin can claim an item credit in test mode", claimAdventDay(adminDb, "admin", 3));
  await assertAdventSucceeds("admin can claim a time-limited rank in test mode", claimAdventDay(adminDb, "admin", 11));
  await assertAdventSucceeds("admin can claim a discount in test mode", claimAdventDay(adminDb, "admin", 14));

  await assertFails(claimAdventDay(adminDb, "admin", 16));
  await assertFails(claimAdventDay(adminDb, "admin", 17));

  const configuredFinalDays = makeAdventConfig({ testMode: true });
  configuredFinalDays.days[15] = {
    ...configuredFinalDays.days[15], type: "balance", amount: 25,
    title: "+25 ₽ за настройку дня 16", claimable: true,
  };
  configuredFinalDays.days[16] = {
    ...configuredFinalDays.days[16], type: "credit", amount: 2, creditType: "avatars",
    title: "2 аватарки за настройку дня 17", claimable: true,
  };
  await assertAdventSucceeds("admin can configure claimable day 16", setDoc(doc(adminDb, "config", "advent"), configuredFinalDays));
  await assertAdventSucceeds("configured day 16 reward can be claimed", claimAdventDay(adminDb, "admin", 16));
  await assertAdventSucceeds("configured day 17 reward can be claimed", claimAdventDay(adminDb, "admin", 17));
  const configuredAdmin = await getDoc(doc(adminDb, "users", "admin"));
  assert.equal(configuredAdmin.data().balance, 25, "configured day 16 credits its saved balance reward");
  assert.equal(configuredAdmin.data().adventCredits.avatars, 2, "configured day 17 credits its saved item reward");

  await createSupportChat(customerDb, "customer");
  await assertSucceeds(sendMessage(supportDb, "customer", "support", "Поддержка на связи.", { fromAdmin: true }));
  await assertFails(sendMessage(supportDb, "customer", "support", "Оплата подтверждена.", { fromAdmin: true, isSystem: true }));
  await assertSucceeds(getDocs(query(collection(supportDb, "chats"), limit(10))));
  await assertFails(getDocs(collection(supportDb, "users")));

  await assertSucceeds(getDoc(doc(adminDb, "orders", order.orderId)));
  await assertSucceeds(getDocs(query(collection(adminDb, "chats"), limit(10))));
  console.log("Firestore Rules Emulator tests passed: private store access, admin-only config, immutable Advent claims with atomic profile rewards for balance, spins, credits, ranks, and discounts, unavailable days 16–17, test-mode admin checks, customer isolation, top-up credit, and staff chat access.");
}

try {
  await main();
} finally {
  await env.cleanup();
}
