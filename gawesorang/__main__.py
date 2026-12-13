"""CLI GaweSorang: python -m gawesorang <perintah>.

  cycle    jalankan satu siklus penuh (inisiasi->produksi->publikasi->evaluasi)
  status   ringkasan tiket & rekap terakhir
  approve  (mode assisted) setujui tiket yang menunggu persetujuan
"""

import json
import sys

from .config import Policy
from .ledger import Ledger
from .rbac import RBAC
from .state import StateDB
from .orchestrator import Orchestrator


def _boot():
    policy = Policy()
    state = StateDB()
    ledger = Ledger()
    rbac = RBAC(policy)
    return policy, state, ledger, rbac


def cmd_cycle(args):
    policy, state, ledger, rbac = _boot()
    orch = Orchestrator(policy, state, ledger, rbac)
    lines = args.lines.split(",") if args.lines else None
    out = orch.cycle(lines=lines)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    state.close()


def cmd_status(args):
    policy, state, ledger, rbac = _boot()
    from . import models
    tickets = state.all_tickets()
    recap = state.latest_recap()
    print(f"Mode        : {policy.get('orchestrator.mode')}")
    print(f"Tiket total : {len(tickets)}")
    for st in models.ALL_STATUSES:
        n = sum(1 for t in tickets if t.status == st)
        if n:
            print(f"  - {st:10s}: {n}")
    if recap:
        print(f"Rekap       : {recap.id} ({recap.at})")
        for i in recap.insights:
            print(f"  * {i}")
        for p in recap.proposals:
            print(f"  > usulan: {p}")
    print(f"Ledger      : {ledger.size()} entri")
    state.close()


def cmd_approve(args):
    policy, state, ledger, rbac = _boot()
    orch = Orchestrator(policy, state, ledger, rbac)
    ok = orch.approve(args.ticket)
    print("OK" if ok else "GAGAL: tiket tidak ditemukan/bukan PRODUCED")
    state.close()
    sys.exit(0 if ok else 1)


def cmd_rebuild(args):
    """Bangun ulang docs/manifest.json + snapshot.json dari state.db.

    Pemulihan admin: manifest bisa dibangun ulang kapan pun karena
    sumber kebenaran (tiket + brief + artefak) tersimpan di state.
    """
    policy, state, ledger, rbac = _boot()
    from . import models
    from .recipes import get as get_recipe
    from .workers.publication import _rel_to_docs
    import os
    from .config import docs_dir

    items = []
    for t in state.all_tickets():
        if t.status not in (models.STATUS_PUBLISHED, models.STATUS_EVALUATED):
            continue
        if not (t.brief and t.artifact):
            continue
        brief = models.Brief.from_dict(t.brief)
        art = models.Artifact.from_dict(t.artifact)
        # lewati tiket yang berkasnya sudah tidak ada di galeri
        if not all(os.path.exists(os.path.join(docs_dir(),
                                               _rel_to_docs(f["path"])))
                   for f in art.files):
            continue
        entry = get_recipe(t.line).summary(brief, art)
        entry["ticket"] = t.id
        entry["published_at"] = (t.publication or {}).get(
            "published_at", t.updated_at)
        entry["files"] = [_rel_to_docs(f["path"]) for f in art.files]
        if entry.get("image"):
            entry["image"] = _rel_to_docs(entry["image"])
        items.append(entry)
    items.sort(key=lambda x: x.get("published_at", ""))

    import json
    from .config import docs_dir as _d
    os.makedirs(_d(), exist_ok=True)
    with open(os.path.join(_d(), "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"items": items}, f, indent=2, ensure_ascii=False)

    orch = Orchestrator(policy, state, ledger, rbac)
    orch.write_snapshot()
    print(f"rebuild selesai: {len(items)} entri manifest dipulihkan")
    state.close()


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="gawesorang")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("cycle", help="jalankan satu siklus penuh")
    c.add_argument("--lines", help="lini aktif dipisah koma "
                    "(default: semua di policy)")
    c.set_defaults(fn=cmd_cycle)

    s = sub.add_parser("status", help="ringkasan sistem")
    s.set_defaults(fn=cmd_status)

    a = sub.add_parser("approve", help="setujui tiket menunggu (assisted)")
    a.add_argument("ticket")
    a.set_defaults(fn=cmd_approve)

    rb = sub.add_parser("rebuild",
                        help="pulihkan manifest+snapshot dari state.db")
    rb.set_defaults(fn=cmd_rebuild)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
