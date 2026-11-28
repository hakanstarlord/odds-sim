"""Kanit esikleri panosu — bekleyen ON-KAYITLI esiklerin TEK yuzeyi.

2026-09-03, Hakan: "bekleyen kanit esiklerini tek yuzeyde goster". Proje o
gun SEKIZ ayri "esik dolunca karar" oyunu oynuyordu (N>=300, CLV on-sartlari,
log-loss bandi, golge defterin 1X2 tavan sinifi, korner sinav protokolu,
LOO paralel olcumu, alternate totals merdiveni) ve bunlari yalniz
zamanlanmis gorevler ile CLAUDE.md hatirliyordu. Deponun kendi tekrar eden
hata sinifi "kimse hatirlamaz"dir (20810 kaydi bu yuzden karar gununden
ONCE yazildi). Bu modul o esiklerin ILERLEMESINI koddan ve defterlerden
okuyup tek listede verir; `monitor.print_monitor` basar, panel
`/api/veri-yonetimi` tasir (2026-09-05'e kadar `/api/ozet` tasiyordu —
kart Ozet'ten Veri Yonetimi'ne tasindi, Hakan karari; yalniz yuzey degisti).

UC ILKE — bunlar degistirilemez:
  (1) KAPI DEGIL, SAYAC. Buradaki hicbir satir bir karari otomatik olarak
      vermez, tetiklemez ya da kapatmaz; `monitor.readiness` ve protokol
      betikleri ne diyorsa o. "durum" alani yalniz sayacin esigi gecip
      gecmedigini soyler.
  (2) ESIKLER ELLE YAZILMAZ. Her hedef, esigi DONDURAN sabitten okunur
      (monitor.N_TARGET, monitor.CLV_MIN_DAYS, roi.GATE_MIN_*). Tek istisna
      golge defterin yeniden-kosum esigidir: kaynagi bir RAPORDUR
      (raporlar/golge_defter_analizi_2026-08-24.md son satirlari) ve kod
      sabiti o cumleyle test_esikler'de kilitlidir.
  (3) SONUC BUYUKLUGU BASILMAZ. Protokollerin "tek bakis" kurali SONUCA
      bakmayi yasaklar, SAYACA bakmayi degil (korner_sinavi --evren-kontrol
      emsali). Bu modul yalniz orneklem sayaclari uretir: satir, mac, mac
      gunu, kapsam. CLV/ROI/log-loss gibi sonuc buyuklukleri YALNIZ
      canliya-gecis kapisinin kendi (zaten yayimlanan) degerleridir.

Metinler Turkce (SPA dogrudan basar); monitor icin `ascii_katla` ile
katlanir — CLI ciktisi bastan beri ASCII'dir. Defter dosyalari (LOO, korner
pin) YOKSA ya da bicimce bozuksa pano "olculemedi" der ve DUSMEZ —
`print_monitor` `cmd_daily` icinden kosar, patlarsa gunluk rutini dusururdu
(2026-08-28 FD blogu dersi).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from . import db, monitor, roi

_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


def ascii_katla(metin: str) -> str:
    """Turkce harfleri ASCII'ye katlar (monitor ciktisi icin)."""
    return metin.translate(_ASCII)


# --- GOLGE DEFTER — 1X2 FIYAT TAVANI SINIFI: yeniden kosum esigi ----------
# Kaynak (2026-09-05'ten beri): raporlar/golge_defter_analizi_2026-09-05.md
# §7 — "1X2 fiyat tavani sinifinda >=400 sonuclanmis ayak VE >=40 mac gunu"
# (ARA BAKIS; karar-degerli bakis sezon sonu MODEL-05 ile). Onceki esik
# 200/20 idi (rapor 2026-08-24 §7: "bugun 102, bekleyen 66 / bugun 11"),
# 2026-09-05 sabahi 202/22 ile DOLDU ve ucuncu kosum ayni gun yapildi
# (eleme etkisi N=202'de sifirdan ayrilmadi); yeni esik Hakan onayiyla
# ("ucunu de onayliyorum, uygula") ayni gun buraya tasindi — bu modulun
# "mudahale yok" sartinin TEK istisnasi ve yalniz bu iki sayidir.
# Esik her seferinde SONUC GORULDUKTEN SONRA ama bir SONRAKI kosum icin
# yazilir — "o gune kadar kapi sabitleri tartismaya acilmaz" demek icin.
# Rapor "anin kanitidir, geriye donuk duzeltilmez" (raporlar/ doktrini);
# sayi burada ikinci kez yazilir ve tests/test_esikler.py raporun
# cumlesiyle kilitler: rapor degistirilemeyecegi icin sayi da degisemez.
GOLGE_ESIK_AYAK = 400
GOLGE_ESIK_GUN = 40
GOLGE_1X2_SINIF = "1x2-fiyat-tavani"
# IZLEME LIGI SINIFI (2026-09-05, Hakan "golge defter biriksin"): izleme
# ligi (value.IZLEME_LEAGUES, bugun D1) satirlari kupona YAPISAL kapali
# gelir (_tradeable lig kapisi) — 1X2 satiri fiyat ne olursa olsun
# tradeable=0'dir ve dal sirasi degismeseydi HEPSI "1x2-fiyat-tavani"
# sayilip 400/40 esigini sisirirdi (ilk canli taramada 25 aday / 17 EV>=%2,
# tamami tradeable=0). Bu satirlar AYRI sinifa gider; okumasi ayri ve
# on-kayitli (raporlar/d1_golge_okuma_onkayit_2026-09-05.md,
# arastirma/d1_golge_okuma.py; tetik 200 ayak / 20 mac gunu, nobet
# golge-defter-esik-nobeti 4. madde).
GOLGE_IZLEME_SINIF = "izleme-ligi"


