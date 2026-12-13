#!/usr/bin/env python3
"""Menyiapkan nilai secret Worker GaweSorang Admin.

Menghasilkan password admin acaku (atau pakai --password), lalu
menghitung salt+sha256 dan mencetak perintah `wrangler secret put ...`
yang siap dijalankan. Password TIDAK dicetak ke berkas mana pun di repo.

Pemakaian:
  python3 gen_secrets.py                 # password acak 16 karakter
  python3 gen_secrets.py --password ABC  # pakai password sendiri
  python3 gen_secrets.py --json          # keluarkan JSON (untuk skrip)
"""

import argparse
import hashlib
import json
import secrets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--password", help="password pilihan (default: acak)")
    ap.add_argument("--json", action="store_true",
                    help="keluarkan JSON bukan teks")
    args = ap.parse_args()

    password = args.password or secrets.token_urlsafe(12)[:16]
    salt = secrets.token_hex(16)
    session_secret = secrets.token_hex(32)
    digest = hashlib.sha256((salt + password).encode()).hexdigest()

    data = {
        "ADMIN_PASSWORD_SHA256": digest,
        "ADMIN_PASSWORD_SALT": salt,
        "SESSION_SECRET": session_secret,
        "password": password,  # hanya untuk ditampilkan ke user
    }
    if args.json:
        print(json.dumps(data))
        return

    print("=" * 62)
    print("KREDENSIAL ADMIN GAWESORANG")
    print("=" * 62)
    print()
    print(f"  Password admin  : {password}")
    print(f"  (catat sekarang; password ini tidak disimpan di repo)")
    print()
    print("Jalankan perintah berikut dari direktori cloudflare/ "
          "(wrangler versi 4+):")
    print()
    for k in ("ADMIN_PASSWORD_SHA256", "ADMIN_PASSWORD_SALT",
              "SESSION_SECRET"):
        v = data[k]
        print(f'  echo "{v}" | wrangler secret put {k}')
    print()
    print("Lalu deploy:")
    print("  wrangler deploy")
    print("=" * 62)


if __name__ == "__main__":
    main()
