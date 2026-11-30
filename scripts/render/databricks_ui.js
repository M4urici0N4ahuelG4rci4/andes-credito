// Capturas de la INTERFAZ WEB de Azure Databricks con Playwright, logueado con el usuario temporal de Entra ID.
//   DBX_HOST=https://adb-....azuredatabricks.net CAP_USER=... CAP_PASS=... \
//   node scripts/render/databricks_ui.js targets.json docs/capturas/azure
// targets.json: [{ "name": "30-jobs", "path": "/jobs", "wait": 8000, "genie": "¿Cuál es la mora?" }, ...]
// La clave llega por variable de entorno (enmascarada en GitHub Actions) y nunca se escribe en disco.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const host = process.env.DBX_HOST.replace(/\/$/, '');
const [targetsFile, outDir] = process.argv.slice(2);
const targets = JSON.parse(fs.readFileSync(targetsFile, 'utf8'));
fs.mkdirSync(outDir, { recursive: true });

async function clickIf(page, selector, timeout = 4000) {
  try { await page.locator(selector).first().click({ timeout }); return true; } catch { return false; }
}


// ---- Verificación en dos pasos (TOTP, RFC 6238) ------------------------------------------------------------
// El tenant tiene los "valores predeterminados de seguridad": Microsoft obliga a registrar un segundo factor.
// Se registra una app de autenticación genérica (TOTP) y el robot calcula los códigos. La clave secreta se
// guarda en Key Vault (capturas-totp) por capturas.py, nunca en el repo.
const crypto = require('crypto');
let totpSecret = (process.env.CAP_TOTP || '').replace(/\s/g, '');
function totp(secretB32) {
  const alpha = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  let bits = '';
  for (const c of secretB32.toUpperCase().replace(/=+$/, '')) bits += alpha.indexOf(c).toString(2).padStart(5, '0');
  const key = Buffer.from(bits.match(/.{8}/g).map(b => parseInt(b, 2)));
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 1000 / 30)));
  const h = crypto.createHmac('sha1', key).update(msg).digest();
  const o = h[h.length - 1] & 0xf;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1000000).padStart(6, '0');
}
async function codigoFresco(page) {
  const resto = 30 - (Math.floor(Date.now() / 1000) % 30);
  if (resto < 6) await page.waitForTimeout(resto * 1000 + 500);   // evitar el borde de la ventana de 30 s
  return totp(totpSecret);
}
function guardarSecreto() {
  if (process.env.TOTP_OUT) fs.writeFileSync(process.env.TOTP_OUT, totpSecret, { mode: 0o600 });
  // Guardarla en Key Vault YA (si la corrida se corta después, el usuario quedaría con una app registrada y sin clave)
  if (process.env.KEY_VAULT) {
    try {
      require('child_process').execFileSync('az', ['keyvault', 'secret', 'set', '--vault-name', process.env.KEY_VAULT,
        '-n', 'capturas-totp', '--value', totpSecret, '-o', 'none'], { stdio: 'ignore' });
      console.log('login: clave TOTP guardada en Key Vault');
    } catch (e) { console.log('login: no se pudo guardar la clave TOTP en Key Vault'); }
  }
}
async function clickRol(page, re, timeout = 1500) {
  for (const role of ['button', 'link']) {
    try { await page.getByRole(role, { name: re }).first().click({ timeout }); return true; } catch {}
  }
  try { await page.getByText(re).first().click({ timeout: 800 }); return true; } catch {}
  return false;
}
async function clicables(page) {
  return (await page.locator('a:visible, button:visible, [role=button]:visible, [role=link]:visible, input[type=submit]:visible')
    .evaluateAll(els => els.map(e => (e.innerText || e.value || e.getAttribute('aria-label') || '').trim()).filter(Boolean)))
    .slice(0, 15).join(' | ');
}
let ultimoTitulo = '';

