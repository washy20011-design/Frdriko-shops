import { getApps, initializeApp } from "./firebase-app.js";
import {
  createUserWithEmailAndPassword,
  EmailAuthProvider,
  getAuth,
  onAuthStateChanged,
  reauthenticateWithCredential,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signOut,
  updateEmail,
  updateProfile,
} from "./firebase-auth.js";
import {
  collection,
  deleteDoc,
  doc,
  getDoc,
  getDocs,
  getFirestore,
  limit,
  orderBy,
  query,
  runTransaction,
  serverTimestamp,
  setDoc,
  Timestamp,
  updateDoc,
  where,
  writeBatch,
} from "./firebase-firestore.js";
import {
  buildAdventConfig,
  createDefaultAdventConfig,
  normalizeAdventConfig,
  normalizeWinterMode,
  timestampMillis,
  tryNormalizeAdventConfig,
  winterIntensity,
} from "./offline-config.js";

const BUILD_VERSION = "1.6.7";
const DEFAULT_SITE_VERSION = "1.6.7";
const PROJECT_ID = "fedriko-shops-69a15";
// Mirrored from app.py:TBANK_PHONE, the site's current manual-transfer destination.
// This APK uses bank transfer instructions only; no online acquiring is connected.
const SITE_TRANSFER_DETAILS = Object.freeze({ bankName: "Т-Банк", phone: "+79879067951" });
function resolveTransferDetails(value) {
  const bankName = trimString(value?.bankName || SITE_TRANSFER_DETAILS.bankName, 40);
  const phone = trimString(value?.phone || SITE_TRANSFER_DETAILS.phone, 40);
  const digits = phone.replace(/\D/g, "");
  if (!bankName || !/^[+0-9()\s-]{10,24}$/.test(phone) || digits.length < 10 || digits.length > 15) return clone(SITE_TRANSFER_DETAILS);
  return { bankName, phone };
}
const firebaseConfig = Object.freeze({
  apiKey: "AIzaSyCbGdy_QO3EDVbc_fmPVjLd686indHnSGw",
  authDomain: `${PROJECT_ID}.firebaseapp.com`,
  projectId: PROJECT_ID,
  storageBucket: `${PROJECT_ID}.firebasestorage.app`,
  messagingSenderId: "393723998771",
  appId: "1:393723998771:android:c30cee32bc86c1eeffa946",
});

window.__FIREBASE_CONFIG__ = firebaseConfig;
const app = getApps().length ? getApps()[0] : initializeApp(firebaseConfig);
const auth = getAuth(app);
const db = getFirestore(app);
window.firebaseAuthInstance = auth;
window.__fedrikoFirestore = { app, auth, db };

const configRef = doc(db, "config", "store");
const publicStoreRef = doc(db, "public", "store");
const adventConfigRef = doc(db, "config", "advent");
const winterConfigRef = doc(db, "config", "winter");
const appVersionRef = doc(db, "config", "app_version");
const broadcastPushRef = doc(db, "config", "broadcast_push");
const FALLBACK_APP_VERSION = Object.freeze({ webVersion: DEFAULT_SITE_VERSION, apkVersion: DEFAULT_SITE_VERSION, apkUrl: "", releaseNotes: "" });
const defaultNavTabs = {
  showcase: { label: "Витрина", visible: true, merged_with: null, order: 0, custom: false, url: "" },
  ranks: { label: "Звания", visible: true, merged_with: null, order: 1, custom: false, url: "" },
  wheel: { label: "Колесо фортуны", visible: true, merged_with: null, order: 2, custom: false, url: "" },
  chats: { label: "Чаты", visible: true, merged_with: null, order: 3, custom: false, url: "" },
};
const DEFAULT_CATEGORIES = [
  { id: "mods", title: "Товары для модов" },
  { id: "ranks", title: "Звания и привилегии" },
];
const exportSectionNames = ["siteSettings", "wheels", "ads", "socials"];
const USER_FIELDS = [
  "id", "accountId", "email", "name", "avatarUrl", "bio", "balance", "rank", "role", "blocked",
  "createdAt", "updatedAt", "registeredAt", "lastSeen", "rankDiscount", "rankUsesLeft",
  "rankUnlimitedDiscount", "rankExpiresAt", "rankQueue", "sellableRanks", "sellRate",
  "accountIdChangedAt", "accountIdChangeHistory", "freeContentUsed", "freeSkinsUsed",
  "freeAvatarsUsed", "freePackLastAt", "freeContentResetAt", "freeContentMonth",
  "adventRewards", "adventCredits", "adventDiscounts", "adventRankRewards", "wheelBonusSpins",
  "wheelPromoSpins", "wheelUsage", "wheelItemCredits", "referralCode", "referralCount", "referralEarned",
  "streakDays", "lastStreakClaimDate", "lastStreakClaimAt", "dailyStreakPromoCode", "dailyStreakPromoExpiresAt",
];
let authReadyResolver;
let authReadySettled = false;
const authReady = new Promise((resolve) => {
  authReadyResolver = resolve;
});
window.waitForFirebaseAuth = async (timeoutMs = 3500) => {
  if (authReadySettled) return auth;
  try {
    return await Promise.race([authReady, new Promise((resolve) => setTimeout(() => resolve(auth), timeoutMs))]);
  } catch (_) {
    return auth;
  }
};
window.ensureFirebaseLoaded = async () => ({ app, auth, db });
window.getFedrikoSessionToken = () => "";
window.setFedrikoSessionToken = () => {};
window.hasSavedAccountSession = (uid) => {
  try {
    const accounts = JSON.parse(localStorage.getItem("fedriko_accounts") || "{}");
    return Boolean(auth.currentUser && auth.currentUser.uid === String(uid));
  } catch (_) {
    return false;
  }
};

const clone = (value) => {
  if (value === undefined) return undefined;
  return JSON.parse(JSON.stringify(value));
};
function normalizeFirestoreValue(value) {
  if (value == null) return value;
  if (typeof value.toMillis === "function") return value.toMillis();
  if (Array.isArray(value)) return value.map(normalizeFirestoreValue);
  if (typeof value === "object") {
    const result = {};
    for (const [key, item] of Object.entries(value)) result[key] = normalizeFirestoreValue(item);
    return result;
  }
  return value;
}
function safeId(value, prefix = "item") {
  const id = String(value || "").trim();
  if (/^[A-Za-z0-9_-]{1,120}$/.test(id)) return id;
  return `${prefix}_${crypto.randomUUID().replaceAll("-", "")}`;
}
function trimString(value, max = 500) {
  return String(value ?? "").trim().slice(0, max);
}
function canonicalRole(role) {
  return String(role || "").trim().toLowerCase();
}
function isStaffRole(role) {
  return ["admin", "creator", "moderator"].includes(canonicalRole(role));
}
function isChatStaffRole(role) {
  return isStaffRole(role) || canonicalRole(role) === "support";
}
function isPrivilegedRole(role) {
  return ["admin", "creator"].includes(canonicalRole(role));
}
function isAdminRole(role) {
  return canonicalRole(role) === "admin";
}
function toPublicUser(user) {
  const source = normalizeFirestoreValue(user || {});
  const result = {};
  for (const field of USER_FIELDS) {
    if (source[field] !== undefined) result[field] = source[field];
  }
  for (const key of Object.keys(result)) {
    if (/(password|token|secret|hash|session|credential)/i.test(key)) delete result[key];
  }
  if (result.role !== undefined) result.role = canonicalRole(result.role) || "user";
  return result;
}

