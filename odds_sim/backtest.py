"""Geriye donuk test: model gecmiste kullanilssaydi ne kadar isabetli olurdu?

Ilk 2 sezon sadece egitim (burn-in) olarak kullanilir; sonraki her mac,
yalnizca kendinden ONCEKI maclarla egitilmis modelle tahmin edilir. Model her
retrain_days gunde bir yeniden egitilir.

Olculen metrikler (1X2):
- log-loss  (dusuk = iyi; rastgele tahmin 1.0986)
- Brier skoru (dusuk = iyi)
- isabet orani (en yuksek olasilikli sonuc tuttu mu)
- kalibrasyon tablosu (model %X diyorsa gercekte %X mi oluyor?)
"""

from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd

from .model import DixonColes

OUTCOME_INDEX = {"H": 0, "D": 1, "A": 2}

# football-data.co.uk kapsamindaki ligler: bunlarda 'settled' maclar egitime
# ALINMAZ (ayni mac gecmis veride 'finished' olarak da gelir, cift sayilirdi).
# T1/B1 2026-07-24'te eklendi: daily artik onlari da ana siteden tazeliyor —
# eski ("settled tek kaynak") varsayimi kalsaydi sezon icinde FD-finished +
# OA-settled ayni maci IKI KEZ egitime sokardi. Kapsam disi kalan yalniz
# feeder T1B'dir (kaynagi yok) ama feeder'lar zaten OA'dan beslenmez.
FOOTBALL_DATA_COVERED = {"E0", "D1", "SP1", "I1", "F1", "T1", "B1"}

# Ust ligin beslendigi alt lig: egitim havuzuna dahil edilir ki lige yeni cikan
# takimlar varsayilan yerine gercek maclarla derecelensin. Iki lig arasinda inip
# cikan takimlar iki olcegi birbirine baglar (ortak takim ciapasi).
# B1B 2026-08-08'de eklendi (Hakan onayi; mini sinav + karar dosyasi
# raporlar/b1b_mini_sinav_2026-08-08.md — 12 cipa kimlik, nokta etki
# feeder lehine +0.0039, fallback'ten kurtulan 10/14 mac).
FEEDER_LEAGUE = {"T1": "T1B", "E0": "E0B", "D1": "D1B",
                 "SP1": "SP1B", "I1": "I1B", "F1": "F1B", "B1": "B1B"}


def load_league(conn, league: str, include_feeder: bool = True) -> pd.DataFrame:
    leagues = [league]
    if include_feeder and league in FEEDER_LEAGUE:
        leagues.append(FEEDER_LEAGUE[league])
    statuses = ("finished",) if league in FOOTBALL_DATA_COVERED else ("finished", "settled")
    df = pd.read_sql_query(
        f"""SELECT league, season, match_date, home_team, away_team, fthg, ftag, ftr,
                   xg_h, xg_a, xg_source
            FROM matches WHERE league IN ({','.join('?' * len(leagues))})
                  AND ftr IS NOT NULL
                  AND status IN ({','.join('?' * len(statuses))})
            ORDER BY match_date""",
        conn, params=(*leagues, *statuses),
    )
    df["match_date"] = pd.to_datetime(df["match_date"].str[:10])
    # settled maclarda sezon kodu yoktur; tarihten turet (sezon Agustos'ta baslar)
    start_year = df["match_date"].dt.year.where(df["match_date"].dt.month >= 8,
                                                df["match_date"].dt.year - 1)
    derived = (start_year % 100).astype(str).str.zfill(2) \
        + ((start_year + 1) % 100).astype(str).str.zfill(2)
    df["season"] = df["season"].fillna(derived)
    return df