async function enLogin(page) {
  // ¿Estamos en una pantalla de login? Por URL y por elementos VISIBLES (no por el texto del HTML: el portal de
  // Azure menciona login.microsoftonline en su propio código y parecía que nunca terminaba el login).
  if (page.url().includes('login.microsoftonline') || page.url().includes('login.live.com')) return true;
  const visibles = await page.locator('input[name=loginfmt]:visible, input[name=passwd]:visible, input[type=password]:visible, ' +
    'button:has-text("Microsoft Entra ID"):visible, a:has-text("Microsoft Entra ID"):visible').count().catch(() => 0);
  return visibles > 0;
}

let portalListo = false;   // el portal de Azure se loguea una sola vez por sesión

async function login(page, startUrl = host + '/', destino = host) {
  await page.goto(startUrl, { waitUntil: 'domcontentloaded', timeout: 120000 });
  for (let i = 0; i < 80; i++) {                      // máquina de estados del login
    await page.waitForTimeout(2500);
    // "Elegir una cuenta" (segundo login en la misma sesión, p. ej. el portal de Azure)
    if (await clickIf(page, `[data-test-id="${process.env.CAP_USER}"], div[role=button]:has-text("${process.env.CAP_USER}"), div[role=listitem]:has-text("${process.env.CAP_USER}")`, 1000)) {
      console.log('login: elijo la cuenta ya iniciada'); continue;
    }
    if (await clickIf(page, 'button:has-text("Microsoft Entra ID"), a:has-text("Microsoft Entra ID")', 1500)) {
      continue;                                       // pantalla de login de Databricks
    }
    // Primero la contraseña: en la pantalla nueva de Microsoft el campo del mail sigue en el DOM.
    const REAL = ':not([aria-hidden=true]):not(.moveOffScreen):not([tabindex="-1"]):visible';
    const pass = page.locator('input[type=password]' + REAL);
    if (await pass.count()) {
      if (!process.env.CAP_PASS) throw new Error('CAP_PASS vacío: el usuario de capturas no tiene clave en este paso');
      console.log('login: pantalla de contraseña');
      try {
        await pass.first().click({ timeout: 5000 });
        await pass.first().fill('');
        await pass.first().pressSequentially(process.env.CAP_PASS, { delay: 30 });
        await page.keyboard.press('Enter');
      } catch (e) { console.log('login: no se pudo escribir la contraseña:', String(e).slice(0, 120)); }
      await page.waitForTimeout(4000);
      continue;
    }
    const mail = page.locator('input[name=loginfmt]' + REAL + ', input[type=email]' + REAL);
    if (await mail.count() && !(await mail.first().inputValue().catch(() => ''))) {
      console.log('login: pantalla de usuario');
      try {
        await mail.first().fill(process.env.CAP_USER, { timeout: 5000 });
        await page.keyboard.press('Enter');
      } catch (e) { console.log('login: no se pudo escribir el usuario:', String(e).slice(0, 120)); }
      continue;
    }
    // Log de cada pantalla nueva (sirve para diagnosticar si Microsoft cambia el flujo)
    const titulo = (await page.locator('h1, h2, [role=heading], #idDiv_SAOTCC_Title').first().innerText({ timeout: 500 }).catch(() => '')).trim();
    if (titulo && titulo !== ultimoTitulo) { ultimoTitulo = titulo; console.log('login: pantalla →', titulo.slice(0, 80), '· opciones:', await clicables(page).catch(() => '')); }
    const texto = await page.locator('body').innerText({ timeout: 2000 }).catch(() => '');
    // (a) Inicio de sesión con el código de la app ya registrada
    const otc = page.locator('input[name=otc]' + REAL + ', #idTxtBx_SAOTCC_OTC' + REAL);
    if (await otc.count()) {
      if (!totpSecret) throw new Error('Microsoft pide el código de la app y no hay clave TOTP guardada (capturas-totp)');
      console.log('login: código de verificación');
      await otc.first().fill(await codigoFresco(page));
      await page.keyboard.press('Enter');
      await page.waitForTimeout(4000);
      continue;
    }
    // (b) Registro del segundo factor
    if (/Instalar Microsoft Authenticator|Start by getting the app|Empiece por obtener|Introduzca lo siguiente en Microsoft Authenticator/i.test(texto)
        && await clickRol(page, /otra aplicaci[oó]n|different authenticator|otro m[eé]todo|different method|aplicaci[oó]n de autenticaci[oó]n diferente/i)) {
      console.log('login: elijo otra app de autenticación (TOTP)'); continue;
    }
    if (/Elegir un m[eé]todo|Choose a method|Elija un m[eé]todo/i.test(texto)
        && await clickRol(page, /^(Aplicaci[oó]n de autenticaci[oó]n|Authenticator app)/i)) { continue; }
    if (await clickRol(page, /No puede escanear|Can.t scan/i)) {   // en cada registro hay una clave nueva
      await page.waitForTimeout(1500);
      const t2 = await page.locator('body').innerText().catch(() => '');
      const m = t2.match(/(?:Clave secreta|Secret key)\s*:?\s*([A-Za-z2-7 ]{16,})/i);
      if (m) { totpSecret = m[1].replace(/\s/g, ''); guardarSecreto(); console.log('login: app de autenticación registrada (clave guardada)'); }
      else console.log('login: no encontré la clave secreta en la pantalla');
      continue;
    }
    if (totpSecret && /c[oó]digo de 6 d[ií]gitos|6-digit code|Escriba el c[oó]digo|Enter code/i.test(texto)) {
      const box = page.locator('input[type=text]' + REAL + ', input[type=tel]' + REAL + ', input[type=number]' + REAL);
      if (await box.count() && !(await box.first().inputValue().catch(() => 'x'))) {
        console.log('login: verificando la app de autenticación');
        await box.first().fill(await codigoFresco(page));
        await clickRol(page, /^(Siguiente|Next|Comprobar|Verify)$/i) || await page.keyboard.press('Enter');
        await page.waitForTimeout(4000);
        continue;
      }
    }
    if (totpSecret && /Enter the following into|Introduzca lo siguiente en|Clave secreta|Secret key/i.test(texto)
        && await clickRol(page, /^(Siguiente|Next)$/i)) { console.log('login: clave copiada, sigo'); continue; }
    if (/garantizar la seguridad|secure your account|Más información necesaria|More information required/i.test(texto)
        && await clickRol(page, /^(Siguiente|Next)$/i)) { continue; }
    if (/Aplicación de autenticación|Authenticator app|Configurar la cuenta|Set up your account|Escanear el código QR|Digitalización del código QR|Scan the QR code/i.test(texto)
        && await clickRol(page, /^(Siguiente|Next)$/i)) { continue; }
    if (/Correcto|Success|correctamente|successfully|agregada|added/i.test(texto) && await clickRol(page, /^(Listo|Hecho|Done)$/i)) { continue; }
    const err = await page.locator('#passwordError, #usernameError, [role=alert]').first().textContent({ timeout: 300 }).catch(() => '');
    if (err) console.log('login: aviso de Microsoft:', err.trim().slice(0, 200));
    // Campaña "registrá Microsoft Authenticator" (se puede posponer): Omitir / Ahora no
    if (page.url().includes('RegistrationCampaign') || /Omitir por ahora|Ahora no|Not now|Skip for now/i.test(texto)) {
      if (await clickRol(page, /^(Omitir( por ahora)?|Ahora no|Not now|Skip for now|Más tarde|Ask later)$/i, 1500)) {
        console.log('login: campaña de Authenticator pospuesta'); continue;
      }
    }
    if (await clickIf(page, '#btnAskLater, a:has-text("Skip setup"), a:has-text("Ask later"), button:has-text("Ask later"), a:has-text("Skip for now")', 1000)) {
      continue;                                       // "Más información requerida" (MFA posponible)
    }
    if (await page.locator('#KmsiCheckboxField, #idBtn_Back').count()) {
      await clickIf(page, '#idBtn_Back, input[value=No]');   // "¿Mantener la sesión iniciada?"
      continue;
    }
    if (await clickIf(page, 'input[value=Accept], button:has-text("Accept")', 800)) {
      continue;                                       // consentimiento de la app
    }
    if (page.url().startsWith(destino) && !(await enLogin(page))) {
      await page.waitForTimeout(4000);
      if (!(await enLogin(page))) return;            // adentro del workspace
    }
  }
  throw new Error('No se pudo completar el login; última URL: ' + page.url());
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2, locale: 'es-AR' });
  const page = await ctx.newPage();
  try {
    await login(page);
  } catch (e) {
    if (totpSecret) {   // nunca dejar la clave TOTP visible en la captura de diagnóstico
      await page.evaluate(sec => {
        const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        for (let n; (n = w.nextNode());) if (n.nodeValue.replace(/\s/g, '').toLowerCase().includes(sec.toLowerCase())) n.nodeValue = '••••••••';
      }, totpSecret).catch(() => {});
    }
    await page.screenshot({ path: path.join(outDir, 'zz-login-debug.png') }).catch(() => {});
    console.log('LOGIN FALLÓ (ver zz-login-debug.png):', String(e).slice(0, 300));
    await browser.close();
    process.exit(1);
  }
  console.log('login ok');
  let ok = 0;
  for (const t of targets) {
    try {
      if (t.url) {                                     // portal de Azure (otra app, mismo usuario de Entra)
        await page.goto(t.url, { waitUntil: 'domcontentloaded', timeout: 120000 });
        await page.waitForTimeout(6000);
        if (!portalListo && await enLogin(page)) await login(page, t.url, 'https://portal.azure.com');
        portalListo = true;
        for (let k = 0; k < 3; k++) {                  // tour de bienvenida / avisos del portal
          await page.keyboard.press('Escape').catch(() => {});
          await clickRol(page, /^(Maybe later|Quizás más tarde|Más tarde|Cancel|Cancelar|Close|Cerrar|Omitir|Skip)$/i, 800);
        }
      } else {
        await page.goto(host + t.path, { waitUntil: 'domcontentloaded', timeout: 120000 });
      }
      await page.waitForLoadState('networkidle', { timeout: 60000 }).catch(() => {});
      await page.waitForTimeout(t.wait || 8000);
      await clickIf(page, 'button:has-text("Got it"), button:has-text("Entendido"), button[aria-label=Close]', 1000);
      if (t.genie) {
        const box = page.locator('textarea').first();
        await box.click({ timeout: 30000 });
        await box.fill(t.genie);
        await page.waitForTimeout(800);
        // El botón de enviar (flecha) es la forma confiable; Enter a veces solo agrega una línea
        const enviado = await clickIf(page, 'button[aria-label*="Send" i], button[aria-label*="Enviar" i], button[data-testid*="send" i], button[type=submit]', 3000)
          || await clickRol(page, /^(Send|Enviar|Submit)$/i, 2000);
        if (!enviado) { await box.press('Enter'); }
        console.log('genie: pregunta enviada →', t.genie, enviado ? '(botón)' : '(Enter)');
        await page.waitForTimeout(t.genieWait || 90000);
        await clickIf(page, 'button:has-text("Show code"), button:has-text("Mostrar código")', 2000);
        await page.waitForTimeout(2000);
      }
      if (await enLogin(page)) throw new Error('la página pide login (sesión no válida)');
      const out = path.join(outDir, t.name + '.png');
      await page.screenshot({ path: out, fullPage: false });
      console.log('ok', out);
      ok++;
    } catch (e) {
      console.log('FALLÓ', t.name, String(e).slice(0, 200));
    }
  }
  await browser.close();
  if (!ok) process.exit(1);
})().catch(e => { console.error(String(e).slice(0, 500)); process.exit(1); });