let seedStorePromise;
async function readSeedStore() {
  if (!seedStorePromise) {
    seedStorePromise = (async () => {
      try {
        const response = await fetch("/store_data.json", { cache: "no-store" });
        if (response.ok) {
          const data = await response.json();
          if (data && typeof data === "object") return data;
        }
      } catch (_) {}
      return {
        siteSettings: { heroImage: "", heroFit: "cover", glassVolume: 50, glassDepth: 50, nav_tabs: clone(defaultNavTabs), site_sections: clone(defaultNavTabs), glassZones: {}, wheelTabBg: { image: "", fit: "cover", blur: 0, overlay: 35 } },
        products: [], promos: [], reviews: [], users: [], chats: {}, orders: [], ads: {}, ranks: [], subscriptions: {},
        site_sections: [], wheels: [], configMeta: { schemaVersion: 2, revision: 0, history: [] }, socials: {},
      };
    })();
  }
  return clone(await seedStorePromise);
}
function normalizeStore(value, seed) {
  const store = value && typeof value === "object" ? clone(value) : clone(seed);
  for (const field of ["products", "promos", "reviews", "ranks", "wheels"]) {
    if (!Array.isArray(store[field])) store[field] = clone(seed[field] || []);
  }
  store.paymentInfo = resolveTransferDetails(store.paymentInfo || seed.paymentInfo);
  if (!store.siteSettings || typeof store.siteSettings !== "object") store.siteSettings = clone(seed.siteSettings || {});
  if (!store.ads || typeof store.ads !== "object") store.ads = clone(seed.ads || {});
  if (!store.socials || typeof store.socials !== "object") store.socials = clone(seed.socials || {});
  if (!store.configMeta || typeof store.configMeta !== "object") store.configMeta = { schemaVersion: 2, revision: 0, history: [] };
  store.configMeta.schemaVersion = 2;
  if (!Number.isFinite(Number(store.configMeta.revision))) store.configMeta.revision = 0;
  if (!Array.isArray(store.configMeta.history)) store.configMeta.history = [];
  if (!store.siteSettings.nav_tabs) store.siteSettings.nav_tabs = clone(defaultNavTabs);
  return store;
}
async function getCurrentRole(force = false) {
  const user = auth.currentUser;
  if (!user) return "";
  try {
    const snapshot = await getDoc(doc(db, "users", user.uid));
    return snapshot.exists() ? canonicalRole(snapshot.data().role || "user") : "user";
  } catch (error) {
    if (!force && window.currentFirebaseUser?.id === user.uid) return canonicalRole(window.currentFirebaseUser.role || "user");
    throw error;
  }
}
async function requireAuthenticated() {
  if (!auth.currentUser) throw Object.assign(new Error("Для этого действия необходимо войти в аккаунт."), { status: 401 });
  return auth.currentUser;
}
async function requireStaff({ privileged = false } = {}) {
  const user = await requireAuthenticated();
  const role = await getCurrentRole(true);
  if (privileged ? !isPrivilegedRole(role) : !isStaffRole(role)) {
    throw Object.assign(new Error("Недостаточно прав для этого действия."), { status: 403 });
  }
  return { user, role };
}
async function requireAdmin() {
  const user = await requireAuthenticated();
  const role = await getCurrentRole(true);
  if (!isAdminRole(role)) throw Object.assign(new Error("Настройки может менять только администратор."), { status: 403 });
  return { user, role };
}
async function getSeedOrPrivateStore() {
  const seed = await readSeedStore();
  try {
    const snapshot = await getDoc(configRef);
    if (snapshot.exists()) return normalizeStore(snapshot.data(), seed);
  } catch (error) {
    if (auth.currentUser) throw error;
  }
  return normalizeStore(seed, seed);
}
function sanitizeWheelForPublic(wheel) {
  const value = clone(wheel || {});
  delete value.accessPromoCodes;
  value.sectors = (Array.isArray(value.sectors) ? value.sectors : []).map((sector) => {
    const item = { ...sector };
    if (["promo", "discount_promo", "balance_promo"].includes(item.prizeType)) {
      item.prizeValue = null;
      if (item.prizeType !== "balance") item.prizeMeta = {};
    }
    return item;
  });
  return value;
}
function wheelProfileCount(map, wheelId) {
  const value = Number(map && typeof map === "object" ? map[wheelId] : 0);
  return Number.isFinite(value) ? Math.max(0, Math.floor(value)) : 0;
}
function personalizeWheel(wheel, profile, authenticated) {
  const safe = sanitizeWheelForPublic(wheel);
  const wheelId = String(safe.id || "");
  const usage = profile?.wheelUsage?.[wheelId] && typeof profile.wheelUsage[wheelId] === "object"
    ? profile.wheelUsage[wheelId]
    : {};
  const cooldown = Math.max(0, Number(safe.cooldownSeconds ?? Number(safe.cooldownHours || 0) * 3600) || 0) * 1000;
  const lastSpinAt = Number(usage.lastSpinAt) || 0;
  const nextSpinAt = Number(usage.nextSpinAt) || (cooldown && lastSpinAt ? lastSpinAt + cooldown : 0);
  return {
    ...safe,
    myPromoSpins: authenticated ? wheelProfileCount(profile?.wheelPromoSpins, wheelId) : 0,
    myBonusSpins: authenticated ? wheelProfileCount(profile?.wheelBonusSpins, wheelId) : 0,
    nextSpinAt: authenticated ? nextSpinAt : 0,
  };
}
function createPublicProjection(store) {
  const settings = clone(store.siteSettings || {});
  settings.nav_tabs = clone(defaultNavTabs);
  const version = trimString(settings.appVersion || store.appVersion || DEFAULT_SITE_VERSION, 30) || DEFAULT_SITE_VERSION;
  return {
    schemaVersion: 2,
    revision: Number(store.configMeta?.revision || 0),
    version,
    products: (store.products || []).filter((item) => item && item.hidden !== true).map(clone),
    ranks: (store.ranks || []).filter((item) => item && item.status !== "hidden").map(clone),
    ads: clone(store.ads || {}),
    socials: clone(store.socials || {}),
    settings,
    wheels: (store.wheels || []).filter((wheel) => wheel && (wheel.active === true || wheel.enabled === true)).map(sanitizeWheelForPublic),
    categories: clone(store.categories || DEFAULT_CATEGORIES),
    adventCalendar: store.adventCalendar ? clone(store.adventCalendar) : null,
    siteSections: clone(store.site_sections || settings.site_sections || []),
    winterEffects: clone(store.winterEffects || { intensity: 0, excavatorEventId: 0, updatedAt: 0 }),
    paymentInfo: resolveTransferDetails(store.paymentInfo),
    updatedAt: new Date().toISOString(),
  };
}
async function readPublicStore() {
  try {
    const snapshot = await getDoc(publicStoreRef);
    if (snapshot.exists()) {
      const store = normalizeFirestoreValue(snapshot.data());
      return { ...store, paymentInfo: resolveTransferDetails(store.paymentInfo) };
    }
  } catch (_) {}
  const seed = await readSeedStore();
  return normalizeFirestoreValue(createPublicProjection(normalizeStore(seed, seed)));
}
function storedAdventConfig(config) {
  return buildAdventConfig(config, { timestampFromMillis: (value) => Timestamp.fromMillis(value) });
}
function defaultAdventConfig() {
  return createDefaultAdventConfig({ timestampFromMillis: (value) => Timestamp.fromMillis(value), startYear: 2026 });
}
async function initializeAdventConfigIfMissing(config) {
  const stored = storedAdventConfig(config);
  try {
    return await runTransaction(db, async (transaction) => {
      const snapshot = await transaction.get(adventConfigRef);
      const current = snapshot.exists() ? normalizeFirestoreValue(snapshot.data()) : null;
      const normalizedCurrent = tryNormalizeAdventConfig(current);
      if (normalizedCurrent) return normalizedCurrent;

      // An absent, empty, or invalid document is repaired from the bundled
      // config. Rules still reserve this initialization write for admins.
      transaction.set(adventConfigRef, { ...stored, updatedAt: serverTimestamp() });
      return normalizeAdventConfig(stored);
    });
  } catch (error) {
    // Non-admins can still view the bundled calendar; Rules intentionally reserve
    // one-time config writes for administrators.
    if (auth.currentUser && !/permission-denied/i.test(String(error?.code || ""))) throw error;
    return config;
  }
}
async function readAdventConfig({ ensureStored = false } = {}) {
  const snapshot = await getDoc(adventConfigRef);
  if (snapshot.exists()) {
    const raw = normalizeFirestoreValue(snapshot.data());
    const normalized = tryNormalizeAdventConfig(raw);
    if (normalized) return normalized;
    const fallback = defaultAdventConfig();
    return ensureStored ? initializeAdventConfigIfMissing(fallback) : fallback;
  }

  // The bundled 17-day season is the authoritative fallback when config/advent
  // has not been created yet. A stale public/store calendar must not replace it.
  const initial = defaultAdventConfig();
  return ensureStored ? initializeAdventConfigIfMissing(initial) : initial;
}
function normalizeWinterEffects(raw = {}) {
  const mode = normalizeWinterMode(raw.mode ?? raw.intensity ?? "off");
  const excavatorTriggeredAt = timestampMillis(raw.excavatorTriggeredAt);
  return {
    mode,
    intensity: winterIntensity(mode),
    excavatorTriggeredAt,
    excavatorEventId: Number(raw.excavatorEventId) || excavatorTriggeredAt || 0,
    updatedAt: timestampMillis(raw.updatedAt),
  };
}
async function readWinterEffects() {
  const snapshot = await getDoc(winterConfigRef);
  if (snapshot.exists()) return normalizeWinterEffects(normalizeFirestoreValue(snapshot.data()));
  try {
    return normalizeWinterEffects((await readPublicStore()).winterEffects || {});
  } catch (_) {
    return normalizeWinterEffects();
  }
}
async function adventStatusPayload({ resolvedRole, ensureStored = false } = {}) {
  const config = await readAdventConfig({ ensureStored });
  const uid = auth.currentUser?.uid || "";
  const role = uid ? (resolvedRole === undefined ? await getCurrentRole().catch(() => "user") : resolvedRole) : "";
  const isAdmin = isAdminRole(role);
  let claims = [];
  let profile = null;
  if (uid) {
    const [claimSnapshot, userSnapshot] = await Promise.all([
      getDocs(collection(db, "users", uid, "adventClaims")),
      getDoc(doc(db, "users", uid)).catch(() => null),
    ]);
    claims = claimSnapshot.docs.map((item) => ({ id: item.id, ...normalizeFirestoreValue(item.data()) }));
    if (userSnapshot?.exists()) profile = normalizeFirestoreValue(userSnapshot.data());
  }
  const claimedByDate = new Map(claims.map((claim) => [String(claim.date || claim.id), claim]));
  const now = Date.now();
  const bonuses = { skins: 0, avatars: 0, packs: 0, spins: {}, discounts: [], rank: null, rankExpiresAt: 0 };
  for (const claim of claims) {
    const amount = Math.max(0, Number(claim.amount) || 0);
    if (claim.type === "spins" && claim.wheelId) {
      const wheelId = String(claim.wheelId);
      bonuses.spins[wheelId] = (Number(bonuses.spins[wheelId]) || 0) + amount;
    } else if (claim.type === "credit" && ["skins", "avatars", "packs"].includes(claim.creditType)) {
      bonuses[claim.creditType] += amount;
    } else if (claim.type === "discount") {
      bonuses.discounts.push({ id: String(claim.date || claim.id), percent: amount });
    } else if (claim.type === "rank" && claim.rankId) {
      const expiresAt = timestampMillis(claim.claimedAt) + amount * 86400000;
      if (expiresAt > bonuses.rankExpiresAt) {
        bonuses.rank = String(claim.rankId);
        bonuses.rankExpiresAt = expiresAt;
      }
    }
  }
  for (const [date, reward] of Object.entries(profile?.adventRankRewards || {})) {
    const expiresAt = timestampMillis(reward?.expiresAt);
    if (reward?.rankId && expiresAt > now && expiresAt > bonuses.rankExpiresAt) {
      bonuses.rank = String(reward.rankId);
      bonuses.rankExpiresAt = expiresAt;
    }
  }
  for (const [date, discount] of Object.entries(profile?.adventDiscounts || {})) {
    if (date && !claimedByDate.has(date)) {
      bonuses.discounts.push({ id: date, percent: Number(discount?.percent) || 0 });
    }
  }
  const days = config.days.map((day) => {
    const claim = claimedByDate.get(day.date);
    let status = "locked";
    if (!config.enabled || !day.enabled) status = "disabled";
    else if (claim) status = "claimed";
    else if (day.claimable !== true) status = now < Number(day.opensAt) ? "locked" : "disabled";
    else if (config.testMode) status = isAdmin ? "available" : "disabled";
    else if (now < Number(day.opensAt)) status = "locked";
    else if (now >= Number(day.closesAt)) status = "expired";
    else status = "available";
    return {
      ...day,
      status,
      unlockAt: Number(day.opensAt) || 0,
      claimedAt: claim?.claimedAt || 0,
    };
  });
  return {
    success: true,
    calendar: config,
    enabled: config.enabled,
    testMode: config.testMode,
    startYear: config.startYear,
    seasonStartYear: config.seasonStartYear,
    seasonStartDate: config.seasonStartDate,
    seasonEndDate: config.seasonEndDate,
    timezone: config.timezone,
    days,
    bonuses,
  };
}
function assertAdventClaimWindow(config, day, isAdmin, now = Date.now()) {
  if (!config.enabled) throw Object.assign(new Error("Подарочный календарь сейчас выключен."), { status: 409 });
  if (!day || !day.enabled) throw Object.assign(new Error("Для этого дня награда не настроена."), { status: 409 });
  if (day.claimable !== true || day.type === "disabled") {
    throw Object.assign(new Error("Эта награда пока недоступна."), { status: 409 });
  }
  if (config.testMode) {
    if (!isAdmin) throw Object.assign(new Error("Тестовый режим доступен только администраторам."), { status: 403 });
    return;
  }
  if (now < Number(day.opensAt)) throw Object.assign(new Error("Этот подарок ещё закрыт."), { status: 409 });
  if (now >= Number(day.closesAt)) throw Object.assign(new Error("Время получения этой награды уже закончилось."), { status: 409 });
}
function profileMap(value) {
  return value && typeof value === "object" && !Array.isArray(value) ? { ...value } : {};
}
function addProfileCounter(map, key, amount) {
  const current = Number(map[key]) || 0;
  const next = current + amount;
  if (!Number.isSafeInteger(next) || next < 0) throw Object.assign(new Error("Счётчик наград содержит некорректные данные."), { status: 409 });
  map[key] = next;
  return map;
}
function adventProfilePatch(user, config, day) {
  const now = Date.now();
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
  const rewards = profileMap(user.adventRewards);
  rewards[day.date] = rewardEntry;
  const patch = {
    updatedAt: serverTimestamp(),
    adventLastClaimDate: day.date,
    adventLastClaimSeasonStartYear: config.seasonStartYear,
    adventRewards: rewards,
  };
  if (day.type === "balance") {
    const balance = Number(user.balance || 0);
    if (!Number.isSafeInteger(balance) || balance < 0 || !Number.isSafeInteger(balance + day.amount)) {
      throw Object.assign(new Error("Баланс аккаунта содержит некорректные данные."), { status: 409 });
    }
    patch.balance = balance + day.amount;
  } else if (day.type === "credit") {
    patch.adventCredits = addProfileCounter(profileMap(user.adventCredits), day.creditType, day.amount);
  } else if (day.type === "spins") {
    patch.wheelBonusSpins = addProfileCounter(profileMap(user.wheelBonusSpins), day.wheelId, day.amount);
  } else if (day.type === "discount") {
    const discounts = profileMap(user.adventDiscounts);
    discounts[day.date] = { percent: day.amount, claimedAt: serverTimestamp() };
    patch.adventDiscounts = discounts;
  } else if (day.type === "rank") {
    const expiresAt = Timestamp.fromMillis(now + day.amount * 86400000);
    const ranks = profileMap(user.adventRankRewards);
    ranks[day.date] = { rankId: day.rankId, days: day.amount, claimedAt: serverTimestamp(), expiresAt };
    patch.adventRankRewards = ranks;
    if (!user.rank || String(user.rank) === "none") {
      patch.rank = day.rankId;
      patch.rankExpiresAt = expiresAt;
    }
  }
  return patch;
}
async function claimAdventReward(body) {
  const user = await requireAuthenticated();
  const role = await getCurrentRole(true);
  const isAdmin = isAdminRole(role);
  const dayNumber = Number(body.day);
  if (!Number.isInteger(dayNumber) || dayNumber < 1 || dayNumber > 17) throw Object.assign(new Error("Укажите день календаря от 1 до 17."), { status: 400 });

  const initialConfig = await readAdventConfig({ ensureStored: true });
  const requestedDay = initialConfig.days[dayNumber - 1];
  assertAdventClaimWindow(initialConfig, requestedDay, isAdmin);
  const userRef = doc(db, "users", user.uid);
  const claimRef = doc(db, "users", user.uid, "adventClaims", requestedDay.date);
  let balance;
  let claimedReward;
  await runTransaction(db, async (transaction) => {
    const [configSnapshot, userSnapshot, claimSnapshot] = await Promise.all([
      transaction.get(adventConfigRef),
      transaction.get(userRef),
      transaction.get(claimRef),
    ]);
    if (!configSnapshot.exists()) throw Object.assign(new Error("Не удалось инициализировать календарь в Firestore. Повторите попытку или обратитесь к администратору."), { status: 503 });
    if (!userSnapshot.exists()) throw Object.assign(new Error("Профиль пользователя не найден."), { status: 404 });
    if (claimSnapshot.exists()) throw Object.assign(new Error("Эта награда уже получена."), { status: 409 });

    const config = normalizeAdventConfig(normalizeFirestoreValue(configSnapshot.data()));
    const day = config.days[dayNumber - 1];
    assertAdventClaimWindow(config, day, isAdmin);
    if (
      day.date !== requestedDay.date ||
      day.type !== requestedDay.type ||
      day.amount !== requestedDay.amount ||
      day.wheelId !== requestedDay.wheelId ||
      day.creditType !== requestedDay.creditType ||
      day.rankId !== requestedDay.rankId
    ) {
      throw Object.assign(new Error("Настройки календаря изменились. Обновите календарь и повторите попытку."), { status: 409 });
    }
    const profile = userSnapshot.data();
    const profilePatch = adventProfilePatch(profile, config, day);
    const claim = {
      uid: user.uid,
      seasonStartYear: config.seasonStartYear,
      day: day.day,
      date: day.date,
      type: day.type,
      amount: day.amount,
      wheelId: day.wheelId,
      creditType: day.creditType,
      rankId: day.rankId,
      claimedAt: serverTimestamp(),
    };
    transaction.set(claimRef, claim);
    transaction.update(userRef, profilePatch);
    balance = profilePatch.balance;
    claimedReward = {
      title: day.title,
      type: day.type,
      amount: day.amount,
      wheelId: day.wheelId,
      creditType: day.creditType,
      rankId: day.rankId,
    };
  });
  const [status, profile] = await Promise.all([
    adventStatusPayload(),
    getUserRecord(user.uid),
  ]);
  return { success: true, reward: claimedReward, ...(balance === undefined ? {} : { balance }), user: profile ? toPublicUser(profile) : null, status };
}
function exportSnapshot(store) {
  const result = {};
  for (const section of exportSectionNames) {
    if (store[section] !== undefined) result[section] = clone(store[section]);
  }
  return result;
}
function nextConfigMeta(store, reason) {
  const meta = store.configMeta && typeof store.configMeta === "object" ? store.configMeta : {};
  const revision = Math.max(0, Number(meta.revision) || 0) + 1;
  const history = Array.isArray(meta.history) ? meta.history.slice(-9) : [];
  history.push({ revision, at: new Date().toISOString(), reason: trimString(reason, 80) || "update" });
  store.configMeta = { ...meta, schemaVersion: 2, revision, history };
  return revision;
}
async function mutateStore(reason, mutate) {
  await requireStaff({ privileged: true });
  const seed = await readSeedStore();
  return runTransaction(db, async (transaction) => {
    const snapshot = await transaction.get(configRef);
    const current = normalizeStore(snapshot.exists() ? snapshot.data() : seed, seed);
    const oldRevision = Number(current.configMeta?.revision || 0);
    const backupId = `rev_${oldRevision}`;
    const backupRef = doc(db, "configBackups", backupId);
    const next = normalizeStore(await mutate(clone(current)), seed);
    const previousSnapshot = exportSnapshot(current);
    const revision = nextConfigMeta(next, reason);
    const backup = {
      revision: oldRevision,
      reason: `before:${trimString(reason, 70)}`,
      at: new Date().toISOString(),
      snapshot: previousSnapshot,
      schemaVersion: 2,
    };
    transaction.set(backupRef, backup);
    transaction.set(configRef, next);
    transaction.set(publicStoreRef, createPublicProjection(next));
    return { store: next, revision };
  });
}
async function getUserRecord(uid = auth.currentUser?.uid) {
  if (!uid) return null;
  const snapshot = await getDoc(doc(db, "users", String(uid)));
  return snapshot.exists() ? { id: String(uid), ...normalizeFirestoreValue(snapshot.data()) } : null;
}
function updateLocalAccount(user) {
  if (!user?.id) return;
  try {
    const raw = JSON.parse(localStorage.getItem("fedriko_accounts") || "{}") || {};
    const safe = {};
    const allowed = ["id", "accountId", "name", "email", "avatarUrl", "rank"];
    for (const [key, item] of Object.entries(raw)) {
      if (!item || typeof item !== "object") continue;
      const copy = {};
      for (const field of allowed) if (item[field] !== undefined) copy[field] = item[field];
      if (!copy.id) copy.id = key;
      safe[key] = copy;
    }
    safe[String(user.id)] = {
      ...(safe[String(user.id)] || {}), id: String(user.id), accountId: String(user.accountId || user.id),
      name: String(user.name || "Пользователь"), email: String(user.email || ""),
      avatarUrl: String(user.avatarUrl || ""), rank: String(user.rank || "none"),
    };
    localStorage.setItem("fedriko_accounts", JSON.stringify(safe));
  } catch (_) {}
}
function createAccountId() {
  const bytes = new Uint8Array(6);
  crypto.getRandomValues(bytes);
  return `F${Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("").toUpperCase()}`;
}
async function ensureUserRecord(firebaseUser) {
  const userRef = doc(db, "users", firebaseUser.uid);
  const existing = await getDoc(userRef);
  if (existing.exists()) {
    const value = { id: firebaseUser.uid, ...normalizeFirestoreValue(existing.data()) };
    const patch = {};
    // Firestore is the profile source of truth. Only fill blank fields from Auth metadata;
    // otherwise a stale Auth displayName/photoURL would overwrite user-edited profile data.
    if (!value.name && firebaseUser.displayName) patch.name = firebaseUser.displayName;
    if (!value.email && firebaseUser.email) patch.email = firebaseUser.email;
    if (!value.avatarUrl && firebaseUser.photoURL) patch.avatarUrl = firebaseUser.photoURL;
    if (Object.keys(patch).length) {
      patch.updatedAt = serverTimestamp();
      await updateDoc(userRef, patch);
      const refreshed = await getDoc(userRef);
      return { id: firebaseUser.uid, ...normalizeFirestoreValue(refreshed.data()) };
    }
    return value;
  }

  const cached = typeof window.readUserCache === "function" && window.readUserCache()?.id === firebaseUser.uid ? window.readUserCache() : {};
  const userFields = {
    id: firebaseUser.uid,
    name: firebaseUser.displayName || cached.name || (firebaseUser.email ? firebaseUser.email.split("@")[0] : "Пользователь"),
    email: firebaseUser.email || cached.email || "",
    avatarUrl: firebaseUser.photoURL || cached.avatarUrl || "",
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
  };
  let user;
  for (let attempt = 0; attempt < 5; attempt += 1) {
    user = { ...userFields, accountId: createAccountId() };
    const mappingRef = doc(db, "accountIds", user.accountId);
    try {
      await runTransaction(db, async (transaction) => {
        const current = await transaction.get(userRef);
        if (current.exists()) return;
        const mapping = await transaction.get(mappingRef);
        if (mapping.exists() && mapping.data().uid !== firebaseUser.uid) {
          throw Object.assign(new Error("Не удалось создать уникальный ID аккаунта. Повторите вход."), { code: "already-exists" });
        }
        transaction.set(mappingRef, { uid: firebaseUser.uid, createdAt: serverTimestamp() });
        transaction.set(userRef, user);
      });
      const created = await getDoc(userRef);
      if (created.exists()) return { id: firebaseUser.uid, ...normalizeFirestoreValue(created.data()) };
      return { ...user, createdAt: Date.now(), updatedAt: Date.now() };
    } catch (error) {
      if (error?.code !== "already-exists" || attempt === 4) throw error;
    }
  }
  throw new Error("Не удалось создать уникальный ID аккаунта.");
}

