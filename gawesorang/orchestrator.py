"""Orkestrator — manajer sistem.

Satu siklus (cycle):
  1. INISIASI: baca rekap terakhir -> hindari tema basi,
     pesan n brief baru per lini (Pre-Produksi)
  2. DISPATCH: tiap tiket -> Produksi -> (gerbang) -> Publikasi
  3. EVALUASI: rekap baru + usulan keputusan untuk siklus berikutnya
  4. SNAPSHOT: docs/snapshot.json untuk dashboard (GitHub Pages)
"""

import json
import os
from typing import Dict, List, Optional

from . import models
from .config import Policy, docs_dir
from .ledger import Ledger
from .rbac import RBAC
from .state import StateDB
from .workers import (
    PreProductionWorker, ProductionWorker,
    PublicationWorker, EvaluationWorker)


class Orchestrator:

    ACTOR = "orchestrator"

    def __init__(self, policy: Policy, state: StateDB,
                 ledger: Ledger, rbac: RBAC):
        self.policy = policy
        self.state = state
        self.ledger = ledger
        self.rbac = rbac

    # ------------------------------------------------ ----------
    def cycle(self, lines: Optional[List[str]] = None) -> Dict:
        self.rbac.require(self.ACTOR, "worker.dispatch")
        self.state.add_event("cycle.start", worker=self.ACTOR)
        self.ledger.log(actor=self.ACTOR, action="cycle.start",
                        result="mulai")

        active = [ln for ln in (lines or self.policy.get("lines", []))]
        batch = int(self.policy.get("orchestrator.batch_size", 2))
        gate = self.policy.get("orchestrator.approval_gate")

        # ---- 1. inisiasi: pre-produksi per lini ----
        avoid = self._avoid_themes()
        wp = PreProductionWorker(self.policy, self.state, self.ledger, self.rbac)
        created: List[models.Ticket] = []
        for ln in active:
            if not self.policy.get(f"workers.preproduction.enabled", True):
                continue
            created += wp.run(ln, n=batch, avoid_themes=avoid.get(ln))
        self.ledger.log(actor=self.ACTOR, action="initiate",
                        result="ok", detail={"tiket": [t.id for t in created]})

        # ---- 2. dispatch: produksi -> publikasi ----
        wprod = ProductionWorker(self.policy, self.state, self.ledger, self.rbac)
        wpub = PublicationWorker(self.policy, self.state, self.ledger, self.rbac)
        published, waiting, failed = 0, 0, 0
        for t in created:
            t = self.state.get_ticket(t.id)
            if t.status != models.STATUS_BRIEFED:
                failed += 1
                continue
            art = wprod.run(t)
            if art is None:
                failed += 1
                continue
            t = self.state.get_ticket(t.id)
            if gate and t.status == models.STATUS_PRODUCED:
                t.note = "menunggu persetujuan admin"
                t.updated_at = models._now()
                self.state.upsert_ticket(t)
                waiting += 1
                continue
            pub = wpub.run(t)
            if pub is None:
                failed += 1
            else:
                published += 1
        self.ledger.log(
            actor=self.ACTOR, action="dispatch", result="ok",
            detail={"terbit": published, "tunda": waiting, "gagal": failed})

        # ---- 3. evaluasi ----
        wev = EvaluationWorker(self.policy, self.state, self.ledger, self.rbac)
        recap = wev.run()
        if recap:
            self.ledger.log(
                actor=self.ACTOR, action="recap", subject=recap.id,
                result="ok", detail={"usulan": recap.proposals})

        # ---- 4. snapshot untuk dashboard ----
        snap = self.write_snapshot()
        self.state.add_event("cycle.end", worker=self.ACTOR,
                              detail={"published": published})
        self.ledger.log(actor=self.ACTOR, action="cycle.end", result="ok",
                        detail={"terbit": published, "menunggu": waiting,
                                "gagal": failed, "tiket": len(created)})
        return {
            "created": len(created), "published": published,
            "waiting": waiting, "failed": failed,
            "recap_id": recap.id if recap else None,
            "proposals": recap.proposals if recap else [],
            "snapshot": snap,
        }

    # ------------------------------------------------ ----------
    def _avoid_themes(self) -> Dict[str, List[str]]:
        """Tema terakhir per lini dari rekap terakhir (anti-repetisi)."""
        out: Dict[str, List[str]] = {}
        r = self.state.latest_recap()
        if not r:
            return out
        horizon_h = r.horizon_h
        import datetime
        cutoff = (datetime.datetime.now(datetime.timezone.utc) -
                  datetime.timedelta(hours=horizon_h)).strftime(
                      "%Y-%m-%dT%H:%M:%SZ")
        for ln in self.policy.get("lines", []):
            themes = []
            for t in self.state.tickets_by_line(ln):
                if t.brief and t.brief.get("theme") and t.updated_at >= cutoff:
                    themes.append(str(t.brief["theme"]).lower())
            out[ln] = themes[-5:]
        return out

    # ------------------------------------------------ ----------
    def write_snapshot(self) -> Dict:
        """Tulis docs/snapshot.json — sumber data dashboard."""
        tickets = self.state.all_tickets()
        recap = self.state.latest_recap()
        by_line: Dict[str, Dict] = {}
        for t in tickets:
            li = by_line.setdefault(t.line, {
                "total": 0, "published": 0, "failed": 0,
                "evaluated": 0, "avg_score": 0.0})
            li["total"] += 1
            if t.status == models.STATUS_PUBLISHED:
                li["published"] += 1
            elif t.status == models.STATUS_EVALUATED:
                li["evaluated"] += 1
                li["avg_score"] = t.score
            elif t.status == models.STATUS_FAILED:
                li["failed"] += 1
        # ringkas tiap tiket untuk papan konsol admin
        ticket_rows = []
        for t in tickets:
            brief = (t.brief or {}) if isinstance(t.brief, dict) else {}
            pub = (t.publication or {}) if isinstance(t.publication, dict) else {}
            art = (t.artifact or {}) if isinstance(t.artifact, dict) else {}
            files = art.get("files") or []
            ticket_rows.append({
                "id": t.id, "line": t.line, "status": t.status,
                "created_at": t.created_at, "updated_at": t.updated_at,
                "title": brief.get("title", ""), "theme": brief.get("theme", ""),
                "recipe": brief.get("recipe", ""),
                "keywords": brief.get("keywords", []),
                "files": [f.get("path", "") for f in files
                          if isinstance(f, dict)],
                "url": pub.get("url", ""),
                "score": t.score, "note": t.note,
            })

        snap = {
            "generated_at": models._now(),
            "policy_mode": self.policy.get("orchestrator.mode"),
            "totals": {
                "tickets": len(tickets),
                "published": sum(1 for t in tickets
                                 if t.status in (models.STATUS_PUBLISHED,
                                                 models.STATUS_EVALUATED)),
                "failed": sum(1 for t in tickets
                              if t.status == models.STATUS_FAILED),
            },
            "by_line": by_line,
            "tickets": ticket_rows,
            "policy": {
                "mode": self.policy.get("orchestrator.mode"),
                "batch_size": self.policy.get("orchestrator.batch_size"),
                "approval_gate": self.policy.get("orchestrator.approval_gate"),
                "lines": self.policy.get("lines", []),
                "workers": self.policy.get("workers", {}),
                "roles": self.policy.get("roles", {}),
                "models": {
                    "primary": self.policy.get("ai.primary_model", ""),
                    "fallbacks": self.policy.get("ai.fallback_models", []),
                },
            },
            "latest_recap": recap.to_dict() if recap else None,
            "recent_ledger": self.ledger.entries(limit=12),
            "recent_events": self.state.recent_events(12),
        }
        os.makedirs(docs_dir(), exist_ok=True)
        path = os.path.join(docs_dir(), "snapshot.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=2, ensure_ascii=False)
        return snap

    # ------------------------------------------------ ----------
    def approve(self, ticket_id: str) -> bool:
        """Gerbang manual (mode assisted): terbitkan tiket PRODUCED."""
        self.rbac.require(self.ACTOR, "ticket.update")
        t = self.state.get_ticket(ticket_id)
        if not t or t.status != models.STATUS_PRODUCED:
            return False
        wpub = PublicationWorker(self.policy, self.state, self.ledger, self.rbac)
        return wpub.run(t) is not None
