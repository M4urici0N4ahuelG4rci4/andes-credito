// Convierte los "skeleton" generados por scripts/diagrams/build.py en diagramas Excalidraw
// reales (editables) y los exporta a SVG y PNG con la librería oficial dentro de Chromium.
//   node scripts/render/render_excalidraw.js            # todos
//   node scripts/render/render_excalidraw.js 03-medallion
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const BUILD = path.join(ROOT, 'scripts', 'diagrams', 'build');
const OUT_DOC = path.join(ROOT, 'docs', 'arquitectura');
const OUT_IMG = path.join(OUT_DOC, 'img');
const V = '0.17.6';
const HTML = `<!doctype html><html><head><meta charset="utf-8">
<script>window.EXCALIDRAW_ASSET_PATH = "https://unpkg.com/@excalidraw/excalidraw@${V}/dist/";</script>
<script src="https://unpkg.com/react@18.2.0/umd/react.production.min.js"></script>
<script src="https://unpkg.com/react-dom@18.2.0/umd/react-dom.production.min.js"></script>
<script src="https://unpkg.com/@excalidraw/excalidraw@${V}/dist/excalidraw.production.min.js"></script>
</head><body style="margin:0;background:#fff"><div id="out"></div></body></html>`;

(async () => {
  const only = process.argv.slice(2);
  const files = fs.readdirSync(BUILD).filter(f => f.endsWith('.skeleton.json'))
    .filter(f => !only.length || only.some(o => f.startsWith(o)));
  fs.mkdirSync(OUT_IMG, { recursive: true });
  const browser = await chromium.launch();
  const page = await browser.newPage({ deviceScaleFactor: 1.5, viewport: { width: 1600, height: 1000 } });
  await page.setContent(HTML, { waitUntil: 'networkidle' });
  await page.waitForFunction(() => window.ExcalidrawLib && window.ExcalidrawLib.exportToSvg);
  // precarga las fuentes (Virgil, Helvetica, Cascadia) para medir bien los textos
  await page.evaluate(async () => {
    const base = window.EXCALIDRAW_ASSET_PATH;
    for (const [fam, file] of [['Virgil', 'Virgil.woff2'], ['Cascadia', 'Cascadia.woff2']]) {
      const f = new FontFace(fam, `url(${base}excalidraw-assets/${file})`);
      await f.load(); document.fonts.add(f);
    }
  });
  for (const f of files) {
    const sk = JSON.parse(fs.readFileSync(path.join(BUILD, f), 'utf8'));
    const res = await page.evaluate(async (sk) => {
      const L = window.ExcalidrawLib;
      const elements = L.convertToExcalidrawElements(sk.elements, { regenerateIds: false });
      const appState = { viewBackgroundColor: sk.background, exportBackground: true, exportPadding: 48,
                         exportWithDarkMode: false };
      const svg = await L.exportToSvg({ elements, appState, files: {} });
      const out = document.getElementById('out'); out.innerHTML = ''; out.appendChild(svg);
      return { svg: svg.outerHTML, doc: JSON.parse(L.serializeAsJSON(elements, appState, {}, 'local')) };
    }, sk);
    fs.writeFileSync(path.join(OUT_DOC, `${sk.name}.excalidraw`), JSON.stringify(res.doc, null, 1));
    fs.writeFileSync(path.join(OUT_IMG, `${sk.name}.svg`), res.svg);
    await page.waitForTimeout(300);
    await (await page.$('#out svg')).screenshot({ path: path.join(OUT_IMG, `${sk.name}.png`) });
    console.log('ok', sk.name);
  }
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
