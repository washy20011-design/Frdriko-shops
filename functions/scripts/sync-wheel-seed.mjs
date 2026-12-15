import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";

const HERE = resolve(fileURLToPath(new URL("..", import.meta.url)));
const sourcePath = resolve(HERE, "../capacitor-apk/www/store_data.json");
const targetPath = resolve(HERE, "wheel-seed.json");
const source = JSON.parse(await readFile(sourcePath, "utf8"));
const seed = Object.fromEntries(["wheels", "ranks", "products", "promos"].map((key) => [key, source[key] || []]));
await writeFile(targetPath, `${JSON.stringify(seed, null, 2)}\n`);
console.log(`Updated ${targetPath} from ${sourcePath}`);
