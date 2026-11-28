"""Deger (value) analizi.

Her secim icin iki olasilik kaynagi birlestirilir:
- p_model : Dixon-Coles modelinin olasiligi (predictions tablosu)
- p_market: bahis sirketlerinin oranlarindan marj temizlenerek cikan konsensus.
  Sirket basina 1/oran toplami marji verir; (1/oran)/marj adil olasiliktir,
  sirketler arasi ortalama alinir.

p_est = blend * p_model + (1 - blend) * p_market

Piyasa cogu zaman modelden daha isabetlidir; blend < 1 tutmak asiri iddiali
model tahminlerini frenler. Deger: EV = p_est * en_iyi_oran - 1. Pozitif EV,
"bu oran, tahmini olasiliga gore fazla odiuyor" demektir.
"""

import csv
import os
import re
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from .model import model_name
from . import zaman

MIN_BOOKMAKERS = 3  # konsensus icin gereken asgari sirket sayisi
# Tek bahis icin sert kasa tavani (%1.25) — boyutlandirma Kelly/8'dir.
# 3. hakem turu testi (2026-07): Kelly/4'e gore MDD -%40 -> -%22, Sharpe
# yatay (1.05); buyume yarilanir ama en kotu senaryo yasanabilir olur.
KELLY_CAP = 0.0125

# Korner backtest kapisini gecen ligler (2026-07 taramasi): yalnizca bunlarda
# korner secimleri deger analizine/kuponlara girer; digerlerinde model bazi
# gecemedigi icin korner tahminleri panelde bilgi amacli kalir.
CORNER_VALUE_LEAGUES = {"I1", "SP1"}
# KART marketi lig kapisi (2026-09-06, Hakan "onerilenleri uygula"): yalniz M
# ureticisinin (kart_model.KART_M_LEAGUES) on-kayitli sinavi GECTIGI VE
# uretimde var olan ligler — P1 panel evreninde yok (eklenmesi ayri karar; o
# gun kumeye girer). Korner kapisiyla AYNI mekanik: fiyat tavani
# _tradeable'da, lig kapisi value_picks DataFrame suzgecinde. Kanit:
# raporlar/kart_model_sinavi_2026-09-06.md; akis protokolu
# raporlar/kart_sinav_protokolu_2026-09-06.md (KALIR -> bu kume BOSALTILIR).
KART_VALUE_LEAGUES = {"SP1", "F1"}

# ---- ROI backtesti kapilari (2022-25 kapanis oranlari, ~7.400 bahis) ----
# "2022-25" ORAN VERISININ araligidir (olculdu 2026-08-16: kapanis satirlari
# 2022-07-23 -> 2025-06-01), BAHISLERIN degil. Kapilarin turetildigi bahisler
# IKI sezondur — 2023-24 (6.103) + 2024-25 (8.927 kayit; shin varyantinda
# 7.401 bahis) — cunku roi.py:119 `seasons[2:]` her ligin ILK IKI sezonunu
# (2122+2223) test kumesinden cikarip yalniz EGITIME ayirir. Yani 2022-23
# sezonunun kapanis oranlari defterde VAR ama uzerine bahis oynanmaz.
# Ust sinir 2025-06-01, xgabora 'max' kolonunun kapsaminin bittigi yerdir.
# Not (2026-07): hakem onerisiyle sert oran esigi yerine surekli (sigmoid)
# stake cezasi denendi; s=0.10/0.15/0.25 varyantlarinin tumu ROI, buyume ve
# Sharpe'ta sert kapidan geride kaldi (negatif bolgeye bahis sizdiriyor),
# MDD'de kayda deger iyilesme yok. Sert kapilar veri geregi korundu.
# 1X2: yalnizca 2.00 alti oranlar tarihsel olarak pozitif (+%4 Kelly ROI);
# oran buyudukce ROI monoton kotulesir (7+ oranlarda -%35,6).
# KUYRUK SAYISI 2026-08-16'DA YENIDEN OLCULDU: bu satir "-%40" diyordu ve
# defterden yeniden uretilemedi (defter DEGISMEDI — data/roi_results.csv,
# 2026-07-24). Olculen, Kelly agirlikli (cumlenin "+%4 Kelly ROI" yarisiyla
# AYNI metrik): shin -%35,56 / proportional -%35,49 — iki devig varyanti
# birbirinden 0,07 puan farkli, yani sayi devig secimine duyarli DEGIL.
# Duz ROI ile olculurse -%33,75 / -%32,08 cikar; metrik karistirmamak icin
# yayimlanan deger KELLY'dir ve README'nin Shin cercevesine uyar.
# ASIL IDDIA (monoton kotulesme) HER IKI VARYANTTA DA KESIN DOGRULANDI:
#   <2.00 +%3,9 · 2.00-3.00 -%3,7 · 3.00-5.00 -%9,6 · 5.00-7.00 -%11,6
#   · 7.00+ -%35,6  (shin, duz ROI dilimleri)
# MAX_PRICE_1X2 DEGISTIRILMEDI.
# ht_1x2 (IY 1X2) 2026-08-08'de KAPATILDI (Codex MODEL-05, Hakan karari):
# ayrik IY oran gecmisi yok, kendi ROI kaniti hic uretilmedi — eski durum
# 1X2 sinirini "ihtiyaten" oduncluyordu, bu "kanitsiz market akisa
# giremez" ilkesiyle celisir. IY oranlari rutinde cekilmedigi icin fiili
# etki sifira yakindir; kapi ancak kapili ROI kanitiyla acilir.
# Alt/ust lig kapisi: lig adi ezberi degil, iki kriterli evrensel kural —
# (1) kalibrasyon becerisi: blend log-loss piyasa log-loss'undan dusuk
#     (model o ligde olculebilir bilgi katiyor),
# (2) kapili ROI kaniti pozitif.
# 2026-07 taramasi (roi-analiz): D1 ve F1 ROI'de pozitifti ama skill
# kriterini gecemedi (gecmis karliliklari sans/veri madenciligi isareti) —
# kapidan cikarildi. Kume, backtest-roi + roi-analiz ile yeniden uretilir.
# KG: tarihsel oran verisi yok — kanitlanana kadar kupon disi.
MAX_PRICE_1X2 = 2.0
MAX_PRICE_TOTALS = 2.5
# >>> BU KUMEYE SEZON SONU ZORUNLU YENIDEN ONAY BAGLI (MODEL-05, Hakan
# karari 2026-08-10) VE ON-KAYIT DONDURULMUSTUR: Y-09'un min-N esigine
# (roi.GATE_MIN_BETS/GATE_MIN_DAYS/GATE_MIN_MATCHES) ULASAMAYAN lig
# TOTALS_VALUE_LEAGUES'ten DUSER — "veri yok, o halde dokunmayalim"
# reflekesine kapi kapalidir (CLAUDE.md 2026-08-24 blogu; kanitin YOKLUGU
# kanit sayilmaz). Karar gununun GIRDISI de bugunden yazili: 7. inceleme
# gercek kapanis referansiyla olctu ve B1'in skill marji buyuk olcude
# eriyor, I1'in ISARETI DONUYOR. Sabiti kodda goren, yukumlulugu de
# gormeli — bu satirlar tam o yuzden burada. Karar araci hazir:
# `cli roi-analiz` her kosumda Y-09 tablosunu basar.
TOTALS_VALUE_LEAGUES = {"SP1", "I1", "B1"}