def run_backtest(df: pd.DataFrame, retrain_days: int = 28, xi: float = 0.001,
                 test_league: str | None = None,
                 blend_alpha: float | None = None,
                 prior: dict | None = None) -> pd.DataFrame:
    """Her test maci icin (pH, pD, pA, gercek sonuc) satirlari dondurur.

    test_league verilirse yalnizca o ligin maclari test edilir (alt lig maclari
    egitimde kullanilir ama test edilmez).

    blend_alpha verilirse A+B harmani test edilir (xg_model.Ensemble): her
    egitim penceresinde Model B xG'li maclardan fit edilir, xG'si yetersiz
    donem/takimlarda agirlik kendiliginden 0'a duser. Cikti 'w' kolonu maca
    uygulanan gercek agirliktir. SINAV YOLUDUR — canli akisa baglamaz.

    prior verilirse Model A onselli fit edilir (DixonColes.fit(prior=...),
    raporlar/onsel_protokol_2026-08-08.md). Ayni statu: SINAV yolu."""
    top = df if test_league is None else df[df["league"] == test_league]
    seasons = sorted(top["season"].unique())
    if len(seasons) < 3:
        raise ValueError("Backtest icin en az 3 sezon veri gerekli (2 sezon burn-in).")
    test_df = top[top["season"].isin(seasons[2:])]

    records = []
    chunk_start = test_df["match_date"].min()
    last_date = test_df["match_date"].max()
    while chunk_start <= last_date:
        chunk_end = chunk_start + timedelta(days=retrain_days)
        chunk = test_df[(test_df["match_date"] >= chunk_start)
                        & (test_df["match_date"] < chunk_end)]
        if len(chunk):
            train = df[df["match_date"] < chunk_start]
            # H4: blend_alpha varsa asagida Ensemble ile degisiyor
            model: Any = DixonColes(xi=xi).fit(train, as_of=chunk_start,
                                               prior=prior)
            if blend_alpha is not None:
                from . import xg_model
                model_b = xg_model.fit_model_b(train, xi=xi, as_of=chunk_start)
                model = xg_model.Ensemble(model, model_b, blend_alpha)
            for row in chunk.itertuples():
                p = model.predict(row.home_team, row.away_team)
                rec = {
                    "match_date": row.match_date,
                    "home_team": row.home_team, "away_team": row.away_team,
                    "pH": p["home"], "pD": p["draw"], "pA": p["away"],
                    "ftr": row.ftr,
                    "fallback": bool(p["unknown"]),
                }
                if blend_alpha is not None:
                    rec["w"] = p["w"]
                records.append(rec)
        chunk_start = chunk_end
    return pd.DataFrame(records)


# ---- O-05: tune-xi kalite kapisi (2026-07-31) ------------------------------
# Izgara secimi "en kucuk log-loss"u tek basina okuyordu — δ esigi, guven
# siniri ve ayri dogrulama dilimi olmadan gurultuye uyum secilebilir, yerlesik
# ξ her taramada oynardi. Kurallar KOSUMDAN ONCE donduruldu (emsallerle):
#   XI_GATE_DELTA = 0.0005     δ_cal (ileri_donem protokolu; ayni metrik
#                              sinifi: ortalama log-loss farki)
#   dogrulama dilimi SON %30 gun — secim ilk %70'te yapilir; kazanan aday
#                              yerlesige karsi yalniz secimin HIC GORMEDIGI
#                              dilimde sinanir (gurultuye uyan aday elenir)
#   gun-kumeli bootstrap, tek yonlu %95, 10.000 orneklem, tohumlu
#                              (Y-09 kapisiyla ayni makine — roi._gun_kumeli_oran)
#   esitlik/yetersizlikte YERLESIK KALIR (HTFT C1/C2 parsimoni emsali)
# Yol haritasi 4 (Optuna surekli ξ) BU KAPIDAN gecmeden acilamaz: kapisiz
# otomasyon yerlesik ξ'leri gurultuyle degistirir.
XI_GATE_DELTA = 0.0005
XI_GATE_CONF = 0.95
XI_GATE_BOOT_N = 10_000
XI_GATE_SEED = 20260731
XI_GATE_VAL_SHARE = 0.30
# Taban KANIT URETEN dilime konur (inceleme bulgusu): toplam-gun tabani
# dogrulama dilimini 3 gune dusurebiliyordu ve 3 kumeli bootstrap
# dejeneredir (uc gunun ucu de sansla pozitifse alt sinir zorunlu > 0;
# olculen yanlis-pozitif 10 gunde %19). monitor.CLV_MIN_DAYS emsali.
XI_GATE_MIN_VAL_DAYS = 10


