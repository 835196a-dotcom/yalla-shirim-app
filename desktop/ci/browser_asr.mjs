// Windows check: the real app window path – Chrome, local server, local model, transformers.js in the page.
import puppeteer from 'puppeteer-core';
import wavefile from 'wavefile';
import fs from 'node:fs';
const chrome = ['C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(p => fs.existsSync(p));
const B = 'http://127.0.0.1:47821';
const post = (p, b) => fetch(B + p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) }).then(r => r.json());
await post('/api/voice/download', { engine: 'fast' });
for (let i = 0; ; i++) {
  const v = await (await fetch(B + '/api/voice')).json();
  if (v.fast.ready) { console.log('fast model ready', v.fast.total, 'bytes'); break; }
  if (v.fast.error) throw new Error(v.fast.error);
  if (i > 300) throw new Error('download timeout');
  await new Promise(r => setTimeout(r, 2000));
}
const wav = new wavefile.WaveFile(fs.readFileSync(process.argv[2]));
wav.toBitDepth('32f'); wav.toSampleRate(16000);
let s = wav.getSamples(); if (Array.isArray(s)) s = s[0];
const browser = await puppeteer.launch({ executablePath: chrome, headless: true, args: ['--no-sandbox'] });
const page = await browser.newPage();
page.on('console', m => console.log('page:', m.text()));
await page.goto(B + '/');
console.log('crossOriginIsolated:', await page.evaluate(() => self.crossOriginIsolated));
const res = await page.evaluate(async arr => {
  for (let i = 0; i < 50 && !window.__ypTest.status().fast_repo; i++) await new Promise(r => setTimeout(r, 200));
  const pipe = await window.__ypTest.getAsr();
  const out = [];
  for (let i = 0; i < 2; i++) {
    const t = performance.now();
    const o = await pipe(new Float32Array(arr));
    out.push(o.text + ' | seconds: ' + ((performance.now() - t) / 1000).toFixed(2));
  }
  return out;
}, Array.from(s));
console.log('browser transcribe:', res);
await browser.close();
