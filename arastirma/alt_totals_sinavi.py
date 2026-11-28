"""Alternate totals merdiveni sinavi — ON-KAYITLI, VERI GORULMEDEN yazildi.

Protokol: raporlar/alt_totals_sinav_protokolu_2026-09-03.md (P3 on-sarti).
Soru: piyasanin gol merdiveni, modelin dayandigi TEK-lambda Poisson
ailesini KUYRUKTA curutuyor mu? Seviye (P>2.5) piyasaya CIPALANIR ki
skill kriterinin zaten olctugu sey yeniden olculmesin; kalan fark SEKILDIR.

YAZILDIGI ANDA SINAV EVRENI BOSTUR (olgusal): evren, model defterinin
(data/alt_totals_model.csv) satiri olan maclardir ve o defter bu betikle
ayni commit'te dogdu.

IKI MOD: --evren-kontrol (yalniz sayaclar) / tam sinav (esikler dolmadan
metrik HESAPLANMAZ). KAPI SABITLERINE DOKUNMAZ, DB'YE YAZMAZ.
"""

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import brentq
from scipy.stats import poisson

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from odds_sim import backtest, roi, value  # noqa: E402
from odds_sim.model import MAX_GOALS, _tau  # noqa: E402
from odds_sim.odds_api import ALT_TOTALS_DB_MARKET  # noqa: E402
from odds_sim.predict import ALT_TOTALS_MODEL_TAVAN  # noqa: E402

# --- ON-KAYITLI ESIKLER — donmus sabitlerden (protokol par.4, par.6) -------
MIN_MAC = roi.GATE_MIN_MATCHES          # 150 sonuclanmis mac
MIN_MAC_GUNU = roi.GATE_MIN_DAYS        # 10
MIN_CIZGI_GOZLEM = roi.GATE_MIN_BETS    # 100 — cizginin sinava girmesi icin
MIN_KUYRUK_CIZGI = 2                    # protokol par.6 ("2 cizgi" kurali)
MIN_BURO = value.MIN_BOOKMAKERS         # 3 — uretim konsensusu ile ayni
DELTA_CAL = backtest.XI_GATE_DELTA      # 0.0005
GUVEN = 0.95
BOOT_N = 10_000
TOHUM = 20260903
CAPA = 2.5
KUYRUK = (3.5, 4.5, 5.5)
ALT_CIZGI = (0.5, 1.5)

MODEL_DEFTER = "data/alt_totals_model.csv"
CIKTI = "data/alt_totals_sinav.csv"
_OUTCOME = re.compile(r"(over|under)([0-9]+(?:\.[0-9]+)?)")


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


# --- saf yardimcilar (testli) ---------------------------------------------
def cizgi_sinifi(outcome: str):
    """'over3.5' -> ('yarim', 3.5, 'over'); 3.0 -> 'tam'; 2.25/2.75 ->
    'ceyrek'; taninmayan -> (None, None, None)."""
    m = _OUTCOME.fullmatch(str(outcome).strip().lower())
    if not m:
        return None, None, None
    line = float(m.group(2))
    kesir = round(line - np.floor(line), 2)
    sinif = ("yarim" if kesir == 0.5 else "tam" if kesir == 0.0
             else "ceyrek" if kesir in (0.25, 0.75) else None)
    return sinif, line, m.group(1)


def p_total_dizisi(satir) -> np.ndarray:
    """Model defteri satirindan p_total_0..p_total_{T-1}, p_total_{T}p."""
    kutular = [float(satir[f"p_total_{k}"]) for k in range(ALT_TOTALS_MODEL_TAVAN)]
    kutular.append(float(satir[f"p_total_{ALT_TOTALS_MODEL_TAVAN}p"]))
    return np.asarray(kutular)


def model_over(pt: np.ndarray, line: float) -> float:
    """P(toplam > cizgi) — yarim cizgide dogrudan; tam cizgide KOSULLU
    P(T>k | T!=k) (push disari, piyasa devig'iyle ayni tanim)."""
    k = int(np.floor(line))
    ust = float(pt[k + 1:].sum())
    if round(line - k, 2) == 0.0:
        payda = 1.0 - float(pt[k])
        return ust / payda if payda > 0 else float("nan")
    return ust


def capali_lambda(p_over_capa: float, capa: float = CAPA) -> float:
    """P(Pois(lambda) > capa) = p_over_capa olan lambda (brentq; tekil)."""
    k = int(np.floor(capa))
    f = lambda lam: (1.0 - poisson.cdf(k, lam)) - p_over_capa  # noqa: E731
    return float(brentq(f, 1e-9, 60.0))


