// Captura páginas (HTML locales o URLs) a PNG.
//   node scripts/render/screenshot.js docs/capturas/html/*.html
//   node scripts/render/screenshot.js http://localhost:8000/docs=docs/capturas/api-swagger.png
const { chromium } = require('playwright');
const path = require('path');

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2 });
  for (const arg of process.argv.slice(2)) {
    let [src, out] = arg.split('=');
    if (!out) out = path.join(path.dirname(src), '..', path.basename(src).replace(/\.html$/, '.png'));
    const url = src.startsWith('http') ? src : 'file://' + path.resolve(src);
    await page.goto(url, { waitUntil: 'networkidle' });
    await page.waitForTimeout(600);
    const win = await page.$('.win');
    if (win) await win.screenshot({ path: out });
    else await page.screenshot({ path: out, fullPage: true });
    console.log('ok', out);
  }
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