# Korner fiyat tavani (2026-08-16, Hakan karari; 6. bagimsiz inceleme P0-06).
# 2026-08-16'ya kadar korner dali KOSULSUZ True donuyordu: 1X2'de 2.00,
# alt/ust'te 2.50 tavan varken kornerde HIC tavan yoktu ve bu asimetri
# hicbir yerde gerekcelendirilmemisti — ustelik btts ve ht_1x2 tam da
# "kapili ROI kaniti yok" gerekcesiyle KAPALI.
#
# TAVAN IHTIYATIDIR, ROI'DEN TURETILMEMISTIR: kornerin kapili ROI kaniti
# YOKTUR (data/roi_results.csv market dagilimi {totals, 1x2} — korner 0
# satir; roi.live_gates yalniz 1x2/totals dali tasir). Kornerin dayanagi
# KALIBRASYON kanitidir (corners.evaluate log-loss + ex-post baz).
# Deger MAX_PRICE_TOTALS'tan TURETILIR cunku korner de bir alt/ust
# (sayim uzerine over/under) marketidir; kendi ROI kaniti gelene kadar
# ailesinin tavanini miras alir.
#
# NEDEN GEREKLI (olculdu 2026-08-16, gercek CornerModel fitiyle):
#   I1  (1.900 mac, 27 takim, 4.212 secim): adil fiyat 1,14-8,20, medyan 2,00
#   SP1 (1.900 mac, 26 takim, 3.900 secim): adil fiyat 1,16-7,08, medyan 2,00
# Yani korner, 1X2'de ROI'nin -%35,6'ya dustugu UZUN-IHTIMAL rejimine
# gercekten ulasiyor; tavansizlik bu kuyrugu sinirsiz aciyordu.
# Yazildigi gun (2026-08-16) etki sifirdi (odds'ta 0 korner satiri) ve
# koruma onleyiciydi; 2026-08-18'de korner AKISA BAGLANDI (Hakan karari:
# daily kapsamli kesif + kapanis cekimi, odds_api.corner_targets) — tavan
# artik fiilen calisan bir kapidir. Kapili ROI kaniti hala yok; bu akis
# tam da o kaniti ILERIYE DONUK biriktirmek icin acildi (tarihsel korner
# orani hicbir kaynakta yok, geriye donuk olculemez).
MAX_PRICE_CORNERS = MAX_PRICE_TOTALS
# Kart fiyat tavani (2026-09-06): kornerle AYNI aile devri — kartin kapili
# ROI kaniti yok (tarihsel kart orani hicbir kaynakta yok), dayanagi
# on-kayitli model sinavi (kalibrasyon); kendi kaniti gelene kadar alt/ust
# ailesinin tavanini miras alir. test_kart_akisi bu bagi kilitler.
MAX_PRICE_CARDS = MAX_PRICE_TOTALS

# EV tavani: model ile piyasa cok ayristiginda "firsat" degil, piyasanin
# bildigi ama modelin bilmedigi bilgi (sakatlik, rotasyon) vardir.
# Hakem tavsiyesi 2026-07.
#
# GEREKCE SAYILARI 2026-08-16'DA YENIDEN OLCULDU (6. bagimsiz inceleme
# sirasinda bulundu). Bu satir once "EV %20+ dilimi tarihsel olarak
# negatif (n=33, -%6.7); %15 tavani ~%5 bahsi eler, Kelly ROI'yi
# +%3.4 -> +%3.6 yapar" diyordu ve GUNCEL KAPILAR ALTINDA YENIDEN
# URETILMIYOR. Defter DEGISMEDI (data/roi_results.csv, 2026-07-24,
# 15.030 satir); degisen KAPILARDIR — o olcumden bu yana kapilar
# sikildi (ht_1x2 TRADEABLE'dan cikti, lig/fiyat kapilari guncellendi),
# yani ayni defter daha dar bir "gated" kumeye suzuluyor.
#
# BUGUN OLCULEN (roi.ev_bucket_table(roi.apply_gates(defter)), ceyrek Kelly):
#   12-15% : n=59  +%0.2
#   15-20% : n=33  -%3.6   <- tavanin HEMEN USTU, negatif
#   20%+   : n=16  +%9.2   <- POZITIF, ama n=16 gurultudur
# Yani "EV buyudukce kotulesir" deseni 20%'ye kadar duruyor ve tavani
# DESTEKLEYEN kanit artik 15-20% dilimidir. 20%+ dilimindeki pozitif
# isaret kapiyi GEVSETMEK icin gerekce DEGILDIR: n=16 ve projenin
# kurali "gevsetme ancak yeni kanitla". MAX_EV DEGISTIRILMEDI.
MAX_EV = 0.15

# Rutin akisin model agirligi. TEK KAYNAK: bugune kadar cli.py (kupon
# uretimi) ve app.py'nin Kupon Oner yollari 0.5'i LITERAL olarak
# tasiyordu; panel v2'nin Deger Analizi sayfasi kullaniciya blend'i
# degistirtiyor ve "rutinin kullandigi deger" ile "senin baktigin deger"
# ayrimini gosterebilmek icin bu sayiyi OKUMAK zorunda. Ucuncu bir kopya
# iki yuzeyi sessizce ayristirirdi (I-05 sinifi).
# DEGERI DEGISTIRMEK MODEL KARARIDIR: canli harman etiketi (model.py
# LIVE_XG_ALPHA) gibi yeni bir cift sinav ister — 0.5 kapili ROI kanit
# tabaninin agirligidir.
LIVE_BLEND = 0.5

# Oran tazelik kapisi (kod inceleme I-07, 2026-07-30): son cekim bu yastan
# eskiyse mac+market deger analizine HIC girmez. Cekim basarisiz olmus da
# (API kesintisi, kota) fiyat bayatlamissa o fiyattan EV hesabi yanilir;
# panel 36 saatte yalniz UYARIYORDU (app.data_status), secim kupon ve golge
# deftere yine girebiliyordu. Esik panelin bayat-veri bandiyla AYNIDIR (bir
# gunluk daily ritmi + kacirma payi). Kapi yalnizca SIKILASTIRIR; backtest
# kaniti gerektirmez, gevsetme yeni kanit ister (dokunulmaz ilke).
MAX_ODDS_AGE_H = 36.0

# DATA-02 (Codex P1; 2026-08-10): TAHMIN tazelik kapisi — I-07'nin simetrigi.
# value_picks tahmini yalniz model etiketiyle join'liyordu; daily'nin predict
# adimi duserse DUNKU tahmin bugunun taze oraniyla eslesebilirdi. Esik ayni
# ritimden (predict gunde bir kosar; 36 saat tek kacirilmis kosumu tolere
# eder, ikincisinde keser) ve kapi yalnizca SIKILASTIRIR.
MAX_PRED_AGE_H = 36.0

# Bahis akisina acik ligler (Hakan'in takip seti; butce damitmasi, kupon
# akisi ve kanit sayaclari bu TEK kaynagi kullanir). Backtest CSV'sinde aday
# ligler (D1/N1/P1/G1) de bulundugundan, CSV'den turetilen her uretim-kapili
# akis bu kumeyle SINIRLANMALIDIR (2. bagimsiz degerlendirici bulgusu,
# 2026-07-24). [2026-09-05'e kadar burada "1X2'de ayrica lig kapisi yok:
# canli akista oranlar zaten yalnizca bu ligler icin cekilir" yaziyordu —
# ORTUK kapiydi; izleme ligleri oran cekmeye baslayinca _tradeable'da ACIK
# kapiya cevrildi, asagida.]
ACTIVE_LEAGUES = ("T1", "E0", "SP1", "I1", "F1", "B1")