function firebaseErrorMessage(error) {
  const code = String(error?.code || "");
  const messages = {
    "auth/email-already-in-use": "Аккаунт с этим Email уже зарегистрирован.",
    "auth/weak-password": "Пароль слишком короткий. Используйте не менее 6 символов.",
    "auth/invalid-email": "Проверьте правильность Email.",
    "auth/wrong-password": "Неверный Email или пароль.",
    "auth/invalid-credential": "Неверный Email или пароль.",
    "auth/user-not-found": "Аккаунт с таким Email не найден.",
    "auth/too-many-requests": "Слишком много попыток. Подождите и попробуйте снова.",
    "auth/network-request-failed": "Не удалось связаться с Firebase. Проверьте подключение к интернету.",
    "permission-denied": "Firestore отклонил действие. Проверьте опубликованные Firestore Rules и права аккаунта.",
    "unavailable": "Firebase временно недоступен. Проверьте подключение к интернету.",
  };
  return messages[code] || messages[code.replace(/^firestore\//, "")] || error?.message || "Не удалось выполнить операцию.";
}
function clearAuthFormError() {
  const box = document.getElementById("authFormError");
  if (box) {
    box.replaceChildren();
    box.hidden = true;
  }
}
function showAuthFormError(message) {
  const box = document.getElementById("authFormError");
  if (!box) return;
  box.replaceChildren();
  const text = document.createElement("div");
  text.textContent = String(message || "Не удалось выполнить вход.");
  box.append(text);
  box.hidden = false;
}
window.clearAuthFormError = clearAuthFormError;

let registerInFlight = false;
let loginInFlight = false;
let pendingReferralRegistrationCode = "";
let engagementInitializationKey = "";
let engagementInitializationPromise = null;
function applyEngagementProfileState(uid, data) {
  if (auth.currentUser?.uid !== uid || window.currentFirebaseUser?.id !== uid || !data?.state) return;
  Object.assign(window.currentFirebaseUser, data.state);
  window.saveUserCache?.(window.currentFirebaseUser);
  window.renderUserProfile?.(window.currentFirebaseUser);
  window.renderProfileSection?.();
}
function initializeEngagementProfile(referralCode = "") {
  const user = auth.currentUser;
  if (!user) return Promise.reject(new Error("Требуется авторизация."));
  const code = trimString(referralCode, 10).toUpperCase();
  const requestKey = `${user.uid}:${code}`;
  if (engagementInitializationKey !== requestKey || !engagementInitializationPromise) {
    engagementInitializationKey = requestKey;
    const pending = (async () => {
      let response;
      try {
        response = await fetch("/api/engagement/referral/initialize", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(code ? { referralCode: code } : {}),
          cache: "no-store",
        });
      } catch (_) {
        throw Object.assign(new Error("Не удалось подготовить программу приглашений. Попробуйте позже."), { status: 503 });
      }
      let data;
      try { data = await response.json(); } catch (_) { data = null; }
      if (!response.ok || !data?.success) throw Object.assign(new Error(data?.error || "Не удалось создать код приглашения."), { status: response.status || 500 });
      return data;
    })();
    engagementInitializationPromise = pending;
    const clearPending = () => {
      if (engagementInitializationKey === requestKey && engagementInitializationPromise === pending) {
        engagementInitializationKey = "";
        engagementInitializationPromise = null;
      }
    };
    pending.then(clearPending, clearPending);
  }
  return engagementInitializationPromise.then((data) => {
    applyEngagementProfileState(user.uid, data);
    return data;
  });
}
window.ensureEngagementProfile = initializeEngagementProfile;
window.registerWithEmail = async (event) => {
  event?.preventDefault();
  event?.stopPropagation();
  event?.stopImmediatePropagation?.();
  if (registerInFlight) return;
  registerInFlight = true;
  const form = event?.currentTarget || document.getElementById("registerForm");
  const button = form?.querySelector('button[type="submit"]');
  if (button) button.disabled = true;
  clearAuthFormError();
  const name = trimString(document.getElementById("regNameInput")?.value, 80);
  const email = trimString(document.getElementById("regEmailInput")?.value, 254).toLowerCase();
  const password = String(document.getElementById("regPasswordInput")?.value || "");
  const referralCode = trimString(document.getElementById("registerReferralCode")?.value, 10).toUpperCase();
  pendingReferralRegistrationCode = referralCode;
  try {
    if (!email.includes("@")) throw new Error("Введите корректный Email.");
    if (referralCode && !/^FED-[A-Z0-9]{6}$/.test(referralCode)) throw new Error("Код друга должен быть в формате FED-XXXXXX.");
    const credential = await createUserWithEmailAndPassword(auth, email, password);
    if (name) await updateProfile(credential.user, { displayName: name });
    try {
      await ensureUserRecord(credential.user);
    } catch (error) {
      console.warn("Профиль Firebase пока не создан:", error);
      window.showAppNotice?.("Аккаунт Firebase создан, но профиль Firestore не создан. Проверьте Firestore Rules.", { type: "warning" });
    }
    let referralMessage = "";
    try {
      const initialized = await initializeEngagementProfile(referralCode);
      if (referralCode) referralMessage = String(initialized.referralMessage || "");
    } catch (error) {
      console.warn("Не удалось подготовить код приглашения:", error);
      referralMessage = "Код приглашения будет создан при следующем входе.";
    }
    form?.reset();
    window.closeAuthModal?.();
    const welcome = `Регистрация успешна! Добро пожаловать, ${name || email}.`;
    window.showAppNotice?.(`${welcome}${referralMessage ? ` ${referralMessage}` : ""}`, { type: referralMessage ? "warning" : "success" });
  } catch (error) {
    showAuthFormError(firebaseErrorMessage(error));
  } finally {
    pendingReferralRegistrationCode = "";
    registerInFlight = false;
    if (button) button.disabled = false;
  }
};
window.loginWithEmail = async (event) => {
  event?.preventDefault();
  event?.stopPropagation();
  event?.stopImmediatePropagation?.();
  if (loginInFlight) return;
  loginInFlight = true;
  const form = event?.currentTarget || document.getElementById("emailLoginForm");
  const button = form?.querySelector('button[type="submit"]');
  if (button) button.disabled = true;
  clearAuthFormError();
  const input = document.getElementById("authEmailInput");
  const rawEmail = trimString(input?.value, 254);
  const email = rawEmail.toLowerCase();
  const password = String(document.getElementById("authPasswordInput")?.value || "");
  if (!email.includes("@")) {
    showAuthFormError("Вход по ID отключён в автономной версии. Войдите по Email.");
    loginInFlight = false;
    if (button) button.disabled = false;
    return;
  }
  if (input) input.value = email;
  try {
    await signInWithEmailAndPassword(auth, email, password);
    form?.reset();
    window.closeAuthModal?.();
  } catch (error) {
    showAuthFormError(firebaseErrorMessage(error));
  } finally {
    loginInFlight = false;
    if (button) button.disabled = false;
  }
};
window.switchAccount = async (targetId, targetEmail = "") => {
  const uid = String(targetId || "");
  if (auth.currentUser && auth.currentUser.uid === uid) {
    window.closeUserDropdown?.();
    return;
  }
  window.closeUserDropdown?.();
  const profiles = (() => {
    try { return JSON.parse(localStorage.getItem("fedriko_accounts") || "{}") || {}; } catch (_) { return {}; }
  })();
  const target = profiles[uid] || Object.values(profiles).find((item) => item?.email?.toLowerCase() === String(targetEmail || targetId || "").toLowerCase()) || {};
  const email = String(target.email || targetEmail || "");
  if (auth.currentUser) await signOut(auth);
  window.switchAuthTab?.("login");
  const input = document.getElementById("authEmailInput");
  if (input) input.value = email;
  const password = document.getElementById("authPasswordInput");
  if (password) password.value = "";
  showAuthFormError("Для переключения аккаунта войдите по его Email и паролю.");
  window.openAuthModal?.();
};
window.logoutActiveUser = async () => {
  try {
    await signOut(auth);
    window.currentFirebaseUser = null;
    window.clearUserCache?.();
    window.renderProfileSection?.();
    window.closeUserDropdown?.();
  } catch (error) {
    window.showAppNotice?.(firebaseErrorMessage(error));
  }
};
window.addNewAccount = () => {
  window.closeUserDropdown?.();
  window.switchAuthTab?.("login");
  window.openAuthModal?.();
};
window.sendPasswordResetPrompt = async () => {
  const email = prompt("Введите ваш Email для сброса пароля:");
  if (!email?.trim()) return;
  try {
    await sendPasswordResetEmail(auth, email.trim());
    window.showAppNotice?.(`Письмо отправлено на ${email.trim()}.`, { type: "success" });
  } catch (error) {
    window.showAppNotice?.(firebaseErrorMessage(error));
  }
};
window.sendPasswordResetFromSettings = async () => {
  const user = auth.currentUser;
  if (!user?.email) return;
  try {
    await sendPasswordResetEmail(auth, user.email);
    window.showAppNotice?.(`Письмо для сброса пароля отправлено на ${user.email}.`, { type: "success" });
    window.closeProfileEditor?.();
  } catch (error) {
    window.showAppNotice?.(firebaseErrorMessage(error));
  }
};

function normalizeRole(role) {
  const normalized = canonicalRole(role);
  return ["user", "admin", "creator", "moderator", "banned"].includes(normalized) ? normalized : "user";
}
function safeUrl(value, allowLocal = true) {
  if (typeof value !== "string") return false;
  const text = value.trim();
  if (!text) return true;
  if (allowLocal && /^\/assets\/products\/[A-Za-z0-9_.-]+\.(?:png|jpe?g|webp)$/i.test(text)) return true;
  if (/^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/i.test(text) && text.length <= 170000) return true;
  try {
    const url = new URL(text);
    return url.protocol === "https:" && !url.username && !url.password;
  } catch (_) {
    return false;
  }
}
function normalizeNavTabs() {
  return clone(defaultNavTabs);
}
function normalizeSiteSettings(raw, current = {}) {
  const allowed = ["heroImage", "heroFit", "glassVolume", "glassDepth", "glassZones", "nav_tabs", "site_sections", "wheelTabBg", "appVersion"];
  const result = { ...clone(current || {}) };
  for (const key of allowed) {
    if (Object.hasOwn(raw || {}, key)) result[key] = clone(raw[key]);
  }
  if (!safeUrl(String(result.heroImage || ""))) throw new Error("Некорректная ссылка на главный баннер.");
  if (!["cover", "contain"].includes(String(result.heroFit || "cover"))) result.heroFit = "cover";
  result.glassVolume = Math.max(0, Math.min(100, Number(result.glassVolume ?? 50) || 0));
  result.glassDepth = Math.max(0, Math.min(100, Number(result.glassDepth ?? 50) || 0));
  result.nav_tabs = normalizeNavTabs();
  if (result.wheelTabBg && typeof result.wheelTabBg === "object") {
    const bg = result.wheelTabBg;
    if (!safeUrl(String(bg.image || ""))) throw new Error("Некорректная ссылка на фон колеса.");
    result.wheelTabBg = {
      image: String(bg.image || ""), fit: ["cover", "contain"].includes(bg.fit) ? bg.fit : "cover",
      blur: Math.max(0, Math.min(24, Number(bg.blur) || 0)), overlay: Math.max(0, Math.min(85, Number(bg.overlay ?? 35) || 0)),
    };
  }
  if (result.appVersion && !/^\d+(\.\d+){1,3}$/.test(String(result.appVersion))) throw new Error("Некорректный номер версии.");
  return result;
}
function validateWheel(raw) {
  if (!raw || typeof raw !== "object") throw new Error("Некорректное колесо.");
  const title = trimString(raw.title, 80);
  const sectorsRaw = Array.isArray(raw.sectors) ? raw.sectors : [];
  if (!title || sectorsRaw.length < 2 || sectorsRaw.length > 24) throw new Error("Укажите название и от 2 до 24 секторов.");
  const allowedPrizes = new Set(["nothing", "balance", "rank", "free_item", "discount_promo", "balance_promo", "promo"]);
  const sectors = sectorsRaw.map((sector, index) => {
    const kind = String(sector.prizeType || "nothing");
    const weight = Number(sector.weight ?? 1);
    if (!trimString(sector.label, 80) || !allowedPrizes.has(kind) || !Number.isFinite(weight) || weight <= 0 || weight > 100000) {
      throw new Error(`Проверьте данные сектора ${index + 1}.`);
    }
    const color = String(sector.color || "#d92d3a");
    const textColor = String(sector.textColor || "#ffffff");
    if (!/^#[0-9a-fA-F]{6}$/.test(color) || !/^#[0-9a-fA-F]{6}$/.test(textColor)) throw new Error("Некорректный цвет сектора.");
    if (!safeUrl(String(sector.image || ""))) throw new Error("Некорректная ссылка изображения сектора.");
    const meta = sector.prizeMeta && typeof sector.prizeMeta === "object" ? clone(sector.prizeMeta) : {};
    let prizeValue = sector.prizeValue ?? null;
    if (kind === "rank") {
      const rankId = trimString(meta.rankId || (typeof prizeValue === "object" ? prizeValue.rankId : prizeValue), 80);
      if (!rankId) throw new Error("Для приза-звания выберите звание.");
      const forever = meta.forever === true || (Object.hasOwn(meta, "days") && [null, 0, "forever"].includes(meta.days));
      meta.rankId = rankId;
      if (forever) {
        meta.days = null;
        meta.forever = true;
        prizeValue = null;
      } else {
        meta.days = Math.max(1, Math.min(3650, Number(meta.days || prizeValue || 30)));
        prizeValue = meta.days;
      }
    } else if (kind === "free_item") {
      meta.productId = trimString(meta.productId, 80);
      meta.quantity = Math.max(1, Math.min(100, Number(meta.quantity || prizeValue || 1)));
      prizeValue = meta.quantity;
    } else if (kind === "balance") {
      prizeValue = Math.max(0, Math.min(1000000, Number(prizeValue) || 0));
    } else if (["promo", "discount_promo", "balance_promo"].includes(kind) && prizeValue && typeof prizeValue === "object") {
      const promoType = prizeValue.type === "balance" ? "balance" : "discount";
      const amount = Math.max(1, Math.min(promoType === "balance" ? 1000000 : 100, Number(prizeValue.amount) || 1));
      const days = Math.max(1, Math.min(3650, Number(prizeValue.days) || 30));
      prizeValue = { type: promoType, amount, days };
    }
    return {
      id: trimString(sector.id, 48) || `sector_${index + 1}`, label: trimString(sector.label, 80), weight,
      color, textColor, prizeType: kind, prizeValue, prizeMeta: meta, image: String(sector.image || ""),
    };
  });
  const accessMode = ["free", "paid", "promo"].includes(raw.accessMode) ? raw.accessMode : Number(raw.paidCost || 0) > 0 ? "paid" : "free";
  const durationType = raw.durationType === "temporary" ? "temporary" : "permanent";
  const expiresAt = raw.expiresAt ? (typeof raw.expiresAt === "number" ? raw.expiresAt : Date.parse(raw.expiresAt)) : null;
  if (durationType === "temporary" && !Number.isFinite(expiresAt)) throw new Error("Для временного колеса укажите дату окончания.");
  const background = String(raw.background || raw.backgroundImage || "");
  const centerImage = String(raw.centerImage || "");
  if (!safeUrl(background) || !safeUrl(centerImage)) throw new Error("Некорректная ссылка изображения колеса.");
  const codeIds = new Set();
  const codes = Array.isArray(raw.accessPromoCodes) ? raw.accessPromoCodes.slice(0, 50).map((entry) => {
    const code = trimString(entry.code, 64).toUpperCase();
    const spins = Number(entry.spins ?? 1);
    const maxActivations = Number(entry.maxActivations ?? 0);
    if (!/^[A-Z0-9_-]{3,64}$/.test(code) || codeIds.has(code) || !Number.isInteger(spins) || spins < 1 || spins > 1000 || !Number.isInteger(maxActivations) || maxActivations < 0 || maxActivations > 1000000) {
      throw new Error("Проверьте коды доступа к колесу.");
    }
    codeIds.add(code);
    return { code, spins, maxActivations };
  }) : [];
  return {
    ...clone(raw),
    id: safeId(raw.id, "wheel"), order: Math.max(0, Math.min(1000, Number(raw.order) || 0)), title,
    description: trimString(raw.description, 1000), active: raw.active !== false && raw.enabled !== false,
    accessMode, durationType, startsAt: raw.startsAt || null, expiresAt: durationType === "temporary" ? expiresAt : null,
    freeAttempts: Math.max(0, Math.min(100, Number(raw.freeAttempts ?? 1) || 0)),
    paidCost: accessMode === "free" ? 0 : Math.max(0, Math.min(1000000, Number(raw.paidCost || 0))),
    cooldownSeconds: Math.max(0, Math.min(31536000, Number(raw.cooldownSeconds ?? Number(raw.cooldownHours || 0) * 3600) || 0)),
    cooldownHours: Math.max(0, Math.min(8760, Number(raw.cooldownHours || 0))),
    background, backgroundFit: ["cover", "contain"].includes(raw.backgroundFit) ? raw.backgroundFit : "cover",
    backgroundBlur: Math.max(0, Math.min(24, Number(raw.backgroundBlur) || 0)),
    backgroundOverlay: Math.max(0, Math.min(85, Number(raw.backgroundOverlay ?? 30) || 0)),
    centerImage, accessPromoCodes: codes, sectors,
  };
}
function rankPayload(raw) {
  const title = trimString(raw.title, 80);
  if (!title) throw new Error("Укажите название звания.");
  const intField = (value, min, max, label, fallback = 0) => {
    const number = value == null || value === "" ? fallback : Number(value);
    if (!Number.isFinite(number) || Math.floor(number) !== number || number < min || number > max) throw new Error(`Проверьте поле «${label}».`);
    return number;
  };
  const pricesIn = raw.prices || {};
  const prices = {
    month: intField(pricesIn.month, 1, 100000, "Цена за месяц"),
    year: intField(pricesIn.year, 1, 100000, "Цена за год"),
    forever: intField(pricesIn.forever, 1, 100000, "Цена навсегда"),
  };
  const periodIds = new Set(["month", "year", "forever"]);
  const customPeriods = Array.isArray(raw.customPeriods) ? raw.customPeriods.slice(0, 12).map((item) => {
    const id = trimString(item.id, 80) || `cp_${crypto.randomUUID().replaceAll("-", "").slice(0, 10)}`;
    const label = trimString(item.label, 40);
    if (!/^[A-Za-z0-9_-]{1,80}$/.test(id) || periodIds.has(id) || !label) throw new Error("Проверьте ID и название дополнительного срока.");
    periodIds.add(id);
    return {
      id, label, days: intField(item.days, 1, 36500, "Длительность срока"),
      price: intField(item.price, 1, 100000, "Цена срока"), discount: intField(item.discount, 0, 99, "Скидка срока"),
    };
  }) : [];
  const image = String(raw.image || "");
  if (!safeUrl(image)) throw new Error("Некорректная ссылка на изображение.");
  const periodDiscounts = {};
  for (const key of ["month", "year", "forever"]) periodDiscounts[key] = intField(raw.periodDiscounts?.[key], 0, 99, "Скидка периода");
  return {
    id: safeId(raw.id, "rank"), title, theme: ["bronze", "silver", "gold", "diamond", "platinum"].includes(raw.theme) ? raw.theme : "custom",
    category: "ranks", image, description: trimString(raw.description, 2000), perks: Array.isArray(raw.perks) ? raw.perks.map((v) => trimString(v, 240)).filter(Boolean).slice(0, 12) : [],
    prices, periodDiscounts, hideMonth: Boolean(raw.hideMonth), hideForever: Boolean(raw.hideForever), customPeriods,
    discount: intField(raw.discount, 0, 100, "Скидка"), limitPerMonth: intField(raw.limitPerMonth, 0, 31, "Лимит в месяц"),
    status: ["active", "beta", "unavailable", "hidden"].includes(raw.status) ? raw.status : "active",
    freeContentPerMonth: intField(raw.freeContentPerMonth, 0, 1000, "Общий лимит"),
    freeSkinsPerMonth: intField(raw.freeSkinsPerMonth, 0, 1000, "Лимит скинов"),
    freeAvatarsPerMonth: intField(raw.freeAvatarsPerMonth, 0, 1000, "Лимит аватарок"),
    freePackIntervalDays: intField(raw.freePackIntervalDays, 0, 3650, "Период ресурс-пака"),
  };
}
function promoKey(code) {
  const bytes = new TextEncoder().encode(String(code || "").trim().toUpperCase());
  let binary = "";
  bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
  return btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/g, "");
}
function normalizePromo(raw, existing = {}) {
  const code = trimString(raw.code || existing.code, 64).toUpperCase();
  if (!/^[A-Z0-9_-]{3,64}$/.test(code)) throw new Error("Промокод должен содержать 3–64 символа A–Z, 0–9, _ или -.");
  const type = raw.type === "balance" ? "balance" : "discount";
  const amount = Number(raw.amount ?? raw.discount);
  if (!Number.isInteger(amount) || amount < 1 || amount > (type === "balance" ? 100000 : 100)) throw new Error("Некорректный размер промокода.");
  const maxUses = Math.max(0, Math.min(1000000, Number(raw.maxUses) || 0));
  const expiryInput = raw.expiresAt || (Number(raw.days) > 0 ? Date.now() + Number(raw.days) * 86400000 : null);
  const expiresAt = expiryInput ? (typeof expiryInput === "number" ? expiryInput : Date.parse(expiryInput)) : null;
  return {
    ...existing,
    id: safeId(raw.id || existing.id, "promo"), code, type, amount, discount: type === "discount" ? amount : 0,
    maxUses, oncePerUser: raw.oncePerUser !== false, active: raw.active !== false,
    assignedUserId: trimString(raw.assignedUserId || existing.assignedUserId || "", 128) || null,
    usageCount: Math.max(0, Number(existing.usageCount || raw.usageCount) || 0),
    usedBy: Array.isArray(existing.usedBy) ? existing.usedBy : [],
    expiresAt: Number.isFinite(expiresAt) ? expiresAt : null,
    createdAt: existing.createdAt || Date.now(),
  };
}
function encodeJson(value) {
  const bytes = new TextEncoder().encode(JSON.stringify(value));
  let binary = "";
  bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
  return btoa(binary);
}

async function writePromoDoc(transaction, promo) {
  const ref = doc(db, "promoCodes", promoKey(promo.code));
  transaction.set(ref, {
    id: promo.id, code: promo.code, type: promo.type, amount: promo.amount, discount: promo.discount,
    active: promo.active, public: !promo.assignedUserId, assignedUserId: promo.assignedUserId || null,
    maxUses: promo.maxUses, usageCount: promo.usageCount, oncePerUser: promo.oncePerUser,
    expiresAt: promo.expiresAt, usedBy: promo.usedBy || [], createdAt: promo.createdAt,
  });
}
async function readPromo(code) {
  const value = trimString(code, 64).toUpperCase();
  if (!value) return null;
  const snapshot = await getDoc(doc(db, "promoCodes", promoKey(value)));
  return snapshot.exists() ? normalizeFirestoreValue(snapshot.data()) : null;
}
function validatePromo(promo, userId) {
  if (!promo || !promo.active) return "Промокод не найден или неактивен.";
  if (promo.assignedUserId && promo.assignedUserId !== userId) return "Этот промокод назначен другому аккаунту.";
  if (promo.expiresAt && Number(promo.expiresAt) <= Date.now()) return "Срок действия промокода истёк.";
  if (promo.maxUses && Number(promo.usageCount || 0) >= Number(promo.maxUses)) return "Лимит активаций промокода исчерпан.";
  if (promo.oncePerUser && userId && (promo.usedBy || []).includes(userId)) return "Этот промокод уже использован в вашем аккаунте.";
  return "";
}
function apiResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
  });
}
function statusFor(error) {
  if (Number.isInteger(error?.status)) return error.status;
  const code = String(error?.code || "");
  if (/permission-denied|unauthenticated|auth\/unauthorized/i.test(code)) return code.includes("unauthenticated") ? 401 : 403;
  if (/already-exists|email-already-in-use/i.test(code)) return 409;
  if (/not-found/i.test(code)) return 404;
  if (/unavailable|deadline-exceeded|network-request-failed/i.test(code)) return 503;
  if (/invalid-argument|failed-precondition|out-of-range/i.test(code)) return 400;
  return 500;
}
async function callTrustedWheelFunction(name, body) {
  const user = await requireAuthenticated();
  const token = await user.getIdToken();
  let response;
  try {
    response = await fetch(`https://us-central1-${PROJECT_ID}.cloudfunctions.net/${name}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(body || {}),
    });
  } catch (_) {
    throw Object.assign(new Error("Не удалось связаться с сервисом колеса. Проверьте подключение и повторите попытку."), { status: 503 });
  }
  let data;
  try {
    data = await response.json();
  } catch (_) {
    throw Object.assign(new Error("Сервис колеса вернул некорректный ответ."), { status: response.status || 502 });
  }
  if (!response.ok || !data?.success) {
    const error = Object.assign(new Error(data?.error || "Не удалось выполнить вращение."), { status: response.status || 500 });
    if (Number.isFinite(Number(data?.nextSpinAt))) error.nextSpinAt = Number(data.nextSpinAt);
    if (Number.isFinite(Number(data?.remaining))) error.remaining = Number(data.remaining);
    throw error;
  }
  return data;
}
async function callTrustedEngagementFunction(name, body) {
  const user = await requireAuthenticated();
  const token = await user.getIdToken();
  let response;
  try {
    response = await fetch(`https://us-central1-${PROJECT_ID}.cloudfunctions.net/${name}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(body || {}),
    });
  } catch (_) {
    throw Object.assign(new Error("Не удалось связаться с сервисом программы лояльности. Проверьте подключение и повторите попытку."), { status: 503 });
  }
  let data;
  try {
    data = await response.json();
  } catch (_) {
    throw Object.assign(new Error("Сервис программы лояльности вернул некорректный ответ."), { status: response.status || 502 });
  }
  if (!response.ok || !data?.success) {
    throw Object.assign(new Error(data?.error || "Не удалось выполнить запрос."), { status: response.status || 500 });
  }
  return data;
}
async function parseRequest(input, init) {
  const request = input instanceof Request ? input : null;
  const method = String(init?.method || request?.method || "GET").toUpperCase();
  const headers = new Headers(init?.headers || request?.headers || {});
  let body = init && Object.hasOwn(init, "body") ? init.body : undefined;
  if (body === undefined && request && method !== "GET" && method !== "HEAD") body = await request.clone().text();
  if (body instanceof FormData) return { method, headers, body };
  if (typeof body === "string") {
    try { body = body ? JSON.parse(body) : {}; } catch (_) { body = {}; }
  } else if (body == null) body = {};
  return { method, headers, body };
}
function unavailable(message = "Эта операция требует доверенной серверной функции и пока недоступна в прямом Firestore-клиенте.") {
  return Object.assign(new Error(message), { status: 501 });
}
async function bootstrapPayload() {
  const role = auth.currentUser ? await getCurrentRole().catch(() => "user") : "";
  const staff = isStaffRole(role);
  const privileged = isPrivilegedRole(role);
  const store = privileged ? await getSeedOrPrivateStore() : await readPublicStore();
  const projection = privileged ? createPublicProjection(store) : store;
  const reviews = await listReviews(6).catch(() => []);
  const current = auth.currentUser ? await getUserRecord().catch(() => null) : null;
  const appVersion = await readAppVersionConfig().catch(() => FALLBACK_APP_VERSION);
  const wheels = (projection.wheels || []).map((wheel) => personalizeWheel(wheel, current, Boolean(auth.currentUser && current)));
  return {
    success: true,
    baseVersion: BUILD_VERSION,
    version: appVersion.webVersion || DEFAULT_SITE_VERSION,
    revision: Number(projection.revision || 0),
    products: Array.isArray(projection.products) ? projection.products : [],
    ranks: Array.isArray(projection.ranks) ? projection.ranks : [],
    ads: projection.ads || {}, socials: projection.socials || {},
    settings: projection.settings || {}, wheels, reviews, reviewsTotal: reviews.length,
    categories: projection.categories || DEFAULT_CATEGORIES,
    adventCalendar: projection.adventCalendar || null,
    winterEffects: projection.winterEffects || { intensity: 0, excavatorEventId: 0, updatedAt: 0 },
    paymentInfo: projection.paymentInfo || clone(SITE_TRANSFER_DETAILS),
    authenticated: Boolean(auth.currentUser), staff,
    user: current ? toPublicUser(current) : null,
  };
}
async function readAppVersionConfig() {
  const snapshot = await getDoc(appVersionRef);
  if (!snapshot.exists()) return clone(FALLBACK_APP_VERSION);
  const data = normalizeFirestoreValue(snapshot.data() || {});
  return {
    webVersion: trimString(data.webVersion, 30) || FALLBACK_APP_VERSION.webVersion,
    apkVersion: trimString(data.apkVersion, 30) || FALLBACK_APP_VERSION.apkVersion,
    apkUrl: trimString(data.apkUrl, 2048),
    releaseNotes: trimString(data.releaseNotes, 2000),
  };
}
async function saveAppVersionConfig(raw) {
  await requireAdmin();
  const webVersion = trimString(raw?.webVersion, 30).replace(/^v/i, "");
  const apkVersion = trimString(raw?.apkVersion, 30).replace(/^v/i, "");
  const apkUrl = trimString(raw?.apkUrl, 2048);
  const releaseNotes = trimString(raw?.releaseNotes, 2000);
  if (!/^\d+(\.\d+){1,3}$/.test(webVersion)) throw httpError("Укажите версию интерфейса в формате 1.2.3.", 400);
  if (!/^\d+(\.\d+){1,3}$/.test(apkVersion)) throw httpError("Укажите версию APK в формате 1.2.3.", 400);
  if (apkUrl) {
    let parsed;
    try { parsed = new URL(apkUrl); } catch (_) { throw httpError("Укажите прямую HTTPS-ссылку на APK.", 400); }
    if (parsed.protocol !== "https:" || parsed.username || parsed.password) throw httpError("Ссылка на APK должна использовать HTTPS.", 400);
  }
  const config = { webVersion, apkVersion, apkUrl, releaseNotes };
  await setDoc(appVersionRef, { ...config, updatedAt: serverTimestamp() });
  return config;
}
async function sendBroadcastPush(raw) {
  await requireAdmin();
  const title = trimString(raw?.title, 80);
  const body = trimString(raw?.body, 500);
  if (!title || !body) throw httpError("Заполните заголовок и текст уведомления.", 400);
  const push = { title, body, createdAt: serverTimestamp() };
  await setDoc(broadcastPushRef, push);
  return { success: true, title, body };
}
async function liveSyncPayload() {
  const firebaseUser = auth.currentUser;
  const role = firebaseUser ? await getCurrentRole().catch(() => "user") : "";
  const privileged = isPrivilegedRole(role);
  const [store, current, winterEffects, adventStatus, broadcastSnapshot, ownerChats] = await Promise.all([
    privileged ? getSeedOrPrivateStore() : readPublicStore(),
    firebaseUser ? getUserRecord().catch(() => null) : Promise.resolve(null),
    readWinterEffects(),
    adventStatusPayload({ resolvedRole: role }),
    getDoc(broadcastPushRef).catch(() => null),
    firebaseUser ? listRecentAdminChatMessages(firebaseUser.uid).catch(() => []) : Promise.resolve([]),
  ]);
  const projection = privileged ? createPublicProjection(store) : store;
  const broadcastPush = broadcastSnapshot?.exists()
    ? normalizeFirestoreValue(broadcastSnapshot.data())
    : null;
  const chatUpdates = ownerChats.map((chat) => ({
    chatId: String(chat.clientId || ""),
    lastMessageId: String(chat.lastMessageId || ""),
    lastMessageText: String(chat.lastMessageText || "").slice(0, 500),
    lastMessageAt: Number(chat.lastMessageAt) || 0,
  })).filter((chat) => chat.chatId && chat.lastMessageId);
  return {
    success: true,
    revision: Number(projection.revision || 0),
    products: Array.isArray(projection.products) ? projection.products : [],
    ranks: Array.isArray(projection.ranks) ? projection.ranks : [],
    authenticated: Boolean(firebaseUser),
    user: current ? toPublicUser(current) : null,
    winterEffects,
    adventStatus,
    broadcastPush: broadcastPush ? { title: trimString(broadcastPush.title, 80), body: trimString(broadcastPush.body, 500), createdAt: Number(broadcastPush.createdAt) || 0 } : null,
    chatUpdates,
  };
}
async function listReviews(maxItems = 50) {
  const snapshot = await getDocs(query(collection(db, "reviews"), where("status", "==", "approved"), limit(Math.max(1, Math.min(200, maxItems)))));
  return snapshot.docs.map((item) => ({ id: item.id, ...normalizeFirestoreValue(item.data()) })).sort((a, b) => Number(b.createdAt || 0) - Number(a.createdAt || 0));
}
async function getAdminReviews(maxItems = 200) {
  await requireStaff();
  const snapshot = await getDocs(query(collection(db, "reviews"), limit(Math.max(1, Math.min(500, maxItems)))));
  return snapshot.docs.map((item) => ({ id: item.id, ...normalizeFirestoreValue(item.data()) }));
}
async function uploadImage(formData) {
  const kind = String(formData.get("kind") || "image");
  const file = formData.get("file");
  if (!file || typeof file.arrayBuffer !== "function") throw new Error("Выберите изображение.");
  const allowed = new Set(["image/png", "image/jpeg", "image/webp"]);
  if (!allowed.has(file.type)) throw new Error("Доступны только изображения PNG/JPEG/WebP.");
  if (kind === "chat") {
    await requireChatOrderActor();
    if (file.size > 500000) throw httpError("Изображение чека должно быть не больше 500 КБ.", 413);
  } else {
    await requireAuthenticated();
    const role = await getCurrentRole();
    if (!isPrivilegedRole(role)) throw Object.assign(new Error("Загружать изображения в каталог могут только администратор и создатель."), { status: 403 });
    if (file.size > 120000) throw new Error("В автономной версии изображения каталога ограничены 120 КБ.");
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  const name = trimString(file.name || (kind === "chat" ? "Чек" : "Изображение"), 180).replace(/[\u0000-\u001f\u007f]/g, "");
  return { success: true, url: `data:${file.type};base64,${btoa(binary)}`, name, isImage: true };
}
async function mutatePromoCollection(action, promoId, raw) {
  await requireStaff({ privileged: true });
  const currentStore = await getSeedOrPrivateStore();
  const oldPromo = (currentStore.promos || []).find((item) => String(item.id) === String(promoId) || String(item.code).toUpperCase() === String(raw?.code || "").toUpperCase());
  const promo = normalizePromo(raw || {}, oldPromo || {});
  const result = await mutateStore(`promo-${action}`, (store) => {
    store.promos = Array.isArray(store.promos) ? store.promos : [];
    const index = store.promos.findIndex((item) => String(item.id) === String(oldPromo?.id || promo.id) || String(item.code).toUpperCase() === promo.code);
    if (action === "delete") {
      if (index < 0) throw Object.assign(new Error("Промокод не найден."), { status: 404 });
      store.promos.splice(index, 1);
    } else if (index >= 0) store.promos[index] = promo;
    else store.promos.push(promo);
    return store;
  });
  const savedPromo = result.store.promos.find((item) => String(item.id) === String(promo.id) || String(item.code).toUpperCase() === promo.code);
  if (oldPromo && oldPromo.code.toUpperCase() !== savedPromo.code.toUpperCase()) {
    await deleteDoc(doc(db, "promoCodes", promoKey(oldPromo.code))).catch(() => {});
  }
  await setDoc(doc(db, "promoCodes", promoKey(savedPromo.code)), {
    id: savedPromo.id, code: savedPromo.code, type: savedPromo.type, amount: savedPromo.amount, discount: savedPromo.discount,
    active: savedPromo.active, public: !savedPromo.assignedUserId, assignedUserId: savedPromo.assignedUserId || null,
    maxUses: savedPromo.maxUses, usageCount: savedPromo.usageCount, oncePerUser: savedPromo.oncePerUser,
    expiresAt: savedPromo.expiresAt, createdAt: savedPromo.createdAt,
  });
  return { ...result, promo: savedPromo };
}

const CHAT_MESSAGE_LIMIT = 500;
const CHAT_ATTACHMENT_LIMIT = 700000;
const ORDER_TOPUP_MIN = 10;
const ORDER_TOPUP_MAX = 100000;

function httpError(message, status = 400) {
  return Object.assign(new Error(message), { status });
}
function chatTimeLabel() {
  return new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" }).format(new Date());
}
function getChatOrderPaths(chatId) {
  return {
    chatRef: doc(db, "chats", String(chatId)),
    messagesRef: collection(db, "chats", String(chatId), "messages"),
  };
}
function isPrivilegedActor(actor) {
  return isPrivilegedRole(actor?.role);
}
async function requireChatOrderActor() {
  const firebaseUser = await requireAuthenticated();
  const profile = await getUserRecord(firebaseUser.uid);
  if (!profile) throw httpError("Профиль пользователя не найден.", 404);
  const role = String(profile.role || "user");
  if (profile.blocked === true || role === "banned") throw httpError("Ваш аккаунт заблокирован.", 403);
  const actor = { firebaseUser, profile, role, isStaff: isChatStaffRole(role) };
  if (window.currentFirebaseUser?.id === firebaseUser.uid) {
    Object.assign(window.currentFirebaseUser, toPublicUser(profile));
    window.saveUserCache?.(window.currentFirebaseUser);
    window.syncUserBalance?.(profile.balance ?? 0, 0);
  }
  return actor;
}
function makeChatMessage(actor, text, extras = {}) {
  return {
    senderUid: actor.firebaseUser.uid,
    senderName: trimString(actor.profile.name || "Пользователь", 80),
    text: String(text || ""),
    fromAdmin: actor.isStaff,
    time: chatTimeLabel(),
    createdAt: serverTimestamp(),
    ...extras,
  };
}
function chatLastMessagePatch(messageRef, message) {
  return {
    lastMessageId: messageRef.id,
    lastMessageText: String(message.text || "").slice(0, 5000),
    lastMessageFromAdmin: Boolean(message.fromAdmin),
    lastMessageTime: String(message.time || "").slice(0, 24),
    lastMessageAt: serverTimestamp(),
    updatedAt: serverTimestamp(),
  };
}
function chatListItem(snapshot) {
  const value = normalizeFirestoreValue(snapshot.data() || {});
  const messages = value.lastMessageId
    ? [{ text: String(value.lastMessageText || ""), fromAdmin: Boolean(value.lastMessageFromAdmin), time: String(value.lastMessageTime || "") }]
    : [];
  return { ...value, clientId: snapshot.id, messages };
}
function supportChatData(actor) {
  const profile = actor.profile;
  return {
    ownerUid: actor.firebaseUser.uid,
    userId: actor.firebaseUser.uid,
    userName: trimString(profile.name || "Пользователь", 80),
    userEmail: trimString(profile.email || actor.firebaseUser.email || "", 254),
    isOrder: false,
    title: "Поддержка / Мастер",
    itemTitle: "Поддержка / Мастер",
    status: "discussion",
    createdAt: serverTimestamp(),
    updatedAt: serverTimestamp(),
  };
}
async function ensureSupportChat(actor) {
  const chatId = actor.firebaseUser.uid;
  const { chatRef } = getChatOrderPaths(chatId);
  return runTransaction(db, async (transaction) => {
    const snapshot = await transaction.get(chatRef);
    if (snapshot.exists()) return { ...normalizeFirestoreValue(snapshot.data()), clientId: chatId };
    const chat = supportChatData(actor);
    transaction.set(chatRef, chat);
    return { ...chat, clientId: chatId };
  });
}
function requireCustomerOrderActor(actor) {
  if (actor.isStaff || actor.role !== "user") throw httpError("Персонал проекта не может создавать заказы покупателей.", 403);
  return actor;
}
function normalizeChatAttachment(value) {
  if (value == null) return null;
  if (!value || typeof value !== "object") throw httpError("Некорректное вложение.", 400);
  const url = String(value.url || "");
  if (url.length > CHAT_ATTACHMENT_LIMIT || !/^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(url)) {
    throw httpError("Вложение должно быть изображением PNG/JPEG/WebP не больше 500 КБ.", 413);
  }
  const name = trimString(value.name || "Чек", 180).replace(/[\u0000-\u001f\u007f]/g, "") || "Чек";
  return { url, name, isImage: true };
}
function requireMoneyAmount(value, min, max, label) {
  const amount = Number(value);
  if (!Number.isInteger(amount) || amount < min || amount > max) throw httpError(`${label} должна быть целым числом от ${min} до ${max} ₽.`, 400);
  return amount;
}
function createOrderId() {
  const random = typeof crypto.randomUUID === "function" ? crypto.randomUUID().replaceAll("-", "").slice(0, 12) : Math.random().toString(36).slice(2, 14);
  return `ord_${Date.now()}_${random}`;
}
function bundleUnitPrice(product, tier) {
  const rawBase = tier?.basePrice ?? product?.basePrice;
  const base = Number(rawBase);
  if (!Number.isSafeInteger(base) || base < 1 || base > 100000) {
    throw httpError(`Для товара «${trimString(product?.title || "Товар", 80)}» не настроена стартовая цена.`, 409);
  }
  const discount = Math.max(0, Math.min(99, Number(tier?.discount ?? product?.discount) || 0));
  return Math.max(1, Math.round((base * (100 - discount)) / 100));
}
function normalizeBundleOrderLines(rawItems, products) {
  if (!Array.isArray(rawItems) || rawItems.length < 1 || rawItems.length > 5) {
    throw httpError("Выберите от 1 до 5 разных товаров для комплекта.", 400);
  }
  const usedIds = new Set();
  let positionCount = 0;
  const items = rawItems.map((raw) => {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw httpError("Некорректная позиция комплекта.", 400);
    const productId = trimString(raw.productId, 100);
    const product = products.find((item) => String(item?.id || "") === productId);
    if (!product || product.hidden) throw httpError("Один из товаров больше недоступен в каталоге.", 409);
    if (product.unavailable) throw httpError(`Товар «${trimString(product.title, 80)}» сейчас недоступен.`, 409);
    if (usedIds.has(productId)) throw httpError("Один товар можно добавить в комплект только одной строкой.", 400);
    usedIds.add(productId);

    const quantity = Number(raw.quantity);
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > 99) throw httpError("Количество каждой позиции должно быть от 1 до 99.", 400);
    positionCount += quantity;
    if (positionCount > 100) throw httpError("В одном комплекте можно оформить не более 100 единиц товара.", 400);

    const tiers = Array.isArray(product.tiers) ? product.tiers : [];
    const tierName = trimString(raw.tierName, 80);
    let tier = null;
    if (tiers.length) {
      tier = tiers.find((candidate) => String(candidate?.name || "") === tierName);
      if (!tier) throw httpError(`Выберите доступный тариф для товара «${trimString(product.title, 80)}».`, 409);
    } else if (tierName) {
      throw httpError(`У товара «${trimString(product.title, 80)}» больше нет выбранного тарифа.`, 409);
    }
    const unitPrice = bundleUnitPrice(product, tier);
    return {
      productId,
      title: trimString(product.title || "Товар", 100),
      tierName,
      quantity,
      unitPrice,
    };
  });
  const subtotal = items.reduce((sum, item) => sum + item.unitPrice * item.quantity, 0);
  if (!Number.isSafeInteger(subtotal) || subtotal > 10_000_000) throw httpError("Сумма комплекта превышает допустимое значение.", 400);
  const bundleDiscount = positionCount >= 3 ? Math.round(subtotal * 0.1) : 0;
  const total = subtotal - bundleDiscount;
  return { items, positionCount, subtotal, bundleDiscount, total };
}
async function createCustomerOrder(body, actor) {
  requireCustomerOrderActor(actor);
  const isBundleOrder = Object.hasOwn(body || {}, "bundleItems");
  let itemId = trimString(body.itemId || "custom", 100) || "custom";
  let itemTitle = trimString(body.itemTitle || "Товар на заказ", 120) || "Товар на заказ";
  let tierName = trimString(body.tierName || "", 80);
  let approxPrice = trimString(body.priceText || "по договорённости", 120) || "по договорённости";
  let bundleOrder = null;
  try {
    const products = (await readPublicStore()).products || [];
    if (isBundleOrder) {
      bundleOrder = normalizeBundleOrderLines(body.bundleItems, products);
      itemId = "bundle";
      const summary = bundleOrder.items
        .map((item) => `${item.title}${item.tierName ? ` · ${item.tierName}` : ""} ×${item.quantity}`)
        .join(", ");
      itemTitle = `Комплект: ${summary}`;
      tierName = `Сборка · ${bundleOrder.positionCount} поз.`;
      approxPrice = `от ${bundleOrder.total} ₽${bundleOrder.bundleDiscount ? " (со скидкой 10%)" : ""}`;
    } else {
      const product = products.find((item) => String(item?.id || "") === itemId);
      if (itemId !== "custom" && products.length && !product) throw httpError("Товар не найден.", 404);
      if (product?.unavailable) throw httpError("Этот товар сейчас недоступен.", 409);
      if (product) {
        itemTitle = trimString(product.title || itemTitle, 120);
        const tiers = Array.isArray(product.tiers) ? product.tiers : [];
        if (tierName && tiers.length && !tiers.some((tier) => String(tier?.name || "") === tierName)) {
          throw httpError("Выбранный тариф больше недоступен. Обновите каталог и попробуйте снова.", 409);
        }
      }
    }
  } catch (error) {
    if (Number.isInteger(error?.status)) throw error;
    if (isBundleOrder) throw httpError("Не удалось проверить товары комплекта. Повторите попытку.", 503);
    // Keep single-item orders available if a public catalog read briefly fails; the staff-set invoice remains authoritative.
  }
  const fullTitle = trimString(tierName && !isBundleOrder ? `${itemTitle} (${tierName})` : itemTitle, 160);
  const orderId = createOrderId();
  const chatId = `order_${orderId}`;
  const orderRef = doc(db, "orders", orderId);
  const { chatRef, messagesRef } = getChatOrderPaths(chatId);
  const messageRef = doc(messagesRef);
  const bundleDetails = bundleOrder
    ? `\nСостав: ${bundleOrder.items.map((item) => `${item.title}${item.tierName ? ` — ${item.tierName}` : ""} ×${item.quantity}`).join("; ")}.`
    : "";
  const welcomeText = `Здравствуйте! Я хочу оформить заказ на «${fullTitle}» (ориентировочно: ${approxPrice}).${bundleDetails} Опишу пожелания и приложу материалы в этом чате.`;
  const message = makeChatMessage(actor, welcomeText);
  const timestamp = serverTimestamp();
  const userName = trimString(actor.profile.name || "Пользователь", 80);
  const userEmail = trimString(actor.profile.email || actor.firebaseUser.email || "", 254);
  const order = {
    id: orderId,
    chatId,
    ownerUid: actor.firebaseUser.uid,
    userId: actor.firebaseUser.uid,
    userName,
    userEmail,
    itemId,
    itemTitle: fullTitle,
    tierName,
    approxPrice,
    purpose: "order",
    paymentMethod: "manual_transfer",
    amount: 0,
    invoicePrice: null,
    ...(bundleOrder ? {
      bundleItems: bundleOrder.items,
      bundleSubtotal: bundleOrder.subtotal,
      bundleDiscount: bundleOrder.bundleDiscount,
      bundleTotal: bundleOrder.total,
    } : {}),
    status: "discussion",
    paid: false,
    createdAt: timestamp,
    updatedAt: timestamp,
  };
  const chat = {
    ownerUid: actor.firebaseUser.uid,
    userId: actor.firebaseUser.uid,
    userName,
    userEmail,
    clientId: chatId,
    isOrder: true,
    orderId,
    itemId,
    itemTitle: fullTitle,
    tierName,
    purpose: "order",
    paymentMethod: "manual_transfer",
    amount: 0,
    invoicePrice: null,
    status: "discussion",
    paid: false,
    createdAt: timestamp,
    ...chatLastMessagePatch(messageRef, message),
  };
  const batch = writeBatch(db);
  batch.set(orderRef, order);
  batch.set(chatRef, chat);
  batch.set(messageRef, message);
  await batch.commit();
  return { success: true, orderId, chatId, state: toPublicUser(actor.profile) };
}
async function getTransferDetails() {
  try {
    return resolveTransferDetails((await readPublicStore()).paymentInfo);
  } catch (_) {
    return clone(SITE_TRANSFER_DETAILS);
  }
}
async function createBalanceTopup(body, actor) {
  requireCustomerOrderActor(actor);
  const amount = requireMoneyAmount(body.amount ?? 50, ORDER_TOPUP_MIN, ORDER_TOPUP_MAX, "Сумма пополнения");
  const transfer = await getTransferDetails();
  const orderId = createOrderId();
  const chatId = `order_${orderId}`;
  const orderRef = doc(db, "orders", orderId);
  const { chatRef, messagesRef } = getChatOrderPaths(chatId);
  const messageRef = doc(messagesRef);
  const userName = trimString(actor.profile.name || "Пользователь", 80);
  const userEmail = trimString(actor.profile.email || actor.firebaseUser.email || "", 254);
  const title = "Пополнение баланса";
  const message = makeChatMessage(actor, `Заявка на пополнение баланса на ${amount} ₽ создана. После перевода прикреплю чек в этот чат.`);
  const timestamp = serverTimestamp();
  const order = {
    id: orderId,
    chatId,
    ownerUid: actor.firebaseUser.uid,
    userId: actor.firebaseUser.uid,
    userName,
    userEmail,
    itemId: "topup",
    itemTitle: title,
    tierName: "",
    approxPrice: `${amount} ₽`,
    purpose: "topup",
    paymentMethod: "manual_transfer",
    amount,
    invoicePrice: amount,
    status: "awaiting_payment",
    paid: false,
    createdAt: timestamp,
    updatedAt: timestamp,
  };
  const chat = {
    ownerUid: actor.firebaseUser.uid,
    userId: actor.firebaseUser.uid,
    userName,
    userEmail,
    clientId: chatId,
    isOrder: true,
    orderId,
    itemId: "topup",
    itemTitle: title,
    tierName: "",
    purpose: "topup",
    paymentMethod: "manual_transfer",
    amount,
    invoicePrice: amount,
    status: "awaiting_payment",
    paid: false,
    createdAt: timestamp,
    ...chatLastMessagePatch(messageRef, message),
  };
  const batch = writeBatch(db);
  batch.set(orderRef, order);
  batch.set(chatRef, chat);
  batch.set(messageRef, message);
  await batch.commit();
  return {
    success: true,
    orderId,
    chatId,
    amount,
    bankName: transfer.bankName,
    phone: transfer.phone,
    instructions: `Переведите ровно ${amount} ₽ на ${transfer.bankName} по номеру ${transfer.phone}. После перевода прикрепите чек в этот чат. Оплату и зачисление подтвердит только персонал проекта.`,
  };
}
async function listChatsForOwner(uid) {
  const snapshot = await getDocs(query(collection(db, "chats"), where("ownerUid", "==", String(uid)), limit(CHAT_MESSAGE_LIMIT)));
  return snapshot.docs.map(chatListItem).sort((a, b) => Number(b.updatedAt || 0) - Number(a.updatedAt || 0));
}
async function listRecentAdminChatMessages(uid) {
  const snapshot = await getDocs(query(
    collection(db, "chats"),
    where("ownerUid", "==", String(uid)),
    where("lastMessageFromAdmin", "==", true),
    orderBy("lastMessageAt", "desc"),
    limit(20),
  ));
  return snapshot.docs.map((item) => ({ clientId: item.id, ...normalizeFirestoreValue(item.data()) }));
}
async function listAllChats() {
  const snapshot = await getDocs(query(collection(db, "chats"), limit(CHAT_MESSAGE_LIMIT)));
  return snapshot.docs.map(chatListItem).sort((a, b) => Number(b.updatedAt || 0) - Number(a.updatedAt || 0));
}
async function readChat(chatId, actor) {
  if (String(chatId).startsWith("bot_")) throw unavailable("Fad AI требует защищённого AI API и отключён в автономной сборке.");
  if (String(chatId) === actor.firebaseUser.uid) await ensureSupportChat(actor);
  const { chatRef, messagesRef } = getChatOrderPaths(chatId);
  const snapshot = await getDoc(chatRef);
  if (!snapshot.exists()) throw httpError("Чат не найден.", 404);
  const chat = normalizeFirestoreValue(snapshot.data());
  if (!actor.isStaff && chat.ownerUid !== actor.firebaseUser.uid) throw httpError("Чат не найден.", 404);
  const messageSnapshot = await getDocs(query(messagesRef, orderBy("createdAt", "desc"), limit(CHAT_MESSAGE_LIMIT)));
  const messages = messageSnapshot.docs
    .map((item) => ({ id: item.id, ...normalizeFirestoreValue(item.data()) }))
    .reverse();
  return { ...chat, clientId: snapshot.id, messages };
}
async function sendChatMessage(body, actor) {
  const chatId = trimString(body.chatId, 120);
  const text = String(body.text || "").trim();
  if (!chatId || (!text && !body.attachment)) throw httpError("Пустое сообщение.", 400);
  if (text.length > 5000) throw httpError("Сообщение слишком длинное (максимум 5000 символов).", 413);
  if (chatId.startsWith("bot_")) throw unavailable("Fad AI требует защищённого AI API и отключён в автономной сборке.");
  if (chatId === actor.firebaseUser.uid) await ensureSupportChat(actor);
  const attachment = normalizeChatAttachment(body.attachment);
  const { chatRef, messagesRef } = getChatOrderPaths(chatId);
  const messageRef = doc(messagesRef);
  const message = makeChatMessage(actor, text, attachment ? { attachment } : {});
  const previewPatch = chatLastMessagePatch(messageRef, message);
  await runTransaction(db, async (transaction) => {
    const snapshot = await transaction.get(chatRef);
    if (!snapshot.exists()) throw httpError("Чат не найден.", 404);
    const chat = snapshot.data();
    if (!actor.isStaff && chat.ownerUid !== actor.firebaseUser.uid) throw httpError("Нет доступа к этому чату.", 403);
    if (!actor.isStaff && ["ready", "closed"].includes(String(chat.status || ""))) {
      throw httpError("Заказ завершён. Для нового заказа откройте отдельный чат.", 403);
    }
    transaction.update(chatRef, previewPatch);
    transaction.set(messageRef, message);
  });
  return {
    success: true,
    message: { id: messageRef.id, text: message.text, fromAdmin: message.fromAdmin, time: message.time, attachment: message.attachment || null },
    chat: { clientId: chatId },
  };
}
async function getInvoiceTransferInfo(orderId, actor) {
  const orderRef = doc(db, "orders", String(orderId));
  const snapshot = await getDoc(orderRef);
  if (!snapshot.exists()) throw httpError("Заказ не найден.", 404);
  const order = { id: snapshot.id, ...normalizeFirestoreValue(snapshot.data()) };
  if (!actor.isStaff && order.ownerUid !== actor.firebaseUser.uid) throw httpError("Заказ не найден.", 404);
  if (order.paid || order.status !== "awaiting_payment") throw httpError("Счёт недоступен для оплаты.", 409);
  const amount = Number(order.invoicePrice || order.amount || 0);
  if (!Number.isInteger(amount) || amount <= 0) throw httpError("Счёт ещё не выставлен.", 409);
  const transfer = await getTransferDetails();
  const instructions = `Переведите ровно ${amount} ₽ на ${transfer.bankName} по номеру ${transfer.phone}. После перевода прикрепите чек в этот чат. Оплату и статус заказа подтвердит только персонал проекта.`;
  return { success: true, orderId: snapshot.id, amount, phone: transfer.phone, instructions };
}
async function adminSetOrderInvoice(orderId, body, actor) {
  if (!isPrivilegedActor(actor)) throw httpError("Выставлять счёт могут только администратор и создатель.", 403);
  const amount = requireMoneyAmount(body.amount, 10, 5000, "Сумма счёта");
  const orderRef = doc(db, "orders", String(orderId));
  const chatId = `order_${String(orderId)}`;
  const { chatRef, messagesRef } = getChatOrderPaths(chatId);
  const messageRef = doc(messagesRef);
  let savedOrder;
  await runTransaction(db, async (transaction) => {
    const orderSnapshot = await transaction.get(orderRef);
    const chatSnapshot = await transaction.get(chatRef);
    if (!orderSnapshot.exists() || !chatSnapshot.exists()) throw httpError("Заказ или чат не найден.", 404);
    const order = orderSnapshot.data();
    if (order.purpose !== "order" || order.paid || order.status !== "discussion") throw httpError("Нельзя изменить счёт для этого заказа.", 409);
    const message = makeChatMessage(actor, `Мастер согласовал детали и выставил счёт на оплату: ${amount} ₽.`, {
      isSystem: true,
      isInvoice: true,
      invoiceAmount: amount,
      orderId: String(orderId),
      itemTitle: String(order.itemTitle || "Товар"),
    });
    const updatedAt = serverTimestamp();
    transaction.update(orderRef, { amount, invoicePrice: amount, status: "awaiting_payment", updatedAt });
    transaction.update(chatRef, {
      amount,
      invoicePrice: amount,
      status: "awaiting_payment",
      paid: false,
      paymentMethod: "manual_transfer",
      updatedAt,
      ...chatLastMessagePatch(messageRef, message),
    });
    transaction.set(messageRef, message);
    savedOrder = { id: orderSnapshot.id, ...normalizeFirestoreValue(order), amount, invoicePrice: amount, status: "awaiting_payment", paid: false };
  });
  return { success: true, order: savedOrder, amount };
}
async function adminConfirmOrderPayment(orderId, actor) {
  if (!isPrivilegedActor(actor)) throw httpError("Подтверждать оплату могут только администратор и создатель.", 403);
  const orderRef = doc(db, "orders", String(orderId));
  const chatId = `order_${String(orderId)}`;
  const { chatRef, messagesRef } = getChatOrderPaths(chatId);
  const messageRef = doc(messagesRef);
  let result;
  await runTransaction(db, async (transaction) => {
    const orderSnapshot = await transaction.get(orderRef);
    const chatSnapshot = await transaction.get(chatRef);
    if (!orderSnapshot.exists() || !chatSnapshot.exists()) throw httpError("Заказ или чат не найден.", 404);
    const order = orderSnapshot.data();
    if (order.paid || order.status !== "awaiting_payment") throw httpError("Заказ не ожидает подтверждения оплаты.", 409);
    const amount = Number(order.invoicePrice || order.amount || 0);
    if (!Number.isInteger(amount) || amount <= 0) throw httpError("Некорректная сумма заказа.", 409);
    if (!["order", "topup"].includes(String(order.purpose || ""))) throw httpError("Этот тип оплаты нельзя подтвердить в APK.", 409);
    const isTopup = order.purpose === "topup";
    const nextStatus = isTopup ? "ready" : "making";
    const messageText = isTopup
      ? `Перевод подтверждён! На ваш баланс зачислено ${amount} ₽.`
      : `Оплата на сумму ${amount} ₽ подтверждена. Заказ передан мастеру в работу.`;
    const message = makeChatMessage(actor, messageText, { isSystem: true });
    const updatedAt = serverTimestamp();
    if (isTopup) {
      const userRef = doc(db, "users", String(order.ownerUid || ""));
      const userSnapshot = await transaction.get(userRef);
      if (!userSnapshot.exists()) throw httpError("Пользователь заказа не найден.", 404);
      const currentBalance = Math.max(0, Math.floor(Number(userSnapshot.data().balance) || 0));
      transaction.update(userRef, { balance: currentBalance + amount, updatedAt });
    }
    transaction.update(orderRef, {
      paid: true,
      paidAt: updatedAt,
      status: nextStatus,
      paymentMethod: "manual_transfer",
      updatedAt,
    });
    transaction.update(chatRef, {
      paid: true,
      paidAt: updatedAt,
      status: nextStatus,
      paymentMethod: "manual_transfer",
      updatedAt,
      ...chatLastMessagePatch(messageRef, message),
    });
    transaction.set(messageRef, message);
    result = { id: orderSnapshot.id, ...normalizeFirestoreValue(order), paid: true, status: nextStatus, amount };
  });
  return { success: true, order: result };
}
async function adminSetOrderStatus(orderId, newStatus, actor, note = "") {
  if (!isPrivilegedActor(actor)) throw httpError("Менять статус заказа могут только администратор и создатель.", 403);
  if (!["making", "ready"].includes(String(newStatus))) throw httpError("Недопустимый статус заказа.", 400);
  const orderRef = doc(db, "orders", String(orderId));
  const chatId = `order_${String(orderId)}`;
  const { chatRef, messagesRef } = getChatOrderPaths(chatId);
  const messageRef = doc(messagesRef);
  let result;
  await runTransaction(db, async (transaction) => {
    const orderSnapshot = await transaction.get(orderRef);
    const chatSnapshot = await transaction.get(chatRef);
    if (!orderSnapshot.exists() || !chatSnapshot.exists()) throw httpError("Заказ или чат не найден.", 404);
    const order = orderSnapshot.data();
    if (order.purpose !== "order" || order.paid !== true || !["making", "ready"].includes(String(order.status || ""))) {
      throw httpError("Нельзя менять статус неоплаченного или завершённого заказа.", 409);
    }
    const text = note || (newStatus === "ready" ? "Заказ выполнен — смотрите результат работы." : "Заказ переведён в статус выполнения.");
    const message = makeChatMessage(actor, text, { isSystem: true });
    const updatedAt = serverTimestamp();
    transaction.update(orderRef, { status: newStatus, updatedAt });
    transaction.update(chatRef, { status: newStatus, updatedAt, ...chatLastMessagePatch(messageRef, message) });
    transaction.set(messageRef, message);
    result = { id: orderSnapshot.id, ...normalizeFirestoreValue(order), status: newStatus };
  });
  return { success: true, order: result };
}
async function deleteChatAsAdmin(chatId, actor) {
  if (actor.role !== "admin") throw httpError("Удалять чаты может только администратор.", 403);
  const { chatRef, messagesRef } = getChatOrderPaths(chatId);
  const snapshot = await getDoc(chatRef);
  if (!snapshot.exists()) throw httpError("Чат не найден.", 404);
  const chat = snapshot.data();
  const messages = await getDocs(messagesRef);
  for (let start = 0; start < messages.docs.length; start += 400) {
    const batch = writeBatch(db);
    messages.docs.slice(start, start + 400).forEach((item) => batch.delete(item.ref));
    await batch.commit();
  }
  const batch = writeBatch(db);
  if (chat.orderId) batch.delete(doc(db, "orders", String(chat.orderId)));
  batch.delete(chatRef);
  await batch.commit();
  return { success: true, deletedChatId: String(chatId) };
}
async function handleChatOrderApi(method, path, body) {
  if (method === "POST" && path === "/api/orders/start-deal") {
    const actor = await requireChatOrderActor();
    return apiResponse(await createCustomerOrder(body, actor));
  }
  if (method === "POST" && path === "/api/tbank/create-topup") {
    const actor = await requireChatOrderActor();
    return apiResponse(await createBalanceTopup(body, actor));
  }
  if (method === "GET" && path === "/api/chats/all") {
    const actor = await requireChatOrderActor();
    if (!actor.isStaff) throw httpError("Недостаточно прав для просмотра чатов.", 403);
    const chats = await listAllChats();
    return apiResponse({ success: true, chats: Object.fromEntries(chats.map((chat) => [chat.clientId, chat])) });
  }
  const userChatsMatch = path.match(/^\/api\/chats\/user\/([^/]+)$/);
  if (method === "GET" && userChatsMatch) {
    const actor = await requireChatOrderActor();
    const ownerUid = decodeURIComponent(userChatsMatch[1]);
    if (!actor.isStaff && ownerUid !== actor.firebaseUser.uid) throw httpError("Чаты недоступны.", 403);
    if (ownerUid === actor.firebaseUser.uid) await ensureSupportChat(actor);
    return apiResponse({ success: true, chats: await listChatsForOwner(ownerUid) });
  }
  if (method === "POST" && path === "/api/chats/send") {
    const actor = await requireChatOrderActor();
    return apiResponse(await sendChatMessage(body, actor));
  }
  if (method === "POST" && path === "/api/chats/bulk-action") throw unavailable("Массовые операции с чатами пока недоступны в автономной сборке.");
  const botActionMatch = path.match(/^\/api\/chats\/([^/]+)\/bot-action$/);
  if (method === "POST" && botActionMatch) throw unavailable("Действия помощника требуют защищённого серверного API.");
  if (method === "GET" && path === "/api/balance/pay-invoice") throw unavailable("Списание баланса требует защищённой Cloud Function. В APK используйте ручной перевод.");
  if (method === "POST" && path === "/api/balance/pay-invoice") throw unavailable("Списание баланса требует защищённой Cloud Function. В APK используйте ручной перевод.");
  const invoiceInfoMatch = path.match(/^\/api\/tbank\/invoice-info\/([^/]+)$/);
  if (method === "GET" && invoiceInfoMatch) {
    const actor = await requireChatOrderActor();
    return apiResponse(await getInvoiceTransferInfo(decodeURIComponent(invoiceInfoMatch[1]), actor));
  }
  const clientPaidMatch = path.match(/^\/api\/orders\/([^/]+)\/mark-client-paid$/);
  if (method === "POST" && clientPaidMatch) throw httpError("Отметить перевод оплаченным может только персонал после проверки чека. Прикрепите чек в чат.", 403);
  const invoiceSetMatch = path.match(/^\/api\/orders\/([^/]+)\/set-invoice$/);
  if (method === "POST" && invoiceSetMatch) {
    const actor = await requireChatOrderActor();
    return apiResponse(await adminSetOrderInvoice(decodeURIComponent(invoiceSetMatch[1]), body, actor));
  }
  const confirmMatch = path.match(/^\/api\/orders\/([^/]+)\/confirm-pay$/);
  if (method === "POST" && confirmMatch) {
    const actor = await requireChatOrderActor();
    return apiResponse(await adminConfirmOrderPayment(decodeURIComponent(confirmMatch[1]), actor));
  }
  const statusMatch = path.match(/^\/api\/orders\/([^/]+)\/status$/);
  if (method === "POST" && statusMatch) {
    const actor = await requireChatOrderActor();
    const status = String(body.status || "");
    return apiResponse(await adminSetOrderStatus(decodeURIComponent(statusMatch[1]), status, actor));
  }
  const closeMatch = path.match(/^\/api\/orders\/([^/]+)\/close$/);
  if (method === "POST" && closeMatch) {
    const actor = await requireChatOrderActor();
    return apiResponse(await adminSetOrderStatus(decodeURIComponent(closeMatch[1]), "ready", actor, "Заказ закрыт мастером."));
  }
  const chatMatch = path.match(/^\/api\/chats\/([^/]+)$/);
  if (chatMatch && method === "GET") {
    const actor = await requireChatOrderActor();
    return apiResponse({ success: true, chat: await readChat(decodeURIComponent(chatMatch[1]), actor) });
  }
  if (chatMatch && method === "DELETE") {
    const actor = await requireChatOrderActor();
    return apiResponse(await deleteChatAsAdmin(decodeURIComponent(chatMatch[1]), actor));
  }
  if (/^\/api\/(?:chats|orders|tbank)(?:\/|$)/.test(path)) {
    throw unavailable("Этот маршрут чатов или заказов не поддерживается в автономной сборке.");
  }
  return null;
}

