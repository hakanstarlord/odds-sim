"""O-05 gradyan-normu kalibrasyonu (2026-07-31).

check_fit'in gradyan esigi kor atanamaz (model.py docstring taahhudu:
"sezon arasinda gercek fit dagilimindan kalibre edilecek"). Olcu:
||res.jac||_inf / w.sum() — nll agirlikli TOPLAM oldugundan ham norm n ve
agirliklarla buyur; normalize norm olcek bagimsizdir (gozlem basina
ortalama gradyan mertebesi).

Kosum: python -m arastirma.o05_jac_kalibrasyon  (ag istegi yok, yerel DB)
Cikti: GOL fiti (10 lig x 4 zaman kesiti) normalize jac dagilimi; esik
onerisi = en buyuk gozlem x ~10 (yuvarlak). NOT (kapsam durustlugu):
MAX_GRAD_NORM korner/xG/fikstur/htft fit noktalarina da uygulanir ama
kalibrasyon YALNIZ gol fitlerindendir — tavan revize edilecekse o fit
siniflari ayrica olculmelidir. (Inceleme sirasindaki tek-seferlik olcum:
korner max 0.000667, xG max 0.000240 — tavanin cok altinda; depoda
yeniden uretilebilir kosum haline getirilmedi.)
"""

import sys

import numpy as np
import pandas as pd

sys.path.insert(0, ".")

from odds_sim import backtest, db  # noqa: E402
from odds_sim.model import DixonColes  # noqa: E402

LIGLER = ("E0", "D1", "SP1", "I1", "F1", "T1", "N1", "P1", "B1", "G1")


def gol_fit_jac(df, xi, as_of):
    """DixonColes.fit'in ic nll'ini yeniden kurmadan fit kosar ve res.jac'i
    yakalar: minimize'i sarmak yerine fit sonrasi jac'a erisim yok — bu
    yuzden fit AYNEN kopyalanmadan, model uzerinden dolayli olculur:
    scipy res nesnesi fit icinde kayboluyor, kalibrasyon icin kucuk bir
    monkeypatch ile res yakalanir."""
    # DIKKAT: model.py 'from scipy.optimize import minimize' ile YEREL ad
    # baglar — scipy.optimize.minimize'i yamalamak onu degistirmez; yama
    # odds_sim.model.minimize uzerine yapilmali
    from odds_sim import model as model_mod
    yakalanan = {}
    orijinal = model_mod.minimize

    def sarici(*a, **k):
        res = orijinal(*a, **k)
        yakalanan["res"] = res
        return res

    model_mod.minimize = sarici
    try:
        # w.sum() fit icinde hesaplaniyor; ayni formulle disaridan kur
        days = (as_of - df["match_date"]).dt.days.to_numpy(dtype=float)
        w_top = float(np.exp(-xi * np.clip(days, 0, None)).sum())
        DixonColes(xi=xi).fit(df, as_of=as_of)
    finally:
        model_mod.minimize = orijinal
    res = yakalanan["res"]
    jac = getattr(res, "jac", None)
    if jac is None:
        return None
    return float(np.max(np.abs(jac))), w_top


def main() -> None:
    conn = db.connect()
    kayitlar = []
    for lg in LIGLER:
        df = backtest.load_league(conn, lg)
        if df.empty or len(df) < 400:
            print(f"{lg}: veri yok/az, atlandi")
            continue
        tarihler = df["match_date"].sort_values()
        # 4 zaman kesiti: %40/%60/%80/%100 — erken donem kucuk-orneklem,
        # son kesit canli-esdeger tam fit
        for q in (0.4, 0.6, 0.8, 1.0):
            as_of = tarihler.quantile(q)
            egitim = df[df["match_date"] <= as_of]
            if len(egitim) < 300:
                continue
            from odds_sim.model import get_xi
            r = gol_fit_jac(egitim, get_xi(lg), as_of)
            if r is None:
                print(f"{lg} q={q}: res.jac yok")
                continue
            ham, wtop = r
            kayitlar.append({"model": "gol", "lig": lg, "q": q,
                             "n": len(egitim), "ham": ham, "w": wtop,
                             "norm": ham / wtop})
            print(f"gol {lg} q={q:.1f}: n={len(egitim):5d} "
                  f"|jac|={ham:10.4f} w={wtop:8.1f} norm={ham / wtop:.6f}")

    t = pd.DataFrame(kayitlar)
    if t.empty:
        print("kayit yok")
        return
    print("\n=== normalize |jac|_inf / w.sum() dagilimi ===")
    print(f"  n={len(t)}  medyan={t['norm'].median():.6f}  "
          f"p90={t['norm'].quantile(0.9):.6f}  max={t['norm'].max():.6f}")
    oneri = t["norm"].max() * 10
    print(f"  ESIK ONERISI (max x 10, yuvarlanacak): {oneri:.4f}")


if __name__ == "__main__":
    main()
