"""Worker = petugas tahap. Dasar bersama semua worker."""

from typing import Optional


class Worker:
    """Semua worker mewarisi kelas ini.

    Worker hanya boleh:
      - membaca/memperbarui tiket yang sedang digarapnya,
      - mencatat hasil kerja ke ledger (audit),
      - membaca rekap.
    Worker tidak menyentuh policy (kebijakan milik ADMIN).
    """

    name = "worker.base"

    def __init__(self, policy, state, ledger, rbac):
        self.policy = policy
        self.state = state
        self.ledger = ledger
        self.rbac = rbac

    def log(self, action: str, subject: str = "", result: str = "ok",
            detail: Optional[dict] = None) -> None:
        self.ledger.log(actor=self.name, action=action, subject=subject,
                         result=result, detail=detail or {})
