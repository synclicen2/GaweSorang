/**
 * GaweSorang — Admin Worker (Cloudflare Workers)
 * =====================================================
 * Panel kendali admin pabrik konten:
 *   /        halaman login (session cookie HMAC-signed)
 *   /console konsol admin: status pabrik, jalankan siklus, run terbaru
 *   /api/login /api/logout /api/status /api/runs /api/run
 *   /healthz cek hidup publik (untuk verifikasi deploy)
 *
 * Secret yang dibutuhkan (wrangler secret put ...):
 *   ADMIN_PASSWORD_SHA256  sha256hex(SALT + password)
 *   ADMIN_PASSWORD_SALT    salt hex bebas
 *   SESSION_SECRET         kunci acak hex (mis. 64 karakter)
 *   GITHUB_TOKEN           PAT dengan scope Actions:write (untuk /api/run)
 *
 * Tanpa dependensi eksternal; ikon & gaya inline (aman untuk CSP ketat).
 */

// ====================== util ======================
const enc = new TextEncoder();

function b64url(bytes) {
  let s = btoa(String.fromCharCode(...new Uint8Array(bytes)));
  return s.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
function b64urlDecode(str) {
  str = str.replace(/-/g, "+").replace(/_/g, "/");
  while (str.length % 4) str += "=";
  const raw = atob(str);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}
function hexOf(buf) {
  return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
}
async function sha256Hex(str) {
  return hexOf(await crypto.subtle.digest("SHA-256", enc.encode(str)));
}
async function hmacB64url(secretStr, dataStr) {
  const key = await crypto.subtle.importKey(
    "raw", enc.encode(secretStr), { name: "HMAC", hash: "SHA-256" },
    false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(dataStr));
  return b64url(sig);
}
function timingSafeEqual(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}
function parseCookies(request) {
  const out = {};
  const h = request.headers.get("Cookie") || "";
  for (const part of h.split(";")) {
    const i = part.indexOf("=");
    if (i < 0) continue;
    const k = part.slice(0, i).trim();
    const v = part.slice(i + 1).trim();
    if (k) out[k] = v;
  }
  return out;
}
function json(obj, status = 200, extra = {}) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...extra },
  });
}
function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

// ====================== konstanta ======================
const PAGES_BASE = "https://synclicen2.github.io/GaweSorang";
const GH_API = "https://api.github.com";
const GH_REPO = "synclicen2/GaweSorang";
const SESSION_COOKIE = "gs_sess";
const SESSION_TTL_S = 8 * 3600;
const SESSION_MAX_AGE = `Max-Age=${SESSION_TTL_S}; Path=/; HttpOnly; Secure; SameSite=Strict`;
const THEME = {
  ph: "#2a1b4d", phDeep: "#1a1033", night: "#0d1b4c",
  nightInk: "#0a1130", gold: "#d4af37", goldSoft: "#e8d9a8",
  cream: "#f5e7c8", glow: "#8a5cf6", dim: "#9aa3c7",
};

// ====================== rate limit login ======================
const RL_WINDOW = 15 * 60 * 1000, RL_MAX = 5, RL_LOCK = 15 * 60 * 1000;
const attempts = new Map(); // ip -> {count, start, lock}

function rlState(ip) {
  const now = Date.now();
  let st = attempts.get(ip);
  if (!st) { st = { count: 0, start: now, lock: 0 }; attempts.set(ip, st); }
  if (now - st.start > RL_WINDOW) { st.count = 0; st.start = now; }
  return st;
}
function isLocked(ip) {
  const st = attempts.get(ip);
  return !!st && st.lock > Date.now();
}
function recordFail(ip) {
  const st = rlState(ip);
  st.count += 1;
  if (st.count >= RL_MAX) st.lock = Date.now() + RL_LOCK;
}
function clearFails(ip) { attempts.delete(ip); }

// ====================== sesi ======================
async function makeSession(env) {
  const payload = JSON.stringify({ exp: Date.now() + SESSION_TTL_S * 1000 });
  const p = b64url(enc.encode(payload));
  const sig = await hmacB64url(env.SESSION_SECRET || "", p);
  return `${p}.${sig}`;
}
async function checkSession(request, env) {
  const raw = parseCookies(request)[SESSION_COOKIE];
  if (!raw || !env.SESSION_SECRET) return false;
  const dot = raw.lastIndexOf(".");
  if (dot < 1) return false;
  const p = raw.slice(0, dot), sig = raw.slice(dot + 1);
  const want = await hmacB64url(env.SESSION_SECRET, p);
  if (!timingSafeEqual(sig, want)) return false;
  try {
    const data = JSON.parse(new TextDecoder().decode(b64urlDecode(p)));
    return typeof data.exp === "number" && data.exp > Date.now();
  } catch { return false; }
}
function clearCookieHeader() {
  return `${SESSION_COOKIE}=; Max-Age=0; Path=/; HttpOnly; Secure; SameSite=Strict`;
}

