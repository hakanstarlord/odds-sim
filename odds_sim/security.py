"""Panel authentication and authorization policy.

The production default is fail-closed OIDC (panel_auth).  A local bypass
exists only when two explicit environment variables are set; it is intended
for the readiness canary (TestClient) and loopback-only development, never
for the deployed service.  The Streamlit login helper was removed on
2026-09-02 together with the v1 panel; the allow-list decision below is the
single source both surfaces used to share.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Identity:
    email: str
    name: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def _emails(name: str) -> set[str]:
    return {
        value.strip().casefold()
        for value in os.environ.get(name, "").split(",")
        if value.strip()
    }


def role_for(email: str) -> str | None:
    """Izin listesi karari (admin > viewer > None) — TEK kaynak.

    /v2 API (panel_auth.current_identity) karari buradan alir; v1 Streamlit
    girisi de ayni kaynagi kullaniyordu (ADR-001 — 2026-09-02'de kalkti).
    Rol her cagride ortamdan yeniden turetilir — listeden cikarilan
    kullanicinin acik oturumu da bir sonraki istekte duser.
    """
    e = (email or "").strip().casefold()
    if not e:
        return None
    if e in _emails("PANEL_ADMIN_EMAILS"):
        return "admin"
    if e in _emails("PANEL_VIEWER_EMAILS"):
        return "viewer"
    return None


def admins_configured() -> bool:
    """PANEL_ADMIN_EMAILS bos ise panel KILITLIDIR (fail-closed)."""
    return bool(_emails("PANEL_ADMIN_EMAILS"))


def require_admin(identity: Identity) -> None:
    if not identity.is_admin:
        raise PermissionError("Bu islem admin rolu gerektirir.")
