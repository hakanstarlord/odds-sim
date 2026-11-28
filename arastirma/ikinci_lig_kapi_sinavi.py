"""İkinci ligler (E1/D2/SP2/I2/F2) + D1/N1/P1 — Y-09 kapı sınavı, GERÇEK
kapanış (2026-09-05, Hakan: "önerilenleri uygula").

ÖN-KAYIT: raporlar/ikinci_lig_kapi_sinavi_2026-09-05.md (§1-§3 koşumdan
ÖNCE yazıldı). Kalıp: arastirma/y09_gercek_kapanis.py (fiyat yükleyicisi,
gerçek-kapanış varyantı) + arastirma/cin_kapi_sinavi.py (izole ölçüm DB,
1X2 analoğu). Kanonik defter, üretim DB ve kapı sabitleri DOKUNULMAZ.

İki adım:
    python arastirma/ikinci_lig_kapi_sinavi.py --kur --dosya-dizin <fd_csv_dizini>
    python arastirma/ikinci_lig_kapi_sinavi.py --kos

--kur: yerel FD CSV'lerini (sunucudan alınmış, ana şema, <KOD>_<sezon>.csv)
       ÜRETİM ingest yoluyla (fetch_history -> download_season yerel dosyaya
       yönlendirilmiş -> store_season) izole DB'ye yazar.
--kos: her lig için Model A, 28 günlük yeniden fit; ikinci lig ÜST LİGİYLE
       havuzlanır (üretim eşdeğeri), ξ üst ligin ξ'si; totals gerçek kapanış
       (avgc->bet365, maxc en iyi), 1X2 pre-closing (bet365/pinnacle/avg).
       Çıktı: data/roi_ikinci_lig.csv, data/roi_calib_ikinci_lig.csv,
       data/y09_tablo_ikinci_lig_{totals,1x2}.csv ve konsol tabloları.
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

KOK = Path(__file__).resolve().parent.parent
os.environ.setdefault("ODDS_DB_PATH", str(KOK / "data" / "ikinci_lig.db"))

from odds_sim import backtest, db, football_data_uk, model, roi  # noqa: E402
from odds_sim.value import MAX_EV, MAX_PRICE_1X2  # noqa: E402

# Sınav evreni ve aileler (ön-kayıt §2.4). Anahtar: sınanan lig kodu,
# değer: (havuz üst ligi | None, aile).
LIGLER: dict[str, tuple[str | None, str]] = {
    "E0B": ("E0", "A_ikinci"), "D1B": ("D1", "A_ikinci"), "SP1B": ("SP1", "A_ikinci"),
    "I1B": ("I1", "A_ikinci"), "F1B": ("F1", "A_ikinci"),
    "D1": (None, "B_aday"), "N1": (None, "B_aday"), "P1": (None, "B_aday"),
    "E0": (None, "K_kontrol"), "SP1": (None, "K_kontrol"),
    "I1": (None, "K_kontrol"), "F1": (None, "K_kontrol"),
}
SEZON_TAVANI = "2526"
# C_ANAHTAR yalniz TOTALS varyant secimini tanimlar ve kosum gunundeki
# haliyle DOKUNULMADI. 1X2 kolunun korunmasi kapanis_yukle icindeki
# TEKRAR-URETILEBILIRLIK ONARIMI'na baglidir (2026-09-07) ve o onarim
# roi.KAPANIS_BUROLARI | roi.BEKLEYEN_BUROLAR'dan TURER.
C_ANAHTAR = {"maxc", "avgc", "b365c"}
INDIRILEN = ["E0", "E0B", "D1", "D1B", "SP1", "SP1B", "I1", "I1B",
             "F1", "F1B", "N1", "P1"]


# --------------------------------------------------------------------------
# --kur: yerel dosyadan üretim ingest yolu
# --------------------------------------------------------------------------
def _yerel_indirici(dizin: Path):
    """download_season'ın yerel-dosya eşdeğeri: aynı çözme sırası (utf-8
    sonra latin-1), aynı ayrıştırma, aynı Div kimlik kapısı ve satır kapısı;
    yalnız ağ ve snapshot yok. Dosya yoksa HTTPError (fetch_history 'indirilemedi'
    der ve devam eder — 2627 bilerek yok)."""
    def indir(league: str, season: str) -> tuple[pd.DataFrame, str]:
        fd_code = football_data_uk.FD_CODES.get(league, league)
        yol = dizin / f"{fd_code}_{season}.csv"
        if not yol.exists():
            raise requests.HTTPError(f"yerel dosya yok: {yol.name}")
        raw_bytes = yol.read_bytes()
        try:
            raw = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raw = raw_bytes.decode("latin-1")
        source = "football-data.co.uk"
        df = pd.read_csv(io.StringIO(raw), on_bad_lines="skip")
        required = ["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"]
        missing = set(required) - set(df.columns)
        if missing:
            raise football_data_uk.ingest_validation.IngestValidationError(
                f"{source}: zorunlu CSV kolonlari eksik: {sorted(missing)}")
        football_data_uk._div_dogrula(df, fd_code, source)
        ham_satir = max(0, sum(1 for kayit in csv.reader(io.StringIO(raw))
                               if any(h.strip() for h in kayit)) - 1)
        ayrisma_atlanan = max(0, ham_satir - len(df))
        df = football_data_uk._gecerli_satirlar(df, required, source,
                                                ayrisma_atlanan, ham_satir)
        return df, source
    return indir


def kur(dizin: Path) -> None:
    conn = db.connect()
    db.init_db(conn)
    orijinal = football_data_uk.download_season
    football_data_uk.download_season = _yerel_indirici(dizin)
    try:
        # 6 sezon kodu = 2122 … 2627; 2627 dosyası bilerek yok (HTTPError -> atlanır)
        saved = football_data_uk.fetch_history(conn, INDIRILEN, 6)
    finally:
        football_data_uk.download_season = orijinal
    conn.commit()
    print("\nKaydedilen maç sayıları:", saved)
    for lg, n, s0, s1 in conn.execute(
            """SELECT league, COUNT(*), MIN(season), MAX(season) FROM matches
               GROUP BY league ORDER BY league"""):
        tot = conn.execute(
            """SELECT COUNT(DISTINCT o.match_id) FROM odds o JOIN matches m
               ON m.id=o.match_id WHERE m.league=? AND o.bookmaker='avgc'""",
            (lg,)).fetchone()[0]
        print(f"  {lg:5s} {n:5d} maç  sezon {s0}-{s1}  gerçek-kapanış totals'lı maç {tot}")


# --------------------------------------------------------------------------
# --kos
# --------------------------------------------------------------------------
def kapanis_yukle(conn, league: str) -> dict:
    """y09_gercek_kapanis.kapanis_yukle('gercek-kapanis') birebir: totals'ta
    YALNIZ C anahtarları kalır, avgc -> bet365 (p_market referansı), en iyi
    fiyat = maxc. 1X2'de kapanış (`c`) ve bekleyen (`*fd`) anahtarlar DÜŞER;
    geriye pre-closing bet365/pinnacle/avg kalır."""
    rows = conn.execute(
        """SELECT o.match_id, o.market, o.bookmaker, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.fetched_at = 'closing'""", (league,)).fetchall()
    out: dict = {}
    for mid, market, book, outcome, price in rows:
        # TEKRAR-URETILEBILIRLIK ONARIMI (2026-09-07) — evren DEGISMEDI:
        # bu kosum 2026-09-05'te, 09-06 arsiv dolumundan ve 09-07 Adim 0'dan
        # ONCE yapildi; o gun 1x2'de c'li ve `*fd` anahtar YOKTU. Onarim
        # ozellikle burada kritiktir cunku `_gated_1x2` ACIK bir 1X2 analogu
        # uretir — totals-only hafifletici bu betikte GECMEZ.
        if book in roi.BEKLEYEN_BUROLAR:
            continue
        if market != "totals" and book in roi.KAPANIS_BUROLARI:
            continue
        if market == "totals":
            if book not in C_ANAHTAR:
                continue
            if book == "avgc":
                book = "bet365"
        out.setdefault(mid, {}).setdefault(market, {}).setdefault(book, {})[outcome] = price
    return out


def _gated_1x2(records: pd.DataFrame) -> pd.DataFrame:
    """1X2 analoğunun ROI evreni: roi.apply_gates (shin + fiyat<=2,00) +
    EV penceresi — _gated_totals'ın 1X2 karşılığı."""
    df = roi.apply_gates(records)
    df = df[(df["market"] == "1x2") & (df["price"] <= MAX_PRICE_1X2)]
    return df[(df["ev"] >= roi.EV_THRESHOLD) & (df["ev"] <= MAX_EV)]