def golge_sinifi(league: str, market: str, price: float, ev: float) -> str:
    """Golge defter satirinin KAPI SINIFI — arastirma/golge_defter_analiz.py
    ile TEK KAYNAK (o betik etiketleri buradan turetir).

    Dal sirasi value.gate_reason ile aynidir: once LIG (izleme ligi akisa
    kapali), sonra EV tavani, sonra market. Anahtarlar ASCII ve kararli;
    goruntu metni cagiranin isidir.
    """
    from . import value

    if league not in value.ACTIVE_LEAGUES:
        return GOLGE_IZLEME_SINIF
    if ev > value.MAX_EV:
        return "ev-tavani"
    if market == "1x2":
        return GOLGE_1X2_SINIF
    if market == "totals":
        if league not in value.TOTALS_VALUE_LEAGUES:
            return "totals-lig-kapisi"
        return "totals-fiyat-tavani"
    if market == "corners":
        return "korner-lig-kapisi"
    if market == "cards":
        return "kart-lig-kapisi"
    return "market-kupon-disi"


def golge_esik_sayaci(conn) -> dict:
    """Golge defterin sonuclanmis, KAPININ ELEDIGI (tradeable=0) satirlarini
    kapi sinifina boler; 1X2 tavan sinifinin ayak/mac-gunu sayaci esikle
    kiyaslanir.

    Evren `golge-defter-esik-nobeti` ile BIREBIR aynidir: sonuc yazilmis
    (`ftr IS NOT NULL`) ve `status IN ('settled','finished')` maclar —
    odds-api satiri sonuclaninca 'settled' olur, 'finished' DEGIL (settle.py);
    yalniz 'finished' aramak canli defterin tamamini "bekliyor" gosterirdi.
    Ilk elle olcum `price>2.00` VEKILIYLE 223 vermisti ve YANLISTI
    (tradeable=1 satirlari ve EV tavanina takilanlari da sayiyordu) —
    vekile geri donulmez, GERCEK siniflandirici kullanilir.
    """
    rows = conn.execute(
        """SELECT s.league, s.market, s.price, s.ev, s.tradeable,
                  date(m.match_date)
           FROM shadow_picks s JOIN matches m ON m.id = s.match_id
           WHERE m.ftr IS NOT NULL
                 AND m.status IN ('settled', 'finished')""").fetchall()
    bekleyen = int(conn.execute(
        """SELECT COUNT(*) FROM shadow_picks s
           JOIN matches m ON m.id = s.match_id WHERE m.ftr IS NULL"""
    ).fetchone()[0] or 0)
    siniflar: dict[str, dict[str, Any]] = {}
    elenen = 0
    for lg, mk, pr, ev, tr, gun in rows:
        if tr:
            continue
        elenen += 1
        s = siniflar.setdefault(golge_sinifi(lg or "", mk, pr or 0.0, ev or 0.0),
                                {"ayak": 0, "gunler": set()})
        s["ayak"] += 1
        s["gunler"].add(gun)
    ozet = {k: {"ayak": int(v["ayak"]), "mac_gunu": len(v["gunler"])}
            for k, v in siniflar.items()}
    hedef = ozet.get(GOLGE_1X2_SINIF, {"ayak": 0, "mac_gunu": 0})
    return {
        "sonuclanmis": len(rows), "elenen": elenen, "bekleyen": bekleyen,
        "siniflar": ozet,
        "ayak": int(hedef["ayak"]), "mac_gunu": int(hedef["mac_gunu"]),
        "esik_ayak": GOLGE_ESIK_AYAK, "esik_gun": GOLGE_ESIK_GUN,
        "esik_dolu": bool(hedef["ayak"] >= GOLGE_ESIK_AYAK
                          and hedef["mac_gunu"] >= GOLGE_ESIK_GUN),
    }


# --- KORNER SINAV PROTOKOLU (raporlar/korner_sinav_protokolu_2026-09-01.md)
def _pin_evreni(yol: Path) -> pd.DataFrame:
    """Sinav evrenindeki pin satirlari: `n_tam_kume` DOLU olanlar.

    arastirma/korner_sinavi._pin_defteri ile AYNI kural (protokol par.2:
    evreni tarih degil KOLON DOGUMU cizer). Dosya yoksa/bozuksa bos.
    """
    if not yol.is_file():
        return pd.DataFrame()
    try:
        df = pd.read_csv(yol)
    except (OSError, ValueError, pd.errors.ParserError):
        return pd.DataFrame()
    if "n_tam_kume" not in df.columns:
        return df.iloc[0:0]
    return df[df["n_tam_kume"].notna()].copy()


