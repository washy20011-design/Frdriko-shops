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
        claimable: day <= 15 && reward.type !== "disabled",
        wide: day === 12,
      };
    }),
  };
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

async function createOrderRequest(db, ownerUid, { purpose = "order", suffix = "one" } = {}) {
  const profile = profiles[ownerUid];
  const orderId = `${purpose}_${suffix}`;
  const chatId = `order_${orderId}`;
  const orderRef = doc(db, "orders", orderId);
  const chatRef = doc(db, "chats", chatId);
  const messageRef = doc(collection(db, "chats", chatId, "messages"));
  const isTopup = purpose === "topup";
  const amount = isTopup ? 50 : 0;
  const itemId = isTopup ? "topup" : "skins";
  const itemTitle = isTopup ? "Пополнение баланса" : "Скин на заказ (Обычный)";
  const tierName = isTopup ? "" : "Обычный";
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

  await assertSucceeds(getDoc(doc(customerDb, "config", "advent")));
  await assertSucceeds(getDoc(doc(customerDb, "config", "winter")));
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
  await assertFails(confirmPayment(customerDb, "customer", topup, { amountToCredit: topup.amount }));
  await assertSucceeds(confirmPayment(adminDb, "admin", topup, { amountToCredit: topup.amount }));
  await assertFails(confirmPayment(adminDb, "admin", topup, { amountToCredit: topup.amount * 2 }));
  const creditedUser = await getDoc(doc(customerDb, "users", "customer"));
  assert.equal(creditedUser.data().balance, topup.amount, "staff-confirmed top-up credits the owner's balance");

  const customerProfileRef = doc(customerDb, "users", "customer");
  const customerClaimRef = doc(customerDb, "users", "customer", "adventClaims", "2026-12-20");
  const balanceClaimBatch = writeBatch(customerDb);
  balanceClaimBatch.set(customerClaimRef, {
    uid: "customer",
    seasonStartYear: 2026,
    day: 1,
    date: "2026-12-20",
    type: "balance",
    amount: 20,
    wheelId: null,
    claimedAt: serverTimestamp(),
  });
  balanceClaimBatch.update(customerProfileRef, {
    balance: topup.amount + 20,
    updatedAt: serverTimestamp(),
    adventLastClaimDate: "2026-12-20",
    adventLastClaimSeasonStartYear: 2026,
  });
  await assertAdventSucceeds("atomic balance claim", balanceClaimBatch.commit());
  await assertSucceeds(getDocs(collection(customerDb, "users", "customer", "adventClaims")));
  await assertFails(setDoc(customerClaimRef, {
    uid: "customer", seasonStartYear: 2026, day: 1, date: "2026-12-20",
    type: "balance", amount: 20, wheelId: null, claimedAt: serverTimestamp(),
  }));
  await assertFails(updateDoc(customerProfileRef, {
    balance: topup.amount + 40,
    updatedAt: serverTimestamp(),
    adventLastClaimDate: "2026-12-21",
    adventLastClaimSeasonStartYear: 2026,
  }));
  const rewardedUser = await getDoc(customerProfileRef);
  assert.equal(rewardedUser.data().balance, topup.amount + 20, "an eligible advent claim credits only the configured balance reward");

  const testCalendar = makeAdventConfig({ testMode: true });
  await assertFails(setDoc(doc(creatorDb, "config", "advent"), testCalendar));
  await assertAdventSucceeds("admin writes test calendar", setDoc(doc(adminDb, "config", "advent"), testCalendar));
  await assertFails(setDoc(doc(customerDb, "users", "customer", "adventClaims", "2026-12-24"), {
    uid: "customer", seasonStartYear: 2026, day: 5, date: "2026-12-24",
    type: "spins", amount: 1, wheelId: "wheel_paid_20", claimedAt: serverTimestamp(),
  }));
  await assertAdventSucceeds("admin creates premium-spin claim in test mode", setDoc(doc(adminDb, "users", "admin", "adventClaims", "2026-12-24"), {
    uid: "admin", seasonStartYear: 2026, day: 5, date: "2026-12-24",
    type: "spins", amount: 1, wheelId: "wheel_paid_20", claimedAt: serverTimestamp(),
  }));
  await assertFails(setDoc(doc(adminDb, "users", "admin", "adventClaims", "2026-12-24"), {
    uid: "admin", seasonStartYear: 2026, day: 5, date: "2026-12-24",
    type: "spins", amount: 1, wheelId: "wheel_paid_20", claimedAt: serverTimestamp(),
  }));
  await assertAdventSucceeds("admin creates ranks-wheel claim in test mode", setDoc(doc(adminDb, "users", "admin", "adventClaims", "2026-12-25"), {
    uid: "admin", seasonStartYear: 2026, day: 6, date: "2026-12-25",
    type: "spins", amount: 1, wheelId: "wheel_ranks_basic", claimedAt: serverTimestamp(),
  }));

  await assertFails(setDoc(doc(customerDb, "users", "customer", "adventClaims", "2026-12-22"), {
    uid: "customer", seasonStartYear: 2026, day: 3, date: "2026-12-22",
    type: "credit", amount: 1, wheelId: null, creditType: "skins", rankId: null, claimedAt: serverTimestamp(),
  }));
  await assertAdventSucceeds("admin creates free-skin claim in test mode", setDoc(doc(adminDb, "users", "admin", "adventClaims", "2026-12-22"), {
    uid: "admin", seasonStartYear: 2026, day: 3, date: "2026-12-22",
    type: "credit", amount: 1, wheelId: null, creditType: "skins", rankId: null, claimedAt: serverTimestamp(),
  }));
  await assertFails(setDoc(doc(adminDb, "users", "admin", "adventClaims", "2026-12-23"), {
    uid: "admin", seasonStartYear: 2026, day: 4, date: "2026-12-23",
    type: "credit", amount: 1, wheelId: null, creditType: "packs", rankId: null, claimedAt: serverTimestamp(),
  }));
  await assertAdventSucceeds("admin creates Fedriko Status claim in test mode", setDoc(doc(adminDb, "users", "admin", "adventClaims", "2026-12-30"), {
    uid: "admin", seasonStartYear: 2026, day: 11, date: "2026-12-30",
    type: "rank", amount: 3, wheelId: null, creditType: null, rankId: "silver", claimedAt: serverTimestamp(),
  }));
  await assertAdventSucceeds("admin creates 15% discount claim in test mode", setDoc(doc(adminDb, "users", "admin", "adventClaims", "2027-01-02"), {
    uid: "admin", seasonStartYear: 2026, day: 14, date: "2027-01-02",
    type: "discount", amount: 15, wheelId: null, creditType: null, rankId: null, claimedAt: serverTimestamp(),
  }));

  const redemptionCases = [
    { label: "premium spin", date: "2026-12-24", day: 5, type: "spins", amount: 1, wheelId: "wheel_paid_20", creditType: null, rankId: null },
    { label: "ranks-wheel spin", date: "2026-12-25", day: 6, type: "spins", amount: 1, wheelId: "wheel_ranks_basic", creditType: null, rankId: null },
    { label: "free skin", date: "2026-12-22", day: 3, type: "credit", amount: 1, wheelId: null, creditType: "skins", rankId: null },
    { label: "three-day status", date: "2026-12-30", day: 11, type: "rank", amount: 3, wheelId: null, creditType: null, rankId: "silver" },
    { label: "15 percent discount", date: "2027-01-02", day: 14, type: "discount", amount: 15, wheelId: null, creditType: null, rankId: null },
  ];
  for (const item of redemptionCases) {
    await assertAdventSucceeds(`create ${item.label} redemption`, setDoc(doc(adminDb, "adventRedemptions", `admin_${item.date}`), {
      uid: "admin", claimDate: item.date, day: item.day, type: item.type, amount: item.amount,
      wheelId: item.wheelId, creditType: item.creditType, rankId: item.rankId,
      status: "pending", createdAt: serverTimestamp(),
    }));
  }
  await assertFails(setDoc(doc(adminDb, "adventRedemptions", "admin_2027-01-02"), {
    uid: "admin", claimDate: "2027-01-02", day: 14, type: "discount", amount: 100,
    wheelId: null, creditType: null, rankId: null, status: "pending", createdAt: serverTimestamp(),
  }));
  await assertFails(getDoc(doc(customerDb, "adventRedemptions", "admin_2026-12-22")));
  await assertFails(getDocs(collection(customerDb, "adventRedemptions")));
  await assertSucceeds(getDocs(collection(adminDb, "adventRedemptions")));
  await assertFails(updateDoc(doc(creatorDb, "adventRedemptions", "admin_2026-12-22"), {
    status: "fulfilled", fulfilledBy: "creator", fulfilledAt: serverTimestamp(),
    updatedAt: serverTimestamp(), fulfillmentNote: "unauthorized",
  }));
  const fulfilledRedemptionRef = doc(adminDb, "adventRedemptions", "admin_2026-12-22");
  await assertAdventSucceeds("admin confirms a redemption after manual fulfillment", updateDoc(fulfilledRedemptionRef, {
    status: "fulfilled", fulfilledBy: "admin", fulfilledAt: serverTimestamp(),
    updatedAt: serverTimestamp(), fulfillmentNote: "Granted by staff",
  }));
  await assertFails(updateDoc(fulfilledRedemptionRef, {
    status: "fulfilled", fulfilledBy: "admin", fulfilledAt: serverTimestamp(),
    updatedAt: serverTimestamp(), fulfillmentNote: "Duplicate fulfillment",
  }));

  await assertFails(setDoc(doc(adminDb, "users", "admin", "adventClaims", "2027-01-04"), {
    uid: "admin", seasonStartYear: 2026, day: 16, date: "2027-01-04",
    type: "balance", amount: 50, wheelId: null, creditType: null, rankId: null, claimedAt: serverTimestamp(),
  }));
  await assertFails(setDoc(doc(adminDb, "users", "admin", "adventClaims", "2027-01-05"), {
    uid: "admin", seasonStartYear: 2026, day: 17, date: "2027-01-05",
    type: "balance", amount: 50, wheelId: null, creditType: null, rankId: null, claimedAt: serverTimestamp(),
  }));

  await createSupportChat(customerDb, "customer");
  await assertSucceeds(sendMessage(supportDb, "customer", "support", "Поддержка на связи.", { fromAdmin: true }));
  await assertFails(sendMessage(supportDb, "customer", "support", "Оплата подтверждена.", { fromAdmin: true, isSystem: true }));
  await assertSucceeds(getDocs(query(collection(supportDb, "chats"), limit(10))));
  await assertFails(getDocs(collection(supportDb, "users")));

  await assertSucceeds(getDoc(doc(adminDb, "orders", order.orderId)));
  await assertSucceeds(getDocs(query(collection(adminDb, "chats"), limit(10))));
  console.log("Firestore Rules Emulator tests passed: private store access, admin-only config, immutable Advent claims, atomic balance rewards, single-use redemption requests for credits/ranks/discounts/spins, admin-only fulfillment, unavailable days 16–17, test-mode admin checks, customer isolation, top-up credit, and staff chat access.");
}

try {
  await main();
} finally {
  await env.cleanup();
}