def lig_kapisi_1x2(records: pd.DataFrame, calib: pd.DataFrame,
                   aileler: dict[str, str]) -> pd.DataFrame:
    """Y-09'un 1X2 analoğu (CN1 sınavı §3-5 ön-kaydı, kod olarak):
    roi.league_gate_table ile aynı eşikler/bootstrap/IUT; farklar —
    market 1x2, maç sayısı match_id bazında (3 satır/maç), ROI evreni
    _gated_1x2, Holm AİLE İÇİNDE koşar."""
    eps = 1e-12
    cal = calib[calib["market"] == "1x2"].copy()
    cal["won"] = cal["won"].astype(float)
    cal["p_blend"] = roi.BLEND * cal["p_model"] + (1 - roi.BLEND) * cal["p_market"]
    for col in ("p_blend", "p_market"):
        p = cal[col].clip(eps, 1 - eps)
        cal["ll_" + col] = -(cal["won"] * np.log(p) + (1 - cal["won"]) * np.log(1 - p))
    bets = _gated_1x2(records).copy()
    bets["_pay"] = bets["stake_kelly"] * bets["pnl_flat"]
    rows = []
    for lg in sorted(set(cal["league"])):
        c = cal[cal["league"] == lg]
        b = bets[bets["league"] == lg]
        n_bahis, n_mac, n_gun = len(b), c["match_id"].nunique(), b["date"].nunique()
        satir = {"league": lg, "aile": aileler.get(lg, "?"), "bahis": n_bahis,
                 "gun": n_gun, "mac": n_mac,
                 "skill": float(c["ll_p_market"].mean() - c["ll_p_blend"].mean()),
                 "roi_kelly": float((b["_pay"].sum() / b["stake_kelly"].sum())
                                    if b["stake_kelly"].sum() > 0 else 0.0)}
        if (n_bahis < roi.GATE_MIN_BETS or n_gun < roi.GATE_MIN_DAYS
                or n_mac < roi.GATE_MIN_MATCHES):
            satir.update({"skill_alt": np.nan, "skill_p": np.nan,
                          "roi_alt": np.nan, "roi_p": np.nan, "karar": "VERI-YETERSIZ"})
            rows.append(satir)
            continue
        rng = roi._rng_for(lg)
        cg = c.groupby("date").agg(fark=("ll_p_market", "sum"),
                                   fark_b=("ll_p_blend", "sum"), n=("won", "size"))
        s_orn = roi._gun_kumeli_oran((cg["fark"] - cg["fark_b"]).to_numpy(),
                                     cg["n"].to_numpy(dtype=float), rng, roi.GATE_BOOT_N)
        bg = b.groupby("date").agg(pay=("_pay", "sum"), payda=("stake_kelly", "sum"))
        r_orn = roi._gun_kumeli_oran(bg["pay"].to_numpy(), bg["payda"].to_numpy(),
                                     rng, roi.GATE_BOOT_N)
        alt_q = 100 * (1 - roi.GATE_CONF)
        satir.update({
            "skill_alt": float(np.percentile(s_orn, alt_q)),
            "skill_p": float((np.sum(s_orn <= 0) + 1) / (roi.GATE_BOOT_N + 1)),
            "roi_alt": float(np.percentile(r_orn, alt_q)),
            "roi_p": float((np.sum(r_orn <= 0) + 1) / (roi.GATE_BOOT_N + 1)),
            "karar": ""})
        rows.append(satir)
    tablo = pd.DataFrame(rows)
    if tablo.empty:
        return tablo
    tablo["p_holm"] = np.nan
    esik = 1 - roi.GATE_CONF
    for aile in sorted(set(tablo["aile"])):
        t = tablo[(tablo["aile"] == aile) & (tablo["karar"] != "VERI-YETERSIZ")]
        if t.empty:
            continue
        qh = roi._iut_holm(dict(zip(t["league"], t["skill_p"])),
                           dict(zip(t["league"], t["roi_p"])))
        for i in t.index:
            lg = tablo.at[i, "league"]
            tablo.at[i, "p_holm"] = qh[lg]
            tablo.at[i, "karar"] = "GECER" if qh[lg] < esik else "KALIR"
    return tablo.sort_values(["aile", "league"]).reset_index(drop=True)