def korner_protokol_sayaci(conn, veri_dizini: Path) -> dict:
    """Korner protokolunun par.4 orneklem esikleri icin sayaclar.

    arastirma/korner_sinavi._evren ile ayni evren ve ayni anahtarlar
    (test_esikler parity testi kilitler): sonuclanmis `auto` korner ayagi,
    ayrik mac gunu, LIG BASINA mac gunu; pin defterinin evren satirlari
    BILGI olarak yanina konur (protokol pin defterine esik koymaz).
    """
    from .value import CORNER_VALUE_LEAGUES, KORNER_PIN_DOSYA

    return _protokol_sayaci(conn, veri_dizini, "corners", CORNER_VALUE_LEAGUES,
                            KORNER_PIN_DOSYA, "korner")


def kart_protokol_sayaci(conn, veri_dizini: Path) -> dict:
    """Kart protokolunun (raporlar/kart_sinav_protokolu_2026-09-06.md) par.4
    sayaclari — korner sayacinin ikizi; anahtarlar 'kart_' onekli."""
    from .value import KART_PIN_DOSYA, KART_VALUE_LEAGUES

    return _protokol_sayaci(conn, veri_dizini, "cards", KART_VALUE_LEAGUES,
                            KART_PIN_DOSYA, "kart")


def _protokol_sayaci(conn, veri_dizini: Path, market: str, ligler,
                     pin_dosya: str, onek: str) -> dict:
    ayak = pd.read_sql_query(
        """SELECT m.league, l.result, date(m.match_date) AS mac_gunu
           FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           JOIN matches m ON m.id = l.match_id
           WHERE c.source = 'auto' AND l.market = ?""", conn, params=(market,))
    biten = ayak[ayak["result"].isin(["won", "lost"])]
    lig_gun = ({lg: int(g["mac_gunu"].nunique())
                for lg, g in biten.groupby("league")} if len(biten) else {})
    pin = _pin_evreni(Path(veri_dizini) / pin_dosya)
    return {
        f"{onek}_ayak_toplam": int(len(ayak)),
        f"{onek}_ayak_sonuclanmis": int(len(biten)),
        f"{onek}_mac_gunu": (int(biten["mac_gunu"].nunique())
                             if len(biten) else 0),
        "lig_mac_gunu": lig_gun,
        # Protokol par.4: LIG BASINA esik lig kumesinin HER uyesi icindir;
        # ayagi hic olmayan lig 0 sayilir (yoklugu esik doldurmaz).
        "lig_min_gun": min([lig_gun.get(lg, 0) for lg in ligler] or [0]),
        "pin_satir": int(len(pin)),
        "pin_mac_gunu": (int(pd.to_datetime(pin["kickoff"], errors="coerce")
                             .dt.date.nunique()) if len(pin) else 0),
        "pin_lig": (sorted(pin["league"].astype(str).unique().tolist())
                    if len(pin) else []),
    }


# --- DEFTER SAYACLARI: LOO ve alternate totals ------------------------------
def _sonuclanmis_maclar(conn, match_ids) -> pd.DataFrame:
    """Verilen maclarin sonuclanmis olanlari: (match_id, mac_gunu, skor).

    Skor kolonlari (fthg/ftag/ftr) K2 evreni icin gerekir — ayagin cozulup
    cozulmedigi `settle._leg_won` ile olculur (arastirma/loo_sinavi._won
    ile ayni kural). K1 sayaclari onlari kullanmaz.

    SQLite'in degisken tavanina takilmamak icin parcalarla sorgulanir.
    """
    ids = sorted({int(x) for x in match_ids})
    parcalar = []
    for i in range(0, len(ids), 500):
        dilim = ids[i:i + 500]
        parcalar.append(pd.read_sql_query(
            f"""SELECT id AS match_id, date(match_date) AS mac_gunu,
                       fthg, ftag, ftr
                FROM matches WHERE ftr IS NOT NULL
                      AND id IN ({','.join('?' * len(dilim))})""",
            conn, params=tuple(dilim)))
    if not parcalar:
        return pd.DataFrame(
            columns=["match_id", "mac_gunu", "fthg", "ftag", "ftr"])
    return pd.concat(parcalar, ignore_index=True)


