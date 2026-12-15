# Firestore setup for the standalone Capacitor frontend

The Android app in `capacitor-apk/` no longer depends on the Python web server. It uses Firebase Authentication and the Firebase JS SDK to access Firestore directly.

## First setup

1. Confirm the Firebase project is `fedriko-shops-69a15`; enable **Email/Password** in Firebase Authentication and create the Firestore database in Native mode.
2. Publish the rules in [`firestore.rules`](firestore.rules) using the Firebase Console or Firebase CLI. The default/fallback rule is deny-all.
3. Start the app, register the initial administrator with Email/Password, find its UID in Authentication, then in Firestore create/update `users/{UID}` and set `role` to `admin`. Firebase Console writes bypass client Rules; do not grant admin based on a user-supplied email.
4. Serve the repo over HTTP, open `capacitor-apk/tools/seed-firestore.html`, sign in with that admin, and import the product catalog from `capacitor-apk/www/store_data.json`. Existing `config/store` and `public/store` documents keep their other fields; only their product lists are replaced. Missing documents are initialized from the checked-in seed, and an empty product list is rejected. `public/store` remains the sanitized storefront projection (no internal promos, user data, or wheel access codes).
5. In Authentication → Settings → Authorized domains, allow `localhost` for browser testing. Verify the Android local origin on a device. No service-account credential is used by the app.

The checked-in `store_data.json` contains the five product cards restored from `app.py` defaults and the supplied product images. User and order collections remain empty. For any additional live-site changes, review the export before importing it.

## Data and trust boundaries

- `users/{uid}` contains the profile and protected state. Owners can update only name, email, avatar, bio, and account ID fields. Balance, rank, role, and ban status are not owner-writable.
- `config/store` stores the complete configuration and remains staff-only. `public/store` is the safe read-only storefront projection; privileged writes update both.
- `reviews/{id}` are created as `pending`; privileged users can moderate them.
- Promo codes are read by opaque per-code document key. Listing codes is staff-only.
- Client-side code cannot securely adjudicate wallet mutations, random rewards, payments, or chat/order state. Those calls intentionally return a clear disabled-operation response instead of granting client write access. Add trusted Cloud Functions/API handlers before enabling them.

## APK workflow

Run the GitHub Actions workflow **Android APK** (or push a change under `capacitor-apk/`). It builds a debug APK with Node 24 and JDK 21 and uploads `FedrikoShops-debug.apk` plus `FedrikoShops-source.zip` as workflow artifacts.
