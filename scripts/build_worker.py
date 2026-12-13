#!/usr/bin/env python3
"""Bangun ulang worker.js GaweSorang Admin — versi 2.

Konsol baru (sesuai rencana):
  1. Struktur organisasi: Admin -> Manajer Orkestrator -> 4 Worker
  2. Inisiasi oleh manajer: dialog (lini + catatan) -> dispatch
     GitHub Actions dengan inputs -> workflow memanggil
     `gawesorang cycle --lines ...` -> pantau live
  3. Alur produksi: 4 tahap; tiap tahap berisi kartu worker
     (nama persis sistem) + tiket yang melewati tahap itu
  4. Papan tiket kanban dari snapshot.tickets
  5. Aktivitas: gabungan ledger + events
  6. Rekap evaluasi + usulan
  7. Run GitHub Actions

Catatan implementasi: <script> ditulis dengan konkatenasi string
(gaya v1) agar tidak menutup template literal luar.

Pemakaian: python3 scripts/build_worker.py  -> cloudflare/worker.js
"""

from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "cloudflare" / "worker.js"

WORKER = r'''// ==================================================================
// GaweSorang Admin Worker — v2 (struktur organisasi + alur produksi)
// Dibangun ulang dari kode sumber sistem (RBAC, orkestrator, workers).
// ==================================================================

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

// Struktur organisasi — persis dari kode sistem:
const ORG = {
  admin: { name: "Admin", who: "synclicen2", duty: "Pemilik kebijakan (Anda)" },
  manager: {
    name: "Manajer Orkestrator", actor: "orchestrator",
    duty: "Menginisiasi siklus, mendistribusikan tiket, membaca rekap",
    perms: ["ticket.create", "ticket.update", "worker.dispatch", "policy.read", "recap.read", "line.enable", "line.disable"],
  },
  stages: [
    { key: "pre", no: 1, title: "Pre-Produksi", out: "BRIEF",
      worker: { name: "worker.preproduksi", duty: "Meriset tema & menyusun brief", provider: "github-models" } },
    { key: "prod", no: 2, title: "Produksi", out: "ARTEFAK",
      worker: { name: "worker.produksi", duty: "Merender brief menjadi file PNG/SVG", provider: "cairosvg" } },
    { key: "pub", no: 3, title: "Publikasi", out: "REKAMAN",
      worker: { name: "worker.publikasi", duty: "Menyalurkan artefak ke galeri Pages", provider: "pages" } },
    { key: "eval", no: 4, title: "Evaluasi", out: "REKAP",
      worker: { name: "worker.evaluasi", duty: "Mengukur performa & menyusun usulan", provider: "traffic+ai" } },
  ],
  lines: [
    { id: "kartu_kutipan", label: "Kartu Kutipan" },
    { id: "template_desain", label: "Template Desain" },
  ],
};

// ====================== rate limit login ======================
const RL_WINDOW = 15 * 60 * 1000, RL_MAX = 5, RL_LOCK = 15 * 60 * 1000;
const attempts = new Map();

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

// ====================== API ======================
async function apiLogin(request, env) {
  const ip = request.headers.get("CF-Connecting-IP") || "lokal";
  if (isLocked(ip)) {
    return json({ ok: false, error: "Terlalu banyak percobaan. Coba lagi 15 menit." }, 429);
  }
  if (!env.ADMIN_PASSWORD_SHA256 || !env.ADMIN_PASSWORD_SALT) {
    return json({ ok: false, error: "Worker belum dikonfigurasi (secret belum diset)." }, 500);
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
    await sleep(400);
    return json({ ok: false, error: "Password salah." }, 401);
  }
  clearFails(ip);
  const token = await makeSession(env);
  return json({ ok: true }, 200, { "Set-Cookie": `${SESSION_COOKIE}=${token}; ${SESSION_MAX_AGE}` });
}

async function apiLogout() {
  return json({ ok: true }, 200, { "Set-Cookie": clearCookieHeader() });
}

async function fetchSnapshot() {
  const r = await fetch(`${PAGES_BASE}/snapshot.json`, {
    headers: { "Accept": "application/json" }, cache: "no-store",
  });
  if (!r.ok) throw new Error(`dashboard menjawab ${r.status}`);
  return await r.json();
}

async function apiStatus(env) {
  try {
    const s = await fetchSnapshot();
    return json({
      ok: true,
      mode: s.policy_mode || "-",
      totals: s.totals || {},
      by_line: s.by_line || {},
      tickets: s.tickets || [],
      ledger: (s.recent_ledger || []).slice(0, 10),
      events: (s.recent_events || []).slice(0, 10),
      recap: s.latest_recap || null,
      policy: s.policy || null,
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

// inputs yang diizinkan workflow_dispatch (harus cocok dengan autopilot.yml)
const DISPATCH_INPUTS = { lines: "string", note: "string" };

async function apiRun(request, env) {
  if (request.headers.get("X-Requested-With") !== "XMLHttpRequest") {
    return json({ ok: false, error: "CSRF guard." }, 403);
  }
  if (!env.GITHUB_TOKEN) {
    return json({ ok: false, error: "Secret GITHUB_TOKEN belum diset — tidak bisa memicu siklus." }, 500);
  }
  let body = {};
  try { body = await request.json(); } catch {}
  const inputs = {};
  if (typeof body.inputs === "object" && body.inputs) {
    for (const k of Object.keys(DISPATCH_INPUTS)) {
      const v = String(body.inputs[k] ?? "").slice(0, 300);
      if (v) inputs[k] = v;
    }
  }
  const payload = { ref: String(body.ref || "main") };
  if (Object.keys(inputs).length) payload.inputs = inputs;

  const r = await fetch(`${GH_API}/repos/${GH_REPO}/actions/workflows/autopilot.yml/dispatches`,
    {
      method: "POST",
      headers: ghHeaders(env, { "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    });
  if (!r.ok) {
    let detail = "";
    try { detail = (await r.text()).slice(0, 200); } catch {}
    return json({ ok: false, error: `Dispatch gagal (${r.status}). ${detail}` }, 502);
  }
  return json({ ok: true, dispatched: true, note: "Siklus dipicu — pantau run terbaru." });
}

// ====================== HTML: umum ======================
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
:root{--ph:#2a1b4d;--phd:#1a1033;--night:#0d1b4c;--ink:#0a1130;
--gold:#d4af37;--goldsoft:#e8d9a8;--cream:#f5e7c8;--glow:#8a5cf6;--dim:#9aa3c7;--ok:#3ddc97;--bad:#ff6b8a}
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
`;

function renderLogin(needsSetup) {
  const banner = needsSetup
    ? `<div class="setup">Worker belum dikonfigurasi — set secret (lihat <code>cloudflare/README-deploy.md</code>).</div>`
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

// ====================== HTML: konsol v2 ======================
// <script> di bawah memakai konkatenasi string (tanpa backtick)
// agar tidak menutup template literal luar.
function flowCardsHTML() {
  return ORG.stages.map(st => `
    <div class="stage" data-stage="${st.key}">
      <span class="no">TAHAP ${st.no}</span>
      <h3>${st.title}</h3>
      <div class="out">keluaran: ${st.out}</div>
      <div class="wcard">
        <div class="wname">${st.worker.name}</div>
        <div class="wduty">${st.worker.duty}</div>
        <div class="wstat"><span data-on="1">● aktif</span>
          <span class="chip" data-prov="1">${st.worker.provider}</span></div>
      </div>
      <div class="stage-tickets" data-tickets="1">
        <div class="mini" style="color:var(--dim)">memuat tiket…</div>
      </div>
    </div>`).join("");
}

function renderConsole() {
  return `<!DOCTYPE html>
<html lang="id"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Konsol Admin — GaweSorang</title>
<style>${SHARED_CSS}
.wrap{max-width:1160px;margin:0 auto;padding:clamp(14px,3vw,32px)}
header{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:10px 0 16px}
.mark{width:48px;height:48px;border-radius:14px;background:linear-gradient(135deg,var(--glow),var(--night) 70%);
border:1px solid rgba(212,175,55,.3);display:grid;place-items:center;font-weight:800;color:var(--gold);box-shadow:0 0 24px rgba(138,92,246,.35)}
h1{font-size:clamp(1.1rem,4vw,1.6rem);letter-spacing:.1em;background:linear-gradient(90deg,var(--gold),var(--goldsoft) 45%,var(--glow));
-webkit-background-clip:text;background-clip:text;color:transparent}
.spacer{margin-left:auto;display:flex;gap:8px;flex-wrap:wrap}
.sub{color:var(--dim);font-size:.82rem;width:100%;margin-top:2px}
h2{color:var(--goldsoft);font-size:1.05rem;margin:26px 0 12px;letter-spacing:.05em;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
h2::before{content:"";width:8px;height:22px;border-radius:4px;background:linear-gradient(180deg,var(--gold),var(--glow));flex:none}
h2 .hint{font-size:.75rem;color:var(--dim);font-weight:400;letter-spacing:0}
.org{display:grid;gap:14px}
.org .card{display:grid;gap:10px}
.row{display:flex;gap:12px;align-items:flex-start;flex-wrap:wrap}
.role{flex:1 1 250px;border-radius:14px;padding:14px 16px;border:1px solid rgba(255,255,255,.12);background:rgba(10,17,48,.55)}
.role.manager{border-color:rgba(138,92,246,.45);background:rgba(138,92,246,.10)}
.role.admin{border-color:rgba(212,175,55,.5);background:rgba(212,175,55,.08)}
.role .who{font-size:1rem;font-weight:700;color:var(--gold)}
.role .duty{font-size:.8rem;color:var(--dim);margin:2px 0 6px}
.role .perms{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.perm{font-size:.68rem;padding:2px 8px;border-radius:999px;border:1px solid rgba(154,163,199,.35);color:var(--dim)}
.badge{font-size:.7rem;padding:2px 10px;border-radius:999px;background:rgba(138,92,246,.2);color:var(--goldsoft);letter-spacing:.06em}
.avatar{width:38px;height:38px;border-radius:12px;display:grid;place-items:center;font-weight:800;font-size:.8rem;flex:none;
background:linear-gradient(135deg,var(--night),var(--ph));border:1px solid rgba(212,175,55,.35);color:var(--gold)}
.org-arrows{display:flex;justify-content:center;color:var(--dim);font-size:1.05rem;opacity:.7}
.flow{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px}
.stage{position:relative;border-radius:16px;padding:16px;border:1px solid rgba(255,255,255,.12);background:rgba(10,17,48,.55);display:grid;gap:10px}
.stage .no{position:absolute;top:-10px;left:16px;background:linear-gradient(135deg,var(--gold),#b98d1f);color:#23180a;
font-weight:800;font-size:.75rem;padding:2px 12px;border-radius:999px;letter-spacing:.08em}
.stage h3{font-size:.98rem;color:var(--goldsoft);margin-top:6px}
.stage .out{font-size:.72rem;color:var(--glow);letter-spacing:.08em;text-transform:uppercase}
.wcard{border-radius:12px;padding:10px 12px;background:rgba(138,92,246,.10);border:1px solid rgba(138,92,246,.35)}
.wname{font-family:ui-monospace,'Cascadia Mono',monospace;font-size:.8rem;color:var(--gold);font-weight:700}
.wduty{font-size:.78rem;color:var(--dim);margin:4px 0 6px}
.wstat{font-size:.72rem;color:var(--ok);display:flex;gap:10px;flex-wrap:wrap}
.wstat .off{color:var(--bad)}
.chip{font-size:.68rem;padding:2px 8px;border-radius:999px;background:rgba(255,255,255,.07);color:var(--dim);border:1px solid rgba(255,255,255,.1)}
.stage-tickets{display:grid;gap:6px}
.mini{font-size:.78rem;border-radius:10px;padding:8px 10px;background:rgba(255,255,255,.05);border-left:3px solid var(--glow)}
.mini .id{font-family:ui-monospace,monospace;font-size:.72rem;color:var(--dim)}
.mini b{color:var(--gold)}
.board{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px}
.col{border-radius:14px;padding:12px;background:rgba(10,17,48,.5);border:1px solid rgba(255,255,255,.1);min-height:120px}
.col h4{font-size:.74rem;color:var(--gold);letter-spacing:.09em;text-transform:uppercase;margin-bottom:8px;display:flex;justify-content:space-between}
.col h4 span{color:var(--dim)}
.kcard{border-radius:10px;padding:9px 11px;margin-bottom:8px;background:rgba(255,255,255,.05);border-left:3px solid var(--glow)}
.kcard.failed{border-left-color:var(--bad)}
.kcard .t{font-weight:700;font-size:.84rem;color:var(--cream)}
.kcard .m{font-size:.7rem;color:var(--dim);font-family:ui-monospace,monospace}
.kcard .s{font-size:.8rem;color:var(--goldsoft)}
dialog{border:none;border-radius:18px;padding:0;background:transparent;color:var(--cream)}
dialog::backdrop{background:rgba(7,10,26,.75);backdrop-filter:blur(3px)}
.dlg{width:min(560px,94vw);border-radius:18px;padding:22px 24px;border:1px solid rgba(212,175,55,.4);
background:linear-gradient(160deg,var(--phd),var(--ink) 70%);box-shadow:0 24px 80px rgba(0,0,0,.5)}
.dlg h3{color:var(--gold);margin-bottom:4px;font-size:1.1rem}
.dlg .sub{margin-bottom:14px}
.fld{margin:12px 0}
.fld label{display:block;font-size:.74rem;color:var(--gold);text-transform:uppercase;letter-spacing:.08em;margin-bottom:6px}
.fld textarea{width:100%;padding:10px 12px;border-radius:10px;border:1px solid rgba(255,255,255,.18);
background:rgba(10,17,48,.75);color:var(--cream);font-size:.9rem;outline:none;font-family:inherit;min-height:64px;resize:vertical}
.fld .help{font-size:.72rem;color:var(--dim);margin-top:4px}
.check{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin:10px 0}
.check label{display:flex;gap:8px;align-items:center;font-size:.82rem;color:var(--cream);cursor:pointer}
.check input{width:auto}
.dlg-actions{display:flex;gap:10px;justify-content:flex-end;margin-top:18px;flex-wrap:wrap}
.who-line{display:flex;gap:10px;align-items:center;font-size:.8rem;color:var(--dim);margin:10px 0;padding:8px 12px;border-radius:10px;background:rgba(138,92,246,.1);border:1px solid rgba(138,92,246,.3)}
.tblwrap{overflow-x:auto;border:1px solid rgba(212,175,55,.25);border-radius:14px;background:rgba(10,17,48,.5)}
table{width:100%;border-collapse:collapse;font-size:.84rem;min-width:560px}
th,td{padding:10px 14px;text-align:left;border-bottom:1px solid rgba(255,255,255,.06)}
th{color:var(--gold);font-size:.72rem;letter-spacing:.1em;text-transform:uppercase;background:rgba(212,175,55,.07)}
tr:last-child td{border-bottom:none}
.pill{font-size:.74rem;padding:2px 10px;border-radius:999px}
.pill.ok{background:rgba(61,220,151,.15);color:var(--ok)}
.pill.bad{background:rgba(255,107,138,.15);color:var(--bad)}
.pill.dim{background:rgba(154,163,199,.15);color:var(--dim)}
.mono{font-family:ui-monospace,monospace;font-size:.76rem;color:var(--dim)}
.ins{border-left:3px solid var(--gold);padding:10px 14px;margin-bottom:10px;background:rgba(212,175,55,.06);border-radius:0 10px 10px 0;font-size:.9rem}
.prop{border-left:3px solid var(--glow);padding:10px 14px;margin-bottom:10px;background:rgba(138,92,246,.1);border-radius:0 10px 10px 0;font-size:.9rem}
.grid2{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
footer{margin-top:34px;padding:16px 0 6px;border-top:1px solid rgba(212,175,55,.25);color:var(--dim);font-size:.78rem;display:flex;gap:10px;flex-wrap:wrap;justify-content:space-between}
#toast{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);max-width:92vw;
padding:10px 18px;border-radius:999px;background:rgba(212,175,55,.15);border:1px solid rgba(212,175,55,.5);
color:var(--goldsoft);font-size:.84rem;opacity:0;transition:.3s;pointer-events:none;z-index:50}
@media(max-width:640px){.spacer{margin-left:0;width:100%}}
</style></head><body>
<div class="wrap">
<header>
  <div class="mark">GS</div>
  <div><h1>Konsol Admin</h1></div>
  <div class="spacer">
    <button class="btn" id="initBtn">▶ Manajer: Inisiasi Siklus…</button>
    <a class="btn" href="${PAGES_BASE}/" target="_blank" rel="noopener">Galeri</a>
    <button class="btn" id="refresh" title="Muat ulang data">⟳</button>
    <button class="btn" id="out">Keluar</button>
  </div>
  <div class="sub">Pabrik GaweSorang · mode <b id="mode">…</b> · <span id="genAt" class="mono">…</span></div>
</header>

<section id="org">
  <h2>Struktur Pabrik <span class="hint">peran &amp; wewenang — dari policy.json (RBAC)</span></h2>
  <div class="card org">
    <div class="row">
      <div class="role admin">
        <div class="row"><div class="avatar">AD</div>
          <div><div class="who">Admin — ${ORG.admin.who}</div>
          <div class="duty">${ORG.admin.duty}</div>
          <div class="perms"><span class="perm">semua izin (*)</span><span class="perm">pemilik kebijakan</span></div>
        </div></div>
      </div>
    </div>
    <div class="org-arrows">▼ menugaskan manajer</div>
    <div class="row">
      <div class="role manager" style="flex:100%">
        <div class="row"><div class="avatar">OR</div>
          <div style="flex:1 1 300px">
            <div class="who">${ORG.manager.name} <span class="badge">MANAJER</span></div>
            <div class="duty">${ORG.manager.duty}</div>
            <div class="perms">${ORG.manager.perms.map(p => `<span class="perm">${p}</span>`).join("")}</div>
          </div>
          <div style="flex:0 0 auto"><button class="btn" id="initBtn2">▶ Inisiasi Siklus</button></div>
        </div>
      </div>
    </div>
    <div class="org-arrows">▼ mendistribusikan tiket ke worker per tahap</div>
    <div class="row" id="workerRow"></div>
  </div>
</section>

<section id="flowSec">
  <h2>Alur Produksi <span class="hint">4 tahap — tiap tahap: 1 worker + tiket yang melewatinya</span></h2>
  <div class="flow" id="flowGrid">{{FLOW_CARDS}}</div>
</section>

<section id="boardSec">
  <h2>Papan Tiket <span class="hint">status setiap tiket pekerjaan</span></h2>
  <div class="board" id="boardGrid"></div>
</section>

<section id="actSec">
  <h2>Aktivitas Terkini <span class="hint">ledger + event dari sistem</span></h2>
  <div class="tblwrap"><table>
    <thead><tr><th>Waktu</th><th>Aktor</th><th>Aksi</th><th>Subjek</th><th>Hasil</th><th>Detail</th></tr></thead>
    <tbody id="actBody"><tr><td colspan="6" style="color:var(--dim)">memuat…</td></tr></tbody>
  </table></div>
</section>

<section id="runsSec">
  <h2>Run Actions <span class="hint">eksekusi siklus di runner GitHub</span></h2>
  <div class="tblwrap"><table>
    <thead><tr><th>Run</th><th>Status</th><th>Hasil</th><th>Waktu</th><th></th></tr></thead>
    <tbody id="runsBody"><tr><td colspan="5" style="color:var(--dim)">memuat…</td></tr></tbody>
  </table></div>
</section>

<section id="recapSec">
  <h2>Rekap Evaluasi Terakhir <span class="hint" id="recapHint"></span></h2>
  <div class="grid2">
    <div class="card"><div class="lab" style="margin-bottom:10px;color:var(--gold)">Insight evaluator</div>
      <div id="insights" style="color:var(--dim)">memuat…</div></div>
    <div class="card"><div class="lab" style="margin-bottom:10px;color:var(--gold)">Usulan untuk siklus berikutnya</div>
      <div id="proposals" style="color:var(--dim)">memuat…</div></div>
  </div>
</section>

<dialog id="dlg">
  <form class="dlg" method="dialog" id="dlgForm">
    <h3>▶ Inisiasi Siklus oleh Manajer</h3>
    <div class="sub">Orkestrator membuat brief baru per lini terpilih (menghindari tema basi), mendistribusikan tiket ke worker produksi → publikasi, lalu evaluasi menutup siklus.</div>
    <div class="who-line"><div class="avatar" style="width:30px;height:30px;font-size:.7rem">OR</div>
      <div><b>orchestrator</b> — inisiator siklus<br>
      <span style="font-size:.72rem">wewenang RBAC: worker.dispatch, ticket.create</span></div></div>
    <div class="check" id="lineChecks"></div>
    <div class="fld"><label>Catatan manajer (opsional)</label>
      <textarea id="mnote" placeholder="mis. fokus tema disiplin minggu ini"></textarea>
      <div class="help">Tercatat di ringkasan run (step summary).</div></div>
    <div class="dlg-actions">
      <button type="button" class="btn" id="dlgCancel">Batal</button>
      <button type="submit" class="btn" id="dlgGo">Kirim dispatch ▶</button>
    </div>
  </form>
</dialog>

<div id="toast"></div>

<footer>
  <span>GaweSorang Admin v2 · <a href="https://github.com/${GH_REPO}" target="_blank" rel="noopener">Repo</a> ·
    <a href="https://github.com/${GH_REPO}/actions" target="_blank" rel="noopener">Actions</a></span>
  <span>Autopilot terjadwal 01:17 &amp; 13:17 UTC</span>
</footer>
</div>
<script>
"use strict";
var $ = function(s){ return document.getElementById(s); };
function esc(s){ return String(s == null ? "" : s).replace(/[&<>"']/g, function(c){ return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]; }); }
function fmt(iso){ if(!iso) return "–"; var d = new Date(iso); return isNaN(d) ? iso : d.toLocaleString("id-ID",{dateStyle:"short",timeStyle:"short"}); }
var LINES = JSON.parse('${JSON.stringify(ORG.lines)}');
var STAGES = JSON.parse('${JSON.stringify(ORG.stages)}');
var FLOW = ["planned","briefed","produced","published","evaluated"];
var SLABEL = { planned:"Direncanakan", briefed:"Brief jadi", produced:"Artefak jadi", published:"Terbit", evaluated:"Terukur", failed:"Gagal", waiting:"Menunggu persetujuan" };
var toastT;
function toast(msg, ms){ ms = ms || 3200; var t = $("toast"); t.textContent = msg; t.style.opacity = 1; clearTimeout(toastT); toastT = setTimeout(function(){ t.style.opacity = 0; }, ms); }

/* struktur organisasi: baris worker */
(function renderOrgWorkers(){
  var html = "";
  for (var i = 0; i < STAGES.length; i++){
    var st = STAGES[i];
    html += '<div class="role" style="flex:1 1 200px"><div class="row">' +
      '<div class="avatar">' + st.no + '</div><div><div class="who" style="font-size:.9rem">' +
      esc(st.worker.name) + '</div><div class="duty">' + esc(st.worker.duty) + '</div></div></div></div>';
  }
  $("workerRow").innerHTML = html;
})();

/* alur produksi: isi kartu tahap yang sudah di-render server */
function renderFlow(tickets, policy){
  var wp = (policy && policy.workers) || {};
  var keyMap = { pre:"preproduction", prod:"production", pub:"publication", eval:"evaluation" };
  var idxMap = { pre:["planned","briefed"], prod:["produced"], pub:["published","evaluated"], eval:["evaluated"] };
  var stages = document.querySelectorAll(".stage");
  for (var s = 0; s < stages.length; s++){
    var el = stages[s];
    var st = null;
    for (var q = 0; q < STAGES.length; q++) if (STAGES[q].key === el.getAttribute("data-stage")) { st = STAGES[q]; break; }
    if (!st) continue;
    var key = keyMap[st.key];
    var on = wp[key] ? (wp[key].enabled !== false) : true;
    var prov = (wp[key] && wp[key].provider) || st.worker.provider;
    var provEl = el.querySelector("[data-prov]");
    if (provEl) provEl.textContent = prov;
    var onEl = el.querySelector("[data-on]");
    if (onEl) onEl.innerHTML = on ? "● aktif" : '<span class="off">● nonaktif</span>';
    var idx = idxMap[st.key];
    var list = [];
    for (var j = 0; j < (tickets || []).length; j++){
      if (idx.indexOf(tickets[j].status) >= 0) list.push(tickets[j]);
    }
    list = list.slice(0, 4);
    var box = el.querySelector("[data-tickets]");
    if (!box) continue;
    var minis = "";
    if (list.length){
      for (var k = 0; k < list.length; k++){
        var t = list[k];
        minis += '<div class="mini"><span class="id">' + esc(t.id) + '</span><br><b>' +
          esc(t.theme || t.title || "-") + '</b><span class="chip" style="float:right">' +
          esc(SLABEL[t.status] || t.status) + '</span></div>';
      }
    } else {
      minis = '<div class="mini" style="color:var(--dim)">belum ada tiket melewati tahap ini</div>';
    }
    box.innerHTML = minis;
  }
}

/* papan tiket */
function renderBoard(tickets){
  var cols = FLOW.concat(["failed"]);
  var html = "";
  for (var c = 0; c < cols.length; c++){
    var st = cols[c];
    var list = [];
    for (var j = 0; j < (tickets || []).length; j++){
      if (tickets[j].status === st) list.push(tickets[j]);
    }
    var cards = "";
    list = list.slice(0, 8);
    for (var k = 0; k < list.length; k++){
      var t = list[k];
      var subline = "";
      if (t.status === "evaluated") subline = "skor " + (t.score == null ? 0 : t.score);
      else if (t.note) subline = esc(t.note);
      cards += '<div class="kcard' + (st === "failed" ? " failed" : "") + '"><div class="t">' +
        esc(t.theme ? t.theme : (t.title || t.id)) + '</div><div class="m">' + esc(t.id) + " · " + esc(t.line) +
        '</div><div class="s">' + subline + '</div></div>';
    }
    html += '<div class="col"><h4>' + esc(SLABEL[st] || st) + ' <span>' + list.length + '</span></h4>' + cards + '</div>';
  }
  $("boardGrid").innerHTML = html;
}

/* aktivitas */
function renderActivity(ledger, events){
  var rows = [];
  var i;
  for (i = 0; i < (ledger || []).length; i++){
    var e = ledger[i];
    rows.push({ at: e.at, actor: e.actor || e.worker, action: e.action, subject: e.subject, result: e.result, detail: e.detail });
  }
  for (i = 0; i < (events || []).length; i++){
    var v = events[i];
    rows.push({ at: v.at, actor: v.worker, action: v.kind, subject: v.ticket, result: "event", detail: v.detail });
  }
  rows.sort(function(a, b){ return (b.at || "").localeCompare(a.at || ""); });
  rows = rows.slice(0, 12);
  var html = "";
  if (!rows.length){
    html = '<tr><td colspan="6" style="color:var(--dim)">belum ada aktivitas.</td></tr>';
  } else {
    for (i = 0; i < rows.length; i++){
      var r = rows[i];
      var rc = r.result === "ok" ? "ok" : (r.result === "event" ? "dim" : "bad");
      var det = "";
      try { if (r.detail && Object.keys(r.detail).length) det = JSON.stringify(r.detail); } catch (err) {}
      html += '<tr><td class="mono">' + fmt(r.at) + '</td><td class="mono">' + esc(r.actor || "-") + '</td><td>' +
        esc(r.action || "-") + '</td><td class="mono">' + esc(r.subject || "-") + '</td><td><span class="pill ' + rc +
        '">' + esc(r.result || "-") + '</span></td><td class="mono" style="max-width:280px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:260px;display:inline-block">' +
        esc(det).slice(0, 90) + '</td></tr>';
    }
  }
  $("actBody").innerHTML = html;
}

/* data */
function loadAll(){ return Promise.all([loadStatus(), loadRuns()]); }
function loadStatus(){
  return fetch("/api/status", { cache: "no-store" }).then(function(r){ return r.json(); }).then(function(d){
    if (!d.ok){ toast(d.error || "status gagal"); return; }
    $("mode").textContent = d.mode || "-";
    $("genAt").textContent = "snapshot " + fmt(d.generated_at);
    renderFlow(d.tickets, d.policy);
    renderBoard(d.tickets);
    renderActivity(d.ledger, d.events);
    var rec = d.recap;
    $("recapHint").textContent = rec ? (rec.id + " · " + fmt(rec.at)) : "";
    var ins = (rec && rec.insights) || [];
    $("insights").innerHTML = ins.length
      ? ins.map(function(x){ return '<div class="ins">' + esc(x) + '</div>'; }).join("")
      : '<span style="color:var(--dim)">Tidak ada insight.</span>';
    var props = (rec && rec.proposals) || [];
    $("proposals").innerHTML = props.length
      ? props.map(function(x){ return '<div class="prop">▸ ' + esc(x) + '</div>'; }).join("")
      : '<span style="color:var(--dim)">Tidak ada usulan.</span>';
  }).catch(function(){ toast("gagal memuat status"); });
}
function loadRuns(){
  return fetch("/api/runs", { cache: "no-store" }).then(function(r){ return r.json(); }).then(function(d){
    var tb = $("runsBody");
    if (!d.ok){ tb.innerHTML = '<tr><td colspan="5" style="color:var(--dim)">' + esc(d.error || "gagal") + '</td></tr>'; return; }
    if (!d.runs.length){ tb.innerHTML = '<tr><td colspan="5" style="color:var(--dim)">belum ada run.</td></tr>'; return; }
    var html = "";
    for (var i = 0; i < d.runs.length; i++){
      var x = d.runs[i];
      var cls = "dim", label = x.status || "–";
      if (x.status === "completed"){ cls = x.conclusion === "success" ? "ok" : "bad"; label = x.conclusion || "completed"; }
      else if (x.status === "in_progress"){ cls = "ok"; label = "berjalan…"; }
      html += '<tr><td>' + esc(x.name) + '</td><td><span class="pill ' + cls + '">' + esc(label) + '</span></td>' +
        '<td class="mono">' + esc(x.conclusion || "–") + '</td><td class="mono">' + fmt(x.created_at) + '</td>' +
        '<td><a href="' + esc(x.html_url) + '" target="_blank" rel="noopener">buka</a></td></tr>';
    }
    tb.innerHTML = html;
  }).catch(function(){ $("runsBody").innerHTML = '<tr><td colspan="5">gagal memuat run</td></tr>'; });
}

/* dialog inisiasi */
function openDialog(){
  var html = "";
  for (var i = 0; i < LINES.length; i++){
    html += '<label><input type="checkbox" class="ln" value="' + esc(LINES[i].id) + '" checked> ' + esc(LINES[i].label) + '</label>';
  }
  $("lineChecks").innerHTML = html;
  $("dlg").showModal();
}
function submitDialog(ev){
  ev.preventDefault();
  var boxes = document.querySelectorAll(".ln:checked");
  var lines = [];
  for (var i = 0; i < boxes.length; i++) lines.push(boxes[i].value);
  var note = $("mnote").value.trim();
  if (!lines.length){ toast("Pilih minimal satu lini."); return; }
  $("dlgGo").disabled = true; $("dlgGo").textContent = "Mengirim…";
  fetch("/api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" },
    body: JSON.stringify({ ref: "main", inputs: { lines: lines.join(","), note: note } })
  }).then(function(r){ return r.json(); }).then(function(d){
    if (d.ok){ $("dlg").close(); toast("Dispatch terkirim — run baru muncul ±20 dtk (dipantau otomatis).", 4200); watchNewRun(); }
    else { toast(d.error || "gagal dispatch"); $("dlgGo").disabled = false; $("dlgGo").textContent = "Kirim dispatch ▶"; }
  }).catch(function(){ toast("kesalahan jaringan"); $("dlgGo").disabled = false; $("dlgGo").textContent = "Kirim dispatch ▶"; });
}
function watchNewRun(){
  var n = 0;
  (function tick(){
    if (n >= 40) return;
    n++;
    setTimeout(function(){ loadRuns(); loadStatus().then(tick); }, 15000);
  })();
}

/* kaitkan UI */
$("initBtn").addEventListener("click", openDialog);
$("initBtn2").addEventListener("click", openDialog);
$("dlgCancel").addEventListener("click", function(){ $("dlg").close(); });
$("dlgForm").addEventListener("submit", submitDialog);
$("refresh").addEventListener("click", loadAll);
$("out").addEventListener("click", function(){
  fetch("/api/logout", { method: "POST", headers: { "X-Requested-With": "XMLHttpRequest" } })
    .then(function(){ location.href = "/"; });
});

loadAll();
</script></body></html>`;
}

// ====================== router ======================
async function handle(request, env) {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "") || "/";

  if (path === "/healthz") {
    return new Response("ok", { headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }
  if (path === "/api/login" && request.method === "POST") return apiLogin(request, env);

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
'''

if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    worker = WORKER.replace("{{FLOW_CARDS}}", lambda: "")  if False else WORKER
    # sisipkan kartu tahap hasil flowCardsHTML() ke kerangka konsol
    idx = worker.find('id="flowGrid">{{FLOW_CARDS}}')
    if idx < 0:
        raise SystemExit("penanda {{FLOW_CARDS}} tidak ditemukan di template")
    worker = worker.replace('id="flowGrid">{{FLOW_CARDS}}', 'id="flowGrid">' + "${flowCardsHTML()}")
    OUT.write_text(worker, encoding="utf-8")
    print(f"ditulis: {OUT} ({len(worker):,} karakter)")
