import { initializeApp } from "../www/firebase-app.js";
import { getAuth, signInWithEmailAndPassword, signOut } from "../www/firebase-auth.js";
import { doc, getDoc, getFirestore, setDoc, Timestamp } from "../www/firebase-firestore.js";
import { createDefaultAdventConfig } from "../www/offline-config.js";

// Keep this public payment destination in sync with app.py:TBANK_PHONE.
const siteTransferDetails = { bankName: "Т-Банк", phone: "+79879067951" };
const config = {
  apiKey: "AIzaSyCbGdy_QO3EDVbc_fmPVjLd686indHnSGw",
  authDomain: "fedriko-shops-69a15.firebaseapp.com",
  projectId: "fedriko-shops-69a15",
  storageBucket: "fedriko-shops-69a15.firebasestorage.app",
  messagingSenderId: "393723998771",
  appId: "1:393723998771:android:c30cee32bc86c1eeffa946",
};
const app = initializeApp(config);
const auth = getAuth(app);
const db = getFirestore(app);
const configRef = doc(db, "config", "store");
const publicStoreRef = doc(db, "public", "store");
const adventConfigRef = doc(db, "config", "advent");
const winterConfigRef = doc(db, "config", "winter");
const form = document.getElementById("seedForm");
const button = document.getElementById("seedButton");
const status = document.getElementById("status");

const defaultNavTabs = {
  showcase: { label: "Витрина", visible: true, merged_with: null, order: 0, custom: false, url: "" },
  ranks: { label: "Звания", visible: true, merged_with: null, order: 1, custom: false, url: "" },
  wheel: { label: "Колесо фортуны", visible: true, merged_with: null, order: 2, custom: false, url: "" },
  chats: { label: "Чаты", visible: true, merged_with: null, order: 3, custom: false, url: "" },
};
function makePublicProjection(store) {
  const settings = { ...(store.siteSettings || {}), nav_tabs: defaultNavTabs };
  const wheels = (store.wheels || []).filter((wheel) => wheel && (wheel.active === true || wheel.enabled === true)).map((wheel) => {
    const safe = { ...wheel };
    delete safe.accessPromoCodes;
    safe.sectors = (safe.sectors || []).map((sector) => {
      const item = { ...sector };
      if (["promo", "discount_promo", "balance_promo"].includes(item.prizeType)) {
        item.prizeValue = null;
        if (item.prizeType !== "balance") item.prizeMeta = {};
      }
      return item;
    });
    return safe;
  });
  return {
    schemaVersion: 2,
    revision: Number(store.configMeta?.revision || 0),
    version: String(settings.appVersion || store.appVersion || "1.6.6"),
    products: (store.products || []).filter((item) => item && item.hidden !== true),
    ranks: (store.ranks || []).filter((item) => item && item.status !== "hidden"),
    ads: store.ads || {}, socials: store.socials || {}, settings, wheels,
    categories: [{ id: "mods", title: "Товары для модов" }, { id: "ranks", title: "Звания и привилегии" }],
    adventCalendar: store.adventCalendar || null,
    siteSections: store.site_sections || settings.site_sections || [],
    winterEffects: store.winterEffects || { intensity: 0, excavatorEventId: 0, updatedAt: 0 },
    paymentInfo: siteTransferDetails,
    updatedAt: new Date().toISOString(),
  };
}
function friendlyError(error) {
  const code = String(error?.code || "");
  if (code.includes("permission-denied")) return "Доступ запрещён. Проверьте роль admin в users/{uid} и Firestore Rules.";
  if (code.includes("auth/") || code.includes("invalid-credential")) return "Не удалось войти. Проверьте Email и пароль Firebase.";
  return error?.message || "Не удалось загрузить данные.";
}
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  button.disabled = true;
  status.textContent = "Подключение к Firebase…";
  try {
    const email = document.getElementById("email").value.trim().toLowerCase();
    const password = document.getElementById("password").value;
    const credential = await signInWithEmailAndPassword(auth, email, password);
    const userDoc = await getDoc(doc(db, "users", credential.user.uid));
    if (!userDoc.exists() || String(userDoc.data().role || "").toLowerCase() !== "admin") {
      throw new Error("Для первичной загрузки назначьте users/{uid}.role = admin в Firebase Console.");
    }
    status.textContent = "Чтение каталога…";
    const response = await fetch("../www/store_data.json", { cache: "no-store" });
    if (!response.ok) throw new Error("Файл www/store_data.json не найден.");
    const store = await response.json();
    if (!Array.isArray(store.products) || store.products.length === 0) {
      throw new Error("В seed-файле нет карточек товаров. Импорт остановлен, чтобы не очистить каталог.");
    }

    const configSnapshot = await getDoc(configRef);
    const publicSnapshot = await getDoc(publicStoreRef);
    const mergedStore = configSnapshot.exists()
      ? { ...configSnapshot.data(), products: store.products, paymentInfo: siteTransferDetails }
      : { ...store, paymentInfo: siteTransferDetails };
    const projection = makePublicProjection(mergedStore);

    status.textContent = `Загрузка ${store.products.length} карточек; остальные данные сохраняются…`;
    if (configSnapshot.exists()) {
      await setDoc(configRef, { products: store.products, paymentInfo: siteTransferDetails }, { merge: true });
    } else {
      await setDoc(configRef, mergedStore);
    }
    if (publicSnapshot.exists()) {
      await setDoc(publicStoreRef, {
        products: projection.products,
        paymentInfo: projection.paymentInfo,
        schemaVersion: projection.schemaVersion,
        updatedAt: projection.updatedAt,
      }, { merge: true });
    } else {
      await setDoc(publicStoreRef, projection);
    }

    const adventSnapshot = await getDoc(adventConfigRef);
    if (!adventSnapshot.exists()) {
      const advent = createDefaultAdventConfig({ timestampFromMillis: (value) => Timestamp.fromMillis(value) });
      await setDoc(adventConfigRef, { ...advent, updatedAt: Timestamp.now() });
    }
    const winterSnapshot = await getDoc(winterConfigRef);
    if (!winterSnapshot.exists()) {
      await setDoc(winterConfigRef, {
        mode: "off",
        intensity: 0,
        excavatorTriggeredAt: null,
        excavatorEventId: 0,
        updatedAt: Timestamp.now(),
      });
    }
    status.textContent = `Готово. Загружено карточек: ${projection.products.length}; настройки календаря и зимнего эффекта проверены.`;
  } catch (error) {
    status.textContent = friendlyError(error);
  } finally {
    try { await signOut(auth); } catch (_) {}
    document.getElementById("password").value = "";
    button.disabled = false;
  }
});