# IZLEME LIGLERI (2026-09-05, Hakan: "onerilenleri uygula" —
# raporlar/lig_genisletme_arastirmasi_2026-09-05.md §5-C). Uc katman
# ayrimi: (a) model + panel, (b) kanit (golge defter), (c) bahis akisi.
# Izleme ligi (a) ve (b)'dedir, (c)'de DEGILDIR: daily oranini ceker,
# tahmin uretir, deger analizi panelde gorunur, adaylar golge deftere
# yazilir; ama _tradeable her markette False doner — kupon, butce, N/CLV
# sayaclari ve yorunge/alt-totals arastirma cekimleri ona dokunmaz.
# Akisa alinmasi ayri Hakan karari + Y-09 GECER ister (dokunulmaz ilke).
# Nicin D1: veri zaten defterde (1.530 mac), odds-api anahtari tanimli,
# Nesine MBS=1, kickoff'lar kapanis penceresinde, Understat xG'si var.
# Kota: ~3 kredi/gun bulk + kapanis cekimleri (closing_targets DB'den
# kurar, lig suzmez) — kaba ~200-300 kredi/ay.
IZLEME_LEAGUES = ("D1",)
# daily/settle/ad-denetimi ve panel yuzeylerinin lig evreni: akis + izleme.
PANEL_LEAGUES = (*ACTIVE_LEAGUES, *IZLEME_LEAGUES)


def _tradeable(league: str, market: str, price: float, ev: float) -> bool:
    """Secim, ROI kapilarindan gecip kupon/bahis akisina girebilir mi?"""
    # LIG KAPISI (2026-09-05): ACTIVE_LEAGUES disindaki lig HICBIR markette
    # akisa giremez. Onceden ortuktu (oranlar yalniz aktif ligler icin
    # cekiliyordu); izleme ligleri oran cekince ACIK kapi oldu. Yalnizca
    # SIKILASTIRIR — aktif ligler icin davranis birebir ayni.
    if league not in ACTIVE_LEAGUES:
        return False
    if ev > MAX_EV:
        return False
    if market == "1x2":
        return price <= MAX_PRICE_1X2
    if market == "totals":
        return league in TOTALS_VALUE_LEAGUES and price <= MAX_PRICE_TOTALS
    if market == "corners":
        # LIG kapisi (CORNER_VALUE_LEAGUES) BU FONKSIYONDA DEGIL,
        # value_picks'in DataFrame suzgecinde uygulanir — dolayisiyla
        # _tradeable'i DOGRUDAN cagiran butce.py:61 lig kapisini gormez.
        # O eksen BILINCLI olarak burada birakildi (test_korner_lig_
        # kapisi_value_picks_icinde sozlesmeyi kilitliyor); bu satirin
        # ekledigi sey yalnizca FIYAT tavanidir.
        return price <= MAX_PRICE_CORNERS
    if market == "cards":
        # Korner dalinin ikizi: LIG kapisi value_picks'te (KART_VALUE_LEAGUES),
        # burada yalniz fiyat tavani. Uretici odds_sim.kart_model (2026-09-06).
        return price <= MAX_PRICE_CARDS
    return False  # btts ve digerleri: ROI kaniti yok


def gate_reason(league: str, market: str, price: float, ev: float) -> str:
    """Secim kapidan neden GECEMEDI? Gecenlerde bos string doner.

    `_tradeable` bugune kadar yalnizca True/False donduruyordu ve gerekce
    atiliyordu; panel "kupon disi" diyebiliyor ama NEDEN'ini soyleyemiyordu.
    Ikisi AYNI sabitleri okur, dolayisiyla ayrisamaz — tutarlilik testi
    tests/test_value.py'de kilitli.

    Metinler kullaniciya donuktur (DESIGN.md §13): ham alan adi gecmez.
    """
    if _tradeable(league, market, price, ev):
        return ""
    if league not in ACTIVE_LEAGUES:
        return ("İzleme ligi: model ve değer analizi panelde gösterilir, gölge "
                "deftere yazılır; bahis akışına kapalıdır (lig kapısından GEÇER "
                "kararı yok). Akış ligleri: " + ", ".join(ACTIVE_LEAGUES) + ".")
    if ev > MAX_EV:
        # SON CUMLE 2026-08-16'da duzeltildi: "EV %20+ dilimi tarihsel
        # olarak negatif" diyordu ve guncel kapilar altinda ARTIK DOGRU
        # DEGIL (n=16, +%9.2 — bkz. MAX_EV yanindaki olcum). Tavani
        # gercekten destekleyen dilim, tavanin hemen ustundeki 15-20%.
        return (f"EV tavanı %{MAX_EV * 100:.0f} aşıldı — bu kadar büyük "
                "ayrışma çoğu zaman fırsat değil, piyasanın bildiği ama "
                "modelin bilmediği bilgidir (sakatlık, rotasyon). Kapılı "
                "akışta tavanın hemen üstündeki %15-20 dilimi tarihsel "
                "olarak negatif (−%3,6).")
    if market == "1x2":
        return (f"Maç sonucu kapısı: yalnız {MAX_PRICE_1X2:.2f} altı oranlar "
                "kupona girer. Oran büyüdükçe backtest ROI'si monoton "
                "kötüleşiyor (7+ oranlarda −%35,6).")
    if market == "ht_1x2":
        return ("İlk yarı için ayrık tarihsel oran verisi ve kapılı ROI "
                "kanıtı yok — kanıtlanana kadar kupon dışıdır.")
    if market == "totals":
        if league not in TOTALS_VALUE_LEAGUES:
            return ("Alt/üst kapısı: bu ligde model ölçülebilir beceri "
                    "gösteremedi. Kapıyı geçen ligler: "
                    + ", ".join(sorted(TOTALS_VALUE_LEAGUES)) + ".")
        return (f"Alt/üst kapısı: yalnız {MAX_PRICE_TOTALS:.2f} altı oranlar "
                "kupona girer.")
    if market == "corners":
        return (f"Korner kapısı: yalnız {MAX_PRICE_CORNERS:.2f} altı oranlar "
                "kupona girer. Kornerin kapılı ROI kanıtı yok (dayanağı "
                "kalibrasyon); tavan, alt/üst ailesinden ihtiyaten "
                "devralındı — uzun ihtimallerde ROI tarihsel olarak "
                "keskin kötüleşiyor.")
    if market == "cards":
        return (f"Kart kapısı: yalnız {MAX_PRICE_CARDS:.2f} altı oranlar "
                "kupona girer. Kartın kapılı ROI kanıtı yok (dayanağı "
                "ön-kayıtlı model sınavı); tavan, alt/üst ailesinden "
                "ihtiyaten devralındı.")
    if market == "btts":
        return ("Karşılıklı gol için tarihsel oran verisi yok — kapılı ROI "
                "kanıtı üretilemedi, kanıtlanana kadar kupon dışı.")
    return ("Bu market için backtest kanıtı yok; kanıtlanana kadar kupon "
            "dışıdır.")


# value_picks cikti kolonlari — bos sonucta da cerceve bu kolonlarla doner
PICK_COLUMNS = ["match_id", "league", "date", "match", "market", "outcome",
                "p_model", "p_market", "p_est", "price", "bookmaker",
                "odds_age_h", "ev", "kelly8", "tradeable"]


def _line_of(outcome: str) -> str:
    """Alt/ust marketlerinde cizgiyi ayirir: 'over9.5' -> '9.5' (1x2 icin '')."""
    m = re.fullmatch(r"(over|under)([0-9.]+)", outcome)
    return m.group(2) if m else ""


def drop_started(picks: pd.DataFrame, now=None) -> pd.DataFrame:
    """Kickoff'u gecmis satirlari dusurur (Codex RISK-01, gosterim ayagi).

    value_picks'in SQL kickoff filtresi TARAMA aninda gecerlidir; panel
    sonucu ~1 saat onbellekte tutar ve mac o pencerede baslayabilir. Bu
    suzgec HER gosterimde yeniden uygulanir. Asil savunma kayit sinirinda
    (coupon._assert_playable); bu katman bayat karti kullanicidan saklar.
    """
    if picks.empty or "date" not in picks.columns:
        return picks
    now = now or pd.Timestamp.now(tz="UTC")
    dates = pd.to_datetime(picks["date"], utc=True, errors="coerce")
    return picks[dates > now]