def _match_ll(results: pd.DataFrame) -> np.ndarray:
    probs = results[["pH", "pD", "pA"]].to_numpy()
    idx = results["ftr"].map(OUTCOME_INDEX).to_numpy()
    return -np.log(np.clip(probs[np.arange(len(probs)), idx], 1e-12, None))


def xi_gate(results_by_xi: dict[float, pd.DataFrame],
            incumbent: float) -> dict:
    """tune-xi kalite kapisi: aday ξ yerlesigi ancak KANITLA degistirir.

    results_by_xi: ξ -> run_backtest ciktisi (ayni df/pencere ile kosulmus).
    Adim 1 (SECIM): gunlerin ilk %70'inde ortalama log-loss en dusuk ξ aday.
    Adim 2 (DOGRULAMA): aday != yerlesik ise, son %30 gunde gunluk toplam
    (ll_yerlesik - ll_aday) farki gun-kumeli bootstrap'la sinanir; kabul
    icin ort. iyilesme >= XI_GATE_DELTA VE tek yonlu %95 alt siniri > 0.
    Aksi her durumda yerlesik kalir. Donen sozluk karari ve kaniti tasir.
    """
    from .roi import _gun_kumeli_oran

    key = ["match_date", "home_team", "away_team"]
    frames = {}
    for xi, r in results_by_xi.items():
        f = r[key].copy()
        f["ll"] = _match_ll(r)
        frames[xi] = f
    if incumbent not in frames:
        raise ValueError(f"yerlesik xi={incumbent:g} izgarada yok — kapi "
                         "yerlesikle kiyas ister (grid'e eklenmeli)")

    gunler = sorted(frames[incumbent]["match_date"].dt.normalize().unique())
    if len(gunler) < 10:
        return {"karar": "VERI-YETERSIZ", "secilen": incumbent,
                "aday": None, "n_gun": len(gunler)}
    kesim = gunler[int(len(gunler) * (1 - XI_GATE_VAL_SHARE)) - 1]

    secim_ll = {}
    for xi, f in frames.items():
        m = f["match_date"].dt.normalize() <= kesim
        secim_ll[xi] = float(f.loc[m, "ll"].mean())
    # dict.get Optional doner ve min'in key sozlesmesini karsilamaz;
    # dogrudan indeksleme hem tipce dogru hem daha acik (H4).
    aday = min(secim_ll, key=lambda k: secim_ll[k])
    sonuc = {"aday": aday, "yerlesik": incumbent, "secim_ll": secim_ll,
             "kesim": kesim}
    if aday == incumbent:
        sonuc.update({"karar": "YERLESIK ZATEN EN IYI", "secilen": incumbent})
        return sonuc

    # dogrulama dilimi: ortak maclarda hizali fark (savunmaci inner-join —
    # ayni kosum ayni maclari uretir ama varsayim degil kanit olsun)
    a = frames[incumbent].merge(frames[aday], on=key,
                                suffixes=("_inc", "_aday"))
    a = a[a["match_date"].dt.normalize() > kesim]
    if a.empty:
        sonuc.update({"karar": "YERLESIK KALIR (dogrulama dilimi bos)",
                      "secilen": incumbent})
        return sonuc
    a["fark"] = a["ll_inc"] - a["ll_aday"]  # >0: aday daha iyi
    g = a.groupby(a["match_date"].dt.normalize()).agg(
        pay=("fark", "sum"), payda=("fark", "size"))
    if len(g) < XI_GATE_MIN_VAL_DAYS:
        sonuc.update({"karar": f"YERLESIK KALIR (dogrulama dilimi yetersiz: "
                               f"{len(g)} gun < {XI_GATE_MIN_VAL_DAYS})",
                      "secilen": incumbent})
        return sonuc
    rng = np.random.default_rng([XI_GATE_SEED])
    orn = _gun_kumeli_oran(g["pay"].to_numpy(),
                           g["payda"].to_numpy(dtype=float),
                           rng, XI_GATE_BOOT_N)
    iyilesme = float(g["pay"].sum() / g["payda"].sum())
    alt = float(np.percentile(orn, 100 * (1 - XI_GATE_CONF)))
    p = float((np.sum(orn <= 0) + 1) / (XI_GATE_BOOT_N + 1))
    gecti = iyilesme >= XI_GATE_DELTA and alt > 0
    sonuc.update({
        "dogrulama": {"n": int(len(a)), "n_gun": int(len(g)),
                      "iyilesme": iyilesme, "alt": alt, "p": p},
        "karar": "ADAY GECER" if gecti else "YERLESIK KALIR",
        "secilen": aday if gecti else incumbent,
    })
    return sonuc


