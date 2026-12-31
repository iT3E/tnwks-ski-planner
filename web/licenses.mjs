// Writes dist/LICENSES.txt: the license text of each package that is in the page.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";

const lock = JSON.parse(readFileSync("package-lock.json", "utf8"));
const parts = [];
for (const [path, about] of Object.entries(lock.packages)) {
  if (!path || about.dev || about.devOptional || about.optional) continue;
  const file = readdirSync(path).find((f) => /^licen[cs]e/i.test(f));
  const text = file ? readFileSync(path + "/" + file, "utf8").trim() : "License: " + about.license;
  parts.push(path.replace(/^.*node_modules\//, "") + " " + about.version + "\n\n" + text);
}
writeFileSync("dist/LICENSES.txt", parts.join("\n\n" + "-".repeat(72) + "\n\n") + "\n");
console.log(parts.length + " licenses");