def totals_tablosu_aile_ici(records: pd.DataFrame, calib: pd.DataFrame,
                            aileler: dict[str, str]) -> pd.DataFrame:
    """roi.league_gate_table AİLE BAŞINA çağrılır (Holm aile içinde; ön-kayıt
    §2.4). Tablonun kendisi ve eşikleri birebir üretim fonksiyonudur."""
    parcalar = []
    for aile in sorted(set(aileler.values())):
        ligler = [lg for lg, a in aileler.items() if a == aile]
        rec = records[records["league"].isin(ligler)]
        cal = calib[calib["league"].isin(ligler)]
        if rec.empty or cal.empty:
            continue
        t = roi.league_gate_table(rec, cal)
        if not t.empty:
            t.insert(1, "aile", aile)
            parcalar.append(t)
    return (pd.concat(parcalar, ignore_index=True) if parcalar else pd.DataFrame())


def kos(retrain_days: int) -> None:
    conn = db.connect()
    aileler = {lg: a for lg, (_, a) in LIGLER.items()}
    ust_of = {lg: (ust or lg) for lg, (ust, _) in LIGLER.items()}
    kayitlar, calibler = [], []
    orj_load, orj_xi = roi._load_closing, roi.get_xi
    roi._load_closing = kapanis_yukle
    roi.get_xi = lambda lg: model.get_xi(ust_of.get(lg, lg))
    try:
        for lg, (ust, aile) in LIGLER.items():
            # İkinci lig: üst ligin havuzu (üst + feeder) yüklenir, tahmin
            # yalnız `lg` satırlarından okunur (run_roi_backtest top=league).
            goals = backtest.load_league(conn, ust or lg)
            goals = goals[goals["season"].isna() | (goals["season"] <= SEZON_TAVANI)]
            if goals[goals["league"] == lg].empty:
                print(f"  {lg}: veri yok, atlandı")
                continue
            t0 = time.time()
            rec, cal = roi.run_roi_backtest(conn, goals, lg,
                                            retrain_days=retrain_days,
                                            blend_alpha=None)
            print(f"  [{aile}] {lg}: havuz {ust or lg} ({len(goals)} maç, "
                  f"ξ={roi.get_xi(lg):g}) → {len(rec)} bahis, {len(cal)} kalibrasyon "
                  f"kaydı ({time.time() - t0:.0f}s)", flush=True)
            if not rec.empty:
                kayitlar.append(rec.assign(aile=aile))
            if not cal.empty:
                calibler.append(cal.assign(aile=aile))
    finally:
        roi._load_closing, roi.get_xi = orj_load, orj_xi

    veri = KOK / "data"
    records = pd.concat(kayitlar, ignore_index=True) if kayitlar else pd.DataFrame()
    calib = pd.concat(calibler, ignore_index=True) if calibler else pd.DataFrame()
    records.to_csv(veri / "roi_ikinci_lig.csv", index=False)
    calib.to_csv(veri / "roi_calib_ikinci_lig.csv", index=False)
    print(f"\nKanıt: roi_ikinci_lig.csv ({len(records)}), "
          f"roi_calib_ikinci_lig.csv ({len(calib)})")
    if records.empty or calib.empty:
        print("Boş — tablo üretilemedi")
        return

    fmt = lambda x: f"{x:.5f}"  # noqa: E731
    with pd.option_context("display.width", 220, "display.max_columns", 30):
        print("\n=== ALT/ÜST — Y-09 tablosu (roi.league_gate_table, donmuş eşikler; "
              "Holm aile içinde) ===")
        t_tot = totals_tablosu_aile_ici(records, calib, aileler)
        print(t_tot.to_string(index=False, float_format=fmt))
        t_tot.to_csv(veri / "y09_tablo_ikinci_lig_totals.csv", index=False)

        print("\n=== 1X2 — Y-09 analoğu (CN1 ön-kaydı; shin + fiyat<=2,00 + EV "
              "penceresi; Holm aile içinde) ===")
        t_1x2 = lig_kapisi_1x2(records, calib, aileler)
        print(t_1x2.to_string(index=False, float_format=fmt))
        t_1x2.to_csv(veri / "y09_tablo_ikinci_lig_1x2.csv", index=False)

    print("\nKapılı 1X2 akış (shin + <=2,00 + EV penceresi), lig başına düz ROI:")
    g = _gated_1x2(records)
    for lg, d in g.groupby("league"):
        print(f"  {lg:5s} n={len(d):4d} ort.oran={d['price'].mean():.3f} "
              f"düz={d['pnl_flat'].mean():+.3%}")
    print("\nKanonik defter (data/roi_results.csv), üretim DB ve kapı sabitleri "
          "DOKUNULMADI.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kur", action="store_true")
    ap.add_argument("--dosya-dizin", default=None)
    ap.add_argument("--kos", action="store_true")
    ap.add_argument("--retrain-days", type=int, default=28)
    a = ap.parse_args()
    if a.kur:
        if not a.dosya_dizin:
            ap.error("--kur için --dosya-dizin gerekli")
        kur(Path(a.dosya_dizin))
    if a.kos:
        kos(a.retrain_days)
    if not (a.kur or a.kos):
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
