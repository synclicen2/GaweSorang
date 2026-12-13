"""Uji Fase 1: core — models, state, ledger, rbac, config."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gawesorang import models
from gawesorang.config import Policy, DEFAULT_POLICY
from gawesorang.state import StateDB
from gawesorang.ledger import Ledger
from gawesorang.rbac import RBAC, AccessDenied


class TestModels(unittest.TestCase):
    def test_brief_roundtrip(self):
        b = models.Brief(ticket="t1", line="kartu_kutipan", title="Ujian",
                          theme="disiplin", keywords=["disiplin"],
                          palette={"bg": "#1a1033"})
        d = b.to_dict()
        b2 = models.Brief.from_dict(d)
        self.assertEqual(b2.title, "Ujian")
        self.assertEqual(b2.palette["bg"], "#1a1033")

    def test_ticket_statuses(self):
        self.assertIn(models.STATUS_PLANNED, models.ALL_STATUSES)
        self.assertIn(models.STATUS_EVALUATED, models.ALL_STATUSES)


class TestState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = StateDB(path=os.path.join(self.tmp.name, "state.db"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _ticket(self, tid="T001", status=models.STATUS_PLANNED):
        return models.Ticket(id=tid, line="kartu_kutipan", status=status)

    def test_ticket_lifecycle(self):
        t = self._ticket()
        t.brief = models.Brief(ticket=t.id, line=t.line,
                                title="X", theme="uji").to_dict()
        self.db.upsert_ticket(t)
        got = self.db.get_ticket("T001")
        self.assertEqual(got.status, models.STATUS_PLANNED)
        self.assertEqual(got.brief["title"], "X")

        got.status = models.STATUS_PUBLISHED
        got.score = 88.5
        self.db.upsert_ticket(got)
        got2 = self.db.get_ticket("T001")
        self.assertEqual(got2.status, models.STATUS_PUBLISHED)
        self.assertEqual(got2.score, 88.5)
        self.assertEqual(self.db.count_tickets(models.STATUS_PUBLISHED), 1)

    def test_events_and_recap(self):
        self.db.add_event("dispatch", ticket="T001", worker="worker.produksi")
        evs = self.db.recent_events(5)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["kind"], "dispatch")

        r = models.Recap(id="R001", horizon_h=12,
                         totals={"published": 2},
                         insights=["ok"], proposals=["naikkan batch"])
        self.db.save_recap(r)
        lr = self.db.latest_recap()
        self.assertEqual(lr.id, "R001")
        self.assertEqual(lr.proposals[0], "naikkan batch")


class TestLedger(unittest.TestCase):
    def test_append_and_read(self):
        with tempfile.TemporaryDirectory() as d:
            led = Ledger(path=os.path.join(d, "ledger.jsonl"))
            led.log(actor="orchestrator", action="dispatch",
                    subject="T001", result="ok")
            led.log(actor="worker.produksi", action="produce",
                    subject="T001", result="ok")
            es = led.entries(limit=10)
            self.assertEqual(len(es), 2)
            self.assertEqual(led.size(), 2)
            only = led.entries(limit=10, actor="worker.produksi")
            self.assertEqual(len(only), 1)


class TestRBAC(unittest.TestCase):
    def test_permissions(self):
        p = Policy()
        p.data["policy.test"] = True
        try:
            rb = RBAC(p)
            self.assertTrue(rb.allowed("admin", "anything.at.all"))
            self.assertTrue(rb.allowed("orchestrator", "ticket.create"))
            self.assertFalse(rb.allowed("orchestrator", "policy.write"))
            with self.assertRaises(AccessDenied):
                rb.require("worker", "ticket.create")
            self.assertEqual(rb.role_of("worker.produksi"), "worker")
            self.assertEqual(rb.role_of("admin-name"), "orchestrator")
        finally:
            p.data.pop("policy.test", None)

    def test_role_of_admin(self):
        p = Policy()
        p.data["policy.test"] = True
        try:
            rb = RBAC(p)
            admin = p.get("admin")
            self.assertEqual(rb.role_of(admin), "admin")
        finally:
            p.data.pop("policy.test", None)


class TestConfig(unittest.TestCase):
    def test_policy_load_and_get(self):
        p = Policy()
        self.assertTrue(p.get("orchestrator.batch_size", 0) >= 1)
        self.assertIn("kartu_kutipan", p.get("lines"))
        self.assertEqual(p.get("ai.base_url"),
                         "https://models.github.ai/inference")
        # get dotted dengan default
        self.assertEqual(p.get("tidak.ada", "fallback"), "fallback")


if __name__ == "__main__":
    unittest.main(verbosity=2)
