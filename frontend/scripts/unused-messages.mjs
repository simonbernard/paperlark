// Lists message keys no source file calls as m.<key>; inlang's own check cannot follow this code base.
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "paraglide" ? [] : files(path);
    return /\.(ts|svelte)$/.test(entry.name) ? [path] : [];
  });
}

// The desktop app in ../desktop uses the same messages.
const source = ["src", "../desktop/src"].flatMap(files).map((path) => readFileSync(path, "utf8")).join("\n");
const keys = readdirSync("messages").flatMap((area) =>
  Object.keys(JSON.parse(readFileSync(join("messages", area, "en.json"), "utf8"))).filter((key) => key !== "$schema"));
const unused = keys.filter((key) => !new RegExp(`\\bm\\.${key}\\b`).test(source));
if (unused.length) {
  console.error(`Unused messages:\n  ${unused.join("\n  ")}`);
  process.exit(1);
}
console.log(`All ${keys.length} messages are used.`);
