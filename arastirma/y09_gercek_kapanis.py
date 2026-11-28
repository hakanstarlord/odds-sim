"""Y-09 lig kapisi tablosu — GERCEK KAPANIS fiyatiyla yeniden olcum (2026-09-03).

On-kayit: raporlar/y09_gercek_kapanis_2026-09-03.md (koşumdan ONCE yazildi).

NEDEN: kanonik defter (data/roi_results.csv) PRE-CLOSING fiyat tasir —
`price` = FD Max* (C'siz), `price_b365` = FD Avg* (C'siz); 2026-08-18
provenans olcumu. Gercek kapanis (MaxC/AvgC) 2026-08-28 kart backfill'iyle
canli DB'ye GERIYE DONUK doldu (2022-25, alti aktif lig; `b365c/maxc/avgc`
anahtarlari) ama `roi.py` `bookmaker='max'` ile pre-closing'i okumaya devam
etti — yani Y-09 tablosunun gercek kapanisa karsi hali hic olculmedi.
2026-08-18'de I1'in skill isareti gercek kapanisla DONUYORDU; 2026-08-24
golge kohortunda B1 en kotuydu. Sezon sonu MODEL-05 karari icin bu ucuncu
girdi bugunden uretilir.

KANONIK DEFTER DEGISMEZ (iskandinav/cin emsali): bu betik `cli backtest-roi`
kullanmaz ve ciktiyi data/roi_y09_kapanis_*.csv'ye yazar. Girdi canli DB'nin
SALT-OKUR anlik goruntusudur (VACUUM INTO), uretim defteri degil.

UC KOSUM (ayni anlik goruntu, ayni model A, ayni 28 gunluk yeniden fit):
  A  on-kapanis  — kanonik recete (p_market <- 'bet365'=Avg, fiyat <- max
                   over ['bet365','max']), sezon <= 2425, ORTAK evren
  B  gercek-kap. — p_market <- 'avgc', fiyat <- max over C anahtarlari
                   (= maxc), sezon <= 2425, ORTAK evren       [BIRINCIL CIFT]
  C  gercek-kap. — sezon <= 2526 (2025-26 dahil), TUM kapanisli evren [bilgi]
ORTAK evren = hem pre-closing hem gercek kapanis totals cifti olan maclar;
boylece A->B farki YALNIZ fiyat referansindan gelir (tek degiskenli atif).

Fiyat referansi `roi._load_closing`'in yerine gecen bir yukleyiciyle secilir
(monkeypatch — arastirma kancasi; roi.py'ye dokunulmaz).

    python arastirma/y09_gercek_kapanis.py --db <anlik_goruntu.db>
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odds_sim import backtest, roi, value  # noqa: E402

# C_ANAHTAR yalniz TOTALS varyant secimini tanimlar (on-kapanis: bunlari
# DUSUR; gercek-kapanis: YALNIZ bunlari tut) ve 2026-09-03 kosumunda ne ise
# ODUR — dokunulmadi. `pinnaclec` burada YOKTUR ve olmasi da gerekmez:
# CLOSING_1X2_PINNACLE_COLUMNS 1X2'ye ozgudur, totals'ta pinnaclec satiri
# uretilmez. 1X2 kolunun korunmasi kumeye degil, kapanis_yukle icindeki
# TEKRAR-URETILEBILIRLIK ONARIMI'na baglidir (2026-09-07; oradaki yoruma bak)
# ve o onarim `roi.KAPANIS_BUROLARI | roi.BEKLEYEN_BUROLAR`'dan TURER, yani
# uretim tarafina yeni bir kapanis grubu eklenirse burasi kendiliginden
# kapsar.
C_ANAHTAR = {"maxc", "avgc", "b365c"}
LIGLER = sorted(value.ACTIVE_LEAGUES)
KOSUMLAR = (
    # ad, varyant, sezon tavani, ortak evren mi
    ("A_on_kapanis", "on-kapanis", "2425", True),
    ("B_gercek_kapanis", "gercek-kapanis", "2425", True),
    ("C_gercek_kapanis_2526", "gercek-kapanis", "2526", False),
)


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


def ortak_evren(conn, league: str) -> set[int]:
    """Hem pre-closing ('bet365' over+under) hem gercek kapanis ('avgc'
    over+under) totals cifti olan maclar."""
    rows = conn.execute(
        """SELECT o.match_id, o.bookmaker, COUNT(DISTINCT o.outcome)
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.fetched_at = 'closing' AND o.market = 'totals'
                 AND o.bookmaker IN ('bet365', 'avgc')
           GROUP BY o.match_id, o.bookmaker HAVING COUNT(DISTINCT o.outcome) = 2""",
        (league,)).fetchall()
    var: dict[int, set[str]] = {}
    for mid, book, _ in rows:
        var.setdefault(int(mid), set()).add(str(book))
    return {mid for mid, b in var.items() if b == {"bet365", "avgc"}}


def kapanis_yukle(conn, league: str, varyant: str,
                  evren: set[int] | None) -> dict:
    """roi._load_closing'in varyantli esdegeri: ayni sozluk sekli
    match_id -> {market: {bookmaker: {outcome: price}}}.

    on-kapanis: totals'ta C anahtarlari DUSER (kanonik recete birebir).
    gercek-kapanis: totals'ta YALNIZ C anahtarlari kalir ve 'avgc' ->
    'bet365' olarak adlanir (roi._bets_for_match p_market'i o anahtardan
    okur); en iyi fiyat kalanlarin maksimumu = maxc.
    1X2 kolunda HER IKI varyantta da kapanis (`c`) ve bekleyen (`*fd`)
    anahtarlar DUSER — geriye pre-closing bet365/max/avg/pinnacle kalir.
    """
    rows = conn.execute(
        """SELECT o.match_id, o.market, o.bookmaker, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.fetched_at = 'closing'""", (league,)).fetchall()
    out: dict = {}
    for mid, market, book, outcome, price in rows:
        if evren is not None and int(mid) not in evren:
            continue
        # >>> TEKRAR-URETILEBILIRLIK ONARIMI (2026-09-07) — evren DEGISMEDI.
        # Bu betik 2026-09-03'te kostu; O GUN 1x2'de c'li anahtar YOKTU ve
        # `*fd` ailesi hic yoktu. 09-06 arsiv dolumu (b365c/maxc/avgc/
        # pinnaclec, sezonlar 2122..2526) ve 09-07 Adim 0 (maxfd/avgfd/b365fd)
        # onlari sonradan getirdi; asagidaki market kapisi yalniz totals'i
        # suzdugu icin 1x2 kolu bugun onlari ALIRDI ve A kolunun docstring'de
        # verdigi soz ("fiyat <- pre-closing max") TUTMAZDI. Bu iki satir
        # betigin KENDI kosum evrenini geri getirir, yeni bir evren KURMAZ.
        if book in roi.BEKLEYEN_BUROLAR:
            continue
        if market != "totals" and book in roi.KAPANIS_BUROLARI:
            continue
        if market == "totals":
            if varyant == "on-kapanis":
                if book in C_ANAHTAR:
                    continue
            else:
                if book not in C_ANAHTAR:
                    continue
                if book == "avgc":
                    book = "bet365"
        out.setdefault(mid, {}).setdefault(market, {}).setdefault(book, {})[outcome] = price
    return out


def kos(conn, ad: str, varyant: str, sezon_tavani: str, ortak: bool,
        retrain_days: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    kayitlar, calibler = [], []
    for lig in LIGLER:
        goals = backtest.load_league(conn, lig)
        if goals.empty:
            print(f"  {lig}: veri yok")
            continue
        goals = goals[goals["season"].isna() | (goals["season"] <= sezon_tavani)]
        evren = ortak_evren(conn, lig) if ortak else None
        orijinal = roi._load_closing
        roi._load_closing = lambda c, lg, v=varyant, e=evren: kapanis_yukle(c, lg, v, e)
        try:
            t0 = time.time()
            rec, cal = roi.run_roi_backtest(conn, goals, lig,
                                            retrain_days=retrain_days,
                                            blend_alpha=None)
        finally:
            roi._load_closing = orijinal
        print(f"  [{ad}] {lig}: {len(rec)} bahis, {len(cal)} kalibrasyon kaydi, "
              f"evren {'ortak ' + str(len(evren)) if evren is not None else 'tum'} "
              f"({time.time() - t0:.0f}s)", flush=True)
        if not rec.empty:
            rec = rec.copy()
            rec["kosum"] = ad
            kayitlar.append(rec)
        if not cal.empty:
            cal = cal.copy()
            cal["kosum"] = ad
            calibler.append(cal)
    rec_df = pd.concat(kayitlar, ignore_index=True) if kayitlar else pd.DataFrame()
    cal_df = pd.concat(calibler, ignore_index=True) if calibler else pd.DataFrame()
    return rec_df, cal_df


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", required=True, help="canli DB'nin salt-okur anlik goruntusu")
    ap.add_argument("--cikti-dizin", default="data")
    ap.add_argument("--retrain-days", type=int, default=28)
    ap.add_argument("--kosum", nargs="*", default=None,
                    help="yalniz bu kosumlar (varsayilan: hepsi)")
    a = ap.parse_args()
    veri = Path(a.cikti_dizin)
    veri.mkdir(parents=True, exist_ok=True)

    with _conn(a.db) as conn:
        for ad, varyant, tavan, ortak in KOSUMLAR:
            if a.kosum and ad not in a.kosum:
                continue
            print(f"\n=== KOSUM {ad}: {varyant}, sezon <= {tavan}, "
                  f"{'ORTAK evren' if ortak else 'TUM kapanisli evren'} ===", flush=True)
            rec, cal = kos(conn, ad, varyant, tavan, ortak, a.retrain_days)
            rec.to_csv(veri / f"roi_y09_kapanis_{ad}.csv", index=False)
            cal.to_csv(veri / f"roi_calib_y09_kapanis_{ad}.csv", index=False)
            if rec.empty or cal.empty:
                print("  (bos — tablo uretilemedi)")
                continue
            print("\n  Y-09 tablosu (roi.league_gate_table, donmus esikler):")
            tablo = roi.league_gate_table(rec, cal)
            with pd.option_context("display.width", 160, "display.max_columns", 20):
                print(tablo.to_string(index=False, float_format=lambda x: f"{x:.5f}"))
            tablo.to_csv(veri / f"y09_tablo_{ad}.csv", index=False)
            # kapili shin totals akisi: mac/gun/bahis sayilari (evren dokumu)
            g = roi._gated_totals(rec)
            print(f"  kapili totals bahis {len(g)} / gun {g['date'].nunique()} / "
                f"mac {cal[cal['market'] == 'totals']['match_id'].nunique()}")
    print("\nKanonik defter (data/roi_results.csv) DOKUNULMADI; ciktilar "
          "roi_y09_kapanis_*.csv / y09_tablo_*.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
