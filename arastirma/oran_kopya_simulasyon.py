# "Ayni/cok yakin oranli gecmis maci bul, sonucunu oyna" yonteminin
# BIREBIR walk-forward simulasyonu (Matches_ext, sizintisiz: komsu yalniz
# GECMIS maclardan; fiyatlar Max* = en comert varsayim).
#
# Komsuluk: devig (pH,pD) 0.02 granulle ayni kovaya dusen maclar =
# "oranlarin aynisi ya da cok yakini". Stratejiler:
#   A) MS-kopyala: kovadaki EN SON gecmis macin 1X2 sonucunu oyna (n=1,
#      anlatilan yontemin birebiri)
#   B) MS-cogunluk: kovanin cogunluk sonucunu oyna
#   C) UPSET-kopyala: son komsuda favori-olmayan kazandiysa bu macta da
#      favori-olmayani oyna ("favori olmayan kazanmis mi" ekseni)
#   D) O25-kopyala: son komsunun ust/alt sonucunu oyna
#   E) O25-cogunluk
# Tabanlar: hep-favori, hep-underdog, hep-ust (ayni Max fiyatlardan).
import sys
sys.path.insert(0, r"C:\Users\USER\Desktop\odds_simulator")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import numpy as np
import pandas as pd

VERI = r"C:\Users\USER\Desktop\odds_simulator\data"
GRAN = 0.02
TEST_BASI = "2019-01-01"   # ondan oncesi yalniz komsu havuzu

me = pd.read_csv(f"{VERI}/Matches_ext.csv",
                 usecols=["MatchDate", "FTResult", "FTHome", "FTAway",
                          "OddHome", "OddDraw", "OddAway",
                          "MaxHome", "MaxDraw", "MaxAway",
                          "Over25", "Under25", "MaxOver25", "MaxUnder25"])
me = me.dropna(subset=["OddHome", "OddDraw", "OddAway", "FTResult",
                       "MaxHome", "MaxDraw", "MaxAway"])
me = me[(me.OddHome > 1) & (me.OddDraw > 1) & (me.OddAway > 1)]
me = me.sort_values("MatchDate").reset_index(drop=True)
inv = 1 / me[["OddHome", "OddDraw", "OddAway"]].to_numpy()
p = inv / inv.sum(axis=1)[:, None]
me["pH"], me["pD"] = p[:, 0], p[:, 1]
me["kova"] = ((me.pH / GRAN).round().astype(int) * 1000
              + (me.pD / GRAN).round().astype(int))
me["gol"] = me.FTHome + me.FTAway
me["o25"] = me.gol >= 3
# favori = en dusuk oranli taraf (D favori olmaz pratikte)
me["fav"] = np.where(me.OddHome <= me.OddAway, "H", "A")
me["upset"] = (me.FTResult != "D") & (me.FTResult != me.fav)

MAXK = {"H": "MaxHome", "D": "MaxDraw", "A": "MaxAway"}

test_mask = me.MatchDate >= TEST_BASI
print(f"evren {len(me)} mac; test donemi {int(test_mask.sum())} mac "
      f"(>= {TEST_BASI}), komsu havuzu buyuyerek ilerler; granul {GRAN}")

# kova gecmisi: kova -> son gorulen (FTResult, o25, upset, sonuc listesi)
son_komsu: dict = {}
kova_say: dict = {}
oyunlar = {k: [] for k in ("A", "B", "C", "D", "E")}
for r in me.itertuples():
    if pd.notna(r.MatchDate) and r.MatchDate >= TEST_BASI:
        g = son_komsu.get(r.kova)
        s = kova_say.get(r.kova)
        if g is not None:
            # A) son komsunun MS sonucunu oyna
            sec = g[0]
            fiyat = getattr(r, MAXK[sec])
            if pd.notna(fiyat) and fiyat > 1:
                oyunlar["A"].append((fiyat - 1) if r.FTResult == sec else -1.0)
            # C) upset kopyala
            if g[2]:
                und = "A" if r.fav == "H" else "H"
                fiyat = getattr(r, MAXK[und])
                if pd.notna(fiyat) and fiyat > 1:
                    oyunlar["C"].append((fiyat - 1) if r.FTResult == und else -1.0)
            # D) O2.5 kopyala
            if pd.notna(r.MaxOver25) and pd.notna(r.MaxUnder25) \
                    and r.MaxOver25 > 1 and r.MaxUnder25 > 1:
                if g[1]:
                    oyunlar["D"].append((r.MaxOver25 - 1) if r.o25 else -1.0)
                else:
                    oyunlar["D"].append((r.MaxUnder25 - 1) if not r.o25 else -1.0)
        if s is not None and sum(s.values()) >= 5:
            # B) cogunluk MS
            sec = max(s, key=s.get)
            fiyat = getattr(r, MAXK[sec])
            if pd.notna(fiyat) and fiyat > 1:
                oyunlar["B"].append((fiyat - 1) if r.FTResult == sec else -1.0)
    # havuzu guncelle (test maci da gelecege komsu olur)
    son_komsu[r.kova] = (r.FTResult, bool(r.o25), bool(r.upset))
    s = kova_say.setdefault(r.kova, {"H": 0, "D": 0, "A": 0})
    s[r.FTResult] += 1