def shin_probs(prices) -> np.ndarray:
    """Shin (1993) metoduyla marj temizleme.

    Orantisal yontem ((1/oran)/toplam) marji tum seçimlere esit dagitir; oysa
    sirketler surprizlere cok daha yuksek marj uygular (favori-longshot
    yanliligi). Shin, marjin z parametresiyle iceriden bilgi payini modeller:
    dusuk olasilikli seçimlerin gercek olasiligi orantisal yonteme gore
    kuculur, favorilerinki buyur — sahte EV uretimi engellenir.
    """
    pi = 1.0 / np.asarray(prices, dtype=float)
    total = pi.sum()
    if len(pi) < 2 or total <= 1.0:
        return pi / total

    def implied(z):
        return (np.sqrt(z * z + 4 * (1 - z) * pi * pi / total) - z) / (2 * (1 - z))

    try:
        z = brentq(lambda z: implied(z).sum() - 1.0, 0.0, 0.4, xtol=1e-10)
        return implied(z)
    except ValueError:  # cozum bulunamazsa orantisala dus
        return pi / total


def _canonical_outcomes(market: str, line: str) -> set[str] | None:
    """Marketin KANONIK sonuc kumesi (DATA-01). None = sekli taninmayan grup.

    Konsensus bugune kadar beklenen kumeyi GOZLEMDEN turetiyordu; tum
    sirketler ayni outcome'u kacirirsa (ortak parser regresyonu — hepsini
    ayni bicimde vurur) eksik kume uzerinden normalize edilir ve p_market
    sisirilirdi; tek-sonuclu dejenerede p_market=1.0'a dayanir. Ilimli
    bozulma (3 sonuclu marketin 2'ye inmesi) EV tavanina takilmayabilirdi.
    Sekli tutmayan grup secim uretmez; karsilastirma ESITLIKTIR — eksik de
    fazla/taninmayan outcome da reddedilir (fail-closed).
    """
    if market in ("1x2", "ht_1x2"):
        return {"H", "D", "A"} if not line else None
    if market == "btts":
        return {"yes", "no"} if not line else None
    if market in ("totals", "corners", "cards"):
        return {f"over{line}", f"under{line}"} if line else None
    return None


def _korner_bolgeleri() -> str:
    """Korner cekiminin SU ANKI bolge yapilandirmasi (odds_api tek kaynak).

    Lazy import: value modul duzeyinde odds_api'ye bagimli DEGILDIR ve
    oyle kalmali (panel/backtest yollari onu import etmeden kullanir).
    """
    from .odds_api import CORNER_REGIONS

    return str(CORNER_REGIONS)


def _tam_kume_devigleri(group: pd.DataFrame) -> list[pd.Series]:
    """Grubun TUM sonuclarini fiyatlayan her buro icin Shin-devig olasilik
    serisi. Kismi kume fiyatlayan buro DUSER — konsensuse girecek buro
    sayisi (MIN_BOOKMAKERS ile kiyaslanan sayi) bu listenin uzunlugudur.

    TEK KAYNAK: `_market_consensus` bunu kullanir, korner pin defteri de
    `n_tam_kume` kolonunu bundan yazar. Ayri sayilsalardi defterdeki sayi
    ile kapinin okudugu sayi SESSIZCE ayrisabilirdi — ve defterin isi tam
    da o kapiyi degerlendirmek oldugu icin bu ayrisma sinavi degersiz
    kilardi (2026-09-01, korner sinav protokolu on-sarti).
    """
    outcomes = sorted(group["outcome"].unique())
    fair_probs = []
    for _, book in group.groupby("bookmaker"):
        book = book.drop_duplicates("outcome").set_index("outcome")
        if len(book) != len(outcomes):
            continue
        prices = book.loc[outcomes, "price"].to_numpy()
        fair_probs.append(pd.Series(shin_probs(prices), index=outcomes))
    return fair_probs


def _market_consensus(group: pd.DataFrame) -> dict | None:
    """Tek mac + tek market icin: {outcome: (p_market, best_price, best_bookmaker)}.

    group kolonlari: bookmaker, outcome, price. Yalnizca tum secimleri
    fiyatlayan sirketler konsensusa girer; sirket basina marj Shin metoduyla
    temizlenir.
    """
    outcomes = sorted(group["outcome"].unique())
    fair_probs = _tam_kume_devigleri(group)
    if len(fair_probs) < MIN_BOOKMAKERS:
        return None
    consensus = pd.concat(fair_probs, axis=1).mean(axis=1)

    result = {}
    for outcome in outcomes:
        rows = group[group["outcome"] == outcome]
        best = rows.loc[rows["price"].idxmax()]
        result[outcome] = (float(consensus[outcome]), float(best["price"]),
                           str(best["bookmaker"]))
    return result


# LOO PARALEL OLCUM DEFTERI (2026-08-21, Hakan karari — 8. dis belge M2 /
# degerlendirme §3d). Karar akisina SIFIR etki: value_picks'in donusu,
# kapilar ve EV DEGISMEZ — yalniz daily taramasi iki konsensusu yan yana
# data/loo_olcum.csv'ye yazar. Soru ancak ILERIYE DONUK olculebilir
# ("LOO'ya gecilseydi ne degisirdi"): kanonik defter buro-bazli fiyat
# tasimadigi icin geriye donuk sinav KURULAMAZ (olculdu). Yon serhi
# kayitli: en-iyi-fiyat burosu cikarilinca p_market YUKSELIR -> EV buyur
# = GEVSEME; olcum tam da bu buyumenin gercek dagilimini biriktirir.
# Toplanan satirlar min_ev suzgecinden ONCEKI tum konsensus satirlaridir —
# LOO'nun ACACAGI yeni adaylar da gorunsun (esik-gecenlerle sinirlansa
# soru yarim kalirdi). Panel taramalari parametresiz — etkilenmez.
LOO_OLCUM_DOSYA = "loo_olcum.csv"


def _market_consensus_loo(group: pd.DataFrame) -> dict | None:
    """LOO konsensus: outcome'un EN IYI fiyatini veren buro HARIC.

    Donus {outcome: (p_loo | None, n_kalan)}; en-iyi buro cikarildiktan
    sonra kalan tam-kumeli katkici MIN_BOOKMAKERS'in altina duserse o
    outcome icin p_loo None'dur (8. belgenin ">=3 baska katkici yoksa
    fail-closed" adayi — orani da bu defterle olculur). En iyi buro
    tam-kume disindaysa (yalniz tek outcome fiyatlamis) zaten konsensuste
    yoktur; cikarma no-op olur ve p_loo == p_market cikar.
    """
    outcomes = sorted(group["outcome"].unique())
    fair: dict[str, pd.Series] = {}
    for name, book in group.groupby("bookmaker"):
        book = book.drop_duplicates("outcome").set_index("outcome")
        if len(book) != len(outcomes):
            continue
        prices = book.loc[outcomes, "price"].to_numpy()
        fair[str(name)] = pd.Series(shin_probs(prices), index=outcomes)
    if len(fair) < MIN_BOOKMAKERS:
        return None
    # None dali ilk atanirsa mypy tuple[None, int] cikarir (H4 kalibi)
    result: dict[str, tuple[float | None, int]] = {}
    for outcome in outcomes:
        rows = group[group["outcome"] == outcome]
        best_book = str(rows.loc[rows["price"].idxmax()]["bookmaker"])
        kalan = [s for n, s in fair.items() if n != best_book]
        if len(kalan) < MIN_BOOKMAKERS:
            result[outcome] = (None, len(kalan))
        else:
            result[outcome] = (
                float(pd.concat(kalan, axis=1).mean(axis=1)[outcome]),
                len(kalan))
    return result


