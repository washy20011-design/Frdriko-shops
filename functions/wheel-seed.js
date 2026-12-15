import { readFileSync } from "node:fs";

// Generated from capacitor-apk/www/store_data.json by scripts/sync-wheel-seed.mjs.
export const DEFAULT_WHEEL_STORE = JSON.parse(readFileSync(new URL("./wheel-seed.json", import.meta.url), "utf8"));