# K2 EVRENI (protokol par.5 — raporlar/loo_konsensus_sinav_protokolu_2026-09-03.md)
# "LOO'nun ACTIGI satir": LOO EV'siyle kapidan gecer, YERLESIK EV'siyle
# gecmez. arastirma/loo_sinavi.loo_acilan ile AYNI kural, ayni esikler
# (roi.EV_THRESHOLD + value._tradeable) — korner sayacinin emsali: sayac
# uretimde yasar, dondurulmus betige DOKUNULMAZ, ikisinin birebirligini
# test_esikler parity testi kilitler. Market evreni de betikten
# (loo_sinavi.MARKETLER); defter baska bir market tasirsa K2'ye girmez.
# OLCULDU (2026-09-07): bu suzgec BUGUN fiilen GEREKSIZ — _tradeable btts/
# ht_* /alt_totals'i zaten reddeder, corners/cards ise hc/ac ve kart verisi
# olmadan _leg_won'da cozulemez, yani K2'ye yalniz 1x2/totals ulasabiliyor
# (mutasyon sinavinda suzgeci kaldirmak sayaci DEGISTIRMEDI: esdeger mutant).
# YINE DE DURUYOR: betigin boru hattini birebir aynalar ve o gun bir market
# hem tradeable hem cozulebilir olursa evren sessizce genislemez.
LOO_MARKETLER = ("1x2", "totals")
_LOO_ANAHTAR = ["match_id", "market", "outcome"]
# K2 hesabi bu kolonlari ister; biri yoksa sayac fail-closed 0 doner
# (defter semasi degisirse pano sessizce yanlis sayi basmasin).
_K2_KOLONLAR = ("market", "outcome", "league", "price", "ev", "ev_loo",
                "recorded_at")


def _loo_acilan(league, market, price, ev, ev_loo) -> bool:
    """K2 maskesi — loo_sinavi.loo_acilan ile birebir."""
    from .roi import EV_THRESHOLD
    from .value import _tradeable

    if ev_loo is None or pd.isna(ev_loo):
        return False
    loo_gecer = (ev_loo >= EV_THRESHOLD
                 and _tradeable(league, market, price, ev_loo))
    std_gecer = (ev is not None and not pd.isna(ev) and ev >= EV_THRESHOLD
                 and _tradeable(league, market, price, ev))
    return bool(loo_gecer and not std_gecer)


def _cozuldu(market, outcome, fthg, ftag, ftr) -> bool:
    """Ayak sonuclanabildi mi (loo_sinavi._won'un dropna'si).

    Betik `int(hg)` ile dogrudan cevirir; burada NaN/bozuk skor sessizce
    ELENIR — pano bir satir yuzunden 500 vermemeli. Sonuclanmis, skoru
    tam maclarda iki yol birebir aynidir (parity testi kilitler).
    """
    from .settle import _leg_won

    try:
        if pd.isna(fthg) or pd.isna(ftag) or ftr is None or pd.isna(ftr):
            return False
        return _leg_won(market, outcome, int(fthg), int(ftag), str(ftr)) is not None
    except (TypeError, ValueError):
        return False


def _loo_k2_sayaci(df: pd.DataFrame, biten: pd.DataFrame) -> dict:
    """K2 evreninin orneklem sayaclari: acilan satir + ayrik mac gunu.

    Boru hatti loo_sinavi.evren_kur ile ayni SIRADA: market suzgeci →
    p_market_loo dolu → sonuclanmis maca ic birlesim → ANAHTAR'da ilk
    kayit → cozulemeyen ayagi at. Sonuc buyuklugu HESAPLANMAZ.
    """
    bos = {"k2_satir": 0, "k2_mac_gunu": 0}
    if df.empty or any(k not in df.columns for k in _K2_KOLONLAR):
        return bos
    d = df[df["market"].isin(LOO_MARKETLER) & df["p_market_loo"].notna()]
    if d.empty or biten.empty:
        return bos
    d = d.sort_values("recorded_at").merge(biten, on="match_id", how="inner")
    if d.empty:
        return bos
    maske = [_loo_acilan(str(lg), str(mk), float(pr), ev, evl)
             for lg, mk, pr, ev, evl in zip(d["league"], d["market"],
                                            d["price"], d["ev"], d["ev_loo"])]
    k2 = d[pd.Series(maske, index=d.index, dtype=bool)].drop_duplicates(
        subset=_LOO_ANAHTAR, keep="first")
    if k2.empty:
        return bos
    cozulen = k2[[_cozuldu(mk, oc, hg, ag, ftr)
                  for mk, oc, hg, ag, ftr in zip(k2["market"], k2["outcome"],
                                                 k2["fthg"], k2["ftag"],
                                                 k2["ftr"])]]
    return {"k2_satir": int(len(cozulen)),
            "k2_mac_gunu": int(cozulen["mac_gunu"].nunique())}


