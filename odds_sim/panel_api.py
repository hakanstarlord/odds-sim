"""Panel v2 API — FastAPI, loopback (ADR-001, ilk dikey dilim: Tahminler).

Okuma uclari odds_sim.panel sorgu katmanindan beslenir; Streamlit paneliyle
AYNI zaman semantigi (O-03: kickoff'u gecen mac hicbir yuzeyde 'yaklasan'
degildir) ve AYNI model etiketi disiplini (Y-01) gecerlidir cunku ayni
fonksiyonlar cagirilir.

YAZIM YOLU: 2026-08-12'ye (gecis 2a) kadar bu katmanda HIC yazim ucu yoktu.
Artik BES anlik mutasyon var (kasa, kupon sil tekil+toplu, makas elle giris,
islem gunlugu) ve hepsi `_mutasyon` -> operations.run_mutation zincirinden
gecer. OKUMA rotalari `_conn` ile `query_only=ON` altinda KALIR; yazim
rotalari ayri `_yaz_conn` kullanir. 2026-08-12 itibariyla v1'in TUM
mutasyonlari buradadir: bes anlik is (faz 2a), uc uzun is (faz 2b,
SENKRON — is modeli olculmeden kurulmadi) ve KUPON KAYDI (faz 2c).
Kupon kaydinda uc, istemcinin gonderdigi ayak listesine GUVENMEZ:
kuponu ayni parametrelerle yeniden kurar ve save_coupon zincirini
aynen cagirir (bkz. KuponKaydetGovde).

Uygulama yalniz loopback dinler; dis duvar Caddy'dir (TLS + VPN izin
listesi). Calistirma:
    python -m odds_sim.panel_api          # 127.0.0.1:8502 (PANEL_API_PORT)
Yerel gelistirmede oturum cerezi icin PANEL_COOKIE_SECURE=0 gerekir
(http'de Secure cerez tasinmaz); uretim varsayilani Secure'dur.

Model onbellegi Streamlit'in get_model'iyle ayni ilkededir: anahtar
rev_matches_trained (O-13 — scheduled churn onbellegi dusurmez), tavan 12
lig. Fit kilit DISINDA kosar (0.5-2.1 sn); es zamanli iki istek ayni ligi
iki kez fit edebilir — bloke etmemek bilincli tercih (Streamlit'te de
cache miss ayni maliyeti oder).
"""

from __future__ import annotations

import json
import math
import os
import secrets as _secrets
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from fastapi import (APIRouter, Depends, FastAPI, HTTPException, Query,
                     Request)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

import numpy as np

from . import backtest, benzer_oran, butce, db, esikler, fmt, htft_state, model
from . import operations, panel, panel_auth, predict, security, value, zaman
from . import teams as teams_mod
from .kart_model import uretici_adi as _kart_uretici
from .security import Identity

# /api/benzer örnek listesi tavanı: SPA "tümünü göster" en çok bu kadar
# ister; özet frekanslar her zaman OZET_K komşudan (limit onları değiştirmez).
BENZER_ORNEK_TAVAN = 24

MODEL_CACHE_MAX = 12
_MODEL_CACHE: OrderedDict[str, tuple[int, object]] = OrderedDict()
_MODEL_LOCK = threading.Lock()

# Bu SURECIN kostugu release. Import aninda cozulur ve .resolve() 'current'
# symlink'ini ACAR — yani dagitimdan sonra YENIDEN BASLATILMAMIS bayat bir
# surec ESKI kimligi soyler. Dagitim kanaryasi bunu bekledigi release ile
# karsilastirir; "yeni SPA / eski API" catallanmasini yakalayan tek olcum
# budur (symlink swing kosan surece etki etmez).
SURUM = Path(__file__).resolve().parents[1].name

# Oturum omru: tek kullanicili VPN-ici panel. Starlette varsayilani kalici
# cerezdir; 7 gun BILINCLI — yeniden giris maliyeti dusuk, calinan bir cerezin
# omru sinirli.
SESSION_MAX_AGE = 7 * 24 * 3600


def _build_model(conn, league: str):
    """Canli akisla AYNI model kurulumu (predict.build_live_model tek
    kaynak — bagimsiz teknik inceleme P1). Testler bu noktayi stub'lar."""
    hist = backtest.load_league(conn, league)
    return predict.build_live_model(hist, model.get_xi(league))


def cached_model(conn, league: str):
    rev = panel.model_data_version(conn)
    with _MODEL_LOCK:
        hit = _MODEL_CACHE.get(league)
        if hit is not None and hit[0] == rev:
            _MODEL_CACHE.move_to_end(league)
            return hit[1]
    m = _build_model(conn, league)
    with _MODEL_LOCK:
        _MODEL_CACHE[league] = (rev, m)
        _MODEL_CACHE.move_to_end(league)
        while len(_MODEL_CACHE) > MODEL_CACHE_MAX:
            _MODEL_CACHE.popitem(last=False)
    return m


def _conn(request: Request):
    # check_same_thread=False ZORUNLU: FastAPI bu sync jeneratoru is
    # parcacigi havuzunda kosar ve kurulum ile temizligi FARKLI thread'lere
    # dusurebilir; varsayilan True'da `c.close()` ProgrammingError verir.
    # Ariza ARALIKLIDIR (havuz ayni thread'i secerse gorunmez) ve yanit
    # uretildikten SONRA oldugu icin kimi istek 200 donerken kimi duser —
    # canlida boyle yakalandi (2026-08-11). Es zamanli paylasim YOK: her
    # istek kendi baglantisini acar.
    c = db.connect(request.app.state.db_path, check_same_thread=False)
    # v2 API SALT OKURDUR (kupon yazim yolu bu katmanda hic acilmadi). Kural
    # kod duzeyinde tutulur; query_only onun MOTORDA da dogrulanmasidir —
    # ileride yanlislikla eklenen bir yazim sessizce gecmez, hata verir.
    # NOT: baglanti yine rw acilir, cunku db.connect WAL kurar ve WAL
    # okuyucusu -wal/-shm yan dosyalarina yazmak zorundadir.
    c.execute("PRAGMA query_only = ON")
    try:
        yield c
    finally:
        c.close()


# ---------------------------------------------------------------------------
# YAZIM YOLU (gecis 2a, 2026-08-12)
#
# v2 ilk POST uclarini burada aciyor. GUVENLIK MANTIGI YENIDEN YAZILMIYOR:
# operations.run_mutation UI'dan bagimsizdir ve audit zinciri + BLOCKING_JOBS
# (daily/fetch-closing aktifse reddet) + 'mutation' joblock + cooldown +
# 24 saatlik idempotency'yi zaten tasiyor. Bu katman onun HTTP kabugudur ve
# v1'deki app.py::_admin_mutation ile BIREBIR ayni kapilari uygular.
#
# Uc yeni sey var, ucu de HTTP'ye ozgu:
#   1. Yazilabilir baglanti (_yaz_conn): _conn `query_only=ON` kosar, yazim
#      rotalari onu KOSMAZ. Ayrim bilinclidir — okuma yollarinda motor
#      duzeyinde salt-okurluk KALIR.
#   2. CSRF: oturum cerezi SameSite=Lax'tir, yani caprazsite POST'ta cerez
#      GITMEZ — taban koruma var. Ustune AYNI-ORIGIN ozel baslik sarti
#      konuyor: tarayici caprazsite bir fetch'e ozel baslik ekleyemez
#      (CORS on-ucus gerekir, sunucuda CORS middleware YOK, dolayisiyla
#      on-ucus basarisiz olur). Iki katman birlikte.
#   3. Istemci idempotency anahtari: cift tiklama / retry ayni mutasyonu
#      iki kez yazmasin. run_mutation 24 saat penceresinde ayni anahtari
#      reddediyor.
# ---------------------------------------------------------------------------

# --- Mutasyon kunyesi: HANGI IS NEREDE (tek kaynak) ---
#
# Bu liste DORT ayri ucta gosteriliyordu ve gecis 2a'da ikisi bayatladi:
# kasa/kupon-sil v2'ye gecmisti ama Butce ve Deger uclari hala "v1'de"
# diyordu. Ayni olguyu dort yere yazmak surukleniyor — tek kaynak.
# tests/test_panel_api.py ayrica v2 isaretli her mutasyonun GERCEKTEN bir
# POST rotasi oldugunu dogrular (isaret ile kod ayrisamaz).
MUTASYON_KUNYE = {
    "fetch_odds": ("Oran çek", "v2",
                   "The Odds API'den güncel oranlar (aylık "
                   f"{fmt.num(panel.ODDS_API_TAVAN)} kredi bütçesi)"),
    "predict": ("Tahmin üret", "v2",
                "Model fit + olasılık yazımı (ağ isteği yok)"),
    "settle": ("Sonuçları işle", "v2",
               "Skor çekimi + kupon yerleşimi (maç başına 2 istek)"),
    "coupon_save": ("Kupon kaydet", "v2",
                    "save_coupon guard zinciri; sunucu kuponu YENİDEN KURAR — istemcinin gönderdiği ayak listesine güvenilmez"),
    "coupon_delete": ("Kupon sil (manuel)", "v2",
                      "yalnız ELLE açılmış ve AÇIK kuponlar — otomatik akış "
                      "kanıt defteridir, silinmez"),
    "quote_add": ("Makas elle giriş", "v2",
                  "yangın merdiveni: otomatiğin fiyatlayamadığı yakın ayak "
                  "varsa form kendiliğinden açılır"),
    "execution_log": ("İşlem günlüğü", "v2",
                      "platforma giriş anı: ölçüm / gerçek para / iptal"),
    "bankroll_set": ("Kasa ayarı", "v2",
                     "kenar çubuğundan; önerilen bahis tutarının kaynağı"),
}


def _mutasyonlar(*anahtarlar) -> list[dict]:
    return [{"ad": MUTASYON_KUNYE[k][0], "yer": MUTASYON_KUNYE[k][1],
             "aciklama": MUTASYON_KUNYE[k][2]} for k in anahtarlar]


MUTASYON_BASLIGI = "x-odds-panel"


def _yaz_conn(request: Request):
    """YAZILABILIR baglanti — yalniz mutasyon rotalarinda kullanilir.

    _conn ile tek farki `query_only` KOSULMAMASIDIR; thread gerekcesi ayni
    (bkz. _conn docstring'i).
    """
    c = db.connect(request.app.state.db_path, check_same_thread=False)
    try:
        yield c
    finally:
        c.close()


def _csrf(request: Request) -> None:
    """Ayni-origin ozel baslik sarti. Eksikse istek CSRF sayilir."""
    if request.headers.get(MUTASYON_BASLIGI) != "1":
        raise HTTPException(
            status_code=403,
            detail="Eksik istek basligi — bu uc yalniz panel arayuzunden "
                   "cagrilabilir.")


def _mutasyon(kimlik: Identity, action: str, operation, *,
              details: dict | None = None, cooldown: float = 0,
              idempotency_key: str | None = None,
              gecir: tuple[type[BaseException], ...] = ()):
    """v1 app.py::_admin_mutation'in HTTP karsiligi — AYNI kapilar.

    Hata haritasi v1'in ayrimini korur: KURAL REDDI kullaniciya AYNEN
    soylenir (maruziyet / baslamis mac / bayat oran teshis edilebilir
    olmali — RISK-01), beklenmeyen hata GENELLESTIRILIR (saglayici/DB
    ayrintisi tarayiciya tasinmaz; tip audit zincirine yazildi).

    `gecir`: bu tiplerdeki hatalar HTTPException'a CEVRILMEZ, oldugu gibi
    cagirana birakilir. Tek kullanicisi PARTI halinde kayit yapan kupon
    ucudur (M8): orada beklenen bir kapi reddi TUM yaniti dusurmemeli.
    Cevirmek yerine gecirmek sart, cunku HTTPException(422) kapi reddi ile
    _validate_coupon'un ciplak ValueError'unu AYIRT EDILEMEZ kilar — biri
    atlanmali, oteki akisi durdurmali. Varsayilan bos demet hicbir seyle
    eslesmez, yani oteki uc bes cagiranin davranisi DEGISMEZ.

    NOT: `gecir` denetim izini ETKILEMEZ. run_mutation hatayi zaten
    yakalayip audit'e 'failed' (+ error_type) yazip yeniden firlatir, yani
    atlanan aday da denetim gunlugunde gorunur.
    """
    from . import audit, coupon

    try:
        security.require_admin(kimlik)
        return operations.run_mutation(
            action, kimlik.email, operation,
            details=details, cooldown_seconds=cooldown,
            idempotency_key=idempotency_key)
    # SIRA: gecirilenler en basta — WindowBudgetError bir ValueError'dur ve
    # asagidaki genel dala takilirdi.
    except gecir:
        raise
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except operations.RateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    # OperationBusy/DuplicateOperation da OperationError'dan turer; SIRA
    # onemli — genel dal en sonda.
    except (operations.OperationBusy, operations.DuplicateOperation) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (operations.OperationError, audit.AuditError, coupon.ExposureError,
            coupon.KickoffError, coupon.StaleOddsError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Islem tamamlanamadi. Ayrinti sunucu denetim "
                   "gunlugune yazildi.") from None


def _f(v, dec: int = 5):
    """numpy/pandas skalarini JSON'a guvenli float'a cevirir.

    NaN -> None (eksik veri 0 ile DOLDURULMAZ — DESIGN.md §9.4'un API
    izdusumu) VE sonsuz -> None.

    isfinite kontrolu SART: pd.isna(inf) FALSE doner, yani NaN muhafizi
    sonsuzu gecirir. Starlette JSONResponse `allow_nan=False` ile
    serilestirdigi icin yanitin HERHANGI bir yerine sizan tek bir inf
    TUM ucu 500 yapar — bir satiri degil. Uretimde sonsuz uretebilen
    gercek kaynaklar var (orn. 1/p ve taban fiyat hesaplari).
    """
    if v is None or pd.isna(v):
        return None
    f = float(v)
    if not math.isfinite(f):
        return None
    return round(f, dec)


# IY/MS radari Nesine kolonu: daily'nin yazdigi data/iyms_nesine.csv
# (nesine.iyms_olcum_yaz — her kosumda TAM yeniden yazilir). mtime
# onbellegi surec omurlu; dosya yoksa/bozuksa BOS doner — radar dusmez,
# kolon bos kalir (Butce'nin akis-dosyasi dayanikliligiyla ayni ilke).
_IYMS_NESINE_CACHE: dict = {"anahtar": None, "damga": None, "tablo": {}}


