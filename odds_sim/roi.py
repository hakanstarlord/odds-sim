"""ROI backtesti: rolling model tahminleri + tarihsel oranlarla
deger stratejisinin gecmis simulasyonu.

Her test maci yalnizca kendinden onceki maclarla egitilmis modelle tahmin
edilir (gol backtestiyle ayni disiplin). Piyasa olasiligi defterin
"bet365" etiketli fiyatindan Shin metoduyla cikarilir; bahis, YUKLENEN
burolar arasindaki EN IYI fiyattan yapilmis sayilir (pratikte bu genellikle
"max" anahtaridir — ama "max" bir YUKLEM degil, bir BURO ADIDIR; ayrimi
KAPANIS_BUROLARI blokunda).

>>> FIYAT EVRENI SERHI (olculdu 2026-08-18, 7. bagimsiz inceleme):
bu oranlar KAPANIS DEGIL, football-data'nin C EKSIZ = PRE-CLOSING setidir;
ve "bet365" etiketli kolon gercek Bet365 degil ~17 buronun ORTALAMASIDIR
(FD Avg*). Yani p_market tek bir buronun degil PIYASA ORTALAMASININ
shin-devig'idir — canli value._market_consensus'a (burolar arasi ortalama)
bu HALIYLE daha yakindir, yanlis olan isimlendirmeydi. Olcumun tamami
ext_odds.py docstring'inde. Strateji: p_est = blend*model + (1-blend)*piyasa;
EV >= esik ve p_est >= asgari olasilik ise bahis.

Iki boyutlandirma raporlanir: duz 1 birim ve ceyrek Kelly (tek bahis tavani
%2.5). Karsilastirma icin ayni strateji orantisal marj temizlemeyle de
kosulur — Shin'in "sahte EV" filtreleme etkisi gorunur olsun diye.
"""

from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd

from .model import DixonColes, get_xi
from .value import shin_probs
from . import zaman

EV_THRESHOLD = 0.02
MIN_PROB = 0.10
BLEND = 0.5
KELLY_CAP = 0.025  # tek bahis icin kasa tavani

# KAPANIS ANAHTARLARI DEFTERE GIRMEZ (2026-09-07) --------------------------
#
# `fetched_at='closing'` bir BOLUM anahtaridir, fiyat rejimi DEGIL: ayni
# bolumde iki ayri set yasar — PRE-CLOSING (bet365/max/avg/pinnacle; yukaridaki
# FIYAT EVRENI SERHI) ve C SONEKLI set (b365c/maxc/avgc/pinnaclec;
# football_data_uk'nin TOTALS_CLOSING_COLUMNS + CLOSING_1X2_COLUMNS +
# CLOSING_1X2_PINNACLE_COLUMNS haritalari).
#
# UC YERDE "roi.py'nin bookmaker='max' secimi c sonekli anahtarlari
# kendiliginden tuketmez" YAZIYORDU VE YANLISTI: roi.py'de boyle bir SECIM
# yok. `_load_closing` bolumun tamamini yukluyordu ve `_bets_for_match` en iyi
# fiyati TUM burolar arasinda max() ile aliyor — "max" bir yuklem degil, bir
# BURO ADI (xgabora'nin Max* kolonlari). Ad ile yuklem karismisti.
#
# OLCULDU (2026-09-07, canli DB, salt-okur): 2026-09-06 arsiv dolumundan sonra
# c'li anahtarlar kanonik donemin TAMAMINA uzaniyor (maxc 1x2 9.701 mac
# 2021-08-06..2026-05-24; maxc totals 10.250 mac ..2026-09-03; ligler
# E0/SP1/I1/F1/T1/B1 — TOTALS_VALUE_LEAGUES'in ucu de iceride). Suzgecsiz
# halde kanonik defterin fiyat evreninde 1x2 hucrelerinin %33,2'si ve totals
# hucrelerinin %37,8'i en iyi fiyat DEGISTIRIYORDU (medyan +%5,5 / +%4,8).
#
# OLCUMUN KOSULU (yazilmazsa sayi yeniden uretilemez — bu depoda kural):
#   * Evren: `max` anahtari olan maclar (= defterin fiyat evreni,
#     2022-07-23..2025-06-01). "Hucre" = (lig, mac, market, outcome).
#   * Eski = C'siz anahtarlarin max'i, yeni = tum anahtarlarin max'i.
#     Medyan/oran bu hucre kumesi uzerinde.
#   * Defterin yeniden fiyatlanmasi: data/roi_results.csv (sunucu, 18 Tem
#     damgali), YALNIZ shin ayagi (7.401 satir; 7.293'u hucreye eslendi,
#     eslesmeyen 0 — eski en iyi fiyat defterin `price` kolonunu birebir
#     yeniden uretiyor, 108 satir coklu-aday oldugu icin dusuruldu), kapi
#     ELLE uygulandi (fiyat tavani 2,0/2,5 + totals'ta TOTALS_VALUE_LEAGUES
#     + EV bandi [0,02 , 0,15]): kapili kume 1.429 -> 1.230, duz ROI
#     +%3,87 -> +%7,53.
#   * >>> BU CIFT YON GOSTERIR, DEFTERIN RESMI TABANI DEGILDIR: reponun
#     kendi yolu (`apply_gates` + `scenario_frame`, iki devig birden) ayni
#     defterde 1.468 / +%3,82 taban verir. Rejim degistirmenin LEHINE kanit
#     olarak OKUNAMAZ; yalnizca "suzgecsiz kosum defteri sisirirdi" der.
#   * ALT SINIR: yeni fiyatla EV esigini ILK KEZ gecen adaylar defterde hic
#     yok (defter zaten esigi gecmisleri tasir), yani gercek etki daha buyuk.
#
# NEDEN "farkli" DEGIL YANLIS: p_market/price_b365 `bet365` anahtarindan gelir
# ve o PRE-CLOSING kalir (`b365c` AYRI anahtardir). Yani defter kapanista
# alinan fiyattan bahis oynayip acilis-sonrasi piyasaya karsi devig ederdi;
# iki hata da ayni yone bakar ve olculen edge'i sisirir.
#
# BU SUZGEC BIR KARAR DEGIL, KARARIN ONUNU ACAR: bugunku davranisi — kapi
# sabitlerinin ve donmus defterin uretildigi PRE-CLOSING taban — korur.
# Defterin hangi rejimde uretilecegi ACIK bir karardir; varyantli okumanin
# dondurulmus recetesi arastirma/y09_gercek_kapanis.py'dedir ve o betik
# `_load_closing`'i KENDI yukleyicisiyle degistirir — bu yuzden suzgec
# BURADA durur, `_bets_for_match`'te degil: arastirma yolu evrenini secmekte
# serbest kalsin diye.
#
# >>> ARASTIRMA YOLU BU SUZGECIN KAPSAMINDA DEGILDIR — ACIK IS (2026-09-07).
# Uc betik de `roi._load_closing`'i KENDI SQL'iyle DEGISTIRIR, yani buradaki
# sabit o yolda HIC calismaz. Ve ucunun de kendi suzgeci `if market ==
# "totals":` ile KAPILIDIR (y09_gercek_kapanis.py:97, d1_xg_cift_sinavi.py:83,
# ikinci_lig_kapi_sinavi.py:132) — 1x2 kolunda HICBIR buro elenmez. 2026-09-06
# 1X2 geriye dolumundan sonra o kol c'li anahtarlari ALIR; y09'un A ("on-kapanis")
# kontrol kolu docstring'inde "fiyat <- max over ['bet365','max']" diye soz
# verir ve bugun kosulursa bu soz 1x2'de TUTMAZ (tek-degiskenli atif coker).
# GECMIS KOSUMLAR ETKILENMEDI: y09 2026-09-03, digerleri 2026-09-05 — hepsi
# dolumdan ONCE; donmus hukumler ayakta. Risk ILERIYE donuktur (MODEL-05
# y09'u yeniden kosacak). Betiklerin suzgecini degistirmek on-kayitli evreni
# degistirmektir; KARAR HAKAN'IN, bu commit yalnizca yanlis olan CUMLELERI
# duzeltti ve betiklere tarihli serh dustu.
#
# >>> KUMENIN KAPSAMI FD'NIN ANAHTAR UZAYIDIR — arastirma olcum DB'lerinin
# TAKMA ADLARINI kapsamaz ve orada MESRU bir havuzu kesebilir (2026-09-07'de
# olculdu): arastirma/cin_kapi_sinavi.py `roi.run_roi_backtest`'i YAMASIZ
# cagirir ve `data/cin.db`'de 807 `b365c`/1x2 satiri vardir — bunlar kaza
# degil, o sinavin ON-KAYDIDIR (betik docstring'i: "gercek B365C 'b365c'
# adiyla en-iyi-fiyat havuzunda durur"). Bu suzgecten sonra CN1 yeniden
# kosulursa 2026-08-29 raporunun kapili ROI sayilari BIREBIR uremez; yon
# muhafazakardir (en iyi fiyat duser -> ROI duser) ve KALIR hukmu daha da
# saglamlasir, ama TEKRAR-URETILEBILIRLIK bozulur. Betige de serh dusuldu.
#
# Kume FD haritalarindan TURETILMEZ, elle yazilir ve testle KILITLENIR
# (test_kapanis_burolari_fd_haritalariyla_ayni): roi.py'nin ingest modulune
# calisma-zamani bagi olmasin, ama sessizce ayrisamasin da. Test bir BOLUNME
# iddiasi tutar (ORAN_GRUPLARI'nin yazdigi her ad ya pre-closing'dir ya
# dislanir), cunku ilk hata tam da "yeni grup eklendi, kimse kirilmadi"
# yoluyla dogmustu.
KAPANIS_BUROLARI = frozenset({"b365c", "maxc", "avgc", "pinnaclec"})

