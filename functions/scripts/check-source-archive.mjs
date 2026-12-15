import { access, readFile } from "node:fs/promises";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const sourceRoot = path.join(root, "capacitor-apk");
const paths = ["www/index.html", "www/firebase-runtime.js", "www/offline-config.js"];
const inlineScript = /<script\b[^>]*>([\s\S]*?)<\/script>/gi;
const indexPath = path.join(sourceRoot, paths[0]);
const indexHtml = await readFile(indexPath, "utf8");
let checkedInlineScripts = 0;
for (const match of indexHtml.matchAll(inlineScript)) {
  const script = match[1].trim();
  if (!script || /^\s*\{\s*"success"\s*:/s.test(script)) continue;
  new Function(script);
  checkedInlineScripts += 1;
}
for (const relativePath of paths.slice(1)) {
  const sourcePath = path.join(sourceRoot, relativePath);
  await access(sourcePath);
  execFileSync(process.execPath, ["--check", sourcePath], { stdio: "inherit" });
}
for (const relativePath of paths) {
  const assetPath = path.join(root, "capacitor-apk/android/app/src/main/assets/public", path.basename(relativePath));
  await access(assetPath);
  if ((await readFile(path.join(sourceRoot, relativePath), "utf8")) !== await readFile(assetPath, "utf8")) {
    throw new Error(`Android asset ${path.basename(relativePath)} is stale; run npm run android:sync with Node 24+`);
  }
}
console.log(`Source archive checks passed: ${checkedInlineScripts} inline scripts, runtime JavaScript, and synced Android assets.`);
