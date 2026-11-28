"""LOO konsensus sinavi — ON-KAYITLI, VERI GORULMEDEN yazildi.

Protokol: raporlar/loo_konsensus_sinav_protokolu_2026-09-03.md. Bu betik
o belgenin P2 on-sartidir: karar kurali VERI GORULMEDEN surumlenmis ve
tarihlenmis olmali, yoksa "tek bakis" kurali zorlanamaz.

YAZILDIGI ANDA defterin (data/loo_olcum.csv) hicbir SONUC buyuklugu
hesaplanmamisti; bilinen yalnizca kolon semasi (value.loo_yaz) ve satir
sayisiydi (kanit esikleri panosu — sayac, sonuc degil).

IKI MOD:
  --evren-kontrol   YALNIZ orneklem sayaclarini basar. Hicbir SONUC
                    buyuklugu (log-loss, EV farki, ROI) hesaplanmaz.
  (varsayilan)      TAM SINAV. Esikler DOLMAMISSA metrik HIC hesaplanmaz;
                    "SONUC: incomplete" basip cikar.

KAPI SABITLERINE DOKUNMAZ, DB'YE YAZMAZ. Salt okur; cikti stdout +
data/loo_sinav.csv (satir bazli paired defter).
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arastirma import ileri_donem_sinavi  # noqa: E402
from odds_sim import backtest, roi, value  # noqa: E402
from odds_sim.settle import _leg_won  # noqa: E402

# --- ON-KAYITLI ESIKLER — HEPSI BASKA BELGELERIN DONMUS SABITLERINDEN --
# Hicbiri LOO verisinden turetilmemistir (protokol par.6). Buradan
# okunmalari kasitlidir: degistirmek o belgeleri degistirmeyi gerektirir.
MIN_MAC = roi.GATE_MIN_MATCHES          # 150  K1 evreni: sonuclanmis mac
MIN_MAC_GUNU = roi.GATE_MIN_DAYS        # 10   K1 ve K2: ayrik mac gunu
MIN_SATIR_K2 = roi.GATE_MIN_BETS        # 100  K2 evreni: LOO-acilan satir
DELTA_CAL = backtest.XI_GATE_DELTA      # 0.0005 (= ileri_donem DELTA_CAL)
DELTA_ROI = ileri_donem_sinavi.DELTA_ROI  # 0.015 (1.5 puan)
EV_ESIK = roi.EV_THRESHOLD              # 0.02 — daily min_ev ile ayni
GUVEN = 0.95
BOOT_N = 10_000
TOHUM = 20260903                        # cipa tarihinden; kosumdan ONCE sabit
YENIDEN_KURULUM_MIN = 0.95              # P1: plasebo kolunun on kosulu
MARKETLER = ("1x2", "totals")

DEFTER = "data/loo_olcum.csv"
CIKTI = "data/loo_sinav.csv"
ANAHTAR = ["match_id", "market", "outcome"]


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


def _defter(yol: str) -> pd.DataFrame:
    p = Path(yol)
    if not p.is_file():
        return pd.DataFrame(columns=["recorded_at", *ANAHTAR, "league",
                                     "kickoff", "p_model", "p_market",
                                     "p_market_loo", "n_loo", "price",
                                     "bookmaker", "ev", "ev_loo"])
    return pd.read_csv(p)


def _sonuclar(conn, match_ids) -> pd.DataFrame:
    ids = sorted({int(x) for x in match_ids})
    parcalar = []
    for i in range(0, len(ids), 500):
        dilim = ids[i:i + 500]
        parcalar.append(pd.read_sql_query(
            f"""SELECT id AS match_id, fthg, ftag, ftr, date(match_date) AS mac_gunu
                FROM matches WHERE ftr IS NOT NULL
                      AND id IN ({','.join('?' * len(dilim))})""",
            conn, params=tuple(dilim)))
    if not parcalar:
        return pd.DataFrame(columns=["match_id", "fthg", "ftag", "ftr", "mac_gunu"])
    return pd.concat(parcalar, ignore_index=True)


def loo_acilan(league: str, market: str, price: float, ev, ev_loo) -> bool:
    """K2 kumesi: LOO'nun ACTIGI satir — LOO EV'siyle kapidan gecer, yerlesik
    EV'siyle gecmez (protokol par.5 K2)."""
    if ev_loo is None or pd.isna(ev_loo):
        return False
    loo_gecer = ev_loo >= EV_ESIK and value._tradeable(league, market, price, ev_loo)
    std_gecer = (ev is not None and not pd.isna(ev) and ev >= EV_ESIK
                 and value._tradeable(league, market, price, ev))
    return bool(loo_gecer and not std_gecer)