// ====================== handler API ======================
async function apiLogin(request, env) {
  const ip = request.headers.get("CF-Connecting-IP") || "lokal";
  if (isLocked(ip)) {
    return json({ ok: false, error: "Terlalu banyak percobaan. Coba lagi 15 menit." }, 429);
  }
  if (!env.ADMIN_PASSWORD_SHA256 || !env.ADMIN_PASSWORD_SALT) {
    return json({ ok: false, error: "Worker belum dikonfigurasi (secret ADMIN_PASSWORD_SHA256 / ADMIN_PASSWORD_SALT belum diset)." }, 500);
  }
  let body;
  try { body = await request.json(); }
  catch { return json({ ok: false, error: "Body harus JSON." }, 400); }
  const password = String(body.password || "");
  if (!password) return json({ ok: false, error: "Password kosong." }, 400);

  const hash = await sha256Hex(env.ADMIN_PASSWORD_SALT + password);
  const ok = timingSafeEqual(hash, env.ADMIN_PASSWORD_SHA256.trim().toLowerCase());
  if (!ok) {
    recordFail(ip);
    await sleep(400); // rem brute force
    return json({ ok: false, error: "Password salah." }, 401);
  }
  clearFails(ip);
  const token = await makeSession(env);
  return json({ ok: true }, 200, { "Set-Cookie": `${SESSION_COOKIE}=${token}; ${SESSION_MAX_AGE}` });
}

async function apiLogout() {
  return json({ ok: true }, 200, { "Set-Cookie": clearCookieHeader() });
}

async function apiStatus(env) {
  try {
    const r = await fetch(`${PAGES_BASE}/snapshot.json`, {
      headers: { "Accept": "application/json" }, cache: "no-store",
    });
    if (!r.ok) return json({ ok: false, error: `Dashboard menjawab ${r.status}` });
    const s = await r.json();
    return json({
      ok: true,
      mode: s.policy_mode || "-",
      totals: s.totals || {},
      by_line: s.by_line || {},
      recap: s.latest_recap || null,
      generated_at: s.generated_at || null,
    });
  } catch (e) {
    return json({ ok: false, error: "Tidak dapat menghubungi dashboard (GitHub Pages)." });
  }
}

function ghHeaders(env, extra = {}) {
  const h = { "Accept": "application/vnd.github+json", "User-Agent": "gawesorang-admin", ...extra };
  if (env.GITHUB_TOKEN) h["Authorization"] = `Bearer ${env.GITHUB_TOKEN}`;
  return h;
}

async function apiRuns(env) {
  try {
    const r = await fetch(`${GH_API}/repos/${GH_REPO}/actions/runs?per_page=6`,
      { headers: ghHeaders(env), cache: "no-store" });
    if (!r.ok) return json({ ok: false, error: `GitHub menjawab ${r.status}` });
    const d = await r.json();
    const runs = (d.workflow_runs || []).map(x => ({
      id: x.id, name: x.name, status: x.status, conclusion: x.conclusion,
      created_at: x.created_at, html_url: x.html_url,
    }));
    return json({ ok: true, runs });
  } catch (e) {
    return json({ ok: false, error: "Tidak dapat menghubungi GitHub API." });
  }
}

async function apiRun(request, env) {
  if (request.headers.get("X-Requested-With") !== "XMLHttpRequest") {
    return json({ ok: false, error: "CSRF guard." }, 403);
  }
  if (!env.GITHUB_TOKEN) {
    return json({ ok: false, error: "Secret GITHUB_TOKEN belum diset — tidak bisa memicu siklus." }, 500);
  }
  const r = await fetch(`${GH_API}/repos/${GH_REPO}/actions/workflows/autopilot.yml/dispatches`,
    {
      method: "POST",
      headers: ghHeaders(env, { "Content-Type": "application/json" }),
      body: JSON.stringify({ ref: "main" }),
    });
  if (!r.ok) {
    let detail = "";
    try { detail = (await r.text()).slice(0, 200); } catch {}
    return json({ ok: false, error: `Dispatch gagal (${r.status}). ${detail}` }, 502);
  }
  return json({ ok: true, dispatched: true, note: "Siklus dipicu — pantau run terbaru." });
}