def loo_defter_sayaci(conn, veri_dizini: Path) -> dict:
    """LOO paralel olcum defterinin (data/loo_olcum.csv) orneklem sayaclari.

    K1 evreni: `p_market_loo` DOLU satirlar (fail-closed None satirlar
    disarida — orani ayrica bildirilir) ve o satirlarin SONUCLANMIS
    maclari. K2 evreni AYRI ve BAGIMSIZ sarttir (_loo_k2_sayaci): protokol
    par.4 dordunu de ister, K1 dolup K2 dolmazsa sinav "incomplete"tir.
    Sonuc buyuklugu (LL, EV farki, ROI) hesaplanmaz.
    """
    from .value import LOO_OLCUM_DOSYA

    yol = Path(veri_dizini) / LOO_OLCUM_DOSYA
    if not yol.is_file():
        return {"var": False}
    try:
        df = pd.read_csv(yol)
    except (OSError, ValueError, pd.errors.ParserError):
        return {"var": False, "bozuk": True}
    if df.empty or "p_market_loo" not in df.columns:
        return {"var": True, "satir": int(len(df)), "loo_dolu": 0,
                "mac": 0, "sonuclanmis_mac": 0, "mac_gunu": 0,
                "k2_satir": 0, "k2_mac_gunu": 0}
    dolu = df[df["p_market_loo"].notna()]
    biten = _sonuclanmis_maclar(conn, dolu["match_id"].dropna())
    return {
        "var": True,
        "satir": int(len(df)),
        "loo_dolu": int(len(dolu)),
        "mac": int(dolu["match_id"].nunique()),
        "sonuclanmis_mac": int(biten["match_id"].nunique()),
        "mac_gunu": int(biten["mac_gunu"].nunique()),
        **_loo_k2_sayaci(df, biten),
        "ilk": str(df["recorded_at"].min())[:10] if "recorded_at" in df else None,
        "son": str(df["recorded_at"].max())[:10] if "recorded_at" in df else None,
    }


def alt_totals_sayaci(conn, veri_dizini: Path | None = None) -> dict:
    """Alternate totals merdiveninin (odds.market='alt_totals') sayaclari.

    SINAV EVRENI (protokol 2026-09-03 par.2) MODEL SATIRI ister: daily,
    merdiveni cekilmis macin canli toplam-gol marjinalini
    data/alt_totals_model.csv'ye yazar (P1); evren = model satiri olan VE
    sonuclanmis maclar. Model defteri yoksa evren 0'dir (kolon dogumu
    kurali) — merdivenli/sonuclanmis sayilar BILGI olarak yanina konur.
    """
    from .odds_api import ALT_TOTALS_DB_MARKET
    from .value import ALT_TOTALS_MODEL_DOSYA

    df = pd.read_sql_query(
        """SELECT o.match_id, date(m.match_date) AS mac_gunu, m.ftr,
                  COUNT(DISTINCT o.bookmaker) AS buro, COUNT(*) AS satir
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE o.market = ?
           GROUP BY o.match_id""", conn, params=(ALT_TOTALS_DB_MARKET,))
    biten = df[df["ftr"].notna()]
    modelli: set[int] = set()
    if veri_dizini is not None:
        yol = Path(veri_dizini) / ALT_TOTALS_MODEL_DOSYA
        if yol.is_file():
            try:
                m = pd.read_csv(yol, usecols=["match_id"])
                modelli = {int(x) for x in m["match_id"].dropna()}
            except (OSError, ValueError, pd.errors.ParserError):
                modelli = set()
    evren = biten[biten["match_id"].isin(modelli)]
    return {
        "mac": int(len(df)),
        "satir": int(df["satir"].sum()) if len(df) else 0,
        "sonuclanmis_mac": int(len(biten)),
        "modelli_mac": int(len(modelli)),
        "evren_mac": int(len(evren)),
        "evren_mac_gunu": int(evren["mac_gunu"].nunique()) if len(evren) else 0,
        "mac_gunu": int(biten["mac_gunu"].nunique()) if len(biten) else 0,
        "buro_medyan": float(df["buro"].median()) if len(df) else None,
    }


# --- PANO ------------------------------------------------------------------
# grup kodu -> Turkce etiket (SPA). monitor ascii_katla ile basar; SPA'daki
# bilesenler/KanitEsikleri.tsx ESIK_GRUP_AD ayni kodlari tasir, bilinmeyen kod
# bu etikete duser.
GRUPLAR = {
    "kapi": "Canlıya geçiş kapısı (N + CLV + log-loss)",
    "golge": "Gölge defter — 1X2 fiyat tavanı sınıfı (yeniden koşum eşiği)",
    "korner": "Korner sınav protokolü (2026-09-01)",
    "kart": "Kart sınav protokolü (2026-09-06)",
    "loo": "LOO konsensüs protokolü (2026-09-03)",
    "alt": "Alternate totals protokolü (2026-09-03)",
}
GRUP_KAPI, GRUP_GOLGE, GRUP_KORNER, GRUP_LOO, GRUP_ALT = (
    "kapi", "golge", "korner", "loo", "alt")
GRUP_KART = "kart"


