# Firestore setup for the standalone Capacitor frontend

The Android app in `capacitor-apk/` no longer depends on the Python web server. It uses Firebase Authentication and the Firebase JS SDK to access Firestore directly.

## First setup

1. Confirm the Firebase project is `fedriko-shops-69a15`; enable **Email/Password** in Firebase Authentication and create the Firestore database in Native mode.
2. Publish the rules in [`firestore.rules`](firestore.rules) using the Firebase Console or Firebase CLI. The default/fallback rule is deny-all.
3. Start the app, register the initial administrator with Email/Password, find its UID in Authentication, then in Firestore create/update `users/{UID}` and set `role` to `admin`. Firebase Console writes bypass client Rules; do not grant admin based on a user-supplied email.
4. Serve the repo over HTTP, open `capacitor-apk/tools/seed-firestore.html`, sign in with that admin, and import the product catalog from `capacitor-apk/www/store_data.json`. Existing `config/store` and `public/store` documents keep their other fields; the importer replaces the product list and refreshes the public manual-transfer instructions. Missing documents are initialized from the checked-in seed, and an empty product list is rejected. `public/store` remains the sanitized storefront projection (no internal promos, user data, or wheel access codes).
5. In Authentication → Settings → Authorized domains, allow `localhost` for browser testing. Verify the Android local origin on a device. No service-account credential is used by the app.

The checked-in `store_data.json` contains the five product cards restored from `app.py` defaults and the supplied product images. User and order collections remain empty. For any additional live-site changes, review the export before importing it.

## Data and trust boundaries

- `users/{uid}` contains the profile and protected state. Owners can update only name, email, avatar, bio, and account ID fields. Balance, rank, role, and ban status are not owner-writable.
- `config/store` stores the complete configuration and remains staff-only. `public/store` is the safe read-only storefront projection; privileged writes update both.
- `reviews/{id}` are created as `pending`; privileged users can moderate them.
- Promo codes are read by opaque per-code document key. Listing codes is staff-only.
- Chat messages are append-only documents under `chats/{chatId}/messages`; customers may read/write only their own chats and cannot change chat/order status or paid fields. `moderator`/`support` roles may read and reply to chats but have no invoice or payment authority; `support` is chat-only and cannot read `users` or `orders`.
- Customers may create only their own new `orders/{orderId}` request. Invoices, payment confirmation, order status changes, and top-up balance credits are restricted to `admin`/`creator` and are validated as paired Firestore writes. Customers cannot update `users/{uid}.balance`.
- Real-money checkout uses a manual bank transfer instruction only. The Android build mirrors the current site setting `app.py:TBANK_PHONE`; no online acquiring is enabled. Customers attach a receipt and staff alone confirms it.
- Balance-funded purchases, rank purchases, random wheel outcomes, and balance promo activation remain disabled until they can be moved behind trusted Cloud Functions/API handlers.
- Advent balance rewards are credited atomically with an immutable claim receipt. Other Advent claims (free content, rank, discount, and wheel-spin tickets) can create exactly one Rules-validated redemption request per claim in `adventRedemptions`. The user sees pending/fulfilled state; only admins can mark a request fulfilled, and should do so only after issuing the reward through a trusted project tool. APK wheel spinning itself remains disabled; the spin ticket is not a client-side spin payout.

## Rules tests and APK workflow

Run `cd capacitor-apk && npm ci && npm run test:firestore-rules` to exercise owner isolation, Advent claim and one-use redemption permissions, admin fulfillment, client payment/status denial, privileged invoice/payment writes, top-up credit, and staff chat access against the Firestore Emulator Suite. The test project ID is a `demo-*` ID, so it never targets the production Firebase project. The GitHub Actions workflow **Android APK** runs these rules tests before building the debug APK with Node 24 and JDK 21, then uploads `FedrikoShops-debug.apk` plus `FedrikoShops-source.zip` as workflow artifacts.
