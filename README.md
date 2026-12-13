# GaweSorang — Pabrik Konten Otonom 🏭

> **Admin → Orkestrator (manajer) → Worker ×4 (Pre-Produksi, Produksi, Publikasi, Evaluasi)**
> dengan lingkaran umpan balik: evaluasi → keputusan → inisiasi baru.

Sistem produksi konten **full otomatis dan 100% gratis**, berjalan di atas layanan gratis GitHub:

| Komponen | Layanan gratis yang dipakai |
|---|---|
| Otak AI (worker) | **GitHub Models** (GPT-4.1, DeepSeek-V3, Llama-4, Phi-4) |
| Scheduler autopilot | **GitHub Actions** (2× sehari) |
| Publikasi/galeri | **GitHub Pages** |
| State & audit | SQLite + JSONL di dalam repo |

Ketika API AI tidak terjangkau, pabrik **tetap berjalan** lewat generator heuristik offline (jaring pengaman) — tidak pernah berhenti.

## Lini produksi (bisa ditambah)

| Lini | Keluaran |
|---|---|
| `kartu_kutipan` | Kartu kutipan 1080×1350 (PNG + SVG sumber) |
| `template_desain` | Template feed 1080×1080 ×3 varian + story 1080×1920 ×2 (PNG + SVG) |

Menambah lini baru = menulis satu kelas `LineRecipe` (plug-in), tanpa mengubah orkestrator.

## Panel Admin (Cloudflare Worker)

`https://gawesorang-admin.palm-price.workers.dev` — login admin + konsol kendali:
status pabrik, tombol "Jalankan Siklus" (dispatch GitHub Actions), pantau run,
rekap evaluasi. Sesi cookie HMAC-SHA256 (8 jam), rate-limit login, CSP ketat.
Sumber: `cloudflare/worker.js`; konfigurasi: `wrangler.toml` (root);
panduan deploy: `cloudflare/README-deploy.md`; uji: `cloudflare/test_worker.py` (12/12).

## Dashboard

`docs/index.html` — skema **purple haze + gold + biru malam**, responsif penuh (375px → desktop), membaca `snapshot.json`, `manifest.json`, dan galeri. Aktif otomatis begitu GitHub Pages dinyalakan.

## Mengoperasikan

```bash
python -m gawesorang cycle     # satu siklus penuh (AI aktif jika GITHUB_TOKEN ada)
python -m gawesorang status    # ringkasan tiket + rekap
python -m gawesorang approve <ticket>   # (mode assisted) setujui karya
```

Kebijakan sistem dikendalikan **ADMIN** lewat `policy.json` (mode, batch, lini aktif, model AI, gerbang persetujuan). Semua tindakan tercatat di `data/ledger.jsonl` — *kekuasaan penuh, keterlacakan penuh*.

## Struktur

```
gawesorang/            paket inti
  config.py            policy.json (panel ADMIN) + direktori
  models.py            dataclass tiket/brief/artefak/publikasi/rekap
  state.py             SQLite: tiket, rekap, event
  ledger.py            audit append-only
  rbac.py              peran: admin / orchestrator / worker
  ai.py                klien GitHub Models + fallback offline
  orchestrator.py      manajer siklus
  recipes/             plug-in lini konten (quote_card, design_template)
  workers/             4 worker tahap
tests/                 20 uji otomatis
docs/                  dashboard + galeri (GitHub Pages)
data/                  state.db + ledger.jsonl (di-commit tiap siklus)
.github/workflows/     autopilot terjadwal
```

## Lisensi

MIT — bebas dipakai dan dimodifikasi.
