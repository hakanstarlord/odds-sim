"""İzleme ligi (D1) gölge defter okuması — ÖN-KAYITLI (2026-09-05, Hakan:
"gölge defter biriksin").

Ön-kayıt: raporlar/d1_golge_okuma_onkayit_2026-09-05.md. Bu betik KARAR
vermez; ön-kayıttaki ölçüleri (M1-M4) ve okuma kuralının sonucunu basar.
Girdi canlı DB'nin SALT-OKUR anlık görüntüsüdür (VACUUM INTO; 09-03 emsali).

    python arastirma/d1_golge_okuma.py --db <anlik_goruntu.db> [--lig D1]
                                       [--baslangic 2026-09-06]

Ölçüler:
  M1  "akışta olsaydı geçerdi" alt kümesi (1X2 ≤ MAX_PRICE_1X2 + EV ≤ MAX_EV;
      totals ≤ MAX_PRICE_TOTALS ayrı satır) — düz ROI, gün-kümeli %90 aralık
  M2  tüm izleme adayları, fiyat bandı kırılımı (gölge analizi formatı)
  M3  sanal CLV — monitor.clv_report tanımı birebir (kapanış penceresi ≤3 sa,
      önce Pinnacle, yoksa son çekimin en iyi fiyatı), ort. log CLV +
      gün-kümeli %95 tek yönlü alt sınır, kapsam, beat rate (bilgi)
  M4  eşzamanlı kontrol: aynı kayıt penceresinde AKIŞ liglerinin kapıdan
      GEÇEN (tradeable=1) satırları için M1/M3; fark (izleme − akış) gün-kümeli
      bootstrap %90 aralığı (parite okuması)
Tetik (ara bakış): ≥200 sonuçlanmış izleme ayağı VE ≥20 maç günü.
Karar-değerli okuma: M1 1X2 alt kümesi ≥100 ayak VE ≥10 gün (Y-09 min-N).
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from arastirma.golge_defter_analiz import bootstrap_ci  # noqa: E402
from odds_sim import roi, value  # noqa: E402
from odds_sim.odds_api import CLOSING_WINDOW_HOURS  # noqa: E402
from odds_sim.settle import _leg_won  # noqa: E402

TETIK_AYAK, TETIK_GUN = 200, 20            # ön-kayıt §3: ara bakış tetiği
KARAR_AYAK, KARAR_GUN = roi.GATE_MIN_BETS, roi.GATE_MIN_DAYS   # 100 / 10
BOOT_N = 10_000
SEED = 20260905


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    c.row_factory = sqlite3.Row
    return c


def satirlar(conn, ligler: tuple[str, ...], baslangic: str) -> list[dict]:
    """Gölge satırları + maç sonucu + sanal kapanış referansı (clv_report
    tanımı birebir: pencere içinde önce Pinnacle, yoksa son çekimin en iyi
    fiyatı; pencere dışı çekim referans DEĞİLDİR)."""
    # sqlite3 tek stil ister: hepsi ADLI parametre (:pencere + :lig0.. + :baslangic)
    params = {"pencere": f"-{CLOSING_WINDOW_HOURS} hours", "baslangic": baslangic}
    params.update({f"lig{i}": lg for i, lg in enumerate(ligler)})
    lig_yer = ", ".join(f":lig{i}" for i in range(len(ligler)))
    q = f"""
        SELECT s.match_id, s.league, s.market, s.outcome, s.price, s.ev,
               s.tradeable, s.recorded_at, m.match_date, m.status, m.ftr,
               m.fthg, m.ftag, m.hc, m.ac, m.htr,
               COALESCE(
                 (SELECT o.price FROM odds o
                  WHERE o.match_id = s.match_id AND o.market = s.market
                        AND o.outcome = s.outcome AND o.bookmaker = 'pinnacle'
                        AND o.fetched_at != 'closing'
                        AND datetime(o.fetched_at) >= datetime(m.match_date, :pencere)
                        AND datetime(o.fetched_at) <= datetime(m.match_date)
                  ORDER BY o.fetched_at DESC LIMIT 1),
                 (SELECT MAX(o.price) FROM odds o
                  WHERE o.match_id = s.match_id AND o.market = s.market
                        AND o.outcome = s.outcome AND o.fetched_at != 'closing'
                        AND datetime(o.fetched_at) >= datetime(m.match_date, :pencere)
                        AND datetime(o.fetched_at) <= datetime(m.match_date)
                        AND o.fetched_at = (SELECT MAX(o2.fetched_at) FROM odds o2
                                            WHERE o2.match_id = s.match_id
                                                  AND o2.market = s.market
                                                  AND o2.outcome = s.outcome
                                                  AND o2.fetched_at != 'closing'
                                                  AND datetime(o2.fetched_at) >= datetime(m.match_date, :pencere)
                                                  AND datetime(o2.fetched_at) <= datetime(m.match_date)))
               ) AS kapanis
        FROM shadow_picks s JOIN matches m ON m.id = s.match_id
        WHERE s.league IN ({lig_yer})
              AND s.recorded_at >= :baslangic
        ORDER BY m.match_date"""
    rows = [dict(r) for r in conn.execute(q, params)]
    for r in rows:
        r["_gun"] = str(r["match_date"])[:10]
        r["_won"] = None
        if r["status"] in ("finished", "settled") and r["ftr"] and r["fthg"] is not None:
            r["_won"] = _leg_won(r["market"], r["outcome"], r["fthg"], r["ftag"],
                                 r["ftr"], r["hc"], r["ac"], r["htr"])
        r["_pnl"] = None if r["_won"] is None else ((r["price"] - 1.0) if r["_won"] else -1.0)
        r["_logclv"] = (float(np.log(r["price"] / r["kapanis"]))
                        if r["kapanis"] and r["kapanis"] > 0 else None)
    return rows


def gecerdi(r: dict) -> str | None:
    """Akışta olsaydı kapıdan geçer miydi (lig kapısı HARİÇ)?"""
    if r["ev"] > value.MAX_EV:
        return None
    if r["market"] == "1x2" and r["price"] <= value.MAX_PRICE_1X2:
        return "1x2"
    if r["market"] == "totals" and r["price"] <= value.MAX_PRICE_TOTALS:
        return "totals"
    return None


def blok(baslik: str, rows: list[dict]) -> dict:
    rows = [r for r in rows if r["_pnl"] is not None]
    n = len(rows)
    if not n:
        print(f"  {baslik:52s} —")
        return {"n": 0}
    hit = sum(1 for r in rows if r["_won"])
    pnl = [r["_pnl"] for r in rows]
    roi_ = sum(pnl) / n
    lo, hi = bootstrap_ci(pnl, [r["_gun"] for r in rows])
    gun = len({r["_gun"] for r in rows})
    print(f"  {baslik:52s} N={n:4d} isabet {hit:3d}/{n:<4d} ROI %{100 * roi_:+6.1f} "
          f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}] gün {gun}")
    return {"n": n, "gun": gun, "roi": roi_, "lo": lo, "hi": hi, "rows": rows}


def clv_blok(baslik: str, rows: list[dict], rng) -> dict:
    sonuc = [r for r in rows if r["_pnl"] is not None]
    ref = [r for r in sonuc if r["_logclv"] is not None]
    if not sonuc:
        print(f"  {baslik:52s} —")
        return {"n": 0}
    kapsam = len(ref) / len(sonuc)
    if not ref:
        print(f"  {baslik:52s} kapsam 0/{len(sonuc)}")
        return {"n": 0, "kapsam": 0.0}
    gun: dict[str, list[float]] = defaultdict(list)
    for r in ref:
        gun[r["_gun"]].append(r["_logclv"])
    pay = np.array([sum(v) for v in gun.values()])
    payda = np.array([len(v) for v in gun.values()], dtype=float)
    orn = roi._gun_kumeli_oran(pay, payda, rng, BOOT_N)
    ort = float(pay.sum() / payda.sum())
    alt = float(np.percentile(orn, 5))
    beat = sum(1 for r in ref if r["_logclv"] > 0) / len(ref)
    print(f"  {baslik:52s} N={len(ref):4d} kapsam %{100 * kapsam:.0f} ort.logCLV "
          f"{ort:+.4f} (%{100 * np.expm1(ort):+.2f}) alt sınır(%95) {alt:+.4f} "
          f"beat %{100 * beat:.0f} gün {len(gun)}")
    return {"n": len(ref), "kapsam": kapsam, "ort": ort, "alt": alt,
            "beat": beat, "gun": gun}


def fark_araligi(a: dict, b: dict, rng, anahtar: str) -> tuple[float, float] | None:
    """(a − b) gün-kümeli bootstrap %90 aralığı; a/b `blok` çıktıları."""
    if not a.get("n") or not b.get("n"):
        return None
    def gun_topla(bl):
        g: dict[str, list[float]] = defaultdict(list)
        for r in bl["rows"]:
            g[r["_gun"]].append(r[anahtar])
        return g
    ga, gb = gun_topla(a), gun_topla(b)
    gunler = sorted(set(ga) | set(gb))
    pa = np.array([sum(ga.get(g, [])) for g in gunler])
    na = np.array([len(ga.get(g, [])) for g in gunler], float)
    pb = np.array([sum(gb.get(g, [])) for g in gunler])
    nb = np.array([len(gb.get(g, [])) for g in gunler], float)
    sec = rng.integers(0, len(gunler), size=(BOOT_N, len(gunler)))
    def oran(p, n):
        pp, nn = p[sec].sum(1), n[sec].sum(1)
        return np.where(nn > 0, pp / np.where(nn > 0, nn, 1.0), 0.0)
    f = oran(pa, na) - oran(pb, nb)
    return float(np.percentile(f, 5)), float(np.percentile(f, 95))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", required=True)
    ap.add_argument("--lig", default="D1")
    ap.add_argument("--baslangic", default="2026-09-06",
                    help="izleme katmanının ilk daily günü (kayıt anı süzgeci)")
    a = ap.parse_args()
    rng = np.random.default_rng(SEED)
    with _conn(a.db) as conn:
        izl = satirlar(conn, (a.lig,), a.baslangic)
        akis = [r for r in satirlar(conn, tuple(value.ACTIVE_LEAGUES), a.baslangic)
                if r["tradeable"]]

    sonuc = [r for r in izl if r["_pnl"] is not None]
    gunler = {r["_gun"] for r in sonuc}
    print("=" * 78)
    print(f"İZLEME LİGİ GÖLGE OKUMASI — {a.lig} (kayıt ≥ {a.baslangic}; ön-kayıt "
          "raporlar/d1_golge_okuma_onkayit_2026-09-05.md)")
    print("=" * 78)
    print(f"Aday {len(izl)} | sonuçlanmış {len(sonuc)} | maç günü {len(gunler)} | "
          f"tetik {TETIK_AYAK}/{TETIK_GUN} → "
          f"{'DOLU' if len(sonuc) >= TETIK_AYAK and len(gunler) >= TETIK_GUN else 'DOLMADI'}")

    print(f"\nM1 — 'akışta olsaydı geçerdi' alt kümesi ({a.lig})")
    m1_1x2 = blok("1X2 ≤ tavan + EV ≤ tavan", [r for r in izl if gecerdi(r) == "1x2"])
    blok("totals ≤ tavan + EV ≤ tavan (listeli sayılırsa)",
         [r for r in izl if gecerdi(r) == "totals"])
    blok("kapı dışı kalanlar (EV/fiyat)", [r for r in izl if gecerdi(r) is None])

    print(f"\nM2 — tüm {a.lig} adayları, fiyat bandı")
    for ad, lo_, hi_ in (("≤2,00", 0, 2.0), ("2,00-3,00", 2.0, 3.0),
                         ("3,00-5,00", 3.0, 5.0), (">5,00", 5.0, 1e9)):
        blok(f"fiyat {ad}", [r for r in izl if lo_ < r["price"] <= hi_])

    print(f"\nM3 — sanal CLV ({a.lig}; clv_report tanımı, pencere ≤{CLOSING_WINDOW_HOURS:g} sa)")
    c_izl = clv_blok(f"{a.lig} 1X2 alt kümesi", [r for r in izl if gecerdi(r) == "1x2"], rng)
    clv_blok(f"{a.lig} tüm adaylar", izl, rng)

    print("\nM4 — eşzamanlı kontrol: akış liglerinin kapıdan GEÇEN satırları")
    blok("akış, tradeable=1 (tüm marketler)", akis)
    m4_1x2 = blok("akış, tradeable=1, 1X2", [r for r in akis if r["market"] == "1x2"])
    c_akis = clv_blok("akış tradeable=1, 1X2", [r for r in akis if r["market"] == "1x2"], rng)
    fr = fark_araligi(m1_1x2, m4_1x2, rng, "_pnl")
    if fr:
        print(f"  ROI farkı ({a.lig} 1X2 − akış 1X2), %90 aralık: "
              f"[%{100 * fr[0]:+.1f}, %{100 * fr[1]:+.1f}]")

    print("\nOKUMA KURALI (ön-kayıt §4)")
    n1, g1 = m1_1x2.get("n", 0), m1_1x2.get("gun", 0)
    if n1 < KARAR_AYAK or g1 < KARAR_GUN:
        print(f"  VERİ-YETERSİZ: 1X2 alt kümesi {n1}/{KARAR_AYAK} ayak, {g1}/{KARAR_GUN} gün "
              "— ara bakış; karar-değerli okuma için beklenir")
        return 0
    parite_roi = fr is not None and (fr[0] <= 0 <= fr[1] or fr[0] > 0)
    clv_ok = (c_izl.get("kapsam", 0) >= 0.8 and c_akis.get("n", 0) > 0
              and c_izl.get("ort", -1) >= c_akis.get("ort", 0) - 0.01)
    print(f"  parite ROI: {'SAĞLANDI' if parite_roi else 'SAĞLANMADI'} | "
          f"sanal CLV (kapsam ≥%80 ve akıştan ≤1 puan geride değil): "
          f"{'SAĞLANDI' if clv_ok else 'SAĞLANMADI'}")
    print("  → " + ("ADAY (kâğıt 1X2 akışı için Hakan kararına sunulur)"
                    if parite_roi and clv_ok else "ADAY DEĞİL (izleme sürer)"))
    print("\nKanıt defteri, kapı sabitleri ve DB DOKUNULMADI (salt-okur).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