// ====================== HTML ======================
function secHeaders(extra = {}) {
  return {
    "Content-Type": "text/html; charset=utf-8",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy":
      "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; " +
      "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'",
    ...extra,
  };
}

const SHARED_CSS = `
:root{--ph:${THEME.ph};--phd:${THEME.phDeep};--night:${THEME.night};--ink:${THEME.nightInk};
--gold:${THEME.gold};--goldsoft:${THEME.goldSoft};--cream:${THEME.cream};--glow:${THEME.glow};--dim:${THEME.dim};--ok:#3ddc97;--bad:#ff6b8a}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Segoe UI',system-ui,-apple-system,'Noto Sans',sans-serif;color:var(--cream);
min-height:100vh;line-height:1.6;
background:radial-gradient(1100px 600px at 85% -10%,rgba(138,92,246,.28),transparent 60%),
radial-gradient(900px 500px at -10% 110%,rgba(13,27,76,.9),transparent 55%),
linear-gradient(160deg,var(--phd) 0%,var(--ink) 55%,#071026 100%)}
a{color:var(--gold);text-decoration:none}a:hover{text-decoration:underline}
.card{background:rgba(255,255,255,.05);border:1px solid rgba(212,175,55,.25);border-radius:16px;padding:18px 20px}
.btn{display:inline-flex;align-items:center;gap:8px;font-size:.9rem;border-radius:999px;padding:9px 18px;
border:1px solid rgba(212,175,55,.5);color:var(--gold);background:rgba(212,175,55,.1);cursor:pointer;transition:.2s;font-weight:600}
.btn:hover{background:rgba(212,175,55,.25);color:#fff}
.btn:disabled{opacity:.45;cursor:not-allowed}
.btn.ghost{border-color:rgba(255,255,255,.18);color:var(--cream);background:rgba(255,255,255,.05}
`;

function renderLogin(needsSetup) {
  const banner = needsSetup
    ? `<div class="setup">Worker belum dikonfigurasi — set secret <code>ADMIN_PASSWORD_SHA256</code>, <code>ADMIN_PASSWORD_SALT</code>, dan <code>SESSION_SECRET</code> (lihat <code>cloudflare/README-deploy.md</code>).</div>`
    : "";
  return `<!DOCTYPE html>
<html lang="id"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Masuk Admin — GaweSorang</title>
<style>${SHARED_CSS}
.wrap{min-height:100vh;display:grid;place-items:center;padding:24px}
.box{width:min(400px,92vw)}
.logo{display:flex;align-items:center;gap:14px;margin-bottom:22px}
.mark{width:52px;height:52px;border-radius:16px;background:linear-gradient(135deg,var(--glow),var(--night) 70%);
border:1px solid rgba(212,175,55,.3);display:grid;place-items:center;box-shadow:0 0 24px rgba(138,92,246,.35);font-weight:800;color:var(--gold)}
h1{font-size:1.5rem;letter-spacing:.12em;background:linear-gradient(90deg,var(--gold),var(--goldsoft) 45%,var(--glow));
-webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:var(--dim);font-size:.85rem}
form{display:grid;gap:12px;margin-top:14px}
label{font-size:.78rem;letter-spacing:.08em;color:var(--gold);text-transform:uppercase}
input{width:100%;padding:12px 14px;border-radius:12px;font-size:1rem;color:var(--cream);
border:1px solid rgba(255,255,255,.18);background:rgba(10,17,48,.7);outline:none}
input:focus{border-color:var(--gold)}
.err{min-height:1.4em;font-size:.85rem;color:var(--bad)}
.setup{margin-bottom:14px;padding:10px 14px;border-left:3px solid var(--gold);background:rgba(212,175,55,.08);
border-radius:0 10px 10px 0;font-size:.82rem;color:var(--goldsoft)}
code{color:var(--gold)}
.foot{margin-top:18px;color:var(--dim);font-size:.75rem;text-align:center}
</style></head><body>
<div class="wrap"><div class="box">
  <div class="logo"><div class="mark">GS</div>
    <div><h1>GaweSorang</h1><div class="sub">Panel Admin · Pabrik Konten Otonom</div></div>
  </div>
  ${banner}
  <div class="card">
    <form id="f" onsubmit="return go(event)">
      <div><label for="pw">Password Admin</label>
        <input id="pw" type="password" autocomplete="current-password" autofocus placeholder="••••••••"></div>
      <div class="err" id="err"></div>
      <button class="btn" id="btn" type="submit" style="justify-content:center">Masuk</button>
    </form>
  </div>
  <div class="foot">Sesi 8 jam · cookie HttpOnly SameSite=Strict · rate-limit 5×/15mnt</div>
</div></div>
<script>
"use strict";
const errEl = document.getElementById("err");
async function go(ev){
  ev.preventDefault();
  errEl.textContent = "";
  const btn = document.getElementById("btn");
  btn.disabled = true; btn.textContent = "Memeriksa…";
  try{
    const r = await fetch("/api/login", {
      method: "POST",
      headers: {"Content-Type":"application/json","X-Requested-With":"XMLHttpRequest"},
      body: JSON.stringify({password: document.getElementById("pw").value})
    });
    const d = await r.json().catch(()=>({}));
    if (r.ok && d.ok){ location.href = "/console"; return false; }
    errEl.textContent = d.error || ("Gagal (" + r.status + ")");
  }catch(e){ errEl.textContent = "Kesalahan jaringan."; }
  btn.disabled = false; btn.textContent = "Masuk";
  return false;
}
</script></body></html>`;
}