def _satir(grup: str, anahtar: str, ad: str, deger, hedef, *, birim: str,
           kaynak: str, durum: str | None = None, oran=None,
           not_: str = "", metin: str | None = None) -> dict:
    """Pano satiri. `grup` GRUPLAR kodudur; etiket `grup` alaninda, kod
    `grup_kod`ta doner. `metin` sayacin hazir ozeti (Turkce), `oran`
    yalniz gercek bir ilerleme varsa (0-1) — yoksa None, uydurulmaz."""
    if durum is None:
        if deger is None or hedef is None:
            durum = "olculemedi"
        else:
            durum = "dolu" if float(deger) >= float(hedef) else "bekliyor"
    if oran is None and deger is not None and hedef not in (None, 0):
        try:
            oran = max(0.0, min(1.0, float(deger) / float(hedef)))
        except (TypeError, ValueError, ZeroDivisionError):
            oran = None
    if metin is None:
        if deger is None:
            metin = "ölçülemedi"
        elif hedef is None:
            metin = str(deger)
        elif birim == "yuzde":
            metin = f"%{100 * float(deger):.0f} / %{100 * float(hedef):.0f}"
        elif birim == "gun":
            metin = f"{deger} / {hedef} gün"
        else:
            metin = f"{deger} / {hedef}"
    return {"grup_kod": grup, "grup": GRUPLAR[grup], "anahtar": anahtar,
            "ad": ad, "deger": deger, "hedef": hedef, "oran": oran,
            "durum": durum, "birim": birim, "kaynak": kaynak, "not": not_,
            "metin": metin}