def _iyms_nesine_oku(veri_dizini: Path) -> tuple[str | None, dict]:
    """(recorded_at, {match_id: {sinif: {"oran": f, "mbs": i}}}) dondurur."""
    import csv

    from . import nesine

    yol = veri_dizini / nesine.IYMS_NESINE_DOSYA
    try:
        anahtar = (str(yol), yol.stat().st_mtime_ns)
    except OSError:
        return None, {}
    if _IYMS_NESINE_CACHE["anahtar"] == anahtar:
        return _IYMS_NESINE_CACHE["damga"], _IYMS_NESINE_CACHE["tablo"]
    damga: str | None = None
    tablo: dict[int, dict] = {}
    try:
        with open(yol, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                damga = damga or r.get("recorded_at")
                mid = int(r["match_id"])
                tablo.setdefault(mid, {})[str(r["sinif"])] = {
                    "oran": float(r["oran"]), "mbs": int(r["mbs"])}
    except (OSError, ValueError, KeyError):
        return None, {}  # bozuk dosya sayfayi dusuremez
    _IYMS_NESINE_CACHE.update(anahtar=anahtar, damga=damga, tablo=tablo)
    return damga, tablo


def _veri_dizini(request) -> Path:
    """data/ dizini: EFEKTIF DB yolunun parent'i.

    Oncelik sirasi db.connect ile AYNI olmali: acik db_path > ODDS_DB_PATH
    > varsayilan. db.DB_PATH'e dogrudan bakmak URETIMDE YANLIS dizini verir
    — birim ODDS_DB_PATH'i mutlak yola ayarliyor ve varsayilan, paket
    konumuna gore cozulup release agacina (current/data) duserdi; release
    budandiginda o yol yok olur.
    """
    yol = (request.app.state.db_path
           or os.environ.get("ODDS_DB_PATH")
           or db.DB_PATH)
    return Path(yol).parent


def _simdi() -> datetime:
    """Zaman enjeksiyon noktasi — testler bunu monkeypatch'ler.

    Yerel-gun semantigi tasiyan uclar (Ozet'in 'bugun' sayaci, Butce'nin ay
    defteri) buradan okur; dogrudan datetime.now cagirmazlar ki davranis
    testlenebilsin (UI-05 karari yerel gune bagli).
    """
    return datetime.now(timezone.utc)


def _utc_iso(v) -> str | None:
    """TAM oldugu bilinen bir damgayi '%Y-%m-%dT%H:%M:%SZ'ye normalize eder.

    Neden gerekli: bazi uretici yollar damgayi Z SONEKI OLMADAN yaziyor
    (orn. str(match_date)[:16] -> '2026-08-15T18:30'). Tarayici tarafinda
    new Date('2026-08-15T18:30') bunu YEREL saat sayar ve Istanbul'da 3
    saat kaydirir — panel var olmayan bir kickoff saati gosterirdi.
    """
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    return pd.to_datetime(v, utc=True).strftime("%Y-%m-%dT%H:%M:%SZ")


def _kart_puan(lig, hy, ay, hr, ar) -> list[int] | None:
    """Kart PUAN araligi [alt, ust] — settle.kart_puan_araligi TEK KAYNAK.

    Sari 1 / kirmizi 2; Ingiliz/Iskoc liglerinde (settle.IKINCI_SARI_HARIC_
    LIGLER) FD ikinci sarinin ilk sarisini yazmadigi icin ust = alt +
    kirmizi. Takim bazli aralik AYNI fonksiyonla, karsi tarafin kolonlari
    sifir verilerek turetilir — panelde ikinci bir puan formulu YOK.
    Dort girdiden biri None ise None (fail-closed, settle ile ayni)."""
    from . import settle

    aralik = settle.kart_puan_araligi(lig, hy, ay, hr, ar)
    return None if aralik is None else [int(aralik[0]), int(aralik[1])]


def _metin(v):
    """DataFrame'den gelen METIN alanini JSON'a guvenli sekilde cevirir.

    SQL NULL bir metin kolonunda pandas'ta None DEGIL **NaN** olarak
    gelir (kolon dtype'i 'str'/object secilir ve eksik deger nan'dir).
    NaN'i dogrudan yanita koymak Starlette'in allow_nan=False
    serilestiricisinde TUM ucu 500 yapar — bir alani degil. Canli
    karsiligi: sonuclanmamis ayagin `result`'i (yani HER ACIK KUPON).
    """
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    return str(v)


def _damga(v):
    """Karisik bicimli damgayi {'iso', 'tam'} olarak dondurur.

    matches.match_date TEK BICIMLI DEGILDIR: football-data ingest'i
    TARIH-ONLY ('2026-08-09') yazar, odds-api fiksturu tam Z'li ISO yazar.
    Tarih-only bir degeri tarayicida new Date() ile saate cevirmek UTC gece
    yarisi varsayimi uretir ve Istanbul'da '03:00' UYDURUR — sistemin
    "uydurma yok" ilkesinin sessiz ihlali. 'tam' bayragi SPA'ya hangi
    bicimleyiciyi kullanacagini soyler.
    """
    s = _metin(v)          # NaN korumasi: bool(nan) True'dur, `not v` yakalamaz
    if not s:
        return None
    tam = len(s) > 10
    if not tam:
        return {"iso": s, "tam": False}
    # TAM damga Z'ye NORMALIZE edilir: uretici yollarin hepsi Z yazmiyor
    # (orn. value_picks 'date' alani str(match_date)[:16] ile Z'siz 16
    # karakter uretir) ve tarayicida new Date('2026-08-22T16:30') YEREL
    # saat sayilir — Istanbul'da 3 saat kayar. Cozulemeyen deger HAM
    # birakilir: bir bicim surprizi 4 canli sayfayi 500 yapmamali.
    try:
        return {"iso": _utc_iso(s), "tam": True}
    except (ValueError, TypeError):
        return {"iso": s, "tam": True}


# ---- Butce: simulasyon onbellegi (v2 okuma sayfalari, 2026-08-12) ---------
# URETIM degeri; testler panel_api.BUTCE_SIMS'i yamalar. butce.N_SIMS'i
# yamalamak ETKISIZDIR (varsayilan argüman def aninda baglanir — olculdu),
# ve '?n=' sorgu parametresi BILEREK acilmadi: test kolayligi icin uretim
# yuzeyi acar ve panelin "10.000 simulasyon" cipini sessizce yalanlatirdi.
BUTCE_SIMS = butce.N_SIMS
BUTCE_CACHE_MAX = 4
_BUTCE_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_BUTCE_LOCK = threading.Lock()
# Akis SUREC OMRU boyunca bellekte: dosya release agacina sabitlenmis bir
# VERI dosyasidir (butce.STREAM_PATH __file__'e gore cozulur) ve eski
# release budandiginda yol yok olur. Memo hem o sinifi hem her istekteki
# disk okumasini kapatir.
_AKIS: tuple | None = None


class AkisYok(Exception):
    """Simulasyon akisi okunamadi — sayfa DUSMEZ, ilgili bolum degrade olur."""

    def __init__(self, kod: str, mesaj: str):
        super().__init__(mesaj)
        self.kod = kod
        self.mesaj = mesaj


def _akis():
    """(akis cercevesi, damga) — okunamazsa AkisYok.

    butce.STREAM_PATH ACIKCA gecilir: varsayilan argümana birakilirsa
    testlerin monkeypatch'i SESSIZCE etkisiz kalir (varsayilan def aninda
    baglidir) ve "hizlandirdim/yoladim" yanilsamasi dogar.

    BOS/BASLIK-ONLY dosya da 'akis yok' sayilir: bos cercevede
    _playable_pool sifira boler ve UC fonksiyon birden (simulate,
    simulate_matchdays, simulate_month_close) ZeroDivisionError verir —
    olculdu.
    """
    global _AKIS
    yol = Path(butce.STREAM_PATH)
    try:
        st = yol.stat()
        damga = (st.st_mtime_ns, st.st_size)
    except OSError:
        # Yol kayboldu (budanmis release): bellektekiyle devam et, 500 verme
        if _AKIS is not None:
            return _AKIS
        raise AkisYok("akis-yok", "Simülasyon akış dosyası okunamıyor.") from None
    if _AKIS is not None and _AKIS[0] == damga:
        return _AKIS
    try:
        stream = butce.load_stream(yol)
    except FileNotFoundError:
        raise AkisYok("akis-yok", "Simülasyon akış dosyası yok.") from None
    except (pd.errors.EmptyDataError, pd.errors.ParserError, OSError):
        raise AkisYok("akis-bozuk", "Simülasyon akış dosyası okunamadı.") from None
    if stream.empty:
        raise AkisYok("akis-bos", "Simülasyon akış dosyası boş.")
    _AKIS = (damga, stream)
    return _AKIS


def _butce_hesap(kasa: float, p_min: float, p_max, sim_n: int) -> dict:
    """Kasa merdiveninin TAM simulasyonu; sonuc onbelleklenir.

    HESAP KILIDIN ICINDE kosar — cached_model'den BILINCLI SAPMA. Orada
    "iki istek ayni ligi iki kez fit edebilir, bloke etmek istemiyoruz"
    denir; burada ikinci kosum yalnizca CPU degil ~90 MB BELLEK TEPESI
    daha ekler (olculdu) ve is fitin onda biri kadardir (0,2 sn) —
    beklemek ucuz, cift kosmak pahali.

    MERDIVEN TEK CAGRIDA hesaplanir: rng kasa dongusunde PAYLASILIR, yani
    tek kasayi ayri hesaplamak FARKLI sayi verir (olculdu: 16.000 icin
    p_zarar 0,4043 vs 0,4144). Tembel/parcali onbellek bu yuzden YASAK.
    """
    damga, stream = _akis()
    anahtar = (float(kasa), float(p_min),
               None if p_max is None else float(p_max), int(sim_n), damga)
    with _BUTCE_LOCK:
        hit = _BUTCE_CACHE.get(anahtar)
        if hit is not None:
            _BUTCE_CACHE.move_to_end(anahtar)
            return hit
        banks = butce.scenario_banks(kasa)
        tablo, sims = butce.simulate(stream, banks, n_sims=sim_n,
                                     min_stake=p_min, max_stake=p_max)
        blok = butce.simulate_matchdays(stream, banks, n_sims=sim_n,
                                        min_stake=p_min, max_stake=p_max)
        sonuc = {"tablo": tablo, "sims": sims, "blok": blok,
                 "kunye": butce.stream_summary(stream)}
        _BUTCE_CACHE[anahtar] = sonuc
        _BUTCE_CACHE.move_to_end(anahtar)
        while len(_BUTCE_CACHE) > BUTCE_CACHE_MAX:
            _BUTCE_CACHE.popitem(last=False)
        return sonuc


def _histogram(sims) -> dict:
    """Ay sonu K/Z ornekleminin binlenmis hali.

    Binleme SUNUCUDA: 10.000 ham ornek x 7 kasa ~1,2 MB JSON eder, binlenmis
    hali 5 KB. adet degerleri int() ILE cevrilir — np.int64 JSON'a
    serilesmez ve TEK sayac tum ucu 500 yapar (olculdu).
    """
    adet, kenar = np.histogram(np.asarray(sims, dtype=float), bins=45)
    return {"kenar": [_f(float(e), 2) for e in kenar],
            "adet": [int(a) for a in adet]}


# ---- Sonuclar: sezon paketi onbellegi (2026-08-15) ------------------------
#
# TTL YOK — bilincli. I-07'nin (Deger Analizi) TTL gerekcesi burada
# GECMEZ: orada fiyat TAZELIK KAPISI saatle calisir, yani veri hic
# degismeden bir mac+market bayatlayabilir. Bu sayfa OYNANMIS maclari
# gosterir; oynanmis mac zamanla bayatlamaz, yalnizca YENI VERI geldiginde
# degisir. Dolayisiyla tek gecerlilik olcutu revizyon sayaclaridir.
#
# ANAHTARDA IKI SAYAC: `matches` (skor/korner/xG/birlestirme) VE
# `predictions` (yeni tahmin, yeniden fit). Yalniz satir sayisi/toplam
# turevi YETMEZ: mac id'si merge_match_records / _align_renamed ile TASINIR
# ve eski satir SILINIR — sayac olmadan onbellek sessizce bayatlar.
#
# KUPON AYAK SAYACI BU PAKETE GIRMEZ: coupons/coupon_legs icin revizyon
# trigger'i YOK (O-13 yalnizca matches/odds/predictions'a koydu), yani
# onbellege alinsalardi kalici olarak bayatlarlardi. Her istekte ayri
# sorgu ile okunur (Kuponlarim v2 ile ayni gerekce).
SONUC_CACHE_MAX = 4          # icinde bulunulan sezon + son bakilan birkaci
_SONUC_CACHE: OrderedDict[tuple, tuple] = OrderedDict()
_SONUC_LOCK = threading.Lock()


def _sonuc_paketi(c, sezon: str | None, feeder: bool) -> dict:
    """panel.season_results'in onbellekli sarmalayicisi.

    Hesap KILIT DISINDA kosar (cached_model deseni): sonuc orta boy
    (~2.000 mac) ve es zamanli iki istegin ayni sezonu iki kez kurmasi
    yalnizca CPU harcar — Butce'deki bellek sicramasi gerekcesi burada yok.
    """
    kod = sezon or zaman.sezon_kodu()
    anahtar = (kod, bool(feeder))
    surum = (db.data_revision(c, "matches"), db.data_revision(c, "predictions"))
    with _SONUC_LOCK:
        kayit = _SONUC_CACHE.get(anahtar)
        if kayit is not None and kayit[0] == surum:
            _SONUC_CACHE.move_to_end(anahtar)
            return kayit[1]
    paket = panel.season_results(c, sezon=kod, feeder=feeder)
    with _SONUC_LOCK:
        _SONUC_CACHE[anahtar] = (surum, paket)
        _SONUC_CACHE.move_to_end(anahtar)
        while len(_SONUC_CACHE) > SONUC_CACHE_MAX:
            _SONUC_CACHE.popitem(last=False)
    return paket


# ---- Deger Analizi: tarama onbellegi (v2 okuma sayfalari, 2026-08-12) -----
# I-07'nin v2 karsiligi. Iki gecerlilik kosulu BIRDEN aranir:
#   (1) veri surumu (panel.odds_data_version) degismedi VE
#   (2) tarama TTL icinde.
# TTL'siz onbellek I-07'yi SESSIZCE GERI ALIR: tazelik kapisi SAAT ile
# calisir, yani veri hic degismeden de bir mac+market bayatlayabilir —
# sayac donarsa (olculdu: yerel bayat DB'de odds_data_version (0,0)
# donuyor) suresiz onbellek 36 saati asmis fiyati kapidan gecmis gibi
# sunardi. v1 ayni sebeple ttl=3600 kullaniyor (app.py).
DEGER_TTL_SN = 3600.0
DEGER_CACHE_MAX = 24     # 6 lig x son kullanilan ~4 blend
BLEND_ADIM = 0.05        # v1 kaydiricisinin adimi; anahtar kirlenmesini onler
_DEGER_CACHE: OrderedDict[tuple, tuple] = OrderedDict()
_DEGER_LOCK = threading.Lock()


def _blend_q(blend: float) -> float:
    """Blend'i kaydirici adimina kuantalar.

    '?blend=0.5000001' kuantalanmazsa YENI onbellek anahtari acar, tam
    tarama bedelini oder (~0,19 sn/lig) ve LRU'yu bosaltir — kullaniciya
    gorunmeyen bir maliyet.
    """
    return round(round(float(blend) / BLEND_ADIM) * BLEND_ADIM, 4)


def _deger_lig(c, lig: str, blend_q: float, surum) -> tuple:
    """Tek ligin onbellekli taramasi -> (tarandi, ham cerceve).

    Tarama KILIT DISINDA kosar (cached_model deseni): sonuc kucuk (~13 KB)
    ve es zamanli iki istegin ayni ligi iki kez taramasi yalnizca CPU
    harcar — Butce'deki bellek gerekcesi burada YOK.

    min_ev DAIMA 0.0: olculdu, min_ev=0 sonucu her ulasilabilir esigin UST
    KUMESIDIR (43 == 43), yani esik istemcide suzulebilir ve onbellek
    anahtari bir eksen daha kazanmaz.
    """
    anahtar = (lig, blend_q)
    simdi = _simdi()
    with _DEGER_LOCK:
        kayit = _DEGER_CACHE.get(anahtar)
        if kayit is not None:
            k_surum, tarandi, cerceve = kayit
            taze = (simdi - tarandi).total_seconds() < DEGER_TTL_SN
            if k_surum == surum and taze:
                _DEGER_CACHE.move_to_end(anahtar)
                return tarandi, cerceve
    cerceve = value.value_picks(c, lig, blend=blend_q, min_ev=0.0)
    with _DEGER_LOCK:
        _DEGER_CACHE[anahtar] = (surum, simdi, cerceve)
        _DEGER_CACHE.move_to_end(anahtar)
        while len(_DEGER_CACHE) > DEGER_CACHE_MAX:
            _DEGER_CACHE.popitem(last=False)
    return simdi, cerceve


def _deger_tara(c, blend_q: float) -> tuple:
    """Tum yaklasan ligleri tarar -> (satirlar, tarandi, lig_sayaclari, hata).

    Lig bazinda IZOLE: bir ligin taramasi patlarsa (veri/model sorunu) o
    lig 'basarisiz' listesine girer ve sayfa DIGER liglerle cizilir —
    tek lig tum karar sayfasini dusurmemeli.

    Iki suzgec HER ISTEKTE yeniden uygulanir (onbellek SONRASI):
      * kickoff (value.drop_started) — RISK-01;
      * TURETILMIS ORAN YASI — asil I-07 korumasi: tarama TTL icinde olsa
        bile gecen sure oran yasina eklenir ve MAX_ODDS_AGE_H'yi asan
        satir DUSER. Yoksa 35 saatlik bir cekim, bir saat sonra hala
        "taze" sayilirdi.
    """
    surum = panel.odds_data_version(c)
    simdi = _simdi()
    simdi_ts = pd.Timestamp(simdi)
    parcalar, sayaclar, basarisiz = [], {}, []
    en_eski = None
    for lig in panel.upcoming_leagues(c):
        try:
            tarandi, ham = _deger_lig(c, lig, blend_q, surum)
        except Exception as e:                      # noqa: BLE001 - izolasyon
            basarisiz.append({"lig": lig, "mesaj": str(e)[:200]})
            sayaclar[lig] = 0
            continue
        en_eski = tarandi if en_eski is None else min(en_eski, tarandi)
        df = value.drop_started(ham, now=simdi_ts)
        if not df.empty:
            df = df.copy()
            gecen_saat = (simdi - tarandi).total_seconds() / 3600.0
            df["oran_yasi_simdi"] = df["odds_age_h"] + gecen_saat
            df = df[df["oran_yasi_simdi"] <= value.MAX_ODDS_AGE_H]
        sayaclar[lig] = int(len(df))
        if not df.empty:
            parcalar.append(df)
    if parcalar:
        satirlar = pd.concat(parcalar, ignore_index=True)
        satirlar = satirlar.sort_values("ev", ascending=False)
    else:
        # BOS SONUCTA DA KOLONLU: v1'in toplayicisi burada KOLONSUZ cerceve
        # donduruyor ve sonraki her kolon erisimi KeyError veriyor — kurulumda
        # gorunmez, ilk "aday yok" gununde canlida patlar (olculdu).
        satirlar = pd.DataFrame(columns=value.PICK_COLUMNS + ["oran_yasi_simdi"])
    return satirlar, (en_eski or simdi), sayaclar, basarisiz


def _taban_oran(win_prob):
    """Kuponun taban orani (1/p) — hesaplanamiyorsa None.

    Sifir/negatif/eksik olasilikta BOLME YAPILMAZ: Python float'ta
    ZeroDivisionError, numpy float'ta sessizce inf cikar ve inf yaniti
    KOMPLE 500 yapar (bkz. _f). Sema win_prob > 0 kisiti tasimadigi icin
    (db.py coupons) bu muhafiz gercek bir sinirdir, ihtiyati degil.
    """
    try:
        p = float(win_prob)
    except (TypeError, ValueError):
        return None
    if not p > 0:
        return None
    return _f(1.0 / p)


def _tazelik_blok(c, yaslar: dict[str, float | None] | None = None) -> dict:
    """Lig bazli oran tazeligi — Ozet ve Veri Yonetimi'nin ORTAK olcumu.

    Codex UI-03'un kapanisi lig bazli tazeligi tek kaynaga baglamisti
    (panel.league_fetch_ages + freshness_status, esik value.MAX_ODDS_AGE_H);
    bu yardimci onu iki ucta da AYNI cagriyla servis eder. Tek taze lig
    sistemi yesil gosteremez, yaklasan maci olmayan lig yukumluluk disidir.

    `yaslar` HAZIRSA disaridan gecilir: Veri Yonetimi ayni sozlugu zaten
    kolon basina cekim yasi icin hesapliyor ve ikinci kez sorgulamak bos
    maliyet olurdu. Bir donem o uc bloku ELLE kuruyordu (ayni ifade, ayri
    kod) — parity testi yalniz metin+cip karsilastirdigi icin sekil sessizce
    ayrisabiliyordu; artik tek yerden serilesir.
    """
    if yaslar is None:
        bekleyen, _oranli, _tahminli = panel.upcoming_coverage(c)
        yaslar = panel.league_fetch_ages(c, sorted(bekleyen))
    metin, cip = panel.freshness_status(
        yaslar, value.MAX_ODDS_AGE_H, "Oranlar taze")
    # `kisa`: kenar cubugu (240px) tam metni tasiyamaz. AYRI OLCU DEGIL —
    # panel.freshness_short cip TURUNDEN turetir, yani bu blogu kullanan
    # DORT yuzey de ayni sozcugu gosterir ve parity testleri kapsar.
    return {"metin": metin, "cip": cip,
            "kisa": panel.freshness_short(cip),
            "esik_saat": value.MAX_ODDS_AGE_H,
            "en_eski_saat": _f(max((v for v in yaslar.values() if v is not None),
                                   default=None), 1)}


def _kapilar_blok(hz, m) -> dict:
    """Canliya gecis kapilarinin TEK serilestirmesi.

    Ozet ve Kuponlarim/dogrulama ayni bloku donduruyor. Iki ucta ayri ayri
    yazilsaydi, projenin defalarca yasadigi sinif tekrarlanirdi: ayni
    readiness icin IKI YUZEY FARKLI SAYI gosterir (2026-08-11'de v1 Ozet ile
    Kuponlarim arasinda birebir bu olmustu — biri expm1(ort. log), digeri ham
    log'u %-isaretiyle basiyordu). Kapi mantigi DEGISMEZ: monitor.readiness
    ne diyorsa o.
    """
    from . import monitor

    return {
        # N ve CLV YALNIZ source='auto' ayaklardan sayilir; etiket bunu
        # soylemek zorunda ("populasyon etikette").
        "n": int(hz["n"]), "n_target": int(hz["n_target"]),
        "n_ok": bool(hz["n_ok"]), "n_manual": int(hz["n_manual"]),
        # Deger kapinin KENDI buyuklugunden turetilir: expm1(ort. log).
        "clv_yuzde": (_f(math.expm1(hz["clv_mean"]), 5)
                      if hz["clv_mean"] is not None else None),
        "clv_log": _f(hz["clv_mean"], 5),
        "clv_lo": _f(hz["clv_lo"], 5),
        "clv_ok": bool(hz["clv_ok"]), "clv_n": int(hz["clv_n"]),
        "clv_days": int(hz["clv_days"]),
        "clv_days_min": int(hz["clv_days_min"]),
        "clv_cov": _f(hz["clv_cov"], 4),
        "clv_cov_min": _f(hz["clv_cov_min"], 4),
        "logloss": _f(m["log_loss"], 4) if m else None,
        "baz_logloss": _f(m["baseline_log_loss"], 4) if m else None,
        "isabet": _f(m["accuracy"], 4) if m else None,
        "logloss_n": int(hz["logloss_n"]),
        "logloss_ok": bool(hz["logloss_ok"]),
        "logloss_min_n": int(monitor.MIN_LOGLOSS_N),
        "band": [_f(hz["band"][0], 3), _f(hz["band"][1], 3)],
        # Kapanis kapsami CLV'nin ON SARTIDIR, dorduncu kapi degil.
        "gecen": int(bool(hz["n_ok"]) + bool(hz["clv_ok"])
                     + bool(hz["logloss_ok"])),
        "kapi_sayisi": 3,
        "ready": bool(hz["ready"]),
        "markets": {k: int(v) for k, v in (hz.get("markets") or {}).items()},
        # Market bazli performans (bilgi; 2026-09-03): `markets`in tipi
        # DEGISMEZ, ayri anahtar — 7. incelemenin onerdigi tip degisikligi
        # canli paneli dusururdu (int(v) yukarida).
        "market_perf": {
            k: {"n": int(v["n"]), "won": int(v["won"]),
                "roi_flat": _f(v["roi_flat"], 4)}
            for k, v in (hz.get("market_perf") or {}).items()},
        # H2: N'in icindeki TARTISMALI ayak sayisi. Kapi degil SERH —
        # 'gecen'/'ready' hesabina girmez, ama sayac okunurken gorunur.
        "n_conflict": int(hz.get("n_conflict") or 0),
        "conflict_matches": int(hz.get("conflict_matches") or 0),
    }


def _acik_kuponlar(acik: dict, mid: int) -> list[dict]:
    """Macin ACIK kupon ayaklari -> JSON; rozetin ("MAÇTA KUPON VAR") gerekcesi.

    2026-09-05 (Hakan): `maruziyet` MAC bazli bir bayraktir ve rozet "AÇIK
    KUPON" deyince secim bazli okunuyordu; SPA artik acik kuponun numarasini
    ve secimini de yazar. Kaynak coupon.open_legs_by_match (open_match_ids
    ondan turer) — iki alan ayrisamaz.
    """
    return [{"id": int(a["kupon_id"]), "market": _metin(a["market"]),
             "market_ad": fmt.market_label(a["market"]),
             "secim_ad": fmt.outcome_label(a["market"], a["outcome"])}
            for a in acik.get(int(mid), [])]


def _esik_satiri(s: dict) -> dict:
    """esikler.kanit_esikleri satirinin JSON-guvenli serilestirmesi.

    deger/hedef/oran float olabilir (NaN/inf muhafizi `_f`); sayaclar int
    kalir. Alan kumesi esikler ile AYNIDIR — SPA `EsikSatiri` tipi buna
    bagli, test_esikler ucun satir kumesini modulle kilitler.
    """
    def _sayi(v):
        if v is None or isinstance(v, bool):
            return v
        if isinstance(v, int):
            return int(v)
        return _f(v, 5)

    return {
        "grup_kod": _metin(s["grup_kod"]),
        "grup": _metin(s["grup"]), "anahtar": _metin(s["anahtar"]),
        "ad": _metin(s["ad"]), "deger": _sayi(s["deger"]),
        "hedef": _sayi(s["hedef"]), "oran": _f(s["oran"], 4),
        "durum": _metin(s["durum"]), "birim": _metin(s["birim"]),
        "kaynak": _metin(s["kaynak"]), "not": _metin(s["not"]) or "",
        "metin": _metin(s["metin"]) or "",
    }


def _kalibrasyon_blok(live) -> dict:
    """Kalibrasyon tablosunun TEK serilestirmesi (bkz. _kapilar_blok)."""
    kalib = []
    if len(live) >= panel.KALIB_MIN_N:
        # evaluate/calibration_table ancak KOLONLU cerceve ile calisir: bos
        # defterde load_settled_predictions pivot ONCESI ham cerceve dondurur
        # ve pH/pD/pA kolonlari YOKTUR (KeyError).
        for satir in backtest.calibration_table(live).to_dict("records"):
            kalib.append({"aralik": satir["aralik"],
                          "tahmin_ort": _f(satir["tahmin_ort"], 4),
                          "gerceklesen": _f(satir["gerceklesen"], 4),
                          "adet": int(satir["adet"])})
    return {"yeterli": bool(kalib), "n": int(len(live)),
            "min_n": panel.KALIB_MIN_N, "noktalar": kalib}


# Panel tarih filtresi: SPA daima MUTLAK yerel gun gonderir ('2026-08-14'),
# "son 3 gun" gibi GORELI bir ifade DEGIL. Gerekce iki tane:
#   (1) "bugun"un ne oldugune tek yer karar verir (kullanicinin takvimi);
#       goreli deger gonderilseydi uretim ile kaydetme gece yarisi
#       sinirinda FARKLI pencereye dusebilirdi (kupon kaydinda uc, kuponu
#       ayni parametrelerle YENIDEN kurar — pencere de bir parametredir).
#   (2) Adres/gunluk okunabilir kalir (?bas=2026-08-14&bit=2026-08-16).
# Hizli cipler (Bugun / 3 gun / 7 gun) yalnizca ARAYUZ kisayoludur ve
# tiklandiklari anda mutlak gune cevrilirler.
#
# TANIM SIRASI ONEMLI: asagidaki Pydantic modelleri bu deseni SINIF
# GOVDESINDE kullanir, yani import aninda cozulmus olmali (yerel bir sabit
# gibi ertelenmez — olculdu: NameError).
GUN_DESENI = r"^\d{4}-\d{2}-\d{2}$"


def _pencere(bas: str | None, bit: str | None) -> tuple[str | None, str | None]:
    """Yerel gun araligi -> UTC damga sinirlari (yari acik), ya da 400.

    Bicim dogrulamasi Query/Field(pattern=...) ile bildirimseldir (422);
    burada yakalanan sey TAKVIMSEL gecersizlik (2026-02-31) ve TERS
    araliktir. Sessizce bos liste dondurmek YASAK: kullanici onu "kupon
    yok" diye okur.
    """
    try:
        return zaman.local_day_bounds(bas, bit)
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=f"Tarih aralığı geçersiz: {e}") from e


