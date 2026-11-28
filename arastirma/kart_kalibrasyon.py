# -*- coding: utf-8 -*-
"""Kart modeli kalibrasyon olcumu (2026-08-28, korner emsali).

SALT OKUR arastirma kosumu: verilen (kopya) defterde lig basina kart
backtesti kosar, log-loss'u ex-post frekans bazina karsi raporlar.
Kanonik defterlere YAZMAZ; cikti stdout'tur. Tohum yok — model fiti
deterministik (L-BFGS-B), veri siralamasi DB'den sabit gelir.

Kosum (sunucuda, VACUUM kopyasi uzerinde):
  python kart_kalibrasyon.py --db /tmp/kart_snapshot.db --ligler T1 E0 SP1 I1 F1 B1
"""
import argparse
import sqlite3
import sys
from pathlib import Path

# betik /tmp altina kopyalanip kosulabilir: odds_sim paketi betigin
# YANINDA aranir (sys.path betigin dizinini koyar, cwd'yi degil —
# odds-zincir-dogrula dersi)
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odds_sim import cards  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--ligler", nargs="+",
                    default=["T1", "E0", "SP1", "I1", "F1", "B1"])
    ap.add_argument("--xi", type=float, default=0.001)
    # 2026-09-06: piyasa kart PUANI sayar (sari 1 / kirmizi 2); uretim
    # hedefi ADET. Ikisi de ayni hatla olculebilsin (cards.KART_HEDEFLERI).
    ap.add_argument("--hedef", choices=sorted(cards.KART_HEDEFLERI),
                    default="adet")
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    print(f"HEDEF: {args.hedef} | xi={args.xi} | db={args.db}")
    for lig in args.ligler:
        df = cards.load_card_data(conn, lig, hedef=args.hedef)
        print(f"\n=== {lig}: kartli mac {len(df)}"
              + (f" | sezonlar {sorted(df['season'].dropna().unique())}"
                 if len(df) else ""))
        if len(df) < cards.MIN_MATCHES:
            print(f"  atlandi: {len(df)} < MIN_MATCHES={cards.MIN_MATCHES}")
            continue
        if df["season"].dropna().nunique() < 3:
            print("  atlandi: 3 sezondan az")
            continue
        sonuc = cards.run_backtest(df, xi=args.xi)
        m = cards.evaluate(sonuc)
        print(f"  test maci {m['n']} | ort toplam kart {m['mean_total']:.2f} "
              f"| beklenti MAE {m['mae']:.2f}")
        for line, s in m["lines"].items():
            hukum = ("katki VAR" if s["log_loss"] < s["baseline_log_loss"]
                     else "baz gecilemedi")
            print(f"  {line} ust: log-loss {s['log_loss']:.4f} | ex-post baz "
                  f"{s['baseline_log_loss']:.4f} (ust orani "
                  f"{s['over_rate']:.0%}) — {hukum}")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
