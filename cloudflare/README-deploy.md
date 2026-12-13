# Deploy Worker Admin GaweSorang ke Cloudflare

Worker ini adalah **panel kendali admin** pabrik konten GaweSorang:
halaman login + konsol (status pabrik, jalankan siklus, pantau run Actions).

## Alur cepat (wrangler 4+)

```bash
cd cloudflare
python3 gen_secrets.py            # 1. buat kredensial (password + secret)
npm i -g wrangler@latest          # 2. pasang wrangler
wrangler login                    # 3. izinkan lewat browser (sekali)
echo "<ADMIN_PASSWORD_SHA256>" | wrangler secret put ADMIN_PASSWORD_SHA256
echo "<ADMIN_PASSWORD_SALT>"    | wrangler secret put ADMIN_PASSWORD_SALT
echo "<SESSION_SECRET>"         | wrangler secret put SESSION_SECRET
echo "<GITHUB_TOKEN>"           | wrangler secret put GITHUB_TOKEN
wrangler deploy                   # 4. deploy -> dapat URL *.workers.dev
```

`gen_secrets.py` mencetak perintah lengkap dengan nilai yang sudah
dihitung — tinggal salin-tempel.

## Secret

| Nama | Isi |
|---|---|
| `ADMIN_PASSWORD_SHA256` | sha256hex(SALT + password) — dari `gen_secrets.py` |
| `ADMIN_PASSWORD_SALT` | salt hex acak — dari `gen_secrets.py` |
| `SESSION_SECRET` | kunci acak 64 hex — dari `gen_secrets.py` |
| `GITHUB_TOKEN` | PAT GitHub scope **Actions:write** (untuk tombol "Jalankan Siklus") |

## Uji lokal tanpa akun Cloudflare

```bash
npx wrangler dev --local --port 8787   # set env di .dev.vars (lihat bawah)
```

`.dev.vars` (jangan di-commit; sudah masuk .gitignore):

```
ADMIN_PASSWORD_SHA256=<dari gen_secrets>
ADMIN_PASSWORD_SALT=<dari gen_secrets>
SESSION_SECRET=<dari gen_secrets>
GITHUB_TOKEN=<PAT Actions>
```

Buka http://127.0.0.1:8787 — uji login, konsol, dan tombol siklus.

## Halaman

| Path | Fungsi |
|---|---|
| `/` | login admin (rate-limit 5 percobaan / 15 menit, lock 15 menit) |
| `/console` | konsol: status, aksi, run Actions, rekap evaluasi |
| `/healthz` | cek hidup publik |
| `/api/login` `/api/logout` `/api/status` `/api/runs` `/api/run` | endpoint JSON |

Sesi: cookie `gs_sess` HttpOnly+Secure+SameSite=Strict, HMAC-SHA256,
umur 8 jam. Tanpa dependensi eksternal; CSP ketat.
