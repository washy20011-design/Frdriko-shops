import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "../..");
const [client, runtime, functionEntry, engagementService, rules] = await Promise.all([
  readFile(resolve(ROOT, "capacitor-apk/www/index.html"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/www/firebase-runtime.js"), "utf8"),
  readFile(resolve(ROOT, "functions/index.js"), "utf8"),
  readFile(resolve(ROOT, "functions/engagement-service.js"), "utf8"),
  readFile(resolve(ROOT, "firestore.rules"), "utf8"),
]);

assert.match(runtime, /async function callTrustedEngagementFunction\([\s\S]*?cloudfunctions\.net\//,
  "engagement actions cross the trusted Cloud Functions boundary");
assert.match(runtime, /path === "\/api\/engagement\/referral\/initialize"\)[\s\S]*?callTrustedEngagementFunction\("referralInitialize", body\)/,
  "referral initialization routes to its trusted handler");
assert.match(runtime, /path === "\/api\/engagement\/streak\/claim"\)[\s\S]*?callTrustedEngagementFunction\("dailyStreakClaim", body\)/,
  "daily streak claims route to their trusted handler");
assert.match(runtime, /window\.ensureEngagementProfile = initializeEngagementProfile/,
  "the profile card can retry referral-code initialization");
assert.match(runtime, /registerReferralCode[\s\S]*?FED-\[A-Z0-9\]\{6\}/,
  "registration accepts the same referral-code format as the trusted service");
assert.match(runtime, /\/api\/engagement\/referral\/initialize[\s\S]*?referralCode: code/,
  "registration forwards its referral attribution to the service");
assert.match(functionEntry, /verifyIdToken\(match\[1\], true\)/,
  "Cloud Functions verify Firebase ID tokens before processing rewards");
assert.match(functionEntry, /export const referralInitialize = onRequest/,
  "the referral handler is exported for deployment");
assert.match(functionEntry, /export const dailyStreakClaim = onRequest/,
  "the streak handler is exported for deployment");
assert.match(engagementService, /transaction\.update\(inviterRef,[\s\S]*?balance: inviterBalance \+ rewardAmount/,
  "referral rewards are credited atomically to the inviter");
assert.match(engagementService, /transaction\.update\(userRef, patch\)/,
  "streak claims and profile rewards commit in one transaction");
assert.match(engagementService, /assignedUserId: userId[\s\S]*?expiresAt: currentTime \+ STREAK_PROMO_LIFETIME_MS/,
  "streak discount promos are personal and time-limited");
assert.match(rules, /match \/referralCodes\/\{code\}[\s\S]*?allow read, write: if false;/,
  "clients cannot inspect or forge referral-code ownership");
assert.match(rules, /'referralCode', 'referralCount', 'referredUsers', 'referralEarned'[\s\S]*?'dailyStreakPromoExpiresAt'/,
  "initial profile rules include the engagement defaults");
assert.match(client, /function showProductSkeletons\([\s\S]*?aria-busy", "true"/,
  "catalog skeletons announce their loading state");
assert.match(client, /function showReviewSkeletons\([\s\S]*?aria-busy", "true"/,
  "review skeletons announce their loading state");
assert.match(client, /function renderProducts\([\s\S]*?grid\.setAttribute\("aria-busy", "false"\)/,
  "rendering catalog results clears aria-busy");
assert.match(client, /async function renderReviewsPreview\([\s\S]*?container\.setAttribute\("aria-busy", "false"\)/,
  "rendering review results clears aria-busy");
assert.match(client, /function prefillRegistrationReferralCode\([\s\S]*?new URLSearchParams\(window\.location\.search\)\.get\("ref"\)/,
  "referral links pre-fill the registration attribution field");
assert.match(runtime, /function normalizeBundleOrderLines\([\s\S]*?positionCount > 100/,
  "bundle creation checks catalog items and caps the quantity");
assert.match(runtime, /const bundleDiscount = positionCount >= 3 \? Math\.round\(subtotal \* 0\.1\) : 0/,
  "the order calculator uses the displayed three-unit discount rule");
assert.match(rules, /function validBundleItems\([\s\S]*?function bundleUnitCount\([\s\S]*?function bundleItemsSubtotal\([\s\S]*?expectedBundleDiscount/,
  "Firestore validates bundle line limits and quote arithmetic");

console.log("Engagement contract tests passed: trusted routes, profile and referral attribution, reward security rules, loading states, and bundle math alignment.");