function renderConsole() {
  return `<!DOCTYPE html>
<html lang="id"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Konsol Admin — GaweSorang</title>
<style>${SHARED_CSS}
.wrap{max-width:1080px;margin:0 auto;padding:clamp(14px,3vw,32px)}
header{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:10px 0 18px}
.mark{width:48px;height:48px;border-radius:14px;background:linear-gradient(135deg,var(--glow),var(--night) 70%);
border:1px solid rgba(212,175,55,.3);display:grid;place-items:center;font-weight:800;color:var(--gold);box-shadow:0 0 24px rgba(138,92,246,.35)}
h1{font-size:clamp(1.2rem,4vw,1.7rem);letter-spacing:.1em;background:linear-gradient(90deg,var(--gold),var(--goldsoft) 45%,var(--glow));
-webkit-background-clip:text;background-clip:text;color:transparent}
.sub{color:var(--dim);font-size:.82rem;width:100%}
.spacer{margin-left:auto;display:flex;gap:8px;flex-wrap:wrap}
h2{color:var(--goldsoft);font-size:1.05rem;margin:22px 0 12px;letter-spacing:.05em;display:flex;align-items:center;gap:10px}
h2::before{content:"";width:8px;height:22px;border-radius:4px;background:linear-gradient(180deg,var(--gold),var(--glow))}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(170px,1fr))}
.num{font-size:clamp(1.7rem,6vw,2.4rem);font-weight:800;color:var(--gold);line-height:1.1}
.lab{font-size:.75rem;color:var(--dim);letter-spacing:.08em;text-transform:uppercase}
.note{font-size:.8rem;color:var(--dim);margin-top:4px;min-height:1em}
.tblwrap{overflow-x:auto;border:1px solid rgba(212,175,55,.25);border-radius:14px;background:rgba(10,17,48,.5)}
table{width:100%;border-collapse:collapse;font-size:.86rem;min-width:520px}
th,td{padding:10px 14px;text-align:left;border-bottom:1px solid rgba(255,255,255,.06)}
th{color:var(--gold);font-size:.72rem;letter-spacing:.1em;text-transform:uppercase;background:rgba(212,175,55,.07)}
tr:last-child td{border-bottom:none}
.pill{font-size:.74rem;padding:2px 10px;border-radius:999px}
.pill.ok{background:rgba(61,220,151,.15);color:var(--ok)}
.pill.bad{background:rgba(255,107,138,.15);color:var(--bad)}
.pill.dim{background:rgba(154,163,199,.15);color:var(--dim)}
.ins{border-left:3px solid var(--gold);padding:10px 14px;margin-bottom:10px;background:rgba(212,175,55,.06);border-radius:0 10px 10px 0;font-size:.9rem}
.prop{border-left:3px solid var(--glow);padding:10px 14px;margin-bottom:10px;background:rgba(138,92,246,.1);border-radius:0 10px 10px 0;font-size:.9rem}
footer{margin-top:34px;padding:16px 0 6px;border-top:1px solid rgba(212,175,55,.25);color:var(--dim);font-size:.78rem;display:flex;gap:10px;flex-wrap:wrap;justify-content:space-between}
@media(max-width:640px){.spacer{margin-left:0;width:100%}}
</style></head><body>
<div class="wrap">
<header>
  <div class="mark">GS</div>
  <div><h1>Konsol Admin</h1></div>
  <div class="spacer">
    <a class="btn" href="${PAGES_BASE}/" target="_blank" rel="noopener">Dashboard</a>
    <button class="btn ghost" id="out">Keluar</button>
  </div>
  <div class="sub">GaweSorang · pabrik konten otonom · mode <b id="mode">…</b></div>
</header>

<section>
  <div class="grid" id="cards">
    <div class="card"><div class="num" id="nTotal">…</div><div class="lab">Tiket Total</div><div class="note" id="nLines">…</div></div>
    <div class="card"><div class="num" id="nPub">…</div><div class="lab">Terpublikasi</div><div class="note">di galeri Pages</div></div>
    <div class="card"><div class="num" id="nFail">…</div><div class="lab">Gagal</div><div class="note">dari snapshot</div></div>
    <div class="card"><div class="num" id="nRecap">…</div><div class="lab">Rekap Terakhir</div><div class="note" id="nRecapAt">…</div></div>
  </div>
</section>

<section>
  <h2>Aksi</h2>
  <div class="card" style="display:flex;gap:12px;flex-wrap:wrap;align-items:center">
    <button class="btn" id="run">▶ Jalankan Siklus Sekarang</button>
    <button class="btn ghost" id="refresh">⟳ Muat Ulang</button>
    <span class="note" id="actionNote" style="flex:1 1 240px"></span>
  </div>
</section>

<section>
  <h2>Run Terbaru (GitHub Actions)</h2>
  <div class="tblwrap"><table>
    <thead><tr><th>Run</th><th>Status</th><th>Hasil</th><th>Waktu</th><th></th></tr></thead>
    <tbody id="runsBody"><tr><td colspan="5" style="color:var(--dim)">memuat…</td></tr></tbody>
  </table></div>
</section>

<section>
  <h2>Rekap Evaluasi Terakhir</h2>
  <div class="card">
    <div id="insights" style="margin-bottom:8px;color:var(--dim)">memuat…</div>
    <div class="lab" style="margin:10px 0 8px;color:var(--gold)">Usulan orkestrator</div>
    <div id="proposals">…</div>
  </div>
</section>

<footer>
  <span>GaweSorang Admin · sesi 8 jam · <a href="https://github.com/${GH_REPO}" target="_blank" rel="noopener">Repo</a> ·
    <a href="https://github.com/${GH_REPO}/actions" target="_blank" rel="noopener">Actions</a></span>
  <span>Autopilot terjadwal 01:17 &amp; 13:17 UTC</span>
</footer>
</div>
<script>
"use strict";
const $ = s => document.getElementById(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt = iso => { if(!iso) return "–"; const d = new Date(iso); return isNaN(d) ? iso : d.toLocaleString("id-ID",{dateStyle:"medium",timeStyle:"short"}); };

async function loadStatus(){
  try{
    const r = await fetch("/api/status", {cache:"no-store"});
    const d = await r.json();
    if (!d.ok){ $("nTotal").textContent = "–"; $("actionNote").textContent = d.error || "status gagal"; return; }
    $("mode").textContent = d.mode || "-";
    const t = d.totals || {};
    $("nTotal").textContent = t.tickets ?? "–";
    const lines = Object.entries(d.by_line || {}).map(([k,v]) => k + ":" + (v.total ?? 0)).join(" · ");
    $("nLines").textContent = lines || "belum ada lini";
    $("nPub").textContent = t.published ?? "–";
    $("nFail").textContent = t.failed ?? "–";
    const rec = d.recap;
    $("nRecap").textContent = rec ? (rec.horizon_h + " j") : "–";
    $("nRecapAt").textContent = rec ? fmt(rec.at) : "belum ada";
    const ins = (rec && rec.insights) || [];
    $("insights").innerHTML = ins.length
      ? ins.map(i => '<div class="ins">' + esc(i) + '</div>').join("")
      : '<span style="color:var(--dim)">Tidak ada insight.</span>';
    const props = (rec && rec.proposals) || [];
    $("proposals").innerHTML = props.length
      ? props.map(p => '<div class="prop">▸ ' + esc(p) + '</div>').join("")
      : '<span style="color:var(--dim)">Tidak ada usulan.</span>';
  }catch(e){ $("actionNote").textContent = "gagal memuat status"; }
}

async function loadRuns(){
  try{
    const r = await fetch("/api/runs", {cache:"no-store"});
    const d = await r.json();
    const tb = $("runsBody");
    if (!d.ok){ tb.innerHTML = '<tr><td colspan="5" style="color:var(--dim)">' + esc(d.error||"gagal") + '</td></tr>'; return; }
    if (!d.runs.length){ tb.innerHTML = '<tr><td colspan="5" style="color:var(--dim)">belum ada run.</td></tr>'; return; }
    tb.innerHTML = d.runs.map(x => {
      let cls = "dim", label = x.status || "–";
      if (x.status === "completed") { cls = x.conclusion === "success" ? "ok" : "bad"; label = x.conclusion || "completed"; }
      else if (x.status === "in_progress") { cls = "ok"; label = "berjalan…"; }
      return '<tr><td>' + esc(x.name || "run") + '</td>' +
        '<td><span class="pill ' + cls + '">' + esc(label) + '</span></td>' +
        '<td style="color:var(--dim)">' + esc(x.conclusion || "–") + '</td>' +
        '<td style="color:var(--dim)">' + fmt(x.created_at) + '</td>' +
        '<td><a href="' + esc(x.html_url) + '" target="_blank" rel="noopener">buka</a></td></tr>';
    }).join("");
  }catch(e){ $("runsBody").innerHTML = '<tr><td colspan="5">gagal memuat run</td></tr>'; }
}

$("run").addEventListener("click", async () => {
  const btn = $("run"), note = $("actionNote");
  btn.disabled = true; note.textContent = "Mengirim perintah dispatch…";
  try{
    const r = await fetch("/api/run", {method:"POST", headers:{"X-Requested-With":"XMLHttpRequest"}});
    const d = await r.json().catch(()=>({}));
    note.textContent = d.ok ? "Terkirim. Run baru muncul dalam ±20 detik…" : (d.error || "gagal");
  }catch(e){ note.textContent = "kesalahan jaringan"; }
  btn.disabled = false;
  // pantau sampai run baru muncul
  for (let i = 0; i < 6; i++){
    await new Promise(r => setTimeout(r, 10000));
    await loadRuns();
  }
});
$("refresh").addEventListener("click", () => { loadStatus(); loadRuns(); });
$("out").addEventListener("click", async () => {
  await fetch("/api/logout", {method:"POST", headers:{"X-Requested-With":"XMLHttpRequest"}});
  location.href = "/";
});

loadStatus(); loadRuns();
</script></body></html>`;
}

