"""Uji Worker Admin GaweSorang (logika inti tanpa jaringan).

Menjalankan worker.js di Node dengan stub WebCrypto/Response minimal,
lalu menguji: hashing sesi, login benar/salah, rate-limit, guard CSRF,
dan render halaman login/konsol.
"""

import argparse
import os
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKER = HERE / "worker.js"

NODE_PRELUDE = r"""
// ---- stub lingkungan Workers untuk pengujian Node ----
globalThis.__logs = [];
class TResponse {
  constructor(body, init={}) {
    this.status = init.status || 200;
    this.headers = new Map(Object.entries(init.headers || {}));
    this._body = body;
  }
  get ok() { return this.status >= 200 && this.status < 300; }
  async text() { return typeof this._body === "string" ? this._body : String(this._body); }
  async json() { return JSON.parse(await this.text()); }
  static redirect(url, status=302) { return new TResponse("", {status, headers:{Location:url}}); }
}
globalThis.Response = TResponse;
globalThis.btoa = (s) => Buffer.from(s, "binary").toString("base64");
globalThis.atob = (s) => Buffer.from(s, "base64").toString("binary");
const mod = await import("WORKER_PATH?ts=" + Date.now());
const handler = mod.default;
// ---- helper percakapan ----
function mkReq(path, {method="GET", headers={}, body}={}) {
  return { url: "https://admin.example" + path, method,
           headers: new Map(Object.entries(headers)), 
           json: async () => (body ? JSON.parse(body) : {}) };
}
globalThis.__test = { handler, mkReq };
"""

def run_node_test(extra_js: str) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False) as f:
        f.write(NODE_PRELUDE.replace("WORKER_PATH", str(WORKER)).replace("\\", "\\\\")
                + "\n" + extra_js)
        path = f.name
    try:
        p = subprocess.run(["node", path], capture_output=True, text=True,
                           timeout=30)
        return p.returncode == 0, (p.stdout + p.stderr)
    finally:
        Path(path).unlink(missing_ok=True)