def ikisinde_acik(league: str, market: str, price: float, ev, ev_loo) -> bool:
    """K2 kiyas kolu: iki halde de acilan satir."""
    if ev is None or pd.isna(ev) or ev_loo is None or pd.isna(ev_loo):
        return False
    return bool(ev >= EV_ESIK and value._tradeable(league, market, price, ev)
                and ev_loo >= EV_ESIK
                and value._tradeable(league, market, price, ev_loo))


def _won(df: pd.DataFrame) -> pd.Series:
    return pd.Series([_leg_won(m, o, int(hg), int(ag), str(ftr))
                      for m, o, hg, ag, ftr in zip(df["market"], df["outcome"],
                                                   df["fthg"], df["ftag"],
                                                   df["ftr"])], index=df.index)


def evren_kur(conn, df: pd.DataFrame) -> dict:
    """K0/K1/K2 evrenleri + sayaclar. Sonuc buyuklugu HESAPLANMAZ."""
    df = df[df["market"].isin(MARKETLER)].copy() if len(df) else df.copy()
    toplam = int(len(df))
    dolu_m = df["p_market_loo"].notna() if toplam else pd.Series([], dtype=bool)
    k0 = {}
    if toplam:
        for mk, g in df.groupby("market"):
            k0[str(mk)] = {"satir": int(len(g)),
                           "fail_closed_pay": float(g["p_market_loo"].isna().mean())}
    d = df[dolu_m].sort_values("recorded_at") if toplam else df
    if len(d):
        son = _sonuclar(conn, d["match_id"])
        d = d.merge(son, on="match_id", how="inner")
    k1 = d.drop_duplicates(subset=ANAHTAR, keep="last").copy() if len(d) else d
    k2_maske = pd.Series(
        [loo_acilan(str(lg), str(mk), float(pr), ev, evl)
         for lg, mk, pr, ev, evl in zip(d["league"], d["market"], d["price"],
                                        d["ev"], d["ev_loo"])],
        index=d.index, dtype=bool) if len(d) else pd.Series([], dtype=bool)
    kiyas_maske = pd.Series(
        [ikisinde_acik(str(lg), str(mk), float(pr), ev, evl)
         for lg, mk, pr, ev, evl in zip(d["league"], d["market"], d["price"],
                                        d["ev"], d["ev_loo"])],
        index=d.index, dtype=bool) if len(d) else pd.Series([], dtype=bool)
    k2 = (d[k2_maske].drop_duplicates(subset=ANAHTAR, keep="first").copy()
          if len(d) else d)
    kiyas = (d[kiyas_maske].drop_duplicates(subset=ANAHTAR, keep="first").copy()
             if len(d) else d)
    for parca in (k1, k2, kiyas):
        if len(parca):
            parca["won"] = _won(parca)
            parca.dropna(subset=["won"], inplace=True)
    return {
        "k1": k1, "k2": k2, "kiyas": kiyas,
        "sayac": {
            "satir_toplam": toplam,
            "loo_dolu_satir": int(dolu_m.sum()) if toplam else 0,
            "k0_market": k0,
            "k1_mac": int(k1["match_id"].nunique()) if len(k1) else 0,
            "k1_satir": int(len(k1)),
            "k1_mac_gunu": int(k1["mac_gunu"].nunique()) if len(k1) else 0,
            "k2_satir": int(len(k2)),
            "k2_mac_gunu": int(k2["mac_gunu"].nunique()) if len(k2) else 0,
            "kiyas_satir": int(len(kiyas)),
            "tarih_araligi": ([str(df["recorded_at"].min())[:10],
                               str(df["recorded_at"].max())[:10]]
                              if toplam else None),
        },
    }


