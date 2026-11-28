"""Panel v2 API (FastAPI) — kimlik + uc testleri (ADR-001).

test_security_controls.py'nin v2 esdegeri: fail-closed kurallar Streamlit
tarafiyla AYNI kaynaktan (security.role_for/admins_configured) geldigi
icin burada API yuzeyinden dogrulanir. Veri uclari panel.py sorgu
katmanini kullanir; O-03/Y-01 semantigi API yanitinda da gecerli olmali.
"""

import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from odds_sim import butce, db, fmt, kart_model, panel_api
from odds_sim.model import model_name

# Acik kopyada damitilmis akis dosyasi yoktur (ucuncu taraf oran verisi);
# gercek akisi VARSAYILAN yoldan okuyan testler o durumda atlanir.
_AKIS_GEREKLI = pytest.mark.skipif(
    not butce.STREAM_PATH.exists(),
    reason="backtest_stream.csv acik kopyada yok; 'butce-sim --yenile' ile uretilir")

F = "%Y-%m-%dT%H:%M:%SZ"


def _seed(c):
    """Bir gelecek mac (tam tahmin seti) + bir baslamis mac + bayat etiket."""
    now = datetime.now(timezone.utc)
    gelecek = db.upsert_match(
        c, league="E0", match_date=(now + timedelta(hours=5)).strftime(F),
        home_team="Ev", away_team="Dep", status="scheduled", source="t")
    basladi = db.upsert_match(
        c, league="E0", match_date=(now - timedelta(hours=2)).strftime(F),
        home_team="Basladi", away_team="X", status="scheduled", source="t")
    et = model_name("E0")
    tahminler = [
        ("1x2", "H", 0.5), ("1x2", "D", 0.3), ("1x2", "A", 0.2),
        ("totals", "over2.5", 0.6), ("totals", "under2.5", 0.4),
        ("btts", "yes", 0.55),
        ("ht_1x2", "H", 0.42), ("ht_1x2", "D", 0.33), ("ht_1x2", "A", 0.25),
        ("corners", "over8.5", 0.7), ("corners", "over9.5", 0.55),
        ("corners", "over10.5", 0.4),
        ("cards", "over3.5", 0.62), ("cards", "over4.5", 0.44),
        ("ht_ft", "2/1", 0.04), ("ht_ft", "1/2", 0.03),
        ("ht_ft", "1/1", 0.35), ("ht_ft", "X/X", 0.2),
        ("ht_score", "2-2", 0.05), ("ht_score", "diger", 0.12),
    ]
    for mk, o, p in tahminler:
        db.upsert_prediction(c, gelecek, mk, o, p, et, "2026-08-15T06:00:00Z")
    db.upsert_prediction(c, basladi, "1x2", "H", 0.5, et, "2026-08-15T06:00:00Z")
    # bayat model etiketi tabloya girmemeli (Y-01)
    db.upsert_prediction(c, gelecek, "1x2", "H", 0.9, "dixon-coles-xi9.9",
                         "2026-08-15T06:00:00Z")
    c.commit()
    return gelecek, basladi


@pytest.fixture
def seeded_db(tmp_path):
    dbp = tmp_path / "api.db"
    c = db.connect(dbp)
    db.init_db(c)
    ids = _seed(c)
    c.close()
    return dbp, ids


@pytest.fixture
def api(seeded_db, monkeypatch):
    """Yerel bypass modunda istemci (veri uclarinin testi icin)."""
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    dbp, ids = seeded_db
    client = TestClient(panel_api.create_app(db_path=dbp))
    return client, ids


class _StubModel:
    teams = ["Ev", "Dep"]

    def score_matrix(self, h, a):
        return np.full((11, 11), 1 / 121.0)

    def predict(self, h, a):
        return {"home": 0.5, "draw": 0.3, "away": 0.2, "over25": 0.6,
                "under25": 0.4, "btts": 0.55, "lambda_home": 1.5,
                "lambda_away": 1.1, "w": 0.5}


@pytest.fixture(autouse=True)
def _stub_model(monkeypatch):
    """Detay ucu gercek fit istemesin: model kurulumu stub'lanir (gercek
    kurulum predict.build_live_model'dir ve kendi testleri var); onbellek
    de testler arasi sizmasin.

    Butce onbellegi ve akis memo'su da temizlenir: ikisi de SUREC omurlu
    ve temizlenmezse testler birbirinin bayat sonucunu okur (akis dosyasi
    yamalanan testler ozellikle)."""
    monkeypatch.setattr(panel_api, "_build_model",
                        lambda conn, lg: _StubModel())
    panel_api._MODEL_CACHE.clear()
    panel_api._BUTCE_CACHE.clear()
    panel_api._DEGER_CACHE.clear()
    panel_api._AKIS = None


# ---- kimlik: fail-closed kurallar ------------------------------------------

def test_saglik_kimlik_istemez_ama_db_ye_dokunur(seeded_db, monkeypatch):
    # Kanarya sozlesmesi: kimlik ISTEMEZ (panel kilitliyken bile 200) ama
    # DB'ye GERCEKTEN dokunur ve surum bildirir — "HTTP 200 ama uygulama
    # olu" (2026-08-08) ve "yeni SPA / eski API" korluklerini kapatir.
    monkeypatch.delenv("PANEL_AUTH_MODE", raising=False)
    monkeypatch.delenv("PANEL_ADMIN_EMAILS", raising=False)
    dbp, _ = seeded_db
    client = TestClient(panel_api.create_app(db_path=dbp))
    veri = client.get("/api/saglik").json()
    assert veri["ok"] is True
    assert veri["surum"] == panel_api.SURUM
    # sir kaynagi bildirilir, DEGERI asla
    assert veri["oturum_siri"] in ("env", "secrets", "gecici")
    assert not any("sir" in str(v).lower() and len(str(v)) > 30
                   for v in veri.values())


def test_saglik_oturum_siri_kaynagini_bildirir(seeded_db, tmp_path, monkeypatch):
    dbp, _ = seeded_db
    monkeypatch.setenv("PANEL_SECRETS_TOML", str(tmp_path / "yok.toml"))
    monkeypatch.delenv("PANEL_SESSION_SECRET", raising=False)
    c1 = TestClient(panel_api.create_app(db_path=dbp))
    assert c1.get("/api/saglik").json()["oturum_siri"] == "gecici"
    monkeypatch.setenv("PANEL_SESSION_SECRET", "s" * 32)
    c2 = TestClient(panel_api.create_app(db_path=dbp))
    assert c2.get("/api/saglik").json()["oturum_siri"] == "env"