# --- Mutasyon govdeleri (istek semalari) ---
#
# MODUL DUZEYINDE OLMAK ZORUNDA. Bu dosyada `from __future__ import
# annotations` aktif, yani tum annotation'lar STRING'e donuyor ve FastAPI
# onlari typing.get_type_hints ile MODUL GLOBALLERINDEN cozuyor. Model
# _api_router() icinde yerel tanimlanirsa cozulemez ve FastAPI govdeyi
# SORGU PARAMETRESI sanar — olculdu: POST /api/kasa
# {"detail":[{"type":"missing","loc":["query","govde"]}]} veriyordu.


class KasaGovde(BaseModel):
    # ge=0: set_bankroll negatifi zaten 0'a kirpiyor ama sessiz kirpma
    # yerine ACIK red daha dogru (kullanici yazdigini gormeli).
    tutar: float = Field(ge=0, le=100_000_000)


class KuponKaydetGovde(BaseModel):
    """Kaydetme istegi — KUPON ICERIGI TASIMAZ, YALNIZ SECIM.

    SUNUCU ISTEMCININ KUPONUNA GUVENMEZ. v1'de uretim `st.session_state`
    icindeydi ve ayni surecte dogrulaniyordu; REST'te istemci bayat ya da
    kurcalanmis bir ayak listesi gonderebilir. Bu yuzden istek yalniz
    (uretim parametreleri + imza + secilen indisler) tasir ve sunucu
    kuponu AYNI parametrelerle YENIDEN KURAR. Boylece deftere giden sey
    her zaman SUNUCUNUN o anki verisinden uretilmis olur.

    imza: uretim anindaki oran veri surumu (panel.odds_data_version).
    Sunucu yeniden hesaplar; tutmuyorsa 409 — v1'in "oneriler guncel
    degil, yeniden uretin" kapisinin karsiligi.
    """
    ligler: list[str] = Field(min_length=1, max_length=32)
    legs: int = Field(ge=2, le=5)
    min_ev: float = Field(ge=0.0, le=0.10)
    target: float = Field(ge=0.0, le=1000.0)
    # Mac tarihi penceresi (yerel gun) — URETIM PARAMETRESIDIR, kupon
    # icerigi degil: sunucu kuponu bu pencereyle yeniden kurar. Istemci
    # uretimde ne gonderdiyse kaydetmede AYNISINI gonderir; farkli
    # gonderirse indisler baska bir listeye isaret eder ve aralik disi
    # indis 409 ile reddedilir.
    bas: str | None = Field(default=None, pattern=GUN_DESENI)
    bit: str | None = Field(default=None, pattern=GUN_DESENI)
    imza: str
    kombine_indisleri: list[int] = Field(default_factory=list, max_length=10)
    tekli_indisleri: list[int] = Field(default_factory=list, max_length=10)


class LiglerGovde(BaseModel):
    # Bos liste = "hicbir lig" demektir ve sessizce 0 istekle basarili
    # donmek yaniltir; en az bir lig sart.
    ligler: list[str] = Field(min_length=1, max_length=32)


class KotasyonGovde(BaseModel):
    ayak_id: int
    # 1.0 ve alti "fiyat yok" yer tutucusudur; makas.add_quote reddeder.
    oran: float = Field(gt=1.0, le=1000.0)


class IslemGovde(BaseModel):
    kupon_id: int
    # Uc secenek (2026-08-10 Hakan karari): 'oynandi' = OLCUM provasi,
    # 'oynandi-gercek' = platformda GERCEK para, 'iptal' = son saniye
    # kurali. Serbest metin KABUL EDILMEZ — rapor bu degerlere gore
    # gercek/olcum ayrimi yapiyor.
    karar: str = Field(pattern="^(oynandi|oynandi-gercek|iptal)$")
    oran: float = Field(gt=1.0, le=100_000.0)


KUPON_DURUMLARI = ("open", "won", "lost", "void")