def poisson_over(lam: float, line: float) -> float:
    return float(1.0 - poisson.cdf(int(np.floor(line)), lam))


def kuyruk_rho_kontrolu(lh: float, la: float,
                        rholar=(-0.15, -0.05, 0.0, 0.05, 0.10)) -> float:
    """DC grid'inin (rho'lu) kuyruk olasiliklari ile AYNI grid'in rho=0
    halinin kuyruk olasiliklari arasindaki en buyuk fark — beklenen ~0:
    rho yalniz 0-0/1-0/0-1/1-1 hucrelerini oynatir, toplam >= 3 kutlesine
    dokunmaz (protokol par.5 negatif kontrol 3)."""
    goals = np.arange(MAX_GOALS + 1)
    ph = poisson.pmf(goals, lh)
    pa = poisson.pmf(goals, la)
    gh, ga = np.meshgrid(goals, goals, indexing="ij")
    total = gh + ga
    taban = np.outer(ph, pa)
    taban = taban / taban.sum()
    en_buyuk = 0.0
    for rho in rholar:
        grid = np.outer(ph, pa) * _tau(gh.astype(float), ga.astype(float),
                                       np.full(taban.shape, lh),
                                       np.full(taban.shape, la), rho)
        grid = grid / grid.sum()
        for line in (CAPA, *KUYRUK):
            en_buyuk = max(en_buyuk, abs(float(grid[total > line].sum())
                                         - float(taban[total > line].sum())))
    return en_buyuk


