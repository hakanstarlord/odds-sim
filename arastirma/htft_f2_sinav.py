"""HTFT-State v1 (F2) KALIBRASYON SINAVI — 29 Tem 2026.

PROTOKOL: raporlar/htft_state_f2_protokol_2026-07-29.md — KOSULMADAN ONCE
DONDURULDU (beta kapsami koşumdan once, sinav metrigine BAKILMADAN havuza
cevrildi; gerekce protokolde). EKONOMIK KAPI YOK (ht_ft fiyati 0 satir):
gecmek "panelde daha durust olasilik" demektir, bahis akisi DEGIL.

Taban  : A0 (halves.py, bagimsiz yarilar, sabit rho)
Adaylar: C1 (lead) | C2 (lead+open) | C3 (lead+open+tot)
Plasebo: P0 (C1 ama devre durumu takvim haftasi icinde permute)

beta ALTI LIGIN HAVUZUNDA ortak fit edilir; rho ve lambda lig bazli kalir.

GECME KURALI (protokol §5):
  1. 9 sinif LL A0'dan en az delta=0.0005 dusuk
  2. bootstrap %90 araliginin UST siniri < 0
  3. 2/1 ve 1/2'de ortalama-tahmin / gerceklesme orani 1.0'a YAKLASIYOR ve
     1.15'i asmiyor
  4. P0 (1) maddesinden GECMIYOR
Birden cok gecerse EN AZ PARAMETRELI secilir.
"""

import time

import numpy as np
import pandas as pd

from odds_sim import backtest, db, halves, htft_state
from odds_sim.model import DixonColes, get_xi
from odds_sim.value import ACTIVE_LEAGUES

EPS = 1e-12
DELTA = 0.0005
BOOT_N = 1000
RETRAIN = 28
RNG = np.random.default_rng(2026_07_29)
SIGN = {1: "1", 0: "X", -1: "2"}
VARYANTLAR = ["A0", "C1", "C2", "C3", "P0"]


def sinif(hg, ag, fhg, fag) -> str:
    return SIGN[np.sign(hg - ag)] + "/" + SIGN[np.sign(fhg - fag)]


def lambdas(model: DixonColes, ev, dep):
    lh, la = [], []
    for h, a in zip(ev, dep):
        att_h, def_h, _ = model._rating(h)
        att_a, def_a, _ = model._rating(a)
        lh.append(np.exp(model.mu + model.home_adv + att_h + def_a))
        la.append(np.exp(model.mu + att_a + def_h))
    return np.array(lh), np.array(la)