def _defter_oku(hedef: Path) -> tuple[list[str], list[list[str]]] | None:
    """(baslik, veri) doner; dosya bicimce TUTARSIZSA None.

    Tutarsiz = bir veri satirinin alan sayisi baslikla uyusmuyor. O hale
    dusmus bir defter zaten tahmin edilemez (ornegin bu kusurun daha once
    atesledigi bir dosya): alan tasima ilk N alani okuyup fazlasini SESSIZCE
    atardi. Tahmin yerine yana alma dogru davranistir.
    """
    with hedef.open(newline="", encoding="utf-8") as f:
        satirlar = list(csv.reader(f))
    if not satirlar:
        return None
    baslik, veri = satirlar[0], satirlar[1:]
    if any(len(r) != len(baslik) for r in veri):
        return None
    return baslik, veri


def _defter_goc(hedef: Path, baslik: list[str], veri: list[list[str]],
                kolonlar: list[str], damga: str) -> None:
    """Defteri yeni kolon duzenine ATOMIK hizalar; eklenenler BOS kalir.

    Degerler pandas'tan GECIRILMEZ (float yeniden bicimlenmesin) — saf csv
    alan tasima. Once yedek, sonra gecici dosya + os.replace; izin korunur.
    """
    shutil.copy2(hedef, hedef.with_name(f"{hedef.name}.bak-sema-{damga}"))
    idx = {c: i for i, c in enumerate(baslik)}
    gecici = hedef.with_name(f"{hedef.name}.tmp-sema")
    with gecici.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(kolonlar)
        for r in veri:
            w.writerow([r[idx[c]] if c in idx else "" for c in kolonlar])
        f.flush()
        os.fsync(f.fileno())
    shutil.copymode(hedef, gecici)
    os.replace(gecici, hedef)


def _defter_yaz(hedef: Path, df: pd.DataFrame) -> int:
    """Append-only olcum defterine SEMA-GUVENLI yazim.

    2026-09-02'de canli defterde bulunan kusurun kalici cozumu. Eski hal
    `to_csv(mode="a", header=not hedef.exists())` idi: dosya MEVCUTKEN
    baslik asla yenilenmez, dolayisiyla defterin kolonlari buyudugunde
    (korner pin defterine `430aa91` ile alti kolon eklendi) yeni satirlar
    ESKI baslik altina DAHA GENIS dusuyor ve dosya butun olarak
    ayristirilamaz hale geliyordu (`pd.read_csv` -> ParserError).
    Bozulma SESSIZDI: yazim basarili gorunur, hata ancak defteri OKUYAN
    taraf (arastirma/korner_sinavi.py:70) kosunca patlar — yani defterin
    var olma sebebi olan sinav gunune kadar gorunmez.

    Dort dal, dordu de testli:
      1. dosya yok        -> baslikla yaz
      2. baslik AYNI      -> duz append (gunluk yol, davranis DEGISMEDI)
      3. baslik ALT KUME  -> yerinde goc: eski satirlar yeni semaya
                             hizalanir, EKLENEN KOLONLAR BOS kalir (deger
                             uydurulmaz), sonra append
      4. kolon KAYBOLDU
         ya da dosya
         bicimce tutarsiz -> tahmin YOK: eski defter `.bak-sema-<damga>`
                             olarak korunur, yeni defter temiz baslikla
                             acilir

    3. dalin "bos birak" karari bilinclidir: korner sinav protokolu evreni
    tam olarak `n_tam_kume` DOLU satirlar diye tanimlar, yani gocurulen
    eski satirlar evrenin DISINDA kalmaya devam eder ve "defter
    donduruldugunda evren BOSTU" olgusal kaniti bozulmaz.
    4. dal SILMEZ ve BIRLESTIRMEZ: kolon kaybolmasi bir sema HATASI
    olabilir (anahtar yanlislikla yeniden adlandirildi) ve otomatik
    birlestirme o halde YANLIS kolona yazardi.
    2. disindaki her dal SERH/UYARI basar — sessiz sema degisikligi yoktur.
    """
    hedef.parent.mkdir(parents=True, exist_ok=True)
    kolonlar = [str(c) for c in df.columns]
    if not hedef.exists():
        df.to_csv(hedef, mode="a", header=True, index=False)
        return len(df)

    okunan = _defter_oku(hedef)
    if okunan is not None and okunan[0] == kolonlar:
        df.to_csv(hedef, mode="a", header=False, index=False)
        return len(df)

    damga = zaman.utc_now_iso().replace("-", "").replace(":", "").replace("Z", "")
    if okunan is not None and set(okunan[0]) <= set(kolonlar):
        eklenen = [c for c in kolonlar if c not in okunan[0]]
        _defter_goc(hedef, okunan[0], okunan[1], kolonlar, damga)
        print(f"  SERH — {hedef.name}: defter semasi buyudu "
              f"({len(okunan[0])} -> {len(kolonlar)} kolon), {len(okunan[1])} "
              f"eski satir yeni semaya gocuruldu; eklenen kolonlar BOS "
              f"birakildi: {eklenen}")
        df.to_csv(hedef, mode="a", header=False, index=False)
        return len(df)

    yedek = hedef.with_name(f"{hedef.name}.bak-sema-{damga}")
    shutil.move(str(hedef), str(yedek))
    if okunan is None:
        neden = "dosya bicimce tutarsiz (satir alan sayisi baslikla uyusmuyor)"
    else:
        neden = f"semadan kolon KAYBOLDU: {[c for c in okunan[0] if c not in kolonlar]}"
    print(f"  UYARI — {hedef.name}: {neden}. Eski defter {yedek.name} olarak "
          f"KORUNDU (silinmedi), yeni defter temiz baslikla acildi. Bu bir "
          f"sema HATASI olabilir — kontrol edin.")
    df.to_csv(hedef, mode="a", header=True, index=False)
    return len(df)


def loo_yaz(satirlar: list[dict], yol=None) -> int:
    """LOO olcum satirlarini append-only CSV defterine yazar.

    Damga kosum basina ortaktir (utc_now_iso); bos liste sessiz 0 doner.
    Varsayilan hedef data/loo_olcum.csv — DB semasina BILEREK dokunulmaz
    (gecici arastirma olcumu; karar verilince ya kapanir ya kalicilasir,
    migration acmak agir olurdu).
    """
    if not satirlar:
        return 0
    from . import db

    hedef = Path(yol) if yol else db.DB_PATH.parent / LOO_OLCUM_DOSYA
    df = pd.DataFrame(satirlar)
    df.insert(0, "recorded_at", zaman.utc_now_iso())
    return _defter_yaz(hedef, df)