def esik_durumu(sayac: dict) -> tuple[bool, list[str]]:
    eksik = []
    if sayac["k1_mac"] < MIN_MAC:
        eksik.append(f"K1 sonuclanmis mac {sayac['k1_mac']} < {MIN_MAC}")
    if sayac["k1_mac_gunu"] < MIN_MAC_GUNU:
        eksik.append(f"K1 mac gunu {sayac['k1_mac_gunu']} < {MIN_MAC_GUNU}")
    if sayac["k2_satir"] < MIN_SATIR_K2:
        eksik.append(f"K2 LOO-acilan satir {sayac['k2_satir']} < {MIN_SATIR_K2}")
    if sayac["k2_mac_gunu"] < MIN_MAC_GUNU:
        eksik.append(f"K2 mac gunu {sayac['k2_mac_gunu']} < {MIN_MAC_GUNU}")
    return (not eksik), eksik


# --- istatistik yardimcilari (gun kumeli, tohumlu) --------------------------
def bernoulli_ll(p, y) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), 1e-12, 1 - 1e-12)
    y = np.asarray(y, dtype=float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def gun_kumeli_ortalama(deger, gunler, rng) -> tuple[float, float, float]:
    """(ortalama, alt, ust) — iki yonlu %95, gun-kumeli bootstrap."""
    s = pd.DataFrame({"d": np.asarray(deger, dtype=float), "g": list(gunler)})
    g = s.groupby("g")["d"].agg(["sum", "count"])
    orn = roi._gun_kumeli_oran(g["sum"].to_numpy(float),
                               g["count"].to_numpy(float), rng, BOOT_N)
    q = 100 * (1 - GUVEN) / 2
    return (float(s["d"].mean()), float(np.percentile(orn, q)),
            float(np.percentile(orn, 100 - q)))


def gun_kumeli_fark_alt_sinir(a, gun_a, b, gun_b, rng) -> float:
    """mean(a) − mean(b) icin tek yonlu alt sinir; gunler birlesik kumeden
    yerine koymali cekilir (iki kol ayni gun kumelerini paylasabilir)."""
    da = pd.DataFrame({"v": np.asarray(a, float), "g": list(gun_a)}).groupby("g")["v"]
    db_ = pd.DataFrame({"v": np.asarray(b, float), "g": list(gun_b)}).groupby("g")["v"]
    gunler = sorted(set(da.groups) | set(db_.groups))
    sa, na = da.sum().reindex(gunler, fill_value=0.0), da.count().reindex(gunler, fill_value=0)
    sb, nb = db_.sum().reindex(gunler, fill_value=0.0), db_.count().reindex(gunler, fill_value=0)
    idx = rng.integers(0, len(gunler), size=(BOOT_N, len(gunler)))
    sa_t, na_t = sa.to_numpy()[idx].sum(axis=1), na.to_numpy(float)[idx].sum(axis=1)
    sb_t, nb_t = sb.to_numpy()[idx].sum(axis=1), nb.to_numpy(float)[idx].sum(axis=1)
    ok = (na_t > 0) & (nb_t > 0)
    fark = sa_t[ok] / na_t[ok] - sb_t[ok] / nb_t[ok]
    return float(np.percentile(fark, 100 * (1 - GUVEN)))


# --- P1: yeniden kurulum + plasebo -----------------------------------------
def yeniden_kur(conn, k1: pd.DataFrame, rng) -> pd.DataFrame:
    """Her K1 satiri icin odds tablosundan konsensusu yeniden kurar
    (recorded_at'ten onceki son kapanis-disi cekim) ve RASTGELE bir tam-
    kumeli buro cikarilmis plasebo olasiligini uretir.

    Donus: k1 + kolonlar `p_market_yk` (yeniden kurulan), `eslesti`
    (|p_market_yk - p_market| < 1e-6), `p_plasebo` (None: kurulamadi).
    """
    if not len(k1):
        k1 = k1.copy()
        k1["p_market_yk"], k1["eslesti"], k1["p_plasebo"] = [], [], []
        return k1
    ids = sorted({int(x) for x in k1["match_id"]})
    parcalar = []
    for i in range(0, len(ids), 400):
        dilim = ids[i:i + 400]
        parcalar.append(pd.read_sql_query(
            f"""SELECT match_id, market, bookmaker, outcome, price, fetched_at
                FROM odds WHERE fetched_at != 'closing'
                      AND market IN ({','.join('?' * len(MARKETLER))})
                      AND match_id IN ({','.join('?' * len(dilim))})""",
            conn, params=(*MARKETLER, *dilim)))
    odds = pd.concat(parcalar, ignore_index=True)
    grup = {k: g for k, g in odds.groupby(["match_id", "market"])}
    yk, esl, pl = [], [], []
    for r in k1.itertuples():
        g = grup.get((int(r.match_id), str(r.market)))
        p_yk = p_pl = None
        if g is not None:
            g = g[g["fetched_at"] <= str(r.recorded_at)]
            if len(g):
                son = g[g["fetched_at"] == g["fetched_at"].max()]
                cons = value._market_consensus(son[["bookmaker", "outcome", "price"]])
                if cons and str(r.outcome) in cons:
                    p_yk = float(cons[str(r.outcome)][0])
                    p_pl = _plasebo(son, str(r.outcome), rng)
        yk.append(p_yk)
        esl.append(p_yk is not None and abs(p_yk - float(r.p_market)) < 1e-6)
        pl.append(p_pl)
    k1 = k1.copy()
    k1["p_market_yk"], k1["eslesti"], k1["p_plasebo"] = yk, esl, pl
    return k1


def _plasebo(son: pd.DataFrame, outcome: str, rng):
    """En iyi buro DEGIL, rastgele bir tam-kumeli buro cikarilir; kalan
    < MIN_BOOKMAKERS ise None (LOO'nun fail-closed kuraliyla simetrik)."""
    outcomes = sorted(son["outcome"].unique())
    fair = {}
    for name, book in son.groupby("bookmaker"):
        book = book.drop_duplicates("outcome").set_index("outcome")
        if len(book) != len(outcomes):
            continue
        fair[str(name)] = pd.Series(value.shin_probs(book.loc[outcomes, "price"].to_numpy()),
                                    index=outcomes)
    rows = son[son["outcome"] == outcome]
    en_iyi = str(rows.loc[rows["price"].idxmax()]["bookmaker"])
    adaylar = sorted(n for n in fair if n != en_iyi)
    if not adaylar:
        return None
    cikar = adaylar[int(rng.integers(0, len(adaylar)))]
    kalan = [s for n, s in fair.items() if n != cikar]
    if len(kalan) < value.MIN_BOOKMAKERS:
        return None
    return float(pd.concat(kalan, axis=1).mean(axis=1)[outcome])


# --- ana akis ---------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="data/odds_sim.db")
    ap.add_argument("--defter", default=DEFTER)
    ap.add_argument("--cikti", default=CIKTI)
    ap.add_argument("--evren-kontrol", action="store_true",
                    help="yalniz orneklem sayaclari; HICBIR sonuc buyuklugu")
    a = ap.parse_args()

    df = _defter(a.defter)
    with _conn(a.db) as conn:
        ev = evren_kur(conn, df)
        sayac = ev["sayac"]
        dolu, eksik = esik_durumu(sayac)
        print("=== LOO KONSENSUS SINAVI — on-kayit: "
              "raporlar/loo_konsensus_sinav_protokolu_2026-09-03.md ===")
        print(json.dumps(sayac, indent=1, ensure_ascii=False))
        print(f"\nORNEKLEM ESIKLERI: {'DOLU' if dolu else 'EKSIK'}")
        for e in eksik:
            print(f"  - {e}")
        if a.evren_kontrol:
            print("\n(evren kontrolu: hicbir sonuc buyuklugu hesaplanmadi — "
                  "tek bakis kurali sonuca bakmayi yasaklar, sayaca degil)")
            return 0
        if not dolu:
            print("\nSONUC: incomplete — orneklem esikleri dolmadi. "
                  "Metrik HESAPLANMADI (protokol par.7). Sezon sonuna kadar "
                  "dolmazsa 'kanit yetersiz' dali isler: yerlesik kalir, "
                  "olcum kapanir.")
            return 0

        rng = np.random.default_rng(TOHUM)
        k1 = yeniden_kur(conn, ev["k1"], rng)

    # --- K1: kalibrasyon --------------------------------------------------
    y = k1["won"].astype(float).to_numpy()
    d1 = bernoulli_ll(k1["p_market"], y) - bernoulli_ll(k1["p_market_loo"], y)
    k1_ort, k1_lo, k1_hi = gun_kumeli_ortalama(d1, k1["mac_gunu"], rng)
    print(f"\nK1 — kalibrasyon (Bernoulli LL farki, + = LOO iyi): "
          f"ort {k1_ort:+.5f} | %95 [{k1_lo:+.5f}, {k1_hi:+.5f}] | "
          f"delta_cal {DELTA_CAL} | n={len(k1)} satir / "
          f"{sayac['k1_mac']} mac / {sayac['k1_mac_gunu']} gun")
    for mk, g in k1.groupby("market"):
        yy = g["won"].astype(float).to_numpy()
        dd = bernoulli_ll(g["p_market"], yy) - bernoulli_ll(g["p_market_loo"], yy)
        print(f"   (bilgi) {mk}: ort {float(np.mean(dd)):+.5f} n={len(g)}")

    # --- K2: secim zararsizligi (duz ROI farki) ----------------------------
    k2, kiyas = ev["k2"], ev["kiyas"]
    pnl2 = np.where(k2["won"].astype(bool), k2["price"].to_numpy(float) - 1, -1.0)
    pnlk = np.where(kiyas["won"].astype(bool), kiyas["price"].to_numpy(float) - 1, -1.0)
    roi2, roik = float(pnl2.mean()), (float(pnlk.mean()) if len(pnlk) else float("nan"))
    k2_alt = (gun_kumeli_fark_alt_sinir(pnl2, k2["mac_gunu"], pnlk, kiyas["mac_gunu"], rng)
              if len(pnlk) else float("nan"))
    print(f"\nK2 — secim zararsizligi (duz ROI): LOO-acilan {roi2:+.4f} "
          f"(n={len(k2)}) | kiyas (ikisinde acik) {roik:+.4f} (n={len(kiyas)}) | "
          f"fark {roi2 - roik:+.4f} | tek yonlu %{GUVEN:.0%} alt sinir "
          f"{k2_alt:+.4f} (esik > {-DELTA_ROI:+.4f})")

    # --- K3: plasebo + P1 yeniden kurulum -----------------------------------
    kurulum = float(k1["eslesti"].mean()) if len(k1) else 0.0
    pm = k1["p_plasebo"].notna()
    if pm.any():
        yp = k1.loc[pm, "won"].astype(float).to_numpy()
        dp = (bernoulli_ll(k1.loc[pm, "p_market"], yp)
              - bernoulli_ll(k1.loc[pm, "p_plasebo"], yp))
        p_ort, p_lo, p_hi = gun_kumeli_ortalama(dp, k1.loc[pm, "mac_gunu"], rng)
    else:
        p_ort = p_lo = p_hi = float("nan")
    print(f"\nK3 — plasebo (rastgele buro cikarildi): ort {p_ort:+.5f} | "
          f"%95 [{p_lo:+.5f}, {p_hi:+.5f}] | n={int(pm.sum())}")
    print(f"P1 — yeniden kurulum: eslesen satir payi {kurulum:.3f} "
          f"(esik {YENIDEN_KURULUM_MIN})")

    # --- karar -------------------------------------------------------------
    plasebo_temiz = not (abs(p_ort) >= DELTA_CAL and (p_lo > 0 or p_hi < 0)) \
        if np.isfinite(p_ort) else False
    if kurulum < YENIDEN_KURULUM_MIN or not plasebo_temiz or not len(kiyas):
        sonuc = "incomplete"
    else:
        k1_pozitif = k1_ort >= DELTA_CAL and k1_lo > 0
        k1_negatif = k1_ort <= -DELTA_CAL and k1_hi < 0
        k2_ok = k2_alt > -DELTA_ROI
        if k1_negatif or not k2_ok:
            sonuc = "KALDI"
        elif k1_pozitif and k2_ok:
            sonuc = "GECTI"
        else:
            sonuc = "AYIRT-EDILEMEZ"
    print(f"\nSONUC: {sonuc}  (karar dallari ON-TAAHHUT — protokol par.7, "
          "Hakan onayi 2026-09-03)")

    k1_out = k1.copy()
    k1_out["ll_fark"] = d1
    Path(a.cikti).parent.mkdir(parents=True, exist_ok=True)
    k1_out.to_csv(a.cikti, index=False)
    print(f"paired defter yazildi: {a.cikti} ({len(k1_out)} satir)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
