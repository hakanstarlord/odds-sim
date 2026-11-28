"""C1 vs C2 DISSAL GECERLILIK SINAVI — 29 Tem 2026.

PROTOKOL: raporlar/htft_c1_c2_protokol_2026-07-29.md (DONDURULDU).

Neden: F2'de C1/C2/C3 ucu de gecti, parsimoni C1'i sectti; C2 ikincil
metriklerde daha iyiydi AMA o sayilar GORULDU. Ayni kanita yeni bir secim
kurali uydurmak gerekcelendirmedir. Karar, F2'de HIC KULLANILMAMIS
liglerle verilir: D1, N1, P1, G1 (2.630 test maci).

GUC UYARISI (protokol §2): nadir sinif metrigi bu evrende KARAR VEREMEZ
(70 ve 59 olay; bagil SE ~%12 vs C1-C2 farki %3,7). Raporlanir, karara
GIRMEZ. Karar eslestirilmis log-loss farkina dayanir.

GECME KURALI: C2 ancak (1) LL(C2)-LL(C1) <= -0.0005 VE (2) bootstrap %90
ust siniri < 0 VE (3) plasebo saglam ise C1'in yerine gecer.
Aksi halde YERLESIK OLAN (C1) kalir.
"""

import time

import numpy as np
import pandas as pd

from odds_sim import backtest, db, halves, htft_state
from odds_sim.model import DixonColes, get_xi

EPS = 1e-12
DELTA = 0.0005
BOOT_N = 1000
RETRAIN = 28
RNG = np.random.default_rng(2026_07_29)
SIGN = {1: "1", 0: "X", -1: "2"}
LIGLER = ["D1", "N1", "P1", "G1"]        # F2'ye HIC girmedi
VARYANTLAR = ["A0", "C1", "C2", "P0"]


def sinif(hg, ag, fhg, fag) -> str:
    return SIGN[np.sign(hg - ag)] + "/" + SIGN[np.sign(fhg - fag)]


def lambdas(model, ev, dep):
    lh, la = [], []
    for h, a in zip(ev, dep):
        att_h, def_h, _ = model._rating(h)
        att_a, def_a, _ = model._rating(a)
        lh.append(np.exp(model.mu + model.home_adv + att_h + def_a))
        la.append(np.exp(model.mu + att_a + def_h))
    return np.array(lh), np.array(la)


def main() -> None:
    conn = db.connect()
    veri = {}
    for lg in LIGLER:
        ht = halves.load_ht_data(conn, lg)
        sez = sorted(ht["season"].dropna().unique())
        test = ht[ht["season"].isin(sez[2:])]
        veri[lg] = {"ht": ht, "goals": backtest.load_league(conn, lg),
                    "test": test, "xi": get_xi(lg)}
        print(f"  {lg}: {len(test)} test maci", flush=True)

    t0 = min(v["test"]["match_date"].min() for v in veri.values())
    son = max(v["test"]["match_date"].max() for v in veri.values())
    print(f"\nZaman ekseni: {t0.date()} .. {son.date()}", flush=True)

    kayit, n_pen, bas = [], 0, time.time()
    while t0 <= son:
        t1 = t0 + pd.Timedelta(days=RETRAIN)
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
            lh, la = lambdas(m, train_ht["home_team"], train_ht["away_team"])
            d = train_ht.copy()
            d["_bh"], d["_ba"] = (1 - rho) * lh, (1 - rho) * la
            havuz.append(d)
        if not lig_model:
            t0 = t1
            continue
        n_pen += 1

        hv = pd.concat(havuz, ignore_index=True)
        bh, ba = hv["_bh"].to_numpy(), hv["_ba"].to_numpy()
        durum = {"A0": None}
        for kod in ("C1", "C2"):
            durum[kod] = htft_state.SecondHalfState(
                htft_state.SPECS[kod]).fit_base(hv, bh, ba)
        durum["P0"] = htft_state.SecondHalfState(
            htft_state.SPECS["C1"]).fit_base(htft_state.shuffle_states(hv), bh, ba)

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
        t0 = t1

    df = pd.DataFrame(kayit)
    yol = db.DB_PATH.parent / "htft_c1c2.csv"
    df.to_csv(yol, index=False)
    print(f"kanit: {yol} ({len(df)} satir, {n_pen} pencere, "
          f"{time.time()-bas:.0f}s)\n", flush=True)

    nll = {}
    for kod in VARYANTLAR:
        mat = df[[f"{kod}|{k}" for k in halves.IYMS_OUTCOMES]].to_numpy(float)
        sut = np.array([halves.IYMS_OUTCOMES.index(g) for g in df["gercek"]])
        nll[kod] = -np.log(np.clip(mat[np.arange(len(df)), sut], EPS, 1))

    def ll(kod, i=None):
        return float((nll[kod] if i is None else nll[kod][i]).mean())

    print(f"=== DISSAL EVREN — {len(df)} test maci ({', '.join(LIGLER)}) ===")
    print(f"{'varyant':<8}{'log-loss':>10}{'A0 farki':>11}")
    for kod in VARYANTLAR:
        d_ = "" if kod == "A0" else f"{ll(kod)-ll('A0'):+.4f}"
        print(f"{kod:<8}{ll(kod):>10.4f}{d_:>11}")

    gunler = sorted(df["tarih"].unique())
    gun_idx = [df.index[df["tarih"] == g].to_numpy() for g in gunler]

    def boot(a, b):
        f = []
        for _ in range(BOOT_N):
            sec = RNG.integers(0, len(gunler), len(gunler))
            i = np.concatenate([gun_idx[x] for x in sec])
            f.append(ll(a, i) - ll(b, i))
        return np.percentile(f, [5, 95])

    print("\n=== BIRINCIL: eslestirilmis LL(C2) - LL(C1) ===")
    fark = ll("C2") - ll("C1")
    lo, hi = boot("C2", "C1")
    print(f"  fark {fark:+.5f}  bootstrap %90 [{lo:+.5f} .. {hi:+.5f}]")

    print("\n=== IKINCIL (raporlanir, KARARA GIRMEZ) ===")
    print(f"{'varyant':<8}{'2/1':>10}{'1/2':>10}   (tahmin/gerceklesme)")
    for kod in VARYANTLAR:
        s = [df[f"{kod}|{k}"].mean() / (df["gercek"] == k).mean()
             for k in ("2/1", "1/2")]
        print(f"{kod:<8}{s[0]:>10.3f}{s[1]:>10.3f}")
    for kod in ("C1", "C2"):
        l_, h_ = boot(kod, "A0")
        print(f"  {kod} vs A0: {ll(kod)-ll('A0'):+.5f} [%90 {l_:+.5f} .. {h_:+.5f}]")

    print("\n=== GECME KURALI (protokol §4) ===")
    p0_ok = (ll("P0") - ll("A0")) > -DELTA
    print(f"  Plasebo P0 vs A0: {ll('P0')-ll('A0'):+.5f} -> "
          f"{'saglam' if p0_ok else 'BOZUK — sonuclar iptal'}")
    k1, k2 = fark <= -DELTA, hi < 0
    print(f"  (1) fark <= -{DELTA}: {'OK' if k1 else 'RED'}")
    print(f"  (2) bootstrap ust sinir < 0: {'OK' if k2 else 'RED'}")
    print(f"\n  SONUC: {'C2 GECTI — C1 yerine gecer' if (k1 and k2 and p0_ok) else 'C1 KALIR (yerlesik olan kazanir)'}")


if __name__ == "__main__":
    main()