# KORNER TEK-BURO (PINNACLE-REFERANS) PARALEL OLCUM DEFTERI (2026-08-28,
# Hakan karari). Acilis gerekcesi o gunun sondasiydi: egzotik marketlerde
# buro derinligi 2 (EPL Crystal Palace-Man City, kickoff-4h: yalniz
# pinnacle + mybookieag) ve "saglayici geneli" sanilmisti — MIN_BOOKMAKERS=3
# altinda korner yapisal olarak aday uretemiyordu.
# >>> O HUKMUN OLCUMU 2026-08-31'DE DEGISTI: sonda da tum kod yollari da
# regions=eu ile kosuyormus; bes bolgeyle (odds_api.CORNER_REGIONS) korner
# 11 buro olctu — duvar saglayici degil BOLGE SABITIYDI ve konsensus artik
# kurulabilir. DEFTER YINE DE YASAR: sorusu "tek buroya indirilseydi ne
# acilirdi"dan "Pinnacle-referans ile cok-buro konsensusu yan yana ne
# soyluyor"a genisler (konsensus_kuruldu kolonu tam bunu olcuyordu) ve
# korner sinavinin girdisi olmaya devam eder.
# >>> PROTOKOL ARTIK VAR (2026-09-01 aksami):
# raporlar/korner_sinav_protokolu_2026-09-01.md — DONDURULMUS, cipa
# commit 430aa91bf8, betigi arastirma/korner_sinavi.py. Sabah yazilan
# "ON-KAYITLI korner sinavi DENMEZ, oyle bir protokol YOK" serhi o gun
# DOGRUYDU ve ayni gun kapatildi: belge, sinav evrenine ait TEK BIR
# SATIR bile gorulmeden yazildi (ilk bes bolgeli cekim 09-03).
# Esikler baska belgelerin DONMUS sabitlerinden devralindi (Y-09 min-N
# ucluSU, monitor.clv_gate, ileri_donem_sinavi.DELTA_ROI); 2026-09-01
# bolge raporunun 15 hucrelik Pinnacle<->konsensus kiyasi ve 7 Agustos
# maci evrenin DISINDADIR. Esik dolunca yapilacak sey artik bellidir:
# arastirma/korner_sinavi.py'yi TEK KEZ kosmak. Karar akisina
# etkisi degismedi: value_picks donusu, kapilar, EV bu defterle DEGISMEZ;
# daily taramasi korner gruplarini data/korner_pin_olcum.csv'ye yazar,
# nesine.korner_fiyatla icra kolonlarini (oran + MBS) doldurur. Kapi
# degisikligi ancak bu defterle ve ON-KAYITLI sinavla verilir.
KORNER_PIN_DOSYA = "korner_pin_olcum.csv"
# Kart pin defteri (2026-09-06): korner defterinin IKIZI, ayni kolonlar, ayri
# dosya. Kart sinav protokolunun P1 on-sarti — defter alti kolonla DOGAR
# (n_tam_kume dolu satirlar evrendir). value_picks kart satirlarini AYNI
# pin_topla listesine market alaniyla yazar; daily markete gore boler.
KART_PIN_DOSYA = "kart_pin_olcum.csv"
PIN_BOOKMAKER = "pinnacle"


def _market_consensus_pin(group: pd.DataFrame) -> dict[str, float] | None:
    """Tek-buro referans konsensus: YALNIZ PIN_BOOKMAKER'in fiyatlarindan
    Shin devig. Buro grubun TAM sonuc kumesini fiyatlamamissa None —
    kismi kumeden olasilik uydurulmaz (fail-closed; grup _canonical_outcomes
    kapisindan gecmis olsa bile buro kendi kumesini eksik birakabilir).
    """
    outcomes = sorted(group["outcome"].unique())
    book = group[group["bookmaker"] == PIN_BOOKMAKER]
    book = book.drop_duplicates("outcome").set_index("outcome")
    if len(book) != len(outcomes):
        return None
    probs = shin_probs(book.loc[outcomes, "price"].to_numpy())
    return {o: float(p) for o, p in zip(outcomes, probs)}


def kart_pin_yaz(satirlar: list[dict], yol=None) -> int:
    """Kart pin olcum satirlarini append-only CSV defterine yazar
    (korner_pin_yaz ikizi; yalniz market='cards' satirlari)."""
    satirlar = [r for r in satirlar if r.get("market") == "cards"]
    if not satirlar:
        return 0
    from . import db

    hedef = Path(yol) if yol else db.DB_PATH.parent / KART_PIN_DOSYA
    df = pd.DataFrame(satirlar)
    df.insert(0, "recorded_at", zaman.utc_now_iso())
    return _defter_yaz(hedef, df)


def korner_pin_yaz(satirlar: list[dict], yol=None) -> int:
    """Korner pin olcum satirlarini append-only CSV defterine yazar.

    loo_yaz'in kardesi: damga kosum basina ortak, bos liste sessiz 0,
    DB semasina BILEREK dokunulmaz (gecici arastirma olcumu).
    """
    satirlar = [r for r in satirlar if r.get("market", "corners") == "corners"]
    if not satirlar:
        return 0
    from . import db

    hedef = Path(yol) if yol else db.DB_PATH.parent / KORNER_PIN_DOSYA
    df = pd.DataFrame(satirlar)
    df.insert(0, "recorded_at", zaman.utc_now_iso())
    return _defter_yaz(hedef, df)


# ALTERNATE TOTALS MODEL DEFTERI (2026-09-03; alt totals sinav protokolunun
# on-sarti P1 — raporlar/alt_totals_sinav_protokolu_2026-09-03.md).
# Merdiven (odds.market='alt_totals') piyasanin toplam-gol dagilimidir;
# karsilastirilacak sey modelin AYNI ANDAKI toplam-gol dagilimidir ve o
# hicbir yerde saklanmiyordu — `predictions` yalniz over/under2.5 tasir ve
# lambda/rho yazmaz; sonradan yeniden fit etmek (walk-forward) hem pahali
# hem de canli modelin o gunku egitim kesitini birebir vermez. Korner pin
# defterinin alti kolonu gibi (430aa91) bu defter de ILK sinav satirlari
# dogmadan ONCE acildi ki evren "kolon dogumuyla" cizilebilsin.
# Satir = macin CANLI (harman) skor matrisinden turetilen toplam-gol
# marjinali: p_total_0..p_total_9 + p_total_10p (>=10). Bu 11 sayi her
# yarim/tam cizgi icin P(toplam>k) ve P(toplam=k) verir — tam cizginin
# push'u dahil. lambda_home/away/w bilgi kolonlaridir. predictions'a
# 'alt_totals' YAZILMAZ (yapisal kapalilik kilidi test_alt_totals.py'de).
ALT_TOTALS_MODEL_DOSYA = "alt_totals_model.csv"


def alt_totals_model_yaz(satirlar: list[dict], yol=None) -> int:
    """Alt-totals model defterine append-only, sema-guvenli yazim (loo_yaz
    kardesi): damga kosum basina ortak, bos liste sessiz 0."""
    if not satirlar:
        return 0
    from . import db

    hedef = Path(yol) if yol else db.DB_PATH.parent / ALT_TOTALS_MODEL_DOSYA
    df = pd.DataFrame(satirlar)
    df.insert(0, "recorded_at", zaman.utc_now_iso())
    return _defter_yaz(hedef, df)


