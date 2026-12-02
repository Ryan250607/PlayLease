// Only publish exported pages and public runtime assets to the Python web root.
import { cp, readFile, writeFile, rm } from "node:fs/promises";
const output = new URL("../out/", import.meta.url);
const target = new URL("../../web/", import.meta.url);
await rm(new URL("_next", target), { recursive: true, force: true });
await cp(new URL("_next/static", output), new URL("_next/static", target), {recursive: true});
for (const page of ["index.html", "sign.html", "mobile.html"]) {
  // The production CSP allows local scripts only. Give the Next.js bootstrap
  // its own same-origin asset; keep the inert __NEXT_DATA__ JSON in the page.
  const html = await readFile(new URL(page, output), "utf8");
  const { createHash } = await import("node:crypto");
  const scripts = [];
  const published = html.replace(/<script>([\s\S]*?)<\/script>/g, (_, code) => {
    const hash = createHash("sha256").update(code).digest("hex").slice(0, 20);
    const path = "_next/static/chunks/bootstrap-" + hash + ".js";
    scripts.push(writeFile(new URL(path, target), code));
    return '<script src="/' + path + '"></script>';
  });
  await Promise.all(scripts);
  await writeFile(new URL(page, target), published);
}
// Preserve the existing public stylesheet URL.
await writeFile(new URL("style.css", target), await readFile(new URL("../src/layout.css", import.meta.url)));