def main() -> None:
    conn = db.connect()

    # --- lig verilerini bir kez yukle ---
    veri = {}
    for lg in ACTIVE_LEAGUES:
        ht = halves.load_ht_data(conn, lg)
        if len(ht) < halves.MIN_HT_MATCHES:
            print(f"  {lg}: IY verisi yetersiz, atlandi")
            continue
        seasons = sorted(ht["season"].dropna().unique())
        veri[lg] = {"ht": ht, "goals": backtest.load_league(conn, lg),
                    "test": ht[ht["season"].isin(seasons[2:])],
                    "xi": get_xi(lg)}
        print(f"  {lg}: {len(veri[lg]['test'])} test maci", flush=True)

    t0 = min(v["test"]["match_date"].min() for v in veri.values())
    son = max(v["test"]["match_date"].max() for v in veri.values())
    print(f"\nOrtak zaman ekseni: {t0.date()} .. {son.date()}", flush=True)

    kayit = []
    n_pencere = 0
    bas = time.time()
    while t0 <= son:
        t1 = t0 + pd.Timedelta(days=RETRAIN)
        # 1) her lig icin DC fit + rho (lig bazli, degismedi)
        lig_model, havuz = {}, []
        for lg, v in veri.items():
            chunk = v["test"][(v["test"]["match_date"] >= t0)
                              & (v["test"]["match_date"] < t1)]
            train_ht = v["ht"][v["ht"]["match_date"] < t0]
            if not len(chunk) or len(train_ht) < htft_state.MIN_FIT_MATCHES:
                continue
            m = DixonColes(xi=v["xi"]).fit(
                v["goals"][v["goals"]["match_date"] < t0], as_of=t0)
            rho = halves.half_share(train_ht)
            lig_model[lg] = (m, rho, chunk)
            # 2) havuz icin: bu ligin egitim satirlari + KENDI lambdalari
            lh, la = lambdas(m, train_ht["home_team"], train_ht["away_team"])
            d = train_ht.copy()
            d["_base_h"] = (1 - rho) * lh
            d["_base_a"] = (1 - rho) * la
            havuz.append(d)
        if not lig_model:
            t0 = t1
            continue
        n_pencere += 1

        # 3) beta'lar ALTI LIGIN HAVUZUNDA ortak fit (protokol duzeltmesi)
        hv = pd.concat(havuz, ignore_index=True)
        bh = hv["_base_h"].to_numpy()
        ba = hv["_base_a"].to_numpy()
        durum = {"A0": None}
        for kod, spec in htft_state.SPECS.items():
            durum[kod] = htft_state.SecondHalfState(spec).fit_base(hv, bh, ba)
        pl = htft_state.shuffle_states(hv)
        durum["P0"] = htft_state.SecondHalfState(
            htft_state.SPECS["C1"]).fit_base(pl, bh, ba)

        # 4) tahmin
        for lg, (m, rho, chunk) in lig_model.items():
            for r in chunk.itertuples():
                sat = {"lig": lg, "tarih": r.match_date.strftime("%Y-%m-%d"),
                       "gercek": sinif(r.hthg, r.htag, r.fthg, r.ftag)}
                for kod in VARYANTLAR:
                    p = htft_state.predict_htft(m, r.home_team, r.away_team,
                                                rho, durum[kod])
                    for k in halves.IYMS_OUTCOMES:
                        sat[f"{kod}|{k}"] = p["iyms"][k]
                kayit.append(sat)
        if n_pencere % 10 == 0:
            print(f"  ... {n_pencere} pencere, {len(kayit)} mac, "
                  f"{time.time()-bas:.0f}s", flush=True)
        t0 = t1

    df = pd.DataFrame(kayit)
    yol = db.DB_PATH.parent / "htft_f2.csv"
    df.to_csv(yol, index=False)
    print(f"\nkanit: {yol} ({len(df)} satir, {n_pencere} pencere)\n", flush=True)

    # Vektorlestirme: her satir icin GERCEKLESEN sinifin olasiligini bir kez
    # cikar; bootstrap sonra saf numpy uzerinde doner (1000 x 5600 satirlik
    # .iloc dongusu pratik degildi).
    nll = {}
    for kod in VARYANTLAR:
        mat = df[[f"{kod}|{k}" for k in halves.IYMS_OUTCOMES]].to_numpy(float)
        sut = np.array([halves.IYMS_OUTCOMES.index(g) for g in df["gercek"]])
        nll[kod] = -np.log(np.clip(mat[np.arange(len(df)), sut], EPS, 1))

    def ll_idx(kod, i=None):
        v = nll[kod] if i is None else nll[kod][i]
        return float(v.mean())

    def ll(g, kod):
        return ll_idx(kod, g.index.to_numpy())

    def brier(g, kod):
        t = 0.0
        for k in halves.IYMS_OUTCOMES:
            y = (g["gercek"] == k).astype(float)
            t += ((g[f"{kod}|{k}"] - y) ** 2).sum()
        return float(t / len(g))

    print(f"=== 9 SINIFLI IY/MS — {len(df)} test maci ===")
    print(f"{'varyant':<8}{'log-loss':>10}{'dLL':>10}{'Brier':>9}")
    lls = {k: ll(df, k) for k in VARYANTLAR}
    for kod in VARYANTLAR:
        d_ = "" if kod == "A0" else f"{lls[kod]-lls['A0']:+.4f}"
        print(f"{kod:<8}{lls[kod]:>10.4f}{d_:>10}{brier(df, kod):>9.4f}")

    print(f"\n=== BOOTSTRAP (gun kumeli, {BOOT_N} orneklem, %90) ===")
    gunler = sorted(df["tarih"].unique())
    gun_idx = [df.index[df["tarih"] == g].to_numpy() for g in gunler]
    boot = {}
    for kod in VARYANTLAR[1:]:
        f = []
        for _ in range(BOOT_N):
            sec = RNG.integers(0, len(gunler), len(gunler))
            i = np.concatenate([gun_idx[x] for x in sec])
            f.append(ll_idx(kod, i) - ll_idx("A0", i))
        lo, hi = np.percentile(f, [5, 95])
        boot[kod] = (lo, hi)
        print(f"  {kod}: dLL {lls[kod]-lls['A0']:+.4f}  "
              f"[%90: {lo:+.4f} .. {hi:+.4f}]")

    print("\n=== NADIR SINIF KALIBRASYONU (tahmin/gerceklesme; 1.00 hedef) ===")
    oran = {}
    print(f"{'varyant':<8}{'2/1':>10}{'1/2':>10}")
    for kod in VARYANTLAR:
        s = {}
        for k in ("2/1", "1/2"):
            s[k] = df[f"{kod}|{k}"].mean() / (df["gercek"] == k).mean()
        oran[kod] = s
        print(f"{kod:<8}{s['2/1']:>10.3f}{s['1/2']:>10.3f}")

    print("\n=== GECME KURALI (protokol §5) ===")
    p0 = (lls["P0"] - lls["A0"]) <= -DELTA
    print(f"  PLASEBO P0: dLL {lls['P0']-lls['A0']:+.4f} -> "
          f"{'GECTI — DUZENEK BOZUK' if p0 else 'gecmedi (beklenen)'}")
    gecen = []
    for kod in ("C1", "C2", "C3"):
        k1 = (lls[kod] - lls["A0"]) <= -DELTA
        k2 = boot[kod][1] < 0
        o1, o2 = oran[kod]["2/1"], oran[kod]["1/2"]
        a1, a2 = oran["A0"]["2/1"], oran["A0"]["1/2"]
        k3 = (abs(o1 - 1) < abs(a1 - 1) and abs(o2 - 1) < abs(a2 - 1)
              and o1 <= 1.15 and o2 <= 1.15)
        ok = k1 and k2 and k3 and not p0
        if ok:
            gecen.append(kod)
        print(f"  {kod}: etki {'OK' if k1 else 'RED'} | kararlilik "
              f"{'OK' if k2 else 'RED'} | nadir sinif {'OK' if k3 else 'RED'}"
              f" -> {'GECTI' if ok else 'KALDI'}")
    print(f"\n  {'SECILEN (parsimoni): ' + gecen[0] if gecen else 'HICBIRI GECMEDI -> F2 reddedilir, A0 kalir.'}")


if __name__ == "__main__":
    main()