# BEKLEYEN AILE — pre-closing, ama K1 karar verene kadar TUKETILMEZ
# (2026-09-07, Adim 0; on-kayit raporlar/fd_on_kapanis_kolonlari_onkayit_
# 2026-09-07.md). football_data_uk'nin C'siz `*fd` ailesi (maxfd/avgfd/b365fd)
# defterin OLU pre-closing serisini ileriye tasiyabilir, ama anahtarlar canli
# sezona uzandigi icin suzulmeselerdi `_bets_for_match`in max()'i defterin
# fiyat evrenini K1 KARARI ALINMADAN genisletirdi — 09-07'de kapatilan hatanin
# ayni sinifi, yalnizca yonu ters. KAPANIS_BUROLARI'ndan AYRI tutulur cunku
# ANLAMI farklidir: o "kapanis, rejim disi", bu "pre-closing, henuz karara
# baglanmadi". K1 R1/M lehine cozulurse bu kume BOSALIR (ve o commit defterin
# evrenini bilerek genisletir); R2 lehine cozulurse aile kalir ama tuketilmez.
BEKLEYEN_BUROLAR = frozenset({"maxfd", "avgfd", "b365fd"})

# `_load_closing`in dislama kumesi. Iki kume AYRI kalir (anlamlari farkli),
# birlesim burada TEK yerde kurulur.
DEFTER_DISI_BUROLAR = KAPANIS_BUROLARI | BEKLEYEN_BUROLAR


def _load_closing(conn, league: str) -> dict:
    """match_id -> {market: {bookmaker: {outcome: price}}}

    DEFTER_DISI_BUROLAR (= KAPANIS_BUROLARI | BEKLEYEN_BUROLAR) DISLANIR;
    gerekceleri sabitlerin ustundeki bloklarda ve ikisi AYRI kalir cunku
    anlamlari farklidir (kapanis rejimi / karara baglanmamis pre-closing).
    Suzgec Python tarafinda: sorgu sekli degismesin ve kume tek kaynakta
    kalsin diye.

    SINIR — "pre-closing GARANTISI" DEGIL, AD suzgeci: ek-lig yolunda
    football_data_uk.EXTRA_COLUMN_MAP gercek kapanis kolonlarini DUZ adlara
    cevirir (PSCH->PSH, AvgCH->AvgH) ve `pinnacle`/`avg`/`bet365` olarak
    yazar — orada c soneki hic olusmaz, yani ad-bazli suzgec bir fiyat
    rejimi garanti edemez (modulun kendi KONFAUND notu: football_data_uk
    "EK-LIG" blogu). Bugun etkisiz: ek ligler ayri olcum DB'lerinde ve
    olculdu (iskandinav.db'de c anahtari 0). "max bir yuklem degil buro
    adidir" tespitinin simetrigi — ad, rejim demek degildir.
    """
    rows = conn.execute(
        """SELECT o.match_id, o.market, o.bookmaker, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.fetched_at = 'closing'""", (league,)).fetchall()
    out: dict = {}
    for mid, market, book, outcome, price in rows:
        if book in DEFTER_DISI_BUROLAR:
            continue
        out.setdefault(mid, {}).setdefault(market, {}).setdefault(book, {})[outcome] = price
    return out


def _bets_for_match(preds: dict, market_odds: dict, devig: str,
                    blend: float = BLEND) -> list[dict]:
    """Bir mac + market icin stratejinin actigi bahisler."""
    bets = []
    for market, outcomes in preds.items():
        books = market_odds.get(market, {})
        b365 = books.get("bet365", {})
        if len(b365) != len(outcomes):
            continue
        keys = sorted(outcomes)
        prices = [b365[k] for k in keys]
        if devig == "shin":
            fair = shin_probs(prices)
        else:
            inv = 1 / np.array(prices, dtype=float)
            fair = inv / inv.sum()
        p_market = dict(zip(keys, fair))
        for k in keys:
            best_book, best = max(
                ((name, bk[k]) for name, bk in books.items() if k in bk),
                key=lambda t: t[1])
            p_est = blend * outcomes[k] + (1 - blend) * p_market[k]
            ev = p_est * best - 1
            if ev >= EV_THRESHOLD and p_est >= MIN_PROB:
                b = best - 1
                kelly = max(0.0, (p_est * b - (1 - p_est)) / b)
                # p_model/p_market/bookmaker ayri saklanir: karin modelden mi
                # fiyat secimimden mi geldigi sonradan ayristirilabilsin
                # (2. bagimsiz degerlendirici audit onerisi, 2026-07-24)
                #
                # >>> "price_b365" ADI YANILTICIDIR (olculdu 2026-08-18):
                # bu kolon GERCEK Bet365 degil, football-data'nin Avg*
                # kolonudur — ~17 buronun ORTALAMASI (ext_odds.py docstring'i
                # altin standart olcumu tasiyor; gercek B365* ile eslesme
                # %7,04). Dolayisiyla p_market de tek bir buronun degil
                # PIYASA ORTALAMASININ shin-devig'idir. Bu, canli
                # value._market_consensus'a (burolar arasi ortalama) gercek
                # tek-buro fiyatindan DAHA YAKINDIR; yanlis olan isimdir.
                # KOLON ADI BILEREK DEGISMEDI: donmus kanonik defterin
                # (data/roi_results.csv) baslik satirini yeniden yazmak
                # demektir ve arastirma/ileri_donem_sinavi.py ile testler bu
                # ada baglidir. Yuzeyler dogru adi ("piyasa ort.") kullanir.
                bets.append({"market": market, "outcome": k, "price": best,
                             "price_b365": b365[k], "bookmaker": best_book,
                             "p_model": outcomes[k], "p_market": p_market[k],
                             "p_est": p_est, "ev": ev,
                             "stake_kelly": min(kelly / 4, KELLY_CAP)})
    return bets


