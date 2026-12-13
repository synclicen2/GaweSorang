"""RBAC — batas wewenang per peran.

Admin  : semua izin ('*').
Orkestrator (manajer): menjalankan siklus, memanggil worker,
                        membaca rekap; tidak mengubah kebijakan.
Worker : hanya tiket miliknya; tidak menyentuh kebijakan/kredensial.
"""

from typing import List, Optional


class AccessDenied(Exception):
    pass


class RBAC:
    """Cek izin berdasarkan policy.roles."""

    def __init__(self, policy):
        self.policy = policy

    def permissions(self, role: str) -> List[str]:
        roles = self.policy.get("roles", {}) or {}
        return list(roles.get(role, []))

    def allowed(self, role: str, action: str) -> bool:
        perms = self.permissions(role)
        return "*" in perms or action in perms

    def require(self, role: str, action: str) -> None:
        if not self.allowed(role, action):
            raise AccessDenied(
                f"peran '{role}' tidak diizinkan melakukan '{action}'")

    # peran default untuk aktor sistem
    ROLE_ORCHESTRATOR = "orchestrator"
    ROLE_WORKER = "worker"
    ROLE_ADMIN = "admin"

    def role_of(self, actor: str) -> str:
        if actor == self.policy.get("admin", ""):
            return self.ROLE_ADMIN
        if actor.startswith("worker."):
            return self.ROLE_WORKER
        return self.ROLE_ORCHESTRATOR