def value_picks(conn, league: str, blend: float = 0.5, min_ev: float = 0.0,
                model: str | None = None,
                include_fallback: bool = False,
                loo_topla: list | None = None,
                pin_topla: list | None = None) -> pd.DataFrame:
    """Ligdeki yaklasan maclar icin secim listesi. EV'ye gore sirali.

    model verilmezse ligin ayarli xi'sinden turetilen guncel etiket kullanilir
    (sabit ad, lig bazli xi ile uyumsuz kaliyordu). Varsayilan guc atanmis
    (gecmis verisi olmayan) takim iceren maclar guvenilmez oldugu icin
    varsayilan olarak dislanir.
    """
    if model is None:
        model = model_name(league)
    # kickoff'u gecmis mac aday olamaz (O-03): baslamis-ama-durumu-guncel-
    # olmayan mac bayat sabah oraniyla deger/kupon akisina sizmasin
    df = pd.read_sql_query(
        """SELECT m.id AS match_id, m.match_date, m.home_team, m.away_team,
                  o.bookmaker, o.market, o.outcome, o.price, o.fetched_at,
                  p.prob AS p_model, p.fallback, p.created_at AS pred_at
           FROM matches m
           JOIN odds o ON o.match_id = m.id AND o.fetched_at != 'closing'
           JOIN predictions p ON p.match_id = m.id
                AND p.market = o.market AND p.outcome = o.outcome AND p.model = ?
           WHERE m.league = ? AND m.status = 'scheduled'
                 AND datetime(m.match_date) > datetime('now')""",
        conn, params=(model, league),
    )
    if df.empty:  # bos donuste de kolon sozlesmesi PICK_COLUMNS'tur
        return pd.DataFrame(columns=PICK_COLUMNS)
    if league not in CORNER_VALUE_LEAGUES:
        n_corner = (df["market"] == "corners").sum()
        if n_corner:
            print(f"  ({league}: korner marketi deger analizine kapali — "
                  f"backtest kapisini gecemedi; {n_corner} satir dislandi)")
            df = df[df["market"] != "corners"]
    if league not in KART_VALUE_LEAGUES:
        n_kart = (df["market"] == "cards").sum()
        if n_kart:
            print(f"  ({league}: kart marketi deger analizine kapali — "
                  f"model sinavini gecmedi ya da uretimde degil; {n_kart} satir dislandi)")
            df = df[df["market"] != "cards"]
    if not include_fallback:
        excluded = df[df["fallback"] == 1]
        if not excluded.empty:
            for match in sorted(set(excluded["home_team"] + " - " + excluded["away_team"])):
                print(f"  ({league}: '{match}' dislandi — takim gecmis verisi yok, "
                      f"model tahmini guvenilmez)")
            df = df[df["fallback"] == 0]
    if df.empty:
        return pd.DataFrame(columns=PICK_COLUMNS)

    picks = []
    stale_ages = []
    stale_preds = []
    sekil_bozuk = []
    now = pd.Timestamp.now(tz="UTC")
    for (match_id, market), mgroup in df.groupby(["match_id", "market"]):
        # her mac+market icin en guncel oran cekimi; alt/ust marketlerinde
        # konsensus cizgi (point) bazinda kurulur — 9.5 ile 10.5 karismaz
        latest = mgroup["fetched_at"].max()
        age_h = (now - pd.to_datetime(latest, utc=True)).total_seconds() / 3600.0
        if age_h > MAX_ODDS_AGE_H:  # tazelik kapisi (I-07)
            stale_ages.append(age_h)
            continue
        # tahmin de taze olmali (DATA-02): EN ESKI outcome satiri esigi
        # asarsa market BUTUNUYLE duser — kismi/yarim uretimle fis kesilmez
        pred_age_h = (now - pd.to_datetime(mgroup["pred_at"], utc=True).min()
                      ).total_seconds() / 3600.0
        if pred_age_h > MAX_PRED_AGE_H:
            stale_preds.append(pred_age_h)
            continue
        mgroup = mgroup[mgroup["fetched_at"] == latest]
        for line, group in mgroup.groupby(mgroup["outcome"].map(_line_of)):
            # kanonik sekil kapisi (DATA-01): gozlenen kume marketin bilinen
            # kumesine ESIT degilse konsensus hic kurulmaz
            beklenen = _canonical_outcomes(market, str(line))
            if beklenen is None or set(group["outcome"].unique()) != beklenen:
                sekil_bozuk.append(market + (f"/{line}" if line else ""))
                continue
            consensus = _market_consensus(group)
            if pin_topla is not None and market in ("corners", "cards"):
                # tek-buro paralel olcumu: konsensus KURULAMASA da satir
                # yazilir (bu, regions=eu doneminin gercek durumuydu —
                # 1-2 buro; 2026-08-31'den beri bes bolgeyle konsensus
                # KURULABILIYOR, yani bu dal artik istisna, kural degil);
                # kuruldugu gun de yazilir ki iki konsensus kiyaslanabilsin
                pin_cons = _market_consensus_pin(group)
                # COK-BURO tarafi da AYNI SATIRA yazilir (2026-09-01).
                # Bugune kadar defter yalnizca `konsensus_kuruldu` (bool)
                # tasiyordu; olasiligin KENDISI yoktu, yani "tek-buro pin
                # referansi ile cok-buro konsensusu AYRISIYOR MU" sorusu —
                # defterin var olma sebebi — OLCULEMIYORDU. Kolonlar ilk
                # bes-bolgeli satirlar dogmadan ONCE eklendi ki sinav
                # on-kayitli kalsin (ilk bes-bolgeli cekim 09-03 SP1).
                # Karar akisina etki SIFIR: bunlar yalnizca CSV kolonu.
                n_tam = len(_tam_kume_devigleri(group))
                pinfo = group.iloc[0]
                for outcome in sorted(group["outcome"].unique()):
                    rows = group[group["outcome"] == outcome]
                    best = rows.loc[rows["price"].idxmax()]
                    p_model_pin = float(rows["p_model"].iloc[0])
                    p_pin = pin_cons.get(outcome) if pin_cons else None
                    ev_pin = ((blend * p_model_pin + (1 - blend) * p_pin)
                              * float(best["price"]) - 1
                              ) if p_pin is not None else None
                    # Cok-buro esdegerleri: AYNI en iyi fiyattan, AYNI
                    # harman agirligiyla — iki EV ancak boyle kiyaslanabilir.
                    p_market_cok = (float(consensus[outcome][0])
                                    if consensus else None)
                    ev_cok = ((blend * p_model_pin
                               + (1 - blend) * p_market_cok)
                              * float(best["price"]) - 1
                              ) if p_market_cok is not None else None
                    pin_fiyatlar = rows[rows["bookmaker"] == PIN_BOOKMAKER]
                    pin_topla.append({
                        "match_id": match_id, "league": league,
                        "kickoff": str(pinfo["match_date"]),
                        "home": str(pinfo["home_team"]),
                        "away": str(pinfo["away_team"]),
                        "market": market, "line": str(line),
                        "outcome": outcome,
                        "p_model": p_model_pin, "p_pin": p_pin,
                        "price": float(best["price"]),
                        "bookmaker": str(best["bookmaker"]),
                        "price_pin": (float(pin_fiyatlar["price"].iloc[0])
                                      if not pin_fiyatlar.empty else None),
                        "n_bookmakers": int(group["bookmaker"].nunique()),
                        # n_bookmakers grubu FIYATLAYAN her buroyu sayar;
                        # n_tam_kume ise kapinin okudugu sayidir (TUM
                        # sonuclari fiyatlayanlar, MIN_BOOKMAKERS ile
                        # kiyaslanan). Ikisi ayrisir ve fark tam da
                        # "konsensus neden kurulmadi" sorusunun cevabidir.
                        "n_tam_kume": n_tam,
                        # REJIM KIMLIGI: defter kendini anlatsin diye
                        # cekim bolgeleri ve oran yasi satira yazilir.
                        # SERH: `cekim_bolgeleri` TARAMA ANININ
                        # yapilandirmasidir, o satiri ureten cekimin degil
                        # (ikisi daily'de ayni kosumdadir ama sabit
                        # degisirse arada bir gun kayabilir). Sinav
                        # evrenini rejim degisikliginde ikiye bolmek icin
                        # gerekli — `au` dusurulurse ARZ kademesi ayri
                        # raporlanmak zorunda.
                        "cekim_bolgeleri": _korner_bolgeleri(),
                        "odds_age_h": round(float(age_h), 3),
                        "konsensus_kuruldu": consensus is not None,
                        "p_market": p_market_cok,
                        "ev": ev_cok,
                        "tradeable": (
                            bool(_tradeable(league, market,
                                            float(best["price"]), ev_cok))
                            if ev_cok is not None else None),
                        "ev_pin": ev_pin,
                        "tradeable_pin": bool(
                            ev_pin is not None
                            and _tradeable(league, market,
                                           float(best["price"]), ev_pin)),
                        "nesine_oran": None, "nesine_mbs": None,
                        "nesine_durum": None,
                    })
            if consensus is None:
                continue
            loo_cons = (_market_consensus_loo(group)
                        if loo_topla is not None else None)
            info = group.iloc[0]
            for outcome, (p_market, best_price, bookmaker) in consensus.items():
                p_model = float(group[group["outcome"] == outcome]["p_model"].iloc[0])
                p_est = blend * p_model + (1 - blend) * p_market
                ev = p_est * best_price - 1
                b = best_price - 1
                kelly = max(0.0, (p_est * b - (1 - p_est)) / b) if b > 0 else 0.0
                kelly = min(kelly, 8 * KELLY_CAP)  # sekizde biri tavani asmasin
                picks.append({
                    "match_id": match_id, "league": league,
                    "date": str(info["match_date"])[:16],
                    "match": f"{info['home_team']} - {info['away_team']}",
                    "market": market, "outcome": outcome,
                    "p_model": p_model, "p_market": p_market, "p_est": p_est,
                    "price": best_price, "bookmaker": bookmaker,
                    "odds_age_h": age_h, "ev": ev, "kelly8": kelly / 8,
                    "tradeable": _tradeable(league, market, best_price, ev),
                })
                if loo_topla is not None:
                    p_loo, n_loo = (loo_cons or {}).get(outcome, (None, 0))
                    ev_loo = ((blend * p_model + (1 - blend) * p_loo)
                              * best_price - 1) if p_loo is not None else None
                    loo_topla.append({
                        "match_id": match_id, "league": league,
                        "kickoff": str(info["match_date"]),
                        "market": market, "outcome": outcome,
                        "p_model": p_model, "p_market": p_market,
                        "p_market_loo": p_loo, "n_loo": n_loo,
                        "price": best_price, "bookmaker": bookmaker,
                        "ev": ev, "ev_loo": ev_loo,
                    })

    if stale_ages:
        print(f"  ({league}: {len(stale_ages)} mac+market bayat oranla "
              f"dislandi — son cekim {MAX_ODDS_AGE_H:.0f} saatten eski "
              f"(en eskisi {max(stale_ages):.0f} sa); fetch-odds sonrasi "
              "yeniden taranir)")
    if stale_preds:
        print(f"  ({league}: {len(stale_preds)} mac+market bayat TAHMINLE "
              f"dislandi — predict kosumu {MAX_PRED_AGE_H:.0f} saatten eski "
              f"(en eskisi {max(stale_preds):.0f} sa); daily/predict sonrasi "
              "yeniden taranir)")
    if sekil_bozuk:
        ornek = ", ".join(sorted(set(sekil_bozuk))[:4])
        print(f"  ({league}: {len(sekil_bozuk)} market grubu kanonik sonuc "
              f"kumesi tutmadigi icin dislandi ({ornek}) — tum sirketlerde "
              "ayni outcome eksik/fazla; olasi kaynak saglayici/parser "
              "regresyonu, fetch-odds kontrol edilmeli)")
    # kolonlar acik verilir: tum adaylar elenirse de bos cerceve KOLONLU
    # doner (asagidaki ev filtresi ve tuketiciler KeyError almasin)
    result = pd.DataFrame(picks, columns=PICK_COLUMNS)
    result = result[result["ev"] >= min_ev]
    return result.sort_values("ev", ascending=False).reset_index(drop=True)