def kanit_esikleri(conn, veri_dizini: Path | None = None,
                   hz: dict | None = None) -> list[dict]:
    """Panonun satirlari — sira sabittir, gruplar `grup_kod` ile ayrilir.

    `hz` verilirse (monitor.print_monitor readiness'i zaten hesaplamis
    olur) readiness yeniden kosulmaz; verilmezse (panel /api/veri-yonetimi,
    2026-09-05'ten beri) monitor.readiness cagrilir. `veri_dizini`
    verilmezse db.DB_PATH.parent — panel EFEKTIF DB yolunun parent'ini
    gecirmelidir (panel_api._veri_dizini; db.DB_PATH uretimde yanlis
    dizini verir).
    """
    veri = Path(veri_dizini) if veri_dizini is not None else db.DB_PATH.parent
    hz = hz if hz is not None else monitor.readiness(conn)
    satirlar: list[dict] = []

    # G1 — canliya gecis kapisi (monitor.readiness'in kendi degerleri)
    n_not = (f"{hz['n_distinct']} ayrık maç (20810 kaydı: ayrık maç esastır)"
             if hz.get("n_distinct") not in (None, hz["n"]) else "")
    satirlar.append(_satir(GRUP_KAPI, "n_auto", "Sonuçlanan otomatik ayak",
                           int(hz["n"]), int(hz["n_target"]), birim="adet",
                           kaynak="monitor.N_TARGET", not_=n_not))
    satirlar.append(_satir(GRUP_KAPI, "clv_gun", "CLV maç günü",
                           int(hz["clv_days"]), int(hz["clv_days_min"]),
                           birim="gun", kaynak="monitor.CLV_MIN_DAYS"))
    kapsam = hz.get("clv_cov")
    satirlar.append(_satir(GRUP_KAPI, "clv_kapsam", "CLV kapanış kapsamı",
                           (round(float(kapsam), 4) if kapsam is not None else None),
                           float(hz["clv_cov_min"]), birim="yuzde",
                           kaynak="monitor.CLV_MIN_COVERAGE"))
    lo = hz.get("clv_lo")
    satirlar.append(_satir(
        GRUP_KAPI, "clv_alt_sinir", "CLV ort. log %95 alt sınırı",
        (round(float(lo), 5) if lo is not None else None), 0.0, birim="log",
        kaynak="monitor.clv_gate (v1.6.5)", oran=None,
        durum=("olculemedi" if lo is None else ("dolu" if lo > 0 else "bekliyor")),
        metin=("aralık kurulamadı" if lo is None else f"{lo:+.2%} / > 0"),
        not_=f"kapı {'AÇIK' if hz.get('clv_ok') else 'kapalı'}"))
    ll = hz.get("logloss")
    ust = float(hz["band"][1])
    if ll is None:
        satirlar.append(_satir(
            GRUP_KAPI, "logloss", "Canlı log-loss (band üstü)", None, ust,
            birim="logloss", kaynak="monitor.LOGLOSS_BAND", durum="olculemedi",
            metin=(f"{hz['logloss_n']} maç / en az {monitor.MIN_LOGLOSS_N}"),
            oran=max(0.0, min(1.0, hz["logloss_n"] / monitor.MIN_LOGLOSS_N))))
    else:
        satirlar.append(_satir(
            GRUP_KAPI, "logloss", "Canlı log-loss (band üstü)",
            round(float(ll), 4), ust, birim="logloss",
            kaynak="monitor.LOGLOSS_BAND", oran=None,
            durum="dolu" if hz.get("logloss_ok") else "bekliyor",
            metin=f"{ll:.4f} / <= {ust:.2f}",
            not_=f"{hz['logloss_n']} maç"))

    # G2 — golge defter 1X2 tavan sinifi
    g = golge_esik_sayaci(conn)
    g_not = (f"bekleyen {g['bekleyen']} gölge ayak; "
             f"sonuçlanmış {g['sonuclanmis']}")
    satirlar.append(_satir(GRUP_GOLGE, "golge_ayak", "Sınıfta sonuçlanmış ayak",
                           g["ayak"], g["esik_ayak"], birim="adet",
                           kaynak="esikler.GOLGE_ESIK_AYAK (rapor 2026-09-05 §7)",
                           not_=g_not))
    satirlar.append(_satir(GRUP_GOLGE, "golge_gun", "Sınıfta ayrık maç günü",
                           g["mac_gunu"], g["esik_gun"], birim="gun",
                           kaynak="esikler.GOLGE_ESIK_GUN (rapor 2026-09-05 §7)"))

    # G3 — korner protokolu
    k = korner_protokol_sayaci(conn, veri)
    satirlar.append(_satir(GRUP_KORNER, "korner_ayak",
                           "Sonuçlanmış auto korner ayağı",
                           k["korner_ayak_sonuclanmis"], roi.GATE_MIN_BETS,
                           birim="adet", kaynak="roi.GATE_MIN_BETS",
                           not_=f"toplam {k['korner_ayak_toplam']} korner ayağı"))
    satirlar.append(_satir(GRUP_KORNER, "korner_gun", "Korner ayrık maç günü",
                           k["korner_mac_gunu"], roi.GATE_MIN_DAYS, birim="gun",
                           kaynak="roi.GATE_MIN_DAYS"))
    from .value import CORNER_VALUE_LEAGUES
    lig_metin = " · ".join(f"{lg} {k['lig_mac_gunu'].get(lg, 0)}"
                           for lg in sorted(CORNER_VALUE_LEAGUES))
    satirlar.append(_satir(GRUP_KORNER, "korner_lig_gun",
                           "Lig başına maç günü (en düşük lig)",
                           k["lig_min_gun"], roi.GATE_MIN_DAYS, birim="gun",
                           kaynak="roi.GATE_MIN_DAYS (lig birimi)",
                           not_=lig_metin))
    satirlar.append(_satir(
        GRUP_KORNER, "korner_pin", "Pin defteri (n_tam_kume dolu)",
        k["pin_mac_gunu"], None, birim="gun", kaynak="data/korner_pin_olcum.csv",
        durum="bilgi",
        metin=f"{k['pin_satir']} satır / {k['pin_mac_gunu']} maç günü",
        not_=("lig: " + ", ".join(k["pin_lig"])) if k["pin_lig"] else "eşik yok"))

    # G3b — kart protokolu (2026-09-06; korner satirlarinin ikizi)
    kt = kart_protokol_sayaci(conn, veri)
    satirlar.append(_satir(GRUP_KART, "kart_ayak",
                           "Sonuçlanmış auto kart ayağı",
                           kt["kart_ayak_sonuclanmis"], roi.GATE_MIN_BETS,
                           birim="adet", kaynak="roi.GATE_MIN_BETS",
                           not_=f"toplam {kt['kart_ayak_toplam']} kart ayağı"))
    satirlar.append(_satir(GRUP_KART, "kart_gun", "Kart ayrık maç günü",
                           kt["kart_mac_gunu"], roi.GATE_MIN_DAYS, birim="gun",
                           kaynak="roi.GATE_MIN_DAYS"))
    from .value import KART_VALUE_LEAGUES
    kt_lig_metin = " · ".join(f"{lg} {kt['lig_mac_gunu'].get(lg, 0)}"
                              for lg in sorted(KART_VALUE_LEAGUES))
    satirlar.append(_satir(GRUP_KART, "kart_lig_gun",
                           "Lig başına maç günü (en düşük)",
                           kt["lig_min_gun"], roi.GATE_MIN_DAYS, birim="gun",
                           kaynak="roi.GATE_MIN_DAYS (lig başına, protokol §4)",
                           not_=kt_lig_metin))
    satirlar.append(_satir(
        GRUP_KART, "kart_pin", "Kart pin defteri (n_tam_kume dolu)",
        kt["pin_mac_gunu"], None, birim="gun", kaynak="data/kart_pin_olcum.csv",
        durum="bilgi",
        metin=f"{kt['pin_satir']} satır / {kt['pin_mac_gunu']} maç günü",
        not_=("lig: " + ", ".join(kt["pin_lig"])) if kt["pin_lig"] else "eşik yok"))

    # G4 — LOO defteri
    lo_ = loo_defter_sayaci(conn, veri)
    # Protokol par.4 DORT esik ister ve K1 ile K2 BAGIMSIZ saglanmali;
    # pano 2026-09-07'ye kadar yalniz K1'i basiyordu ve ikisi DOLU oldugu
    # icin "esikler doldu" diye okunabiliyordu (nobet bulgusu, Hakan
    # "panoya K2 satirini da ekle"). Etiketler artik hangi kume oldugunu
    # SOYLER; esik sabitleri ve betigin hukmu DEGISMEDI.
    if not lo_.get("var"):
        neden = "defter biçimce bozuk" if lo_.get("bozuk") else "defter yok"
        satirlar.append(_satir(GRUP_LOO, "loo_mac",
                               "K1 — LOO'lu sonuçlanmış maç",
                               None, roi.GATE_MIN_MATCHES, birim="adet",
                               kaynak="roi.GATE_MIN_MATCHES", metin=neden))
        satirlar.append(_satir(GRUP_LOO, "loo_gun", "K1 — ayrık maç günü",
                               None, roi.GATE_MIN_DAYS, birim="gun",
                               kaynak="roi.GATE_MIN_DAYS", metin=neden))
        satirlar.append(_satir(GRUP_LOO, "loo_k2_satir",
                               "K2 — LOO-açılan satır",
                               None, roi.GATE_MIN_BETS, birim="adet",
                               kaynak="roi.GATE_MIN_BETS", metin=neden))
        satirlar.append(_satir(GRUP_LOO, "loo_k2_gun", "K2 — ayrık maç günü",
                               None, roi.GATE_MIN_DAYS, birim="gun",
                               kaynak="roi.GATE_MIN_DAYS", metin=neden))
    else:
        pay = (f"p_loo dolu %{100 * lo_['loo_dolu'] / lo_['satir']:.0f}"
               if lo_["satir"] else "satır yok")
        satirlar.append(_satir(GRUP_LOO, "loo_mac",
                               "K1 — LOO'lu sonuçlanmış maç",
                               lo_["sonuclanmis_mac"], roi.GATE_MIN_MATCHES,
                               birim="adet", kaynak="roi.GATE_MIN_MATCHES",
                               not_=f"{lo_['satir']} satır / {lo_['mac']} maç; {pay}"))
        satirlar.append(_satir(GRUP_LOO, "loo_gun", "K1 — ayrık maç günü",
                               lo_["mac_gunu"], roi.GATE_MIN_DAYS, birim="gun",
                               kaynak="roi.GATE_MIN_DAYS",
                               not_=(f"{lo_['ilk']} → {lo_['son']}"
                                     if lo_.get("ilk") else "")))
        satirlar.append(_satir(GRUP_LOO, "loo_k2_satir",
                               "K2 — LOO-açılan satır",
                               lo_["k2_satir"], roi.GATE_MIN_BETS,
                               birim="adet", kaynak="roi.GATE_MIN_BETS",
                               not_="LOO EV'siyle açılan, yerleşik EV'siyle "
                                    "açılmayan ayak (seçim zararsızlığı kolu)"))
        satirlar.append(_satir(GRUP_LOO, "loo_k2_gun", "K2 — ayrık maç günü",
                               lo_["k2_mac_gunu"], roi.GATE_MIN_DAYS,
                               birim="gun", kaynak="roi.GATE_MIN_DAYS",
                               not_="K1 ve K2 BAĞIMSIZ sağlanmalı; yalnız "
                                    "K1 dolarsa sınav incomplete'tir"))

    # G5 — alternate totals (evren = model satirli + sonuclanmis; protokol P1)
    a = alt_totals_sayaci(conn, veri)
    satirlar.append(_satir(GRUP_ALT, "alt_mac", "Evrendeki sonuçlanmış maç",
                           a["evren_mac"], roi.GATE_MIN_MATCHES,
                           birim="adet", kaynak="roi.GATE_MIN_MATCHES",
                           not_=(f"merdivenli {a['mac']} maç / {a['satir']} satır; "
                                 f"model satırlı {a['modelli_mac']}; "
                                 f"sonuçlanmış {a['sonuclanmis_mac']}"
                                 + (f"; büro medyanı {a['buro_medyan']:.0f}"
                                    if a["buro_medyan"] is not None else ""))))
    satirlar.append(_satir(GRUP_ALT, "alt_gun", "Evrendeki ayrık maç günü",
                           a["evren_mac_gunu"], roi.GATE_MIN_DAYS, birim="gun",
                           kaynak="roi.GATE_MIN_DAYS"))
    return satirlar


def metin_tablosu(satirlar: list[dict]) -> str:
    """monitor icin ASCII tablo — sonuc buyuklugu icermez (bkz. modul ilkesi 3)."""
    cikti = ["\n=== Kanit esikleri (on-kayitli; KAPI DEGIL, sayac) ==="]
    grup = None
    for s in satirlar:
        if s["grup"] != grup:
            grup = s["grup"]
            cikti.append(f"  [{ascii_katla(grup)}]")
        oran = f"%{100 * s['oran']:.0f}" if s["oran"] is not None else "   "
        durum = {"dolu": "DOLU", "bekliyor": "bekliyor",
                 "olculemedi": "olculemedi", "bilgi": "bilgi"}[s["durum"]]
        satir = (f"    {ascii_katla(s['ad']):<38s} "
                 f"{ascii_katla(s['metin']):<28s} {oran:>4s}  {durum}")
        if s["not"]:
            satir += f"  ({ascii_katla(s['not'])})"
        cikti.append(satir)
    cikti.append("  (esikler kodun donmus sabitlerinden okunur; dolmasi karar "
                 "DEGIL, ilgili protokolun kosulabilir hale geldigi anlamina gelir)")
    return "\n".join(cikti)
