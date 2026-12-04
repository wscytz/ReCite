// Rebuild every icon from recite.svg.
//
//   node src-tauri/icons/build.mjs
//
// Needs rsvg-convert (librsvg). iconutil is used for the macOS .icns and is
// skipped on other systems. The artwork is drawn at three detail levels so
// the book stays readable when it is only a few pixels tall: the full
// blueprint, a medium one with fewer text lines, and a simple silhouette.

import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, "..", "..");
const source = readFileSync(path.join(here, "recite.svg"), "utf8");
const blueprint = source.replace(/^[\s\S]*?<svg[^>]*>/, "").replace(/<\/svg>\s*$/, "");

// The blueprint draws its plate from 16 to 496 in a 512 box. macOS icons sit
// on the system grid (824 of 1024, with a soft shadow); Windows icons fill
// the canvas and stay flat.
const PLATES = {
  mac: { scale: 824 / 480, offset: 100 },
  win: { scale: 960 / 480, offset: 32 },
};

const work = mkdtempSync(path.join(tmpdir(), "recite-icons-"));

function drop(xml, pattern, label) {
  const next = xml.replace(pattern, "");
  if (next === xml) throw new Error(`blueprint changed: could not find the ${label}`);
  return next;
}

function replaceAllChecked(xml, pattern, replacement, label, expected) {
  const hits = xml.match(pattern) ?? [];
  if (hits.length !== expected) {
    throw new Error(`blueprint changed: expected ${expected} × ${label}, found ${hits.length}`);
  }
  return xml.replace(pattern, replacement);
}

function dropTextLines(xml) {
  const next = xml.replace(/<g fill="none" stroke="#(?:E3E9EF|2B3644)"[^>]*>[\s\S]*?<\/g>/g, "");
  const before = xml.match(/<g fill="none" stroke="#(?:E3E9EF|2B3644)"/g) ?? [];
  if (before.length !== 2) {
    throw new Error(`blueprint changed: expected 2 text-line groups, found ${before.length}`);
  }
  return next;
}

function medium(xml) {
  // Half the lines, drawn a little heavier: the page still reads as text.
  // The lighter group comes first in the blueprint, the darker one second.
  return xml.replace(
    /<g fill="none" stroke="#(E3E9EF|2B3644)"[^>]*>([\s\S]*?)<\/g>/g,
    (whole, color, body) => {
      const paths = body.match(/<path[^>]*\/>/g) ?? [];
      const kept = paths
        .filter((_, index) => [1, 3, 5, 7].includes(index))
        .map((path) => path.replace(/stroke-width="[\d.]+"/, ""));
      return `<g fill="none" stroke="#${color}" stroke-width="8.5" stroke-linecap="butt">${kept.join("\n")}</g>`;
    },
  );
}

