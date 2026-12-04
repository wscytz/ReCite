// Stage the files the desktop bundle ships: backend source, the built
// frontend, and a single uv binary. Heavy or private things (venv, data,
// tests, .env, caches) are deliberately left out.
import { execFileSync } from "node:child_process";
import { cp, mkdir, readdir, rm, stat } from "node:fs/promises";
import { existsSync, realpathSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, "..");
const backend = path.join(repo, "backend");
const frontend = path.join(repo, "frontend", "dist");
const out = path.join(here, "resources");

if (!existsSync(path.join(frontend, "index.html"))) {
  throw new Error("frontend/dist is missing; run `npm run build` in frontend first.");
}

await rm(out, { recursive: true, force: true });
await mkdir(path.join(out, "backend"), { recursive: true });
await mkdir(path.join(out, "frontend"), { recursive: true });
await mkdir(path.join(out, "bin"), { recursive: true });

const keepAppFile = (source) =>
  !source.includes("__pycache__") &&
  !source.endsWith(".pyc") &&
  path.basename(source) !== ".DS_Store";

await cp(path.join(backend, "app"), path.join(out, "backend", "app"), {
  recursive: true,
  filter: keepAppFile,
});
for (const file of ["pyproject.toml", "uv.lock"]) {
  await cp(path.join(backend, file), path.join(out, "backend", file));
}
const pythonVersion = path.join(backend, ".python-version");
if (existsSync(pythonVersion)) {
  await cp(pythonVersion, path.join(out, "backend", ".python-version"));
}
await cp(frontend, path.join(out, "frontend", "dist"), {
  recursive: true,
  filter: (source) => path.basename(source) !== ".DS_Store",
});

let uv = process.env.UV_BIN?.trim();
if (!uv) {
  try {
    const finder = process.platform === "win32" ? "where" : "which";
    uv = execFileSync(finder, ["uv"], { encoding: "utf8" }).split(/\r?\n/)[0].trim();
  } catch {
    uv = undefined;
  }
}
if (!uv || !existsSync(uv)) {
  throw new Error("uv not found; install it or set UV_BIN to its full path.");
}
// Dereference package-manager symlinks (e.g. Homebrew) so staged resources hold a real binary.
const uvReal = realpathSync(uv);
const uvName = process.platform === "win32" ? "uv.exe" : "uv";
await cp(uvReal, path.join(out, "bin", uvName));
if (process.platform !== "win32") {
  const { chmod } = await import("node:fs/promises");
  await chmod(path.join(out, "bin", uvName), 0o755);
}

async function sizeOf(directory) {
  let total = 0;
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    total += entry.isDirectory() ? await sizeOf(full) : (await stat(full)).size;
  }
  return total;
}
console.log(
  `staged runtime: ${(await sizeOf(out) / 1024 / 1024).toFixed(1)} MB (uv: ${uvReal})`,
);