def _api_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/saglik")
    def saglik(request: Request, c=Depends(_conn)):
        """Deploy kanaryasi. Kimlik ISTEMEZ ve VERI DONDURMEZ; uc soruya
        birden cevap verir — ucu de sessizce yesil yanan ariza sinifidir:

        (1) DB gercekten acilir mi? 2026-08-08'de birebir yasandi:
            release/data bagi kopuktu, panel tarayicida "unable to open
            database file" veriyordu, saglik YESILDI. DB'ye dokunmayan
            kanarya o hatayi goremez — burada dokunulur, acilamazsa 500.
        (2) Bu surec HANGI release'i kosuyor? current symlink'inin atomik
            degismesi KOSAN surece etki etmez; restart unutulursa "yeni SPA
            / eski API" catallanmasi olusur ve baska hicbir olcum gormez.
        (3) Oturum sirri KALICI mi? Sir yoksa create_app gecici anahtar
            uretir ve oturumlar her restart'ta duser (kullaniciya "surekli
            cikis yapiyorum" olarak yansir). Yalniz KAYNAK bildirilir,
            degerin kendisi asla.
        (4) DB'nin SEKLI kodun bekledigiyle ortusuyor mu? 7. bagimsiz
            inceleme (2026-08-18) P-07: v1 Streamlit paneli acilista
            init_db cagirdigi icin kendini ONARIYORDU, v2 bunu sessizce
            dusurdu. Olcu SURUM DEGIL SEKILDIR — yeni TABLO ekleyen surum
            schema_version'i hic degistirmez, yani surum karsilastirmasi bu
            sinifa YAPISAL OLARAK KORDUR (olculdu: surumler ESITKEN
            status_log dusurulmus kopyada burasi 200 verirken /api/ozet 500).

        SERH — (4) `ok`u ETKILEMEZ, BILEREK. Migration dagitimdan SONRAKI
        ilk cron/panel acilisiyla uygulanir (belgeli takas: rollback
        penceresi acik kalsin diye). Sert kapi yapilsaydi her migration'li
        dagitim deploy_uzak.sh'in saglik kontrolunu dusurup OTOMATIK
        ROLLBACK'e girerdi — 6. incelemenin P0-05'iyle ayni sinif hata.
        Burasi RAPOR EDER, ENGELLEMEZ.
        """
        c.execute("SELECT 1").fetchone()
        cfg = request.app.state.auth_cfg
        cevap = {"ok": True, "surum": SURUM,
                 "oturum_siri": cfg.session_secret_kaynak or "gecici"}
        try:
            bosluk = db.schema_gap(c)
        except Exception as e:   # olcum arizasi kanaryayi dusurmemeli
            cevap["sema"] = {"olculemedi": str(e)[:120]}
        else:
            cevap["sema"] = {"eksik_tablo": bosluk["tablo"],
                             "eksik_kolon": bosluk["kolon"],
                             "uyumlu": not (bosluk["tablo"] or bosluk["kolon"])}
        return cevap

    @router.get("/api/me")
    def me(kimlik: Identity = Depends(panel_auth.current_identity)):
        return {"email": kimlik.email, "name": kimlik.name, "role": kimlik.role}

    @router.get("/api/armalar")
    def armalar(kimlik: Identity = Depends(panel_auth.current_identity)):
        """Takim adi -> arma dosyasi eslemesi (DESIGN.md §12).

        BULANIK ESLEME YOK, v1 ile ayni ilke: tablo ne diyorsa o. Yanlis
        arma gostermek armasiz birakmaktan KOTUDUR (CLAUDE.md'deki
        Atletico->Real vakasi). Tablo yoksa bos doner ve SPA bas harfe
        duser — sayfa DUSMEZ.
        """
        yol = (Path(__file__).resolve().parent.parent / "static" / "takimlar"
               / "eslesme.json")
        try:
            tablo = json.loads(yol.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tablo = {}
        ligler = sorted(
            p.stem for p in
            (Path(__file__).resolve().parent.parent / "static" / "ligler")
            .glob("*.png")) if (Path(__file__).resolve().parent.parent
                                / "static" / "ligler").is_dir() else []
        return {"takimlar": tablo, "ligler": ligler, "taban": "/api/arma"}

    @router.get("/api/ligler")
    def ligler(kimlik: Identity = Depends(panel_auth.current_identity),
               c=Depends(_conn)):
        # `izleme`: bahis akisina kapali lig (value.IZLEME_LEAGUES) — SPA
        # cipe isaret koyar ve Kupon Oner seciciden dusurur (2026-09-05).
        return [{"kod": lg, "ad": fmt.league_label(lg),
                 "izleme": lg in value.IZLEME_LEAGUES}
                for lg in panel.upcoming_leagues(c)]

    @router.get("/api/kabuk")
    def kabuk(kimlik: Identity = Depends(panel_auth.current_identity),
              c=Depends(_conn)):
        """Kenar cubugunun tek kaynagi (DESIGN.md §5).

        kasa_salt_okur 2026-08-12'de FALSE oldu (gecis 2a): kasa yazim yolu
        POST /api/kasa ile v2'ye geldi. Bayrak SILINMEDI cunku isi hala
        var — SPA buna bakip duzenleyiciyi cizer ya da "v1'de" der; ileride
        rol viewer'a duserse (security.role_for) tek yerden kapatilabilir.
        DEGER ROLDEN TURETILIR: viewer yazamaz, dolayisiyla ona salt-okur
        gorunmelidir.

        `tazelik` (2026-08-14): kenar cubugu son cekim DAMGASINI gosteriyordu
        ve okuyan onu 36 saatlik esikle kafadan karsilastirmak zorundaydi.
        Blok Ozet/Veri/Tahminler ile AYNI `_tazelik_blok` cagrisindan gelir —
        DORDUNCU bir tazelik tanimi yazilmaz; parity testi ayrismada kirilir.
        """
        from . import bankroll
        from . import coupon as coupon_mod
        kasa = bankroll.get_bankroll(c)
        return {
            "kasa": _f(kasa, 2),
            "acik_kupon": panel.coupon_count(c, "open"),
            "son_oran_cekimi": _damga(panel.last_odds_fetch(c)),
            "son_tahmin": _damga(panel.last_prediction_at(c)),
            "kasa_salt_okur": not kimlik.is_admin,
            "tazelik": _tazelik_blok(c),
            # Rutinin kupon ufku (gun). SPA Kupon Öner'in VARSAYILAN tarih
            # penceresini bundan turetir — sayiyi arayuze sabitlemek
            # (v1'de defalarca yasanan sinif) rutin degisince sessizce
            # yanlis pencere gosterirdi.
            "kupon_ufku_gun": int(coupon_mod.MAX_HORIZON_DAYS),
        }

    # ---------------- MUTASYONLAR (gecis 2a) -------------------------------
    # Bes ANLIK mutasyon; hepsinin sayfasi zaten v2'de. Uzun suren isler
    # (fetch_odds / predict / settle) faz 2b'de, kupon kaydi faz 2c'de
    # AYRI bloklarda geldi (asagida). Hepsi _mutasyon()'dan
    # gecer: admin rolu + audit
    # zinciri + joblock + cooldown + idempotency.

    @router.post("/api/kasa")
    def kasa_yaz(govde: KasaGovde, request: Request,
                 kimlik: Identity = Depends(panel_auth.current_identity),
                 c=Depends(_yaz_conn)):
        from . import bankroll

        _csrf(request)
        eski = bankroll.get_bankroll(c)
        _mutasyon(kimlik, "bankroll_set",
                  lambda: bankroll.set_bankroll(c, govde.tutar),
                  details={"old_tl": int(eski or 0), "new_tl": int(govde.tutar)},
                  cooldown=1)
        c.commit()
        return {"kasa": _f(bankroll.get_bankroll(c), 2)}

    @router.post("/api/kupon/{kupon_id}/sil")
    def kupon_sil(kupon_id: int, request: Request,
                  kimlik: Identity = Depends(panel_auth.current_identity),
                  c=Depends(_yaz_conn)):
        """Manuel VE acik kuponu siler. Iki kati kural coupon.py'de:
        source='auto' silinemez (kanit defteri) ve sonuclanmis kupon
        silinemez (kanit geriye donuk degistirilemez) — ihlal ValueError
        firlatir, _mutasyon onu 422 + ACIK mesaja cevirir."""
        from . import coupon

        _csrf(request)
        _mutasyon(kimlik, "coupon_delete_manual",
                  lambda: coupon.delete_manual_coupon(c, kupon_id),
                  details={"coupon_id": kupon_id},
                  idempotency_key=str(kupon_id))
        c.commit()
        return {"silinen": kupon_id}

    @router.post("/api/kupon/manuel-sil-tumu")
    def kupon_sil_tumu(request: Request,
                       kimlik: Identity = Depends(panel_auth.current_identity),
                       c=Depends(_yaz_conn)):
        from . import coupon

        _csrf(request)
        idler = [r[0] for r in c.execute(
            "SELECT id FROM coupons WHERE source='manual' AND status='open'")]
        n = _mutasyon(kimlik, "coupon_delete_all_manual",
                      lambda: coupon.delete_all_manual_open(c),
                      details={"coupon_ids": sorted(idler)},
                      cooldown=2)
        c.commit()
        return {"silinen_sayi": int(n or 0)}

    @router.post("/api/makas/kotasyon")
    def makas_kotasyon(govde: KotasyonGovde, request: Request,
                       kimlik: Identity = Depends(panel_auth.current_identity),
                       c=Depends(_yaz_conn)):
        from . import makas

        _csrf(request)
        _mutasyon(kimlik, "platform_quote_add",
                  lambda: makas.add_quote(c, govde.ayak_id, govde.oran),
                  details={"leg_id": govde.ayak_id, "price": float(govde.oran)},
                  cooldown=1)
        c.commit()
        return {"ayak_id": govde.ayak_id, "oran": _f(govde.oran)}

    @router.post("/api/islem")
    def islem_kaydet(govde: IslemGovde, request: Request,
                     kimlik: Identity = Depends(panel_auth.current_identity),
                     c=Depends(_yaz_conn)):
        from . import makas

        _csrf(request)
        _mutasyon(kimlik, "execution_log_add",
                  lambda: makas.log_execution(c, govde.kupon_id, govde.karar,
                                              govde.oran),
                  details={"coupon_id": govde.kupon_id, "decision": govde.karar,
                           "observed_price": float(govde.oran)},
                  cooldown=1)
        c.commit()
        return {"kupon_id": govde.kupon_id, "karar": govde.karar}

    # ---- KUPON ONER (faz 2c) ----------------------------------------------
    # URETIM bir OKUMADIR (GET): DB'ye yazmaz ve POST olsaydi mutasyon
    # degismezini (POST rotalari == v2 mutasyonlari) kirardi.
    # KAYDETME tek mutasyondur ve kuponu YENIDEN KURAR — istemcinin
    # gonderdigi ayak listesine guvenilmez (bkz. KuponKaydetGovde).

    def _kupon_uret(c, ligler: list[str], legs: int, min_ev: float,
                    target: float, bas: str | None = None,
                    bit: str | None = None):
        """(picks, kombineler, tekliler, imza) — TEK kaynak.

        Hem GET /api/kupon/oner hem POST /api/kupon/kaydet bunu cagirir;
        ayrisirlarsa kullanicinin gordugu kupon ile kaydedilen kupon
        farkli olabilirdi. TARIH PENCERESI de bir uretim parametresidir ve
        iki ucta AYNI degerle gelir (bkz. GUN_DESENI notu).
        """
        from . import coupon

        surum = panel.odds_data_version(c)
        satirlar, _tarandi, _sayac, _basarisiz = _deger_tara(
            c, _blend_q(value.LIVE_BLEND))
        if not satirlar.empty:
            satirlar = satirlar[satirlar["ev"] >= min_ev]
            if "league" in satirlar.columns:
                satirlar = satirlar[satirlar["league"].isin(ligler)]
        if not satirlar.empty and (bas or bit):
            alt, ust = _pencere(bas, bit)
            # 'date' kolonu UTC'dir (value_picks: str(match_date)[:16]);
            # cozulemeyen damga NaT olur ve DUSER — drop_started ile ayni
            # fail-closed yon: tarihi bilinmeyen mac tarih penceresine
            # "belki uyar" diye alinmaz.
            kickoff = pd.to_datetime(satirlar["date"], utc=True,
                                     errors="coerce")
            secim = kickoff.notna()
            if alt:
                secim &= kickoff >= pd.Timestamp(alt)
            if ust:
                secim &= kickoff < pd.Timestamp(ust)
            satirlar = satirlar[secim]
        kombineler = (coupon.build_combos(satirlar, legs=legs,
                                          target_odds=target or None, top=3)
                      if not satirlar.empty else [])
        tekliler = (coupon.build_singles(satirlar, top=4)
                    if not satirlar.empty else [])
        return satirlar, kombineler, tekliler, str(surum)

    def _ayak_json(leg: dict) -> dict:
        return {
            "match_id": int(leg["match_id"]), "mac": _metin(leg.get("match")),
            "lig": _metin(leg.get("league")), "tarih": _damga(leg.get("date")),
            "market": _metin(leg.get("market")),
            "market_ad": fmt.market_label(leg.get("market")),
            "secim_ad": fmt.outcome_label(leg.get("market"), leg.get("outcome")),
            "oran": _f(leg.get("price")), "ev": _f(leg.get("ev")),
            "p_est": _f(leg.get("p_est")),
            "sirket": fmt.bookmaker_label(leg.get("bookmaker")),
        }

    @router.get("/api/kupon/oner")
    def kupon_oner(lig: list[str] = Query(default=[]),
                   legs: int = Query(default=3, ge=2, le=5),
                   min_ev: float = Query(default=0.02, ge=0.0, le=0.10),
                   target: float = Query(default=0.0, ge=0.0, le=1000.0),
                   bas: str | None = Query(default=None, pattern=GUN_DESENI),
                   bit: str | None = Query(default=None, pattern=GUN_DESENI),
                   kimlik: Identity = Depends(panel_auth.current_identity),
                   c=Depends(_conn)):
        """Kupon adaylarini uretir (SALT OKUR).

        Kickoff suzgeci (`drop_started`) ve turetilmis oran yasi
        `_deger_tara` icinde HER istekte yeniden kosar — RISK-01 ve I-07.
        `imza` oran veri surumudur ve kaydetmede geri istenir.

        `bas`/`bit` MAC TARIHI (kickoff) penceresidir, yerel gun. Kupon
        uretimini gercekten kisitlar — Deger Analizi'ndeki ayni adli
        suzgec YALNIZ gorunumdur; oradaki liste bilgi, burasi akistir.
        """
        from . import bankroll, coupon

        ligler = lig or panel.upcoming_leagues(c)
        satirlar, kombineler, tekliler, imza = _kupon_uret(
            c, ligler, legs, min_ev, target, bas, bit)

        havuz = coupon._pool(satirlar) if not satirlar.empty else []
        erisim = (coupon.combo_reach(satirlar, legs, target or None)
                  if not satirlar.empty else {})
        # Pencere butcesi ACIK kuponlarla tohumlanir (RISK-03) — panel notu
        # canli rutinin karariyla AYNI kaynaktan gelir.
        pencere = coupon.window_note(havuz, seed=coupon.open_window_usage(c))
        expo = set(coupon.open_match_ids(c))
        acik = coupon.open_legs_by_match(c)
        kasa = bankroll.get_bankroll(c) or 0.0
        p_min, p_max = bankroll.platform_limits(c)

        def _fis(tur: str, ayaklar: list[dict], oran, prob, ev,
                 kelly8=None) -> dict:
            # Kombine payi bankroll.combo_share ile (v1 app.py:2313 ile AYNI
            # fonksiyon); tekli zaten value_picks'ten kelly8 tasiyor.
            # Ayni sayiyi iki yerde farkli hesaplamak RISK-04 sinifidir.
            k8 = kelly8
            if k8 is None and tur == "combo":
                try:
                    k8 = bankroll.combo_share(float(prob), float(oran))
                except (TypeError, ValueError):
                    k8 = None
            return {
                "tur": tur,
                # Yer imi anahtari ICERIKTEN uretilir (UI-01): sira numarali
                # anahtar yeni uretimde BASKA kupona isaret ediyordu.
                "anahtar": coupon.bookmark_key(tur, ayaklar),
                "ayaklar": [_ayak_json(a) for a in ayaklar],
                "toplam_oran": _f(oran), "olasilik": _f(prob), "ev": _f(ev),
                "kelly8": _f(k8),
                "pay_tl": (_f(bankroll.stake_tl(k8, kasa, p_min, p_max), 2)
                           if (k8 is not None and kasa > 0) else None),
                "maruziyet": any(int(a["match_id"]) in expo for a in ayaklar),
                "acik_kuponlar": [k for a in ayaklar
                                  for k in _acik_kuponlar(acik, int(a["match_id"]))],
                "pencere_kod": (pencere.get((int(ayaklar[0]["match_id"]),
                                             ayaklar[0].get("market"),
                                             ayaklar[0].get("outcome")))
                                if len(ayaklar) == 1 else None),
            }

        return {
            "imza": imza,
            "parametre": {"ligler": ligler, "legs": legs,
                          "min_ev": _f(min_ev), "target": _f(target),
                          # Pencere de bir uretim parametresidir: SPA'nin
                          # "ayarlar uretimden sonra degisti" bandi bu
                          # ekseni de karsilastirir.
                          "bas": bas, "bit": bit},
            "uygun_secim": (int(satirlar["tradeable"].sum())
                            if not satirlar.empty
                            and "tradeable" in satirlar.columns else 0),
            "havuz": len(havuz),
            "erisim": {k: (_f(v) if isinstance(v, float) else v)
                       for k, v in (erisim or {}).items()},
            "kombineler": [_fis("combo", k["legs"], k["total_price"],
                                k["win_prob"], k["ev"]) for k in kombineler],
            "tekliler": [_fis("single", [t], t["price"], t["p_est"], t["ev"],
                              kelly8=t.get("kelly8")) for t in tekliler],
            "platform": {"min": _f(p_min, 2), "max": _f(p_max, 2)},
            "kasa": _f(kasa, 2),
        }

    @router.post("/api/kupon/kaydet")
    def kupon_kaydet(govde: KuponKaydetGovde, request: Request,
                     kimlik: Identity = Depends(panel_auth.current_identity),
                     c=Depends(_yaz_conn)):
        """Secilen kuponlari kaydeder — SUNUCU YENIDEN KURAR.

        Bayatlik kapisi v1 ile ayni anlamda: uretim imzasi (oran veri
        surumu) degistiyse kaydetme YAPILMAZ ve kullanici yeniden
        uretmeye yonlendirilir. v1'de bu kontrol istemci-oturumundaydi;
        burada SUNUCUDA.

        save_coupon'un KENDI zinciri ayrica kosar ve son sozu odur:
        _assert_playable (scheduled + gelecek kickoff, BEGIN IMMEDIATE
        kilidi altinda), _assert_current_odds (ayagin fiyati son cekimde
        birebir bulunmali ve cekim MAX_ODDS_AGE_H'den taze olmali),
        maruziyet, kupon-ici benzersiz mac, MAX_COMBO_LEGS, carpim
        tutarliligi. Yani istemci bayat veri gonderse bile defter korunur.
        """
        import hashlib

        from . import coupon

        _csrf(request)
        satirlar, kombineler, tekliler, imza = _kupon_uret(
            c, govde.ligler, govde.legs, govde.min_ev, govde.target,
            govde.bas, govde.bit)
        if imza != govde.imza:
            raise HTTPException(
                status_code=409,
                detail="Öneriler güncel değil — oran verisi üretimden sonra "
                       "değişti. Kuponları yeniden oluşturun.")

        sonuclar = []
        acik_imzalar = coupon.open_signatures(c)
        for tur, indisler, kaynak in (("combo", govde.kombine_indisleri, kombineler),
                                      ("single", govde.tekli_indisleri, tekliler)):
            for i in indisler:
                if not 1 <= i <= len(kaynak):
                    raise HTTPException(
                        status_code=409,
                        detail="Seçim listesi değişti — kuponları yeniden "
                               "oluşturun.")
                k = kaynak[i - 1]
                ayaklar = k["legs"] if tur == "combo" else [k]
                fiyat = k["total_price"] if tur == "combo" else k["price"]
                olasilik = k["win_prob"] if tur == "combo" else k["p_est"]
                etiket = (f"Kupon #{i}" if tur == "combo"
                          else f"Tekli — {_metin(k.get('match'))}")

                # v1 ile AYNI iki on-eleme: zaten acik ayni kupon, ve
                # maruziyet. Ikisi de save_coupon'da da var ama burada
                # ATLANIR (hata degil) — v1 davranisi birebir.
                if coupon._leg_signature(ayaklar) in acik_imzalar:
                    sonuclar.append({"etiket": etiket, "durum": "atlandi",
                                     "mesaj": "zaten açık kuponlarda kayıtlı"})
                    continue
                if {a["match_id"] for a in ayaklar} & set(coupon.open_match_ids(c)):
                    sonuclar.append({
                        "etiket": etiket, "durum": "atlandi",
                        "mesaj": "maçında zaten açık kupon var (maruziyet "
                                 "koruması); önce Kuponlarım'dan kaldırın"})
                    continue

                imza_hash = hashlib.sha256(
                    repr(coupon._leg_signature(ayaklar)).encode("utf-8")).hexdigest()
                try:
                    cid = _mutasyon(
                        kimlik, "coupon_save",
                        lambda a=ayaklar, t=tur, f=fiyat, o=olasilik, e=k["ev"]:
                            coupon.save_coupon(c, t, a, f, o, e),
                        details={"kind": tur, "legs": len(ayaklar),
                                 "signature": imza_hash},
                        idempotency_key=imza_hash,
                        gecir=coupon.GATE_ERRORS)
                # M8'in v2 karsiligi: BEKLENEN kapi reddi (pencere butcesi /
                # acik maruziyet / kickoff-durum / bayat fiyat) yalniz O
                # ADAYI atlar, parti devam eder. Eskiden ilk red tum yaniti
                # 422 yapiyordu ve ONCEKI kuponlarin KAYDEDILDIGI bilgisi
                # kullaniciya hic ulasmiyordu (kayit gercekten olmustu —
                # her ayak kendi commit'ini aliyor — yani veri degil BILGI
                # kaybiydi). Beklenmeyen hata (ozellikle _validate_coupon'un
                # ciplak ValueError'lari) AKISI DURDURMAYA DEVAM EDER:
                # onlar uretim hatasidir ve sessizce yutulursa bozuk aday
                # uretimi gorunmez olurdu.
                #
                # Dongunun ayni baglantida guvenle devam etmesi save_coupon'un
                # kendi `except: conn.rollback(); raise` dalina dayanir —
                # kapi reddi BEGIN IMMEDIATE altinda olusur ve geride acik
                # transaction birakmaz.
                except coupon.GATE_ERRORS as exc:
                    sonuclar.append({
                        "etiket": etiket, "durum": "atlandi",
                        "mesaj": f"{coupon.gate_reason(exc)}: {exc}"})
                    continue
                c.commit()
                sonuclar.append({"etiket": etiket, "durum": "kaydedildi",
                                 "kupon_id": int(cid) if cid else None})
        return {"sonuclar": sonuclar,
                "kaydedilen": sum(1 for s in sonuclar
                                  if s["durum"] == "kaydedildi")}

    # ---- UZUN SUREN ISLER (faz 2b) ----------------------------------------
    # v1 bunlari SENKRON kosturuyordu (Streamlit arayuzu bloklar). Ayni
    # davranis birebir tasindi; is modeli (baslat + durum sorgula) BILEREK
    # kurulmadi: gercek sureler HIC olculmedi (bu dugmeler canlida hic
    # basilmamisti — raporlar/panel_yazim_yolu_kullanim_olcumu_2026-08-12.md)
    # ve olculmemis bir soruna mimari kurmak, projenin kendi "kanitsiz
    # akisa giremez" disiplinine aykiri olurdu. Ilk gercek kullanimlardan
    # sonra denetim gunlugu attempt->succeeded farkini verir; is modeli
    # ancak o sayilar gerektirirse kurulur.
    #
    # Cooldown'lar v1 ile AYNI: fetch_odds 300 sn, predict 30 sn,
    # settle 300 sn — kota korumasi bu sayilarda.

    def _sport_keys(ligler: list[str]) -> list[str]:
        """Lig kodlarini odds-api spor anahtarlarina cevirir.

        Bilinmeyen kod SESSIZCE atlanmaz — kullanici sectigi ligin
        cekilmedigini gormeli (v1'de suzgec sessizdi, ayni hatayi
        tasimiyoruz).
        """
        from . import odds_api

        ters = {v: k for k, v in odds_api.SPORT_KEYS.items()}
        bilinmeyen = [lg for lg in ligler if lg not in ters]
        if bilinmeyen:
            raise HTTPException(
                status_code=422,
                detail="Oran sağlayıcısında karşılığı olmayan lig: "
                       + ", ".join(sorted(bilinmeyen)))
        return [ters[lg] for lg in ligler]

    @router.post("/api/veri/oran-cek")
    def oran_cek(govde: LiglerGovde, request: Request,
                 kimlik: Identity = Depends(panel_auth.current_identity),
                 c=Depends(_yaz_conn)):
        from . import odds_api

        _csrf(request)
        keys = _sport_keys(govde.ligler)
        n = _mutasyon(kimlik, "fetch_odds",
                      lambda: odds_api.fetch_odds(c, keys),
                      details={"sport_keys": sorted(keys),
                               "estimated_requests": len(keys)},
                      cooldown=300)
        c.commit()
        return {"lig_sayisi": len(keys), "istek": len(keys),
                "sonuc": int(n) if isinstance(n, int) else None}

    @router.post("/api/veri/tahmin-uret")
    def tahmin_uret(govde: LiglerGovde, request: Request,
                    kimlik: Identity = Depends(panel_auth.current_identity),
                    c=Depends(_yaz_conn)):
        _csrf(request)
        ligler = list(govde.ligler)
        _mutasyon(kimlik, "predict",
                  lambda: [predict.predict_league(c, lg) for lg in ligler],
                  details={"leagues": sorted(ligler)},
                  cooldown=30)
        c.commit()
        return {"lig_sayisi": len(ligler)}

    @router.post("/api/veri/sonuc-isle")
    def sonuc_isle(govde: LiglerGovde, request: Request,
                   kimlik: Identity = Depends(panel_auth.current_identity),
                   c=Depends(_yaz_conn)):
        from . import settle

        _csrf(request)
        keys = _sport_keys(govde.ligler)
        sonuc = _mutasyon(
            kimlik, "settle",
            lambda: (settle.fetch_scores(c, keys), settle.run_settlement(c)),
            details={"sport_keys": sorted(keys),
                     "estimated_requests": 2 * len(keys)},
            cooldown=300)
        c.commit()
        n, s = sonuc
        return {"mac": int(n), "ayak": int(s.get("legs", 0)),
                "kupon": int(s.get("coupons", 0)),
                "void": int(s.get("voided", 0)),
                "istek": 2 * len(keys)}

    @router.get("/api/ozet")
    def ozet(request: Request,
             kimlik: Identity = Depends(panel_auth.current_identity),
             c=Depends(_conn)):
        """Ozet sayfasi — v2'nin SON okuma sayfasi.

        ONBELLEKSIZ: acik kupon/kar-zarar kupon kaydiyla degisir ve bu sayfa
        "su an ne durumdayim" sorusuna cevap verir — bayat gosterilemez.
        Deger taramasi kendi TTL'li onbelleginden gelir (_deger_tara), yani
        pahali kisim zaten paylasilir.

        KUPON ONERISI KARTLARI bir tur BILEREK dislanmisti: korumalari
        (uretim imzasi + icerik-hash yer imi + any_started suzgeci + pencere
        butcesi) Kupon Oner'e bagliydi ve o sayfa v2'de yoktu. Faz 2c'den
        sonra sayfa v2'de ve korumalar SUNUCUDA; kartlar geri geldi ama
        SALT GOSTERGE — `pay_tl` disinda yeni sayi uretmezler ve kaydetme
        Kupon Oner'de kalir.

        void_played_audit log=False ILE cagirilir: varsayilan log=True
        status_log'a INSERT eder ve query_only altinda 500 verir. Ariza
        ARALIKLI olurdu (log_status'un oku-once muhafizi tohumlanmis testi
        yesil gecirir; hata YALNIZ ilk tespit aninda patlar) — 2026-08-11
        denetiminde birebir bu bulunmustu.
        """
        # model/panel/value/fmt/backtest modul duzeyinde zaten import edili.
        from . import bankroll, coupon, monitor, settle

        r = settle.report(c)
        hz = monitor.readiness(c)
        live = monitor.load_settled_predictions(c)
        m = (backtest.evaluate(live)
             if len(live) >= panel.KALIB_MIN_N else None)

        satirlar, tarandi, _sayaclar, basarisiz = _deger_tara(
            c, _blend_q(value.LIVE_BLEND))
        # Yalniz KAPIDAN GECENLER: Ozet'in sozu "gunun en degerli
        # secimleri" degil "oynanabilir" olanlardir (v1 ile ayni suzgec).
        if not satirlar.empty and "tradeable" in satirlar.columns:
            oynanabilir = satirlar[satirlar["tradeable"].astype(bool)]
        else:
            oynanabilir = satirlar

        # Maruziyet KPI'dan DUSULUR: o maca ikinci kupon HICBIR YOLDAN
        # acilamaz (coupon.save_coupon ExposureError), dolayisiyla sayan
        # taraf bunu yok sayarsa kart "yapilabilecek is"i fazla gosterir.
        expo = set(coupon.open_match_ids(c))
        acik = coupon.open_legs_by_match(c)
        n_expo = (int(oynanabilir["match_id"].isin(expo).sum())
                  if not oynanabilir.empty else 0)

        bugun_n, bugun_lig = panel.bugunun_maclari(c)
        settled = int(r["won"]) + int(r["lost"])

        fx = panel.upcoming_1x2_overview(c, model.model_name, limit=6)
        yaklasan = []
        for f in fx.itertuples():
            yaklasan.append({
                "match_id": int(f.match_id), "lig": _metin(f.league),
                # Kisa AD (kod degil): v1'in mac karti da `league_short`
                # kullanir ve iki panel ayni maci ayni adla anmali.
                "lig_ad": fmt.league_short(f.league),
                "ev_sahibi": _metin(f.home_team), "deplasman": _metin(f.away_team),
                "tarih": _damga(f.match_date),
                "p_ev": _f(f.p_home), "p_beraberlik": _f(f.p_draw),
                "p_dep": _f(f.p_away),
                "maruziyet": int(f.match_id) in expo,
                "acik_kuponlar": _acik_kuponlar(acik, int(f.match_id)),
            })

        # pay_tl: v1 Ozet'in KUPON FISLERI bunu gosteriyordu ve tabloda yok.
        # Ayni fonksiyon (bankroll.stake_tl) — ikinci bir hesap RISK-04
        # sinifidir.
        kasa_tl = bankroll.get_bankroll(c) or 0.0
        p_min, p_max = bankroll.platform_limits(c)

        secimler = []
        for p in oynanabilir.head(6).itertuples():
            secimler.append({
                "match_id": int(p.match_id), "lig": _metin(p.league),
                "lig_ad": fmt.league_short(p.league),
                "mac": _metin(p.match), "tarih": _damga(p.date),
                "market": _metin(p.market),
                "market_ad": fmt.market_label(p.market),
                "secim": _metin(p.outcome),
                "secim_ad": fmt.outcome_label(p.market, p.outcome),
                "oran": _f(p.price), "sirket": fmt.bookmaker_label(p.bookmaker),
                "p_model": _f(p.p_model), "p_piyasa": _f(p.p_market),
                "ev": _f(p.ev), "kelly8": _f(p.kelly8),
                "pay_tl": (_f(bankroll.stake_tl(p.kelly8, kasa_tl, p_min, p_max), 2)
                           if kasa_tl > 0 else None),
                "maruziyet": int(p.match_id) in expo,
                "acik_kuponlar": _acik_kuponlar(acik, int(p.match_id)),
            })

        kayip_void = settle.void_played_audit(c, log=False)

        return {
            "kpi": {
                "tahminli_mac": int(panel.upcoming_prediction_count(c)),
                "bugun_mac": int(bugun_n), "bugun_lig": int(bugun_lig),
                "yeni_firsat": int(len(oynanabilir)) - n_expo,
                "maruziyetli": n_expo,
                "acik_kupon": int(r["open"]),
                "kar_zarar": _f(r["profit"], 2), "roi": _f(r["roi"], 4),
                "sonuclanan": settled,
                "kasa": _f(bankroll.get_bankroll(c), 2),
            },
            "kapilar": _kapilar_blok(hz, m),
            "kalibrasyon": _kalibrasyon_blok(live),
            # `esikler` (kanit esikleri panosu) 2026-09-05'te
            # /api/veri-yonetimi'ne TASINDI (Hakan: kart Veri Yonetimi'nde;
            # yalniz yuzey degisti). Burada da tasinmaz ki okunmayan ikinci
            # bir yuzey dogup sessizce ayrismasin (test_esikler kilitler).
            "degerli_secimler": secimler,
            "yaklasan": yaklasan,
            "tarama": {
                "tarandi": _damga(tarandi),
                "basarisiz_ligler": basarisiz,
                "max_oran_yasi_h": value.MAX_ODDS_AGE_H,
                "blend": _f(value.LIVE_BLEND, 3),
            },
            # VERI TAZELIGI — sag ust durum cipinin KAYNAGI (§6: "Yesil chip
            # yalniz gercekten guncel/basarili durumlarda"). Bir donem cip
            # `basarisiz_ligler`den turetiliyordu; o "tarama patladi mi"
            # olcusudur ve oranlar gunlerce bayatken bile yesil yaniyordu.
            # OLCUM /api/veri-yonetimi ile AYNI cagridir (ucuncu bir tazelik
            # tanimi yazilmaz — v1'de Ozet ile Kuponlarim ayni sey icin
            # farkli sayi gosteren CLV vakasi bu siniftandi).
            "tazelik": _tazelik_blok(c),
            # Olcum KAYBI uyarisi: katlanamaz, gorunur kalir.
            "void_denetim": {"n": int(len(kayip_void))},
        }

    @router.get("/api/veri-yonetimi")
    def veri_yonetimi(request: Request,
                      kimlik: Identity = Depends(panel_auth.current_identity),
                      c=Depends(_conn)):
        """Veri durumu — SALT GOSTERGE (bu uc yazmaz).

        Dugmeler (oran cek / tahmin uret / sonuc isle) MUTASYONDUR ve AYRI
        POST uclarindadir (/api/veri/oran-cek, tahmin-uret, sonuc-isle — faz
        2b; operations.run_mutation + audit zinciri + joblock'tan gecerler).
        'mutasyonlar' alani her isin kunyesini (ad / yer / aciklama) tasir;
        SPA'nin "Veri yazan islemler" karti okur. [2026-09-05 duzeltmesi:
        eski docstring "dugmeler v1'de KALIR" diyordu — v1 2026-09-02'de
        kalkti, dugmeler faz 2b'den beri v2'de.] 'esikler' alani kanit
        esikleri panosudur (asagida).
        """
        # `value` ARTIK GEREKMIYOR: tazelik esigi _tazelik_blok icinde.
        from . import monitor
        oran_kaydi, tahmin_kaydi = panel.record_counts(c)
        bekleyen, oranli, tahminli = panel.upcoming_coverage(c)
        aktif = sorted(bekleyen)
        yaslar = panel.league_fetch_ages(c, aktif)

        kapsam = [{
            "lig": lg, "ad": fmt.league_label(lg), "bitmis": int(b),
            "planli": int(p), "ilk": _damga(ilk), "son": _damga(son),
            # UYARI: bu sayac MODEL ETIKETI FILTRESI UYGULAMAZ — "tahmini
            # olan mac" demektir, "guncel modelle uretilmis" DEMEZ.
            # (v1'deki serh bunu yanlis iddia ediyordu; v2 yanlisi
            # devralmiyor, etiket dogru sozu soyluyor.)
            "bekleyen": int(bekleyen.get(lg, 0)),
            "oranli": int(oranli.get(lg, 0)),
            "tahminli": int(tahminli.get(lg, 0)),
            "cekim_yasi_saat": _f(yaslar.get(lg), 1) if lg in yaslar else None,
        } for lg, b, p, ilk, son in panel.league_coverage(c)]

        return {
            "sayaclar": {
                "oran_kaydi": oran_kaydi, "tahmin_kaydi": tahmin_kaydi,
                "aktif_lig": panel.main_league_count(c),
                "bekleyen_sonuc": panel.overdue_scheduled_count(c),
            },
            "tazelik": _tazelik_blok(c, yaslar),
            "damgalar": {
                "son_oran_cekimi": _damga(panel.last_odds_fetch(c)),
                "son_tahmin": _damga(panel.last_prediction_at(c)),
                "son_sonuc": _damga(panel.last_settled_kickoff(c)),
                # P-09 (2026-09-03): rutinin SONUNA kadar kostugunun kaniti;
                # oran/tahmin damgalari taze olsa bile bu ilerlemeyebilir.
                "son_daily_tamam": _damga(monitor.daily_tamamlanma(c)["damga"]),
            },
            "kota": panel.quota_status(c),
            # v1'de OLMAYAN ek (bilincli): yedek tazeligi bir veri-yonetimi
            # gostergesidir ve monitor zaten olcuyor. Damga yoksa "kurulum
            # bekliyor" doner, uyari DEGIL.
            "yedek": monitor.backup_status(
                _veri_dizini(request) / "backup_state.json"),
            "kapsam": kapsam,
            # Is kunyeleri (ad / yer / aciklama) — SPA "Veri yazan islemler"
            # karti okur. 'yer' v1 doneminden kalma alan: 2026-09-02'den beri
            # hepsi v2 (eski yorum "v2 hicbirini yapamaz" diyordu; bayatti).
            "mutasyonlar": _mutasyonlar("fetch_odds", "predict", "settle",
                                        "coupon_save"),
            # KANIT ESIKLERI PANOSU (2026-09-03; 2026-09-05'te /api/ozet'ten
            # buraya tasindi, Hakan karari — yalniz yuzey degisti, esikler.py
            # ve sabitler dokunulmadi): monitor ile AYNI fonksiyon
            # (esikler.kanit_esikleri), iki yuzey ayni sayaci farkli
            # gosteremez. `hz` verilmez — bu uc readiness'i baska bir sey icin
            # hesaplamiyor, fonksiyon kendisi kosar (esikler.py docstring).
            # Defter dosyalari EFEKTIF DB dizininden okunur (_veri_dizini).
            "esikler": [_esik_satiri(s) for s in esikler.kanit_esikleri(
                c, veri_dizini=_veri_dizini(request))],
        }

    def _sonuc_mac(v, tahmin, ayak_n: int,
                   saglayici_celiskisi: bool = False) -> dict:
        """Birlesmis mac varligi -> JSON. ALAN KUNYESI de burada uretilir.

        Kunye ALAN BAZINDADIR, satir rozeti degil: tek bir "kaynak:
        canli+arsiv" rozeti iki BAGIMSIZ olcumun uyustugunu ima ederdi,
        oysa korner tek olcumdur (arsiv) ve skor iki kaynakta AYRI AYRI
        vardir. Uydurma kesinlik satilmaz.
        """
        skor_kaynagi = ("iki-kaynak" if v["canli_skor"] and v["arsiv_skor"]
                        and not v["skor_celiskili"]
                        else "celiski" if v["skor_celiskili"]
                        else "canli" if v["canli_skor"]
                        else "arsiv" if v["arsiv_skor"] else None)
        return {
            "id": v["canli_id"] or v["arsiv_id"],
            "canli_id": v["canli_id"], "arsiv_id": v["arsiv_id"],
            "lig": v["lig"], "lig_ad": fmt.league_label(v["lig"]),
            "tarih": _damga(v["tarih"]),
            "ev": _metin(v["ev"]), "dep": _metin(v["dep"]),
            "ev_gol": None if v["ev_gol"] is None else int(v["ev_gol"]),
            "dep_gol": None if v["dep_gol"] is None else int(v["dep_gol"]),
            "sonuc": _metin(v["sonuc"]),
            "skor_kaynak": skor_kaynagi,
            "skor_celiskili": bool(v["skor_celiskili"]),
            "canli_skor": list(v["canli_skor"]) if v["canli_skor"] else None,
            "arsiv_skor": list(v["arsiv_skor"]) if v["arsiv_skor"] else None,
            "iy_ev": None if v["iy_ev"] is None else int(v["iy_ev"]),
            "iy_dep": None if v["iy_dep"] is None else int(v["iy_dep"]),
            "korner_ev": None if v["korner_ev"] is None else int(v["korner_ev"]),
            "korner_dep": None if v["korner_dep"] is None else int(v["korner_dep"]),
            "xg_ev": _f(v["xg_ev"], 2), "xg_dep": _f(v["xg_dep"], 2),
            "xg_kaynak": _metin(v["xg_kaynak"]),
            # KART (2026-09-06): korner ile ayni sozlesme, yalniz arsiv ikizi
            # (panel._varlik). Puan araligi settle'dan; takim bazli aralik
            # karsi taraf sifirlanarak ayni fonksiyondan.
            "sari_ev": None if v["sari_ev"] is None else int(v["sari_ev"]),
            "sari_dep": None if v["sari_dep"] is None else int(v["sari_dep"]),
            "kirmizi_ev": None if v["kirmizi_ev"] is None else int(v["kirmizi_ev"]),
            "kirmizi_dep": None if v["kirmizi_dep"] is None else int(v["kirmizi_dep"]),
            "kart_puan": _kart_puan(v["lig"], v["sari_ev"], v["sari_dep"],
                                    v["kirmizi_ev"], v["kirmizi_dep"]),
            "kart_puan_ev": _kart_puan(v["lig"], v["sari_ev"], 0, v["kirmizi_ev"], 0),
            "kart_puan_dep": _kart_puan(v["lig"], 0, v["sari_dep"], 0, v["kirmizi_dep"]),
            "sezon": _metin(v["sezon"]),
            "durum": v["durum"], "void_gerekce": _metin(v["void_gerekce"]),
            "ikiz": v["ikiz"], "olasi_ikiz": bool(v["olasi_ikiz"]),
            # UCUNCU kaynak (api-football) FT'de BASKA skor bildirmisti.
            # Skor geriye donuk DEGISTIRILMEZ (Y-10) — isaretlenir.
            "saglayici_celiskisi": bool(saglayici_celiskisi),
            # AD gerekcesi (O-11 karantina gorunurlugu): "yeni/terfi eden
            # takim" ile "iki yakin aday — belirsiz" AYRI is akislaridir
            # (ilkinde alias EKLENMEZ, ikincisinde ALIASES'a girdi eklenir).
            # Tek cumleye indirilirse kullanici yanlis akisa yonlenir.
            "ad_gerekce": [_metin(g) for g in (v["ad_gerekce"] or (None, None))],
            "istatistik_var": (v["korner_ev"] is not None or v["iy_ev"] is not None
                               or v["sari_ev"] is not None),
            "tahmin": tahmin, "kupon_ayak": ayak_n,
        }

    def _sonuc_tahmin(t, v) -> dict | None:
        """1x2 tahmini + ISABET. Isabet SUNUCUDA, `sonuc` ile karsilastirilir."""
        if not t:
            return None
        en_yuksek = max(("H", "D", "A"), key=lambda k: t[k])
        return {"model": _metin(t["model"]),
                "H": _f(t["H"], 4), "D": _f(t["D"], 4), "A": _f(t["A"], 4),
                "mod": en_yuksek,
                # Sonuc yoksa isabet YOK — False DEGIL None (bekleyen mac
                # "model yanildi" diye okunmamali).
                #
                # CELISKIDE DE None: sayfa skorda BILEREK taraf tutmuyor
                # ("2-1 / 1-2" yazip "skor geriye donuk degistirilmez"
                # diyor), ama `sonuc` celiskide sessizce CANLI tarafi alir
                # (_varlik). Isabeti oradan turetmek, skorda reddedilen
                # secimi isabette yapmak olurdu — ustelik ✓/✕ modelin
                # isabet algisini besleyen tek gorsel kanit.
                "isabet": (None if not v["sonuc"] or v["skor_celiskili"]
                           else en_yuksek == v["sonuc"])}

    @router.get("/api/sonuclar")
    def sonuclar(sezon: str | None = Query(default=None, pattern=r"^\d{4}$"),
                 feeder: bool = False,
                 bas: str | None = Query(default=None, pattern=GUN_DESENI),
                 bit: str | None = Query(default=None, pattern=GUN_DESENI),
                 kimlik: Identity = Depends(panel_auth.current_identity),
                 c=Depends(_conn)):
        """Bir sezonun oynanmis maclari + istatistikleri (SALT OKUR).

        EVREN SEZONDUR, "tumu" DEGIL: defter sezona gore orgutlu ve tek
        sezon ~2.000 mac; acik uclu bir evren 25.000 satirlik bir yanit
        uretir ve kirpma notu evrenin tanimini yalanlar. Sezon secicisi
        adres anahtaridir.

        TARIH SUZGECI MAC tarihi eksenindedir (Kuponlarim KAYIT ekseni
        kullanir — etiket bunu SOYLER) ve BIRLESTIRMEDEN SONRA uygulanir:
        sorguya tasinsaydi ikizin bir ayagi pencerenin disinda kalip ayni
        mac hem birlesmis hem birlesmemis gorunebilirdi.
        """
        alt, ust = _pencere(bas, bit)
        # SESSIZ BOS LISTE YASAK. Desen (^\d{4}$) yalniz BICIMI dogrular;
        # '0000' ya da '2100' bicimce gecerlidir ve sessizce BOS liste +
        # uydurma bir pencere dondururdu — kullanici onu "bu sezonda mac
        # yok" diye okur. Bilinmeyen filtre VERIYI degil ISTEGI gecersiz
        # kilar (Kuponlarim'in `gecersiz-durum` emsali).
        secilebilir = panel.sonuc_sezonlari(c, feeder)
        if sezon is not None and sezon not in secilebilir:
            # Mesaj KULLANICIYA GORUNUR (SPA hata bandinda aynen basar),
            # o yuzden `_pencere`nin "Tarih aralığı geçersiz: …" emsali
            # gibi duzgun Turkce; kod-benzeri etiket degil.
            raise HTTPException(
                status_code=400,
                detail=f"Geçersiz sezon: {sezon}. Seçilebilir sezonlar: "
                       + ", ".join(f"{s[:2]}-{s[2:]}" for s in secilebilir))
        try:
            paket = _sonuc_paketi(c, sezon, feeder)
        except ValueError as e:                    # cozulemeyen sezon kodu
            raise HTTPException(status_code=400, detail=str(e)) from None

        # BASLAMAMIS MAC HER ISTEKTE ELENIR (value.drop_started emsali).
        # Bu suzgec ONBELLEGIN DISINDADIR: paket zamandan bagimsiz kurulur,
        # "kickoff gecti mi" sorusu HER cizimde yeniden sorulur. Aksi halde
        # saat gectikce buyumesi gereken liste onbellekte donar.
        simdi = _simdi().strftime("%Y-%m-%dT%H:%M:%SZ")
        maclar = [v for v in paket["maclar"]
                  if v["durum"] != "bekliyor" or (_utc_iso(v["tarih"]) or "") < simdi]
        if alt or ust:
            maclar = [v for v in maclar
                      if (not alt or _utc_iso(v["tarih"]) >= alt)
                      and (not ust or _utc_iso(v["tarih"]) < ust)]
        ayaklar = panel.coupon_leg_counts(
            c, [v["canli_id"] for v in maclar if v["canli_id"]])
        # UCUNCU CAPRAZ-KAYNAK: saglayicinin FT'de bildirdigi skor ile
        # bizim yazdigimiz ayrisiyorsa satir bunu SOYLER. Onbellege
        # ALINMAZ — `status_log` icin revizyon sayaci yok (coupon_legs ile
        # ayni gerekce) ve maliyeti tek sorgu.
        from . import settle as _settle
        saglayici_celiski = {r[0] for r in _settle.provider_score_conflicts(c)}
        satirlar = [_sonuc_mac(v,
                               _sonuc_tahmin(paket["tahminler"].get(v["canli_id"]), v),
                               int(ayaklar.get(v["canli_id"] or -1, 0)),
                               v["canli_id"] in saglayici_celiski)
                    for v in maclar]
        return {
            "sezon": paket["sezon"],
            "sezonlar": secilebilir,
            "pencere": paket["pencere"], "feeder": bool(feeder),
            "aralik": {"bas": bas, "bit": bit},
            "ligler": [{"kod": lg, "ad": fmt.league_label(lg)}
                       for lg in paket["ligler"]],
            # KIRPMA YOK: `maclar` pencerenin TAMAMIDIR. Istemci sayaclarini
            # bu listeden kendisi turetir (lig suzgeci ISTEMCIDE oldugu icin
            # sunucu zaten lig-suzgecli bir sayi uretemez). Bir donem burada
            # ayrica bir `sayaclar` blogu vardi; SPA onu hic okumuyordu ama
            # testle kilitliydi — kimsenin okumadigi ama testli sozlesme,
            # ileride yanlis baglanmaya davetiyedir (bu depoda "ayni kavram
            # iki yuzeyde iki sayi" sinifi tekrar ediyor). Kaldirildi;
            # yerine listenin TAM oldugu kilitlendi.
            "maclar": satirlar,
            "sezon_kolon_sapmasi": paket["sezon_kolon_sapmasi"],
        }

    @router.get("/api/sonuclar/{mac_id}")
    def sonuc_detay(mac_id: int,
                    kimlik: Identity = Depends(panel_auth.current_identity),
                    c=Depends(_conn)):
        """Tek macin detayi: tum market tahminleri + kupon ayaklari +
        oran hareketi + Y-10 defteri.

        `/api/mac/{id}`in `status='scheduled'` kapisi GEVSETILMEDI (O-03,
        Kupon Oner akisiyla paylasilan koruma) — oynanmis mac AYRI uctan
        okunur.
        """
        satir = c.execute(
            "SELECT league, match_date, source FROM matches WHERE id = ?",
            (mac_id,)).fetchone()
        if satir is None:
            raise HTTPException(status_code=404, detail="mac-bulunamadi")
        # LIG ELDE — kullanilmadan iki tam sezon paketi kurulmasin.
        # Defterde bu sayfanin evreni DISINDA cok satir var (yerel olcum:
        # D1/N1/D1B/P1/G1 toplam 6.214) ve boyle bir id ile gelen istek
        # HICBIR sonuc uretmeden iki paketin bedelini oduyordu; ustelik
        # dort yuvali LRU'nun ikisini bir cirpida dolduruyordu.
        # `feeder` de tahmin edilmez, LIGDEN TURETILIR.
        lig = str(satir[0])
        if lig not in panel.sonuc_ligleri(True):
            raise HTTPException(status_code=404, detail="mac-bulunamadi")
        feeder = lig not in panel.sonuc_ligleri(False)
        kod = zaman.sezon_kodu(
            datetime.strptime(str(satir[1])[:10], "%Y-%m-%d").date())
        paket = _sonuc_paketi(c, kod, feeder)
        v = next((x for x in paket["maclar"]
                  if mac_id in (x["canli_id"], x["arsiv_id"])), None)
        if v is None:
            raise HTTPException(status_code=404, detail="mac-bulunamadi")

        canli = v["canli_id"]
        ayak = panel.coupon_leg_counts(c, [canli] if canli else [])
        from . import settle as _settle
        temel = _sonuc_mac(v, _sonuc_tahmin(paket["tahminler"].get(canli), v),
                           int(ayak.get(canli or -1, 0)),
                           canli in {r[0] for r in
                                     _settle.provider_score_conflicts(c)})
        hareket = (panel.odds_movement(c, canli) if canli
                   else pd.DataFrame())
        # Yari bazli istatistik (2026-09-06): YALNIZ arsiv ikizinden, yalniz
        # DETAYDA — 380 mac x 3 donem x 34 sayi liste yukunu sisirirdi.
        donem = panel.donem_istatistikleri(c, v["arsiv_id"]) if v["arsiv_id"] else None
        return {
            **temel,
            "donem": None if donem is None else {
                "kaynak": _metin(donem["kaynak"]),
                "cekim": _damga(donem["cekim"]),
                "fixture_id": donem["fixture_id"],
                "bos": bool(donem["bos"]),
                "donemler": {
                    k: None if d is None else {
                        taraf: {g: (_f(val, 2) if isinstance(val, float) else val)
                                for g, val in d[taraf].items()}
                        for taraf in ("ev", "dep")}
                    for k, d in donem["donemler"].items()},
            },
            "tahminler": [
                {"market": _metin(m), "market_ad": fmt.market_label(m),
                 "secim": _metin(o), "secim_ad": fmt.outcome_label(m, o),
                 "olasilik": _f(p, 4), "model": _metin(mod),
                 "olusma": _damga(t), "fallback": bool(fb),
                 "harman_w": _f(w, 4)}
                for m, o, p, mod, t, fb, w in panel.match_predictions(c, canli)
            ] if canli else [],
            "kupon_ayaklari": [
                {"kupon_id": int(r[0]), "market": _metin(r[1]),
                 "market_ad": fmt.market_label(r[1]),
                 "secim_ad": fmt.outcome_label(r[1], r[2]),
                 "oran": _f(r[3], 2), "olasilik": _f(r[4], 4),
                 "sirket": fmt.bookmaker_label(r[5]), "sonuc": _metin(r[6])}
                for r in c.execute(
                    """SELECT coupon_id, market, outcome, price, prob,
                              bookmaker, result FROM coupon_legs
                       WHERE match_id = ? ORDER BY coupon_id""",
                    (canli,))] if canli else [],
            "oran_hareketi": [
                {"damga": _damga(r.fetched_at), "secim": _metin(r.outcome),
                 "oran": _f(r.oran, 2)}
                for r in hareket.itertuples()] if not hareket.empty else [],
            "defter": [
                {"etiket": _metin(r[0]), "kaynak": _metin(r[1]),
                 "gerekce": _metin(r[2]), "damga": _damga(r[3])}
                for r in panel.match_ledger(c, canli or mac_id)],
        }

    def _esikler(p_min: float) -> dict:
        """Kapi/politika sabitleri KODDAN — SPA'da sabitlenmez.

        v1 ikisini de ELLE yaziyordu (app.py: '%1.25 tavan' metni ve
        'kapsam >= 0.9' kosulu); ucuncu bir kopya iki yuzeyi sessizce
        ayristirirdi.
        """
        from . import bankroll, value

        return {"ilk_bahis": _f(bankroll.min_viable_bankroll(p_min), 2),
                "kelly_tavan": _f(value.KELLY_CAP, 6),
                "kapsam_cizgisi": _f(butce.FLOW_COVERAGE_LINE, 4)}

    @router.get("/api/deger")
    def deger(blend: float = Query(value.LIVE_BLEND, ge=0.0, le=1.0),
              kimlik: Identity = Depends(panel_auth.current_identity),
              c=Depends(_conn)):
        """Deger analizi: model olasiligi ile marji temizlenmis piyasa
        konsensusunun karsilastirmasi.

        SUNUCUYA GIDEN TEK EKSEN blend'dir. Lig/EV/market/oynanabilirlik
        suzgecleri ISTEMCIDE uygulanir: hepsi tam kumenin alt kumesidir
        (olculdu: min_ev=0 sonucu her ulasilabilir esigin ust kumesi) ve
        boylece onbellek anahtar uzayi 2^6 lig altkumesi yerine
        6 lig x 21 blend'e iner — isinmis onbellekte lig cipine basmak
        SIFIR istek eder.

        Query(ge/le) SART: ciplak float parametre '?blend=nan' icin 200 +
        SESSIZCE BOS LISTE verirdi (NaN p_est'e sizar, ev>=min_ev False
        olur) ve kullanici "bugun firsat yok" diye okurdu. Kuponlarim
        gecersiz durumda elle 400 firlatir; buradaki 422 bildirimsel
        dogrulamadan gelir — bilincli fark, testle kilitli.

        value.record_shadow BURADA CAGRILMAZ: golge defterine YAZAR ve
        query_only altinda deterministik OperationalError verir (olculdu).
        Tek cagirani cli.py'dir.
        """
        from . import bankroll, coupon as coupon_mod

        blend_q = _blend_q(blend)
        satirlar, tarandi, sayaclar, basarisiz = _deger_tara(c, blend_q)
        simdi = _simdi()
        yas_sn = (simdi - tarandi).total_seconds()

        kasa = float(bankroll.get_bankroll(c) or 0.0)
        p_min, p_max = bankroll.platform_limits(c)
        acik_maclar = coupon_mod.open_match_ids(c)
        acik_ayaklar = coupon_mod.open_legs_by_match(c)

        # Mac basina EN YUKSEK EV'li secim: rutin mac basina TEK secim alir,
        # yani ayni macin ikinci secimi kapidan gecse bile kupona girmez.
        en_iyi = {}
        if not satirlar.empty:
            for kayit in satirlar.to_dict("records"):
                mid = int(kayit["match_id"])
                if mid not in en_iyi or kayit["ev"] > en_iyi[mid]:
                    en_iyi[mid] = kayit["ev"]

        secimler = []
        # to_dict("records") ZORUNLU: .iloc[] erisimi np.int64/np.bool_ verir
        # ve ikisi de JSON'a serilesmez (olculdu) — records Python natifi doner.
        for r in satirlar.to_dict("records"):
            mid = int(r["match_id"])
            lig = _metin(r["league"])
            market = _metin(r["market"])
            secim = _metin(r["outcome"])
            gerekce = value.gate_reason(lig, market, r["price"], r["ev"])
            kelly8 = r["kelly8"]
            secimler.append({
                # secim kimligi satir INDISI DEGIL: sira filtre/sayfa
                # degisince kayar, indis yanlis satiri secerdi
                "anahtar": f"{mid}:{market}:{secim}",
                "mac_id": mid,
                "lig": lig, "lig_ad": fmt.league_label(lig),
                "mac": _metin(r["match"]),
                # 'date' Z'SIZ 16 karakterdir (value.py str(...)[:16]);
                # _damga onu Z'ye normalize eder, yoksa tarayici 3 saat kaydirir
                "kickoff": _damga(r["date"]),
                "market": market, "market_ad": fmt.market_label(market),
                "secim": secim,
                "secim_ad": fmt.outcome_label(market, secim),
                "secim_tam": fmt.pick_label(market, secim),
                "oran": _f(r["price"], 2),
                "sirket": _metin(r["bookmaker"]),
                "sirket_ad": fmt.bookmaker_label(r["bookmaker"]),
                "p_model": _f(r["p_model"], 4),
                "p_market": _f(r["p_market"], 4),
                "p_est": _f(r["p_est"], 4),
                "ev": _f(r["ev"], 5),
                "kelly8": _f(kelly8, 5),
                "taban_oran": _taban_oran(r["p_est"]),
                "oynanabilir": bool(r["tradeable"]),
                # gecen secimde "" DEGIL null: bosluk "eksik veri" demek
                # olurdu, oysa anlam "kapi kapali degil"
                "kapi_gerekce": gerekce or None,
                "oran_yasi_saat": _f(r["odds_age_h"], 1),
                "oran_yasi_simdi_saat": _f(r.get("oran_yasi_simdi"), 1),
                # UC ANLAM: null = kasa tanimsiz, 0 = min alti (oynanmaz),
                # >0 = tutar
                "pay_tl": (None if kasa <= 0 else
                           _f(bankroll.stake_tl(kelly8, kasa, p_min, p_max), 2)),
                # coupon.open_match_ids (DISTINCT acik ayak) — panel'in
                # exposed_match_ids'i DEGIL: o HAVING COUNT>1 ile yalniz
                # IHLALI sayar, buradaki soru "bu maca zaten girdim mi"
                "maruziyet": mid in acik_maclar,
                "acik_kuponlar": _acik_kuponlar(acik_ayaklar, int(mid)),
                "mac_en_iyisi": en_iyi.get(mid) == r["ev"],
            })

        yaslar = panel.league_fetch_ages(c, value.ACTIVE_LEAGUES)
        metin, cip = panel.freshness_status(
            yaslar, value.MAX_ODDS_AGE_H, "Piyasa Güncel")
        return {
            "blend": _f(blend_q, 4),
            # rutinin kullandigi agirlik: SPA "kesif modu" bandini sabit
            # yazmaz, buradan okur
            "rutin_blend": _f(value.LIVE_BLEND, 4),
            "tarandi": _utc_iso(tarandi), "yas_sn": _f(yas_sn, 1),
            "esikler": {
                "oran_saat": _f(value.MAX_ODDS_AGE_H, 1),
                "tahmin_saat": _f(value.MAX_PRED_AGE_H, 1),
                "ttl_sn": _f(DEGER_TTL_SN, 1),
                "max_ev": _f(value.MAX_EV, 4),
                "max_oran_1x2": _f(value.MAX_PRICE_1X2, 2),
                "max_oran_totals": _f(value.MAX_PRICE_TOTALS, 2),
                "kelly_tavan": _f(value.KELLY_CAP, 6),
                "min_sirket": int(value.MIN_BOOKMAKERS),
                "totals_ligleri": sorted(value.TOTALS_VALUE_LEAGUES),
                "korner_ligleri": sorted(value.CORNER_VALUE_LEAGUES),
            },
            # v1 paritesi: cip SECILI liglere degil ACTIVE_LEAGUES'e bakar
            "tazelik": {"metin": metin, "cip": cip,
                        "esik_saat": _f(value.MAX_ODDS_AGE_H, 1)},
            # tahmin ekseni cipte YOK — ayri damga (global, lig bazli degil)
            "son_tahmin": _damga(panel.last_prediction_at(c)),
            "kasa": _f(kasa, 2) if kasa > 0 else None,
            "platform": {"min": _f(p_min, 2), "max": _f(p_max, 2)},
            # TUM yaklasan ligler (sifir adayli lig cipi kaybolmasin)
            "ligler": [{"kod": lg, "ad": fmt.league_label(lg),
                        "izleme": lg in value.IZLEME_LEAGUES,
                        "n": int(sayaclar.get(lg, 0))}
                       for lg in sorted(sayaclar)],
            "basarisiz_ligler": basarisiz,
            "secimler": secimler,
            "mutasyonlar": _mutasyonlar("coupon_delete", "quote_add",
                                        "execution_log", "bankroll_set",
                                        "coupon_save"),
        }

    @router.get("/api/butce")
    def butce_defteri(kimlik: Identity = Depends(panel_auth.current_identity),
                      c=Depends(_conn)):
        """Ay defteri + acik maruziyet + ay sonu projeksiyonu.

        ONBELLEKSIZ ve BILEREK: acik risk kupon kaydiyla ayni dakikada
        degisir, bayat gosterilemez. Maliyet < 5 ms (salt SQL) — agir olan
        senaryo simulasyonu AYRI uctadir ve orada onbellek var.

        Akis dosyasi olmadan da CIZILIR: v1 burada st.stop() ile TUM sayfayi
        durduruyordu, oysa ay defteri (month_status) akistan tamamen
        bagimsiz salt-SQL'dir. Yalniz projeksiyon duser.
        """
        from . import bankroll

        kasa = float(bankroll.get_bankroll(c) or 0.0)
        p_min, p_max = bankroll.platform_limits(c)
        simdi = _simdi()

        ay = onceki = projeksiyon = None
        akis_hata = None
        if kasa > 0:
            # tz VERILMEZ: surec yereli (sunucuda Istanbul) — v1 paritesi.
            durum = butce.month_status(c, now=simdi, bank=kasa)
            sonuclanan = int(durum["won"]) + int(durum["lost"])
            ay = {
                "kod": durum["month"],
                "etiket": fmt.ay_label(durum["month"]),
                "pnl": _f(durum["pnl"], 2), "pnl_slip": _f(durum["pnl_slip"], 2),
                "staked": _f(durum["staked"], 2),
                "won": int(durum["won"]), "lost": int(durum["lost"]),
                "void": int(durum["void"]), "sonuclanan": sonuclanan,
                # olcum yoksa None: 0 "hic tutturamadi" demek olurdu
                "isabet": _f(durum["won"] / sonuclanan, 4) if sonuclanan else None,
                "skipped": int(durum["skipped"]),
                "skipped_settled": int(durum["skipped_settled"]),
                "skipped_pnl": _f(durum["skipped_pnl"], 2),
                "acik": {
                    # COHORT'SUZ (RISK-02): acik risk gecmis defter degil SU
                    # ANKI durumdur; onceki ayin acik kuponu da buradadir.
                    "risk": _f(durum["open_risk"], 2),
                    "n_tl": int(durum["open_n"]),
                    "n_tum": int(durum["open_n_all"]),
                    # kasa > 0 dalindayiz ama bolme yine de KORUMALI:
                    # ikisi de Python float, sifirda ZeroDivisionError'dir
                    # (inf DEGIL — olculdu), yani _f muhafizi GEC kalir.
                    "kasa_payi": (_f(durum["open_risk"] / kasa, 4)
                                  if kasa > 0 else None),
                },
                "remaining_frac": _f(durum["remaining_frac"], 4),
            }
            # onceki ay: ay basindan bir gun geri. Capa AWARE kalmali —
            # naive datetime astimezone tarafindan sessizce yerel sayilir.
            yil, ay_no = durum["month"].split("-")
            capa = (pd.Timestamp(f"{yil}-{ay_no}-01", tz="UTC")
                    - pd.Timedelta(days=1)).to_pydatetime()
            onc = butce.month_status(c, now=capa, bank=kasa)
            onc_n = int(onc["won"]) + int(onc["lost"])
            # YALNIZ iki alan: onc sozlugunun acik alanlari COHORT'SUZDUR
            # (su anin durumu), "onceki ayin acigi" diye gosterilemez.
            onceki = {"pnl": _f(onc["pnl"], 2) if onc_n else None,
                      "sonuclanan": onc_n}
            try:
                _, stream = _akis()
                kapanis = butce.simulate_month_close(
                    stream, kasa, durum, n_sims=BUTCE_SIMS,
                    min_stake=p_min, max_stake=p_max)
                projeksiyon = {
                    "p_zarar": _f(kapanis["p_zarar"], 4),
                    "p5": _f(kapanis["p5"], 2),
                    "medyan": _f(kapanis["medyan"], 2),
                    "p95": _f(kapanis["p95"], 2),
                    "n_kalan": int(kapanis["n_kalan"]),
                    # kalan cekilis yoksa dagilim tek noktadir; SPA bandi
                    # gizler ("ay kapandi", olasilik degil kesinlesen defter)
                    "ay_kapandi": int(kapanis["n_kalan"]) == 0,
                }
            except AkisYok as e:
                akis_hata = {"kod": e.kod, "mesaj": e.mesaj}

        return {
            "kasa": _f(kasa, 2),
            "platform": {"min": _f(p_min, 2), "max": _f(p_max, 2)},
            "esikler": _esikler(p_min),
            # kasa tanimsizsa TUM BLOK null (Kuponlarim'daki tl emsali):
            # "0 TL kar" diye bir sey yok, OLCUM YOK demek.
            "ay": ay, "onceki": onceki, "projeksiyon": projeksiyon,
            "akis_hata": akis_hata,
            "mutasyonlar": _mutasyonlar("bankroll_set", "coupon_save"),
        }

    @router.get("/api/butce/senaryo")
    def butce_senaryo(kimlik: Identity = Depends(panel_auth.current_identity),
                      c=Depends(_conn)):
        """Kasa merdiveni senaryolari + ay sonu dagilimlari (Monte Carlo).

        AGIR UC (olculdu: 0,2 sn CPU, ~90 MB tepe bellek) — bu yuzden
        defterden AYRI: ay defteri her istekte taze okunur, bu uc
        onbellekten doner. Rota `def` (async DEGIL): saf CPU isi olay
        dongusunde kosarsa /api/saglik dahil her uc bloke olurdu.

        SENARYO SECIMI SUNUCUYA GITMEZ: tum merdiven tek yanitta doner,
        SPA aralarinda gecer. Boylece UI-02'nin "eski histogram / yeni
        satir" karesi YAPISAL olarak imkansizdir.
        """
        from . import bankroll, settle

        kasa = float(bankroll.get_bankroll(c) or 0.0)
        p_min, p_max = bankroll.platform_limits(c)
        ortak = {
            "sim_n": int(BUTCE_SIMS), "kasa": _f(kasa, 2),
            "esikler": _esikler(p_min),
            "ufuk_ay": int(butce.HORIZON_MONTHS),
            "slip": _f(settle.SLIP_RATE, 4),
        }
        try:
            hesap = _butce_hesap(kasa, p_min, p_max, BUTCE_SIMS)
        except AkisYok as e:
            return ortak | {"akis": None, "senaryolar": [],
                            "hata": {"kod": e.kod, "mesaj": e.mesaj}}

        tablo, sims_by_bank, blok = hesap["tablo"], hesap["sims"], hesap["blok"]
        blok_map = {float(r["kasa"]): r for _, r in blok.iterrows()}
        satirlar = []
        for _, r in tablo.iterrows():
            b = float(r["kasa"])
            metin, cip = butce.flow_status(
                b, r["kapsam"], bankroll.min_viable_bankroll(p_min))
            # TEK ANAHTAR SOZLESMESI (Codex UI-02): satir ve orneklem AYNI
            # cagridan gelir; biri yoksa IKISI de None doner ve yarim
            # gorunum (bir kasanin cizgileri + baska kasanin histogrami)
            # cizilemez. dagilim'in SATIRIN ALANI olmasi da yapisaldir.
            row, sims = butce.scenario_slice(tablo, sims_by_bank, b)
            bl = blok_map.get(b, {})
            satirlar.append({
                "kasa": _f(b, 2),
                # kapsam/ayak_ay ASLA NaN olmaz (0.0 olabilir) — null yapma
                "kapsam": _f(r["kapsam"], 4), "ayak_ay": _f(r["ayak_ay"], 2),
                "mevcut": b == kasa,
                "durum": {"metin": metin, "cip": cip},
                "ort_bahis": _f(r.get("ort_bahis"), 2),
                "p_zarar": _f(r.get("p_zarar"), 4),
                "p5": _f(r.get("p5"), 2), "medyan": _f(r.get("medyan"), 2),
                "p95": _f(r.get("p95"), 2),
                "dagilim": None if sims is None else _histogram(sims),
                # BLOK cekilis AYRI IC NESNE: ayni adli alanlar (p_zarar,
                # p5...) FARKLI simulasyondan gelir ve olculen fark gercektir
                # (6.000 TL: 0,4458 vs 0,4361) — tek duzeye karistirilamaz.
                "blok": {
                    "p_zarar": _f(bl.get("p_zarar"), 4),
                    "p5": _f(bl.get("p5"), 2), "medyan": _f(bl.get("medyan"), 2),
                    "p95": _f(bl.get("p95"), 2),
                    "mdd_medyan": _f(bl.get("mdd_medyan"), 2),
                    "sualti_medyan_ay": _f(bl.get("sualti_medyan_ay"), 2),
                    "sualti_p95_ay": _f(bl.get("sualti_p95_ay"), 2),
                },
            })
        return ortak | {"akis": hesap["kunye"], "senaryolar": satirlar,
                        "hata": None}

    @router.get("/api/kuponlarim")
    def kuponlarim(durum: str | None = None,
                   bas: str | None = Query(default=None, pattern=GUN_DESENI),
                   bit: str | None = Query(default=None, pattern=GUN_DESENI),
                   kimlik: Identity = Depends(panel_auth.current_identity),
                   c=Depends(_conn)):
        """Kupon defteri: sayaclar + birim/TL performansi + seri + kartlar.

        v1'in `st.divider()` USTUNDEKI yarisi (app.py). Kanit tarafi
        (kapilar, kalibrasyon, makas, islem gunlugu) AYRI uctadir: o taraf
        agir (clv_report ayak basina korele altsorgular) ve None/sonsuz
        ureten alanlarin hemen hepsi orada — tek uca konsaydi kanit
        tarafindaki tek bir arizali deger DEFTERI de ekrandan silerdi.

        Yazan islemlerin nerede yapildigini 'mutasyonlar' alani soyler
        (panel_api.MUTASYON_KUNYE tek kaynaktir; elle yazilan cumleler
        bayatlayip yanlis yer soyluyordu).

        TARIH SUZGECI (`bas`/`bit`, yerel gun) KAYIT tarihi eksenindedir —
        kartin kendi damgasi da ("Kayit …") ve K/Z grafiginin zaman ekseni
        de odur. Mac tarihi ekseninde ikinci bir suzgec BILEREK YOK: ayni
        sayfada iki farkli "tarih" anlami, bu projenin defalarca kapattigi
        "tek ada iki olcum" sinifidir.

        Suzgec SAYACLARI (ust KPI seridi) ve KANIT tarafini ETKILEMEZ:
        onlar defterin tamamini ozetler; daraltilan sey listedir.
        """
        from . import bankroll, settle

        # Sessiz bos liste YASAK: bilinmeyen filtre veriyi degil ISTEGI
        # gecersiz kilar, kullanici "kupon yok" saniyordu.
        if durum is not None and durum not in KUPON_DURUMLARI:
            raise HTTPException(status_code=400, detail="gecersiz-durum")
        alt, ust = _pencere(bas, bit)

        r = settle.report(c)
        tl = r["tl"]
        kasa = float(tl["bankroll"] or 0.0)
        p_min, p_max = bankroll.platform_limits(c)
        sonuclanan = int(r["won"]) + int(r["lost"])

        hist = panel.settled_profit_series(c)
        # BOS DEFTER: settled_profit_series bos cerceveyi ERKEN dondurur ve
        # kar/kumulatif/tarih kolonlarini HIC acmaz — kolona dokunmak
        # KeyError'dir ve sezonun ilk gunlerinde tam da bu dal kosar.
        seri = ([] if hist.empty else
                [{"t": _utc_iso(t), "k": _f(k, 4)}
                 for t, k in zip(hist["tarih"], hist["kumulatif"])])

        toplam = panel.coupon_count(c, durum, alt, ust)
        df = panel.coupon_list(c, durum, panel.KUPON_LIMIT, alt, ust)
        kuponlar = []
        if not df.empty:
            legs = panel.coupon_legs_for(c, list(df["id"]))
            # Maruziyet ve platform fiyatlamasi TUM defterden olculur:
            # ekrandaki kirpma bir kuponun maruziyetli olup olmadigini
            # DEGISTIREMEZ (tanim ayni anda acik olan tum kuponlar).
            maruz = panel.exposed_match_ids(c)
            nesine_totals, mbs_engelli = panel.platform_quote_totals(c)

            ayaklar: dict[int, list] = {}
            for leg in legs.itertuples():
                ayaklar.setdefault(int(leg.coupon_id), []).append({
                    "ev": _metin(leg.home_team), "dep": _metin(leg.away_team),
                    "lig": _metin(leg.league),
                    "lig_ad": fmt.league_label(leg.league),
                    "market_ad": fmt.market_label(leg.market),
                    "secim": fmt.outcome_label(leg.market, leg.outcome),
                    # HAM damga: coupon_legs -> matches.match_date karisik
                    # bicimlidir (tarih-only ingest + tam ISO fikstur)
                    "tarih": _damga(leg.match_date),
                    "oran": _f(leg.price, 2),
                    # NULL result = ayak henuz sonuclanmadi; NaN olarak
                    # gelir ve dogrudan yazilirsa ucun TAMAMI 500 olur
                    "sonuc": _metin(leg.result),
                    # H2: skoru ikinci kaynakca CELISILEN mac. Sonuc
                    # degistirilmez, ayak rozetle isaretlenir.
                    "celiskili": bool(getattr(leg, "celiskili", 0)),
                })

            for row in df.itertuples():
                cid = int(row.id)
                kupon_ayaklari = ayaklar.get(cid, [])
                taban = _taban_oran(row.win_prob)
                n_total = nesine_totals.get(cid)
                nesine = None
                if n_total:
                    # Pay NESINE oraniyla YENIDEN hesaplanir (7. hakem turu):
                    # dusuk oranda fisin muhurlu payini basmak asiri bahistir.
                    # Hesap SUNUCUDA kalir — SPA Kelly hesaplamaz.
                    n_pay = None
                    if kasa > 0:
                        k8 = bankroll.combo_share(row.win_prob, n_total)
                        n_pay = bankroll.stake_tl(k8, kasa, p_min, p_max)
                    nesine = {
                        "oran": _f(n_total, 2),
                        "pay_tl": _f(n_pay, 2),
                        "taban_alti": bool(taban is not None
                                           and n_total < taban),
                    }
                stake = getattr(row, "stake_tl", None)
                kuponlar.append({
                    "id": cid,
                    "kind": _metin(row.kind),
                    "durum": _metin(row.status),
                    "kayit": _damga(row.created_at),
                    "elle": row.source != "auto",
                    "toplam_oran": _f(row.total_price, 2),
                    "taban": taban,
                    "tutma": _f(row.win_prob, 4),
                    "pay_tl": _f(stake, 2),
                    # UC AYRI ANLAM: None = kayitta kasa tanimsizdi,
                    # 0 = pay platform minimumunun altinda (oynanmazdi),
                    # >0 = tutar. SPA'da `!pay_tl` yazmak ilk ikisini
                    # birlestirirdi.
                    "pay_min_alti": bool(stake is not None
                                         and not pd.isna(stake)
                                         and float(stake) == 0.0),
                    "maruziyet": bool(
                        row.status == "open"
                        and any(int(a) in maruz for a in
                                legs[legs["coupon_id"] == cid]["match_id"])),
                    # H2: kuponun HERHANGI bir ayagi celiskili skordan
                    # sonuclandiysa kart da isaretlenir — ayak rozetini
                    # gormek icin karti acmak gerekmesin.
                    "celiskili": any(a["celiskili"] for a in kupon_ayaklari),
                    "mbs_engel": cid in mbs_engelli,
                    "nesine": nesine,
                    "ayaklar": kupon_ayaklari,
                })

        return {
            "durum": durum,
            # Uygulanan pencere AYNEN geri doner: SPA ekranda ne
            # gosterdigini sunucunun kabulunden okur (istemcinin niyeti
            # ile sunucunun uyguladigi sessizce ayrisamaz).
            "aralik": {"bas": bas, "bit": bit},
            "sayaclar": {"acik": int(r["open"]), "kazandi": int(r["won"]),
                         "kaybetti": int(r["lost"]), "iptal": int(r["void"]),
                         "sonuclanan": sonuclanan},
            "birim": {
                "kar": _f(r["profit"], 3), "roi": _f(r["roi"], 4),
                # sonuclanan yoksa isabet TANIMSIZDIR — 0 degil None
                # (0 "hic tutturamadi" demek olurdu)
                "isabet": _f(r["won"] / sonuclanan, 4) if sonuclanan else None,
            },
            # Kasa tanimsizsa TUM BLOK None: "0 ₺ kar" diye bir sey yok,
            # olcum yok demek. SPA blogu hic cizmez.
            "tl": None if kasa <= 0 else {
                "kasa": _f(kasa, 2),
                "n": int(tl["won"]) + int(tl["lost"]),
                "kar": _f(tl["profit"], 2), "roi": _f(tl["roi"], 4),
                "acik_risk": _f(tl["open_risk"], 2),
                "skipped": int(tl["skipped"]),
            },
            "platform": {"min": _f(p_min, 2), "max": _f(p_max, 2)},
            "seri": seri,
            "kirpma": {"gosterilen": len(kuponlar), "toplam": int(toplam),
                       "limit": panel.KUPON_LIMIT},
            "kuponlar": kuponlar,
            # coupon_save DA listelenir: sayfa kupon defteridir ve
            # "kaydetmek nerede" sorusunun cevabi burada gorunmeli.
            "mutasyonlar": _mutasyonlar("coupon_delete", "quote_add",
                                        "execution_log", "bankroll_set",
                                        "coupon_save"),
        }

    @router.get("/api/kuponlarim/dogrulama")
    def kupon_dogrulama(kimlik: Identity = Depends(panel_auth.current_identity),
                        c=Depends(_conn)):
        """Kanit tarafi: canliya gecis kapilari + kalibrasyon + makas + islem.

        monitor.clv_report BURADA OKUNMAZ (2026-08-11 karari): kaynak
        filtresi yoktur ve elle kuponlari da sayar; readiness'in auto
        filtreli log CLV'siyle ayni etiket altinda gosterilmesi iki farkli
        olcumu tek ada bagliyordu. TEK olcum: readiness.

        settle.void_played_audit da CAGIRILMAZ — varsayilan log=True ile
        status_log'a YAZAR ve query_only altinda ARALIKLI 500 verirdi
        (tohumlanmis test bunu gormez, hata yalniz ilk tespit aninda patlar).
        """
        from . import makas, monitor

        live = monitor.load_settled_predictions(c)
        hz = monitor.readiness(c)
        # NOT: readiness ICERIDE load_settled_predictions'i tekrar cagirir
        # (monitor.py). Cift is bilincli kabul: monitor DONDURULMUS kapi
        # modulu, imza degisikligi ayri karar.
        m = (backtest.evaluate(live)
             if len(live) >= panel.KALIB_MIN_N else None)

        mr = makas.report(c)
        ex = makas.execution_report(c)
        fiyatlanmamis = len(makas.unquoted_near_legs(c))

        return {
            "kapilar": _kapilar_blok(hz, m),
            "kalibrasyon": _kalibrasyon_blok(live),
            "makas": {
                "n": int(mr["n"]),
                "ort_makas": _f(mr["ort_makas"], 5),
                "medyan_makas": _f(mr["medyan_makas"], 5),
                "taban_alti": _f(mr["taban_alti"], 4),
                "tekli_mbs_engel": _f(mr["tekli_mbs_engel"], 4),
                "tekli_mbs_n": int(mr["tekli_mbs_n"]),
                "tekli_huni": _f(mr["tekli_huni"], 4),
                "tekli_n": int(mr["tekli_n"]),
                "by_band": [{"ad": k, "n": int(g["n"]),
                             "ort_makas": _f(g["ort_makas"], 5),
                             "taban_alti": _f(g["taban_alti"], 4)}
                            for k, g in mr["by_band"].items()],
                "by_market": [{"ad": k, "market_ad": fmt.market_label(k),
                               "n": int(g["n"]),
                               "ort_makas": _f(g["ort_makas"], 5),
                               "taban_alti": _f(g["taban_alti"], 4)}
                              for k, g in mr["by_market"].items()],
                # platform_quotes.source — kuponu KIMIN actigi DEGIL, platform
                # oraninin nasil olculdugu (nesine cekimi / elle giris)
                "by_kaynak": [{"ad": k, "n": int(g["n"]),
                               "ort_makas": _f(g["ort_makas"], 5)}
                              for k, g in mr["by_source"].items()],
                "mbs_dagilimi": [{"mbs": int(k), "n": int(v)}
                                 for k, v in mr["mbs_dagilimi"].items()],
                # Liste tavana dayandiysa SOYLENIR; v1 40. satirdan sonrasini
                # hic anmiyordu.
                # LISTE de gonderilir (gecis 2a): v2'deki elle giris formu
                # secenekleri bundan kurar. v1'de form yalniz bu liste
                # DOLUYKEN gorunur ("yangin merdiveni" ilkesi — normal
                # isleyiste sabah rutini fiyatliyor ve liste bos) ve v2 de
                # ayni kurali uygular.
                "fiyatlanmamis": {
                    "sayi": fiyatlanmamis,
                    "tavan": makas.NEAR_LEG_LIMIT,
                    "doygun": fiyatlanmamis >= makas.NEAR_LEG_LIMIT,
                    "ayaklar": [
                        {"ayak_id": int(a[0]), "kupon_id": int(a[1]),
                         "mac": f"{_metin(a[2])} - {_metin(a[3])}",
                         "market_ad": fmt.market_label(a[4]),
                         "secim_ad": fmt.outcome_label(a[4], a[5]),
                         "fis_orani": _f(a[6])}
                        for a in makas.unquoted_near_legs(c)]},
                # Islem gunlugunun kupon secenekleri (acik kuponlar).
                "acik_kuponlar": [
                    {"kupon_id": int(k[0]), "fis_orani": _f(k[1]),
                     "taban_oran": _taban_oran(k[2])}
                    for k in panel.open_coupons_brief(c)],
            },
            "islem": {"n": int(ex["n"]), "gercek_n": int(ex["gercek_n"]),
                      "iptal_orani": _f(ex["iptal_orani"], 4),
                      "ort_kayma": _f(ex["ort_kayma"], 5),
                      "iptal_ort_kayma": _f(ex["iptal_ort_kayma"], 5)},
        }

    @router.get("/api/guc-ligler")
    def guc_ligler(kimlik: Identity = Depends(panel_auth.current_identity),
                   c=Depends(_conn)):
        """Guc haritasi lig secici: yeterli sonuclanmis maci olan UST ligler
        (feeder'lar listelenmez — harita evreni ust lig kadrosudur)."""
        return [{"kod": lg, "ad": fmt.league_label(lg)}
                for lg in panel.rated_leagues(c)]

    @router.get("/api/guc/{lig}")
    def guc(lig: str,
            kimlik: Identity = Depends(panel_auth.current_identity),
            c=Depends(_conn)):
        """Takim guc haritasi: ratingler + xG profili + form, TEK istekte.

        MALIYET SERHI: bu uc model FIT'i ister (0,5-2,1 sn) ve onbellek
        Tahminler tablosuyla PAYLASILMAZ — /api/tahminler model kurmaz,
        onbellegi yalniz mac detayi (/api/mac) isitir. Yani o ligde detay
        acilmadiysa ilk cagri tam fit bedelini oder.
        """
        if lig not in panel.rated_leagues(c):
            raise HTTPException(status_code=404, detail="lig-bulunamadi")
        m = cached_model(c, lig)
        # Kadro SEZON SINIRINDA fiksturden gelir (bkz. panel.current_squad):
        # yeni sezonun sonucu yokken gecen sezonun ligini cizmek "su an kim
        # guclu" sorusuna yanlis cevap veriyordu. `sezon` xG/form
        # sorgulari icin AYNEN latest_season kalir — o tablolar sonuclanmis
        # maca dayali ve fikstur takiminda bos donmeleri DOGRU davranistir.
        # `m.teams` MODELIN evreni: fikstur adlari oraya cevrilir, yoksa
        # saglayici yazimi (Manchester City / Man City) haritayi kirpardi.
        kadro, sezon, kadro_kaynak = panel.current_squad(c, lig, m.teams)
        satirlar = panel.strength_table(m, kadro)
        if not satirlar:
            raise HTTPException(status_code=404, detail="kadro-bulunamadi")

        alta = panel.label_offsets(satirlar)
        kisa = teams_mod.short_labels([r["takim"] for r in satirlar])
        xg = panel.season_xg_table(c, lig, sezon)
        form = panel.league_recent_results(c, lig)
        gol_ort, n_egitim = panel.league_goal_stats(c, lig)
        lig_xg = panel.league_xg_mean(c, lig, sezon)

        takimlar = []
        for r in satirlar:
            t_xg, t_xga, t_n = xg.get(r["takim"], (None, None, 0))
            takimlar.append({
                "takim": r["takim"],
                "kisa": kisa.get(r["takim"], r["takim"]),
                "hucum": _f(r["hucum"], 4),
                "savunma": _f(r["savunma"], 4),
                "sira": r["sira"],
                "etiket_altta": bool(alta.get(r["takim"])),
                # xG'si olmayan lig/sezonda alanlar None kalir — 0 ile
                # DOLDURULMAZ (DESIGN.md §9.4); SPA profili iki barla cizer.
                "xg": _f(t_xg, 3), "xga": _f(t_xga, 3), "xg_mac": t_n,
                "form": form.get(r["takim"], []),
            })
        return {
            "lig": lig, "ad": fmt.league_label(lig), "sezon": sezon,
            # Kadronun NEREDEN geldigi: 'sonuc' -> "<sezon> sezonu",
            # 'fikstur' -> yeni sezon henuz baslamamis, kadro yaklasan
            # maclardan. Sayinin yaninda KAYNAGI yazmak sart — 18 takim
            # iki halde de yazilir ama ayni seyi soylemezler.
            "kadro_kaynak": kadro_kaynak,
            "takimlar": takimlar,
            "lig_xg_ort": _f(lig_xg, 3),
            # §8.7 Yapi 1: "Baslik + model tarihi". Ratingler EGITIM
            # verisinden gelir, o yuzden damga son SONUCLANMIS mac tarihidir
            # (son oran cekimi DEGIL — harita fiyatla degil sonucla oynar).
            "model": model.model_name(lig),
            "model_damga": _damga(panel.last_result_date(c, lig)),
            "ozet": {"takim_sayisi": len(takimlar),
                     "gol_ort": _f(gol_ort, 2),
                     "ev_avantaji": _f(m.home_adv, 3),
                     "egitim_maci": int(n_egitim)},
        }

    @router.get("/api/radar")
    def radar(request: Request,
              kimlik: Identity = Depends(panel_auth.current_identity),
              c=Depends(_conn)):
        """IY/MS radari (2026-08-28): maclar-arasi longshot filtre VERISI.

        MODEL OLASILIGI + `gecmis` (oran_egri tarihsel frekanslari,
        2026-08-30) doner; ht_ft olasiligi ilk c1e predict'inden itibaren
        oran-egrisi KARISIMLIDIR (salt model degil). EV/deger iddiasi
        tasimaz ve tasiyamaz: ht_ft/ht_score icin fiyat akisi yok,
        `_tradeable` False, kupon akisina yapisal olarak kapali. `nesine` alani daily'nin yazdigi
        ICRA FIYATI BILGISIDIR (gunluk anlik goruntu, deger hesabi yok);
        `karne` sonuclanan maclarda sinif bazli tahmin-vs-gerceklesme.
        Siralama/sinif secimi istemcide (Deger Analizi'nin lig cipi
        emsali). ONBELLEKSIZ: sorgu hafif, kickoff suzgeci zamana bagli;
        CSV yalniz mtime degisince yeniden okunur.
        """
        nes_damga, nes = _iyms_nesine_oku(_veri_dizini(request))
        maclar = [{
            "id": m["match_id"], "lig": m["lig"],
            "ad": fmt.league_label(m["lig"]),
            "tarih": _damga(m["kickoff"]),
            "ev": m["ev"], "dep": m["dep"],
            "iyms": {k: _f(v, 4) for k, v in m["iyms"].items()},
            "iy_skor": {k: _f(v, 4) for k, v in m["iy_skor"].items()},
            "nesine": nes.get(m["match_id"], {}),
            # benzer oran profili gecmisi (oran_egri; orani olmayan macta
            # null — SPA "—" cizer, uydurma frekans yok)
            "gecmis": ({k: _f(v, 4) for k, v in m["gecmis"].items()}
                       if m.get("gecmis") else None),
        } for m in panel.htft_radar(c)]
        karne = panel.htft_karne(c)
        return {
            "maclar": maclar,
            "nesine_damga": _utc_iso(nes_damga) if nes_damga else None,
            "karne": {
                "n": int(karne["n"]),
                "siniflar": {s: {"gercek": int(v["gercek"]),
                                 "pay": _f(v["pay"], 4),
                                 "tahmin_ort": _f(v["tahmin_ort"], 4)}
                             for s, v in karne["siniflar"].items()},
            },
        }

    @router.get("/api/tahminler/{lig}")
    def tahminler(lig: str,
                  kimlik: Identity = Depends(panel_auth.current_identity),
                  c=Depends(_conn)):
        etiket = model.model_name(lig)
        df = panel.upcoming_fixture_predictions(c, lig, etiket)
        pivot = panel.fixture_prob_wide(df)
        kolonlar = [k for k in panel.PROB_COLUMNS if k in pivot.columns]
        # MARKET BAZLI uyari (2026-09-06, Hakan): `fallback_kolonlar` isaretli
        # tablo kolonlari; `fallback` ondan TURER — gorunmeyen marketin
        # (cards/ht_ft) bayragi mac seviyesine yayilmaz (eski MAX(fallback)
        # davranisi D1'de korner satirini macin tamamina yayiyordu).
        fb_kol = panel.fixture_fallback_columns(df)
        maclar = [{
            "id": int(r["id"]),
            "tarih": r["Tarih"],
            "ev": r["home_team"],
            "dep": r["away_team"],
            "fallback": bool(fb_kol.get(int(r["id"]))),
            "fallback_kolonlar": fb_kol.get(int(r["id"]), []),
            "p": {k: _f(r.get(k), 4) for k in kolonlar},
        } for r in pivot.to_dict("records")]
        return {"lig": lig, "ad": fmt.league_label(lig), "model": etiket,
                "kolonlar": kolonlar, "maclar": maclar,
                # §6 durum cipinin KAYNAGI. Cip bir donem `ligler.length`ten
                # turetiliyordu — o "herhangi bir ligde gelecek fikstur var
                # mi"dir, TAZELIK degil: fiksturu olup orani gunlerce bayat
                # kalan ligde bile yesil yaniyordu. Ozet'te ayni hata
                # 2026-08-13'te kapatildi; olcum AYNI cagridir.
                "tazelik": _tazelik_blok(c)}

    @router.get("/api/benzer")
    def benzer_ara(h: float = Query(ge=1.01, le=1000.0),
                   x: float = Query(ge=1.01, le=1000.0),
                   a: float = Query(ge=1.01, le=1000.0),
                   kaynak: str = Query(default="genel",
                                       pattern="^(genel|b365)$"),
                   limit: int = Query(default=benzer_oran.ORNEK_N,
                                      ge=1, le=BENZER_ORNEK_TAVAN),
                   ligset: str | None = Query(default=None,
                                              pattern="^(aktif|t1)$"),
                   tur: str = Query(default="erken",
                                    pattern="^(erken|kapanis|ilk|acilis)$"),
                   hareket: str | None = Query(default=None,
                                               pattern="^(ev|dep)$"),
                   kimlik: Identity = Depends(panel_auth.current_identity),
                   c=Depends(_conn)):
        """Elle oran araması (2026-08-30, Hakan isteği): girilen 1X2
        üçlüsünün profiline en yakın geçmiş maçlar — maç-detayındaki
        `benzer` bloğunun serbest-giriş hâli. PANEL BİLGİSİ, değer
        iddiası yok (benzer_oran docstring'i). İki mod da DB'ye salt-okur
        dokunur (b365: havuzun kendisi; genel: 2026-09-04'ten beri arşiv
        kesitinden sonraki canlı defter uzantısı); Query(ge/le/pattern) NaN/uç değeri 422
        yapar — `?blend=nan` dersinin aynısı.

        `ligset` KABA gruplardır (serbest kod listesi değil — doğrulaması
        pattern'le biter): 'aktif' = value.ACTIVE_LEAGUES, 't1' = Türkiye.
        `limit` yalnız örnek listesinin boyu; özet frekanslar her zaman
        en yakın OZET_K komşudan.

        `tur` (2026-09-06): 'erken' (bugünkü havuz) / 'kapanis' (FD C'li
        ortalama + kendi kapanış fotoğrafımız) / 'ilk' (kendi ilk
        görüşümüz) / 'acilis' (YALNIZ b365: buronun kendi ilk fiyatı, Bet365
        yörünge tablosundan); `hareket` 'ev'|'dep' yalnız çiftli türlerle
        (erken havuzda çift yok → 422); b365 + ilk → 422 (Bet365 havuzunda
        ilk görüş yok), genel + acilis → 422 (açılış yalnız Bet365'in).
        """
        from . import benzer_oran, oran_egri
        if hareket and tur == "erken":
            raise HTTPException(status_code=422,
                                detail="hareket süzgeci yalnız kapanis/ilk/acilis türüyle")
        if kaynak == "b365" and tur == "ilk":
            raise HTTPException(status_code=422,
                                detail="Bet365 havuzunda ilk görüş yok")
        if kaynak != "b365" and tur == "acilis":
            raise HTTPException(status_code=422,
                                detail="açılış türü yalnız Bet365 havuzunda")
        ph, px, pa = oran_egri.devig_prop(h, x, a)
        ligler = {"aktif": list(value.ACTIVE_LEAGUES),
                  "t1": ["T1"]}.get(ligset or "")
        # kaynak='b365': HAM Bet365 oranlariyla birebir/yakin esleme —
        # havuz kendi defterimizin gercek B365 satirlari (Hakan istegi,
        # 2026-08-30 gece; genel mod 230K arsivde PROFIL arar).
        b = (benzer_oran.bet365_maclar(c, h, x, a, ornek_n=limit,
                                       ligler=ligler, tur=tur, hareket=hareket)
             if kaynak == "b365"
             else benzer_oran.benzer_maclar(ph, px, ornek_n=limit,
                                            ligler=ligler, conn=c,
                                            tur=tur, hareket=hareket))
        return {
            "profil": {"p1": _f(ph, 4), "px": _f(px, 4), "p2": _f(pa, 4)},
            "benzer": (_benzer_serilestir(b) if b else None),
        }

    @router.get("/api/mac/{mac_id}")
    def mac_detay(mac_id: int,
                  kimlik: Identity = Depends(panel_auth.current_identity),
                  c=Depends(_conn)):
        # O-03: yalniz scheduled + gelecek kickoff — panel sorgulariyla ayni
        # kosul; baslamis macin detayi da yoktur.
        row = c.execute(
            """SELECT id, league, match_date, home_team, away_team
               FROM matches
               WHERE id = ? AND status = 'scheduled'
                     AND datetime(match_date) > datetime('now')""",
            (mac_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="mac-bulunamadi")
        _, lig, tarih, ev, dep = row

        m = cached_model(c, lig)
        known = list(m.teams)
        m_ev = teams_mod.map_name(ev, known) or ev
        m_dep = teams_mod.map_name(dep, known) or dep
        full = m.score_matrix(m_ev, m_dep)
        grid = panel.collapse_matrix(full, 6)
        eksen = [str(i) for i in range(6)] + ["6+"]

        # en olasi skorlar KATLANMAMIS matristen: "6+ - 2" bir skor degildir
        duz = [(i, j, float(full[i, j]))
               for i in range(full.shape[0]) for j in range(full.shape[1])]
        en_olasi = [{"ev": i, "dep": j, "p": round(p, 5)}
                    for i, j, p in sorted(duz, key=lambda t: -t[2])[:5]]

        p = m.predict(m_ev, m_dep)
        etiket = model.model_name(lig)

        # ---- DESIGN.md §8.2 alt sira: IY/MS · Form · Oran hareketi ----
        # Ucunun de sorgusu odds_sim/panel.py'de HAZIR; burada yeni hesap
        # YOK, yalniz serilestirme (§16: "Frontend'de model/EV/Kelly hesabi
        # cogaltmak" ve backend'de yeniden hesap ayni yasagin iki yuzu).

        # IY/MS ureticisi etiket soyu tasir (c1e -> c1 -> A0); gecis
        # donemlerinde eski etiketli satirlar da olabileceginden UCU DE
        # sorgulanir, YENISI oncelikli (v1 app.py ile ayni liste — iki
        # okuyucu da htft_state.label_for_egri tek kaynagindan).
        iyms = panel.htft_preds(c, mac_id, (htft_state.label_for_egri(etiket),
                                            htft_state.label_for(etiket),
                                            etiket))

        # Form: ust + alt lig maclari birlikte (feeder havuzu), v1 ile ayni
        feeder = backtest.FEEDER_LEAGUE.get(lig)
        form = {
            "ev": panel.form_points(c, m_ev, (lig, feeder or lig)),
            "dep": panel.form_points(c, m_dep, (lig, feeder or lig)),
        }

        # Oran hareketi: cekim ani basina sirketler arasi EN IYI 1X2 fiyati.
        # Tek cekim varsa "hareket" diye bir sey yoktur — seri BOS doner ve
        # SPA bos durumu cizer (uydurma tek-nokta cizgisi degil).
        hareket_df = panel.odds_movement(c, mac_id)
        hareket: list[dict] = []
        if not hareket_df.empty and hareket_df["fetched_at"].nunique() >= 2:
            hareket = [
                {"zaman": _utc_iso(str(r.fetched_at)),
                 "secim": str(r.outcome),
                 "oran": _f(r.oran)}
                for r in hareket_df.itertuples()
            ]

        # Kart gosterim kurali TEK EKSENDE (2026-09-07, Hakan): hem blok
        # hem durustluk notu kart_uretici'ye bakar. Onceki hal sozluk
        # BOSLUGUNU vekil aliyordu ve kurali fiilen predict'in DELETE'i
        # tasiyordu — o ise yalniz YAKLASAN maclari temizler.
        kart_uretici = _kart_uretici(lig)
        kart_gizli = kart_uretici == "gosterim-disi"

        return {
            "id": mac_id, "lig": lig, "ad": fmt.league_label(lig),
            "tarih": tarih, "ev": ev, "dep": dep, "model": etiket,
            "matris": {"eksen": eksen,
                       "p": [[round(float(v), 5) for v in satir]
                             for satir in grid]},
            "en_olasi": en_olasi,
            "tahmin": {k: _f(p.get(k)) for k in
                       ("home", "draw", "away", "over25", "under25", "btts",
                        "lambda_home", "lambda_away")},
            "harman_w": _f(p.get("w")) or 0.0,
            "iy": {o: _f(v) for o, v in
                   panel.market_preds(c, mac_id, "ht_1x2", etiket).items()},
            "korner": {o: _f(v) for o, v in
                       panel.market_preds(c, mac_id, "corners", etiket).items()},
            # FAIL-CLOSED (2026-09-07): gosterim disi ligde satir OLSA
            # BILE bos doner. Sonuclanmis macta eski CardModel ciktisi
            # defterde KALIR (kanit kaydi, silinmez) ama panele CIKMAZ.
            "kart": {} if kart_gizli else {o: _f(v) for o, v in
                     panel.market_preds(c, mac_id, "cards", etiket).items()},
            # 2026-09-06: kart ureticisi ve olcusu — SP1/F1/P1 = M1 (sinav
            # cb9a198), digerleri CardModel; hedef her ligde kart PUANI
            "kart_uretici": kart_uretici,
            "kart_olcu": "puan",
            "iyms": {k: _f(v) for k, v in iyms.items()},
            "form": form,
            "oran_hareketi": hareket,
            # Benzer oranli gecmis maclar (2026-08-30, Hakan istegi) —
            # PANEL BILGISI, deger iddiasi yok (benzer_oran docstring'i:
            # kopyalama stratejisi 5/5 negatif olculdu, SPA dipnotu
            # soyler). Macin orani yoksa ya da arsiv okunamazsa null —
            # detay DUSMEZ, bolum cizilmez.
            "benzer": _benzer_blok(c, mac_id),
        }

    return router


def _benzer_serilestir(b: dict) -> dict:
    """benzer_oran bloğunun JSON-güvenli hâli — iki uç (maç detayı +
    /api/benzer) TEK yerden serileşir; _f NaN muhafızıdır (motor round'lu
    saf float döndürür, muhafız yine de tek kapıdan geçer)."""
    out = {**b, "ozet": {k: _f(v, 4) for k, v in b["ozet"].items()}}
    if b.get("iyms"):
        out["iyms"] = {k: _f(v, 4) for k, v in b["iyms"].items()}
    return out


def _benzer_blok(c, mac_id: int) -> dict | None:
    from . import oran_egri
    fiyat = oran_egri.piyasa_1x2_fiyat(c, [mac_id]).get(mac_id)
    if fiyat is None:
        return None
    ph, pdd, _pa = oran_egri.devig_prop(*fiyat)
    b = benzer_oran.benzer_maclar(ph, pdd, conn=c)
    if b is None:
        return None
    # "Oran arama'da aç" köprüsü: kartın profilini üreten HAM üçlü —
    # SPA bunu h/x/a adres anahtarlarıyla arama görünümüne taşır. Profil
    # ile aynı kaynaktan (piyasa_1x2_fiyat) gelir; ayrışamaz.
    b["giris_oran"] = [round(v, 2) for v in fiyat]
    return _benzer_serilestir(b)


def create_app(db_path: Path | None = None) -> FastAPI:
    cfg = panel_auth.load_config()
    # VPN-ici tek kullanicili panel: OpenAPI/docs yuzeyi kapali tutulur
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    # oidc modunda sir yoksa gecici anahtar zararsizdir: oturum yalniz
    # callback'te kurulur ve callback oidc_ready olmadan 503'tur; disabled
    # modda oturum hic kullanilmaz.
    app.add_middleware(
        SessionMiddleware,
        secret_key=cfg.session_secret or _secrets.token_hex(32),
        https_only=cfg.cookie_secure,
        # 'lax' ZORUNLU, 'strict' DEGIL: OIDC donusu Google'dan gelen
        # ust-duzey GET yonlendirmesidir ve 'strict' cerezi o istekte
        # gondermez — Authlib state'i oturumda tuttugu icin giris her
        # denemede MismatchingStateError ile kirilirdi.
        same_site="lax",
        max_age=SESSION_MAX_AGE,
    )
    app.state.auth_cfg = cfg
    app.state.oauth = panel_auth.create_oauth(cfg)
    app.state.db_path = db_path
    app.include_router(panel_auth.create_auth_router())
    app.include_router(_api_router())
    # TAKIM/LIG ARMALARI (DESIGN.md §12). v1 bunlari Streamlit'in statik
    # sunumuyla veriyordu (`app/static/...`); v2'nin kendi yolu gerekiyor.
    # '/api/arma' SECILDI cunku Caddy'de '/api/*' zaten bu surece gidiyor —
    # yeni bir Caddy kurali gerekmez (yol haritasi degisikligi = yeni
    # davranis testi = gereksiz risk). Gorseller KIMLIK ISTEMEZ: v1'de de
    # oyleydi ve dis duvar VPN+TLS'tir; buradaki icerik zaten kamuya acik
    # kulup armalaridir.
    armalar = Path(__file__).resolve().parent.parent / "static"
    if armalar.is_dir():
        app.mount("/api/arma", StaticFiles(directory=armalar), name="arma")

    # Yerel dogrulama kolayligi: build ciktisi varsa /v2 tek surecten servis
    # edilir. URETIMDE Caddy servis eder — bu mount loopback gelistirme icin.
    dist = Path(__file__).resolve().parent.parent / "webui" / "dist"
    if dist.is_dir():
        app.mount("/v2", StaticFiles(directory=dist, html=True), name="v2")
    return app


def main() -> None:
    import uvicorn

    uvicorn.run(create_app(),
                host="127.0.0.1",
                port=int(os.environ.get("PANEL_API_PORT", "8502")))


if __name__ == "__main__":
    main()