async function handleApi(input, init = {}) {
  const rawUrl = typeof input === "string" ? input : input?.url || String(input || "");
  const url = new URL(rawUrl, window.location.href);
  const path = url.pathname.replace(/\/+$/, "") || "/";
  const { method, body } = await parseRequest(input, init);
  try {
    const chatOrderResponse = await handleChatOrderApi(method, path, body);
    if (chatOrderResponse) return chatOrderResponse;
    if (method === "POST" && path === "/api/engagement/referral/initialize") {
      return apiResponse(await callTrustedEngagementFunction("referralInitialize", body));
    }
    if (method === "POST" && path === "/api/engagement/streak/claim") {
      return apiResponse(await callTrustedEngagementFunction("dailyStreakClaim", body));
    }
    if (method === "GET" && path === "/api/bootstrap") return apiResponse(await bootstrapPayload());
    if (method === "GET" && path === "/api/live-sync") return apiResponse(await liveSyncPayload());
    if (method === "GET" && path === "/api/app-version") {
      return apiResponse({ success: true, config: await readAppVersionConfig() });
    }
    if (method === "POST" && path === "/api/app-version") {
      return apiResponse({ success: true, config: await saveAppVersionConfig(body) });
    }
    if (method === "POST" && path === "/api/broadcast-push") {
      return apiResponse(await sendBroadcastPush(body));
    }
    if (method === "GET" && path === "/api/version") {
      const config = await readAppVersionConfig();
      return apiResponse({ success: true, version: config.webVersion, config });
    }
    if (method === "POST" && path === "/api/version") {
      const previous = await readAppVersionConfig();
      const config = await saveAppVersionConfig({ ...previous, webVersion: body.version });
      return apiResponse({ success: true, version: config.webVersion, config });
    }
    if (method === "GET" && path === "/api/categories") return apiResponse({ success: true, categories: DEFAULT_CATEGORIES });
    if (method === "POST" && path === "/api/wheel/spin") {
      return apiResponse(await callTrustedWheelFunction("wheelSpin", body));
    }
    if (method === "POST" && path === "/api/wheel/unlock") {
      return apiResponse(await callTrustedWheelFunction("wheelUnlock", body));
    }
    if (method === "GET" && ["/api/products", "/api/ranks", "/api/ads", "/api/socials", "/api/settings", "/api/wheel", "/api/wheels", "/api/config", "/api/config/state"].includes(path)) {
      const role = auth.currentUser ? await getCurrentRole().catch(() => "user") : "";
      const privileged = isPrivilegedRole(role);
      const store = privileged ? await getSeedOrPrivateStore() : await readPublicStore();
      const projection = privileged ? createPublicProjection(store) : store;
      if (path === "/api/products") return apiResponse({ success: true, products: privileged ? store.products || [] : projection.products || [] });
      if (path === "/api/ranks") return apiResponse({ success: true, ranks: privileged ? store.ranks || [] : projection.ranks || [] });
      if (path === "/api/ads") return apiResponse({ success: true, ads: projection.ads || {} });
      if (path === "/api/socials") return apiResponse({ success: true, socials: projection.socials || {} });
      if (path === "/api/settings") return apiResponse({ success: true, settings: projection.settings || {} });
      if (path === "/api/config" || path === "/api/config/state") return apiResponse({ success: true, schemaVersion: 2, revision: projection.revision || 0, settings: projection.settings || {}, activeWheels: projection.wheels || [] });
      const current = auth.currentUser ? await getUserRecord().catch(() => null) : null;
      const authenticated = Boolean(auth.currentUser && current);
      const wheels = (projection.wheels || []).map((wheel) => personalizeWheel(wheel, current, authenticated));
      return apiResponse({ success: true, authenticated, wheels, wheelTabBg: projection.settings?.wheelTabBg || null, user: current ? toPublicUser(current) : null });
    }
    if (method === "POST" && path === "/api/settings") {
      const result = await mutateStore("settings", (store) => {
        store.siteSettings = normalizeSiteSettings(body, store.siteSettings || {});
        return store;
      });
      return apiResponse({ success: true, settings: result.store.siteSettings, revision: result.revision });
    }
    if (method === "POST" && path === "/api/ads") {
      const ads = body.ads && typeof body.ads === "object" ? body.ads : body;
      const result = await mutateStore("ads", (store) => { store.ads = clone(ads || {}); return store; });
      return apiResponse({ success: true, ads: result.store.ads, revision: result.revision });
    }
    if (method === "POST" && path === "/api/socials") {
      const socials = {};
      for (const key of ["youtube", "tgShop", "tgFounder"]) {
        const value = trimString(body[key], 2048);
        if (value && !/^https:\/\//i.test(value)) throw new Error("Все ссылки соцсетей должны использовать HTTPS.");
        socials[key] = value;
      }
      const result = await mutateStore("socials", (store) => { store.socials = socials; return store; });
      return apiResponse({ success: true, socials: result.store.socials, revision: result.revision });
    }
    if (method === "POST" && path === "/api/products") {
      const item = { ...clone(body), id: safeId(body.id, "product"), title: trimString(body.title, 100), image: String(body.image || "") };
      if (!item.title || !safeUrl(item.image)) throw new Error("Проверьте название и ссылку изображения товара.");
      item.price = trimString(item.price, 100); item.summary = trimString(item.summary, 1000); item.description = trimString(item.description || item.summary, 5000);
      item.tiers = Array.isArray(item.tiers) ? item.tiers.slice(0, 50) : [];
      const result = await mutateStore("save-product", (store) => {
        const index = store.products.findIndex((product) => String(product.id) === String(item.id));
        if (index >= 0) store.products[index] = item; else store.products.push(item);
        return store;
      });
      return apiResponse({ success: true, product: item, products: result.store.products, revision: result.revision });
    }
    const productDelete = path.match(/^\/api\/products\/([^/]+)$/);
    if (method === "DELETE" && productDelete) {
      const id = decodeURIComponent(productDelete[1]);
      const result = await mutateStore("delete-product", (store) => { store.products = store.products.filter((item) => String(item.id) !== id); return store; });
      return apiResponse({ success: true, products: result.store.products, revision: result.revision });
    }
    if (method === "POST" && path === "/api/ranks") {
      const rank = rankPayload(body);
      const result = await mutateStore("save-rank", (store) => {
        const index = store.ranks.findIndex((item) => String(item.id) === String(rank.id));
        if (index >= 0) store.ranks[index] = rank; else store.ranks.push(rank);
        return store;
      });
      return apiResponse({ success: true, rank, ranks: result.store.ranks, revision: result.revision });
    }
    const rankDelete = path.match(/^\/api\/ranks\/([^/]+)$/);
    if (method === "DELETE" && rankDelete) {
      const id = decodeURIComponent(rankDelete[1]);
      const result = await mutateStore("delete-rank", (store) => { store.ranks = store.ranks.filter((item) => String(item.id) !== id); return store; });
      return apiResponse({ success: true, ranks: result.store.ranks, revision: result.revision });
    }
    if (method === "GET" && path === "/api/promos") {
      await requireStaff({ privileged: true });
      const store = await getSeedOrPrivateStore();
      return apiResponse({ success: true, promos: store.promos || [] });
    }
    if (method === "POST" && path === "/api/promos") {
      const result = await mutatePromoCollection("save", body.id || "", body);
      return apiResponse({ success: true, promo: result.promo, promos: result.store.promos, revision: result.revision });
    }
    const promoDelete = path.match(/^\/api\/promos\/([^/]+)$/);
    if (method === "DELETE" && promoDelete) {
      const id = decodeURIComponent(promoDelete[1]);
      const existing = (await getSeedOrPrivateStore()).promos.find((item) => String(item.id) === id);
      if (!existing) throw Object.assign(new Error("Промокод не найден."), { status: 404 });
      const result = await mutateStore("delete-promo", (store) => { store.promos = store.promos.filter((item) => String(item.id) !== id); return store; });
      await deleteDoc(doc(db, "promoCodes", promoKey(existing.code))).catch(() => {});
      return apiResponse({ success: true, revision: result.revision });
    }
    if (method === "POST" && path === "/api/promos/validate") {
      const user = auth.currentUser;
      const promo = await readPromo(body.code);
      const error = validatePromo(promo, user?.uid || "");
      if (error) return apiResponse({ success: false, error }, 200);
      return apiResponse({ success: true, promo: { code: promo.code, type: promo.type, amount: Number(promo.amount || promo.discount || 0), discount: Number(promo.discount || promo.amount || 0), expiresAt: promo.expiresAt } });
    }
    if (method === "POST" && path === "/api/promos/activate") throw unavailable("Активация промокода с начислением баланса отключена: для безопасного зачисления нужна доверенная Cloud Function.");
    if (method === "GET" && path === "/api/admin/wheels") {
      await requireStaff({ privileged: true });
      const store = await getSeedOrPrivateStore();
      return apiResponse({ success: true, wheels: store.wheels || [] });
    }
    if (method === "POST" && path === "/api/wheel") {
      const wheel = validateWheel(body.wheel || body);
      const result = await mutateStore("save-wheel", (store) => {
        store.wheels = Array.isArray(store.wheels) ? store.wheels : [];
        const old = store.wheels.find((item) => String(item.id) === wheel.id);
        wheel.createdAt = old?.createdAt || Date.now(); wheel.updatedAt = Date.now();
        const index = store.wheels.findIndex((item) => String(item.id) === wheel.id);
        if (index >= 0) store.wheels[index] = wheel; else {
          if (store.wheels.length >= 50) throw new Error("Можно создать не более 50 колёс.");
          store.wheels.push(wheel);
        }
        return store;
      });
      return apiResponse({ success: true, wheel, revision: result.revision });
    }
    if (method === "POST" && path === "/api/admin/wheels/reorder") {
      const order = Array.isArray(body.order) ? body.order.map(String) : [];
      const result = await mutateStore("wheel-reorder", (store) => {
        if (order.length !== store.wheels.length || new Set(order).size !== order.length || store.wheels.some((wheel) => !order.includes(String(wheel.id)))) throw new Error("Порядок должен включать все колёса ровно один раз.");
        const position = new Map(order.map((id, index) => [id, index]));
        store.wheels = store.wheels.map((wheel) => ({ ...wheel, order: position.get(String(wheel.id)) })).sort((a, b) => a.order - b.order);
        return store;
      });
      return apiResponse({ success: true, wheels: result.store.wheels, revision: result.revision });
    }
    const wheelDelete = path.match(/^\/api\/admin\/wheels\/([^/]+)$/);
    if (method === "DELETE" && wheelDelete) {
      const id = decodeURIComponent(wheelDelete[1]);
      const result = await mutateStore("delete-wheel", (store) => {
        const found = store.wheels.some((wheel) => String(wheel.id) === id);
        if (!found) throw Object.assign(new Error("Колесо не найдено."), { status: 404 });
        store.wheels = store.wheels.filter((wheel) => String(wheel.id) !== id);
        return store;
      });
      return apiResponse({ success: true, revision: result.revision });
    }
    if (method === "GET" && path === "/api/users") {
      await requireStaff();
      const snapshot = await getDocs(collection(db, "users"));
      return apiResponse({ success: true, users: snapshot.docs.map((item) => toPublicUser({ id: item.id, ...item.data() })) });
    }
    if (method === "GET" && path === "/api/me") {
      const user = await requireAuthenticated();
      const record = await getUserRecord(user.uid);
      if (!record) throw Object.assign(new Error("Профиль пользователя не найден."), { status: 404 });
      return apiResponse({ success: true, user: toPublicUser(record) });
    }
    if (method === "POST" && path === "/api/users/sync") {
      const caller = await requireAuthenticated();
      const requestedId = String(body.id || caller.uid);
      const role = await getCurrentRole(true);
      if (requestedId !== caller.uid && !isStaffRole(role)) throw Object.assign(new Error("Нельзя изменять другой аккаунт."), { status: 403 });
      const ref = doc(db, "users", requestedId);
      const snapshot = await getDoc(ref);
      if (!snapshot.exists()) {
        if (requestedId !== caller.uid) throw Object.assign(new Error("Пользователь не найден."), { status: 404 });
        const created = await ensureUserRecord(caller);
        return apiResponse({ success: true, user: toPublicUser(created) });
      }
      const existing = { id: requestedId, ...normalizeFirestoreValue(snapshot.data()) };
      const patch = {};
      if (requestedId === caller.uid || isPrivilegedRole(role)) {
        if (typeof body.name === "string") patch.name = trimString(body.name, 80) || existing.name;
        if (typeof body.bio === "string" || body.clearBio === true) patch.bio = body.clearBio === true ? "" : trimString(body.bio, 500);
        if (typeof body.avatarUrl === "string" || body.clearAvatar === true) {
          const image = body.clearAvatar === true ? "" : String(body.avatarUrl || "");
          if (!safeUrl(image)) throw new Error("Некорректная ссылка на аватар.");
          patch.avatarUrl = image;
        }
      }
      if (requestedId === caller.uid && caller.email) patch.email = caller.email;
      if (isPrivilegedRole(role) && requestedId !== caller.uid) {
        if (body.balance !== undefined) patch.balance = Math.max(0, Math.floor(Number(body.balance) || 0));
        if (body.rank !== undefined) patch.rank = trimString(body.rank, 80) || "none";
        if (body.role !== undefined) patch.role = normalizeRole(body.role);
      } else if (role === "moderator" && requestedId !== caller.uid && body.role !== undefined) {
        const newRole = normalizeRole(body.role);
        if (!["user", "banned"].includes(newRole)) throw Object.assign(new Error("Модератор может только блокировать или разблокировать пользователя."), { status: 403 });
        patch.role = newRole;
      }
      if (Object.keys(patch).length) {
        if (!(role === "moderator" && requestedId !== caller.uid)) patch.updatedAt = serverTimestamp();
        await updateDoc(ref, patch);
      }
      const saved = await getUserRecord(requestedId);
      if (requestedId === caller.uid && window.currentFirebaseUser) Object.assign(window.currentFirebaseUser, saved || {});
      return apiResponse({ success: true, user: toPublicUser(saved || existing) });
    }
    if (method === "POST" && path === "/api/users/change-email") {
      const user = await requireAuthenticated();
      if (!user.email) throw new Error("Firebase Authentication не вернул Email аккаунта.");
      const email = user.email.trim().toLowerCase();
      const ref = doc(db, "users", user.uid);
      await updateDoc(ref, { email, updatedAt: serverTimestamp() });
      const record = await getUserRecord(user.uid);
      return apiResponse({ success: true, email, user: toPublicUser(record) });
    }
    if (method === "POST" && path === "/api/users/change-account-id") {
      const user = await requireAuthenticated();
      const wanted = trimString(body.accountId, 32).toUpperCase();
      if (!/^[A-Z0-9_-]{3,32}$/.test(wanted)) throw new Error("ID должен содержать 3–32 символа A–Z, 0–9, _ или -.");
      const userRef = doc(db, "users", user.uid);
      const nextMappingRef = doc(db, "accountIds", wanted);
      const callerRole = await getCurrentRole();
      const record = await runTransaction(db, async (transaction) => {
        const userSnap = await transaction.get(userRef);
        if (!userSnap.exists()) throw Object.assign(new Error("Профиль не найден."), { status: 404 });
        const current = normalizeFirestoreValue(userSnap.data());
        if (String(current.accountId || "").toUpperCase() === wanted) return { ...current, id: user.uid };
        const now = Date.now();
        const history = Array.isArray(current.accountIdChangeHistory)
          ? current.accountIdChangeHistory.filter((stamp) => now - Number(stamp) >= 0 && now - Number(stamp) < 30 * 86400000)
          : [];
        if (callerRole !== "admin" && history.length >= 3) throw Object.assign(new Error("Лимит смены ID за 30 дней исчерпан."), { status: 429, nextChangeAt: Number(history[0]) + 30 * 86400000 });
        const nextMapping = await transaction.get(nextMappingRef);
        if (nextMapping.exists() && nextMapping.data().uid !== user.uid) throw Object.assign(new Error("Этот ID уже занят."), { status: 409 });
        const oldId = String(current.accountId || "");
        const oldMappingRef = oldId ? doc(db, "accountIds", oldId) : null;
        const oldMapping = oldMappingRef ? await transaction.get(oldMappingRef) : null;
        const changedAt = Date.now();
        const nextHistory = [...history, changedAt];
        const firestoreHistory = nextHistory.map((stamp) => Timestamp.fromMillis(Number(stamp)));
        transaction.set(nextMappingRef, { uid: user.uid, createdAt: serverTimestamp() });
        if (oldMappingRef && oldMapping?.exists() && oldMapping.data().uid === user.uid) transaction.delete(oldMappingRef);
        transaction.update(userRef, { accountId: wanted, accountIdChangedAt: serverTimestamp(), accountIdChangeHistory: firestoreHistory, updatedAt: serverTimestamp() });
        return { ...current, id: user.uid, accountId: wanted, accountIdChangedAt: changedAt, accountIdChangeHistory: nextHistory };
      });
      if (window.currentFirebaseUser?.id === user.uid) Object.assign(window.currentFirebaseUser, record);
      window.saveUserCache?.(record); updateLocalAccount(record);
      const history = Array.isArray(record.accountIdChangeHistory) ? record.accountIdChangeHistory : [];
      const unlimited = callerRole === "admin";
      const changesRemaining = unlimited ? null : Math.max(0, 3 - history.length);
      const nextChangeAt = !unlimited && changesRemaining === 0 && history.length ? Number(history[0]) + 30 * 86400000 : null;
      return apiResponse({
        success: true,
        user: toPublicUser(record),
        accountId: wanted,
        accountIdChangedAt: record.accountIdChangedAt || null,
        accountIdChangeHistory: history,
        changesRemaining,
        monthlyLimit: unlimited ? null : 3,
        nextChangeAt,
        unlimited,
      });
    }
    if (method === "GET" && path === "/api/reviews") {
      const requested = Math.max(1, Math.min(200, Number(url.searchParams.get("limit") || 50)));
      const reviews = await listReviews(requested);
      return apiResponse({ success: true, reviews, total: reviews.length });
    }
    if (method === "GET" && path === "/api/reviews/eligibility") return apiResponse({ success: true, eligible: false, reason: "Для подтверждения покупки требуется подключённый сервер заказов." });
    if (method === "POST" && path === "/api/reviews") {
      throw unavailable("Отправка отзыва доступна после серверной проверки покупки. В автономной версии заказы не подключены.");
    }
    const reviewDelete = path.match(/^\/api\/reviews\/([^/]+)$/);
    if (method === "DELETE" && reviewDelete) {
      await requireStaff({ privileged: true });
      await deleteDoc(doc(db, "reviews", decodeURIComponent(reviewDelete[1])));
      return apiResponse({ success: true });
    }
    if (method === "GET" && path === "/api/winter-effects") {
      return apiResponse({ success: true, ...(await readWinterEffects()) });
    }
    if (method === "POST" && path === "/api/admin/winter-effects") {
      await requireAdmin();
      let mode;
      try {
        mode = normalizeWinterMode(body.mode ?? body.intensity);
      } catch (error) {
        error.status = 400;
        throw error;
      }
      let saved;
      await runTransaction(db, async (transaction) => {
        const snapshot = await transaction.get(winterConfigRef);
        const previous = snapshot.exists() ? normalizeWinterEffects(normalizeFirestoreValue(snapshot.data())) : normalizeWinterEffects();
        saved = {
          mode,
          intensity: winterIntensity(mode),
          excavatorTriggeredAt: previous.excavatorTriggeredAt || null,
          excavatorEventId: previous.excavatorEventId || 0,
        };
        transaction.set(winterConfigRef, { ...saved, updatedAt: serverTimestamp() });
      });
      return apiResponse({ success: true, ...normalizeWinterEffects({ ...saved, updatedAt: Date.now() }) });
    }
    if (method === "POST" && path === "/api/admin/winter-effects/excavator") {
      await requireAdmin();
      let saved;
      await runTransaction(db, async (transaction) => {
        const snapshot = await transaction.get(winterConfigRef);
        const previous = snapshot.exists() ? normalizeWinterEffects(normalizeFirestoreValue(snapshot.data())) : normalizeWinterEffects();
        const excavatorEventId = Math.max(Date.now(), Number(previous.excavatorEventId) + 1 || 0);
        saved = {
          mode: previous.mode,
          intensity: previous.intensity,
          excavatorTriggeredAt: serverTimestamp(),
          excavatorEventId,
        };
        transaction.set(winterConfigRef, { ...saved, updatedAt: serverTimestamp() });
      });
      return apiResponse({ success: true, ...normalizeWinterEffects({ ...saved, excavatorTriggeredAt: Date.now(), updatedAt: Date.now() }) });
    }
    if (method === "GET" && ["/api/advent", "/api/advent/status"].includes(path)) {
      return apiResponse(await adventStatusPayload({ ensureStored: true }));
    }
    if (method === "POST" && path === "/api/advent/claim") {
      return apiResponse(await claimAdventReward(body));
    }
    if (method === "GET" && path === "/api/admin/advent") {
      await requireAdmin();
      const config = await readAdventConfig({ ensureStored: true });
      return apiResponse({ success: true, config });
    }
    if (method === "POST" && path === "/api/admin/advent") {
      await requireAdmin();
      let config;
      try {
        config = buildAdventConfig(body, { timestampFromMillis: (value) => Timestamp.fromMillis(value) });
      } catch (error) {
        error.status = 400;
        throw error;
      }
      await setDoc(adventConfigRef, { ...config, updatedAt: serverTimestamp() });
      return apiResponse({ success: true, config: normalizeAdventConfig(config) });
    }
    if (method === "POST" && path === "/api/upload") return apiResponse(await uploadImage(body));
    if (method === "GET" && path === "/api/config/export") {
      await requireStaff({ privileged: true });
      const store = await getSeedOrPrivateStore();
      const json = { schemaVersion: 2, revision: Number(store.configMeta?.revision || 0), sections: exportSnapshot(store) };
      return apiResponse({ success: true, json, code: `FDK2:${encodeJson(json)}` });
    }
    if (method === "POST" && path === "/api/config/import") {
      const selected = Array.isArray(body.selectedSections) ? body.selectedSections.map(String) : exportSectionNames;
      const input = body.sections && typeof body.sections === "object" ? body.sections : body;
      const allowed = selected.filter((section) => exportSectionNames.includes(section) && Object.hasOwn(input, section));
      if (!allowed.length) throw new Error("Нет доступных разделов для импорта.");
      const result = await mutateStore("config-import", (store) => {
        for (const section of allowed) {
          if (section === "siteSettings") store.siteSettings = normalizeSiteSettings(input[section], store.siteSettings || {});
          else if (section === "wheels") {
            if (!Array.isArray(input[section]) || input[section].length > 50) throw new Error("Некорректный список колёс.");
            store.wheels = input[section].map(validateWheel);
          } else if (section === "ads" || section === "socials") store[section] = clone(input[section]);
        }
        return store;
      });
      return apiResponse({ success: true, importedSections: allowed, revision: result.revision });
    }
    if (method === "GET" && path === "/api/config/backups") {
      await requireStaff({ privileged: true });
      const snapshot = await getDocs(query(collection(db, "configBackups"), limit(50)));
      const revisions = snapshot.docs.map((item) => normalizeFirestoreValue(item.data())).sort((a, b) => Number(b.revision) - Number(a.revision));
      return apiResponse({ success: true, revisions });
    }
    if (method === "POST" && path === "/api/config/rollback") {
      await requireStaff({ privileged: true });
      const revision = Number(body.revision);
      const backupSnapshot = await getDoc(doc(db, "configBackups", `rev_${revision}`));
      if (!backupSnapshot.exists()) throw Object.assign(new Error("Ревизия не найдена."), { status: 404 });
      const backup = backupSnapshot.data();
      const snapshot = backup.snapshot || {};
      const result = await mutateStore("config-rollback", (store) => {
        for (const section of exportSectionNames) if (snapshot[section] !== undefined) store[section] = clone(snapshot[section]);
        return store;
      });
      return apiResponse({ success: true, revision: result.revision });
    }
    if (method === "POST" && path === "/api/config/reset") {
      const selected = Array.isArray(body.sections) ? body.sections.map(String) : [];
      const seed = await readSeedStore();
      const reset = selected.filter((section) => exportSectionNames.includes(section));
      if (!reset.length) throw new Error("Укажите разделы для сброса.");
      const result = await mutateStore("config-reset", (store) => {
        for (const section of reset) store[section] = clone(seed[section]);
        return store;
      });
      return apiResponse({ success: true, resetSections: reset, revision: result.revision });
    }
    if (method === "GET" && path === "/api/config/state") {
      const store = await readPublicStore();
      return apiResponse({ success: true, schemaVersion: 2, revision: store.revision || 0, settings: store.settings || {}, activeWheels: store.wheels || [] });
    }
    if (method === "GET" && path === "/api/admin/fad-ai") throw unavailable("Fad AI requires a protected API key and trusted server gateway; it is disabled in this client-only APK.");
    if (path.startsWith("/api/admin/fad-ai") || path.startsWith("/api/admin/bot-cache") || path === "/api/bot/models") throw unavailable("AI-панель отключена в автономной сборке: API-ключи нельзя безопасно хранить в мобильном клиенте.");
    if (/^\/api\/(?:auth\/id-login|auth\/session|auth\/logout|advent\/)/.test(path)) {
      throw unavailable("Этот маршрут требует доверенной серверной функции и отключён в автономной сборке.");
    }
    if (/^\/api\/(?:ranks\/purchase|ranks\/sell|ranks\/benefits\/claim|wheel\/spin|wheel\/unlock)/.test(path)) {
      throw unavailable("Операция с балансом или призом отключена до подключения защищённой Cloud Function.");
    }
    throw Object.assign(new Error(`Маршрут ${method} ${path} не реализован в автономной версии.`), { status: 501 });
  } catch (error) {
    const status = statusFor(error);
    const result = { success: false, error: firebaseErrorMessage(error) };
    if (Number.isFinite(error?.nextChangeAt)) result.nextChangeAt = error.nextChangeAt;
    return apiResponse(result, status);
  }
}

const api = { handle: handleApi, db, auth, app };
window.fedrikoFirestoreApi = api;
window.__resolveFedrikoApiReady?.(api);

let firstAuthState = true;
onAuthStateChanged(auth, async (firebaseUser) => {
  if (!authReadySettled) {
    authReadySettled = true;
    authReadyResolver(auth);
    window.__resolveFirebaseAuthReady?.(auth);
  }
  try {
    if (firebaseUser) {
      let userData;
      try {
        userData = await ensureUserRecord(firebaseUser);
      } catch (error) {
        console.error("Не удалось синхронизировать профиль Firestore:", error);
        const cached = window.readUserCache?.();
        userData = cached?.id === firebaseUser.uid ? { ...cached } : {
          id: firebaseUser.uid, accountId: createAccountId(), name: firebaseUser.displayName || "Пользователь",
          email: firebaseUser.email || "", avatarUrl: firebaseUser.photoURL || "", balance: 0, rank: "none", role: "user", bio: "",
        };
        window.showAppNotice?.("Профиль не синхронизирован с Firestore. Проверьте подключение и опубликованные Rules.", { type: "warning" });
      }
      window.currentFirebaseUser = toPublicUser(userData);
      updateLocalAccount(window.currentFirebaseUser);
      window.saveUserCache?.(window.currentFirebaseUser);
      void initializeEngagementProfile(pendingReferralRegistrationCode).catch((error) => {
        console.warn("Не удалось синхронизировать программу приглашений:", error);
      });
      window.syncUserBalance?.(window.currentFirebaseUser.balance ?? 0, 0);
      if (window.currentFirebaseUser.blocked || window.currentFirebaseUser.role === "banned") {
        window.showAppNotice?.("Ваш аккаунт заблокирован.", { type: "error" });
        await signOut(auth);
        return;
      }
      void window.requestNativeNotificationPermission?.();
      if (typeof window.loadBootstrap === "function") await window.loadBootstrap();
      if (typeof window.clearStoreCache === "function") window.clearStoreCache();
      window.renderUserProfile?.(window.currentFirebaseUser);
      window.renderProfileSection?.();
      window.handleSpaAuthStateChanged?.(true);
      window.loadWheels?.();
    } else {
      window.currentFirebaseUser = null;
      window.clearUserCache?.();
      if (typeof window.loadBootstrap === "function") await window.loadBootstrap();
      if (typeof window.resetNotificationsUI === "function") window.resetNotificationsUI();
      window.closeAdminPanel?.(null, { skipHistory: typeof window.activeSpaTab === "string" && window.activeSpaTab !== "admin" });
      window.handleSpaAuthStateChanged?.(false);
    }
  } catch (error) {
    console.error("Ошибка обработки состояния Firebase Auth:", error);
  } finally {
    if (firstAuthState) firstAuthState = false;
  }
});

window.changeAccountEmail = async (event) => {
  event?.preventDefault();
  event?.stopPropagation();
  const user = auth.currentUser;
  const emailInput = document.getElementById("settingProfileEmail");
  const passwordInput = document.getElementById("emailChangePassword");
  const button = document.getElementById("changeEmailButton");
  if (!user || !emailInput || !button) return;
  const email = emailInput.value.trim().toLowerCase();
  if (!/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(email) || email.length > 254) {
    emailInput.setCustomValidity("Введите корректный Email."); emailInput.reportValidity(); emailInput.setCustomValidity(""); return;
  }
  if (email === String(user.email || "").toLowerCase()) { window.showAppToast?.("Этот Email уже установлен."); return; }
  const password = passwordInput?.value || "";
  if (!password) { passwordInput?.setCustomValidity("Введите пароль для повторного подтверждения аккаунта."); passwordInput?.reportValidity(); passwordInput?.setCustomValidity(""); return; }
  button.disabled = true;
  try {
    await reauthenticateWithCredential(user, EmailAuthProvider.credential(user.email || "", password));
    await updateEmail(user, email);
    await user.getIdToken(true);
    await updateDoc(doc(db, "users", user.uid), { email, updatedAt: serverTimestamp() });
    if (window.currentFirebaseUser) window.currentFirebaseUser.email = email;
    window.saveUserCache?.(window.currentFirebaseUser);
    updateLocalAccount(window.currentFirebaseUser);
    if (passwordInput) passwordInput.value = "";
    window.renderUserProfile?.(window.currentFirebaseUser); window.renderProfileSection?.();
    emailInput.value = email;
    window.showAppNotice?.("Email аккаунта успешно изменён.", { type: "success" });
    window.closeProfileEditor?.();
  } catch (error) {
    window.showAppNotice?.(firebaseErrorMessage(error), { type: "error" });
  } finally { button.disabled = false; }
};

const startFirebaseAfterPaint = () => { auth.authStateReady?.().catch(() => {}); };
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", startFirebaseAfterPaint, { once: true });
else startFirebaseAfterPaint();