# E) O25 cogunluk — ikinci gecis (kova o25 sayaclari)
o25_say: dict = {}
for r in me.itertuples():
    if pd.notna(r.MatchDate) and r.MatchDate >= TEST_BASI:
        s = o25_say.get(r.kova)
        if s is not None and (s[0] + s[1]) >= 5 \
                and pd.notna(r.MaxOver25) and pd.notna(r.MaxUnder25) \
                and r.MaxOver25 > 1 and r.MaxUnder25 > 1:
            ust_mi = s[1] > s[0]
            if ust_mi:
                oyunlar["E"].append((r.MaxOver25 - 1) if r.o25 else -1.0)
            else:
                oyunlar["E"].append((r.MaxUnder25 - 1) if not r.o25 else -1.0)
    s = o25_say.setdefault(r.kova, [0, 0])
    s[1 if r.o25 else 0] += 1

AD = {"A": "MS: son komsuyu kopyala (n=1)",
      "B": "MS: kova cogunlugu (>=5 komsu)",
      "C": "UPSET: komsuda surpriz olduysa underdog oyna",
      "D": "GOL: son komsunun ust/altini kopyala",
      "E": "GOL: kova cogunlugu (>=5)"}
print("\n=== STRATEJILER (Max fiyat = en comert varsayim) ===")
for k in "ABCDE":
    v = np.array(oyunlar[k])
    if len(v):
        roi = 100 * v.mean()
        se = 100 * v.std() / np.sqrt(len(v))
        print(f"  {AD[k]:48s} n={len(v):6d}  ROI={roi:+6.2f}%  (SE {se:.2f})")

# tabanlar (ayni test evreni)
t = me[test_mask]
fav_fiyat = np.where(t.fav == "H", t.MaxHome, t.MaxAway)
fav_pnl = np.where(t.FTResult == t.fav, fav_fiyat - 1, -1.0)
und = np.where(t.fav == "H", "A", "H")
und_fiyat = np.where(t.fav == "H", t.MaxAway, t.MaxHome)
und_pnl = np.where(t.FTResult == und, und_fiyat - 1, -1.0)
tt = t.dropna(subset=["MaxOver25"]).query("MaxOver25>1")
ust_pnl = np.where(tt.o25, tt.MaxOver25 - 1, -1.0)
print("\n=== TABANLAR (hicbir desen bilgisi olmadan) ===")
print(f"  hep favoriyi oyna      n={len(fav_pnl):6d}  ROI={100*fav_pnl.mean():+6.2f}%")
print(f"  hep underdog'u oyna    n={len(und_pnl):6d}  ROI={100*und_pnl.mean():+6.2f}%")
print(f"  hep 2.5 UST oyna       n={len(ust_pnl):6d}  ROI={100*ust_pnl.mean():+6.2f}%")

# upset-kopyala ayrintisi: kosullama gercekten bilgi tasiyor mu
print("\n=== UPSET ekseni: komsuda surpriz oldu mu, bu macta surpriz orani ===")
sonraki_upset = {True: [], False: []}
son_komsu2: dict = {}
for r in me.itertuples():
    if pd.notna(r.MatchDate) and r.MatchDate >= TEST_BASI:
        g = son_komsu2.get(r.kova)
        if g is not None:
            sonraki_upset[g].append(bool(r.upset))
    son_komsu2[r.kova] = bool(r.upset)
for durum, v in sonraki_upset.items():
    if v:
        print(f"  komsuda upset={'VAR' if durum else 'YOK'}: n={len(v):6d}  "
              f"bu macta upset orani %{100*np.mean(v):.2f}")