def run_roi_backtest(conn, goals_df: pd.DataFrame, league: str,
                     retrain_days: int = 28,
                     blend: float = BLEND,
                     blend_alpha: float | None = None,
                     fixture: tuple | None = None,
                     prior: dict | None = None,
                     model_factory=None
                     ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Iki tablo dondurur: (bahis kayitlari, mac-bazli kalibrasyon kayitlari).

    Kalibrasyon kayitlari bahis acilsin acilmasin kapanis orani olan TUM
    maclari kapsar — lig kapisinin ROI'den bagimsiz, evrensel kriteri
    (blend log-loss piyasayi yeniyor mu?) bunlardan hesaplanir.

    blend_alpha verilirse model tarafi A+B harmanidir (xg_model.Ensemble;
    xG'siz donem/takimlarda agirlik kendiliginden 0). Kayitlar 'variant'
    (A | harman<alfa>) ve 'w' (maca uygulanan harman agirligi) kolonlarini
    tasir — CIFT SINAV yoludur, canli akisi degistirmez.

    fixture verilirse (etiket, spec_tuple, ctx) — H2 fikstur baglami sinavi:
    taban Model A yerine fixture_model.FixtureDixonColes fit edilir ve variant
    etiketine eklenir. blend_alpha ile birlikte kullanilabilir (H2, harmanin
    A bilesenini degistirir). Ayni statu: ARASTIRMA yolu, canli akis disi.
    Protokol: raporlar/h2_fikstur_baglami_protokol_2026-07-28.md

    prior verilirse Model A onselli fit edilir (DixonColes.fit(prior=...);
    onsel protokolu raporlar/onsel_protokol_2026-08-08.md) ve variant
    '+onsel-k<kappa>' eki alir. fixture ile birlikte KULLANILAMAZ (iki taban
    degisikligi ayni anda sinanmaz). Ayni statu: ARASTIRMA yolu.

    model_factory verilirse taban model onu cagirarak kurulur:
    factory(train=..., as_of=..., xi=..., league=...) -> predict()'i
    DixonColes ile ayni sozlesmeyi tasiyan model (A1 state-space sinavi,
    8. dis belge; 2026-08-21). fixture/prior/blend_alpha ile birlikte
    KULLANILAMAZ (tek ana mekanizma kurali). Variant etiketi factory'nin
    `label` niteliginden okunur. Ayni statu: ARASTIRMA yolu, canli akis
    disi — varsayilan None yol birebir eski davranistir.
    """
    if prior is not None and fixture is not None:
        raise ValueError("prior ve fixture ayni sinavda birlestirilmez")
    if model_factory is not None and (
            fixture is not None or prior is not None or blend_alpha is not None):
        raise ValueError("model_factory baska taban degisikligiyle birlesmez"
                         " (tek ana mekanizma)")
    closing = _load_closing(conn, league)
    id_rows = conn.execute(
        """SELECT id, date(match_date), home_team, away_team, fthg, ftag, ftr
           FROM matches WHERE league = ? AND ftr IS NOT NULL""", (league,)).fetchall()
    match_ids = {(d, h, a): (mid, hg, ag, ftr) for mid, d, h, a, hg, ag, ftr in id_rows}

    top = goals_df[goals_df["league"] == league]
    seasons = sorted(top["season"].dropna().unique())
    test_df = top[top["season"].isin(seasons[2:])]

    records = []
    calib = []
    xi = get_xi(league)
    variant = "A" if blend_alpha is None else f"harman{blend_alpha:g}"
    if fixture is not None:
        variant = f"{variant}+{fixture[0]}"
    if prior is not None:
        variant = f"{variant}+onsel-k{prior['kappa']:g}"
    if model_factory is not None:
        variant = str(getattr(model_factory, "label", "factory"))
    chunk_start = test_df["match_date"].min()
    last = test_df["match_date"].max()
    while chunk_start <= last:
        chunk_end = chunk_start + timedelta(days=retrain_days)
        chunk = test_df[(test_df["match_date"] >= chunk_start)
                        & (test_df["match_date"] < chunk_end)]
        if len(chunk):
            train = goals_df[goals_df["match_date"] < chunk_start]
            base: Any   # dala gore DixonColes | FixtureDixonColes (H4)
            if fixture is not None:
                from .fixture_model import FixtureDixonColes
                base = FixtureDixonColes(xi=xi, spec=fixture[1],
                                         ctx=fixture[2]).fit(train, as_of=chunk_start)
            elif model_factory is not None:
                base = model_factory(train=train, as_of=chunk_start,
                                     xi=xi, league=league)
            else:
                base = DixonColes(xi=xi).fit(train, as_of=chunk_start,
                                             prior=prior)
            model = base
            if blend_alpha is not None:
                from . import xg_model
                model_b = xg_model.fit_model_b(train, xi=xi, as_of=chunk_start)
                model = xg_model.Ensemble(base, model_b, blend_alpha)
            for row in chunk.itertuples():
                if fixture is not None:
                    base.set_match_date(row.match_date)
                key = (row.match_date.strftime("%Y-%m-%d"), row.home_team, row.away_team)
                if key not in match_ids:
                    continue
                mid, hg, ag, ftr = match_ids[key]
                if mid not in closing:
                    continue
                p = model.predict(row.home_team, row.away_team)
                w_used = float(p.get("w", 0.0))
                preds = {"1x2": {"H": p["home"], "D": p["draw"], "A": p["away"]},
                         "totals": {"over2.5": p["over25"], "under2.5": p["under25"]}}
                won_by = {"H": ftr == "H", "D": ftr == "D", "A": ftr == "A",
                          "over2.5": hg + ag > 2.5, "under2.5": hg + ag < 2.5}
                date_s = row.match_date.strftime("%Y-%m-%d")
                b365_tot = closing[mid].get("totals", {}).get("bet365", {})
                if len(b365_tot) == 2:
                    keys = sorted(b365_tot)  # over2.5, under2.5
                    fair = shin_probs([b365_tot[k] for k in keys])
                    calib.append({
                        "league": league, "date": date_s, "match_id": mid,
                        "market": "totals", "outcome": "over2.5",
                        "p_model": p["over25"],
                        "p_market": float(fair[keys.index("over2.5")]),
                        "won": bool(won_by["over2.5"]),
                        # NB/ZIP sacilim denemeleri icin: beklenen ve
                        # gerceklesen toplam gol
                        "mu": p["lambda_home"] + p["lambda_away"],
                        "goals": int(hg + ag),
                        "variant": variant, "w": w_used,
                    })
                # 1X2 kalibrasyonu (lig bazli alfa/blend sinavi icin):
                # mac basina uc satir, gerceklesen sonuc won bayraginda
                b365_1x2 = closing[mid].get("1x2", {}).get("bet365", {})
                if len(b365_1x2) == 3:
                    keys = sorted(b365_1x2)  # A, D, H
                    fair = shin_probs([b365_1x2[k] for k in keys])
                    pmap = {"H": p["home"], "D": p["draw"], "A": p["away"]}
                    for k, f in zip(keys, fair):
                        calib.append({
                            "league": league, "date": date_s, "match_id": mid,
                            "market": "1x2", "outcome": k,
                            "p_model": pmap[k], "p_market": float(f),
                            "won": bool(won_by[k]),
                            "mu": None, "goals": None,
                            "variant": variant, "w": w_used,
                        })
                for devig in ("shin", "proportional"):
                    for bet in _bets_for_match(preds, closing[mid], devig, blend):
                        won = won_by[bet["outcome"]]
                        records.append({
                            "league": league, "devig": devig,
                            "date": row.match_date.strftime("%Y-%m-%d"),
                            "match_id": mid,
                            "market": bet["market"], "outcome": bet["outcome"],
                            "price": bet["price"], "price_b365": bet["price_b365"],
                            "bookmaker": bet["bookmaker"],
                            "p_model": bet["p_model"], "p_market": bet["p_market"],
                            "p_est": bet["p_est"],
                            "ev": bet["ev"], "stake_kelly": bet["stake_kelly"],
                            "won": won,
                            "pnl_flat": (bet["price"] - 1) if won else -1.0,
                            "variant": variant, "w": w_used,
                        })
        chunk_start = chunk_end
    return pd.DataFrame(records), pd.DataFrame(calib)


def summarize(results: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (devig, market), g in results.groupby(["devig", "market"]):
        stake_k = g["stake_kelly"].sum()
        pnl_k = (g["stake_kelly"] * g["pnl_flat"]).sum()
        rows.append({
            "devig": devig, "market": market, "bahis": len(g),
            "isabet": g["won"].mean(),
            "ort_oran": g["price"].mean(),
            "roi_duz": g["pnl_flat"].mean(),
            "roi_kelly": pnl_k / stake_k if stake_k > 0 else 0.0,
        })
    return pd.DataFrame(rows)


def print_report(league: str, results: pd.DataFrame) -> None:
    if results.empty:
        print(f"{league}: strateji hic bahis acmadi.")
        return
    print(f"\n=== {league} ROI backtesti ===")
    for r in summarize(results).itertuples():
        print(f"  [{r.devig:12s}] {r.market:7s}: {r.bahis:4d} bahis | "
              f"isabet {r.isabet:5.1%} | ort oran {r.ort_oran:4.2f} | "
              f"ROI duz {r.roi_duz:+6.1%} | ROI kelly {r.roi_kelly:+6.1%}")


# ---------------------------------------------------------------------------
# Kayit analizi: canli kapilarla filtrelenmis stratejinin gerceklik testleri.
#
# backtest-roi'nin urettigi kayit dosyasini okur. Kapilar value.py'den alinir
# ki analiz her zaman canli akisla ayni kurallari test etsin. Uc soruya yanit:
# 1) Slippage: "17 sirket maksimumu" iyimserligi kirpilirsa ROI dayanir mi?
#    (senaryolar: max, max -%2/-%3, piyasa ortalamasi = Avg kolonu;
#     "tek buro" DEGIL — bkz. ext_odds.py provenans olcumu 2026-08-18)
# 2) EV dilimleri: EV buyudukce ROI gercekten kotulesir mi (tavan kaniti)?
# 3) Risk: ceyrek Kelly kasa egrisinin maksimum dusussu (MDD) ve Sharpe'i.

def single_pick_per_match(df: pd.DataFrame,
                          ev_col: str = "ev") -> pd.DataFrame:
    """Canli kupon havuzu kurali (coupon._pool): mac basina EV-max TEK secim.

    Tarihsel akis ayni macin 1X2 VE alt/ust secimini ayri bahis olarak
    kaydeder; canli kupon kodu ise mac basina tek secim birakir (maruziyet
    korumasiyla da tutarli). Canliya en yakin ROI beklentisi bu gorunumden
    okunur (3. dis inceleme, 2026-07-24: 1339 ayak -> 1229 mac;
    slip'li Kelly %3.19 -> %2.72). Ham kayitlar kanit defteri olarak
    degismez — tekillestirme GORUNUM katmanidir.

    ev_col: hangi EV kolonuna gore secilecegi. Varsayilan "ev" DEFTERIN
    EV'sidir, yani MAX fiyattan hesaplanmis olan. Senaryo bir ayagi yeniden
    fiyatliyorsa secim de o fiyatin EV'sinden yapilmalidir ("ev_eff") —
    canli yonlendirici (coupon._pool) ALABILDIGI fiyattaki EV-max ayagi
    secer. Ayrim 2026-08-18'de olculdu, bkz. headline_metric_table.
    """
    return df.sort_values(ev_col, ascending=False).drop_duplicates("match_id")


# Y-04 kilidi KAPANDI (2026-07-25, xG Model B paketi): kararli olay anahtari
# stable_merge + STABLE_*_KEYS ile geldi. Olay kimligi artik
# varyant + mac + market + sonuc (+devig) — price/p_est anahtarda YOK, model
# degisse de ayni olay cogalamaz; farkli deney varyantlari (A / harmanX)
# ayni dosyada ayrisir. kilit_asim_kaydi ve --anahtar-kilidini-gec mekanizmasi
# tarihsel denetim izi olarak yerinde birakildi (READY=True iken tetiklenmez).
STABLE_KEY_READY = True

STABLE_RESULT_KEYS = ["variant", "league", "devig", "match_id", "market",
                      "outcome"]
STABLE_CALIB_KEYS = ["variant", "league", "match_id", "market", "outcome"]


def stable_merge(existing: pd.DataFrame | None, new: pd.DataFrame,
                 keys: list[str]) -> pd.DataFrame:
    """Y-04 kararli olay anahtariyla birlestirme.

    Ayni olay yeniden kosuda COGALMAZ; yeni satir eskisini ezer (keep='last').
    Eski satirlarda variant yoksa 'A' varsayilir (anahtar oncesi tum kosular
    A akisiydi). match_id'siz ESKI satirlar satir-bazli nobetci kimlik alir:
    ayni gun iki farkli macin ayni (market, outcome) olayi tek anahtara
    COKMESIN — bu satirlar oldugu gibi korunur, yeni kosularla tekillesmez."""
    if existing is None or existing.empty:
        out = new.copy()
        if "variant" not in out:
            out["variant"] = "A"
        return out.reset_index(drop=True)
    both = pd.concat([existing, new], ignore_index=True)
    if "variant" in both:
        both["variant"] = both["variant"].fillna("A")
    else:
        both["variant"] = "A"
    if "match_id" not in both:
        both["match_id"] = np.nan
    kimlik = both["match_id"].astype("object")
    yok = both["match_id"].isna()
    kimlik[yok] = [f"__eski_{i}" for i in both.index[yok]]
    use = [k for k in keys if k != "match_id"] + ["_kimlik"]
    return (both.assign(_kimlik=kimlik)
                .drop_duplicates(use, keep="last")
                .drop(columns="_kimlik")
                .reset_index(drop=True))


def kilit_asim_kaydi(run_id: str, log_dir=None) -> None:
    """Y-04 kilidinin bilincli asimini KALICI dosyaya yazar (2. tur
    karsi-degerlendirmesi: bayragin yardim metninde gorunmesi ile
    kullaniminin denetlenebilir loglanmasi ayni sey degildir).
    data/roi_kilit_asim.log append-only asim defteridir; run_id, kosunun
    roi_results.csv'deki run_id kolonuyla eslesir."""
    from pathlib import Path

    from . import db

    yol = Path(log_dir) if log_dir else db.DB_PATH.parent
    yol.mkdir(parents=True, exist_ok=True)
    with open(yol / "roi_kilit_asim.log", "a", encoding="utf-8") as f:
        f.write(f"{zaman.utc_now_iso()} "
                f"run_id={run_id} Y-04 kilidi bilincli asildi "
                "(STABLE_KEY_READY=False)\n")


def merge_run(existing: pd.DataFrame | None, new: pd.DataFrame,
              keys: list[str]) -> pd.DataFrame:
    """Yeni kosu kayitlarini mevcutlarla birlestirir; ayni anahtarli satir
    COGALTILMAZ (3. dis inceleme P0: ayni donem yeniden kosulunca ROI ve
    bootstrap sessizce sismesin). keep='last': yeni semali satir kazanir
    (eski satirlardaki eksik kolonlar NaN kalmisti)."""
    if existing is None or existing.empty:
        return new
    both = pd.concat([existing, new], ignore_index=True)
    return both.drop_duplicates(keys, keep="last").reset_index(drop=True)


def apply_gates(df: pd.DataFrame) -> pd.DataFrame:
    """Yapisal canli kapilar: shin devig + market/lig/oran sinirlari.

    EV penceresi burada UYGULANMAZ — senaryolar EV'yi kendi efektif
    fiyatlarindan yeniden hesaplar (ev_bucket_table da tum egriyi gorsun).
    """
    from .value import MAX_PRICE_1X2, MAX_PRICE_TOTALS, TOTALS_VALUE_LEAGUES

    df = df[df["devig"] == "shin"]
    ok_1x2 = (df["market"] == "1x2") & (df["price"] <= MAX_PRICE_1X2)
    ok_tot = ((df["market"] == "totals")
              & df["league"].isin(TOTALS_VALUE_LEAGUES)
              & (df["price"] <= MAX_PRICE_TOTALS))
    return df[ok_1x2 | ok_tot].copy()


def scenario_frame(gated: pd.DataFrame, prices: pd.Series) -> pd.DataFrame:
    """Verilen efektif fiyatlarla strateji yeniden kurulur: EV penceresi
    [EV_THRESHOLD, MAX_EV] efektif fiyattan uygulanir, Kelly pay ve kar/zarar
    yeniden hesaplanir. Dusen EV nedeniyle acilmayan bahisler dusurulur."""
    from .value import MAX_EV

    out = gated.copy()
    out["price_eff"] = prices
    out["ev_eff"] = out["p_est"] * out["price_eff"] - 1
    out = out[(out["ev_eff"] >= EV_THRESHOLD) & (out["ev_eff"] <= MAX_EV)
              & (out["p_est"] >= MIN_PROB)]
    b = out["price_eff"] - 1
    kelly = ((out["p_est"] * b - (1 - out["p_est"])) / b).clip(lower=0.0)
    out["stake_eff"] = (kelly / 4).clip(upper=KELLY_CAP)
    out["pnl_eff"] = np.where(out["won"], out["price_eff"] - 1, -1.0)
    return out


def risk_metrics(frame: pd.DataFrame, stake_scale: float = 1.0,
                 brake: tuple[float, float] | None = None) -> dict:
    """Kelly kasa simulasyonu (tarih sirali, bilesik).

    Ayni gunun bahisleri gun basi kasasindan es zamanli acilir; getiriler gun
    sonunda islenir. MDD kasa egrisinin zirveden en derin dususu; Sharpe
    haftalik getirilerden yillik olceklenir (bos haftalar 0 getiri sayilir).

    stake_scale: pay carpani (0.5 = Kelly/8'e denk, paylar Kelly/4 tabanli).
    brake: (esik, carpan) — kasa zirveden esik kadar dusukken paylar carpanla
    kucultulur (drawdown-shrinkage freni); zirveye yaklasinca otomatik kalkar.
    """
    if frame.empty:
        return {"n": 0, "buyume": 0.0, "mdd": 0.0, "sharpe": float("nan")}
    per_day = (frame.assign(ret=frame["stake_eff"] * frame["pnl_eff"])
               .groupby("date")["ret"].sum().sort_index())
    bankroll, peak = 1.0, 1.0
    mdd = 0.0
    rets = []
    for raw in per_day:
        scale = stake_scale
        if brake and bankroll < peak * (1 - brake[0]):
            scale *= brake[1]
        ret = scale * raw
        bankroll *= (1 + ret)
        peak = max(peak, bankroll)
        mdd = min(mdd, bankroll / peak - 1)
        rets.append(ret)
    weekly = pd.Series(rets, index=per_day.index).resample("W").sum()
    sharpe = (weekly.mean() / weekly.std() * np.sqrt(52)
              if len(weekly) > 1 and weekly.std() > 0 else float("nan"))
    return {"n": len(frame), "buyume": float(bankroll - 1),
            "mdd": float(mdd), "sharpe": float(sharpe)}


def ev_bucket_table(gated: pd.DataFrame) -> pd.DataFrame:
    """Yapisal kapilardan gecen bahislerin EV dilimlerine gore ROI'si
    (EV tavani uygulanmadan — tavanin kaniti bu tablonun kuyrugudur)."""
    bins = [0.02, 0.05, 0.08, 0.12, 0.15, 0.20, np.inf]
    labels = ["2-5%", "5-8%", "8-12%", "12-15%", "15-20%", "20%+"]
    df = gated.copy()
    df["dilim"] = pd.cut(df["ev"], bins=bins, labels=labels, right=False)
    rows = []
    for label, g in df.groupby("dilim", observed=False):
        stake = g["stake_kelly"].sum()
        rows.append({"dilim": label, "bahis": len(g),
                     "roi_duz": g["pnl_flat"].mean() if len(g) else 0.0,
                     "roi_kelly": (g["stake_kelly"] * g["pnl_flat"]).sum() / stake
                                  if stake > 0 else 0.0})
    return pd.DataFrame(rows)


def league_skill_table(calib: pd.DataFrame, blend: float = BLEND) -> pd.DataFrame:
    """Lig basina alt/ust kalibrasyon: blend'in log-loss'u salt piyasadan
    dusukse (skill > 0) model o ligde piyasaya bilgi katiyor demektir.

    Bu, lig kapisinin ROI'den bagimsiz ayagi: gecmis karliligi ezberlemek
    yerine "modelin bu ligde olculebilir becerisi var mi?" sorusunu yanitlar
    ve yeni bir lig eklendiginde ayni kriter otomatik uygulanir.
    """
    eps = 1e-12
    df = calib[calib["market"] == "totals"].copy()
    df["won"] = df["won"].astype(float)
    df["p_blend"] = blend * df["p_model"] + (1 - blend) * df["p_market"]
    for col in ("p_blend", "p_market"):
        p = df[col].clip(eps, 1 - eps)
        df["ll_" + col] = -(df["won"] * np.log(p)
                            + (1 - df["won"]) * np.log(1 - p))
    rows = []
    for lg, g in df.groupby("league"):
        ll_b, ll_m = g["ll_p_blend"].mean(), g["ll_p_market"].mean()
        rows.append({"league": lg, "mac": len(g), "ll_blend": ll_b,
                     "ll_market": ll_m, "skill": ll_m - ll_b})
    return pd.DataFrame(rows).sort_values("skill", ascending=False)


def _nb_over25(mu, r):
    """Toplam gol ~ NB(ortalama mu, sacilim r) altinda P(toplam >= 3).
    r -> sonsuz Poisson'a yakinsar; kucuk r = guclu asiri sacilim."""
    from scipy.stats import nbinom
    return 1.0 - nbinom.cdf(2, r, r / (r + np.asarray(mu, dtype=float)))


def _fit_nb_dispersion(mu, goals) -> float:
    """Tek parametreli MLE: her macin kendi ortalamasi (mu_i) sabitken ortak
    sacilim r. Ust sinira (1000) vuran r "sacilim yok, Poisson yeterli" demektir."""
    from scipy.optimize import minimize_scalar
    from scipy.stats import nbinom

    mu = np.asarray(mu, dtype=float)
    goals = np.asarray(goals, dtype=float)

    def nll(log_r):
        r = np.exp(log_r)
        return float(-nbinom.logpmf(goals, r, r / (r + mu)).sum())

    res = minimize_scalar(nll, bounds=(np.log(0.5), np.log(1000.0)),
                          method="bounded")
    return float(np.exp(res.x))


def _zip_over25(mu, pi):
    """Toplam gol ~ ZIP: pi olasilikla "kilit mac" (0 gol), (1-pi) olasilikla
    Poisson(mu). P(toplam >= 3) = (1-pi) * P_poisson(>=3)."""
    from scipy.stats import poisson
    return (1 - pi) * (1.0 - poisson.cdf(2, np.asarray(mu, dtype=float)))


def _fit_zip_pi(mu, goals) -> float:
    """Tek parametreli MLE: sifir-sisirme agirligi pi. pi ~ 0 cikarsa veride
    Poisson'un ongordugunden fazla golsuz mac yok demektir."""
    from scipy.optimize import minimize_scalar
    from scipy.stats import poisson

    mu = np.asarray(mu, dtype=float)
    goals = np.asarray(goals, dtype=float)
    pois = poisson.pmf(goals, mu)
    zero = (goals == 0).astype(float)

    def nll(pi):
        return float(-np.log(np.clip(pi * zero + (1 - pi) * pois,
                                     1e-300, None)).sum())

    res = minimize_scalar(nll, bounds=(0.0, 0.25), method="bounded")
    return float(res.x)


def _overlay_table(calib: pd.DataFrame, fit_fn, prob_fn, blend: float,
                   retrain_days: int, min_train: int) -> pd.DataFrame:
    """Rolling overlay kiyasinin ortak iskeleti: parametre her blokta YALNIZCA
    onceki maclardan tahmin edilir (sizinti yok), blogun over2.5 olasiligi
    prob_fn'den hesaplanir; blend log-loss DC ile karsilastirilir.
    fark > 0 ise overlay daha iyi kalibre demektir."""
    eps = 1e-12
    df = calib[calib["market"] == "totals"].dropna(subset=["mu", "goals"]).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["won"] = df["won"].astype(float)

    def ll(y, p):
        p = np.clip(np.asarray(p, dtype=float), eps, 1 - eps)
        return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())

    rows, pooled = [], []
    for lg, g in df.groupby("league"):
        g = g.sort_values("date")
        p_ov = pd.Series(np.nan, index=g.index)
        fits = []
        start, last = g["date"].min(), g["date"].max()
        while start <= last:
            end = start + pd.Timedelta(days=retrain_days)
            block = g[(g["date"] >= start) & (g["date"] < end)]
            train = g[g["date"] < start]
            if len(block) and len(train) >= min_train:
                par = fit_fn(train["mu"], train["goals"])
                fits.append(par)
                p_ov.loc[block.index] = prob_fn(block["mu"], par)
            start = end
        mask = p_ov.notna()
        if not mask.any():
            continue
        e, pn = g[mask], p_ov[mask]
        y = e["won"].to_numpy()
        b_dc = blend * e["p_model"] + (1 - blend) * e["p_market"]
        b_ov = blend * pn + (1 - blend) * e["p_market"]
        rows.append({"league": lg, "mac": len(e), "ll_dc": ll(y, b_dc),
                     "ll_ov": ll(y, b_ov), "fark": ll(y, b_dc) - ll(y, b_ov),
                     "par_med": float(np.median(fits))})
        pooled.append(pd.DataFrame({"y": y, "b_dc": b_dc, "b_ov": b_ov}))
    out = pd.DataFrame(rows).sort_values("fark", ascending=False)
    if pooled:
        allp = pd.concat(pooled, ignore_index=True)
        out = pd.concat([out, pd.DataFrame([{
            "league": "TOPLAM", "mac": len(allp),
            "ll_dc": ll(allp["y"], allp["b_dc"]),
            "ll_ov": ll(allp["y"], allp["b_ov"]),
            "fark": ll(allp["y"], allp["b_dc"]) - ll(allp["y"], allp["b_ov"]),
            "par_med": float("nan")}])], ignore_index=True)
    return out


def nb_overlay_table(calib: pd.DataFrame, blend: float = BLEND,
                     retrain_days: int = 28, min_train: int = 150) -> pd.DataFrame:
    """Negatif Binom overlay kiyasi (par_med = sacilim r; ~1000 = Poisson)."""
    return _overlay_table(calib, _fit_nb_dispersion, _nb_over25,
                          blend, retrain_days, min_train)


def zip_overlay_table(calib: pd.DataFrame, blend: float = BLEND,
                      retrain_days: int = 28, min_train: int = 150) -> pd.DataFrame:
    """Sifir-sisirilmis Poisson overlay kiyasi (par_med = sisirme pi;
    ~0 = sisirme yok, Poisson yeterli)."""
    return _overlay_table(calib, _fit_zip_pi, _zip_over25,
                          blend, retrain_days, min_train)


def _blend_ll(g: pd.DataFrame, alpha: float) -> float:
    """Verilen kalibrasyon satirlarinda alfa harmaninin log-loss'u.

    1x2: cok sinifli — yalnizca gerceklesen sonucun satiri (-log p) sayilir
    (mac basina uc satir kayitlidir, won bayragi gerceklesendedir).
    totals: over2.5 satirindan iki terimli (binom) log-loss.
    """
    eps = 1e-12
    p = np.clip(alpha * g["p_model"] + (1 - alpha) * g["p_market"], eps, 1 - eps)
    if (g["market"] == "1x2").any():
        won = g["won"].astype(bool)
        return float(-np.log(p[won]).mean())
    y = g["won"].astype(float)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def alpha_table(calib: pd.DataFrame, retrain_days: int = 28,
                min_train: int = 150,
                grid=np.round(np.arange(0.0, 1.01, 0.05), 2)) -> pd.DataFrame:
    """Lig+market basina harman agirliginin (alfa) rolling sinavi.

    Sabit 0.5'e karsi: her blokta alfa YALNIZCA onceki maclarin log-loss'unu
    en aza indirecek sekilde secilir (sizinti yok), blok o alfa ile
    degerlendirilir. fark > 0 ise lig bazli alfa 0.5'i yener; degilse
    0.5 kalir. min_train mac sayisidir (1x2'de satir degil mac).
    """
    df = calib.dropna(subset=["p_model", "p_market"]).copy()
    df["date"] = pd.to_datetime(df["date"])

    rows = []
    for (lg, market), g in df.groupby(["league", "market"]):
        g = g.sort_values("date")
        n_matches = int(g["won"].astype(bool).sum()) if market == "1x2" else len(g)
        picked, ll_fix_parts, ll_ad_parts, alphas = [], [], [], []
        start, last = g["date"].min(), g["date"].max()
        while start <= last:
            end = start + pd.Timedelta(days=retrain_days)
            block = g[(g["date"] >= start) & (g["date"] < end)]
            train = g[g["date"] < start]
            n_train = (int(train["won"].astype(bool).sum())
                       if market == "1x2" else len(train))
            if len(block) and n_train >= min_train:
                alpha = min(grid, key=lambda a: _blend_ll(train, a))
                alphas.append(alpha)
                picked.append(block)
                ll_fix_parts.append(_blend_ll(block, 0.5) * len(block))
                ll_ad_parts.append(_blend_ll(block, alpha) * len(block))
            start = end
        if not picked:
            continue
        n_rows = sum(len(b) for b in picked)
        ll_fix = sum(ll_fix_parts) / n_rows
        ll_ad = sum(ll_ad_parts) / n_rows
        rows.append({"league": lg, "market": market, "mac": n_matches,
                     "ll_05": ll_fix, "ll_alpha": ll_ad,
                     "fark": ll_fix - ll_ad,
                     "alpha_med": float(np.median(alphas))})
    return pd.DataFrame(rows).sort_values(["market", "fark"],
                                          ascending=[True, False])


def _gated_totals(records: pd.DataFrame) -> pd.DataFrame:
    """Alt/ust lig degerlendirmesinin ORTAK bahis evreni: shin + totals +
    fiyat tavani + EV penceresi. recommended_totals_leagues ile
    league_gate_table ayni evreni okur — ayrisirlarsa oneri ile disiplinli
    karar farkli veriden konusurdu (tutarlilik _tradeable/gate_reason
    deseninin buradaki karsiligi)."""
    from .value import MAX_EV, MAX_PRICE_TOTALS

    df = records[(records["devig"] == "shin") & (records["market"] == "totals")]
    return df[(df["price"] <= MAX_PRICE_TOTALS)
              & (df["ev"] >= EV_THRESHOLD) & (df["ev"] <= MAX_EV)]


def recommended_totals_leagues(records: pd.DataFrame,
                               calib: pd.DataFrame) -> set[str]:
    """Alt/ust lig kapisi icin iki kriterli evrensel ON-ELEME:
    (1) kalibrasyon becerisi: blend log-loss < piyasa log-loss (skill > 0)
    (2) kapili ROI kaniti: yapisal kapilar + EV penceresi altinda Kelly ROI > 0
    Iki kriter birden saglanmali. NOKTA TAHMINIDIR — kapi karari icin
    disiplinli tablo league_gate_table'dir (Y-09 kapanisi, 2026-07-31)."""
    skill = league_skill_table(calib)
    skilled = set(skill[skill["skill"] > 0]["league"])

    df = _gated_totals(records)
    profitable = set()
    for lg, g in df.groupby("league"):
        stake = g["stake_kelly"].sum()
        if stake > 0 and (g["stake_kelly"] * g["pnl_flat"]).sum() / stake > 0:
            profitable.add(lg)
    return skilled & profitable


# ---- Y-09 kapanisi (2026-07-31): lig kapisi istatistik disiplini ----------
# Esikler SONUC GORULMEDEN donduruldu (H2 dersi: asgari esik konmadan
# kosulan sinav "gecti" diyemez). Emsaller:
#   GATE_MIN_BETS = 100   — lig-blend ROI reddinde 499->38 cokusu + P1'in
#                           n=18'le "yetersiz" sayilmasi: kucuk orneklem
#                           kapi karari tasiyamaz
#   GATE_MIN_DAYS = 10    — monitor.CLV_MIN_DAYS ile ayni kume-sayisi tabani
#   GATE_MIN_MATCHES = 150 — xg_model.alpha_table min_train emsali
#   GATE_CONF = 0.95 tek yonlu, GATE_BOOT_N = 10.000 tohumlu —
#                           arastirma/ileri_donem_sinavi.py (GUVEN/BOOT_N)
# Karar cok-testlidir: ayni tabloda N lig birden sinanir. Lig basina null
# birlesimdir — H0: (skill<=0) VEYA (ROI<=0) — ve bunun gecerli p-degeri
# max(skill_p, roi_p)'dir (intersection-union testi); Holm bu IUT p'leri
# uzerinde TEK aile olarak kosar, boylece yanlis-GECER siniri (FWER %5)
# TABLO GENELIDIR. (Ilk tasarimdaki iki ayri aile lig basina gecerliydi ama
# tablo geneli sinir %10'a cikiyordu — olculdu %9.6, inceleme bulgusu; IUT
# bicimi her vakada yalnizca SIKILASTIRIR.) Kapi YALNIZCA SIKILASTIRIR:
# tablo oneridir, value.TOTALS_VALUE_LEAGUES yine insan karari + raporla
# guncellenir (dokunulmaz ilke).
GATE_MIN_BETS = 100
GATE_MIN_DAYS = 10
GATE_MIN_MATCHES = 150
GATE_CONF = 0.95
GATE_BOOT_N = 10_000
GATE_SEED = 20260731


def _holm(pvals: dict[str, float]) -> dict[str, float]:
    """Holm-Bonferroni adim-asagi duzeltmesi (scipy'siz).

    p'ler kucukten buyuge siralanir; i. p (m-i) ile carpilir, monotonluk
    korunur, 1'de kirpilir. Aile hatasi (FWER) kontrolu Bonferroni'den
    daha guclu, ek varsayimsiz."""
    sirali = sorted(pvals, key=lambda k: pvals[k])
    m = len(sirali)
    duz: dict[str, float] = {}
    kosan = 0.0
    for i, k in enumerate(sirali):
        kosan = max(kosan, min(1.0, (m - i) * pvals[k]))
        duz[k] = kosan
    return duz


def _iut_holm(skill_p: dict[str, float],
              roi_p: dict[str, float]) -> dict[str, float]:
    """Lig basina IUT p-degeri (=max(skill_p, roi_p)) uzerinde tek Holm
    ailesi — GECER karari icin tablo-geneli FWER %5 garantisi."""
    return _holm({lg: max(skill_p[lg], roi_p[lg]) for lg in skill_p})


def _gun_kumeli_oran(pay: np.ndarray, payda: np.ndarray, rng,
                     n: int) -> np.ndarray:
    """Gun-kumeli bootstrap, oran istatistigi icin VEKTORLU: gunler yerine
    koymali cekilir, istatistik = sec(pay).sum() / sec(payda).sum().

    ileri_donem_sinavi.py'nin concat'li kalibiyla ayni orneklem dagilimini
    verir (istatistik gun-toplamlarindan tam olarak yeniden kurulabilir)
    ama 10.000 orneklemi milisaniyelerde alir."""
    g = len(pay)
    idx = rng.integers(0, g, size=(n, g))
    pay_t = pay[idx].sum(axis=1)
    payda_t = payda[idx].sum(axis=1)
    return np.where(payda_t > 0, pay_t / np.where(payda_t > 0, payda_t, 1.0),
                    0.0)


def _rng_for(lig: str):
    """Lig basina deterministik ve GIRDI-SIRASINDAN BAGIMSIZ akis: tohum
    (GATE_SEED, lig adi baytlari) dizisinden turetilir."""
    return np.random.default_rng([GATE_SEED, *lig.encode("utf-8")])


def league_gate_table(records: pd.DataFrame,
                      calib: pd.DataFrame) -> pd.DataFrame:
    """Y-09 disiplinli lig-kapisi tablosu (alt/ust).

    Lig basina: bahis/gun/mac sayilari (min-N), gun-kumeli bootstrap ile
    skill (ll_piyasa - ll_blend, tum maclar) ve kapili Kelly ROI icin tek
    yonlu %95 alt siniri + ham p + Holm-duzeltilmis p, ve karar:
      VERI-YETERSIZ: min-N esiklerinden biri saglanmiyor (test AILESINE
                     girmez — on-kayitli dislama, p-avlamaya kapali)
      GECER        : iki ailede de Holm-duzeltilmis p < 1-GATE_CONF
      KALIR        : digerleri
    p tek yonludur (H0: etki <= 0): p = (#[orneklem <= 0] + 1) / (n + 1).
    """
    eps = 1e-12
    cal = calib[calib["market"] == "totals"].copy()
    cal["won"] = cal["won"].astype(float)
    cal["p_blend"] = BLEND * cal["p_model"] + (1 - BLEND) * cal["p_market"]
    for col in ("p_blend", "p_market"):
        p = cal[col].clip(eps, 1 - eps)
        cal["ll_" + col] = -(cal["won"] * np.log(p)
                             + (1 - cal["won"]) * np.log(1 - p))
    bets = _gated_totals(records).copy()
    bets["_pay"] = bets["stake_kelly"] * bets["pnl_flat"]

    rows = []
    adaylar = sorted(set(cal["league"]) & set(bets["league"]))
    for lg in adaylar:
        c = cal[cal["league"] == lg]
        b = bets[bets["league"] == lg]
        n_bahis, n_mac = len(b), len(c)
        n_gun = b["date"].nunique()
        satir = {"league": lg, "bahis": n_bahis, "gun": n_gun, "mac": n_mac,
                 "skill": float(c["ll_p_market"].mean()
                                - c["ll_p_blend"].mean()),
                 "roi_kelly": float((b["_pay"].sum() / b["stake_kelly"].sum())
                                    if b["stake_kelly"].sum() > 0 else 0.0)}
        if (n_bahis < GATE_MIN_BETS or n_gun < GATE_MIN_DAYS
                or n_mac < GATE_MIN_MATCHES):
            satir.update({"skill_alt": np.nan, "skill_p": np.nan,
                          "roi_alt": np.nan, "roi_p": np.nan,
                          "karar": "VERI-YETERSIZ"})
            rows.append(satir)
            continue
        rng = _rng_for(lg)
        # skill: gun toplamlari (ll_piyasa - ll_blend) / mac sayisi
        cg = c.groupby("date").agg(fark=("ll_p_market", "sum"),
                                   fark_b=("ll_p_blend", "sum"),
                                   n=("won", "size"))
        s_orn = _gun_kumeli_oran((cg["fark"] - cg["fark_b"]).to_numpy(),
                                 cg["n"].to_numpy(dtype=float),
                                 rng, GATE_BOOT_N)
        # kapili Kelly ROI: gun toplamlari (stake*pnl) / stake
        bg = b.groupby("date").agg(pay=("_pay", "sum"),
                                   payda=("stake_kelly", "sum"))
        r_orn = _gun_kumeli_oran(bg["pay"].to_numpy(),
                                 bg["payda"].to_numpy(),
                                 rng, GATE_BOOT_N)
        alt_q = 100 * (1 - GATE_CONF)
        satir.update({
            "skill_alt": float(np.percentile(s_orn, alt_q)),
            "skill_p": float((np.sum(s_orn <= 0) + 1) / (GATE_BOOT_N + 1)),
            "roi_alt": float(np.percentile(r_orn, alt_q)),
            "roi_p": float((np.sum(r_orn <= 0) + 1) / (GATE_BOOT_N + 1)),
            "karar": "",  # Holm sonrasi doldurulur
        })
        rows.append(satir)

    tablo = pd.DataFrame(rows)
    if tablo.empty:
        return tablo
    tablo["p_holm"] = np.nan
    test_edilen = tablo[tablo["karar"] != "VERI-YETERSIZ"]
    if not test_edilen.empty:
        qh = _iut_holm(dict(zip(test_edilen["league"], test_edilen["skill_p"])),
                       dict(zip(test_edilen["league"], test_edilen["roi_p"])))
        esik = 1 - GATE_CONF
        for i in test_edilen.index:
            lg = tablo.at[i, "league"]
            tablo.at[i, "p_holm"] = qh[lg]
            tablo.at[i, "karar"] = "GECER" if qh[lg] < esik else "KALIR"
    return tablo.sort_values("league").reset_index(drop=True)


# --- ANA METRIK: nokta tahmini YANINDA BELIRSIZLIK ----------------------
# 7. bagimsiz inceleme (2026-08-18) hakliydi: "uretim esdegeri +%2,60"
# yillardir NOKTA TAHMINI olarak yayimlaniyordu ve yaninda hicbir belirsizlik
# olcusu yoktu. Ayni kanonik defterde LIG BAZLI versiyonu (Y-09) zaten
# gun-kumeli bootstrap ile olculmus ve "hicbir lig ayirt edilemiyor" diye
# yayimlanmisti (raporlar/y09_lig_kapisi_2026-07-31.md); eksik olan,
# HAVUZLANMIS mansete o disiplinin tasinmamasiydi.
#
# Aralik KODDA uretilir, proza icinde ikinci kez yazilmaz — makas
# SLIP_ROI_KELLY dersinin ayni uygulamasi: defter yeniden uretilirse aralik
# da kendiliginden guncellenir.
#
# IKI YONLU %95: kapi tablosu (GATE_CONF) TEK YONLUDUR cunku orada soru
# "sifirdan buyuk oldugunu kanitlayabiliyor muyuz"dur; burada soru "beklenti
# ne kadar belirsiz"dir, yani iki uc da bilgidir.
METRIC_CONF = 0.95


def _metrik_araligi(gun: pd.DataFrame, pay_kol: str, payda_kol: str,
                    rng) -> tuple[float, float]:
    """Gun-kumeli bootstrap ile oran istatistiginin iki yonlu araligi."""
    orn = _gun_kumeli_oran(gun[pay_kol].to_numpy(dtype=float),
                           gun[payda_kol].to_numpy(dtype=float),
                           rng, GATE_BOOT_N)
    q = 100 * (1 - METRIC_CONF) / 2
    return float(np.percentile(orn, q)), float(np.percentile(orn, 100 - q))


def headline_metric_table(gated: pd.DataFrame, slip_rate: float) -> pd.DataFrame:
    """Ana metrik satirlari: nokta tahmini + gun-kumeli %95 aralik.

    UC SATIR ve ucu de AYRI bir soruya cevap verir:
      - "tam akis"     : kanit defteri (ayni macin birden cok secimi dahil)
      - "tek secim"    : YAYINLANAN uretim gorunumu (coupon._pool kurali)
      - "EV slipli fiyattan": AYNI kural, ama giris kapisi ALINABILIR
        fiyattan uygulanmis.

    UCUNCU SATIRIN GEREKCESI (olculdu 2026-08-18, 7. inceleme turunda
    cikti ve depoda hicbir yerde kayitli degildi): yayinlanan satir EV
    penceresini MAX fiyattan uygular, sonra slip'i uygular. Yani EV>=%2
    giris kurali ALINAMAYACAK bir fiyattan degerlendirilir ve slipli
    fiyatta EV'si esigin altina duesen ayaklar hala sayilir. Canli akis o
    ayaklari ACMAZ — value.py EV'yi tarama anindaki fiyattan hesaplar.
    Fark bacak SECIMINDEN degil (ortak maclarin ~%0,4'unde secilen bacak
    degisir), tamamen ayak SAYISINDAN gelir.

    Yayinlanan satir DUSURULMEDI: iki satir da basilir ve fark gorunur
    kalir — "daha iyi goruneni sec" davranisindan kacinmak icin.
    """
    from .value import ACTIVE_LEAGUES, MAX_EV

    aktif = gated[gated["league"].isin(ACTIVE_LEAGUES)]
    if aktif.empty:
        return pd.DataFrame(columns=["ad", "n", "duz", "duz_alt", "duz_ust",
                                     "kelly", "kelly_alt", "kelly_ust"])
    ak = aktif[aktif["ev"] <= MAX_EV + 1e-12]
    slipli = (aktif["price"] * (1 - slip_rate)).clip(lower=1.01)
    eff = single_pick_per_match(scenario_frame(aktif, slipli), ev_col="ev_eff")

    def _slip_pnl(g: pd.DataFrame) -> np.ndarray:
        f = (g["price"] * (1 - slip_rate)).clip(lower=1.01)
        return np.where(g["won"], f - 1.0, -1.0)

    adaylar = [
        ("tam akis (kanit defteri)", ak, _slip_pnl(ak), ak["stake_kelly"]),
        ("tek secim (uretim GORUNUMU)", single_pick_per_match(ak), None, None),
        ("tek secim (EV slipli fiyattan)", eff,
         eff["pnl_eff"].to_numpy(), eff["stake_eff"]),
    ]
    rows = []
    for ad, g, pnl, stake in adaylar:
        if g.empty:
            continue
        if pnl is None:
            pnl, stake = _slip_pnl(g), g["stake_kelly"]
        d = pd.DataFrame({"date": g["date"].to_numpy(), "pnl": np.asarray(pnl),
                          "stake": np.asarray(stake, dtype=float)})
        d["kpay"] = d["stake"] * d["pnl"]
        gun = d.groupby("date").agg(pnl_top=("pnl", "sum"), n=("pnl", "size"),
                                    kpay=("kpay", "sum"),
                                    stake=("stake", "sum"))
        duz_alt, duz_ust = _metrik_araligi(gun, "pnl_top", "n", _rng_for(ad))
        k_alt, k_ust = _metrik_araligi(gun, "kpay", "stake",
                                       _rng_for(ad + "|kelly"))
        pay = float(d["stake"].sum())
        rows.append({
            "ad": ad, "n": int(len(g)), "gun": int(len(gun)),
            "duz": float(d["pnl"].mean()),
            "duz_alt": duz_alt, "duz_ust": duz_ust,
            "kelly": float(d["kpay"].sum() / pay) if pay > 0 else 0.0,
            "kelly_alt": k_alt, "kelly_ust": k_ust,
        })
    return pd.DataFrame(rows)


def print_analysis(records: pd.DataFrame,
                   calib: pd.DataFrame | None = None) -> None:
    for col in ("date", "price_b365"):
        if col not in records.columns:
            print(f"Kayitlarda '{col}' kolonu yok — once backtest-roi'yi bu "
                  "surumle yeniden kosun (eski kayit dosyasini yedekleyin).")
            return
    records = records.copy()
    records["date"] = pd.to_datetime(records["date"])
    gated = apply_gates(records)
    if gated.empty:
        print("Yapisal kapilardan gecen bahis yok.")
        return

    print("\n=== EV dilimleri (yapisal kapilar, EV tavansiz) ===")
    for r in ev_bucket_table(gated).itertuples():
        print(f"  {str(r.dilim):7s}: {r.bahis:5d} bahis | "
              f"ROI duz {r.roi_duz:+6.1%} | ROI kelly {r.roi_kelly:+6.1%}")

    scenarios = [
        ("max (17 sirket)", gated["price"]),
        ("max - %2 slip", (gated["price"] * 0.98).clip(lower=1.01)),
        ("max - %3 slip", (gated["price"] * 0.97).clip(lower=1.01)),
        ("piyasa ort. (Avg)", gated["price_b365"]),
    ]
    print("\n=== Senaryolar (EV penceresi + ceyrek Kelly, kasa simulasyonu) ===")
    print(f"  {'senaryo':16s} {'bahis':>5s} {'ROI duz':>8s} {'ROI kelly':>9s} "
          f"{'buyume':>8s} {'MDD':>7s} {'Sharpe':>6s}")
    for name, prices in scenarios:
        frame = scenario_frame(gated, prices)
        risk = risk_metrics(frame)
        if frame.empty:
            print(f"  {name:16s}     0 bahis acilmadi")
            continue
        stake = frame["stake_eff"].sum()
        roi_kelly = ((frame["stake_eff"] * frame["pnl_eff"]).sum() / stake
                     if stake > 0 else 0.0)
        print(f"  {name:16s} {risk['n']:5d} {frame['pnl_eff'].mean():+8.1%} "
              f"{roi_kelly:+9.1%} {risk['buyume']:+8.1%} {risk['mdd']:7.1%} "
              f"{risk['sharpe']:6.2f}")
    print("\n  (buyume/MDD/Sharpe: ceyrek Kelly, bilesik kasa, %2.5 tek bahis "
          "tavani; Sharpe haftalik getirilerden yillik)")

    # PRE-CLOSING ARASTIRMA SENARYOSU (3. dis inceleme'nin "uretim esdegeri"
    # gorunumu). Canli akista mac basina TEK secim oynanir ve yalniz AKTIF
    # ligler akistadir - ana beklenti tek-secim satiridir; tam akis kanit
    # defteridir (aday ligler analiz tablolarinda kalir, beklentiye girmez).
    #
    # ETIKET IKI KEZ DUZELTILDI:
    # (1) 2026-08-15 (M2): blok bir donem "CANLI ESDEGERI" diyordu ve bu
    #     FAZLA IDDIAYDI - canli akis tarama anindaki buro kumesinden en iyi
    #     fiyati alir, burasi tarihsel defterdir. "Arastirma senaryosu" oldu;
    #     o gun fiyat evreni "TARIHSEL KAPANIS" saniliyordu.
    # (2) 2026-08-18 (7. bagimsiz inceleme): fiyat evreni OLCULDU ve KAPANIS
    #     DEGIL, PRE-CLOSING cikti - football-data'nin C EKSIZ kolonlari
    #     (ext_odds kolonlariyla %100 esleme; gercek kapanis C'li
    #     kolonlardadir). "Kapanis" sozcugu bu yuzden basliktan KALKTI.
    #     Olcumun ayrintisi ve ikinci sonucu ('bet365' etiketi aslinda
    #     piyasa ORTALAMASI) ext_odds.py docstring'inde.
    # Slip (-%1/ayak) buradaki tek muhafazakar duzeltmedir; kayma, limit ve
    # buro erisimi MODELLENMEZ.
    #
    # ARALIK VE UCUNCU SATIR 2026-08-18'de EKLENDI - ikisi de ayni inceleme
    # turunun bulgusu; gerekceleri headline_metric_table docstring'inde.
    if "match_id" in gated.columns and gated["match_id"].notna().all():
        from .settle import SLIP_RATE

        tablo = headline_metric_table(gated, SLIP_RATE)
        print()
        print("=== Pre-closing arastirma senaryosu (aktif ligler): "
              "mac basina tek secim ===")
        for r in tablo.itertuples():
            print(f"  {r.ad:30s}: {r.n:4d} ayak | "
                  f"duz {r.duz:+6.2%} [{r.duz_alt:+.2%} .. {r.duz_ust:+.2%}] "
                  f"| kelly {r.kelly:+6.2%} "
                  f"[{r.kelly_alt:+.2%} .. {r.kelly_ust:+.2%}]")
        print(f"  (koseli parantez: gun-kumeli bootstrap "
              f"%{METRIC_CONF * 100:.0f} iki yonlu aralik, "
              f"{GATE_BOOT_N:,} orneklem, tohumlu)")
        if not tablo.empty and bool((tablo["duz_alt"] <= 0).any()):
            print("  DIKKAT: aralik SIFIRI ICERIYOR - bu defterle pozitif "
                  "kenar istatistiksel olarak KURULMUS DEGILDIR; nokta "
                  "tahmini beklentidir, kanit degil.")
        print("  (slippage -%1 dahil; canli kupon havuzu mac basina EV-max "
              "tek secim birakir - coupon._pool)")
        print("  (fiyat evreni TARIHSEL PRE-CLOSING defteridir, canli tarama "
              "degil - bu satir canli getiri GARANTISI degil arastirma "
              "senaryosudur; ileriye donuk hakem policy_replay + CLV)")

    base = scenario_frame(gated, gated["price"])
    if not base.empty:
        # dict degerleri karisik (float / tuple) -> anotasyonsuz halde
        # eleman tipi 'object' cikiyor ve **kw gecersiz sayiliyordu (H4).
        # "(mevcut)" ETIKETI 2026-08-16'da Kelly/4'ten Kelly/8'e TASINDI.
        # Uretim boyutlandirmasi Kelly/8'dir (bankroll.py:107
        # `min(kelly/8, KELLY_CAP)`, value.KELLY_CAP=0.0125) ve bu secim 3.
        # hakem turunda (2026-07) yapildi; defterin `stake_kelly` kolonu
        # CEYREK Kelly/%2.5 tavanla kaydedildigi icin uretim tam yarisidir
        # (butce.py:67 `kelly8 = stake_kelly / 2.0`) — yani Kelly/4 satiri
        # DEFTERIN tabani, uretim politikasi DEGIL. Etiket bunu soylemiyordu
        # ve okuyan kisi buyume/MDD beklentisini YANLIS satirdan okuyordu
        # (+%106,4 / -%40 yerine gercek politika +%50,2 / -%22,1).
        variants: list[tuple[str, dict]] = [
            ("Kelly/4 (defter tabani)", {}),
            ("Kelly/8 (uretim)", {"stake_scale": 0.5}),
            ("Kelly/4 + fren", {"brake": (0.15, 0.5)}),
            ("Kelly/8 + fren", {"stake_scale": 0.5, "brake": (0.15, 0.5)}),
        ]
        print("\n=== Kasa yonetimi varyantlari (max senaryosu) ===")
        # Kolon genisligi en uzun etikete gore (23) — 18'de kaliyordu ve
        # "Kelly/4 (defter tabani)" hizayi bozuyordu.
        print(f"  {'varyant':23s} {'buyume':>8s} {'MDD':>7s} {'Sharpe':>6s}")
        for name, kw in variants:
            r = risk_metrics(base, **kw)
            print(f"  {name:23s} {r['buyume']:+8.1%} {r['mdd']:7.1%} "
                  f"{r['sharpe']:6.2f}")
        print("  (fren: kasa zirveden -%15 dusukken paylar yariya iner; "
              "zirveye yaklasinca kalkar)")

    if calib is not None and not calib.empty:
        from .value import TOTALS_VALUE_LEAGUES

        print("\n=== Alt/ust lig kapisi: kalibrasyon becerisi (tum maclar) ===")
        print(f"  {'lig':4s} {'mac':>5s} {'LL blend':>9s} {'LL piyasa':>9s} "
              f"{'skill':>8s}")
        for r in league_skill_table(calib).itertuples():
            print(f"  {r.league:4s} {r.mac:5d} {r.ll_blend:9.4f} "
                  f"{r.ll_market:9.4f} {r.skill:+8.4f}")
        rec = recommended_totals_leagues(records, calib)
        print(f"\n  Iki kriterli ON-ELEME (skill>0 VE kapili ROI>0, nokta "
              f"tahmini): {sorted(rec) or 'yok'}")

        print("\n=== Y-09 lig kapisi: istatistik disiplinli karar tablosu "
              "(alt/ust) ===")
        print(f"  esikler (donduruldu 2026-07-31): bahis>={GATE_MIN_BETS}, "
              f"gun>={GATE_MIN_DAYS}, mac>={GATE_MIN_MATCHES}; gun-kumeli "
              f"bootstrap ({GATE_BOOT_N:,} orneklem, tohumlu), tek yonlu "
              f"%{GATE_CONF * 100:.0f}; Holm TEK aile — lig basina IUT "
              "p=max(skill_p, roi_p), FWER %5 TABLO GENELI")
        gate = league_gate_table(records, calib)
        if gate.empty:
            print("  (iki kayit dosyasinin kesisiminde lig yok)")
        else:
            print(f"  {'lig':4s} {'bahis':>5s} {'gun':>4s} {'mac':>5s} "
                  f"{'skill':>8s} {'sk_alt':>8s} {'p_s':>6s} "
                  f"{'ROIk':>7s} {'ROI_alt':>8s} {'p_r':>6s} "
                  f"{'p(Holm)':>7s}  karar")
            for r in gate.itertuples():
                if r.karar == "VERI-YETERSIZ":
                    print(f"  {r.league:4s} {r.bahis:5d} {r.gun:4d} "
                          f"{r.mac:5d} {r.skill:+8.4f} {'—':>8s} {'—':>6s} "
                          f"{r.roi_kelly:+7.1%} {'—':>8s} {'—':>6s} "
                          f"{'—':>7s}  {r.karar}")
                else:
                    print(f"  {r.league:4s} {r.bahis:5d} {r.gun:4d} "
                          f"{r.mac:5d} {r.skill:+8.4f} {r.skill_alt:+8.4f} "
                          f"{r.skill_p:6.3f} {r.roi_kelly:+7.1%} "
                          f"{r.roi_alt:+8.1%} {r.roi_p:6.3f} "
                          f"{r.p_holm:7.3f}  {r.karar}")
        print(f"  Mevcut kapi (value.py): {sorted(TOTALS_VALUE_LEAGUES)}")
        print("  Tablo ONERIDIR (Y-09 disiplini: min-N + gun-kumeli alt "
              "sinir + Holm) — TOTALS_VALUE_LEAGUES yine insan karari + "
              "raporla guncellenir; kapi yalnizca SIKILASTIRIR.")

        if {"mu", "goals"}.issubset(calib.columns):
            overlays = [
                ("NB overlay testi: Poisson yerine Negatif Binom?",
                 nb_overlay_table,
                 "(fark > 0: NB daha iyi kalibre; par ~1000 ise sacilim yok, "
                 "Poisson yeterli)", "{:7.0f}"),
                ("ZIP overlay testi: Poisson yerine sifir-sisirilmis Poisson?",
                 zip_overlay_table,
                 "(fark > 0: ZIP daha iyi kalibre; par ~0 ise fazladan golsuz "
                 "mac yok, Poisson yeterli)", "{:7.3f}"),
            ]
            for title, fn, note, fmt in overlays:
                print(f"\n=== {title} ===")
                print(f"  {'lig':6s} {'mac':>5s} {'LL DC':>8s} {'LL ovl':>8s} "
                      f"{'fark':>8s} {'par':>7s}")
                for r in fn(calib).itertuples():
                    par = (fmt.format(r.par_med)
                           if np.isfinite(r.par_med) else "      -")
                    print(f"  {r.league:6s} {r.mac:5d} {r.ll_dc:8.4f} "
                          f"{r.ll_ov:8.4f} {r.fark:+8.4f} {par}")
                print(f"  {note}")

        if (calib["market"] == "1x2").any():
            print("\n=== Lig bazli harman agirligi (alfa) sinavi: "
                  "sabit 0.5'e karsi ===")
            print(f"  {'lig':5s} {'market':7s} {'mac':>5s} {'LL 0.5':>8s} "
                  f"{'LL alfa':>8s} {'fark':>8s} {'alfa_med':>8s}")
            atab = alpha_table(calib)
            for r in atab.itertuples():
                print(f"  {r.league:5s} {r.market:7s} {r.mac:5d} "
                      f"{r.ll_05:8.4f} {r.ll_alpha:8.4f} {r.fark:+8.4f} "
                      f"{r.alpha_med:8.2f}")
            winners = atab[atab["fark"] > 0]
            print(f"\n  fark > 0 (alfa 0.5'i yendi): {len(winners)}/{len(atab)} "
                  "lig+market. (alfa yalnizca onceki maclardan secilir; "
                  "kaybederse 0.5 kalir)")
