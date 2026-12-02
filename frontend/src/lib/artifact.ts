/**
 * The artifact wrapper: model-generated HTML is never injected into the app
 * document. It is wrapped in a fresh document with a zero-external CSP and a
 * tiny bootstrap, then written into the sandboxed host frame.
 *
 * CSP cannot stop JavaScript from assigning location.href, so the wrapper also
 * strips meta/link/base tags, blocks anchor clicks and form submission. The
 * sandbox still has no same-origin access to the app, no storage and no
 * network APIs, which is the boundary the roadmap asks for.
 */

export const ARTIFACT_CSP = [
  "default-src 'none'",
  "script-src 'unsafe-inline' blob:",
  "style-src 'unsafe-inline'",
  "img-src data: blob:",
  "font-src 'none'",
  "connect-src 'none'",
  "media-src 'none'",
  "frame-src 'none'",
  "object-src 'none'",
  "worker-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join('; ')

export const ARTIFACT_INITIAL_HEIGHT = 320
export const ARTIFACT_MIN_HEIGHT = 120
export const ARTIFACT_MAX_HEIGHT = 900

export function sanitizeArtifact(source: string): string {
  return source
    .replace(/<meta\b[^>]*>/gi, '')
    .replace(/<link\b[^>]*>/gi, '')
    .replace(/<base\b[^>]*>/gi, '')
    .replace(/<\/?(iframe|frame|frameset|object|embed|applet)\b[^>]*>/gi, '')
}

const BOOTSTRAP = `
(function () {
  // WebRTC is the one network API not covered by connect-src. There is no
  // legitimate use for it in a teaching artifact.
  try {
    window.RTCPeerConnection = undefined;
    window.webkitRTCPeerConnection = undefined;
  } catch (_) {}
  var last = -1;
  function send() {
    var doc = document.documentElement;
    var body = document.body;
    var height = Math.max(
      doc ? doc.scrollHeight : 0,
      body ? body.scrollHeight : 0
    );
    height = Math.ceil(height);
    if (!isFinite(height) || height <= 0 || height === last) return;
    last = height;
    parent.postMessage({ type: 'artifact-resize', height: height }, '*');
  }
  function install() {
    try {
      if (window.ResizeObserver) {
        new ResizeObserver(send).observe(document.documentElement);
      }
    } catch (_) {}
    send();
    setTimeout(send, 80);
    setTimeout(send, 400);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', install);
  } else {
    install();
  }
  window.addEventListener('load', function () {
    send();
    setTimeout(send, 200);
  });
  document.addEventListener('click', function (event) {
    var node = event.target;
    while (node && node.nodeType === 1) {
      if (node.tagName === 'A' || node.tagName === 'AREA') {
        event.preventDefault();
        return;
      }
      node = node.parentNode;
    }
  }, true);
  document.addEventListener('submit', function (event) {
    event.preventDefault();
  }, true);
})();
`

export function buildArtifactDocument(source: string): string {
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${ARTIFACT_CSP}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  html, body { margin: 0; padding: 0; background: #fff; color: #222; }
  body {
    padding: 10px 12px;
    font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
    font-size: 13px;
    line-height: 1.6;
  }
  *, *::before, *::after { box-sizing: border-box; }
  canvas, svg, img { max-width: 100%; }
  button, input, select, textarea { font: inherit; }
  a { color: #2563eb; }
</style>
<script>${BOOTSTRAP}</script>
</head>
<body>
${sanitizeArtifact(source)}
</body>
</html>`
}