// ====================== router ======================
async function handle(request, env) {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "") || "/";

  if (path === "/healthz") {
    return new Response("ok", { headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }

  // ---- API publik: login ----
  if (path === "/api/login" && request.method === "POST") return apiLogin(request, env);

  // ---- sesi berikutnya ----
  const authed = await checkSession(request, env);

  if (path === "/api/logout" && request.method === "POST") return apiLogout();
  if (path === "/api/status" && request.method === "GET") {
    if (!authed) return json({ ok: false, error: "Belum masuk." }, 401);
    return apiStatus(env);
  }
  if (path === "/api/runs" && request.method === "GET") {
    if (!authed) return json({ ok: false, error: "Belum masuk." }, 401);
    return apiRuns(env);
  }
  if (path === "/api/run" && request.method === "POST") {
    if (!authed) return json({ ok: false, error: "Belum masuk." }, 401);
    return apiRun(request, env);
  }

  // ---- halaman ----
  if (path === "/") {
    if (authed) return Response.redirect(new URL("/console", request.url), 302);
    const needsSetup = !env.ADMIN_PASSWORD_SHA256 || !env.ADMIN_PASSWORD_SALT;
    return new Response(renderLogin(needsSetup), { headers: secHeaders() });
  }
  if (path === "/console") {
    if (!authed) return Response.redirect(new URL("/", request.url), 302);
    return new Response(renderConsole(), { headers: secHeaders() });
  }

  return new Response("Tidak ditemukan", { status: 404, headers: { "Content-Type": "text/plain; charset=utf-8" } });
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await handle(request, env);
    } catch (e) {
      return json({ ok: false, error: "Kesalahan internal worker." }, 500);
    }
  },
};