function simple(xml) {
  // No text lines and no stacked page edges; the shapes that carry the idea
  // (tilted book, light page, orange citation) get heavier contours.
  let next = dropTextLines(xml);
  next = drop(next, /<path\s+d="M -149 -96[\s\S]*?\/>/, "left page under-layer");
  next = drop(next, /<path d="M -145 74[^>]*\/>/, "left page hairline");
  next = drop(next, /<path\s+d="M 0 88[\s\S]*?\/>/, "first right page under-layer");
  next = drop(next, /<path\s+d="M 0 85[\s\S]*?\/>/, "second right page under-layer");
  next = drop(next, /<path d="M -16 95[^>]*\/>/, "spine tick");
  next = drop(next, /<path d="M -10 -94[^>]*\/>/, "left spine shade");
  next = drop(next, /<path d="M 0 -86 L 11 -102[^>]*\/>/, "right spine shade");
  next = replaceAllChecked(next, /stroke-width="7"/g, 'stroke-width="10.5"', "book contour (7)", 3);
  next = replaceAllChecked(next, /stroke-width="6\.5"/g, 'stroke-width="9"', "centre line (6.5)", 1);

  // The citation: drop the dark under-strokes and let orange take their
  // width, otherwise the accent shrinks to a thread.
  next = drop(
    next,
    /<path d="M 306 154 A 52 52 0 1 0 222\.0 195\.0 L 288\.2 246\.7" fill="none" stroke="#232C38" stroke-width="45"[^>]*\/>\s*/,
    "dark bubble under-stroke",
  );
  next = drop(
    next,
    /<path d="M 306 154 A 52 52 0 0 1 292\.6 188\.8 L 193\.6 298\.8" fill="none" stroke="#232C38" stroke-width="45"[^>]*\/>\s*/,
    "dark pointer under-stroke",
  );
  next = replaceAllChecked(
    next,
    /stroke="#D38A2B" stroke-width="32"/g,
    'stroke="#D38A2B" stroke-width="44"',
    "orange stroke (32)",
    2,
  );
  next = replaceAllChecked(next, /r="22\.5"/, 'r="26"', "pointer dot (22.5)", 1);
  next = replaceAllChecked(next, /stroke-width="13"/, 'stroke-width="18"', "tail outline (13)", 1);
  return next;
}

function tierFor(size, plate) {
  const content = size * (plate === "mac" ? 824 / 1024 : 960 / 1024);
  if (content >= 96) return blueprint;
  if (content >= 44) return medium(blueprint);
  return simple(blueprint);
}

function document(art, { plate, shadow = false, square = false, size }) {
  const { scale, offset } = PLATES[plate];
  const placement = `translate(${offset} ${offset}) scale(${scale}) translate(-16 -16)`;
  const shadowMarkup = shadow
    ? '<defs><filter id="shadow" x="-40%" y="-40%" width="180%" height="190%">'
      + '<feGaussianBlur stdDeviation="15"/></filter></defs>'
      + `<g transform="${placement}"><rect x="16" y="16" width="480" height="480" rx="108" `
      + 'fill="#000" opacity="0.32" transform="translate(0 7)" filter="url(#shadow)"/></g>'
    : "";
  const body = square ? art.replace('rx="108"', 'rx="0"') : art;
  const dimensions = size ? `width="${size}" height="${size}"` : "";
  return `<svg xmlns="http://www.w3.org/2000/svg" ${dimensions} viewBox="0 0 1024 1024">${shadowMarkup}<g transform="${placement}">${body}</g></svg>`;
}

let counter = 0;
function render(art, options, size, out) {
  const svg = path.join(work, `${counter++}.svg`);
  writeFileSync(svg, document(art, { ...options, size }));
  execFileSync("rsvg-convert", ["-w", String(size), "-h", String(size), "-o", out, svg]);
  return readFileSync(out);
}

function ico(frames) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(frames.length, 4);
  const entries = Buffer.alloc(16 * frames.length);
  let offset = header.length + entries.length;
  frames.forEach(({ size, png }, index) => {
    const at = 16 * index;
    entries.writeUInt8(size >= 256 ? 0 : size, at);
    entries.writeUInt8(size >= 256 ? 0 : size, at + 1);
    entries.writeUInt16LE(1, at + 4);
    entries.writeUInt16LE(32, at + 6);
    entries.writeUInt32LE(png.length, at + 8);
    entries.writeUInt32LE(offset, at + 12);
    offset += png.length;
  });
  return Buffer.concat([header, entries, ...frames.map((frame) => frame.png)]);
}

try {
  const icons = path.join(repo, "src-tauri", "icons");
  const publicDir = path.join(repo, "frontend", "public");
  mkdirSync(publicDir, { recursive: true });

  // macOS: one rendering per system size, shadowed from 128 px up.
  const iconset = path.join(work, "recite.iconset");
  mkdirSync(iconset);
  const mac = {};
  for (const size of [16, 32, 64, 128, 256, 512, 1024]) {
    mac[size] = render(
      tierFor(size, "mac"),
      { plate: "mac", shadow: size >= 128 },
      size,
      path.join(work, `mac-${size}.png`),
    );
  }
  const iconsetFiles = {
    "icon_16x16.png": 16,
    "icon_16x16@2x.png": 32,
    "icon_32x32.png": 32,
    "icon_32x32@2x.png": 64,
    "icon_128x128.png": 128,
    "icon_128x128@2x.png": 256,
    "icon_256x256.png": 256,
    "icon_256x256@2x.png": 512,
    "icon_512x512.png": 512,
    "icon_512x512@2x.png": 1024,
  };
  for (const [name, size] of Object.entries(iconsetFiles)) {
    writeFileSync(path.join(iconset, name), mac[size]);
  }
  if (process.platform === "darwin") {
    execFileSync("iconutil", ["-c", "icns", iconset, "-o", path.join(icons, "icon.icns")]);
  }

  // Windows: flat and full-bleed, one PNG frame per size in the .ico.
  const windows = {};
  for (const size of [16, 24, 32, 48, 64, 128, 256]) {
    windows[size] = render(
      tierFor(size, "win"),
      { plate: "win" },
      size,
      path.join(work, `win-${size}.png`),
    );
  }
  writeFileSync(
    path.join(icons, "icon.ico"),
    ico(Object.entries(windows).map(([size, png]) => ({ size: Number(size), png }))),
  );

  // The PNGs Tauri lists in tauri.conf.json, plus the Windows store tiles.
  const pngTargets = {
    "32x32.png": 32,
    "64x64.png": 64,
    "128x128.png": 128,
    "128x128@2x.png": 256,
    "icon.png": 512,
    "Square30x30Logo.png": 30,
    "Square44x44Logo.png": 44,
    "Square71x71Logo.png": 71,
    "Square89x89Logo.png": 89,
    "Square107x107Logo.png": 107,
    "Square142x142Logo.png": 142,
    "Square150x150Logo.png": 150,
    "Square284x284Logo.png": 284,
    "Square310x310Logo.png": 310,
    "StoreLogo.png": 50,
  };
  for (const [name, size] of Object.entries(pngTargets)) {
    const target = path.join(icons, name);
    if (windows[size]) writeFileSync(target, windows[size]);
    else render(tierFor(size, "win"), { plate: "win" }, size, target);
  }

  // In-app marks. The browser icon and the header show the simple silhouette;
  // the desktop loading window has room for the medium one. The touch icon is
  // a full square because the system applies its own mask.
  writeFileSync(path.join(publicDir, "recite-icon.svg"), document(simple(blueprint), { plate: "win" }));
  render(blueprint, { plate: "win", square: true }, 180, path.join(publicDir, "recite-icon-180.png"));
  writeFileSync(
    path.join(repo, "src-tauri", "shell", "recite-icon.svg"),
    document(medium(blueprint), { plate: "win" }),
  );
  console.log("icons rebuilt");
} finally {
  rmSync(work, { recursive: true, force: true });
}
