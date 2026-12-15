# Firestore setup for the standalone Capacitor frontend

The Android app in `capacitor-apk/` no longer depends on the Python web server. It uses Firebase Authentication and the Firebase JS SDK to access Firestore directly. Trusted wheel settlement runs in Firebase Cloud Functions and writes to Firestore with the Admin SDK; the APK never selects a winning sector or writes wallet state itself.

## First setup

1. Confirm the Firebase project is `fedriko-shops-69a15`; enable **Email/Password** in Firebase Authentication and create the Firestore database in Native mode.
2. Publish the rules in [`firestore.rules`](firestore.rules) and indexes in [`firestore.indexes.json`](firestore.indexes.json) using the Firebase Console or Firebase CLI. The default/fallback rule is deny-all. The app-version and broadcast metadata documents are public-read/admin-write only.
3. Deploy the trusted wheel handlers from the repository root. Cloud Functions deployment requires the project to have billing enabled (Blaze plan):
   ```sh
   npm ci --prefix functions
   firebase deploy --only functions
   ```
   The deployed `wheelSpin` and `wheelUnlock` HTTPS functions verify Firebase ID tokens, then settle wheel attempts and prizes in server-side Firestore transactions. Do not grant unauthenticated IAM invocation access beyond the function's public HTTP endpoint; user identity is checked from the Firebase token in each request.
4. Start the app, register the initial administrator with Email/Password, find its UID in Authentication, then in Firestore create/update `users/{UID}` and set `role` to `admin`. Firebase Console writes bypass client Rules; do not grant admin based on a user-supplied email.
5. Serve the repo over HTTP, open `capacitor-apk/tools/seed-firestore.html`, sign in with that admin, and import the product catalog from `capacitor-apk/www/store_data.json`. Existing `config/store` and `public/store` documents keep their other fields; the importer replaces the product list and refreshes the public manual-transfer instructions. Missing documents are initialized from the checked-in seed, and an empty product list is rejected. `public/store` remains the sanitized storefront projection (no internal promos, user data, or wheel access codes).
6. In Authentication → Settings → Authorized domains, allow `localhost` for browser testing. Verify the Android local origin on a device. No service-account credential is used by the app.

The checked-in `store_data.json` contains the five product cards restored from `app.py` defaults and the supplied product images. User and order collections remain empty. If the wheel catalog changes in `store_data.json`, run `npm run sync:seed --prefix functions` and commit the updated `functions/wheel-seed.json` with it. For any additional live-site changes, review the export before importing it.

## Hosting, interface updates, and notifications

`firebase.json` serves `capacitor-apk/www` as Firebase Hosting content, and `.firebaserc` selects `fedriko-shops-69a15` by default. Deploy the Hosting bundle, Rules, and indexes from the repository root with `firebase deploy --only hosting,firestore:rules,firestore:indexes`; the Android Capacitor config loads `https://fedriko-shops-69a15.web.app` online and uses its packaged `index.html` as the error/offline fallback. The Hosting headers keep the version manifest, HTML, and JavaScript fresh for OTA reloads.

The administrator settings panel saves `webVersion`, `apkVersion`, `apkUrl`, and `releaseNotes` to `config/app_version`; the APK link must be a direct HTTPS URL to a build signed with the app's existing certificate. `www/version.json` is the static fallback when the Firestore API is unavailable. The same panel can write a `title`/`body` broadcast to `config/broadcast_push`; its `createdAt` is a Firestore server timestamp. Android clients poll while the app is visible and show new broadcasts, catalog additions, balance increases, and administrator chat replies as local notifications. This is foreground polling, not FCM: delivery is not guaranteed while the app is closed or Android is restricting background work. A successful streak claim separately schedules a local reminder for 24 hours later.

## Data and trust boundaries

- `users/{uid}` contains the profile and protected state. Owners can update only name, email, avatar, bio, and account ID fields. Advent reward fields can change only in the same atomic write as the matching Rules-validated claim. Balance, rank, role, ban status, wheel attempts, wheel usage, and wheel prize history are not owner-writable.
- `config/store` stores the complete configuration and remains staff-only. `public/store` is the safe read-only storefront projection; privileged writes update both.
- `reviews/{id}` are created as `pending`; privileged users can moderate them.
- Promo codes are read by opaque per-code document key. Listing codes is staff-only.
- Chat messages are append-only documents under `chats/{chatId}/messages`; customers may read/write only their own chats and cannot change chat/order status or paid fields. `moderator`/`support` roles may read and reply to chats but have no invoice or payment authority; `support` is chat-only and cannot read `users` or `orders`.
- Customers may create only their own new `orders/{orderId}` request. Invoices, payment confirmation, order status changes, and top-up balance credits are restricted to `admin`/`creator` and are validated as paired Firestore writes. Customers cannot update `users/{uid}.balance`.
- Real-money checkout uses a manual bank transfer instruction only. The Android build mirrors the current site setting `app.py:TBANK_PHONE`; no online acquiring is enabled. Customers attach a receipt and staff alone confirms it.
- Balance-funded purchases, general rank purchases, and balance promo activation remain disabled. Random wheel outcomes are now handled only by the trusted `wheelSpin` Cloud Function; no client-provided result or client-side Firestore write can determine a payout.
- The wheel function validates the active wheel and request count, verifies the caller's account, selects weighted results on the server, and atomically updates `users/{uid}`. Paid attempts deduct profile balance after consuming that wheel's Advent bonus-spin counter; promo attempts decrement `wheelPromoSpins`; cooldown state, the last 100 spin receipts, balance prizes, rank entitlements, item credits, and one-time promo prizes are written in the same transaction. `wheelUnlock` stores per-user redemptions and global activation limits transactionally. Function-managed profile fields are still denied by Firestore Rules to ordinary clients.
- If `config/store` is absent during initial setup, the wheel function uses the checked-in default wheel/rank/product seed. Once imported, the staff-only `config/store` is authoritative; promo-prize templates and access codes are never read from the public projection.
- Advent rewards are credited directly to the owner's profile in the same atomic write as an immutable claim receipt: balance, item-credit counters, bonus-spin counters, discounts, and time-limited rank records are covered by Firestore Rules. The legacy `adventRedemptions` approval flow is retired. A missing `config/advent` returns the bundled 17-day season (20 December–5 January); an admin can then edit and persist it from the settings panel.
- The separate `app.py` JSON-store endpoint accepts `{ "wheelId": string, "count": 1..20 }`, settles outcomes server-side, and reports `remainingBonusSpins: 0`; it remains independent of Firestore Advent credits and does not spend them.

## Tests and APK workflow

Run `npm ci --prefix functions`, then `cd capacitor-apk && npm ci && npm run test:offline-config && npm run test:app-update-contract && npm run test:wheel-engine && npm run test:wheel-contract && npm run test:firestore-rules`. The last command runs owner-isolation and Advent Rules tests plus wheel transaction integration tests against the Firestore Emulator. The test project ID is `demo-fedriko-shops`, so it never targets the production Firebase project. The Cloud Function unit tests can also run by themselves with `npm --prefix functions run test:engine`; the Firestore integration test requires the emulator host exported by `firebase emulators:exec`.

The GitHub Actions workflow **Android APK** installs both packages, runs the config, app-update, wheel, rules, and transaction checks, syncs the Android assets with Node 24, builds the debug APK with JDK 21, then uploads `FedrikoShops-debug.apk` plus `FedrikoShops-source.zip` as workflow artifacts. It caches the debug keystore so subsequent sideloaded debug updates retain the same certificate; this is not a production release key. The source archive excludes installed Node modules and generated Android assets.
