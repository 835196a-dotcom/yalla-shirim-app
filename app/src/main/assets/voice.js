/* Voice search for yalla-shirim.com, injected by the Android app.
 * window.__ysVoice(alternatives) is called with what the phone heard (best guess first).
 * It asks the site's own search API, picks the best match with fuzzy Hebrew/English
 * matching, then plays it through the site's own search box, so the site's player,
 * queue and history work exactly as if you had tapped the song yourself.
 */
(function () {
  if (window.__ysVoice) return;

  // ---------- text helpers ----------
  const FINALS = { 'ך': 'כ', 'ם': 'מ', 'ן': 'נ', 'ף': 'פ', 'ץ': 'צ' };
  const FILLER = new Set(('תשמיע תשמיעי השמע תנגן תנגני נגן תפעיל תפעילי הפעל תדליק שים תשים לי את שיר השיר ' +
    'שירים השירים של בבקשה אפשר רוצה אני תן בא play the song by please').split(' '));

  function norm(s) {
    return (s || '').normalize('NFKD').replace(/[֑-ׇ̀-ͯ]/g, '')
      .replace(/[ךםןףץ]/g, c => FINALS[c]).toLowerCase()
      .replace(/\.(mp3|m4a|wav|flac|ogg|aac|wma)$/i, '')
      .replace(/\b(official|video|audio|lyrics|clip|hd|mp3)\b/g, ' ')
      .replace(/[_\-–—.,:;!?()\[\]{}"'״׳`~\/\\|+&@#$%^*=<>•]/g, ' ')
      .replace(/\b\d{1,3}\b/g, ' ').replace(/\s+/g, ' ').trim();
  }
  const strip = s => { const w = s.split(' ').filter(x => !FILLER.has(x)); return w.length ? w.join(' ') : s; };

  // consonant skeleton, so "בני פרידמן" can match "Benny Friedman"
  const HEB = { 'ב': 'B', 'ג': 'G', 'ד': 'D', 'ה': '', 'ו': '', 'ז': 'S', 'ח': 'K', 'ט': 'T', 'י': '', 'כ': 'K', 'ל': 'L', 'מ': 'M',
    'נ': 'N', 'ס': 'S', 'ע': '', 'פ': 'B', 'צ': 'S', 'ק': 'K', 'ר': 'R', 'ש': 'S', 'ת': 'T', 'א': '' };
  const LAT = { b: 'B', v: 'B', f: 'B', p: 'B', w: 'B', g: 'G', j: 'G', d: 'D', t: 'T', k: 'K', c: 'K', q: 'K', x: 'KS', l: 'L',
    m: 'M', n: 'N', r: 'R', s: 'S', z: 'S' };
  function skel(s) {
    return s.split(' ').map(w => {
      w = w.replace(/sch|tch|sh|tz|ts|zh/g, 'S').replace(/ch|kh|ck/g, 'K').replace(/ph/g, 'B').replace(/th/g, 'T');
      let o = '';
      for (const c of w) o += HEB[c] !== undefined ? HEB[c] : LAT[c] !== undefined ? LAT[c] : (c >= 'A' && c <= 'Z' ? c : '');
      return o.replace(/(.)\1+/g, '$1');
    }).filter(Boolean).join(' ');
  }

  function lev(a, b) {
    if (a === b) return 0;
    const m = a.length, n = b.length;
    if (!m || !n) return m || n;
    let prev = Array.from({ length: n + 1 }, (_, j) => j);
    for (let i = 1; i <= m; i++) {
      const cur = [i];
      for (let j = 1; j <= n; j++)
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = cur;
    }
    return prev[n];
  }
  const ratio = (a, b) => (!a || !b) ? 0 : 100 * (1 - lev(a, b) / Math.max(a.length, b.length));
  function tokenSet(a, b) {
    const A = new Set(a.split(' ')), B = new Set(b.split(' '));
    const inter = [...A].filter(x => B.has(x)).sort().join(' ');
    const ra = [...A].filter(x => !B.has(x)).sort().join(' ');
    const rb = [...B].filter(x => !A.has(x)).sort().join(' ');
    const s1 = (inter + ' ' + ra).trim(), s2 = (inter + ' ' + rb).trim();
    return Math.max(ratio(s1, s2), inter ? ratio(inter, s1) : 0, inter ? ratio(inter, s2) : 0);
  }
  // how well does what was said match this song?
  function score(said, song) {
    const title = norm(song.name), artist = norm(song.artist_name || ''), full = (title + ' ' + artist).trim();
    let s = Math.max(tokenSet(said, full), ratio(said, title));
    const ks = skel(said);
    if (ks.replace(/ /g, '').length >= 3) s = Math.max(s, 0.92 * Math.max(tokenSet(ks, skel(full)), ratio(ks, skel(title))));
    return s;
  }

  // ---------- UI: small banner ----------
  let banner;
  function show(text, ms) {
    if (!banner) {
      banner = document.createElement('div');
      banner.style.cssText = 'position:fixed;z-index:2147483647;left:50%;top:72px;transform:translateX(-50%);max-width:88vw;' +
        'background:#1B1033;color:#fff;padding:12px 18px;border-radius:16px;font:600 16px system-ui,sans-serif;' +
        'box-shadow:0 8px 24px rgba(0,0,0,.35);direction:rtl;text-align:center;transition:opacity .3s';
      document.documentElement.appendChild(banner);
    }
    banner.textContent = text; banner.style.opacity = '1';
    clearTimeout(banner._t);
    if (ms) banner._t = setTimeout(() => banner.style.opacity = '0', ms);
  }

  const sleep = ms => new Promise(r => setTimeout(r, ms));
  async function waitFor(fn, ms) {
    for (let t = 0; t < ms; t += 100) { const v = fn(); if (v) return v; await sleep(100); }
    return null;
  }

  async function api(q) {
    const r = await fetch('/api/search?q=' + encodeURIComponent(q), { credentials: 'include' });
    if (r.status === 401) throw new Error('login');
    if (!r.ok) return [];
    const d = await r.json();
    return Array.isArray(d) ? d : [];
  }

  // play a song through the site's own search box (same as tapping it there)
  async function playViaSite(query, song) {
    const btn = document.querySelector('button[aria-label="חיפוש"]');
    if (!btn) return false;
    btn.click();
    const input = await waitFor(() => document.querySelector('div[role="dialog"] input[type="search"]'), 3000);
    if (!input) return false;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, query);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    const want = norm(song.name);
    const target = await waitFor(() => {
      const rows = [...document.querySelectorAll('div[role="dialog"] button[id^="sr-"]')];
      if (!rows.length) return null;
      return rows.find(b => {
        const t = b.querySelector('span.block, span');
        return t && norm(b.innerText.split('\n')[0]) === want;
      }) || null;
    }, 6000);
    if (!target) {
      document.querySelector('div[role="dialog"] .absolute.inset-0')?.click();  // close the search box
      return false;
    }
    target.click();
    return true;
  }

  let busy = false;
  window.__ysVoice = async function (alts) {
    if (busy) return;
    busy = true;
    try {
      alts = (alts || []).map(a => (a || '').trim()).filter(Boolean);
      if (!alts.length) { show('לא שמעתי – נסה שוב', 2500); return; }
      show('🎤 "' + alts[0] + '" – מחפש…');

      let best = null;
      for (const raw of alts.slice(0, 3)) {
        const said = strip(norm(raw));
        if (!said) continue;
        const words = said.split(' ');
        const queries = [said];
        if (words.length > 2) queries.push(words.slice(0, 2).join(' '), words.slice(-2).join(' '));
        if (words.length > 1) queries.push(words[words.length - 1], words[0]);
        for (const q of queries) {
          const res = await api(q);
          for (const r of res) {
            if (r.kind !== 'song') continue;
            const s = score(said, r);
            if (!best || s > best.s) best = { s, song: r, q };
          }
          if (best && best.s >= 90) break;
        }
        if (best && best.s >= 90) break;
      }

      if (!best || best.s < 45) { show('לא מצאתי שיר כזה – נסה לומר את השם אחרת', 3500); return; }
      const label = best.song.name.replace(/\.[^/.]+$/, '') + (best.song.artist_name ? ' – ' + best.song.artist_name : '');
      show('▶ ' + label, 3500);
      const ok = await playViaSite(best.q, best.song);
      if (!ok) show('מצאתי: ' + label + ' – אבל לא הצלחתי להפעיל אותו', 4000);
    } catch (e) {
      if (e && e.message === 'login') show('צריך להתחבר לאתר קודם (אפשר עם קוד למייל)', 4500);
      else show('משהו השתבש בחיפוש – נסה שוב', 3000);
    } finally {
      busy = false;
    }
  };
})();
