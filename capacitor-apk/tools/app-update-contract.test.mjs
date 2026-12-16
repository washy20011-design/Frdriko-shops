import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "../..");
const [client, runtime, plugin, manifest, filePaths, packageJson, capConfig, versionJson, firebaseJson, firebaseRc, rules] = await Promise.all([
  readFile(resolve(ROOT, "capacitor-apk/www/index.html"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/www/firebase-runtime.js"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/android/app/src/main/java/com/fedrikoshops/app/ApkUpdaterPlugin.java"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/android/app/src/main/AndroidManifest.xml"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/android/app/src/main/res/xml/file_paths.xml"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/package.json"), "utf8").then(JSON.parse),
  readFile(resolve(ROOT, "capacitor-apk/capacitor.config.json"), "utf8").then(JSON.parse),
  readFile(resolve(ROOT, "capacitor-apk/www/version.json"), "utf8").then(JSON.parse),
  readFile(resolve(ROOT, "firebase.json"), "utf8").then(JSON.parse),
  readFile(resolve(ROOT, ".firebaserc"), "utf8").then(JSON.parse),
  readFile(resolve(ROOT, "firestore.rules"), "utf8"),
]);

assert.equal(versionJson.webVersion, "1.6.7");
assert.equal(versionJson.apkVersion, "1.6.7");
assert.match(client, /const APP_BUILD_VERSION = "1\.6\.7"/);
assert.match(client, /<meta name="application-version" content="1\.6\.7"/);
assert.match(client, /function initAppVersion\(\)[\s\S]*?requestNativeNotificationPermission\(\)/,
  "Android notification permission is requested on application entry");
const applyAppVersionBlock = client.match(/function applyAppVersion\(ver\) \{[\s\S]*?\n\}/)?.[0] || "";
assert.ok(applyAppVersionBlock, "the app version display function exists");
assert.doesNotMatch(applyAppVersionBlock, /meta\.setAttribute/,
  "displaying a remote release version must not overwrite the locally installed web build version");
assert.equal((client.match(/function setupNativeNotificationActions\(/g) || []).length, 1,
  "local notification click handlers are registered only once");
assert.match(runtime, /void window\.requestNativeNotificationPermission\?\.\(\)/,
  "permission request is retried after Firebase login");
assert.match(client, /async function scheduleDailyStreakReminder[\s\S]*?24 \* 60 \* 60 \* 1000/,
  "a streak reward schedules its reminder 24 hours later");
assert.match(client, /claimDailyStreakReward[\s\S]*?scheduleDailyStreakReminder\(data\.state, data\)/,
  "successful streak claims schedule the local reminder");
assert.match(client, /function applyPolledProducts[\s\S]*?Новый товар в Fedriko Shops/,
  "live catalog updates notify about newly added products");
assert.match(client, /function applyPolledUser[\s\S]*?Баланс пополнен/,
  "live user balance increases create a system notification");
assert.match(runtime, /async function listRecentAdminChatMessages[\s\S]*?lastMessageFromAdmin/);
assert.match(client, /function processLiveAdminChatNotifications[\s\S]*?Ответ в чате Fedriko Shops/);
assert.match(client, /adminBroadcastPushForm[\s\S]*?adminBroadcastTitle[\s\S]*?adminBroadcastBody/);
assert.match(runtime, /path === "\/api\/broadcast-push"[\s\S]*?sendBroadcastPush\(body\)/);
assert.match(runtime, /const push = \{ title, body, createdAt: serverTimestamp\(\) \}/,
  "broadcast records include a server timestamp");
assert.match(runtime, /path === "\/api\/app-version"[\s\S]*?saveAppVersionConfig\(body\)/);
assert.match(rules, /'app_version'[\s\S]*'broadcast_push'/);

assert.equal(firebaseRc.projects.default, "fedriko-shops-69a15");
assert.equal(firebaseJson.hosting.public, "capacitor-apk/www");
assert.equal(capConfig.webDir, "www", "the Android UI is packaged from the local webDir");
assert.equal(capConfig.server, undefined, "a remote server.url must not replace the packaged local UI or trigger a WebView redirect");
assert.equal(capConfig.android.allowMixedContent, false);
assert.match(client, /function isPackagedAndroidUi\([\s\S]*?hostname === "localhost"/,
  "local Android builds are identified without relying on https://localhost URL redirects");
assert.match(client, /const webIsNewer = !isPackagedAndroidUi\(\) &&/,
  "packaged Android web assets update with the APK instead of reloading an unchanged localhost bundle");
assert.ok(packageJson.dependencies["@capacitor/local-notifications"]);
assert.match(manifest, /android\.permission\.POST_NOTIFICATIONS/);
assert.match(manifest, /android\.permission\.REQUEST_INSTALL_PACKAGES/);
assert.match(manifest, /android:name="androidx\.core\.content\.FileProvider"/);
assert.match(plugin, /@CapacitorPlugin\(name = "ApkUpdater"\)/);
assert.match(plugin, /void downloadAndInstall\(PluginCall call\)/);
assert.match(plugin, /Settings\.ACTION_MANAGE_UNKNOWN_APP_SOURCES/);
assert.match(plugin, /FileProvider\.getUriForFile/);
assert.match(plugin, /notifyListeners\("downloadProgress"/);
assert.match(filePaths, /cache-path name="apk_updates" path="apk-updates\/"/);

console.log("App update contract tests passed: Hosting/version metadata, OTA and APK update paths, Android permissions, local notifications, and event routes.");