def record_shadow(conn, picks: pd.DataFrame) -> int:
    """Golge defter: taramadan gecen TUM adaylari kaydeder (4. hakem turu).

    Kupona girmeyen/kapilarin eledigi adaylarin firsat maliyeti ("kapilar
    ne kacirdi?") arastirma/golge_defter_analiz.py ile olculur. ESKI
    docstring "sezon icinde kapanis oranlari eklenince" diyordu; o sart
    2026-08-11'de YANLIS cikti (xgabora deposu olu, kapanis oranlari zaten
    gunluk football-data tazelemesiyle geliyor) ve analiz 2026-08-12'de
    kosuldu — taban olcumu raporlar/golge_defter_analizi_2026-08-12.md.
    Yeniden kosum esigi orada: >=100 sonuclanmis ayak / >=3 lig / >=10 gun.

    Secim basina ILK anlik goruntu saklanir (INSERT OR IGNORE) — bahis
    anina en yakin fiyat referansi budur. Eklenen satir sayisini dondurur.
    UYARI: defter yalniz EV >= %2 adaylari tasir (daily min_ev=0.02), yani
    kapinin ALTINDAKI evren burada olculemez.
    """
    if picks.empty:
        return 0

    now = zaman.utc_now_iso()
    n = 0
    for r in picks.itertuples():
        cur = conn.execute(
            """INSERT OR IGNORE INTO shadow_picks
               (recorded_at, match_id, league, market, outcome, price,
                bookmaker, p_model, p_market, p_est, ev, tradeable)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (now, r.match_id, r.league, r.market, r.outcome, float(r.price),
             r.bookmaker, float(r.p_model), float(r.p_market), float(r.p_est),
             float(r.ev), int(bool(r.tradeable))))
        n += cur.rowcount
    conn.commit()
    return n


def record_pick_snapshot(conn, picks: pd.DataFrame) -> int:
    """Golge defterin TEKRARLI ikizi: HER taramanin anlik goruntusu.

    record_shadow anahtar basina yalniz ILK goruntuyu tutar
    (UNIQUE(match_id, market, outcome)) — bu, `p_est` suruklenmesini ve
    karar gununun gercek havuzunu YAPISAL olarak olculemez kilar. Olculdu
    ve belgelendi: raporlar/golge_a2_mekanizma_2026-09-07.md (dal E2,
    artik pay 0,50 ve L1 yanliligi yuzunden UST SINIR). Bu fonksiyon o
    boslugu ileriye donuk kapatir; GECMISE donuk kapatmaz — eski gunler
    icin fotograf YOKTUR ve uretilemez.

    SALT ARASTIRMA: karar akisina kapali (value/coupon/settle/monitor/panel
    OKUMAZ; tests/test_pick_snapshots.py kilitler). Maliyet 0 API istegi.
    Ayni tarama iki kez kosarsa satir cogalmaz (UNIQUE'te taken_at var);
    ertesi gun cogalir — istenen budur. Eklenen satir sayisini dondurur.
    """
    if picks.empty:
        return 0

    now = zaman.utc_now_iso()
    satirlar = [
        (now, r.match_id, r.league, r.market, r.outcome, float(r.price),
         r.bookmaker, float(r.p_model), float(r.p_market), float(r.p_est),
         float(r.ev), int(bool(r.tradeable)))
        for r in picks.itertuples()
    ]
    cur = conn.executemany(
        """INSERT OR IGNORE INTO pick_snapshots
           (taken_at, match_id, league, market, outcome, price, bookmaker,
            p_model, p_market, p_est, ev, tradeable)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", satirlar)
    n = cur.rowcount
    conn.commit()
    return n


def print_picks(league: str, picks: pd.DataFrame, top: int = 15) -> None:
    if picks.empty:
        print(f"{league}: kriterlere uyan secim yok.")
        return
    print(f"\n=== {league} — deger analizi (EV'ye gore ilk {min(top, len(picks))}) ===")
    print(f"  {'Tarih':16s} {'Mac':40s} {'Secim':10s} {'Oran':>5s} "
          f"{'Model':>6s} {'Piyasa':>6s} {'EV':>7s} {'Kelly/8':>7s}  Sirket")
    for r in picks.head(top).itertuples():
        print(f"  {r.date:16s} {r.match:40s} {r.market}/{r.outcome:6s} {r.price:5.2f} "
              f"{r.p_model:6.1%} {r.p_market:6.1%} {r.ev:+7.1%} {r.kelly8:7.1%}  {r.bookmaker}")
