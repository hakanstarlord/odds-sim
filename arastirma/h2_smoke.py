"""H2 duman testi — sinav KOSULMADAN once dogrulama.

HEDEF DEGISKENE BAKMAZ. Kontrol edilenler:
  1. FixtureContext yukleniyor, hazirlik maclari dislaniyor
  2. Kapsam: kac takim-mac icin rest hesaplanabiliyor
  3. YOL B'NIN DEGERI: tum-resmi-mac dinlenmesi ile YALNIZ-LIG dinlenmesi
     ne kadar farkli? Fark buyukse Yol B karari dogrulanmis olur.
  4. FixtureDixonColes tek bir pencerede fit oluyor, lambda'lar sonlu
"""

import numpy as np
import pandas as pd

from odds_sim import backtest, db
from odds_sim.fixture_model import (SPECS, FixtureContext, FixtureDixonColes,
                                    PlaceboContext, universe_frame)
from odds_sim.model import get_xi

conn = db.connect()
ctx = FixtureContext()
print(f"1. FixtureContext: {ctx.n_ham:,} ham satir -> {ctx.n_resmi:,} resmi "
      f"(%{100*(ctx.n_ham-ctx.n_resmi)/ctx.n_ham:.1f} hazirlik dislandi)")
print(f"   fikstur tablosunda takim sayisi: {len(ctx.dates):,}")

df = backtest.load_league(conn, "E0")
u = universe_frame(df)
rest_b = np.array([ctx.rest(t, d) if ctx.rest(t, d) is not None else np.nan
                   for t, d in zip(u["team"], u["date"])], dtype=float)
print(f"\n2. E0 evreni: {len(u):,} takim-mac | rest hesaplanabilir "
      f"%{100*np.isfinite(rest_b).mean():.1f}")

# --- YOL A (yalniz lig) karsilastirmasi ---
lig = {}
for t, grp in pd.concat([
        pd.DataFrame({"team": df["home_team"], "d": df["match_date"]}),
        pd.DataFrame({"team": df["away_team"], "d": df["match_date"]})
]).groupby("team"):
    lig[t] = np.unique(grp["d"].to_numpy().astype("datetime64[D]"))


def rest_lig(team, date):
    arr = lig.get(team)
    if arr is None:
        return np.nan
    d = np.datetime64(pd.Timestamp(date).date(), "D")
    i = int(np.searchsorted(arr, d, side="left"))
    return np.nan if i == 0 else float((d - arr[i - 1]).astype(int))


rest_a = np.array([rest_lig(t, d) for t, d in zip(u["team"], u["date"])])
ikisi = np.isfinite(rest_a) & np.isfinite(rest_b)
fark = rest_a[ikisi] - rest_b[ikisi]
print(f"\n3. YOL A (yalniz lig) vs YOL B (tum resmi) — E0, n={ikisi.sum():,}")
uzun = fark[fark > 0]
print(f"   ayni olan          : %{100*(fark == 0).mean():.1f}")
print(f"   A daha UZUN gosteren: %{100*(fark > 0).mean():.1f} "
      f"(ort +{uzun.mean():.1f} gun)" if len(uzun) else
      "   A daha UZUN gosteren: yok")
print(f"   ortalama sapma     : {fark.mean():+.2f} gun | "
      f"maks {fark.max():.0f} gun")
buyuk = (fark >= 3).mean()
print(f"   >=3 gun sapan      : %{100*buyuk:.1f}")
print("   -> sapma buyukse Yol A sahte sinyal uretirdi; Yol B karari dogru.")

# takim bazinda: sapma guclu takimlarda mi yogunlasiyor?
tmp = pd.DataFrame({"team": u["team"][ikisi], "fark": fark})
tt = tmp.groupby("team")["fark"].mean().sort_values(ascending=False)
print("\n   En cok sapan 8 takim (Avrupa oynayanlar bekleniyor):")
for t, v in tt.head(8).items():
    print(f"     {t:<22} +{v:.2f} gun")
print("   En az sapan 5 takim:")
for t, v in tt.tail(5).items():
    print(f"     {t:<22} {v:+.2f} gun")

# --- 4. Fit denemesi ---
print("\n4. FixtureDixonColes fit denemesi (E0, S3, tek pencere)")
train = df[df["match_date"] < df["match_date"].max() - pd.Timedelta(days=90)]
m = FixtureDixonColes(xi=get_xi("E0"), spec=SPECS["S3"], ctx=ctx).fit(train)
m.set_match_date(df["match_date"].max())
h, a = df.iloc[-1]["home_team"], df.iloc[-1]["away_team"]
p = m.predict(h, a)
print(f"   fit OK | beta sonlu: {np.isfinite(m.beta).all()} "
      f"(deger sinav oncesi RAPORLANMAZ)")
print(f"   ornek tahmin {h} - {a}: "
      f"H={p['home']:.3f} D={p['draw']:.3f} A={p['away']:.3f} "
      f"lam={p['lambda_home']:.2f}/{p['lambda_away']:.2f}")
print(f"   olasilik toplami: {p['home']+p['draw']+p['away']:.6f}")

# --- 5. Plasebo ---
pl = PlaceboContext(ctx, u)
pr = np.array([pl.rest(t, d) if pl.rest(t, d) is not None else np.nan
               for t, d in zip(u["team"], u["date"])], dtype=float)
ort_ayni = np.nanmean(pr) - np.nanmean(rest_b)
print(f"\n5. Plasebo: ort rest farki {ort_ayni:+.4f} gun (0'a yakin olmali), "
      f"ayni deger orani %{100*np.nanmean(pr == rest_b):.1f}")
print("\nDUMAN TESTI BITTI")
