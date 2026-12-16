import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "../..");
const [client, firebaseRuntime, server, rules, deployment, functionEntry, wheelService, wheelEngine, firebaseConfig] = await Promise.all([
  readFile(resolve(ROOT, "capacitor-apk/www/index.html"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/www/firebase-runtime.js"), "utf8"),
  readFile(resolve(ROOT, "app.py"), "utf8"),
  readFile(resolve(ROOT, "firestore.rules"), "utf8"),
  readFile(resolve(ROOT, "FIRESTORE_DEPLOY.md"), "utf8"),
  readFile(resolve(ROOT, "functions/index.js"), "utf8"),
  readFile(resolve(ROOT, "functions/wheel-service.js"), "utf8"),
  readFile(resolve(ROOT, "functions/wheel-engine.js"), "utf8"),
  readFile(resolve(ROOT, "firebase.json"), "utf8"),
]);

assert.match(client, /JSON\.stringify\(\{\s*wheelId:\s*wheel\.id,\s*count\s*\}\)/, "the client sends wheelId and count");
assert.match(client, /function wheelSelectedCount[\s\S]*?Math\.min\(20, Math\.max\(1,/, "the UI caps a spin batch at 20");
assert.match(client, /wheel\.myBonusSpins = d\.remainingBonusSpins;/, "the UI applies the remaining Advent-spin count");
assert.match(client, /const LIVE_SYNC_INTERVAL_MS = 3000;/, "live Firestore sync runs every three seconds");
assert.match(client, /if \(document\.hidden \|\| liveSyncPollInFlight \|\| navigator\.onLine === false\) return;/, "live sync pauses while the page is hidden");
assert.match(client, /applyPolledWheelProfile\(nextUser\);/, "profile polling refreshes wheel credits without rebuilding the wheel DOM");
const renderFields = client.match(/const LIVE_PROFILE_RENDER_FIELDS = \[([\s\S]*?)\];/)?.[1] || "";
assert.ok(renderFields.includes("rankQueue"), "rank changes still refresh the visible profile");
assert.doesNotMatch(renderFields, /wheelBonusSpins|wheelPromoSpins|wheelUsage|wheelItemCredits/, "wheel-only sync does not trigger a profile re-render");
assert.match(client, /function restoreLiveUiPosition\([\s\S]*?window\.scrollTo\(position\.x, position\.y\)/, "live updates preserve scroll position");
assert.match(client, /preserveLiveUiPosition\(\(\) => \{[\s\S]*?applyProducts\(products\)/, "data replacements run through the scroll-preserving wrapper");
assert.match(client, /html body\.theme-dark\[data-pill-style="blur"\] #mainSiteHeader[\s\S]*?background:transparent!important/, "the outer header stays transparent in Blur mode");
assert.match(client, /background-color:rgba\(23,25,32,\.9\)!important/, "dark Blur capsules use a dense matte surface");
assert.match(client, /background-color:rgba\(247,249,252,\.92\)!important/, "light Blur capsules use a dense matte surface");
assert.match(client, /advent-modal-content>\.ui-modal-head\{position:sticky!important[\s\S]*?background:rgba\(255,255,255,\.97\)!important/, "the Advent modal header remains frosted and readable while scrolling");

assert.match(firebaseRuntime, /const initial = defaultAdventConfig\(\);[\s\S]*?initializeAdventConfigIfMissing\(initial\)/, "a missing config/advent uses the bundled 17-day fallback");
assert.match(firebaseRuntime, /method === "GET" && \["\/api\/advent", "\/api\/advent\/status"\][\s\S]*?adventStatusPayload\(\{ ensureStored: true \}\)/, "GET Advent routes serve the fallback calendar");
assert.match(firebaseRuntime, /async function callTrustedWheelFunction\([\s\S]*?cloudfunctions\.net\//, "the Firebase API forwards wheel actions to the trusted function endpoint");
assert.match(firebaseRuntime, /path === "\/api\/wheel\/spin"\)[\s\S]*?callTrustedWheelFunction\("wheelSpin", body\)/, "POST /api/wheel/spin uses the trusted settlement handler");
assert.match(firebaseRuntime, /path === "\/api\/wheel\/unlock"\)[\s\S]*?callTrustedWheelFunction\("wheelUnlock", body\)/, "promo attempts use the same trusted Firestore boundary");
assert.match(firebaseRuntime, /function personalizeWheel\([\s\S]*?myPromoSpins:[\s\S]*?wheelPromoSpins[\s\S]*?myBonusSpins:[\s\S]*?wheelBonusSpins[\s\S]*?nextSpinAt:/, "authenticated wheel cards display Firestore-backed attempts and cooldowns");
assert.doesNotMatch(client, /wheel\.spinUnavailable|spinUnavailable\s*:|Вращение временно недоступно|ВРЕМЕННО НЕДОСТУПНО/, "the wheel UI no longer exposes or gates on a temporary-unavailable state");
assert.match(client, /async function loadWheels\([\s\S]*?data\.authenticated === true[\s\S]*?wheelStore\.authenticated = authenticated[\s\S]*?window\.currentFirebaseUser = profile[\s\S]*?wheelStore\.items =/, "wheel refreshes authenticated profile, balance, and attempts from Firestore");
assert.match(client, /async function spinWheel\([\s\S]*?const loaded = await loadWheels\(\)[\s\S]*?wheelAuthorizedFetch\("\/api\/wheel\/spin"/, "each spin verifies fresh Firestore state before posting to the trusted spin API");
assert.match(firebaseRuntime, /return apiResponse\(\{ success: true, authenticated, wheels, wheelTabBg:/, "wheel profile API reports an authenticated Firestore profile");
assert.doesNotMatch(firebaseRuntime, /path === "\/api\/wheel\/spin"\) throw unavailable\(/, "Firebase no longer contains the disabled spin placeholder");

assert.match(functionEntry, /verifyIdToken\(match\[1\], true\)/, "the Cloud Function verifies a revocable Firebase ID token");
assert.match(functionEntry, /invoker: "public"/, "mobile clients can reach the endpoint before token verification");
assert.match(functionEntry, /wheelSpin = onRequest/, "the trusted spin endpoint is exported for deployment");
assert.match(wheelService, /transaction\.update\(userRef, updatedProfile\)/, "attempt deductions and profile prizes commit atomically to users/{uid}");
assert.match(wheelService, /chooseWeightedSector\(sectors, randomInt\)/, "the winning sector is selected on the trusted server");
assert.match(wheelService, /wheelBonusSpins[\s\S]*?wheelPromoSpins[\s\S]*?wheelSpinHistory/, "the profile records consumed credits and spin results");
assert.match(wheelEngine, /value < 1 \|\| value > 20/, "the server enforces the 20-spin request limit");
assert.match(server, /1 <= raw_count <= 20/, "the legacy JSON-store endpoint keeps the same batch cap");
assert.match(server, /"remainingBonusSpins": 0/, "the separate JSON-store API never spends Firestore Advent credits");
assert.match(rules, /match \/wheelState\/\{wheelId\}[\s\S]*?allow read, write: if false;/, "clients cannot bypass the trusted spin service with wheel-state writes");
assert.match(rules, /'wheelPromoSpins', 'wheelPromoActivated', 'wheelUsage', 'wheelSpinHistory'/, "new spin-state fields are recognized only in privileged profile documents");
assert.match(firebaseConfig, /"source": "functions"[\s\S]*?"runtime": "nodejs22"/, "Firebase deploys the trusted Node 22 Functions source");
assert.match(deployment, /firebase deploy --only functions/, "deployment instructions include the trusted wheel handlers");
assert.doesNotMatch(deployment, /Firebase `POST \/api\/wheel\/spin` deliberately returns an unavailable response/, "deployment notes no longer describe a disabled wheel API");

console.log("Wheel contract tests passed: 20-spin cap, trusted auth and atomic payouts, profile credits, UI sync, Advent fallback, and frosted header rules.");