def sha_hex(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def main():
    t0 = time.time()
    ok_all = True
    results = []

    def check(name, cond, detail=""):
        nonlocal ok_all
        results.append((name, bool(cond), detail))
        if not cond:
            ok_all = False

    # ---- 1. login benar -> cookie sesi; konsol bisa diakses ----
    js = r"""
(async () => {
const { handler, mkReq } = globalThis.__test;
const env = {
  ADMIN_PASSWORD_SHA256: "%SHA%",
  ADMIN_PASSWORD_SALT: "%SALT%",
  SESSION_SECRET: "%SESS%",
};
const ip = (req) => req; // identity stub

// login salah
let r = await handler.fetch(mkReq("/api/login", {method:"POST",
  headers:{"Content-Type":"application/json","CF-Connecting-IP":"1.1.1.1"},
  body: JSON.stringify({password:"wrong"})}), env, {});
console.log("SALAH:", r.status, JSON.stringify(await r.json()));

// login benar
r = await handler.fetch(mkReq("/api/login", {method:"POST",
  headers:{"Content-Type":"application/json","CF-Connecting-IP":"1.1.1.1"},
  body: JSON.stringify({password:"rahasia-123"})}), env, {});
const d = await r.json();
console.log("BENAR:", r.status, d.ok);
const cookie = r.headers.get("Set-Cookie") || "";
console.log("COOKIE:", cookie.split(";")[0]);

// akses konsol dengan cookie
r = await handler.fetch(mkReq("/console", {headers:{Cookie: cookie.split(";")[0]}}), env, {});
const html = await r.text();
console.log("KONSOL:", r.status, html.includes("Konsol Admin"), html.length);

// /api/status tanpa cookie -> 401
r = await handler.fetch(mkReq("/api/status"), env, {});
console.log("STATUS-401:", r.status, (await r.json()).error);

// /api/run tanpa header XHR -> CSRF guard 403 (pakai cookie valid)
r = await handler.fetch(mkReq("/api/run", {method:"POST", headers:{Cookie: cookie.split(";")[0]}}), env, {});
console.log("CSRF:", r.status, (await r.json()).error);

// healthz publik
r = await handler.fetch(mkReq("/healthz"), env, {});
console.log("HEALTHZ:", r.status, await r.text());

// halaman login publik
r = await handler.fetch(mkReq("/"), env, {});
const lh = await r.text();
console.log("LOGIN-PAGE:", r.status, lh.includes("Password Admin"), lh.includes("viewport"));
})();"""
    salt = "a1b2c3d4e5f60718"
    sess = "f" * 64
    js = (js.replace("%SHA%", sha_hex(salt + "rahasia-123"))
            .replace("%SALT%", salt).replace("%SESS%", sess))
    ok, out = run_node_test(js)
    print("=== Uji 1: login/sesi/CSRF/healthz ===")
    print(out.strip())
    check("login-salah-401", "SALAH: 401" in out, out)
    check("login-benar-ok", "BENAR: 200 true" in out, out)
    check("cookie-terbit", "COOKIE: gs_sess=" in out and "sig" not in out, out)
    check("konsol-render", "KONSOL: 200 true" in out, out)
    check("status-guard-401", "STATUS-401: 401 Belum masuk" in out, out)
    check("csrf-guard-403", "CSRF: 403 CSRF guard" in out, out)
    check("healthz-ok", "HEALTHZ: 200 ok" in out, out)
    check("login-page-render", "LOGIN-PAGE: 200 true true" in out, out)

    # ---- 2. rate limit: 5 salah -> lock ----
    js2 = r"""
(async () => {
const { handler, mkReq } = globalThis.__test;
const env = {
  ADMIN_PASSWORD_SHA256: "%SHA%",
  ADMIN_PASSWORD_SALT: "%SALT%",
  SESSION_SECRET: "%SESS%",
};
let last = 0, lastBody = "";
for (let i = 1; i <= 6; i++) {
  const r = await handler.fetch(mkReq("/api/login", {method:"POST",
    headers:{"Content-Type":"application/json","CF-Connecting-IP":"2.2.2.2"},
    body: JSON.stringify({password:"ngasal-" + i})}), env, {});
  lastBody = JSON.stringify(await r.json());
  last = r.status;
  console.log("percobaan", i, "->", last, lastBody);
}
console.log("FINAL:", last, lastBody);
})();"""
    js2 = (js2.replace("%SHA%", sha_hex(salt + "rahasia-123"))
              .replace("%SALT%", salt).replace("%SESS%", sess))
    ok2, out2 = run_node_test(js2)
    print("\n=== Uji 2: rate-limit 5x -> 429 ===")
    print(out2.strip())
    check("rate-limit-429", "FINAL: 429" in out2 and "Terlalu banyak" in out2, out2)

    # ---- 3. sesi kedaluwarsa & tamper ----
    js3 = r"""
(async () => {
const { handler, mkReq } = globalThis.__test;
const env = {
  ADMIN_PASSWORD_SHA256: "%SHA%", ADMIN_PASSWORD_SALT: "%SALT%",
  SESSION_SECRET: "%SESS%",
};
// sesi tamper: payload valid tanda tangan palsu
const fake = btoa(JSON.stringify({exp: Date.now() + 9e9})).replace(/=+$/,"").replace(/\+/g,"-").replace(/\//g,"_");
const r = await handler.fetch(mkReq("/console", {headers:{Cookie: "gs_sess=" + fake + ".AAAA"}}), env, {});
console.log("TAMPER:", r.status, r.headers.get("Location") || "-");
// konsol tanpa cookie -> redirect ke /
const r2 = await handler.fetch(mkReq("/console"), env, {});
console.log("NOAUTH:", r2.status, JSON.stringify(String(r2.headers.get("Location") || "-")));
// logout membersihkan cookie
const r3 = await handler.fetch(mkReq("/api/logout", {method:"POST", headers:{"X-Requested-With":"XMLHttpRequest"}}), env, {});
console.log("LOGOUT:", r3.status, (r3.headers.get("Set-Cookie") || "").includes("Max-Age=0"));
})();"""
    js3 = (js3.replace("%SHA%", sha_hex(salt + "rahasia-123"))
              .replace("%SALT%", salt).replace("%SESS%", sess))
    ok3, out3 = run_node_test(js3)
    print("\n=== Uji 3: tamper/noauth/logout ===")
    print(out3.strip())
    check("tamper-ditolak", "TAMPER: 302" in out3, out3)
    ok_noauth = ('NOAUTH: 302 "https://admin.example/"' in out3
                 or "NOAUTH: 302 \"/\"" in out3)
    check("noauth-redirect", ok_noauth, out3)
    check("logout-clear", "LOGOUT: 200 true" in out3, out3)

    # ---- 4. konsol v2: struktur, dialog, api/run dengan inputs ----
    js4 = r"""
(async () => {
const { handler, mkReq } = globalThis.__test;
const env = {
  ADMIN_PASSWORD_SHA256: "%SHA%", ADMIN_PASSWORD_SALT: "%SALT%",
  SESSION_SECRET: "%SESS%", GITHUB_TOKEN: "token-dummy",
};
// login untuk sesi
let r = await handler.fetch(mkReq("/api/login", {method:"POST",
  headers:{"Content-Type":"application/json","CF-Connecting-IP":"3.3.3.3"},
  body: JSON.stringify({password:"rahasia-123"})}), env, {});
const ck = (r.headers.get("Set-Cookie")||"").split(";")[0];
r = await handler.fetch(mkReq("/console", {headers:{Cookie: ck}}), env, {});
const h = await r.text();
// struktur organisasi
console.log("ORG-MANAGER:", h.includes("Manajer Orkestrator"), h.includes("MANAJER"));
console.log("ORG-WORKERS:", h.includes("worker.preproduksi"), h.includes("worker.produksi"), h.includes("worker.publikasi"), h.includes("worker.evaluasi"));
console.log("ORG-ADMIN:", h.includes("Admin — synclicen2"));
// alur produksi + tahap
console.log("FLOW-STAGES:", h.includes("TAHAP 1"), h.includes("TAHAP 4"), h.includes("Pre-Produksi"), h.includes("Evaluasi"));
console.log("FLOW-OUTS:", h.includes("BRIEF"), h.includes("ARTEFAK"), h.includes("REKAMAN"), h.includes("REKAP"));
// dialog inisiasi
console.log("DLG:", h.includes("Inisiasi Siklus oleh Manajer"), h.includes('id="lineChecks"'), h.includes('id="mnote"'));
// papan tiket & aktivitas & rekap
console.log("BOARD:", h.includes('id="boardGrid"'));
console.log("ACT:", h.includes('id="actBody"'), h.includes("Aktivitas Terkini"));
console.log("RECAP:", h.includes('id="insights"'), h.includes('id="proposals"'));
// /api/run dengan inputs (stub fetch global menangkap dispatch)
let dispatched = null;
globalThis.fetch = async (url, init) => {
  if (String(url).includes("/dispatches")) { dispatched = JSON.parse(init.body); return { ok:true, status:204, text: async()=>"" }; }
  return { ok:true, status:200, json: async()=>({workflow_runs:[]}) };
};
r = await handler.fetch(mkReq("/api/run", {method:"POST",
  headers:{"X-Requested-With":"XMLHttpRequest", Cookie: ck, "Content-Type":"application/json"},
  body: JSON.stringify({ref:"main", inputs:{lines:"kartu_kutipan", note:"fokus disiplin"}})}), env, {});
const d = await r.json();
console.log("RUN-DISPATCH:", r.status, d.ok, JSON.stringify(dispatched));
// input tak dikenal dibuang
r = await handler.fetch(mkReq("/api/run", {method:"POST",
  headers:{"X-Requested-With":"XMLHttpRequest", Cookie: ck, "Content-Type":"application/json"},
  body: JSON.stringify({ref:"main", inputs:{lines:"x", note:"y", evil:"rm -rf"}})}), env, {});
console.log("RUN-ALLOWLIST:", JSON.stringify(dispatched));
})();"""
    js4 = (js4.replace("%SHA%", sha_hex(salt + "rahasia-123"))
              .replace("%SALT%", salt).replace("%SESS%", sess))
    ok4, out4 = run_node_test(js4)
    print("\n=== Uji 4: konsol v2 (struktur, dialog, dispatch inputs) ===")
    print(out4.strip())
    check("org-manager", "ORG-MANAGER: true true" in out4, out4)
    check("org-4workers", "ORG-WORKERS: true true true true" in out4, out4)
    check("org-admin", "ORG-ADMIN: true" in out4, out4)
    check("flow-4stages", "FLOW-STAGES: true true true true" in out4, out4)
    check("flow-outs", "FLOW-OUTS: true true true true" in out4, out4)
    check("dialog-inisiasi", "DLG: true true true" in out4, out4)
    check("board-ada", "BOARD: true" in out4, out4)
    check("aktivitas-ada", "ACT: true true" in out4, out4)
    check("rekap-ada", "RECAP: true true" in out4, out4)
    ok_disp = 'RUN-DISPATCH: 200 true {"ref":"main","inputs":{"lines":"kartu_kutipan","note":"fokus disiplin"}}' in out4
    check("dispatch-inputs", ok_disp, out4)
    seg = out4.split("RUN-ALLOWLIST:")[1] if "RUN-ALLOWLIST:" in out4 else ""
    check("dispatch-allowlist", '"evil"' not in seg, out4)

    # ---- ringkasan ----
    print("\n" + "=" * 56)
    print("RINGKASAN UJI WORKER")
    print("=" * 56)
    for name, ok_, det in results:
        print(f"  [{'OK ' if ok_ else 'GAGAL'}] {name}")
    print(f"\nSelesai dalam {time.time()-t0:.1f}s -> " +
          ("SEMUA LULUS" if ok_all else "ADA KEGAGALAN"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
