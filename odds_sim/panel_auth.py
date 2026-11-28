"""Panel v2 (FastAPI) kimlik katmani — OIDC'nin Streamlit-native'den tasinmasi.

ADR-001 eylem 3 (2026-08-10): giris Streamlit'in st.login'inden FastAPI +
Authlib'e tasinir. KURALLAR security.py ile AYNIDIR ve karar noktalari
oradan okunur (role_for / admins_configured — tek kaynak):

- PANEL_AUTH_MODE varsayilani 'oidc'; 'disabled' YALNIZ
  PANEL_ALLOW_INSECURE_LOCAL=1 ile birlikte gecerlidir (yerel gelistirme /
  AppTest esdegeri). Baska deger = yapilandirma hatasi, istek reddedilir.
- PANEL_ADMIN_EMAILS bos ise panel KILITLIDIR: gecerli oturum bile veri
  ucu acamaz (fail-closed; security.py ile birebir).
- Izin listesinde olmayan OIDC kullanicisi oturum ACAMAZ; rol her istekte
  listeden YENIDEN turetilir — listeden cikarilan kullanicinin acik
  oturumu bir sonraki istekte duser.

Tarayiciya OIDC token'i verilmez (ADR-001 guvenlik bolumu): Google'dan
donen token sunucuda kalir ve SAKLANMAZ; oturum imzali cerezle tasinir,
cerezde yalniz e-posta + ad durur. Cerez varsayilani Secure'dur
(PANEL_COOKIE_SECURE=0 yalniz yerel http gelistirme icindir).

Sir kaynagi: once PANEL_OIDC_CLIENT_ID / PANEL_OIDC_CLIENT_SECRET /
PANEL_SESSION_SECRET ortam degiskenleri; yoksa mevcut
.streamlit/secrets.toml [auth] bolumu (client_id / client_secret /
cookie_secret) — gecis doneminde sunucuya YENI sir dagitimi gerekmez.

YOLLAR /api/auth/* ALTINDADIR — '/auth/*' KULLANILMAZ. Tarihsel sebep:
'/auth/login' ve '/auth/logout' v1 Streamlit'in KENDI giris/cikis uclariydi
(streamlit 1.59.2 starlette_auth_routes.py:58-59); Caddy'de '/auth/*' bu
servise verilseydi v1 girisi kirilirdi. v1 2026-09-02'de kaldirildi ve
'/auth/*' artik 404'tur; yol yine de /api/auth altinda kalir — tek '/api/*'
Caddy kurali yeter, tasimak yalniz Google Console'da yeni URI demektir.

DIKKAT: secrets.toml'daki redirect_uri Streamlit'in kendi callback'idir
ve BILEREK devralinmaz; v2'nin callback'i /api/auth/callback'tir ve
uretimde PANEL_OIDC_REDIRECT_URI ile ACIKCA verilir — istekten turetme
(url_for) Host basligina baglidir ve Google birebir eslesme ister.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import security

GOOGLE_METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"

# security.py'deki yerel-gelistirme kimliginin birebir karsiligi
LOCAL_IDENTITY = security.Identity(
    email="local-readiness@localhost", name="Local readiness", role="admin")

MSG_KILITLI = "Panel kilitli: PANEL_ADMIN_EMAILS yapilandirilmamis."
MSG_YETKISIZ = "Bu OIDC kullanicisinin Odds Simulator icin yetkisi yok."
MSG_DISABLED = ("Kimlik dogrulama devre disi birakilamaz. Yalniz loopback "
                "gelistirme icin PANEL_ALLOW_INSECURE_LOCAL=1 acikca "
                "ayarlanabilir.")
MSG_MODE = ("PANEL_AUTH_MODE yalnizca 'oidc' veya guvenli yerel testte "
            "'disabled' olabilir.")
MSG_REDIRECT = ("PANEL_OIDC_REDIRECT_URI ayarlanmamis: uretimde callback "
                "adresi istekten TURETILMEZ (Host basligina bagli olur; "
                "Google birebir eslesme ister).")


@dataclass(frozen=True)
class AuthConfig:
    client_id: str | None
    client_secret: str | None
    server_metadata_url: str
    redirect_uri: str | None
    session_secret: str | None
    cookie_secure: bool
    # Oturum sirrinin NEREDEN geldigi: "env" | "secrets" | None (yok).
    # Deger DEGIL yalnizca kaynak; saglik ucu bunu bildirir cunku sir hic
    # yoksa create_app gecici anahtar uretir ve oturumlar HER restart'ta
    # sessizce duser — kullaniciya "surekli cikis yapiyorum" olarak yansir.
    session_secret_kaynak: str | None = None

    @property
    def oidc_ready(self) -> bool:
        return bool(self.client_id and self.client_secret and self.session_secret)


def _streamlit_auth_secrets() -> dict:
    """Mevcut .streamlit/secrets.toml [auth] bolumu (varsa) — gecis donemi
    sir kaynagi. Okunamayan/eksik dosya sessizce bos doner; fail-closed
    davranisi yapilandirma yoklugunda zaten devrededir."""
    override = os.environ.get("PANEL_SECRETS_TOML")
    adaylar = ([Path(override)] if override else
               [Path(".streamlit/secrets.toml"),
                Path.home() / ".streamlit" / "secrets.toml"])
    for aday in adaylar:
        try:
            with open(aday, "rb") as f:
                data = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            continue
        auth = data.get("auth")
        if isinstance(auth, dict):
            return auth
    return {}


def load_config() -> AuthConfig:
    sec = _streamlit_auth_secrets()
    env_sir = os.environ.get("PANEL_SESSION_SECRET")
    kaynak = "env" if env_sir else ("secrets" if sec.get("cookie_secret") else None)
    return AuthConfig(
        client_id=os.environ.get("PANEL_OIDC_CLIENT_ID") or sec.get("client_id"),
        client_secret=(os.environ.get("PANEL_OIDC_CLIENT_SECRET")
                       or sec.get("client_secret")),
        server_metadata_url=(os.environ.get("PANEL_OIDC_METADATA_URL")
                             or sec.get("server_metadata_url")
                             or GOOGLE_METADATA_URL),
        # secrets.toml'daki redirect_uri BILEREK okunmaz (Streamlit'in
        # callback'i) — v2 icin ya acik env ya da istekten turetme.
        redirect_uri=os.environ.get("PANEL_OIDC_REDIRECT_URI") or None,
        session_secret=env_sir or sec.get("cookie_secret"),
        cookie_secure=os.environ.get("PANEL_COOKIE_SECURE", "1") != "0",
        session_secret_kaynak=kaynak,
    )


def create_oauth(cfg: AuthConfig) -> OAuth:
    oauth = OAuth()
    oauth.register(
        name="google",
        client_id=cfg.client_id,
        client_secret=cfg.client_secret,
        server_metadata_url=cfg.server_metadata_url,
        # PKCE S256 gizli istemcide de derinlemesine savunmadir (yetkilendirme
        # kodu enjeksiyonunu kapatir). Google'in bu istemci icin S256'yi kabul
        # ettigi ZATEN kanitli: streamlit 1.59.2 ayni client_id ile S256
        # zorluyor ve v1 canlida calisiyor.
        client_kwargs={"scope": "openid email profile",
                       "code_challenge_method": "S256"},
    )
    return oauth


def _auth_mode() -> str:
    return os.environ.get("PANEL_AUTH_MODE", "oidc").strip().lower()


def _mode_gate() -> security.Identity | None:
    """Ortak on-kontrol: disabled/oidc modu + kilit. Yerel bypass kimligi
    doner; oidc modunda None doner ve cagiran oturuma bakar."""
    mode = _auth_mode()
    if mode == "disabled":
        if os.environ.get("PANEL_ALLOW_INSECURE_LOCAL") != "1":
            raise HTTPException(status_code=403, detail=MSG_DISABLED)
        return LOCAL_IDENTITY
    if mode != "oidc":
        raise HTTPException(status_code=500, detail=MSG_MODE)
    if not security.admins_configured():
        raise HTTPException(status_code=503, detail=MSG_KILITLI)
    return None


def current_identity(request: Request) -> security.Identity:
    """FastAPI bagimliligi: istegin kimligi (fail-closed).

    401 = oturum yok (SPA giris ekranina duser), 403 = oturum var ama izin
    listesinde degil (oturum temizlenir), 503 = panel kilitli.
    """
    bypass = _mode_gate()
    if bypass is not None:
        return bypass
    oturum = request.session.get("kimlik")
    if not isinstance(oturum, dict):
        raise HTTPException(status_code=401, detail="giris-gerekli")
    email = str(oturum.get("email", ""))
    role = security.role_for(email)
    if role is None:
        request.session.clear()
        raise HTTPException(status_code=403, detail=MSG_YETKISIZ)
    return security.Identity(
        email=email.strip().casefold(),
        name=str(oturum.get("name") or email),
        role=role,
    )


def require_admin(identity: security.Identity) -> security.Identity:
    if not identity.is_admin:
        raise HTTPException(status_code=403, detail="Bu islem admin rolu gerektirir.")
    return identity


def create_auth_router() -> APIRouter:
    """/api/auth/* uclari (bkz. modul docstring'i: '/auth/*' Streamlit'indir).

    OAuth istemcisi app.state.oauth'tan okunur ki testler token degisimini
    gercek akis uzerinden taklit edebilsin.
    """
    router = APIRouter()

    @router.get("/api/auth/giris")
    async def giris(request: Request):
        bypass = _mode_gate()
        if bypass is not None:
            return RedirectResponse("/v2/", status_code=302)
        cfg: AuthConfig = request.app.state.auth_cfg
        if not cfg.oidc_ready:
            raise HTTPException(
                status_code=503,
                detail="OIDC yapilandirilmamis: PANEL_OIDC_CLIENT_ID/SECRET "
                       "ve PANEL_SESSION_SECRET (veya secrets.toml [auth]) gerekli.")
        redirect_uri = cfg.redirect_uri
        if not redirect_uri:
            # URETIMDE TURETME YOK: url_for scheme+Host basligindan uretir,
            # yani ters vekil arkasinda yanlis bir URI cikabilir. Google
            # kayitsiz URI'yi reddeder (token calinmaz) ama ariza "neden
            # giremiyorum" diye teshis edilemez hale gelir. Yerel http
            # gelistirmede (PANEL_COOKIE_SECURE=0) turetme serbesttir.
            if cfg.cookie_secure:
                raise HTTPException(status_code=503, detail=MSG_REDIRECT)
            redirect_uri = str(request.url_for("auth_callback"))
        oauth: OAuth = request.app.state.oauth
        return await oauth.google.authorize_redirect(request, redirect_uri)

    @router.get("/api/auth/callback", name="auth_callback")
    async def auth_callback(request: Request):
        bypass = _mode_gate()
        if bypass is not None:
            return RedirectResponse("/v2/", status_code=302)
        oauth: OAuth = request.app.state.oauth
        token = await oauth.google.authorize_access_token(request)
        userinfo = token.get("userinfo") or {}
        email = str(userinfo.get("email") or "").strip()
        # email_verified acikca True olmali: dogrulanmamis e-posta iddiasi
        # izin listesi kararina giremez (Google hesaplarinda her zaman
        # dogrulanmistir; alan yoksa reddetmek fail-closed olandir).
        if (not email or userinfo.get("email_verified") is not True
                or security.role_for(email) is None):
            request.session.clear()
            raise HTTPException(status_code=403, detail=MSG_YETKISIZ)
        request.session.clear()  # oturum sabitleme onlemi: eski durum tasinmaz
        request.session["kimlik"] = {
            "email": email.casefold(),
            "name": str(userinfo.get("name") or email),
        }
        return RedirectResponse("/v2/", status_code=302)

    @router.post("/api/auth/cikis")
    async def cikis(request: Request):
        request.session.clear()
        return {"ok": True}

    return router