def evaluate(results: pd.DataFrame) -> dict:
    """Tahmin kalitesi ozetleri.

    baseline_log_loss EX-POST frekans bazidir (O-06): degerlendirme setinin
    kendi H/D/A frekanslarini soyleyen "model" — deploy edilebilir bir
    baslangic modeli DEGIL, tanimlayici referanstir. Kendi test setine
    baktigi icin gercek bir sabit-frekans modelinden GUCLUDUR; onu gecmek
    daha zordur, yani "bilgi katkisi VAR" hukmu muhafazakar taraftadir.
    """
    probs = results[["pH", "pD", "pA"]].to_numpy()
    actual_idx = results["ftr"].map(OUTCOME_INDEX).to_numpy()
    onehot = np.eye(3)[actual_idx]

    p_actual = np.clip(probs[np.arange(len(probs)), actual_idx], 1e-12, None)
    log_loss = float(-np.log(p_actual).mean())
    brier = float(((probs - onehot) ** 2).sum(axis=1).mean())
    accuracy = float((probs.argmax(axis=1) == actual_idx).mean())

    # sabit baz cizgisi: tum test setinin H/D/A frekanslarini soyleyen "model"
    freq = onehot.mean(axis=0)
    baseline_log_loss = float(-np.log(np.clip(freq[actual_idx], 1e-12, None)).mean())

    return {
        "n": len(results),
        "log_loss": log_loss,
        "baseline_log_loss": baseline_log_loss,
        "uniform_log_loss": float(np.log(3)),
        "brier": brier,
        "accuracy": accuracy,
        "home_rate": float(freq[0]), "draw_rate": float(freq[1]), "away_rate": float(freq[2]),
    }


def calibration_table(results: pd.DataFrame, n_bins: int = 5) -> pd.DataFrame:
    """Tum (mac, sonuc) ciftleri uzerinden: tahmin edilen olasilik ile gerceklesme orani."""
    probs = results[["pH", "pD", "pA"]].to_numpy().ravel()
    actual_idx = results["ftr"].map(OUTCOME_INDEX).to_numpy()
    hits = np.eye(3)[actual_idx].ravel()
    bins = np.minimum((probs * n_bins).astype(int), n_bins - 1)
    rows = []
    for b in range(n_bins):
        mask = bins == b
        if mask.sum() == 0:
            continue
        rows.append({
            "aralik": f"{b / n_bins:.0%}-{(b + 1) / n_bins:.0%}",
            "tahmin_ort": probs[mask].mean(),
            "gerceklesen": hits[mask].mean(),
            "adet": int(mask.sum()),
        })
    return pd.DataFrame(rows)


def print_report(league: str, results: pd.DataFrame) -> None:
    m = evaluate(results)
    print(f"\n=== {league} — {m['n']} test maci ===")
    print(f"  log-loss : model {m['log_loss']:.4f}  |  "
          f"frekans bazi (ex-post) {m['baseline_log_loss']:.4f}  |  "
          f"rastgele {m['uniform_log_loss']:.4f}")
    print(f"  Brier    : {m['brier']:.4f}")
    print(f"  isabet   : {m['accuracy']:.1%}  "
          f"(gercek dagilim: ev {m['home_rate']:.0%} / beraberlik {m['draw_rate']:.0%} / dep {m['away_rate']:.0%})")
    verdict = "modelin bilgi katkisi VAR" if m["log_loss"] < m["baseline_log_loss"] else \
              "model frekans bazini gecemedi"
    print(f"  sonuc    : {verdict}")
    print("\n  Kalibrasyon (model %X diyorsa gercekte ne oluyor?):")
    cal = calibration_table(results)
    for r in cal.itertuples():
        print(f"    {r.aralik:>9s}  tahmin ort {r.tahmin_ort:.3f}  "
              f"gerceklesen {r.gerceklesen:.3f}  (n={r.adet})")