def bernoulli_ll(p, y) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), 1e-12, 1 - 1e-12)
    y = np.asarray(y, dtype=float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def gun_kumeli_ortalama(deger, gunler, rng) -> tuple[float, float, float]:
    s = pd.DataFrame({"d": np.asarray(deger, dtype=float), "g": list(gunler)})
    g = s.groupby("g")["d"].agg(["sum", "count"])
    orn = roi._gun_kumeli_oran(g["sum"].to_numpy(float),
                               g["count"].to_numpy(float), rng, BOOT_N)
    q = 100 * (1 - GUVEN) / 2
    return (float(s["d"].mean()), float(np.percentile(orn, q)),
            float(np.percentile(orn, 100 - q)))


# --- evren -------------------------------------------------------------------
def _model_defteri(yol: str) -> pd.DataFrame:
    p = Path(yol)
    if not p.is_file():
        return pd.DataFrame()
    df = pd.read_csv(p)
    if df.empty or "merdiven_fetched_at" not in df.columns:
        return pd.DataFrame()
    df = df.sort_values("recorded_at").drop_duplicates("match_id", keep="last")
    return df[df["league"].isin(value.ACTIVE_LEAGUES)].copy()


def merdiven_konsensusu(odds: pd.DataFrame) -> dict[float, dict]:
    """Bir macin merdiveni: cizgi -> {'p_over', 'buro', 'sinif'}.
    Buro basina over+under cifti sart (Shin devig), >= MIN_BURO buro."""
    out: dict[float, dict] = {}
    if odds.empty:
        return out
    o = odds.copy()
    sinif = [cizgi_sinifi(x) for x in o["outcome"]]
    o["sinif"] = [s[0] for s in sinif]
    o["line"] = [s[1] for s in sinif]
    o["side"] = [s[2] for s in sinif]
    o = o[o["sinif"].notna()]
    for line, g in o.groupby("line"):
        adil = []
        for _, b in g.groupby("bookmaker"):
            b = b.drop_duplicates("side").set_index("side")
            if not {"over", "under"} <= set(b.index):
                continue
            pr = value.shin_probs(np.array([b.loc["over", "price"],
                                            b.loc["under", "price"]], float))
            adil.append(float(pr[0]))
        if len(adil) >= MIN_BURO:
            out[float(line)] = {"p_over": float(np.mean(adil)), "buro": len(adil),
                                "sinif": str(g["sinif"].iloc[0])}
    return out


def evren_kur(conn, model_df: pd.DataFrame) -> dict:
    """Mac bazli tablo: model marjinali + merdiven konsensusu + sonuc.
    Sonuc buyuklugu HESAPLANMAZ; yalniz sayaclar."""
    satirlar: list[dict] = []
    ceyrek = 0
    kurulum_bozuk = 0
    if len(model_df):
        ids = sorted({int(x) for x in model_df["match_id"]})
        son = pd.concat([pd.read_sql_query(
            f"""SELECT id AS match_id, fthg, ftag, date(match_date) AS mac_gunu
                FROM matches WHERE ftr IS NOT NULL
                      AND id IN ({','.join('?' * len(ids[i:i + 500]))})""",
            conn, params=tuple(ids[i:i + 500]))
            for i in range(0, len(ids), 500)], ignore_index=True)
        odds = pd.concat([pd.read_sql_query(
            f"""SELECT match_id, bookmaker, outcome, price, fetched_at FROM odds
                WHERE market = ? AND match_id IN ({','.join('?' * len(ids[i:i + 500]))})""",
            conn, params=(ALT_TOTALS_DB_MARKET, *ids[i:i + 500]))
            for i in range(0, len(ids), 500)], ignore_index=True)
        son_idx = son.set_index("match_id")
        for r in model_df.itertuples():
            mid = int(r.match_id)
            if mid not in son_idx.index:
                continue
            pt = p_total_dizisi(r._asdict())
            if abs((1.0 - pt[:3].sum()) - float(r.p_over25)) > 1e-9:
                kurulum_bozuk += 1
            o = odds[(odds["match_id"] == mid)
                     & (odds["fetched_at"] == str(r.merdiven_fetched_at))]
            ceyrek += int(sum(cizgi_sinifi(x)[0] == "ceyrek" for x in o["outcome"]))
            kons = merdiven_konsensusu(o)
            satirlar.append({
                "match_id": mid, "league": str(r.league),
                "mac_gunu": str(son_idx.loc[mid, "mac_gunu"]),
                "toplam": int(son_idx.loc[mid, "fthg"]) + int(son_idx.loc[mid, "ftag"]),
                "pt": pt, "lambda_home": float(r.lambda_home),
                "lambda_away": float(r.lambda_away),
                "kons": kons,
            })
    cizgi_sayac: dict[str, int] = {}
    for s in satirlar:
        for line in s["kons"]:
            cizgi_sayac[f"{line:g}"] = cizgi_sayac.get(f"{line:g}", 0) + 1
    return {
        "satirlar": satirlar,
        "sayac": {
            "model_satirli_mac": int(len(model_df)),
            "sonuclanmis_mac": len(satirlar),
            "mac_gunu": len({s["mac_gunu"] for s in satirlar}),
            "cizgi_gozlem": dict(sorted(cizgi_sayac.items(), key=lambda kv: float(kv[0]))),
            "ceyrek_cizgi_satiri": ceyrek,
            "yeniden_kurulum_bozuk": kurulum_bozuk,
            "kuyruk_cizgi_sinava_giren": sorted(
                f"{L:g}" for L in KUYRUK
                if cizgi_sayac.get(f"{L:g}", 0) >= MIN_CIZGI_GOZLEM),
        },
    }


def esik_durumu(sayac: dict) -> tuple[bool, list[str]]:
    eksik = []
    if sayac["sonuclanmis_mac"] < MIN_MAC:
        eksik.append(f"sonuclanmis mac {sayac['sonuclanmis_mac']} < {MIN_MAC}")
    if sayac["mac_gunu"] < MIN_MAC_GUNU:
        eksik.append(f"mac gunu {sayac['mac_gunu']} < {MIN_MAC_GUNU}")
    if len(sayac["kuyruk_cizgi_sinava_giren"]) < MIN_KUYRUK_CIZGI:
        eksik.append(f"sinava giren kuyruk cizgisi "
                     f"{len(sayac['kuyruk_cizgi_sinava_giren'])} < {MIN_KUYRUK_CIZGI}"
                     f" (cizgi basina >= {MIN_CIZGI_GOZLEM} gozlem)")
    return (not eksik), eksik


# --- ana akis ---------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="data/odds_sim.db")
    ap.add_argument("--model-defter", default=MODEL_DEFTER)
    ap.add_argument("--cikti", default=CIKTI)
    ap.add_argument("--evren-kontrol", action="store_true")
    a = ap.parse_args()

    model_df = _model_defteri(a.model_defter)
    with _conn(a.db) as conn:
        ev = evren_kur(conn, model_df)
    sayac = ev["sayac"]
    dolu, eksik = esik_durumu(sayac)
    print("=== ALTERNATE TOTALS SINAVI — on-kayit: "
          "raporlar/alt_totals_sinav_protokolu_2026-09-03.md ===")
    print(json.dumps(sayac, indent=1, ensure_ascii=False))
    print(f"\nORNEKLEM ESIKLERI: {'DOLU' if dolu else 'EKSIK'}")
    for e in eksik:
        print(f"  - {e}")
    if a.evren_kontrol:
        print("\n(evren kontrolu: hicbir sonuc buyuklugu hesaplanmadi — "
              "tek bakis kurali sonuca bakmayi yasaklar, sayaca degil)")
        return 0
    if not dolu:
        print("\nSONUC: incomplete — orneklem esikleri dolmadi. Metrik "
              "HESAPLANMADI (protokol par.7).")
        return 0
    if sayac["yeniden_kurulum_bozuk"]:
        print(f"\nSONUC: incomplete — P2 yeniden kurulum {sayac['yeniden_kurulum_bozuk']} "
              "satirda bozuk (p_over25 != 1 - sum(p_total_0..2)).")
        return 0

    rng = np.random.default_rng(TOHUM)
    kayit = []
    for s in ev["satirlar"]:
        if CAPA not in s["kons"]:
            continue
        lam = capali_lambda(s["kons"][CAPA]["p_over"])
        rho_fark = kuyruk_rho_kontrolu(s["lambda_home"], s["lambda_away"])
        for line, k in s["kons"].items():
            y = float(s["toplam"] > line)
            kayit.append({
                "match_id": s["match_id"], "league": s["league"],
                "mac_gunu": s["mac_gunu"], "line": line, "sinif": k["sinif"],
                "buro": k["buro"], "toplam": s["toplam"], "y": y,
                "p_piyasa": k["p_over"],
                "p_r1": poisson_over(lam, line),
                "p_r2": model_over(s["pt"], line),
                "rho_kuyruk_fark": rho_fark,
            })
    df = pd.DataFrame(kayit)
    Path(a.cikti).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.cikti, index=False)

    # negatif kontroller
    capa = df[(df["line"] == CAPA)]
    capa_fark = float(np.abs(capa["p_r1"] - capa["p_piyasa"]).max()) if len(capa) else 0.0
    rho_max = float(df["rho_kuyruk_fark"].max()) if len(df) else 0.0
    print(f"\nNEGATIF KONTROL — cipa ozdesligi (L={CAPA}): en buyuk |p_r1-p_piyasa| "
          f"{capa_fark:.2e} | kuyruk-rho farki en buyuk {rho_max:.2e}")
    if capa_fark > 1e-9 or rho_max > 1e-6:
        print("SONUC: incomplete — negatif kontrol dogrulamadi.")
        return 0

    # birincil: kuyruk cizgileri, R1
    sonuclar = {}
    print("\nBIRINCIL — kuyruk cizgileri, R1 (cipali Poisson) vs piyasa:")
    for L in KUYRUK:
        g = df[(df["line"] == L) & (df["sinif"] == "yarim")]
        if len(g) < MIN_CIZGI_GOZLEM:
            print(f"  L={L}: VERI-YETERSIZ (n={len(g)} < {MIN_CIZGI_GOZLEM})")
            continue
        d = bernoulli_ll(g["p_r1"], g["y"]) - bernoulli_ll(g["p_piyasa"], g["y"])
        ort, lo, hi = gun_kumeli_ortalama(d, g["mac_gunu"], rng)
        s_yon = float((g["p_piyasa"] - g["p_r1"]).mean())
        gecti = ort >= DELTA_CAL and lo > 0
        sonuclar[L] = (gecti, s_yon)
        print(f"  L={L}: d ort {ort:+.5f} %95 [{lo:+.5f}, {hi:+.5f}] "
              f"| s (piyasa-R1) {s_yon:+.4f} | n={len(g)} "
              f"| {'ESIK ASILDI' if gecti else 'ayirt edilemez'}")
    print("\nIKINCIL (bilgi) — R2 model marjinali vs piyasa, tum cizgiler:")
    for L, g in df.groupby("line"):
        d = bernoulli_ll(g["p_r2"], g["y"]) - bernoulli_ll(g["p_piyasa"], g["y"])
        print(f"  L={L:g} [{g['sinif'].iloc[0]}]: d ort {float(np.mean(d)):+.5f} n={len(g)}")

    asan = [L for L, (g, _) in sonuclar.items() if g]
    yonler = {np.sign(sonuclar[L][1]) for L in asan}
    if len(asan) >= MIN_KUYRUK_CIZGI and len(yonler) == 1:
        sonuc = "CURUDU"
    elif asan:
        sonuc = "KARISIK -> AYAKTA"
    else:
        sonuc = "AYAKTA"
    print(f"\nSONUC: Poisson ailesi {sonuc}  (sonuc dallari ON-TAAHHUT — "
          "protokol par.7, Hakan onayi 2026-09-03)")
    print(f"paired defter yazildi: {a.cikti} ({len(df)} satir)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