def test_saglik_db_acilamazsa_kirmizi(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    # var olmayan DIZIN altinda DB: db.connect mkdir'i da yapamaz
    olmayan = tmp_path / "yok" / "alt"
    olmayan.parent.mkdir()
    olmayan.parent.chmod(0o500)          # POSIX'te yazilamaz; Windows'ta no-op
    client = TestClient(panel_api.create_app(db_path=olmayan / "x.db"),
                        raise_server_exceptions=False)
    r = client.get("/api/saglik")
    olmayan.parent.chmod(0o700)
    if r.status_code == 200:
        pytest.skip("dosya sistemi izinleri bu kontrolu desteklemiyor (Windows)")
    assert r.status_code >= 500


def test_veri_ucu_salt_okur(api):
    # query_only motorda da uygulanir: ileride yanlislikla eklenen bir yazim
    # sessizce gecmez. _conn'un verdigi baglantiyla dogrudan olculur.
    client, _ = api
    import sqlite3

    from odds_sim import db as dbmod
    dbp = client.app.state.db_path
    c = dbmod.connect(dbp)
    c.execute("PRAGMA query_only = ON")
    with pytest.raises(sqlite3.OperationalError):
        c.execute("INSERT INTO meta (key, value) VALUES ('x', 'y')")
    c.close()


def test_admin_listesi_yokken_panel_kilitli(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.delenv("PANEL_ADMIN_EMAILS", raising=False)
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    for yol in ("/api/me", "/api/ligler", "/api/auth/giris"):
        r = client.get(yol)
        assert r.status_code == 503, yol
        assert "kilitli" in r.json()["detail"]


def test_disabled_ikinci_bayrak_sart(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.delenv("PANEL_ALLOW_INSECURE_LOCAL", raising=False)
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    assert client.get("/api/me").status_code == 403
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    r = client.get("/api/me")
    assert r.status_code == 200 and r.json()["role"] == "admin"


def test_gecersiz_mode_reddedilir(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "acik")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"),
                        raise_server_exceptions=False)
    assert client.get("/api/me").status_code == 500


def test_oturumsuz_istek_401(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    r = client.get("/api/me")
    assert r.status_code == 401 and r.json()["detail"] == "giris-gerekli"


def test_oidc_yapilandirmasiz_giris_503(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    monkeypatch.delenv("PANEL_OIDC_CLIENT_ID", raising=False)
    monkeypatch.setenv("PANEL_SECRETS_TOML", str(tmp_path / "yok.toml"))
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    r = client.get("/api/auth/giris")
    assert r.status_code == 503 and "OIDC yapilandirilmamis" in r.json()["detail"]


# ---- kimlik: callback akisi (token degisimi taklit, akis gercek) -----------

def _oidc_client(tmp_path, monkeypatch, userinfo):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("PANEL_VIEWER_EMAILS", "reader@example.com")
    monkeypatch.setenv("PANEL_SESSION_SECRET", "s" * 32)
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    monkeypatch.setenv("PANEL_SECRETS_TOML", str(tmp_path / "yok.toml"))
    app = panel_api.create_app(db_path=tmp_path / "t.db")

    async def _sahte_token(request):
        return {"userinfo": userinfo}

    app.state.oauth.google.authorize_access_token = _sahte_token
    return TestClient(app, follow_redirects=False)


def test_callback_admin_oturum_acar_ve_rol_dogru(tmp_path, monkeypatch):
    client = _oidc_client(tmp_path, monkeypatch, {
        "email": "Admin@Example.com", "name": "Admin",
        "email_verified": True})
    r = client.get("/api/auth/callback")
    assert r.status_code == 302 and r.headers["location"] == "/v2/"
    me = client.get("/api/me").json()
    assert me == {"email": "admin@example.com", "name": "Admin",
                  "role": "admin"}


def test_callback_viewer_rolu(tmp_path, monkeypatch):
    client = _oidc_client(tmp_path, monkeypatch, {
        "email": "reader@example.com", "name": "R", "email_verified": True})
    client.get("/api/auth/callback")
    assert client.get("/api/me").json()["role"] == "viewer"


def test_callback_listede_olmayani_reddeder(tmp_path, monkeypatch):
    client = _oidc_client(tmp_path, monkeypatch, {
        "email": "yabanci@example.com", "name": "Y", "email_verified": True})
    assert client.get("/api/auth/callback").status_code == 403
    assert client.get("/api/me").status_code == 401  # oturum kurulmadi


def test_callback_dogrulanmamis_epostayi_reddeder(tmp_path, monkeypatch):
    client = _oidc_client(tmp_path, monkeypatch, {
        "email": "admin@example.com", "name": "A", "email_verified": False})
    assert client.get("/api/auth/callback").status_code == 403


def test_rol_her_istekte_listeden_turetilir(tmp_path, monkeypatch):
    client = _oidc_client(tmp_path, monkeypatch, {
        "email": "admin@example.com", "name": "A", "email_verified": True})
    client.get("/api/auth/callback")
    assert client.get("/api/me").status_code == 200
    # kullanici listeden cikarildi: acik oturum bir sonraki istekte duser
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "baska@example.com")
    assert client.get("/api/me").status_code == 403
    assert client.get("/api/me").status_code == 401  # oturum temizlendi


def test_uretimde_redirect_uri_turetilmez(tmp_path, monkeypatch):
    # PANEL_OIDC_REDIRECT_URI yoksa uretimde (cookie_secure=1) giris ucu
    # 503 verir: url_for Host basligindan uretir ve Google birebir eslesme
    # ister — sessizce yanlis URI ile denemek arizayi teshis edilemez yapar.
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("PANEL_SESSION_SECRET", "s" * 32)
    monkeypatch.setenv("PANEL_OIDC_CLIENT_ID", "id")
    monkeypatch.setenv("PANEL_OIDC_CLIENT_SECRET", "sir")
    monkeypatch.delenv("PANEL_OIDC_REDIRECT_URI", raising=False)
    monkeypatch.setenv("PANEL_SECRETS_TOML", str(tmp_path / "yok.toml"))
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "1")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    r = client.get("/api/auth/giris")
    assert r.status_code == 503 and "PANEL_OIDC_REDIRECT_URI" in r.json()["detail"]


def test_yerel_http_gelistirmede_turetme_serbest(tmp_path, monkeypatch):
    # PANEL_COOKIE_SECURE=0 acik yerel-gelistirme sinyalidir; orada turetme
    # calisir. authorize_redirect STUB'lanir — gercek cagri Google metadata
    # ucuna HTTP GET atardi ve "ag gerektirmez" sozlesmesini kirardi.
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("PANEL_SESSION_SECRET", "s" * 32)
    monkeypatch.setenv("PANEL_OIDC_CLIENT_ID", "id")
    monkeypatch.setenv("PANEL_OIDC_CLIENT_SECRET", "sir")
    monkeypatch.delenv("PANEL_OIDC_REDIRECT_URI", raising=False)
    monkeypatch.setenv("PANEL_SECRETS_TOML", str(tmp_path / "yok.toml"))
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    app = panel_api.create_app(db_path=tmp_path / "t.db")
    yakalanan = {}

    async def _sahte_redirect(request, redirect_uri=None, **_kw):
        from starlette.responses import RedirectResponse
        yakalanan["uri"] = redirect_uri
        return RedirectResponse("https://accounts.google.com/x", 302)

    app.state.oauth.google.authorize_redirect = _sahte_redirect
    r = TestClient(app, follow_redirects=False).get("/api/auth/giris")
    assert r.status_code == 302
    assert yakalanan["uri"].endswith("/api/auth/callback")


def test_cikis_oturumu_kapatir(tmp_path, monkeypatch):
    client = _oidc_client(tmp_path, monkeypatch, {
        "email": "admin@example.com", "name": "A", "email_verified": True})
    client.get("/api/auth/callback")
    assert client.post("/api/auth/cikis").json() == {"ok": True}
    assert client.get("/api/me").status_code == 401


# ---- veri uclari -----------------------------------------------------------

def test_ligler_yalniz_yaklasan(api):
    client, _ = api
    assert client.get("/api/ligler").json() == [
        {"kod": "E0", "ad": "Premier Lig", "izleme": False}]


def test_tahminler_tablosu_o03_ve_y01(api):
    client, (gelecek, basladi) = api
    data = client.get("/api/tahminler/E0").json()
    assert data["kolonlar"] == ["P1", "PX", "P2", "Üst 2.5", "Alt 2.5",
                                "KG Var", "K9.5 Üst", "Kart 4.5 Üst"]
    assert [m["id"] for m in data["maclar"]] == [gelecek]  # baslamis dustu
    mac = data["maclar"][0]
    assert mac["ev"] == "Ev" and mac["fallback"] is False
    assert mac["fallback_kolonlar"] == []
    assert mac["p"]["P1"] == 0.5          # bayat 0.9 etiketi degil (Y-01)
    assert mac["p"]["KG Var"] == 0.55


def test_tahminler_uyari_market_bazli(seeded_db, monkeypatch):
    # 2026-09-06 (Hakan): D1'de korner modelinin tanimadigi terfi takimi
    # macin TAMAMINI "gecmis verisi olmayan takim" diye isaretliyordu; artik
    # isaret yalniz ilgili tablo kolonundadir, gorunmeyen market (cards)
    # isaret uretmez ve `fallback` ondan turer.
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    dbp, (gelecek, _) = seeded_db
    et = model_name("E0")

    def yaz(market, outcomes):
        c = db.connect(dbp)
        for o in outcomes:
            db.upsert_prediction(c, gelecek, market, o, 0.5, et,
                                 "2026-08-15T06:00:00Z", fallback=True)
        c.commit()
        c.close()

    def mac():
        client = TestClient(panel_api.create_app(db_path=dbp))
        return client.get("/api/tahminler/E0").json()["maclar"][0]

    yaz("ht_ft", ["1/1", "X/X"])                        # gorunmeyen market
    m = mac()
    assert m["fallback"] is False and m["fallback_kolonlar"] == []
    yaz("corners", ["over8.5", "over9.5", "over10.5"])  # tablo kolonu
    m = mac()
    assert m["fallback"] is True and m["fallback_kolonlar"] == ["K9.5 Üst"]
    assert m["p"]["P1"] == 0.5                          # 1X2 hucresi dokunulmadi
    # kart kolonu da (2026-09-06) ayni mekanikle isaretlenir; sira PROB_COLUMNS
    yaz("cards", ["over3.5", "over4.5", "over5.5"])
    assert mac()["fallback_kolonlar"] == ["K9.5 Üst", "Kart 4.5 Üst"]


def test_tahminler_bos_lig(api):
    client, _ = api
    data = client.get("/api/tahminler/SP1").json()
    assert data["maclar"] == [] and data["kolonlar"] == []


def test_mac_detay_matris_ve_olasiliklar(api):
    client, (gelecek, _) = api
    d = client.get(f"/api/mac/{gelecek}").json()
    assert d["ev"] == "Ev" and d["lig"] == "E0"
    assert d["matris"]["eksen"] == ["0", "1", "2", "3", "4", "5", "6+"]
    toplam = sum(sum(satir) for satir in d["matris"]["p"])
    assert toplam == pytest.approx(1.0, abs=1e-3)   # katlama kutleyi korur
    assert len(d["en_olasi"]) == 5
    assert d["tahmin"]["home"] == 0.5 and d["harman_w"] == 0.5
    assert d["iy"] == {"H": 0.42, "D": 0.33, "A": 0.25}
    assert d["korner"]["over9.5"] == 0.55
    assert d["kart"]["over3.5"] == 0.62  # kart blogu (2026-08-28, panel bilgisi)


def test_mac_detay_gosterim_disi_ligde_kart_blogu_BOS(tmp_path, monkeypatch):
    """Gosterim disi ligde kart blogu satir OLSA BILE bos doner — ve
    satirlar DEFTERDE KALIR.

    Kural (kart_model.KART_GOSTERIM_DISI) bugune kadar iki YAN mekanizmaya
    yasliyordu: predict'in DELETE'i (yalniz YAKLASAN maclari temizler) ve
    ucun O-03 suzgeci (sonuclanmis mac 404). Ikisi de gosterim kuralinin
    KENDISI degildir; SPA notu da sozluk BOSLUGUNU vekil aliyordu, yani
    satir varsa blok cizilir ve durustluk notu SESSIZCE DUSERDI. Muhafiz
    artik kart_uretici ekseninde ve burada kilitli.

    Evren BILEREK scheduled + gelecek: gercekten ulasilabilen tek hal bu
    (2026-09-07 nobetinde gorulen T1 satirlari `settled`ti ve zaten 404
    donuyordu). Satirlarin silinmedigi de kilitli — eski model ciktisi
    kanit kaydidir, gosterim karari onu YOK ETMEZ.
    """
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    dbp = tmp_path / "gizli.db"
    c = db.connect(dbp)
    db.init_db(c)
    lig = "T1"
    assert lig in kart_model.KART_GOSTERIM_DISI
    et = model_name(lig)
    now = datetime.now(timezone.utc)
    mac = db.upsert_match(
        c, league=lig, match_date=(now + timedelta(hours=5)).strftime(F),
        home_team="Ev", away_team="Dep", status="scheduled", source="t")
    for o, pr in (("over3.5", 0.62), ("over4.5", 0.44)):
        db.upsert_prediction(c, mac, "cards", o, pr, et, "2026-09-05T06:00:00Z")
    db.upsert_prediction(c, mac, "1x2", "H", 0.5, et, "2026-09-05T06:00:00Z")
    c.commit()
    c.close()

    d = TestClient(panel_api.create_app(db_path=dbp)).get(f"/api/mac/{mac}").json()
    assert d["kart"] == {}                        # blok BOS (fail-closed)
    assert d["kart_uretici"] == "gosterim-disi"   # not bu eksende cizilir

    c2 = db.connect(dbp)
    kalan = c2.execute(
        "SELECT COUNT(*) FROM predictions WHERE market = 'cards'").fetchone()[0]
    c2.close()
    assert kalan == 2                             # kanit kaydi DURUYOR


def test_radar_ucu(api):
    """IY/MS radari (2026-08-28): kickoff suzgeci + iki market sozlugu.

    SALT model olasiligi doner — EV/deger alani BILEREK yok (oran akisi
    yok, kupon disi); yanit sekli istemcinin sinif hesabina yeter."""
    client, (gelecek, basladi) = api
    d = client.get("/api/radar").json()
    ids = [m["id"] for m in d["maclar"]]
    assert gelecek in ids and basladi not in ids
    mac = next(m for m in d["maclar"] if m["id"] == gelecek)
    assert mac["iyms"]["2/1"] == 0.04
    assert mac["iy_skor"]["diger"] == 0.12
    assert mac["ev"] == "Ev" and mac["lig"] == "E0"
    assert "ev_" not in str(sorted(mac)) and "deger" not in mac
    # v1.1 alanlari: nesine CSV'si yokken bos sozluk + karne sekli (fixture
    # sonuclanmis ht_ft'li mac tasimiyor -> n=0); sayfa dusmez
    assert mac["nesine"] == {}
    assert d["nesine_damga"] is None
    assert d["karne"]["n"] == 0 and d["karne"]["siniflar"] == {}


def test_radar_nesine_kolonu_csv_den(api, seeded_db):
    """daily'nin yazdigi iyms_nesine.csv radar yanitina islenir (v1.1)."""
    import csv as _csv
    from pathlib import Path

    from odds_sim import nesine

    client, (gelecek, _) = api
    dbp, _ = seeded_db
    yol = Path(dbp).parent / nesine.IYMS_NESINE_DOSYA
    with open(yol, "w", newline="", encoding="utf-8") as f:
        w = _csv.DictWriter(f, fieldnames=["recorded_at", "match_id",
                                           "sinif", "oran", "mbs"])
        w.writeheader()
        w.writerow({"recorded_at": "2026-08-28T09:00:00Z",
                    "match_id": gelecek, "sinif": "2/1", "oran": 26.0,
                    "mbs": 2})
    d = client.get("/api/radar").json()
    mac = next(m for m in d["maclar"] if m["id"] == gelecek)
    assert mac["nesine"]["2/1"] == {"oran": 26.0, "mbs": 2}
    assert d["nesine_damga"] is not None


def test_mac_detay_baslamis_mac_404(api):
    client, (_, basladi) = api
    assert client.get(f"/api/mac/{basladi}").status_code == 404
    assert client.get("/api/mac/999999").status_code == 404


def test_model_onbellegi_rev_anahtarli(api, monkeypatch):
    client, (gelecek, _) = api
    sayac = {"n": 0}

    def _sayan(conn, lg):
        sayac["n"] += 1
        return _StubModel()

    monkeypatch.setattr(panel_api, "_build_model", _sayan)
    panel_api._MODEL_CACHE.clear()
    client.get(f"/api/mac/{gelecek}")
    client.get(f"/api/mac/{gelecek}")
    assert sayac["n"] == 1  # ayni rev'de ikinci istek onbellekten


# ---- ortak altyapi kilitleri (v2 okuma sayfalari turu, 2026-08-11) --------

def test_f_sonsuzu_none_yapar():
    """isfinite muhafizi SART: pd.isna(inf) FALSE doner, yani NaN kontrolu
    sonsuzu gecirir. Starlette JSONResponse allow_nan=False ile
    serilestirdigi icin yanitin herhangi bir yerine sizan TEK bir inf
    butun ucu 500 yapar — bir satiri degil."""
    import numpy as np
    assert panel_api._f(float("inf")) is None
    assert panel_api._f(float("-inf")) is None
    assert panel_api._f(np.float64("inf")) is None
    assert panel_api._f(float("nan")) is None
    assert panel_api._f(None) is None
    assert panel_api._f(1 / np.float64(0.0)) is None     # gercek uretim kalibi
    assert panel_api._f(2.5) == 2.5


def test_f_sonsuz_yaniti_500_yapardi():
    """Muhafizin GEREKCESI: korumasiz hali gercekten kirilir mi? Starlette'in
    kendi serilestiricisiyle olculur (varsayima dayanmaz)."""
    import json

    import pytest as _pytest
    with _pytest.raises(ValueError):
        json.dumps({"x": float("inf")}, allow_nan=False)


def test_utc_iso_z_soneki_olmayan_damgayi_duzeltir():
    """Bazi uretici yollar damgayi Z'siz yaziyor ('2026-08-15T18:30').
    Tarayici new Date() ile onu YEREL sanar ve Istanbul'da 3 saat kaydirir —
    panel var olmayan bir kickoff saati gosterirdi."""
    assert panel_api._utc_iso("2026-08-15T18:30") == "2026-08-15T18:30:00Z"
    assert panel_api._utc_iso("2026-08-15T18:30:00Z") == "2026-08-15T18:30:00Z"
    assert panel_api._utc_iso(None) is None


def test_damga_tarih_only_ile_tam_damgayi_ayirir():
    """matches.match_date TEK BICIMLI DEGIL: football-data TARIH-ONLY yazar,
    odds-api tam Z'li ISO yazar. Tarih-only degeri saate cevirmek Istanbul'da
    '03:00' UYDURUR; 'tam' bayragi SPA'ya hangi bicimleyiciyi kullanacagini
    soyler."""
    assert panel_api._damga("2026-08-09") == {"iso": "2026-08-09", "tam": False}
    assert panel_api._damga("2026-08-09T18:30:00Z") == {
        "iso": "2026-08-09T18:30:00Z", "tam": True}
    assert panel_api._damga(None) is None
    assert panel_api._damga("") is None


def test_damga_tam_degeri_Z_ye_normalize_eder():
    """Uretici yollarin HEPSI Z yazmiyor: value_picks 'date' alanini
    str(match_date)[:16] ile Z'SIZ 16 karakter uretir ve tarayicida
    new Date('2026-08-22T16:30') YEREL saat sayilir — Istanbul'da 3 saat
    kayar. Cozulemeyen deger HAM birakilir: bir bicim surprizi dort canli
    sayfayi 500 yapmamali."""
    assert panel_api._damga("2026-08-22T16:30") == {
        "iso": "2026-08-22T16:30:00Z", "tam": True}
    # mevcut cagiranlar icin NO-OP: Z'li damga aynen kalir
    assert panel_api._damga("2026-08-09T18:30:00Z")["iso"] == \
        "2026-08-09T18:30:00Z"
    # tarih-only SAATE CEVRILMEZ (normalize dali hic calismaz)
    assert panel_api._damga("2026-08-09") == {"iso": "2026-08-09", "tam": False}
    # cozulemeyen deger: ham geri, istisna YOK
    assert panel_api._damga("bozuk-deger")["iso"] == "bozuk-deger"


def test_void_played_audit_log_kapaliyken_yazmaz(conn):
    """SALT OKUR cagri yolu: v2 API `PRAGMA query_only=ON` altinda kosuyor ve
    buradaki INSERT OperationalError -> HTTP 500 verirdi. Ariza ARALIKLI
    olurdu (log_status'un oku-once muhafizi tohumlanmis testi yesil gecirir),
    yani hata YALNIZ ilk tespit aninda canlida patlardi."""
    from odds_sim import settle
    void_id = db.upsert_match(
        conn, league="E0", match_date="2026-08-09T18:30:00Z",
        home_team="Ev", away_team="Dep", status="scheduled", source="t")
    conn.execute("UPDATE matches SET status = 'void' WHERE id = ?", (void_id,))
    # IKIZ AYRI BIR SATIRDIR: ayni anahtarla upsert etmek void satirini
    # gunceller ve vaka hic olusmaz. Gercek vakada ikiz baska bir kaynaktan
    # (football-data) bir gun kaymasiyla duser — +-1 gun penceresi tam bunun
    # icin var.
    db.upsert_match(conn, league="E0", match_date="2026-08-10T18:30:00Z",
                    home_team="Ev", away_team="Dep", status="finished",
                    source="fd", ftr="H", fthg=2, ftag=0)
    conn.commit()

    onceki = conn.execute("SELECT COUNT(*) FROM status_log").fetchone()[0]
    kayip = settle.void_played_audit(conn, log=False)
    assert kayip and kayip[0][0] == "E0"          # tespit YINE calisir
    assert conn.execute(
        "SELECT COUNT(*) FROM status_log").fetchone()[0] == onceki  # yazim YOK

    settle.void_played_audit(conn, log=True)      # varsayilan yol yazar
    assert conn.execute(
        "SELECT COUNT(*) FROM status_log").fetchone()[0] > onceki


# ---- kabuk + Takim Gucleri uclari (v2 okuma sayfalari, 2026-08-11) --------

def _guc_db(tmp_path):
    """Iki takimli mini lig, 210 sonuclanmis mac (rated_leagues 200 ister).

    Tarihler BASTAN farkli uretilir: ayni (lig, tarih, ev, dep) anahtariyla
    upsert etmek AYNI satiri gunceller, yeni mac ACMAZ.
    """
    dbp = tmp_path / "guc.db"
    c = db.connect(dbp)
    db.init_db(c)
    gun = datetime(2025, 1, 1, 18, 0, tzinfo=timezone.utc)
    for i in range(210):
        ev, dep = ("Ev", "Dep") if i % 2 == 0 else ("Dep", "Ev")
        mid = db.upsert_match(
            c, league="E0", match_date=(gun + timedelta(days=i)).strftime(F),
            home_team=ev, away_team=dep, status="finished", source="t",
            ftr="H", fthg=2, ftag=1, season="2526")
        c.execute("UPDATE matches SET xg_h = 1.6, xg_a = 0.8 WHERE id = ?",
                  (mid,))
    c.commit()
    c.close()
    return dbp


@pytest.fixture
def guc_api(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    return TestClient(panel_api.create_app(db_path=_guc_db(tmp_path)))


class _GucModel:
    teams = {"Ev": 0, "Dep": 1}
    attack = [0.9, 0.2]
    defense = [-0.3, 0.4]          # Ev iyi savunma (dusuk), Dep kotu
    home_adv = 0.25


def test_kabuk_kasa_salt_okur_ROLDEN_turetilir(api):
    """Bayrak SPA'ya duzenleyiciyi cizip cizmeyecegini soyler.

    2026-08-12 (gecis 2a) oncesinde SABIT True'ydu — v2'de kasa yazim yolu
    yoktu. Artik POST /api/kasa var ve bayrak ROLDEN turetilir: admin
    yazabilir (False), viewer yazamaz (True) — yoksa viewer'a duzenleyici
    cizilir ve kaydete basinca 403 yer.
    """
    client, _ = api
    d = client.get("/api/kabuk").json()
    assert d["kasa_salt_okur"] is False          # bypass kimligi admin'dir
    assert d["acik_kupon"] == 0
    # `tazelik` 2026-08-14'te eklendi: kenar cubugu damgayi gosterip tazelik
    # HUKMUNU kullaniciya hesaplatiyordu. Kume kilidi eklemeyi yakaladi —
    # ucun sekli bilerek degisir, kazara degil.
    assert set(d) == {"kasa", "acik_kupon", "son_oran_cekimi", "son_tahmin",
                      "kasa_salt_okur", "tazelik", "kupon_ufku_gun"}


def test_kabuk_kupon_ufkunu_KODDAN_bildirir(api):
    """Kupon Öner'in VARSAYILAN tarih penceresi rutinin ufkundan turer.

    Sayi SPA'da sabitlenseydi rutin degistiginde panel sessizce baska bir
    pencereyle acilirdi — projenin defalarca kapattigi "iki yerde iki sayi"
    sinifi. Tek kaynak coupon.MAX_HORIZON_DAYS.
    """
    from odds_sim import coupon

    client, _ = api
    d = client.get("/api/kabuk").json()
    assert d["kupon_ufku_gun"] == coupon.MAX_HORIZON_DAYS
    assert isinstance(d["kupon_ufku_gun"], int)


def test_kabuk_kimlik_ister(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    assert client.get("/api/kabuk").status_code == 401


def test_kabuk_damgalari_tarih_only_ayirt_eder(api, monkeypatch):
    """son_* damgalari _damga'dan gecmeli: tarih-only deger SPA'da saate
    cevrilirse Istanbul'da '03:00' UYDURUR."""
    client, _ = api
    d = client.get("/api/kabuk").json()
    for alan in ("son_oran_cekimi", "son_tahmin"):
        if d[alan] is not None:
            assert set(d[alan]) == {"iso", "tam"}


def test_guc_ligler_ve_guc_ucu(guc_api, monkeypatch):
    monkeypatch.setattr(panel_api, "_build_model",
                        lambda conn, lg: _GucModel())
    panel_api._MODEL_CACHE.clear()
    ligler = guc_api.get("/api/guc-ligler").json()
    assert ligler == [{"kod": "E0", "ad": "Premier Lig"}]

    d = guc_api.get("/api/guc/E0").json()
    assert d["lig"] == "E0" and d["sezon"] == "2526"
    # Kadronun KAYNAGI yanitta olmali: SPA "18 takim"in yanina "sezonu" mu
    # "yaklasan fiksturden" mi yazacagini bundan bilir. Bu fikstur sonuclu
    # maclardan kurulu, yani 'sonuc'.
    assert d["kadro_kaynak"] == "sonuc"
    assert d["ozet"]["takim_sayisi"] == 2
    assert d["ozet"]["ev_avantaji"] == 0.25
    t = d["takimlar"]
    assert [x["takim"] for x in t] == ["Ev", "Dep"]     # hucum azalan
    assert [x["sira"] for x in t] == [1, 2]
    # savunma isareti TERSLENMIS olmali (defense dusuk = iyi savunma)
    assert t[0]["savunma"] == 0.3 and t[1]["savunma"] == -0.4
    assert t[0]["kisa"] and t[1]["kisa"]               # cakismasiz kisaltma
    assert t[0]["xg"] is not None and t[0]["xg_mac"] > 0
    assert t[0]["form"] and set(t[0]["form"]) <= {"w", "d", "l"}


def test_guc_bilinmeyen_lig_404(guc_api):
    assert guc_api.get("/api/guc/YOK").status_code == 404


def test_guc_xg_yoksa_alanlar_None_kalir(tmp_path, monkeypatch):
    """xG'si olmayan lig/sezonda 0 ile DOLDURULMAZ (DESIGN.md §9.4) —
    0 xG 'hic sut atmadi' demek olurdu, veri yoklugu degil."""
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp = _guc_db(tmp_path)
    c = db.connect(dbp)
    c.execute("UPDATE matches SET xg_h = NULL, xg_a = NULL")
    c.commit()
    c.close()
    monkeypatch.setattr(panel_api, "_build_model",
                        lambda conn, lg: _GucModel())
    panel_api._MODEL_CACHE.clear()
    d = TestClient(panel_api.create_app(db_path=dbp)).get("/api/guc/E0").json()
    assert d["lig_xg_ort"] is None
    assert all(x["xg"] is None and x["xga"] is None and x["xg_mac"] == 0
               for x in d["takimlar"])


def test_guc_ucu_kimlik_ister(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    for yol in ("/api/guc-ligler", "/api/guc/E0"):
        assert client.get(yol).status_code == 401, yol


# ---- Veri Yonetimi ucu (v2 okuma sayfalari, 2026-08-11) -------------------

def test_veri_yonetimi_mutasyonlari_dogru_yeri_isaretler(api):
    """Sayfa hangi isin NEREDE oldugunu acikca soylemeli.

    Faz 2b'de (2026-08-12) uc uzun is v2'ye tasindi; liste GERCEGI
    soylemeli — "v1'de" yazan bir satirin yaninda calisan bir dugme olmasi
    en kotu hali olurdu.
    """
    client, _ = api
    d = client.get("/api/veri-yonetimi").json()
    assert d["mutasyonlar"], "mutasyon listesi bos olamaz"
    yer = {m["ad"]: m["yer"] for m in d["mutasyonlar"]}
    assert yer["Oran çek"] == "v2"
    assert yer["Tahmin üret"] == "v2"
    assert yer["Sonuçları işle"] == "v2"
    assert yer["Kupon kaydet"] == "v2"      # faz 2c (2026-08-12)


def test_veri_yonetimi_yazim_ucu_yok(api):
    """Uc SALT OKUR: POST/PUT/DELETE kabul etmemeli."""
    client, _ = api
    for yontem in ("post", "put", "delete", "patch"):
        r = getattr(client, yontem)("/api/veri-yonetimi")
        assert r.status_code == 405, yontem


def test_veri_yonetimi_kota_olcum_yoksa_uydurmaz(api):
    """Olcum yoksa 'plan' modu ve kalan=None — uydurma bir kalan sayisi
    BASILMAZ (v1 de boyle davraniyor)."""
    client, _ = api
    k = client.get("/api/veri-yonetimi").json()["kota"]
    assert k["mod"] == "plan" and k["kalan"] is None
    # Sayilar SABITTEN okunur, elle yazilmaz: testin iddiasi "uydurma bir
    # kalan basilmaz"dir, tavanin degeri degil. Elle yazilmis 500/320
    # 2026-08-24 plan gecisinde bu testi kirdi — dogru davranis
    # degismemisti, test tek kaynaktan kopmustu.
    from odds_sim import panel as _panel

    assert k["tavan"] == _panel.ODDS_API_TAVAN
    assert k["plan_tahmini"] == _panel.ODDS_API_PLAN_TAHMINI


def test_veri_yonetimi_kota_olcumu_okur(seeded_db, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp, _ = seeded_db
    c = db.connect(dbp)
    db.set_meta(c, "odds_api_remaining", "412")
    db.set_meta(c, "odds_api_used", "88")
    db.set_meta(c, "odds_api_quota_at",
                datetime.now(timezone.utc).strftime(F))
    c.commit()
    c.close()
    k = TestClient(panel_api.create_app(db_path=dbp)) \
        .get("/api/veri-yonetimi").json()["kota"]
    assert k["mod"] == "olcum" and k["kalan"] == 412 and k["kullanilan"] == 88
    assert k["bayat"] is False


def test_veri_yonetimi_bozuk_kota_degeri_paneli_dusurmez(seeded_db, monkeypatch):
    """Bozuk meta degeri paneli DUSURMEMELI, olcumsuz duruma dusurmeli."""
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp, _ = seeded_db
    c = db.connect(dbp)
    db.set_meta(c, "odds_api_remaining", "bozuk-deger")
    c.commit()
    c.close()
    r = TestClient(panel_api.create_app(db_path=dbp)).get("/api/veri-yonetimi")
    assert r.status_code == 200
    assert r.json()["kota"]["mod"] == "plan"


def test_veri_yonetimi_bayat_kota_isaretlenir(seeded_db, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp, _ = seeded_db
    c = db.connect(dbp)
    db.set_meta(c, "odds_api_remaining", "300")
    db.set_meta(c, "odds_api_quota_at",
                (datetime.now(timezone.utc) - timedelta(hours=30)).strftime(F))
    c.commit()
    c.close()
    k = TestClient(panel_api.create_app(db_path=dbp)) \
        .get("/api/veri-yonetimi").json()["kota"]
    assert k["bayat"] is True


def test_veri_yonetimi_kapsam_ve_tazelik(api):
    client, ids = api
    d = client.get("/api/veri-yonetimi").json()
    assert d["tazelik"]["esik_saat"] == 36.0        # value.MAX_ODDS_AGE_H
    e0 = next(k for k in d["kapsam"] if k["lig"] == "E0")
    assert e0["ad"] == "Premier Lig"
    assert e0["bekleyen"] == 1                      # O-03: baslamis mac yok
    # damgalar _damga sozlesmesinde (tarih-only ayirt edilebilsin)
    for alan in ("ilk", "son"):
        if e0[alan] is not None:
            assert set(e0[alan]) == {"iso", "tam"}


def test_veri_yonetimi_kimlik_ister(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    assert client.get("/api/veri-yonetimi").status_code == 401


def test_veri_dizini_ODDS_DB_PATH_i_dikkate_alir(tmp_path, monkeypatch):
    """Oncelik sirasi db.connect ile AYNI olmali. db.DB_PATH'e dogrudan
    bakmak URETIMDE yanlis dizini verirdi: birim ODDS_DB_PATH'i mutlak yola
    ayarliyor, varsayilan ise paket konumuna gore cozulup release agacina
    duserdi ve release budandiginda o yol yok olurdu."""
    from types import SimpleNamespace

    hedef = tmp_path / "veri"
    hedef.mkdir()
    monkeypatch.setenv("ODDS_DB_PATH", str(hedef / "x.db"))
    # acik db_path YOKKEN env kazanir
    istek = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(db_path=None)))
    assert panel_api._veri_dizini(istek) == hedef
    # acik db_path VARSA o kazanir (test/enjeksiyon yolu)
    acik = tmp_path / "baska"
    acik.mkdir()
    istek2 = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(db_path=acik / "y.db")))
    assert panel_api._veri_dizini(istek2) == acik


def test_veri_yonetimi_yedek_damgasini_okur(seeded_db, monkeypatch):
    """Yedek durumu DB'nin yanindaki backup_state.json'dan okunur; damga
    yoksa 'kurulum bekliyor' (uyari DEGIL, gurultusuz)."""
    import json as _json

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp, _ = seeded_db
    client = TestClient(panel_api.create_app(db_path=dbp))
    assert client.get("/api/veri-yonetimi").json()["yedek"]["var"] is False

    (dbp.parent / "backup_state.json").write_text(_json.dumps(
        {"last_ok_utc": datetime.now(timezone.utc).strftime(F),
         "snapshot": "abc"}), encoding="utf-8")
    y = client.get("/api/veri-yonetimi").json()["yedek"]
    assert y["var"] is True and y["yas_saat"] is not None
    assert y["yas_saat"] < 1


def test_conn_baska_thread_de_kapatilabilir(seeded_db, monkeypatch):
    """CANLI ARIZA REGRESYONU (2026-08-11).

    FastAPI sync bagimlilik jeneratorunu is parcacigi havuzunda kosar ve
    kurulum ile temizligi FARKLI thread'lere dusurebilir. Varsayilan
    check_same_thread=True'da `conn.close()` ProgrammingError verir; ariza
    ARALIKLIDIR (havuz ayni thread'i secerse gorunmez) ve yanit
    URETILDIKTEN sonra oldugu icin kimi istek 200 donerken kimi duser —
    tarayicida "kenar cubugu verisi alinamadi" olarak goruldu.
    """
    import threading

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp, _ = seeded_db
    app = panel_api.create_app(db_path=dbp)

    from types import SimpleNamespace
    istek = SimpleNamespace(app=app)
    uretici = panel_api._conn(istek)
    c = next(uretici)
    c.execute("SELECT 1").fetchone()

    hata: list[BaseException] = []

    def _kapat():
        try:
            uretici.close()          # jeneratoru BASKA thread'de sonlandir
        except BaseException as e:   # noqa: BLE001 - testin olctugu sey bu
            hata.append(e)

    t = threading.Thread(target=_kapat)
    t.start()
    t.join()
    assert not hata, f"baglanti baska thread'de kapatilamadi: {hata}"


def test_db_connect_varsayilani_DEGISMEDI():
    """check_same_thread yalniz panel v2 icin gevsetildi; cron/CLI/Streamlit
    varsayilani AYNEN True kalmali (yanlislikla genellenirse gercek bir
    guvenlik agi kaybedilir)."""
    import inspect

    from odds_sim import db as dbmod
    varsayilan = inspect.signature(dbmod.connect).parameters["check_same_thread"].default
    assert varsayilan is True


# ---- Kuponlarim uclari (v2 okuma sayfalari, 2026-08-12) -------------------
# Fikstur BILEREK cok boyutlu: onceki turda "toplu sorgu fiksturu orijinalin
# AYIRT ETTIGI her boyutu icermeli" dersi cikmisti (tek tarafli fikstur mutlu
# yolu olcuyordu). Ayirt edilen boyutlar: tekli/kombine, dort durum,
# auto/elle, tam ISO / TARIH-ONLY kickoff, stake_tl NULL/0/pozitif, tam/kismi
# platform fiyatlamasi, MBS engeli, ayni maca iki ACIK kupon (maruziyet) ve
# win_prob = 0 (taban bolmesi).

def _kupon(c, kind, status, price, prob, source="auto", stake=None,
           legs=(), created="2026-08-01T09:00:00Z"):
    cid = c.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source, stake_tl)
           VALUES (?, ?, ?, ?, 0.05, ?, ?, ?)""",
        (created, kind, price, prob, status, source, stake)).lastrowid
    leg_ids = []
    for mid, leg_price, sonuc in legs:
        leg_ids.append(c.execute(
            """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                        price, prob, result)
               VALUES (?, ?, '1x2', 'H', ?, 0.5, ?)""",
            (cid, mid, leg_price, sonuc)).lastrowid)
    return cid, leg_ids


def _kapanis_orani(c, mac_id, mac_tarihi, fiyat):
    """Kapanis PENCERESI icinde (kickoff'a 1 saat kala) pinnacle fiyati —
    monitor.clv_report yalniz bu pencereyi kapanis sayar (Y-05)."""
    an = (datetime.strptime(mac_tarihi, F).replace(tzinfo=timezone.utc)
          - timedelta(hours=1)).strftime(F)
    c.execute(
        """INSERT INTO odds (match_id, market, outcome, bookmaker, price,
                             fetched_at)
           VALUES (?, '1x2', 'H', 'pinnacle', ?, ?)""", (mac_id, fiyat, an))


@pytest.fixture
def kupon_db(tmp_path):
    from odds_sim import bankroll
    from odds_sim import makas as makas_mod

    dbp = tmp_path / "kupon.db"
    c = db.connect(dbp)
    db.init_db(c)
    bankroll.set_bankroll(c, 25000.0)

    simdi = datetime.now(timezone.utc)
    t1 = (simdi - timedelta(days=5)).strftime(F)
    t2 = (simdi - timedelta(days=4)).strftime(F)
    ileri = (simdi + timedelta(days=3)).strftime(F)
    ileri2 = (simdi + timedelta(days=4)).strftime(F)
    m_tam = db.upsert_match(c, league="E0", match_date=t1, home_team="Kazanan",
                            away_team="X", source="t", ftr="H",
                            status="finished")
    m_tam2 = db.upsert_match(c, league="E0", match_date=t2,
                             home_team="Kaybeden", away_team="Y", source="t",
                             ftr="A", status="finished")
    # TARIH-ONLY kickoff (football-data ingest bicimi): tarayicida saate
    # cevrilirse Istanbul'da "03:00" UYDURULUR — uc bunu 'tam: false' ile
    # isaretlemek zorunda
    m_gun = db.upsert_match(c, league="E0", match_date="2026-08-09",
                            home_team="TarihOnly", away_team="Z", source="t",
                            ftr="D", status="finished")
    m_ileri = db.upsert_match(c, league="E0", match_date=ileri,
                              home_team="Ileri", away_team="D", source="t",
                              status="scheduled")
    m_ileri2 = db.upsert_match(c, league="E0", match_date=ileri2,
                               home_team="Ileri2", away_team="D2", source="t",
                               status="scheduled")
    m_void = db.upsert_match(c, league="E0",
                             match_date=(simdi - timedelta(days=6)).strftime(F),
                             home_team="VoidMac", away_team="V", source="t",
                             ftr="H", status="finished")

    k_won, ayak_won = _kupon(c, "single", "won", 2.5, 0.5, stake=250.0,
                             legs=[(m_tam, 2.5, "won")],
                             created="2026-08-01T09:00:00Z")
    # kombine: iki ayak, biri TARIH-ONLY macta; stake 0 = platform minimumu
    # altinda kaldi (canlida acilmazdi) — NULL'dan AYRI anlam
    k_lost, ayak_lost = _kupon(c, "combo", "lost", 4.0, 0.2, stake=0.0,
                               legs=[(m_tam2, 2.0, "lost"),
                                     (m_gun, 2.0, "won")],
                               created="2026-08-02T09:00:00Z")
    # ELLE acilan acik kupon; kayitta kasa tanimsizdi (stake NULL)
    k_elle, _ = _kupon(c, "single", "open", 1.9, 0.55, source="manual",
                       stake=None, legs=[(m_ileri, 1.9, None)],
                       created="2026-08-03T09:00:00Z")
    # AYNI maca ikinci ACIK kupon -> maruziyet ihlali (iki kart da isaretli)
    k_maruz, ayak_maruz = _kupon(c, "single", "open", 2.1, 0.5, stake=300.0,
                                 legs=[(m_ileri, 2.1, None)],
                                 created="2026-08-04T09:00:00Z")
    _kupon(c, "single", "void", 1.8, 0.6, stake=200.0,
           legs=[(m_void, 1.8, "void")], created="2026-08-05T09:00:00Z")
    # win_prob = 0: sema CHECK tasimadigi icin MUMKUN; 1/p bolmesi
    # deterministik olarak patlar ya da inf sizdirirdi
    k_sifir, _ = _kupon(c, "single", "open", 3.0, 0.0, stake=None,
                        legs=[(m_ileri2, 3.0, None)],
                        created="2026-08-06T09:00:00Z")

    # platform olcumleri: k_won TAM fiyatli (nesine ozeti cikar),
    # k_lost YALNIZ BIR ayagi fiyatli (kismi -> ozet CIKMAZ),
    # k_maruz MBS=3 (tek ayakli fis o haliyle oynanamaz)
    for leg_id, fiyat, mbs in ((ayak_won[0], 2.2, 1),
                               (ayak_lost[0], 1.85, 1),
                               (ayak_maruz[0], 1.95, 3)):
        c.execute(
            """INSERT INTO platform_quotes (leg_id, price, recorded_at, source,
                                            ref_price, mbs)
               VALUES (?, ?, '2026-08-01T09:00:00Z', 'nesine', ?, ?)""",
            (leg_id, fiyat, fiyat * 1.02, mbs))

    # CLV: iki AYRI mac gunu (clv_gate tek gunle aralik kuramaz)
    _kapanis_orani(c, m_tam, t1, 2.2)
    _kapanis_orani(c, m_tam2, t2, 2.1)

    makas_mod.log_execution(c, k_elle, "oynandi-gercek", 2.0)
    makas_mod.log_execution(c, k_maruz, "iptal", 1.5)

    c.commit()
    c.close()
    return dbp, {"won": k_won, "lost": k_lost, "elle": k_elle,
                 "maruz": k_maruz, "sifir": k_sifir}


@pytest.fixture
def kupon_api(kupon_db, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    dbp, ids = kupon_db
    return TestClient(panel_api.create_app(db_path=dbp)), ids, dbp


def test_kuponlarim_bos_defterde_200_ve_bos_seri(api):
    """SEZON BASI YOLU: settled_profit_series bos cerceveyi kar/kumulatif
    kolonlarini HIC acmadan dondurur — kolona dokunan uc KeyError verirdi."""
    client, _ = api
    r = client.get("/api/kuponlarim")
    assert r.status_code == 200
    d = r.json()
    assert d["seri"] == [] and d["kuponlar"] == []
    assert d["sayaclar"]["sonuclanan"] == 0
    assert d["birim"]["isabet"] is None            # 0 DEGIL: olcum yok
    assert d["tl"] is None                          # kasa tanimsiz
    assert d["kirpma"] == {"gosterilen": 0, "toplam": 0, "limit": 50}


def test_dogrulama_bos_defterde_200(api):
    """Bos defterde: makas.report'un 'tekli_huni' anahtari, kolonsuz `live`
    cercevesi ve clv_mean=None dallarinin hepsi ayni anda kosar."""
    client, _ = api
    r = client.get("/api/kuponlarim/dogrulama")
    assert r.status_code == 200
    d = r.json()
    assert d["kapilar"]["clv_yuzde"] is None and d["kapilar"]["clv_log"] is None
    assert d["kapilar"]["logloss"] is None and d["kapilar"]["isabet"] is None
    assert d["kalibrasyon"]["yeterli"] is False
    assert d["kalibrasyon"]["noktalar"] == []
    assert d["makas"]["tekli_huni"] is None         # anahtar VAR, degeri yok
    assert d["islem"]["n"] == 0


def test_kuponlarim_dolu_defterde_serilesir(kupon_api):
    """Gercek defterde numpy skalarlari, sonsuz ve karisik damgalar dahil
    yanit bastan sona JSON'a cikmali (tek inf TUM ucu 500 yapar)."""
    client, _, _ = kupon_api
    r = client.get("/api/kuponlarim")
    assert r.status_code == 200, r.text[:400]
    d = r.json()
    assert d["sayaclar"] == {"acik": 3, "kazandi": 1, "kaybetti": 1,
                             "iptal": 1, "sonuclanan": 2}
    assert d["birim"]["isabet"] == 0.5
    idler = [k["id"] for k in d["kuponlar"]]
    assert idler == sorted(idler, reverse=True)     # en yeni once
    assert len(d["seri"]) == 2                      # yalniz sonuclananlar


# ---- Kuponlarim tarih filtresi (KAYIT ekseni) -----------------------------
# Filtre SUNUCUDA calisir cunku liste KUPON_LIMIT ile kirpilir: istemcide
# suzmek "en yeni 50 kuponun icinden" secerdi ve eski bir araligi seceni
# SESSIZCE bos ekranla karsilardi.


def _yerel_gun(iso: str) -> str:
    """UTC damganin yerel gun anahtari — beklenen deger makine diliminden
    BAGIMSIZ kurulsun diye (fixture damgalari sabit UTC)."""
    from odds_sim import zaman

    return (datetime.strptime(iso, F).replace(tzinfo=timezone.utc)
            .astimezone(zaman.LOCAL_TZ).strftime("%Y-%m-%d"))


def test_kuponlarim_tarih_penceresi_listeyi_ve_toplami_suzer(kupon_api):
    client, ids, _ = kupon_api
    bas = _yerel_gun("2026-08-02T09:00:00Z")
    bit = _yerel_gun("2026-08-04T09:00:00Z")
    d = client.get(f"/api/kuponlarim?bas={bas}&bit={bit}").json()
    assert {k["id"] for k in d["kuponlar"]} == {ids["lost"], ids["elle"],
                                                ids["maruz"]}
    # TOPLAM da pencerede sayilir: suzgecsiz sayilsaydi kirpma notu
    # ("N gosteriliyor, toplam M") pencerede olmayan kuponlari da sayardi
    assert d["kirpma"]["toplam"] == 3
    # Sunucu UYGULADIGI pencereyi geri bildirir (istemcinin niyeti ile
    # sunucunun kabulu sessizce ayrisamasin)
    assert d["aralik"] == {"bas": bas, "bit": bit}
    # SAYACLAR ve seri defterin TAMAMINI ozetler — filtre onlari
    # degistirmez (sayfa bunu acikca yaziyor)
    assert d["sayaclar"]["sonuclanan"] == 2
    assert len(d["seri"]) == 2


def test_kuponlarim_durum_ve_tarih_birlikte_suzer(kupon_api):
    client, ids, _ = kupon_api
    bas = _yerel_gun("2026-08-02T09:00:00Z")
    bit = _yerel_gun("2026-08-04T09:00:00Z")
    d = client.get(f"/api/kuponlarim?durum=open&bas={bas}&bit={bit}").json()
    assert {k["id"] for k in d["kuponlar"]} == {ids["elle"], ids["maruz"]}


def test_kuponlarim_gecersiz_tarih_SESSIZCE_bos_donmez(kupon_api):
    """Bicim hatasi 422 (bildirimsel), takvimsel/ters aralik 400. Sessiz
    bos liste YASAK: kullanici onu 'kupon yok' diye okur."""
    client, _, _ = kupon_api
    assert client.get("/api/kuponlarim?bas=14.08.2026").status_code == 422
    assert client.get("/api/kuponlarim?bit=2026-8-1").status_code == 422
    assert client.get("/api/kuponlarim?bas=2026-02-31").status_code == 400
    r = client.get("/api/kuponlarim?bas=2026-08-16&bit=2026-08-14")
    assert r.status_code == 400 and "geçersiz" in r.json()["detail"]


def test_kuponlarim_tarihsiz_cagri_TUM_defteri_dondurur(kupon_api):
    """Geriye donuk uyum: filtre opsiyoneldir ve yoklugunda evren degismez."""
    client, _, _ = kupon_api
    d = client.get("/api/kuponlarim").json()
    assert d["aralik"] == {"bas": None, "bit": None}
    assert d["kirpma"]["toplam"] == 6


def test_taban_sifir_olasilikta_null(kupon_api):
    """win_prob = 0 -> 1/p BOLUNMEZ: None doner, uc ayakta kalir."""
    client, ids, _ = kupon_api
    d = client.get("/api/kuponlarim").json()
    kart = next(k for k in d["kuponlar"] if k["id"] == ids["sifir"])
    assert kart["taban"] is None and kart["tutma"] == 0.0
    won = next(k for k in d["kuponlar"] if k["id"] == ids["won"])
    assert won["taban"] == 2.0                      # digerlerinde hesaplanir


def test_ayak_damgasi_tarih_only_ayirt_edilir(kupon_api):
    """matches.match_date TEK BICIMLI DEGIL: tarih-only ayak 'tam: false'
    ile isaretlenmeli, yoksa SPA olmayan bir kickoff saati uydurur."""
    client, ids, _ = kupon_api
    d = client.get("/api/kuponlarim").json()
    kombine = next(k for k in d["kuponlar"] if k["id"] == ids["lost"])
    tamlik = {a["tarih"]["iso"]: a["tarih"]["tam"] for a in kombine["ayaklar"]}
    assert tamlik["2026-08-09"] is False
    assert all(v for k, v in tamlik.items() if k != "2026-08-09")


def test_kayit_damgasi_ve_seri_utc_isaretli(kupon_api):
    """Seri damgasi Z sonekli ISO olmali: pd.Timestamp.isoformat() '+00:00'
    verir ve SPA'nin damga bicimleyicisi onu okuyamaz (sessizce '—')."""
    client, _, _ = kupon_api
    d = client.get("/api/kuponlarim").json()
    assert d["seri"] and all(n["t"].endswith("Z") for n in d["seri"])
    assert all(k["kayit"]["tam"] is True for k in d["kuponlar"])


def test_sayaclar_settle_report_ile_ayni(kupon_api):
    """Defter TEK kaynaktan (settle.report) okunur — uc kendi K/Z'sini
    yeniden hesaplamaz (void ayak 1.00 gibi kurallar orada)."""
    from odds_sim import settle

    client, _, dbp = kupon_api
    d = client.get("/api/kuponlarim").json()
    c = db.connect(dbp)
    r = settle.report(c)
    c.close()
    assert d["sayaclar"]["acik"] == r["open"]
    assert d["birim"]["kar"] == round(r["profit"], 3)
    assert d["birim"]["roi"] == round(r["roi"], 4)


def test_tl_katmani_kasa_yokken_null_varken_dolu(kupon_api):
    from odds_sim import bankroll

    client, _, dbp = kupon_api
    tl = client.get("/api/kuponlarim").json()["tl"]
    assert tl["kasa"] == 25000.0
    assert tl["n"] == 1                     # yalniz stake_tl > 0 sonuclanan
    assert tl["skipped"] == 1               # stake_tl = 0 olan kupon
    assert tl["acik_risk"] == 300.0         # yalniz oynanabilir acik kupon
    c = db.connect(dbp)
    bankroll.set_bankroll(c, 0.0)
    c.commit()
    c.close()
    assert TestClient(panel_api.create_app(db_path=dbp)) \
        .get("/api/kuponlarim").json()["tl"] is None


def test_pay_tl_uc_anlami_korunur(kupon_api):
    """NULL (kayitta kasa yoktu) / 0 (min alti) / pozitif AYRI anlamlardir;
    SPA'da `!pay_tl` yazilirsa ilk ikisi birlesir."""
    client, ids, _ = kupon_api
    kartlar = {k["id"]: k
               for k in client.get("/api/kuponlarim").json()["kuponlar"]}
    assert kartlar[ids["elle"]]["pay_tl"] is None
    assert kartlar[ids["elle"]]["pay_min_alti"] is False
    assert kartlar[ids["lost"]]["pay_tl"] == 0.0
    assert kartlar[ids["lost"]]["pay_min_alti"] is True
    assert kartlar[ids["won"]]["pay_tl"] == 250.0


def test_maruziyet_yalniz_acik_kuponlarda(kupon_api):
    """Ayni maca iki ACIK kupon -> IKI kart da isaretli; sonuclanmis kupon
    maruziyet sayilmaz (maruziyet ayni ANDAKI risktir)."""
    client, ids, _ = kupon_api
    kartlar = {k["id"]: k
               for k in client.get("/api/kuponlarim").json()["kuponlar"]}
    assert kartlar[ids["elle"]]["maruziyet"] is True
    assert kartlar[ids["maruz"]]["maruziyet"] is True
    assert kartlar[ids["won"]]["maruziyet"] is False


def test_nesine_kismi_fiyatlamada_gosterilmez(kupon_api):
    """Kombine'nin YALNIZ bir ayagi fiyatlandiysa toplam yazilmaz — yarim
    carpim yaniltici olurdu."""
    client, ids, _ = kupon_api
    kartlar = {k["id"]: k
               for k in client.get("/api/kuponlarim").json()["kuponlar"]}
    assert kartlar[ids["lost"]]["nesine"] is None
    assert kartlar[ids["won"]]["nesine"]["oran"] == 2.2


def test_nesine_payi_nesine_oraniyla_hesaplanir(kupon_api):
    """7. hakem turu: pay FISIN degil NESINE'nin oraniyla yeniden kalibre
    edilir — dusuk oranda ayni payi basmak asiri bahistir."""
    from odds_sim import bankroll

    client, ids, _ = kupon_api
    kart = next(k for k in client.get("/api/kuponlarim").json()["kuponlar"]
                if k["id"] == ids["won"])
    beklenen = bankroll.stake_tl(bankroll.combo_share(0.5, 2.2), 25000.0, 50.0)
    assert kart["nesine"]["pay_tl"] == round(beklenen, 2)
    assert kart["nesine"]["taban_alti"] is False    # 2.2 >= taban 2.0


def test_mbs_engeli_isaretlenir(kupon_api):
    """Ayak sayisi olculen MBS'i karsilamiyorsa fis o haliyle oynanamaz."""
    client, ids, _ = kupon_api
    kartlar = {k["id"]: k
               for k in client.get("/api/kuponlarim").json()["kuponlar"]}
    assert kartlar[ids["maruz"]]["mbs_engel"] is True
    assert kartlar[ids["won"]]["mbs_engel"] is False


def test_durum_filtresi_ve_gecersiz_durum_400(kupon_api):
    """Bilinmeyen filtre SESSIZ BOS LISTE dondurmez — kullanici 'kupon yok'
    sanirdi; istek gecersizdir."""
    client, _, _ = kupon_api
    for durum, adet in (("open", 3), ("won", 1), ("lost", 1), ("void", 1)):
        d = client.get(f"/api/kuponlarim?durum={durum}").json()
        assert len(d["kuponlar"]) == adet and d["durum"] == durum
        assert all(k["durum"] == durum for k in d["kuponlar"])
    assert client.get("/api/kuponlarim?durum=acik").status_code == 400


def test_kirpma_toplamla_bildirilir(kupon_db, monkeypatch):
    """LIMIT sessiz kalmaz: gosterilen/toplam ikisi de yanitta ve limit
    panel.KUPON_LIMIT'ten (tek kaynak) gelir."""
    from odds_sim import panel

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp, _ = kupon_db
    c = db.connect(dbp)
    for i in range(panel.KUPON_LIMIT):
        gun = (datetime.now(timezone.utc) + timedelta(days=9)).strftime(F)
        mid = db.upsert_match(c, league="E0", match_date=gun,
                              home_team=f"Ek{i}", away_team="X", source="t",
                              status="scheduled")
        _kupon(c, "single", "open", 2.0, 0.5, stake=100.0,
               legs=[(mid, 2.0, None)], created="2026-08-07T09:00:00Z")
    c.commit()
    c.close()
    d = TestClient(panel_api.create_app(db_path=dbp)) \
        .get("/api/kuponlarim").json()
    assert d["kirpma"]["gosterilen"] == panel.KUPON_LIMIT
    assert d["kirpma"]["toplam"] > panel.KUPON_LIMIT
    assert d["kirpma"]["limit"] == panel.KUPON_LIMIT
    # kirpilmis listede de her kartin ayaklari dolu (coupon_legs_for kapsami)
    assert all(k["ayaklar"] for k in d["kuponlar"])


def test_clv_tek_olcum_ve_expm1_ile_turetilir(kupon_api):
    """2026-08-11 karari: TEK olcum (readiness'in auto ayaklari) ve deger
    kapinin kendi buyuklugunden turetilir — ham log %-isaretiyle basilmaz."""
    client, _, _ = kupon_api
    k = client.get("/api/kuponlarim/dogrulama").json()["kapilar"]
    assert k["clv_n"] == 2 and k["clv_log"] is not None
    assert k["clv_yuzde"] == round(math.expm1(k["clv_log"]), 5)
    assert k["clv_yuzde"] != k["clv_log"]           # ayni sayi DEGILDIR


def test_kapilar_ucu_sayar_kapsam_on_sarttir(kupon_api):
    """Kapanis kapsami CLV'nin ON SARTIDIR, dorduncu kapi degil."""
    client, _, _ = kupon_api
    k = client.get("/api/kuponlarim/dogrulama").json()["kapilar"]
    assert k["kapi_sayisi"] == 3
    assert k["gecen"] == int(k["n_ok"]) + int(k["clv_ok"]) + int(k["logloss_ok"])
    assert k["clv_cov_min"] == 0.8 and k["clv_days_min"] == 10
    assert k["n_target"] == 300


def test_n_sayaci_yalniz_otomatik_ayaklari_sayar(kupon_api):
    """Kanit defteri source='auto' ayaklardan sayilir; elle acilan kupon
    sayaca girmez ve n_manual BILGI olarak bildirilir (etiket bunu soyler)."""
    client, _, _ = kupon_api
    k = client.get("/api/kuponlarim/dogrulama").json()["kapilar"]
    # sonuclanan auto ayaklar: won(1) + lost kombine(2) = 3; elle kupon acik
    assert k["n"] == 3 and k["n_manual"] == 0


def test_kalibrasyon_esik_altinda_nokta_uydurulmaz(kupon_api):
    from odds_sim import panel

    client, _, _ = kupon_api
    kal = client.get("/api/kuponlarim/dogrulama").json()["kalibrasyon"]
    assert kal["min_n"] == panel.KALIB_MIN_N
    assert kal["yeterli"] is False and kal["noktalar"] == []


def test_makas_fiyatlanmamis_doygunluk_bildirilir(kupon_api):
    """LIMIT 40 sessiz kalmaz: doygunsa SPA '40+' basabilmeli. Oran
    alanlarinin PAYDASI da gonderilir ('%12' tek basina kumeyi soylemez)."""
    from odds_sim import makas as makas_mod

    client, _, _ = kupon_api
    m = client.get("/api/kuponlarim/dogrulama").json()["makas"]
    assert m["fiyatlanmamis"]["tavan"] == makas_mod.NEAR_LEG_LIMIT
    assert m["fiyatlanmamis"]["doygun"] is False
    assert m["tekli_mbs_n"] >= 1 and m["tekli_n"] >= 1


def test_islem_gunlugu_gercek_para_ayrimi(kupon_api):
    """2026-08-10 beyani: kagit donemde ara sira GERCEK bahis var; defter
    bunu ayrimsiz degil acikca tasir."""
    client, _, _ = kupon_api
    islem = client.get("/api/kuponlarim/dogrulama").json()["islem"]
    assert islem["n"] == 2 and islem["gercek_n"] == 1
    assert islem["iptal_orani"] == 0.5


def test_kuponlarim_mutasyonlari_dogru_yeri_isaretler(api):
    """Gecis 2a: kupon sil / makas / islem gunlugu / kasa v2'ye geldi.

    Eskiden 'hepsi v1' diye olculuyordu; o iddia 2026-08-12'de yanlis oldu.
    Asil degismez test_v2_isaretli_mutasyonlarin_POST_rotasi_var'dir.
    """
    client, _ = api
    d = client.get("/api/kuponlarim").json()
    yer = {m["ad"]: m["yer"] for m in d["mutasyonlar"]}
    assert yer["Kupon sil (manuel)"] == "v2"
    assert yer["İşlem günlüğü"] == "v2"
    assert yer["Makas elle giriş"] == "v2"
    assert yer["Kupon kaydet"] == "v2"      # faz 2c (2026-08-12)


def test_kupon_uclari_yazim_kabul_etmez(api):
    client, _ = api
    for yol in ("/api/kuponlarim", "/api/kuponlarim/dogrulama"):
        for yontem in ("post", "put", "delete", "patch"):
            assert getattr(client, yontem)(yol).status_code == 405, (yol, yontem)


def test_kupon_uclari_kimlik_ister(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    for yol in ("/api/kuponlarim", "/api/kuponlarim/dogrulama"):
        assert client.get(yol).status_code == 401, yol


# ---- Butce uclari (v2 okuma sayfalari, 2026-08-12) ------------------------
# Ayirt edilen boyutlar: kasa 0 / kasa var; cari ayda won+lost+void+min-alti
# SONUCLANMIS + min-alti ACIK + acik(TL'li); ONCEKI ayda yalniz ACIK kupon
# (sonuclanan YOK — "onceki ay: sonuclanan kupon yok" nuansi ve RISK-02
# acik-cohort ayrimi ancak boyle olculur).

BUTCE_SIMDI = datetime(2026, 8, 10, 12, 0, tzinfo=timezone.utc)  # AY ORTASI


def _butce_kupon(c, status, stake, created, sonuc=None, price=2.0):
    """Dogrudan INSERT (kayit sinirinin kendisi test_coupon_save.py'de)."""
    ileri = (datetime.now(timezone.utc) + timedelta(days=3)).strftime(F)
    mid = db.upsert_match(c, league="E0", match_date=ileri,
                          home_team=f"B{created}{status}{stake}",
                          away_team="X", source="t", status="scheduled")
    cid = c.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source, stake_tl, stake_share)
           VALUES (?, 'single', ?, 0.5, 0.05, ?, 'auto', ?, 0.01)""",
        (created, price, status, stake)).lastrowid
    c.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                    price, prob, result)
           VALUES (?, ?, '1x2', 'H', ?, 0.5, ?)""",
        (cid, mid, price, sonuc))
    return cid


@pytest.fixture
def butce_db(tmp_path):
    from odds_sim import bankroll

    dbp = tmp_path / "butce.db"
    c = db.connect(dbp)
    db.init_db(c)
    bankroll.set_bankroll(c, 25000.0)
    # cari ay (Agustos)
    _butce_kupon(c, "won", 250.0, "2026-08-05T09:00:00Z", "won", price=2.5)
    _butce_kupon(c, "lost", 250.0, "2026-08-06T09:00:00Z", "lost")
    _butce_kupon(c, "void", 200.0, "2026-08-07T09:00:00Z", "void")
    _butce_kupon(c, "lost", 0.0, "2026-08-08T09:00:00Z", "lost")   # min alti SONUCLANMIS
    _butce_kupon(c, "open", 0.0, "2026-08-09T09:00:00Z")           # min alti ACIK
    _butce_kupon(c, "open", 300.0, "2026-08-09T10:00:00Z")         # TL'li acik
    # ONCEKI ay: yalniz ACIK kuponlar (sonuclanan YOK)
    _butce_kupon(c, "open", 150.0, "2026-07-20T09:00:00Z")
    _butce_kupon(c, "open", None, "2026-07-21T09:00:00Z")          # kasa katmansiz
    c.commit()
    c.close()
    return dbp


@pytest.fixture
def butce_api(butce_db, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    # 10.000 sim x her test kabul edilemez (0,2 sn); 200 ile ~16 kat hizli.
    # YAMA NOKTASI panel_api.BUTCE_SIMS — butce.N_SIMS yamasi ETKISIZDIR
    # (varsayilan argüman def aninda baglanir, olculdu).
    monkeypatch.setattr(panel_api, "BUTCE_SIMS", 200)
    monkeypatch.setattr(panel_api, "_simdi", lambda: BUTCE_SIMDI)
    return TestClient(panel_api.create_app(db_path=butce_db)), butce_db


def test_butce_uclari_kimlik_ister(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    for yol in ("/api/butce", "/api/butce/senaryo"):
        assert client.get(yol).status_code == 401, yol


def test_butce_uclari_yazim_kabul_etmez(butce_api):
    client, _ = butce_api
    for yol in ("/api/butce", "/api/butce/senaryo"):
        for yontem in ("post", "put", "delete", "patch"):
            assert getattr(client, yontem)(yol).status_code == 405, (yol, yontem)


@_AKIS_GEREKLI
def test_butce_bos_defterde_200(api):
    """Kasa tanimsiz + kupon yok: ay/onceki/projeksiyon null, senaryo tablosu
    yine cizilir (merdiven kasadan bagimsiz)."""
    client, _ = api
    d = client.get("/api/butce").json()
    assert d["ay"] is None and d["onceki"] is None and d["projeksiyon"] is None
    assert d["kasa"] == 0.0
    s = client.get("/api/butce/senaryo")
    assert s.status_code == 200 and len(s.json()["senaryolar"]) >= 1


def test_kasa_sifirken_bolme_yapilmaz(butce_api, monkeypatch):
    """acik_risk/kasa ve won/sonuclanan bolmeleri kasa=0'da
    ZeroDivisionError verir (inf DEGIL — olculdu), yani _f muhafizi GEC
    kalir. Blok tumden null olmali."""
    from odds_sim import bankroll

    _, dbp = butce_api
    c = db.connect(dbp)
    bankroll.set_bankroll(c, 0.0)
    c.commit()
    c.close()
    monkeypatch.setattr(panel_api, "_simdi", lambda: BUTCE_SIMDI)
    r = TestClient(panel_api.create_app(db_path=dbp)).get("/api/butce")
    assert r.status_code == 200
    assert r.json()["ay"] is None


def test_ay_defteri_month_status_ile_ayni(butce_api):
    """Uc kendi K/Z'sini HESAPLAMAZ — butce.month_status tek kaynaktir."""
    from odds_sim import butce

    client, dbp = butce_api
    ay = client.get("/api/butce").json()["ay"]
    c = db.connect(dbp)
    d = butce.month_status(c, now=BUTCE_SIMDI, bank=25000.0)
    c.close()
    assert ay["kod"] == d["month"] and ay["etiket"] == "Ağustos 2026"
    assert (ay["won"], ay["lost"], ay["void"]) == (d["won"], d["lost"], d["void"])
    assert ay["pnl"] == round(d["pnl"], 2)
    assert ay["acik"]["risk"] == round(d["open_risk"], 2)
    assert ay["acik"]["n_tum"] == d["open_n_all"]


def test_onceki_ayin_acik_kuponu_riske_girer(butce_api):
    """RISK-02: acik maruziyet AY COHORT'UNDAN bagimsizdir — onceki ayda
    acilan kupon ay dondugunde gorunmez olmamali."""
    client, _ = butce_api
    ay = client.get("/api/butce").json()["ay"]
    # cari ay: 1 TL'li acik (300) + min-alti acik; onceki ay: 150 + kasasiz
    assert ay["acik"]["risk"] == 450.0          # 300 + 150 (onceki aydan)
    assert ay["acik"]["n_tl"] == 2
    assert ay["acik"]["n_tum"] == 4             # kasa katmansiz + min alti dahil


def test_onceki_ay_yalniz_pnl_ve_sonuclanan(butce_api):
    """month_status'un acik alanlari COHORT'SUZDUR (su anin durumu); 'onceki
    ayin acigi' diye gosterilemez, bu yuzden API'ye HIC konmaz."""
    client, _ = butce_api
    onc = client.get("/api/butce").json()["onceki"]
    assert set(onc) == {"pnl", "sonuclanan"}
    # onceki ayda sonuclanan kupon YOK -> pnl 0 TL degil None
    assert onc["sonuclanan"] == 0 and onc["pnl"] is None


def test_min_alti_sonuclanan_ve_acik_ayrilir(butce_api):
    """'5 kupon · sanal K/Z +120 TL' iki farkli populasyonu birlestiriyordu:
    skipped ACIK min-altilari da sayar, skipped_pnl yalniz sonuclananlardan
    birikir."""
    client, _ = butce_api
    ay = client.get("/api/butce").json()["ay"]
    assert ay["skipped"] == 2 and ay["skipped_settled"] == 1


def test_isabet_sonuclanan_yoksa_None(api):
    client, _ = api
    d = client.get("/api/butce").json()
    assert d["ay"] is None       # kasa yok; isabet dali asagida ayrica olculur


def test_esikler_koddan_gelir(butce_api):
    """4000 / 0,0125 / 0,9 SPA'da sabitlenmez — v1 ikisini elle yaziyordu."""
    from odds_sim import bankroll, butce, value

    client, _ = butce_api
    e = client.get("/api/butce").json()["esikler"]
    assert e["ilk_bahis"] == round(bankroll.min_viable_bankroll(50.0), 2)
    assert e["kelly_tavan"] == round(value.KELLY_CAP, 6)
    assert e["kapsam_cizgisi"] == round(butce.FLOW_COVERAGE_LINE, 4)


@_AKIS_GEREKLI
def test_senaryo_satirlari_scenario_banks_ile_ayni(butce_api):
    from odds_sim import butce

    client, _ = butce_api
    s = client.get("/api/butce/senaryo").json()
    assert [r["kasa"] for r in s["senaryolar"]] == \
        [float(b) for b in butce.scenario_banks(25000.0)]
    assert sum(1 for r in s["senaryolar"] if r["mevcut"]) == 1
    assert s["ufuk_ay"] == butce.HORIZON_MONTHS


def test_dagilim_yuzdeliklerle_ayni_nesnede(butce_api):
    """UI-02: histogram ile P5/medyan/P95 AYNI ornekten gelir — biri varsa
    digeri de vardir, yarim gorunum yapisal olarak imkansiz."""
    client, _ = butce_api
    for r in client.get("/api/butce/senaryo").json()["senaryolar"]:
        assert (r["dagilim"] is None) == (r["p5"] is None), r["kasa"]


@_AKIS_GEREKLI
def test_histogram_int_serilesir_ve_kutle_tam(butce_api):
    """np.int64 JSON'a serilesmez ve TEK sayac tum ucu 500 yapar (olculdu)."""
    client, _ = butce_api
    r = next(x for x in client.get("/api/butce/senaryo").json()["senaryolar"]
             if x["dagilim"])
    d = r["dagilim"]
    assert len(d["kenar"]) == len(d["adet"]) + 1
    assert all(isinstance(a, int) for a in d["adet"])
    assert sum(d["adet"]) == 200          # BUTCE_SIMS yamasi
    assert all(k is not None for k in d["kenar"])


@_AKIS_GEREKLI
def test_blok_alanlari_ayri_nesnede(butce_api):
    """Ayni adli alanlar (p_zarar, p5...) FARKLI simulasyondan gelir ve
    olculen fark gercektir — tek duzeye karistirilamaz."""
    client, _ = butce_api
    r = next(x for x in client.get("/api/butce/senaryo").json()["senaryolar"]
             if x["dagilim"])
    assert set(r["blok"]) == {"p_zarar", "p5", "medyan", "p95", "mdd_medyan",
                              "sualti_medyan_ay", "sualti_p95_ay"}


def test_sim_n_uretim_varsayilani_10k(butce_db, monkeypatch):
    """BUTCE_SIMS YAMALANMADAN kosar: bir gun uretim 200'e dusurulurse
    panelin '10.000 simülasyon' cipi yalan soylerdi."""
    from odds_sim import butce

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    client = TestClient(panel_api.create_app(db_path=butce_db))
    assert client.get("/api/butce/senaryo").json()["sim_n"] == butce.N_SIMS \
        == 10_000


def test_akis_yoksa_defter_ayakta_senaryo_degrade(butce_api, tmp_path,
                                                  monkeypatch):
    """v1 burada TUM sayfayi durduruyordu (st.stop); oysa ay defteri akistan
    bagimsiz salt-SQL'dir ve cizilebilir."""
    from odds_sim import butce

    client, _ = butce_api
    monkeypatch.setattr(butce, "STREAM_PATH", tmp_path / "yok.csv")
    panel_api._AKIS = None
    d = client.get("/api/butce")
    assert d.status_code == 200
    veri = d.json()
    assert veri["ay"] is not None                  # defter AYAKTA
    assert veri["projeksiyon"] is None
    assert veri["akis_hata"]["kod"] == "akis-yok"
    s = client.get("/api/butce/senaryo")
    assert s.status_code == 200
    assert s.json()["senaryolar"] == [] and s.json()["akis"] is None


def test_bos_akis_zerodivision_vermez(butce_api, tmp_path, monkeypatch):
    """Baslik-only CSV: _playable_pool sifira boler ve UC fonksiyon birden
    patlar (olculdu) — kapi tek yerde, _akis() icinde."""
    from odds_sim import butce

    client, _ = butce_api
    bos = tmp_path / "bos.csv"
    bos.write_text("month,date,league,market,outcome,kelly8,price,won,match_id\n",
                   encoding="utf-8")
    monkeypatch.setattr(butce, "STREAM_PATH", bos)
    panel_api._AKIS = None
    assert client.get("/api/butce").json()["akis_hata"]["kod"] == "akis-bos"
    assert client.get("/api/butce/senaryo").json()["hata"]["kod"] == "akis-bos"


def test_akis_yolu_cagri_aninda_okunur(butce_api, tmp_path, monkeypatch):
    """TEL TESTI: STREAM_PATH varsayilan argümana birakilirsa monkeypatch
    SESSIZCE etkisiz kalir ve 'yoladim' yanilsamasi dogar."""
    from odds_sim import butce

    client, _ = butce_api
    kucuk = tmp_path / "kucuk.csv"
    kucuk.write_text(
        "month,date,league,market,outcome,kelly8,price,won,match_id\n"
        "2026-01,2026-01-05,E0,1x2,H,0.02,2.0,1,1\n"
        "2026-01,2026-01-06,E0,1x2,H,0.02,2.0,0,2\n"
        "2026-01,2026-01-07,E0,1x2,H,0.02,2.0,1,3\n",
        encoding="utf-8")
    monkeypatch.setattr(butce, "STREAM_PATH", kucuk)
    panel_api._AKIS = None
    panel_api._BUTCE_CACHE.clear()
    akis = client.get("/api/butce/senaryo").json()["akis"]
    assert akis["ayak"] == 3 and akis["ay"] == 1


def test_onbellek_akis_damgasi_degisince_duser(butce_api, tmp_path,
                                               monkeypatch):
    from odds_sim import butce

    client, _ = butce_api
    yol = tmp_path / "akis.csv"
    bas = "month,date,league,market,outcome,kelly8,price,won,match_id\n"
    satir = "2026-01,2026-01-0{i},E0,1x2,H,0.02,2.0,{w},{i}\n"
    yol.write_text(bas + "".join(satir.format(i=i, w=i % 2)
                                 for i in range(1, 9)), encoding="utf-8")
    monkeypatch.setattr(butce, "STREAM_PATH", yol)
    panel_api._AKIS = None
    ilk = client.get("/api/butce/senaryo").json()["akis"]["ayak"]
    yol.write_text(bas + "".join(satir.format(i=i, w=i % 2)
                                 for i in range(1, 5)), encoding="utf-8")
    ikinci = client.get("/api/butce/senaryo").json()["akis"]["ayak"]
    assert (ilk, ikinci) == (8, 4)


def test_butce_mutasyonlari_dogru_yeri_isaretler(butce_api):
    """Kasa gecis 2a'da v2'ye geldi; liste GERCEGI soylemeli.

    Eskiden 'hepsi v1' diye olculuyordu — o iddia 2026-08-12'de yanlis oldu
    ve ayni olgu DORT ucta ayri ayri yaziliydi. Artik tek kaynak
    (panel_api.MUTASYON_KUNYE); asil degismez asagidaki
    test_v2_isaretli_mutasyonlarin_POST_rotasi_var'dir.
    """
    client, _ = butce_api
    d = client.get("/api/butce").json()
    yer = {m["ad"]: m["yer"] for m in d["mutasyonlar"]}
    assert yer["Kasa ayarı"] == "v2"
    assert yer["Kupon kaydet"] == "v2"      # faz 2c (2026-08-12)


# ---- Deger Analizi ucu (v2 okuma sayfalari, 2026-08-12) -------------------
# Bu sayfa KARAR sayfasidir: kullanici buraya bakip bahis oynar. En tehlikeli
# ariza 500 degil BAYAT SONUCTUR — ekrandaki oran "su anki" degil "tarama
# anindaki" fiyattir ve yanlis onbellek anahtari sessizce yanlis fiyat gosterir.


def _deger_mac(c, ad, saat_sonra=3, fiyatlar=(2.0, 3.5, 4.0), cekim_saat=1,
               probs=(0.6, 0.25, 0.15), lig="E0", tahmin_saat=1):
    """Tam 1X2 marketi (3 sirket) + tahmin tasiyan yaklasan mac."""
    from odds_sim.model import model_name

    simdi = datetime.now(timezone.utc)
    mid = db.upsert_match(
        c, league=lig, match_date=(simdi + timedelta(hours=saat_sonra)).strftime(F),
        home_team=ad, away_team=f"{ad}-D", source="t", status="scheduled")
    cekildi = (simdi - timedelta(hours=cekim_saat)).strftime(F)
    for b in ("b1", "b2", "b3"):
        for o, p in zip(("H", "D", "A"), fiyatlar):
            db.insert_odds(c, mid, b, "1x2", o, p, cekildi)
    uretildi = (simdi - timedelta(hours=tahmin_saat)).strftime(F)
    for o, p in zip(("H", "D", "A"), probs):
        db.upsert_prediction(c, mid, "1x2", o, p, model_name(lig), uretildi)
    return mid


@pytest.fixture
def deger_db(tmp_path):
    from odds_sim import bankroll

    dbp = tmp_path / "deger.db"
    c = db.connect(dbp)
    db.init_db(c)
    bankroll.set_bankroll(c, 25000.0)
    # OYNANABILIR: 1x2 orani 2,00 tavaninin ALTINDA
    ids = {"gecen": _deger_mac(c, "Gecen", fiyatlar=(1.9, 3.6, 4.2))}
    # KAPIDA KALAN: oran tavani asildi (gate_reason "Maç sonucu kapısı")
    ids["kapida"] = _deger_mac(c, "Kapida", fiyatlar=(3.2, 3.4, 2.3),
                               probs=(0.45, 0.3, 0.25))
    # BAYAT ORAN: cekim MAX_ODDS_AGE_H'den eski -> listeye HIC girmez
    ids["bayat"] = _deger_mac(c, "Bayat", cekim_saat=40)
    # BASLAMIS mac -> drop_started duser
    ids["basladi"] = _deger_mac(c, "Basladi", saat_sonra=-2)
    c.commit()
    c.close()
    return dbp, ids


@pytest.fixture
def deger_api(deger_db, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    dbp, ids = deger_db
    return TestClient(panel_api.create_app(db_path=dbp)), ids, dbp


def test_deger_ucu_kimlik_ister(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "oidc")
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    client = TestClient(panel_api.create_app(db_path=tmp_path / "t.db"))
    assert client.get("/api/deger").status_code == 401


def test_deger_ucu_yazim_kabul_etmez(deger_api):
    client, _, _ = deger_api
    for yontem in ("post", "put", "delete", "patch"):
        assert getattr(client, yontem)("/api/deger").status_code == 405, yontem


def test_deger_bos_defterde_200(api):
    """Aday yok gunu: v1'in toplayicisi burada KOLONSUZ cerceve donduruyor
    ve sonraki her kolon erisimi KeyError veriyor — kurulumda gorunmez,
    ilk bos gunde canlida patlar."""
    client, _ = api
    r = client.get("/api/deger")
    assert r.status_code == 200
    d = r.json()
    assert d["secimler"] == [] and d["basarisiz_ligler"] == []
    assert d["tarandi"].endswith("Z")


def test_deger_secimleri_serilesir_ve_siralanir(deger_api):
    """np.int64 ve np.bool_ JSON'a serilesmez (olculdu); .iloc[] deseni
    yasak, to_dict('records') Python natifi verir. Sira EV azalan."""
    client, ids, _ = deger_api
    r = client.get("/api/deger")
    assert r.status_code == 200, r.text[:400]
    d = r.json()
    mac_idler = {s["mac_id"] for s in d["secimler"]}
    assert ids["gecen"] in mac_idler
    # bayat oranli ve baslamis mac listede OLMAMALI
    assert ids["bayat"] not in mac_idler and ids["basladi"] not in mac_idler
    assert all(isinstance(s["mac_id"], int) for s in d["secimler"])
    assert all(isinstance(s["oynanabilir"], bool) for s in d["secimler"])
    evler = [s["ev"] for s in d["secimler"]]
    assert evler == sorted(evler, reverse=True)


def test_deger_kickoff_damgasi_Z_sonekli(deger_api):
    """value_picks 'date' alanini Z'SIZ 16 karakter uretir; tarayicida
    new Date('2026-08-22T16:30') YEREL saat sayilir ve Istanbul'da 3 saat
    kaydirir."""
    client, _, _ = deger_api
    for s in client.get("/api/deger").json()["secimler"]:
        assert s["kickoff"]["tam"] is True
        assert s["kickoff"]["iso"].endswith("Z"), s["kickoff"]


def test_gerekce_value_gate_reason_ile_birebir(deger_api):
    """Panel kapi gerekcesini UYDURMAZ: value.gate_reason tek kaynaktir
    ve gecen secimde "" DEGIL null doner (bosluk 'eksik veri' demek olurdu)."""
    from odds_sim import value

    client, _, _ = deger_api
    for s in client.get("/api/deger").json()["secimler"]:
        beklenen = value.gate_reason(s["lig"], s["market"], s["oran"], s["ev"])
        assert s["kapi_gerekce"] == (beklenen or None)
        assert (s["kapi_gerekce"] is None) == s["oynanabilir"]


def test_deger_kapida_kalan_secim_gerekce_tasir(deger_api):
    client, ids, _ = deger_api
    d = client.get("/api/deger").json()
    kapida = [s for s in d["secimler"] if s["mac_id"] == ids["kapida"]]
    assert kapida, "kapida kalan mac listede olmali (panel gosterir, oynatmaz)"
    assert any(not s["oynanabilir"] and s["kapi_gerekce"] for s in kapida)


def test_deger_esikleri_koddan_gelir(deger_api):
    """4000/0,0125/36/2,00 gibi sayilar SPA'da sabitlenmez."""
    from odds_sim import value

    client, _, _ = deger_api
    e = client.get("/api/deger").json()["esikler"]
    assert e["oran_saat"] == value.MAX_ODDS_AGE_H
    assert e["tahmin_saat"] == value.MAX_PRED_AGE_H
    assert e["max_ev"] == round(value.MAX_EV, 4)
    assert e["max_oran_1x2"] == value.MAX_PRICE_1X2
    assert e["min_sirket"] == value.MIN_BOOKMAKERS
    assert e["totals_ligleri"] == sorted(value.TOTALS_VALUE_LEAGUES)
    assert e["ttl_sn"] == panel_api.DEGER_TTL_SN


def test_rutin_blend_koddan_gelir(deger_api):
    """SPA 'kesif modu' bandini sabit yazmaz: rutinin agirligi API'den."""
    from odds_sim import value

    client, _, _ = deger_api
    d = client.get("/api/deger").json()
    assert d["rutin_blend"] == value.LIVE_BLEND == 0.5
    assert d["blend"] == 0.5


def test_blend_araligi_disi_422(deger_api):
    """Ciplak float parametre '?blend=nan' icin 200 + SESSIZCE BOS LISTE
    verirdi (NaN p_est'e sizar) ve kullanici 'bugun firsat yok' okurdu."""
    client, _, _ = deger_api
    for ham in ("nan", "inf", "1.5", "-0.1"):
        assert client.get(f"/api/deger?blend={ham}").status_code == 422, ham


def test_blend_kuantalanir(deger_api, monkeypatch):
    """Kuantalanmamis blend her farkli ondalikta yeni anahtar acar, tam
    tarama bedelini oder ve LRU'yu bosaltir."""
    from odds_sim import value

    client, _, _ = deger_api
    sayac = {"n": 0}
    gercek = value.value_picks

    def sayan(*a, **k):
        sayac["n"] += 1
        return gercek(*a, **k)

    monkeypatch.setattr(value, "value_picks", sayan)
    panel_api._DEGER_CACHE.clear()
    assert client.get("/api/deger?blend=0.5").json()["blend"] == 0.5
    ilk = sayac["n"]
    assert client.get("/api/deger?blend=0.5000001").json()["blend"] == 0.5
    assert sayac["n"] == ilk, "kuantalanmis blend YENIDEN taramamali"


def test_onbellek_ayni_anahtarda_yeniden_taramaz(deger_api, monkeypatch):
    from odds_sim import value

    client, _, _ = deger_api
    sayac = {"n": 0}
    gercek = value.value_picks
    monkeypatch.setattr(value, "value_picks",
                        lambda *a, **k: (sayac.__setitem__("n", sayac["n"] + 1),
                                         gercek(*a, **k))[1])
    panel_api._DEGER_CACHE.clear()
    client.get("/api/deger")
    ilk = sayac["n"]
    assert ilk > 0
    client.get("/api/deger")
    assert sayac["n"] == ilk


def test_onbellek_ttl_dolunca_yeniden_taranir(deger_api, monkeypatch):
    """TTL'SIZ onbellek I-07'yi SESSIZCE GERI ALIR: tazelik kapisi SAAT ile
    calisir, veri hic degismeden bir mac+market bayatlayabilir."""
    from odds_sim import value

    client, _, _ = deger_api
    sayac = {"n": 0}
    gercek = value.value_picks
    monkeypatch.setattr(value, "value_picks",
                        lambda *a, **k: (sayac.__setitem__("n", sayac["n"] + 1),
                                         gercek(*a, **k))[1])
    panel_api._DEGER_CACHE.clear()
    client.get("/api/deger")
    ilk = sayac["n"]
    ileri = datetime.now(timezone.utc) + timedelta(
        seconds=panel_api.DEGER_TTL_SN + 60)
    monkeypatch.setattr(panel_api, "_simdi", lambda: ileri)
    client.get("/api/deger")
    assert sayac["n"] > ilk


def test_onbellek_yeni_oranla_duser(deger_api, monkeypatch):
    """Veri surumu degisince TTL icinde bile yeniden taranir."""
    from odds_sim import value

    client, _, dbp = deger_api
    sayac = {"n": 0}
    gercek = value.value_picks
    monkeypatch.setattr(value, "value_picks",
                        lambda *a, **k: (sayac.__setitem__("n", sayac["n"] + 1),
                                         gercek(*a, **k))[1])
    panel_api._DEGER_CACHE.clear()
    client.get("/api/deger")
    ilk = sayac["n"]
    c = db.connect(dbp)
    mid = c.execute("SELECT id FROM matches LIMIT 1").fetchone()[0]
    db.insert_odds(c, mid, "b4", "1x2", "H", 1.95,
                   datetime.now(timezone.utc).strftime(F))
    c.commit()
    c.close()
    client.get("/api/deger")
    assert sayac["n"] > ilk


def test_turetilmis_oran_yasi_TTL_icinde_bile_duser(deger_api, monkeypatch):
    """ASIL I-07 TESTI: tarama onbellekte dururken gecen sure oran yasina
    EKLENIR; 35 saatlik cekim iki saat sonra kapiyi gecemez. Veri surumu
    degismedigi icin yalniz TTL'e bakan bir tasarim bunu KACIRIRDI."""
    from odds_sim import bankroll

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp = deger_api[2].parent / "yas.db"
    c = db.connect(dbp)
    db.init_db(c)
    bankroll.set_bankroll(c, 25000.0)
    # cekim 35,6 saatlik: kapiya 24 dakika var. Ilerleme TTL'in ICINDE
    # kalmali (50 dk < 3600 sn), yoksa onbellek zaten duser ve yeniden
    # tarama gercek duvar saatiyle yas hesaplar — test kendi olcmek
    # istedigi seyi olcmez.
    _deger_mac(c, "Sinirda", saat_sonra=12, cekim_saat=35.6,
               fiyatlar=(1.9, 3.6, 4.2))
    c.commit()
    c.close()
    panel_api._DEGER_CACHE.clear()
    client = TestClient(panel_api.create_app(db_path=dbp))
    assert client.get("/api/deger").json()["secimler"], "35,6 saatlik cekim gecmeli"
    ileri = datetime.now(timezone.utc) + timedelta(minutes=50)
    monkeypatch.setattr(panel_api, "_simdi", lambda: ileri)
    d = client.get("/api/deger").json()
    assert d["secimler"] == [], "37 saate ulasan cekim DUSMELI (MAX_ODDS_AGE_H)"
    assert d["yas_sn"] > 0


def test_kickoff_suzgeci_onbellek_sonrasi_uygulanir(deger_api, monkeypatch):
    """RISK-01: tarama 1 saate kadar onbellekte, mac o pencerede baslayabilir."""
    client, _, _ = deger_api
    panel_api._DEGER_CACHE.clear()
    assert client.get("/api/deger").json()["secimler"]
    ileri = datetime.now(timezone.utc) + timedelta(hours=5)
    monkeypatch.setattr(panel_api, "_simdi", lambda: ileri)
    # 3 saat sonraki maclar artik baslamis; yeniden TARAMA olmadan dusmeli
    assert client.get("/api/deger").json()["secimler"] == []


def test_onbellek_blend_ekseninde_ayrisir(deger_api):
    """blend p_est/EV/kelly8/oynanabilir uretir — ayri onbellek girdisi
    olmali. blend=0 (saf piyasa) BILEREK kullanilmaz: o durumda EV marj
    kadar negatiftir ve min_ev=0 kapisi TUM satirlari duser (gercek
    davranis, ayri testte kilitli)."""
    client, _, _ = deger_api
    a = client.get("/api/deger?blend=0.5").json()
    b = client.get("/api/deger?blend=1").json()
    assert a["blend"] == 0.5 and b["blend"] == 1.0
    ev_a = {s["anahtar"]: s["ev"] for s in a["secimler"]}
    ev_b = {s["anahtar"]: s["ev"] for s in b["secimler"]}
    ortak = set(ev_a) & set(ev_b)
    assert ortak and any(ev_a[k] != ev_b[k] for k in ortak)


def test_saf_piyasa_gorunumunde_aday_kalmaz(deger_api):
    """blend=0'da p_est = marji temizlenmis PIYASA olasiligidir; EV alinan
    fiyata gore yaklasik SIFIRDIR ve pozitif-EV kapisi listeyi bosaltir.
    Bu bir ariza degil, sistemin sinyalinin model-piyasa AYRISMASI
    oldugunun kanitidir — panel bunu 'kesif gorunumu' bandiyla soyler."""
    client, _, _ = deger_api
    assert client.get("/api/deger?blend=0").json()["secimler"] == []


def test_maruziyet_open_match_ids_semantigi(deger_api):
    """coupon.open_match_ids (TEK acik kupon da sayar) — panel'in
    exposed_match_ids'i DEGIL: o HAVING COUNT>1 ile yalniz IHLALI sayar ve
    rozet neredeyse hic gorunmezdi."""
    client, ids, dbp = deger_api
    c = db.connect(dbp)
    cid = c.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source)
           VALUES ('2026-08-01T09:00:00Z','single',1.9,0.55,0.05,'open','auto')"""
    ).lastrowid
    c.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                    price, prob)
           VALUES (?, ?, '1x2', 'H', 1.9, 0.55)""", (cid, ids["gecen"]))
    c.commit()
    c.close()
    panel_api._DEGER_CACHE.clear()
    d = client.get("/api/deger").json()
    maruz = {s["mac_id"] for s in d["secimler"] if s["maruziyet"]}
    assert ids["gecen"] in maruz
    assert ids["kapida"] not in maruz
    # 2026-09-05 (Hakan): rozet MAC bazlidir; satir acik kuponun kendi
    # secimini de tasir ki "AÇIK KUPON" bu secim oynandi diye okunmasin.
    gecen = next(s for s in d["secimler"] if s["mac_id"] == ids["gecen"])
    assert gecen["acik_kuponlar"] == [{
        "id": cid, "market": "1x2", "market_ad": fmt.market_label("1x2"),
        "secim_ad": fmt.outcome_label("1x2", "H")}]
    assert all(s["acik_kuponlar"] == [] for s in d["secimler"]
               if not s["maruziyet"])
    # TEK KAYNAK: open_match_ids, open_legs_by_match'ten turer
    from odds_sim import coupon as coupon_mod
    c = db.connect(dbp)
    try:
        assert set(coupon_mod.open_legs_by_match(c)) == coupon_mod.open_match_ids(c)
    finally:
        c.close()


def test_pay_tl_uc_anlami(deger_api, monkeypatch):
    """null = kasa tanimsiz, 0 = min alti (oynanmaz), >0 = tutar."""
    from odds_sim import bankroll

    client, _, dbp = deger_api
    assert any(s["pay_tl"] is not None
               for s in client.get("/api/deger").json()["secimler"])
    c = db.connect(dbp)
    bankroll.set_bankroll(c, 0.0)
    c.commit()
    c.close()
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    d = TestClient(panel_api.create_app(db_path=dbp)).get("/api/deger").json()
    assert all(s["pay_tl"] is None for s in d["secimler"])


def test_basarisiz_lig_sayfayi_dusurmez(deger_api, monkeypatch):
    """Tek ligin taramasi patlarsa sayfa DIGER liglerle cizilir."""
    from odds_sim import value

    client, _, _ = deger_api
    panel_api._DEGER_CACHE.clear()

    def patla(conn, lig, **k):
        raise RuntimeError("tarama patladi")

    monkeypatch.setattr(value, "value_picks", patla)
    r = client.get("/api/deger")
    assert r.status_code == 200
    d = r.json()
    assert d["secimler"] == [] and d["basarisiz_ligler"]
    assert d["basarisiz_ligler"][0]["lig"] == "E0"


def test_deger_mutasyonlari_dogru_yeri_isaretler(deger_api):
    client, _, _ = deger_api
    d = client.get("/api/deger").json()
    assert d["mutasyonlar"] and all(m["yer"] in ("v1", "v2")
                                    for m in d["mutasyonlar"])
    assert "Kupon kaydet" in {m["ad"] for m in d["mutasyonlar"]}


# ======================= OZET (v2'nin SON okuma sayfasi) =====================

def test_ozet_temel_sema(api):
    client, (gelecek, basladi) = api
    r = client.get("/api/ozet")
    assert r.status_code == 200
    d = r.json()
    for alan in ("kpi", "kapilar", "kalibrasyon", "degerli_secimler",
                 "yaklasan", "tarama", "void_denetim"):
        assert alan in d, alan
    # `kupon_oner_v1` bayragi 2026-08-12'de KALDIRILDI: faz 2c'den sonra
    # Kupon Oner v2'de ve bayrak yanlis bilgi tasiyordu. Ozet artik iki
    # tekli fisi KENDISI cizer (salt gosterge; kayit Kupon Oner'de).
    assert "kupon_oner_v1" not in d


def test_ozet_lig_adi_kisa_ad_olarak_gelir(api):
    """Ozet lig hucresi KOD degil AD gosterir (v1 `league_short` paritesi).

    v2 bir donem ham kodu ("SP1") basiyordu — §13 onu bir veritabani alani
    sayar ve iki panel ayni satiri farkli adlandiriyordu. Ad SUNUCUDAN
    gelir: SPA'da ikinci bir lig-adi tablosu tutmak ayrisma kaynagidir.
    """
    client, _ = api
    d = client.get("/api/ozet").json()
    assert d["yaklasan"], "fikstur yoksa test bir sey olcmez"
    for satir in d["yaklasan"] + d["degerli_secimler"]:
        assert "lig_ad" in satir
        if satir["lig"]:
            assert satir["lig_ad"] == fmt.league_short(satir["lig"])
            # Bilinen bir lig kodu HAM KOD olarak donmemeli
            if satir["lig"] in fmt.LEAGUE_SHORT:
                assert satir["lig_ad"] != satir["lig"]


def test_lig_kisa_adi_TEK_KAYNAK(api):
    """Kisa lig adi TEK kaynaktan (fmt) gelir; API kendi kopyasini tasimaz.

    LEAGUE_SHORT bir donem v1 app.py'de yasiyordu ve iki panel ayrisiyordu;
    v1 2026-09-02'de silindi, kilit artik API kaynagina bakar.
    """
    from pathlib import Path

    kaynak = Path(panel_api.__file__).read_text(encoding="utf-8")
    assert "LEAGUE_SHORT = " not in kaynak, "panel_api kendi LEAGUE_SHORT kopyasini tasiyor"
    assert "fmt.league_short(" in kaynak or "league_short(" in kaynak
    assert fmt.league_short("B1") == "Pro League"
    # Bilinmeyen kod OLDUGU GIBI doner (uzun `league_label`e DUSMEZ —
    # "Championship (alt lig)" tam da kacinilan tasmayi yaratirdi)
    assert fmt.league_short("E0B") == "E0B"


def test_ozet_basladi_maci_yaklasanda_yok(api):
    """O-03: kickoff'u gecen mac hicbir listede aday degil."""
    client, (gelecek, basladi) = api
    d = client.get("/api/ozet").json()
    idler = {y["match_id"] for y in d["yaklasan"]}
    assert gelecek in idler
    assert basladi not in idler
    assert all(s["match_id"] != basladi for s in d["degerli_secimler"])


def test_ozet_kapilari_dogrulama_ucuyla_BIREBIR_ayni(api):
    """2026-08-11 dersi: ayni readiness'i iki yuzey FARKLI gosteremez.

    v1'de Ozet ham log CLV'yi %-isaretiyle basiyor, Kuponlarim expm1
    gosteriyordu. v2'de iki uc ayni _kapilar_blok'u dondurur; bu test
    ayrisirlarsa kirilir.
    """
    client, _ = api
    ozet = client.get("/api/ozet").json()
    dog = client.get("/api/kuponlarim/dogrulama").json()
    assert ozet["kapilar"] == dog["kapilar"]
    assert ozet["kalibrasyon"] == dog["kalibrasyon"]


def test_ozet_void_denetimi_YAZMAZ(api, seeded_db):
    """settle.void_played_audit log=True ile status_log'a INSERT eder ve
    query_only altinda ARALIKLI 500 verirdi. Uc log=False cagirmali."""
    client, _ = api
    dbp, _ = seeded_db
    assert client.get("/api/ozet").status_code == 200
    c = db.connect(dbp)
    try:
        assert c.execute("SELECT COUNT(*) FROM status_log").fetchone()[0] == 0
    finally:
        c.close()


def test_ozet_kpi_sayilari_tam_sayi_ve_serilesir(api):
    client, _ = api
    k = client.get("/api/ozet").json()["kpi"]
    for alan in ("tahminli_mac", "bugun_mac", "bugun_lig", "yeni_firsat",
                 "maruziyetli", "acik_kupon", "sonuclanan"):
        assert isinstance(k[alan], int), alan
    # numpy int64/inf serilesmez: yanit zaten 200 dondugu icin gecti,
    # ama kar/zarar None ya da float olmali (inf DEGIL).
    assert k["kar_zarar"] is None or isinstance(k["kar_zarar"], float)


def test_ozet_yeni_firsat_maruziyeti_duser(api, seeded_db):
    """Acik kuponu olan maca ikinci kupon HICBIR YOLDAN acilamaz; sayan
    taraf bunu yok sayarsa kart 'yapilabilecek is'i fazla gosterir."""
    # coupon fonksiyon ICINDE import ediliyor -> pa.coupon yok, kaynak
    # modul yamalanir.
    from odds_sim import coupon as coupon_mod
    from odds_sim import panel_api as pa

    client, (gelecek, _) = api
    import pandas as pd
    sahte = pd.DataFrame([{
        "match_id": gelecek, "league": "E0", "match": "Ev - Dep",
        "date": "2026-08-15T18:00:00Z", "market": "1x2", "outcome": "H",
        "price": 1.80, "bookmaker": "bet365", "p_model": 0.6,
        "p_market": 0.55, "p_est": 0.58, "ev": 0.04, "kelly8": 0.01,
        "tradeable": True, "odds_age_h": 1.0, "gate_reason": "",
    }])
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pa, "_deger_tara",
                   lambda c, b: (sahte, pa._simdi(), {"E0": 1}, []))
        mp.setattr(coupon_mod, "open_match_ids", lambda c: [gelecek])
        d = client.get("/api/ozet").json()
    assert d["kpi"]["maruziyetli"] == 1
    assert d["kpi"]["yeni_firsat"] == 0
    assert d["degerli_secimler"][0]["maruziyet"] is True
    # acik kuponun secimi de tasinir (2026-09-05); burada open_match_ids
    # yamali ve gercek acik ayak yok -> alan VAR ama liste bos
    assert isinstance(d["degerli_secimler"][0]["acik_kuponlar"], list)


# ==================== MUTASYON UCLARI (gecis 2a) =============================
#
# Izolasyon: audit zinciri, cooldown/idempotency durumu ve joblock GERCEK
# data/ dizinine yaziyor (yollar db.DB_PATH.parent'tan turetilir). Testler
# onlari tmp'ye cekmeli — yoksa yerel denetim gunlugune yazarlar ve birbirinin
# cooldown'ina takilirlar. Uretim kodunda dikis YOK: audit yolu ENV'den,
# operations.STATE_PATH ve joblock.LOCK_DIR modul sabiti olarak okunuyor.

@pytest.fixture
def yazan(seeded_db, monkeypatch, tmp_path):
    from odds_sim import joblock, operations

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "t" * 32)
    monkeypatch.setenv("AUDIT_LOG_PATH", str(tmp_path / "audit.jsonl"))
    monkeypatch.setattr(operations, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    dbp, ids = seeded_db
    return TestClient(panel_api.create_app(db_path=dbp)), ids, tmp_path


BASLIK = {"X-Odds-Panel": "1"}


def test_kasa_yazilir_ve_kalici(yazan):
    client, _, _ = yazan
    r = client.post("/api/kasa", json={"tutar": 12500}, headers=BASLIK)
    assert r.status_code == 200, r.text
    assert r.json()["kasa"] == pytest.approx(12500.0)
    assert client.get("/api/kabuk").json()["kasa"] == pytest.approx(12500.0)


def test_mutasyon_CSRF_basligi_olmadan_reddedilir(yazan):
    """Cerez SameSite=Lax oldugu icin caprazsite POST'ta cerez gitmez —
    taban koruma var. Ozel baslik sarti ikinci katman: tarayici caprazsite
    bir fetch'e ozel baslik ekleyemez (CORS on-ucus gerekir, sunucuda CORS
    middleware YOK). Baslik yoksa istek panel arayuzunden gelmiyordur."""
    client, _, _ = yazan
    r = client.post("/api/kasa", json={"tutar": 999})
    assert r.status_code == 403
    assert "baslig" in r.json()["detail"].lower()
    # yazim OLMAMALI
    assert client.get("/api/kabuk").json()["kasa"] != pytest.approx(999.0)


def test_kasa_cooldown_ikinci_istegi_429_yapar(yazan):
    client, _, _ = yazan
    assert client.post("/api/kasa", json={"tutar": 1000},
                       headers=BASLIK).status_code == 200
    r = client.post("/api/kasa", json={"tutar": 2000}, headers=BASLIK)
    assert r.status_code == 429
    assert client.get("/api/kabuk").json()["kasa"] == pytest.approx(1000.0)


def test_kasa_negatif_tutari_SESSIZCE_kirpmaz(yazan):
    """set_bankroll negatifi 0'a kirpiyor; sessiz kirpma yerine ACIK red —
    kullanici yazdiginin ne oldugunu gormeli."""
    client, _, _ = yazan
    assert client.post("/api/kasa", json={"tutar": -5},
                       headers=BASLIK).status_code == 422


def test_viewer_mutasyon_yapamaz_ve_kabuk_salt_okur_der(yazan, monkeypatch):
    from odds_sim import panel_auth, security

    client, _, _ = yazan
    monkeypatch.setattr(panel_auth, "LOCAL_IDENTITY", security.Identity(
        email="izleyici@localhost", name="Izleyici", role="viewer"))
    assert client.get("/api/kabuk").json()["kasa_salt_okur"] is True
    r = client.post("/api/kasa", json={"tutar": 777}, headers=BASLIK)
    assert r.status_code == 403
    assert "admin" in r.json()["detail"].lower()


def test_islem_gecersiz_karari_reddeder(yazan):
    """Karar kumesi KAPALI: rapor gercek/olcum ayrimini bu degerlere gore
    yapiyor ('oynandi' olcum, 'oynandi-gercek' gercek para, 'iptal')."""
    client, _, _ = yazan
    r = client.post("/api/islem",
                    json={"kupon_id": 1, "karar": "belki", "oran": 2.0},
                    headers=BASLIK)
    assert r.status_code == 422


def test_makas_kotasyonu_taban_orani_reddeder(yazan):
    """1.00 ve alti 'fiyat yok' yer tutucusudur (makas.add_quote reddeder);
    uc onu semada keser."""
    client, _, _ = yazan
    r = client.post("/api/makas/kotasyon",
                    json={"ayak_id": 1, "oran": 1.0}, headers=BASLIK)
    assert r.status_code == 422


def test_otomatik_kupon_silinemez_ve_gerekce_ACIK_doner(yazan):
    """Kanit defteri korumasi: source='auto' silinemez. Kural reddi
    kullaniciya AYNEN soylenmeli (v1 _admin_mutation ayrimi) — 500 ile
    genellestirilirse teshis edilemez."""
    from odds_sim import db as dbmod

    client, (gelecek, _), _ = yazan
    dbp = client.app.state.db_path
    c = dbmod.connect(dbp)
    cid = c.execute(
        """INSERT INTO coupons (kind, status, source, total_price, win_prob,
                                ev, created_at)
           VALUES ('single', 'open', 'auto', 1.8, 0.6, 0.05, '2026-08-12T06:00:00Z')"""
    ).lastrowid
    c.commit()
    c.close()

    r = client.post(f"/api/kupon/{cid}/sil", headers=BASLIK)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]          # bos degil: gerekce tasiniyor
    c = dbmod.connect(dbp)
    try:
        assert c.execute("SELECT COUNT(*) FROM coupons WHERE id=?",
                         (cid,)).fetchone()[0] == 1     # SILINMEDI
    finally:
        c.close()


def test_manuel_kupon_silinir_ve_audit_zincirine_yazilir(yazan):
    from odds_sim import audit
    from odds_sim import db as dbmod

    client, _, tmp = yazan
    dbp = client.app.state.db_path
    c = dbmod.connect(dbp)
    cid = c.execute(
        """INSERT INTO coupons (kind, status, source, total_price, win_prob,
                                ev, created_at)
           VALUES ('single', 'open', 'manual', 1.8, 0.6, 0.05, '2026-08-12T06:00:00Z')"""
    ).lastrowid
    c.commit()
    c.close()

    r = client.post(f"/api/kupon/{cid}/sil", headers=BASLIK)
    assert r.status_code == 200, r.text
    c = dbmod.connect(dbp)
    try:
        assert c.execute("SELECT COUNT(*) FROM coupons WHERE id=?",
                         (cid,)).fetchone()[0] == 0
    finally:
        c.close()
    # Denetim zinciri: mutasyon kayda gecmis VE zincir dogrulaniyor
    kayitlar = (tmp / "audit.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert any("coupon_delete_manual" in k for k in kayitlar)
    audit.verify_chain(tmp / "audit.jsonl")


def test_okuma_uclari_hala_query_only(yazan):
    """Yazim yolu acildi ama OKUMA rotalari motor duzeyinde salt-okur
    KALMALI: _yaz_conn yalniz mutasyon rotalarinda kullanilir."""
    client, _, _ = yazan
    assert client.get("/api/ozet").status_code == 200
    # /api/veri-yonetimi salt okur bir uctur; yazim denemesi olmadigi icin
    # 200 doner — asil kilit _conn'daki PRAGMA'dir (test_veri_ucu_salt_okur).
    assert client.get("/api/veri-yonetimi").status_code == 200


def test_v2_isaretli_mutasyonlarin_POST_rotasi_var(api):
    """ASIL DEGISMEZ: kunye 'v2' diyorsa o mutasyonun GERCEKTEN bir yazim
    ucu olmali; 'v1' diyorsa OLMAMALI.

    Bu test olmadan isaret ile kod sessizce ayrisir — gecis 2a'da birebir
    oldu: kasa/kupon-sil v2'ye gecti ama Butce ve Deger uclari hala "v1'de"
    diyordu (kullaniciya yanlis yer soyleniyordu). Sayim mekaniktir:
    /api/auth/* disindaki POST rotalarinin sayisi, kunyede v2 isaretli
    mutasyon sayisina esit olmali.
    """
    client, _ = api

    def _post_yollari(rotalar):
        # FastAPI bu surumde include_router'i DUZLESTIRMIYOR: app.routes
        # icinde _IncludedRouter sarmalayicilari duruyor, dolayisiyla duz
        # tarama HIC POST bulamaz (olculdu: 0 rota) ve test sessizce
        # "hepsi yolunda" derdi. Ozyinelemeli inmek SART.
        out = set()
        for r in rotalar:
            # _IncludedRouter gercek rotalari `original_router` altinda
            # tutuyor; `routes` YOK. Ikisine de bakilir.
            ic = getattr(r, "routes", None)
            if ic is None:
                asil = getattr(r, "original_router", None)
                ic = getattr(asil, "routes", None) if asil else None
            if ic:
                out |= _post_yollari(ic)
            yol = getattr(r, "path", None)
            if yol and "POST" in (getattr(r, "methods", None) or set()):
                out.add(yol)
        return out

    post_yollari = {
        y for y in _post_yollari(client.app.routes)
        if y.startswith("/api/") and not y.startswith("/api/auth/")
    }
    assert post_yollari, "hic POST rotasi bulunamadi — tarama bozuk"

    # Esleme ACIK yazilir: bir mutasyon BIRDEN COK rotaya karsilik gelebilir
    # (kupon silme tekil + toplu). Salt sayi esitligi yanlis degismezdir.
    BEKLENEN = {
        "bankroll_set": {"/api/kasa"},
        "coupon_delete": {"/api/kupon/{kupon_id}/sil",
                          "/api/kupon/manuel-sil-tumu"},
        "quote_add": {"/api/makas/kotasyon"},
        "execution_log": {"/api/islem"},
        # faz 2b: uzun suren isler (senkron; is modeli olculmeden kurulmadi)
        "fetch_odds": {"/api/veri/oran-cek"},
        "predict": {"/api/veri/tahmin-uret"},
        "settle": {"/api/veri/sonuc-isle"},
        # faz 2c: uretim GET (salt okur), kaydetme tek POST
        "coupon_save": {"/api/kupon/kaydet"},
    }
    v2 = {k for k, v in panel_api.MUTASYON_KUNYE.items() if v[1] == "v2"}
    assert set(BEKLENEN) == v2, (
        "kunyede v2 isaretli mutasyonlar ile beklenen rota eslemesi ayrismis: "
        f"{sorted(set(BEKLENEN) ^ v2)}")
    beklenen_yollar = set().union(*BEKLENEN.values())
    # Iki yonlu: isaretlenip YAZILMAYAN da, yazilip ISARETLENMEYEN de hata.
    assert post_yollari == beklenen_yollar, (
        f"fazla/eksik POST rotasi: {sorted(post_yollari ^ beklenen_yollar)}")


# ---------- FAZ 2b: uzun suren isler (senkron) ------------------------------

def test_uzun_isler_bos_lig_listesini_reddeder(yazan):
    """Bos liste 'hicbir lig' demektir ve sessizce 0 istekle 'basarili'
    donmek yaniltir — kullanici oran cektigini sanir."""
    client, _, _ = yazan
    for yol in ("/api/veri/oran-cek", "/api/veri/tahmin-uret",
                "/api/veri/sonuc-isle"):
        r = client.post(yol, json={"ligler": []}, headers=BASLIK)
        assert r.status_code == 422, yol


def test_oran_cek_saglayicida_olmayan_ligi_SESSIZCE_atlamaz(yazan):
    """v1'in suzgeci sessizdi (`if lg in sport_keys`); kullanici sectigi
    ligin cekilmedigini goremezdi. v2 acik hata verir."""
    client, _, _ = yazan
    r = client.post("/api/veri/oran-cek", json={"ligler": ["E0", "YOKLIG"]},
                    headers=BASLIK)
    assert r.status_code == 422
    assert "YOKLIG" in r.json()["detail"]


def test_uzun_isler_CSRF_basligi_ister(yazan):
    client, _, _ = yazan
    r = client.post("/api/veri/tahmin-uret", json={"ligler": ["E0"]})
    assert r.status_code == 403


def test_tahmin_uret_mutasyon_zincirinden_gecer(yazan, monkeypatch):
    """Ag/model isi stub'lanir: burada olculen sey ZINCIR — admin kontrolu,
    denetim gunlugu ve cooldown."""
    from odds_sim import predict

    client, _, tmp = yazan
    cagrilar = []
    monkeypatch.setattr(predict, "predict_league",
                        lambda c, lg: cagrilar.append(lg))
    r = client.post("/api/veri/tahmin-uret", json={"ligler": ["E0", "I1"]},
                    headers=BASLIK)
    assert r.status_code == 200, r.text
    assert cagrilar == ["E0", "I1"]
    assert r.json()["lig_sayisi"] == 2
    kayit = (tmp / "audit.jsonl").read_text(encoding="utf-8")
    assert "predict" in kayit
    # cooldown 30 sn: ikinci istek 429
    r2 = client.post("/api/veri/tahmin-uret", json={"ligler": ["E0"]},
                     headers=BASLIK)
    assert r2.status_code == 429


def test_oran_cek_kota_bilgisini_dondurur(yazan, monkeypatch):
    from odds_sim import odds_api

    client, _, _ = yazan
    monkeypatch.setattr(odds_api, "fetch_odds", lambda c, keys: len(keys))
    r = client.post("/api/veri/oran-cek", json={"ligler": ["E0", "SP1", "I1"]},
                    headers=BASLIK)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["lig_sayisi"] == 3 and d["istek"] == 3


# ---------- FAZ 2c: Kupon Öner ---------------------------------------------

def test_kupon_oner_salt_okur_ve_imza_dondurur(yazan):
    client, _, _ = yazan
    r = client.get("/api/kupon/oner?lig=E0&legs=3&min_ev=0.02")
    assert r.status_code == 200, r.text
    d = r.json()
    for alan in ("imza", "parametre", "uygun_secim", "havuz", "kombineler",
                 "tekliler", "platform", "kasa"):
        assert alan in d, alan
    assert isinstance(d["imza"], str)


def test_kupon_oner_gecersiz_parametreyi_reddeder(yazan):
    """legs 2-5 disi ya da min_ev tavan ustu SESSIZCE kirpilmaz."""
    client, _, _ = yazan
    assert client.get("/api/kupon/oner?legs=9").status_code == 422
    assert client.get("/api/kupon/oner?min_ev=0.9").status_code == 422


def test_kaydetme_BAYAT_imzayi_reddeder(yazan):
    """v1'in 'oneriler guncel degil, yeniden uretin' kapisi — ama SUNUCUDA.

    v1'de kontrol istemci-oturumundaydi (st.session_state); REST'te istemci
    bayat imzayi gonderebilir, bu yuzden sunucu imzayi YENIDEN hesaplar.
    """
    client, _, _ = yazan
    r = client.post("/api/kupon/kaydet", headers=BASLIK, json={
        "ligler": ["E0"], "legs": 3, "min_ev": 0.02, "target": 0.0,
        "imza": "bayat-imza", "kombine_indisleri": [1], "tekli_indisleri": []})
    assert r.status_code == 409
    assert "güncel değil" in r.json()["detail"]


def test_kaydetme_ISTEMCININ_kupon_icerigine_guvenmez(yazan):
    """Govde ayak listesi TASIMAZ — yalniz secim indisi.

    Boylece kurcalanmis/bayat bir ayak listesi deftere giremez: sunucu
    kuponu AYNI parametrelerle yeniden kurar.
    """
    import inspect

    from odds_sim import panel_api as pa

    alanlar = set(pa.KuponKaydetGovde.model_fields)
    assert "ayaklar" not in alanlar and "legs_" not in alanlar
    # bas/bit URETIM PARAMETRESIDIR (mac tarihi penceresi), kupon icerigi
    # DEGIL: sunucu kuponu bu pencereyle YENIDEN kurar. Kume kilidi aynen
    # duruyor ki govdeye bir gun "ayaklar" benzeri bir alan sizmasin.
    assert alanlar == {"ligler", "legs", "min_ev", "target", "bas", "bit",
                       "imza", "kombine_indisleri", "tekli_indisleri"}
    # Uc, save_coupon'u KENDI kurdugu ayaklarla cagirmali
    kaynak = inspect.getsource(pa)
    assert "_kupon_uret(\n            c, govde.ligler" in kaynak


def test_kaydetme_bos_secimde_hicbir_sey_yazmaz(yazan):
    client, _, _ = yazan
    imza = client.get("/api/kupon/oner?lig=E0").json()["imza"]
    r = client.post("/api/kupon/kaydet", headers=BASLIK, json={
        "ligler": ["E0"], "legs": 3, "min_ev": 0.02, "target": 0.0,
        "imza": imza, "kombine_indisleri": [], "tekli_indisleri": []})
    assert r.status_code == 200, r.text
    assert r.json()["kaydedilen"] == 0


def test_kaydetme_ARALIK_DISI_indisi_reddeder(yazan):
    """Uretim ile kaydetme arasinda liste kisalmis olabilir; sessizce
    baska kuponu kaydetmek yerine acik hata."""
    client, _, _ = yazan
    imza = client.get("/api/kupon/oner?lig=E0").json()["imza"]
    r = client.post("/api/kupon/kaydet", headers=BASLIK, json={
        "ligler": ["E0"], "legs": 3, "min_ev": 0.02, "target": 0.0,
        "imza": imza, "kombine_indisleri": [99], "tekli_indisleri": []})
    assert r.status_code == 409


def test_kaydetme_CSRF_basligi_ister(yazan):
    client, _, _ = yazan
    r = client.post("/api/kupon/kaydet", json={
        "ligler": ["E0"], "legs": 3, "min_ev": 0.02, "target": 0.0,
        "imza": "x"})
    assert r.status_code == 403


# ---- M8'in v2 karsiligi: kapi reddi PARTIYI dusurmez ----------------------
# 6. bagimsiz inceleme (2026-08-16) acik biraktigi 3. madde. M8 doktrini
# cli/auto_save_daily'de vardi ama v2 YAZIM yoluna tasinmamisti.

def _ilk_cagrida_patlat(monkeypatch, hata: Exception):
    """save_coupon'un ILK cagrisi hata verir, sonrakiler gercek isi yapar.

    Ilk aday secilir cunku ispatlanmasi gereken sey "red SONRASI devam"tir;
    son adayi patlatmak dongunun devam ettigini gosteremezdi.
    """
    from odds_sim import coupon as coupon_mod

    gercek = coupon_mod.save_coupon
    durum = {"n": 0}

    def sahte(*a, **kw):
        durum["n"] += 1
        if durum["n"] == 1:
            raise hata
        return gercek(*a, **kw)

    monkeypatch.setattr(coupon_mod, "save_coupon", sahte)
    return durum


def _kaydet(client, imza, tekli_indisleri):
    return client.post("/api/kupon/kaydet", headers=BASLIK, json={
        "ligler": ["E0"], "legs": 2, "min_ev": 0.02, "target": 0.0,
        "imza": imza, "kombine_indisleri": [],
        "tekli_indisleri": tekli_indisleri})


def test_kapi_reddi_PARTIYI_dusurmez_ve_gerekcesini_soyler(pencere_api,
                                                           monkeypatch):
    """Beklenen kapi reddi yalniz O ADAYI atlar; kalanlar denenir.

    Eskiden ilk red tum yaniti 422 yapiyordu: sonraki adaylar HIC
    denenmiyordu ve (kendi commit'ini almis) onceki kayitlarin varligi
    kullaniciya hic ulasmiyordu.
    """
    from odds_sim import coupon as coupon_mod

    client, _, _ = pencere_api
    d = client.get("/api/kupon/oner?lig=E0&legs=2").json()
    assert len(d["tekliler"]) == 2, "fikstur iki tekli uretmeli"
    _ilk_cagrida_patlat(
        monkeypatch, coupon_mod.StaleOddsError("son cekimde bulunamadi"))

    r = _kaydet(client, d["imza"], [1, 2])
    assert r.status_code == 200, r.text
    y = r.json()
    assert y["kaydedilen"] == 1, y
    atlanan, kaydedilen = y["sonuclar"]
    assert atlanan["durum"] == "atlandi"
    # Gerekce TESHIS EDILEBILIR olmali (RISK-01 ilkesi): hem kapinin adi
    # hem save_coupon'un kendi mesaji.
    assert "bayat fiyat" in atlanan["mesaj"]
    assert "son cekimde bulunamadi" in atlanan["mesaj"]
    assert kaydedilen["durum"] == "kaydedildi" and kaydedilen["kupon_id"]
    # ve defterde GERCEKTEN tek kupon var (atlanan yazilmadi)
    assert len(client.get("/api/kuponlarim").json()["kuponlar"]) == 1


def test_kapi_reddi_DENETIM_gunlugunde_gorunur(pencere_api, monkeypatch):
    """Atlama sessiz degildir: run_mutation hatayi audit'e 'failed' yazar.

    `gecir` yalnizca HTTP cevrimini atlar; denetim zincirine dokunmaz.
    """
    import json
    import os

    from odds_sim import coupon as coupon_mod

    client, _, _ = pencere_api
    d = client.get("/api/kupon/oner?lig=E0&legs=2").json()
    _ilk_cagrida_patlat(
        monkeypatch, coupon_mod.StaleOddsError("son cekimde bulunamadi"))
    assert _kaydet(client, d["imza"], [1, 2]).status_code == 200

    olaylar = [json.loads(s) for s in
               open(os.environ["AUDIT_LOG_PATH"], encoding="utf-8")
               if s.strip()]
    dusen = [o for o in olaylar
             if o["action"] == "coupon_save" and o["outcome"] == "failed"]
    assert len(dusen) == 1, olaylar
    assert dusen[0]["details"]["error_type"] == "StaleOddsError"
    assert any(o["action"] == "coupon_save" and o["outcome"] == "succeeded"
               for o in olaylar)


def test_BEKLENMEYEN_hata_akisi_HALA_durdurur(pencere_api, monkeypatch):
    """Doktrinin oteki yarisi: ciplak ValueError yutulmaz.

    _validate_coupon / _canon_uyusmazlik redleri CAGIRAN-URETIM hatasidir;
    "atlandi" diye gecistirilirse bozuk aday uretimi gorunmez olurdu.
    WindowBudgetError bir ValueError'dur, yani bu ayrim tipe dayanir —
    mesaj ya da HTTP koduna degil.
    """
    client, _, _ = pencere_api
    d = client.get("/api/kupon/oner?lig=E0&legs=2").json()
    _ilk_cagrida_patlat(monkeypatch, ValueError("ayak listesi bozuk"))

    r = _kaydet(client, d["imza"], [1, 2])
    assert r.status_code == 422, r.text
    assert "ayak listesi bozuk" in r.json()["detail"]
    # ve ikinci aday HIC denenmedi — akis gercekten durdu
    assert client.get("/api/kuponlarim").json()["kuponlar"] == []


def test_gecir_varsayilani_oteki_uclarin_davranisini_DEGISTIRMEZ():
    """`gecir` yalnizca kupon ucunde verilir; digerlerinde bos demettir ve
    bos demet hicbir istisnayla eslesmez."""
    import inspect

    from odds_sim import panel_api as pa

    kaynak = inspect.getsource(pa)
    assert kaynak.count("gecir=") == 1, "gecir yalniz kupon kaydinda olmali"
    assert "gecir=coupon.GATE_ERRORS" in kaynak
    assert (inspect.signature(pa._mutasyon).parameters["gecir"].default
            == ()), "varsayilan bos demet olmali"


# ---- Kupon Oner tarih penceresi (MAC ekseni) ------------------------------
# Deger Analizi'ndeki ayni adli suzgec yalniz GORUNUMU daraltir; burada
# pencere bir URETIM PARAMETRESIDIR ve kaydetmede geri gonderilir — sunucu
# kuponu ayni parametrelerle YENIDEN kurdugu icin (KuponKaydetGovde) iki
# ucun penceresi ayrisirsa indis BASKA kupona isaret ederdi.


@pytest.fixture
def pencere_db(tmp_path):
    """Iki OYNANABILIR mac: biri bugun, biri +5 gun.

    Beklenen gunler macin KENDI kickoff'undan turetilir; test sabit bir
    "bugun" varsaymaz (gece yarisina yakin kosumda kirilirdi).
    """
    from odds_sim import bankroll, zaman

    dbp = tmp_path / "pencere.db"
    c = db.connect(dbp)
    db.init_db(c)
    bankroll.set_bankroll(c, 25000.0)
    simdi = datetime.now(timezone.utc)
    ids, gunler = {}, {}
    for ad, saat in (("yakin", 3), ("uzak", 24 * 5 + 3)):
        ids[ad] = _deger_mac(c, ad.capitalize(), saat_sonra=saat,
                             fiyatlar=(1.9, 3.6, 4.2))
        gunler[ad] = ((simdi + timedelta(hours=saat))
                      .astimezone(zaman.LOCAL_TZ).strftime("%Y-%m-%d"))
    c.commit()
    c.close()
    return dbp, ids, gunler


@pytest.fixture
def pencere_api(pencere_db, monkeypatch, tmp_path):
    from odds_sim import joblock, operations

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "t" * 32)
    monkeypatch.setenv("AUDIT_LOG_PATH", str(tmp_path / "audit.jsonl"))
    monkeypatch.setattr(operations, "STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    dbp, ids, gunler = pencere_db
    return TestClient(panel_api.create_app(db_path=dbp)), ids, gunler


def _oner_mac_idleri(d) -> set[int]:
    return {int(a["match_id"])
            for fis in (*d["kombineler"], *d["tekliler"])
            for a in fis["ayaklar"]}


def test_kupon_oner_tarih_penceresi_uretimi_kisitlar(pencere_api):
    client, ids, gun = pencere_api
    hepsi = client.get("/api/kupon/oner?lig=E0&legs=2").json()
    assert _oner_mac_idleri(hepsi) == {ids["yakin"], ids["uzak"]}

    dar = client.get(f"/api/kupon/oner?lig=E0&legs=2"
                     f"&bas={gun['yakin']}&bit={gun['yakin']}").json()
    assert _oner_mac_idleri(dar) == {ids["yakin"]}
    # Pencere uretim kunyesine yazilir: SPA'nin "ayarlar uretimden sonra
    # degisti" bandi bu ekseni de karsilastiriyor
    assert dar["parametre"]["bas"] == gun["yakin"]
    assert dar["parametre"]["bit"] == gun["yakin"]
    # ve havuz gercekten kuculdu (kombine iki mac ister, tek macla kurulmaz)
    assert dar["havuz"] < hepsi["havuz"] and dar["kombineler"] == []


def test_kupon_oner_tek_yonlu_pencere(pencere_api):
    """Yalniz `bas`: o gunden SONRASI. Uzak mac gelir, yakin mac gelmez."""
    client, ids, gun = pencere_api
    d = client.get(f"/api/kupon/oner?lig=E0&legs=2&bas={gun['uzak']}").json()
    assert _oner_mac_idleri(d) == {ids["uzak"]}


def test_kupon_oner_gecersiz_tarih_reddedilir(pencere_api):
    client, _, _ = pencere_api
    assert client.get("/api/kupon/oner?bas=14.08.2026").status_code == 422
    r = client.get("/api/kupon/oner?bas=2026-08-16&bit=2026-08-14")
    assert r.status_code == 400


def test_kaydetme_GOVDEDEKI_pencereyle_kurar(pencere_api):
    """Kaydedilen kupon, gonderilen pencereden gelmeli.

    Pencere gövdede tasinmasaydi sunucu TUM listeyi kurar ve 1. indis
    baska bir macin kuponu olurdu — kullanicinin gordugu ile deftere
    yazilan farkli olurdu (RISK-04 sinifi).
    """
    client, ids, gun = pencere_api
    d = client.get(f"/api/kupon/oner?lig=E0&legs=2"
                   f"&bas={gun['uzak']}&bit={gun['uzak']}").json()
    assert len(d["tekliler"]) == 1
    r = client.post("/api/kupon/kaydet", headers=BASLIK, json={
        "ligler": ["E0"], "legs": 2, "min_ev": 0.02, "target": 0.0,
        "bas": gun["uzak"], "bit": gun["uzak"], "imza": d["imza"],
        "kombine_indisleri": [], "tekli_indisleri": [1]})
    assert r.status_code == 200, r.text
    assert r.json()["kaydedilen"] == 1
    kupon = client.get("/api/kuponlarim").json()["kuponlar"][0]
    assert [a["ev"] for a in kupon["ayaklar"]] == ["Uzak"]


def test_kupon_oner_ve_kaydet_AYNI_ureticiyi_kullanir():
    """Iki uc ayrisirsa kullanicinin GORDUGU kupon ile KAYDEDILEN farkli
    olabilirdi. Tek kaynak: _kupon_uret."""
    import inspect

    from odds_sim import panel_api as pa

    kaynak = inspect.getsource(pa)
    assert kaynak.count("_kupon_uret(") == 3   # tanim + iki cagri


# ---------- Armalar (DESIGN.md §12) -----------------------------------------

def test_armalar_tablosu_doner(api):
    client, _ = api
    r = client.get("/api/armalar")
    assert r.status_code == 200
    d = r.json()
    assert set(d) == {"takimlar", "ligler", "taban"}
    assert d["taban"] == "/api/arma"
    assert isinstance(d["takimlar"], dict)


def test_arma_gorseli_kimliksiz_sunulur(api):
    """v1'de de kimliksizdi (Streamlit statik sunumu) ve dis duvar VPN+TLS.
    Icerik kamuya acik kulup armasi; kimlik istemek gorselleri kirar."""
    client, _ = api
    # Mount VAR olmali; dosya yoksa 404, kimlik hatasi (401/403) OLMAMALI
    r = client.get("/api/arma/takimlar/olmayan-dosya.png")
    assert r.status_code == 404


def test_arma_tablosu_BULANIK_esleme_yapmaz():
    """Yanlis arma gostermek armasiz birakmaktan KOTUDUR (Atletico->Real
    vakasi). Uc yalniz tabloyu dondurur; benzerlik hesabi YOK."""
    import inspect

    from odds_sim import panel_api as pa

    kaynak = inspect.getsource(pa)
    bas = kaynak.index("def armalar(")
    govde = kaynak[bas:kaynak.index("@router.get(\"/api/ligler\")", bas)]
    for yasak in ("difflib", "SequenceMatcher", "startswith", "lower()"):
        assert yasak not in govde, f"arma ucunda bulanik esleme izi: {yasak}"


# ---- gorsel parite turu: §8.2 alt sira + §8.7 model damgasi + §6 tazelik ----

def test_mac_detay_alt_sira_alanlari(api):
    """DESIGN.md §8.2 Yapi 6 (IY/MS · Form · Oran Hareketi) icin uc alan.

    UCU DE panel.py'deki HAZIR sorgulardan gelir — API yeni hesap yapmaz
    (§16: model/EV hesabini cogaltma yasagi hem frontend hem burada gecerli).
    """
    client, (gelecek, _) = api
    d = client.get(f"/api/mac/{gelecek}").json()
    assert set(("iyms", "form", "oran_hareketi")) <= set(d)
    assert set(d["form"]) == {"ev", "dep"}
    assert isinstance(d["form"]["ev"], list)
    assert isinstance(d["oran_hareketi"], list)


def test_mac_detay_tek_cekimde_oran_hareketi_BOS(api, seeded_db):
    """Iki noktasi olmayan seri "hareket" DEGILDIR.

    Tek cekimden cizgi cizmek, olcum olmayan yerde egilim UYDURMAKTIR;
    SPA bos durumu cizsin diye liste bos doner (§9.2 > sahte grafik).
    """
    dbp, (gelecek, _) = seeded_db
    c = db.connect(dbp)
    db.insert_odds(c, gelecek, "bk", "1x2", "H", 2.10, "2026-08-15T06:00:00Z")
    db.insert_odds(c, gelecek, "bk", "1x2", "D", 3.40, "2026-08-15T06:00:00Z")
    c.commit()
    c.close()
    client, _ = api
    assert client.get(f"/api/mac/{gelecek}").json()["oran_hareketi"] == []


def test_mac_detay_iki_cekimde_oran_hareketi_dolu(api, seeded_db):
    dbp, (gelecek, _) = seeded_db
    c = db.connect(dbp)
    for damga, fiyat in (("2026-08-15T06:00:00Z", 2.10),
                         ("2026-08-15T12:00:00Z", 2.30)):
        db.insert_odds(c, gelecek, "bk", "1x2", "H", fiyat, damga)
    c.commit()
    c.close()
    client, _ = api
    seri = client.get(f"/api/mac/{gelecek}").json()["oran_hareketi"]
    assert len(seri) >= 2
    # Damga SPA'ya UTC 'Z' ile gider: yereli tarayici cevirir, sunucu degil
    assert all(n["zaman"] is None or n["zaman"].endswith("Z") for n in seri)


def test_ozet_tazelik_blogu_veri_yonetimiyle_BIREBIR_AYNI(api):
    """Iki v2 sayfasi ayni an icin farkli tazelik SOYLEYEMEZ.

    Bu proje bu hatayi bir kez yasadi (v1 Ozet ile Kuponlarim ayni
    readiness icin farkli CLV gosteriyordu); ucuncu bir tazelik tanimi
    yazmak yerine iki uc AYNI cagriyi (panel.freshness_status) kullanir ve
    bu test ayrismada kirilir.
    """
    client, _ = api
    ozet = client.get("/api/ozet").json()["tazelik"]
    veri = client.get("/api/veri-yonetimi").json()["tazelik"]
    # TAM SOZLUK esitligi: bir donem yalniz metin+cip karsilastiriliyordu ve
    # Veri Yonetimi bloku ELLE kuruluyordu — sekil (en_eski_saat, kisa)
    # sessizce ayrisabiliyordu. Ikisi de artik _tazelik_blok'tan gelir.
    assert ozet == veri
    from odds_sim import value

    assert ozet["esik_saat"] == value.MAX_ODDS_AGE_H


def test_ozet_durum_cipi_tarama_hatasindan_AYRI(api):
    """`tarama.basarisiz_ligler` "tarama patladi mi" olcusudur, tazelik
    DEGIL: oranlar gunlerce bayatken tarama basariliysa cip yesil yanardi
    (§6 "Yesil chip yalniz gercekten guncel/basarili durumlarda")."""
    client, _ = api
    d = client.get("/api/ozet").json()
    assert "tazelik" in d and "basarisiz_ligler" in d["tarama"]
    assert d["tazelik"]["cip"] in {"ok", "warn", "bad", "muted"}


def test_guc_model_damgasi(guc_api, monkeypatch):
    """§8.7 Yapi 1: "Baslik + model tarihi". Damga son SONUCLANMIS mactir —
    ratingler egitim verisinden gelir, oran cekiminden degil."""
    monkeypatch.setattr(panel_api, "_build_model", lambda conn, lg: _GucModel())
    panel_api._MODEL_CACHE.clear()
    d = guc_api.get("/api/guc/E0").json()
    assert d["model"]
    assert d["model_damga"] is None or set(d["model_damga"]) == {"iso", "tam"}


def test_tahminler_tazelik_blogu_ozetle_BIREBIR_AYNI(api):
    """Ucuncu bir tazelik tanimi YAZILMAZ.

    Tahminler'in durum cipi bir donem `ligler.length`ten turetiliyordu — o
    "gelecek fiksturu olan lig var mi"dir, tazelik DEGIL: fiksturu olup
    orani gunlerce bayat kalan ligde bile YESIL yaniyordu (§6). Ozet ile
    Veri Yonetimi zaten ayni cagriyi paylasiyor; bu test ucuncu yuzeyi de
    ayni olcume baglar ve ayrismada kirilir.
    """
    client, _ = api
    t = client.get("/api/tahminler/E0")
    assert t.status_code == 200
    tahmin = t.json()["tazelik"]
    ozet = client.get("/api/ozet").json()["tazelik"]
    assert tahmin == ozet


def test_kabuk_tazelik_blogu_ozetle_BIREBIR_AYNI(api):
    """Kenar cubugu DORDUNCU tuketici — kendi tazelik tanimini yazamaz.

    Cubuk her sayfada gorunur; Ozet "Oranlar taze" derken cubugun yesil
    yanmasi (ya da tersi) kullanicinin ayni anda IKI farkli cevap
    okumasi olurdu. `kisa` da bu blokta gelir: kisaltma sunucudadir,
    boylece dar yuzeylerin hepsi AYNI sozcugu kullanir.
    """
    client, _ = api
    kabuk = client.get("/api/kabuk").json()
    ozet = client.get("/api/ozet").json()["tazelik"]
    assert kabuk["tazelik"] == ozet
    from odds_sim import panel

    assert kabuk["tazelik"]["kisa"] == panel.freshness_short(ozet["cip"])


# --- /api/saglik SEMA SEKLI blogu (7. inceleme P-07, 2026-08-18) ----------


def test_saglik_sema_seklini_bildirir_ama_OK_BAYRAGINI_ETKILEMEZ(
        seeded_db, monkeypatch):
    """Sema boslugu RAPOR EDILIR, kapi OLARAK kullanilmaz.

    `ok` etkilenirse deploy_uzak.sh'in saglik kontrolu her migration'li
    dagitimda duser ve OTOMATIK ROLLBACK'e girer (6. incelemenin P0-05'iyle
    ayni sinif). Bu test iki sozlesmeyi birden kilitler: bosluk GORUNUR
    olacak VE `ok` True kalacak.
    """
    monkeypatch.delenv("PANEL_AUTH_MODE", raising=False)
    monkeypatch.delenv("PANEL_ADMIN_EMAILS", raising=False)
    dbp, _ = seeded_db

    # (a) saglam DB: uyumlu
    veri = TestClient(panel_api.create_app(db_path=dbp)).get(
        "/api/saglik").json()
    assert veri["sema"]["uyumlu"] is True
    assert veri["sema"]["eksik_tablo"] == [] and veri["sema"]["eksik_kolon"] == []

    # (b) SURUM AYNI kalirken tablo dusurulur — surum karsilastirmasinin
    #     goremedigi eksen tam burasi
    import sqlite3
    c = sqlite3.connect(dbp)
    once = c.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    c.execute("DROP TABLE status_log")
    c.execute("ALTER TABLE matches DROP COLUMN void_reason")
    c.commit()
    sonra = c.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    c.close()
    assert once == sonra, "sema surumu DEGISMEDI — bulgunun on kabulu bu"

    veri = TestClient(panel_api.create_app(db_path=dbp)).get(
        "/api/saglik").json()
    assert veri["ok"] is True, (
        "sema boslugu `ok`u DUSURMEMELI — sert kapi otomatik rollback uretir")
    assert veri["sema"]["uyumlu"] is False
    assert veri["sema"]["eksik_tablo"] == ["status_log"]
    assert veri["sema"]["eksik_kolon"] == ["matches.void_reason"]
