"""p_cal / selection_score AYRIMI: ON-KAYITLI challenger cift sinavi.

8. dis belge (2026-08-20) P0-3 / degerlendirme §3(b): uretimde sabit blend
(p_est = 0.5*p_model + 0.5*p_market) IKI rolu birden tasir — hem OLASILIK
(kalibrasyon, Kelly pay) hem SECIM (EV esigi). Belgenin onerisi ayrim:
secim sinyali dokunulmadan, olasilik rolu OOF-fit edilmis bir kalibratore
verilsin. Bu sinav o challenger'i DONMUS kanonik defterlerde olcer.

TASARIMIN CEKIRDEK KISITI — SECIM DEGISMEZ (yapisal): lig-bazli blend
denemesi tam da secimi kaydirarak reddedilmisti (kalibrasyona dogru kayan
blend kapili akisi 499->38 bahse cokertti; REDDEDILENLER defteri). Burada
EV penceresi, tek-secim kurali ve bahis kumesi AYNEN p_est'ten kurulur
(roi.apply_gates + scenario_frame + single_pick_per_match — ana metrik
yolunun kendisi); challenger yalniz STAKE'in olasilik girdisini degistirir.
Bahis kumesi esitligi kodda assert'lidir.

ON-KAYIT (kosumdan once donduruldu; TEK BAKIS):
- Kalibrator formu: p_cal = sigmoid(a*logit(p_model) + b*logit(p_market) + c)
  — kisitli iki-girdili lojistik stacking, satir bazli (defter satir
  tabanlidir; won bool — roi.league_skill_table ayni satir tabaninda
  calisir, proje emsali). L2 = 1e-6 (yalniz sayisal stabilite).
- OOF semasi: AY bazli expanding — ayin p_cal katsayilari yalniz o aydan
  ONCEKI calib satirlarinda fit edilir; egitim tabani N_MIN_TRAIN = 1000
  satirin altindaysa o ay OOF'a girmez ve ROI ayaginda challenger o ayin
  bahislerinde YERLESIGE duser (soguk baslangic; xG w=0 kalibi).
- KALIBRASYON AYAGI: OOF kumede satir-bazli log-loss. Birincil metrik
  paired fark LL(p_est) - LL(p_cal) (pozitif = challenger iyi); gun-kumeli
  tohumlu bootstrap (10.000, seed=20260821), iki yonlu %95. YERLESIGI
  DEGISTIRME esigi (proje doktrini "esitlikte yerlesik kalir"):
  ortalama >= DELTA_CAL = 0.0005 VE %95 alt sinir > 0. Markete karsi LL
  farki BILGI olarak raporlanir (belgenin noninferiority ekseni).
- ROI AYAGI: ana metrigin "tek secim (EV slipli fiyattan)" gorunumu
  (aktif ligler + %1 slip + EV penceresi p_est'ten + mac basina EV-max);
  baseline stake = scenario_frame'in stake_eff'i (p_est), challenger
  stake = AYNI formul p_cal'dan (kelly/4, tavan KELLY_CAP). Metrik:
  Kelly ROI farki (challenger - baseline); gun-kumeli bootstrap, TEK
  YONLU %95 alt sinir. Zararsizlik esigi DELTA_ROI = 1.5 puan
  (ileri_donem_sinav_protokolu'nun dKelly esigi): alt sinir > -1.5pt.
  Duz ROI yapisal olarak AYNIDIR (ayni kume, ayni pnl) — raporlanir,
  test edilmez.
- KARAR KURALI: challenger CANLI ADAYI olur ancak IKI ayak birden
  gecerse (kalibrasyon ustunlugu VE ROI zararsizligi); aksi halde
  yerlesik (sabit 0.5) kalir. Canliya baglama AYRICA Hakan karari +
  ileri donem sinav cercevesi ister — bu sinav on kosuldur, yeterli
  kosul degil.
- DOGRULAMA KANCASI: baseline Kelly ROI, roi-analiz ana metrik tablosunun
  ucuncu satiriyla (1.019 ayak, +%2,37) birebir cikmali — sapma, ROI
  yolunun ana metrikle hizasinin bozuldugunu gosterir ve kosum GECERSIZDIR.
- Bilgi metrikleri (karara girmez): slope/intercept (won ~ logit(p)
  lojistik yeniden-kalibrasyon fiti) tam-calib ve secilmis-bahis
  kohortlarinda, uc olasilik icin ayri ayri.

SALT OKUR: donmus defterlere ve DB'ye yazmaz; cikti data/pcal_sinav.csv
(OOF satir defteri) + stdout.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odds_sim import roi  # noqa: E402
from odds_sim.value import ACTIVE_LEAGUES  # noqa: E402

RESULTS = Path("data/roi_results.csv")
CALIB = Path("data/roi_calib.csv")
CIKTI = Path("data/pcal_sinav.csv")

DELTA_CAL = 0.0005
DELTA_ROI = 0.015          # 1.5 puan (dKelly esigi, dondurulmus protokol)
N_MIN_TRAIN = 1000
SEED = 20260821
N_BOOT = 10_000
SLIP = 0.01
EPS = 1e-6
L2 = 1e-6


def _logit(p):
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-z))


def _fit_kalibrator(train: pd.DataFrame) -> np.ndarray:
    """(a, b, c) katsayilari: won ~ sigmoid(a*lm + b*lp + c), NLL + L2."""
    lm = _logit(train["p_model"])
    lp = _logit(train["p_market"])
    y = train["won"].astype(float).to_numpy()

    def nll(x):
        z = x[0] * lm + x[1] * lp + x[2]
        p = np.clip(_sigmoid(z), EPS, 1 - EPS)
        return (-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()
                + L2 * float(np.dot(x, x)))

    res = minimize(nll, x0=np.array([0.5, 0.5, 0.0]), method="L-BFGS-B")
    return res.x


def _p_cal(df: pd.DataFrame, kat: np.ndarray) -> np.ndarray:
    z = kat[0] * _logit(df["p_model"]) + kat[1] * _logit(df["p_market"]) + kat[2]
    return np.clip(_sigmoid(z), EPS, 1 - EPS)


def _row_ll(p: np.ndarray, won: np.ndarray) -> np.ndarray:
    p = np.clip(p, EPS, 1 - EPS)
    return -(won * np.log(p) + (1 - won) * np.log(1 - p))


def _gun_ci(fark: np.ndarray, gunler: np.ndarray,
            iki_yonlu: bool = True) -> tuple[float, float]:
    rng = np.random.default_rng(SEED)
    gruplar = {}
    for g, f in zip(gunler, fark):
        gruplar.setdefault(g, []).append(f)
    anahtar = np.array(list(gruplar))
    dizi = {g: np.asarray(v) for g, v in gruplar.items()}
    ort = np.empty(N_BOOT)
    for i in range(N_BOOT):
        sec = rng.choice(anahtar, size=len(anahtar), replace=True)
        ort[i] = np.concatenate([dizi[g] for g in sec]).mean()
    if iki_yonlu:
        return float(np.percentile(ort, 2.5)), float(np.percentile(ort, 97.5))
    return float(np.percentile(ort, 5.0)), float("nan")


def _roi_fark_ci(eff: pd.DataFrame) -> float:
    """Kelly ROI farkinin (challenger - baseline) gun-kumeli TEK YONLU %95
    alt siniri. ROI oran metrigi oldugundan fark her orneklemde yeniden
    kurulur (satir farklarinin ortalamasi degil)."""
    rng = np.random.default_rng(SEED + 1)
    gunler = eff["date"].to_numpy()
    anahtar = np.array(sorted(set(gunler)))
    idx = {g: np.flatnonzero(gunler == g) for g in anahtar}
    pnl = eff["pnl_eff"].to_numpy(float)
    sb = eff["stake_eff"].to_numpy(float)
    sc = eff["stake_cal"].to_numpy(float)
    farklar = np.empty(N_BOOT)
    for i in range(N_BOOT):
        sec = rng.choice(anahtar, size=len(anahtar), replace=True)
        ix = np.concatenate([idx[g] for g in sec])
        pb, pc = sb[ix].sum(), sc[ix].sum()
        rb = (sb[ix] * pnl[ix]).sum() / pb if pb > 0 else 0.0
        rc = (sc[ix] * pnl[ix]).sum() / pc if pc > 0 else 0.0
        farklar[i] = rc - rb
    return float(np.percentile(farklar, 5.0))


def _slope_intercept(p: np.ndarray, won: np.ndarray) -> tuple[float, float]:
    """won ~ sigmoid(slope*logit(p) + intercept) — kalibrasyon tanisi."""
    lp = _logit(p)
    y = won.astype(float)

    def nll(x):
        q = np.clip(_sigmoid(x[0] * lp + x[1]), EPS, 1 - EPS)
        return -(y * np.log(q) + (1 - y) * np.log(1 - q)).mean()

    r = minimize(nll, x0=np.array([1.0, 0.0]), method="L-BFGS-B")
    return float(r.x[0]), float(r.x[1])


def main() -> None:
    calib = pd.read_csv(CALIB)
    calib["ay"] = calib["date"].str[:7]
    calib["p_est"] = 0.5 * calib["p_model"] + 0.5 * calib["p_market"]

    # --- OOF kalibrator: ay bazli expanding ---
    katsayilar: dict[str, np.ndarray] = {}
    oof = []
    for ay in sorted(calib["ay"].unique()):
        train = calib[calib["date"] < f"{ay}-01"]
        if len(train) < N_MIN_TRAIN:
            continue
        kat = _fit_kalibrator(train)
        katsayilar[ay] = kat
        fold = calib[calib["ay"] == ay].copy()
        fold["p_cal"] = _p_cal(fold, kat)
        oof.append(fold)
    d = pd.concat(oof, ignore_index=True)
    d.to_csv(CIKTI, index=False)

    won = d["won"].astype(float).to_numpy()
    ll_cal = _row_ll(d["p_cal"].to_numpy(), won)
    ll_est = _row_ll(d["p_est"].to_numpy(), won)
    ll_mkt = _row_ll(d["p_market"].to_numpy(), won)

    print("=== p_cal / selection ayrimi: on-kayitli cift sinav ===")
    print(f"  OOF evreni: {len(d)} satir | {d['date'].nunique()} gun | "
          f"{len(katsayilar)} ay katsayisi | ilk ay {min(katsayilar)}")
    son_kat = katsayilar[max(katsayilar)]
    print(f"  son ay katsayilari (a,b,c): "
          f"[{son_kat[0]:+.3f}, {son_kat[1]:+.3f}, {son_kat[2]:+.3f}]"
          "  (yerlesik ~ [0.5, 0.5, 0] logit uzayinda degil — bilgi)")

    fark = ll_est - ll_cal
    lo, hi = _gun_ci(fark, d["date"].to_numpy())
    print("\n  KALIBRASYON AYAGI (satir-bazli log-loss, OOF):")
    print(f"    LL p_market={ll_mkt.mean():.5f}  LL p_est(0.5)={ll_est.mean():.5f}"
          f"  LL p_cal={ll_cal.mean():.5f}")
    print(f"    BIRINCIL fark LL(p_est)-LL(p_cal) = {fark.mean():+.6f}  "
          f"%95 [{lo:+.6f}, {hi:+.6f}]  (delta_cal={DELTA_CAL})")
    m_fark = ll_mkt - ll_cal
    m_lo, m_hi = _gun_ci(m_fark, d["date"].to_numpy())
    print(f"    (bilgi) LL(market)-LL(p_cal) = {m_fark.mean():+.6f}  "
          f"%95 [{m_lo:+.6f}, {m_hi:+.6f}]")
    kal_gecti = fark.mean() >= DELTA_CAL and lo > 0
    print(f"    KARAR (kalibrasyon): "
          f"{'CHALLENGER USTUN' if kal_gecti else 'yerlesik kalir'}")

    # --- ROI ayagi: ana metrik yolu, secim SABIT ---
    res = pd.read_csv(RESULTS)
    gated = roi.apply_gates(res)
    aktif = gated[gated["league"].isin(ACTIVE_LEAGUES)]
    slipli = (aktif["price"] * (1 - SLIP)).clip(lower=1.01)
    eff = roi.single_pick_per_match(roi.scenario_frame(aktif, slipli),
                                    ev_col="ev_eff").copy()
    n_once = len(eff)
    eff["ay"] = eff["date"].str[:7]
    p_cal_bet = np.empty(len(eff))
    dusen = 0
    for i, (_, row) in enumerate(eff.iterrows()):
        kat = katsayilar.get(row["ay"])
        if kat is None:
            p_cal_bet[i] = row["p_est"]      # soguk baslangic: yerlesige dus
            dusen += 1
        else:
            z = (kat[0] * _logit(row["p_model"])
                 + kat[1] * _logit(row["p_market"]) + kat[2])
            p_cal_bet[i] = float(np.clip(_sigmoid(z), EPS, 1 - EPS))
    eff["p_cal"] = p_cal_bet
    b = eff["price_eff"] - 1
    kelly_c = ((eff["p_cal"] * b - (1 - eff["p_cal"])) / b).clip(lower=0.0)
    eff["stake_cal"] = (kelly_c / 4).clip(upper=roi.KELLY_CAP)
    assert len(eff) == n_once, "SECIM DEGISTI — sinav gecersiz"

    roi_b = float((eff["stake_eff"] * eff["pnl_eff"]).sum()
                  / eff["stake_eff"].sum())
    pay_c = float(eff["stake_cal"].sum())
    roi_c = float((eff["stake_cal"] * eff["pnl_eff"]).sum() / pay_c) \
        if pay_c > 0 else 0.0
    alt = _roi_fark_ci(eff)
    print("\n  ROI AYAGI (tek secim, EV slipli fiyattan — secim SABIT):")
    print(f"    {len(eff)} ayak ({dusen} soguk-baslangic yerlesikte) | "
          f"duz ROI {eff['pnl_eff'].mean():+.2%} (yapisal AYNI)")
    print(f"    DOGRULAMA KANCASI: baseline Kelly {roi_b:+.2%} "
          "(ana metrik 3. satiri +2.37% olmali)")
    print(f"    challenger Kelly {roi_c:+.2%} | fark {roi_c - roi_b:+.2%} | "
          f"tek yonlu %95 alt sinir {alt:+.2%}  (esik > -{DELTA_ROI:.1%})")
    roi_gecti = alt > -DELTA_ROI
    print(f"    KARAR (ROI zararsizlik): {'GECTI' if roi_gecti else 'KALDI'}")

    # --- bilgi: slope/intercept, tam-calib + secilmis kohort ---
    print("\n  (bilgi) slope/intercept (won ~ logit(p)):")
    for ad, p, w in [("p_market", d["p_market"].to_numpy(), won),
                     ("p_est   ", d["p_est"].to_numpy(), won),
                     ("p_cal   ", d["p_cal"].to_numpy(), won)]:
        s, c = _slope_intercept(p, w)
        print(f"    tam-calib {ad}: slope {s:.3f}  intercept {c:+.3f}")
    w_bet = eff["won"].astype(float).to_numpy()
    for ad, p in [("p_est   ", eff["p_est"].to_numpy()),
                  ("p_cal   ", eff["p_cal"].to_numpy())]:
        s, c = _slope_intercept(np.asarray(p, dtype=float), w_bet)
        print(f"    secilmis  {ad}: slope {s:.3f}  intercept {c:+.3f}")

    print("\n  SONUC:", "CHALLENGER CANLI ADAYI (iki ayak birden gecti; "
          "canliya baglama ayrica Hakan karari + ileri donem cercevesi ister)"
          if (kal_gecti and roi_gecti) else
          "YERLESIK (sabit 0.5) KALIR" + (
              " — kalibrasyon ustunlugu kurulamadi" if not kal_gecti else
              " — ROI zararsizligi kurulamadi"))


if __name__ == "__main__":
    main()
