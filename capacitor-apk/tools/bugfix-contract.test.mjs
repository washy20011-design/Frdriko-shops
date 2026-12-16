import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "../..");
const [client, runtime, capConfig] = await Promise.all([
  readFile(resolve(ROOT, "capacitor-apk/www/index.html"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/www/firebase-runtime.js"), "utf8"),
  readFile(resolve(ROOT, "capacitor-apk/capacitor.config.json"), "utf8").then(JSON.parse),
]);

for (const formId of ["emailLoginForm", "registerForm"]) {
  const openTag = client.match(new RegExp(`<form id="${formId}"[^>]*>`))?.[0];
  assert.ok(openTag, `${formId} exists`);
  assert.doesNotMatch(openTag, /\b(?:action|method)\s*=/i, `${formId} has no native HTTP action or method`);
  assert.match(openTag, /onsubmit="[^"]*preventDefault\(\)[^"]*stopPropagation\(\)[^"]*handleAuthFormSubmit\(event\)/,
    `${formId} cancels and stops submit events`);
}
assert.match(client, /function handleAuthSubmitClick\(event\)[\s\S]*?event\?\.preventDefault\?\.\(\)[\s\S]*?event\?\.stopPropagation\?\.\(\)[\s\S]*?form\.requestSubmit\(button\)/,
  "auth-button clicks are canceled, stopped, validated, then routed through the guarded submit handler");
assert.match(client, /class="auth-forgot-password"[\s\S]*?Забыли пароль\?/);
assert.match(client, /#tabRegisterBtn:not\(\.active\)[^}]*color:#1e293b/);
assert.match(client, /\.auth-forgot-password[^}]*color:#475569!important/);
assert.match(client, /#adChatBtn\{color:#dc2626!important\}/);
assert.match(client, /function handleInternalAnchorClick\([\s\S]*?navigateToSpaRoute\(parseSpaLocation\(destination\.pathname\)/,
  "internal storefront links stay in the packaged SPA instead of opening another browser context");

assert.equal(capConfig.webDir, "www");
assert.equal(capConfig.server, undefined, "the packaged app must not be replaced by a remote Capacitor server URL");
assert.match(client, /url\.origin !== window\.location\.origin \|\| !url\.pathname\.startsWith\("\/api\/"\)/,
  "same-origin API calls are intercepted before the native fetch path");
assert.match(client, /return api\.handle\(input, init\)/, "local API traffic is routed to the Firestore runtime");
assert.match(runtime, /path === "\/api\/config" \|\| path === "\/api\/config\/state"/,
  "the local config API handles both the root and state routes");
assert.match(runtime, /if \(path === "\/api\/products"\) return apiResponse\(\{ success: true, products:/);
assert.match(runtime, /method === "GET" && path === "\/api\/reviews"/);
assert.match(runtime, /method === "GET" && \["\/api\/advent", "\/api\/advent\/status"\]/);

assert.match(client, /const REVIEW_REQUEST_TIMEOUT_MS = 5000/);
assert.match(client, /function withRequestTimeout\([\s\S]*?Promise\.race\(\[promise, timeout\]\)/,
  "review requests have a real deadline even if Firestore never resolves");
assert.match(client, /name === "reviews"\s*\? await withRequestTimeout\(request, REVIEW_REQUEST_TIMEOUT_MS/,
  "the review cache request is capped at five seconds");
assert.match(client, /function showReviewSkeletons\([\s\S]*?setTimeout\([\s\S]*?REVIEW_REQUEST_TIMEOUT_MS[\s\S]*?showReviewsEmptyState\(\)/,
  "a review skeleton always clears within five seconds even if no request completes");
assert.match(client, /function showReviewsEmptyState\([\s\S]*?Отзывов пока нет/);
assert.match(client, /e\?\.name === "TimeoutError"\) apply\(\{ reviews: \[\], total: 0 \}\)/,
  "a timed-out review request resolves to the empty-state message");
assert.match(client, /function showReviewsLoadError\([\s\S]*?clearReviewSkeletonFallback\(\)/,
  "review errors clear the skeleton state");

assert.doesNotMatch(client, /Вращение временно недоступно|ВРЕМЕННО НЕДОСТУПНО|wheel\.spinUnavailable/,
  "the wheel no longer shows or gates on a temporary-unavailable flag");
assert.match(client, /async function spinWheel\([\s\S]*?const loaded = await loadWheels\(\)[\s\S]*?wheelHasAuthenticatedProfile\(\)[\s\S]*?wheelAuthorizedFetch\("\/api\/wheel\/spin"/,
  "the wheel refreshes authorization, balance, and attempts from Firestore before spinning through the trusted API");
assert.match(runtime, /myPromoSpins: authenticated \? wheelProfileCount\(profile\?\.wheelPromoSpins/);
assert.match(runtime, /myBonusSpins: authenticated \? wheelProfileCount\(profile\?\.wheelBonusSpins/);
assert.match(runtime, /return apiResponse\(\{ success: true, authenticated, wheels, wheelTabBg:/);
assert.match(runtime, /method === "POST" && path === "\/api\/wheel\/spin"[\s\S]*?callTrustedWheelFunction\("wheelSpin", body\)/);

console.log("Bug-fix contract tests passed: auth form guards, local Capacitor routing, bounded review loading, wheel Firestore checks, and contrast colors.");
