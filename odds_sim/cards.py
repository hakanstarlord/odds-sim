"""Kart modeli: korner modelinin kart ikizi (2026-08-28, Hakan karari).

Hedef buyukluk TOPLAM KART ADEDIDIR: (hy + hr) ev, (ay + ar) deplasman —
FD kolonlari sari/kirmizi ADET tutar, booking-points (10/25) DEGIL.
Mekanizma CornerModel'in aynisidir (Dixon-Coles yapisinin alt/ust ikizi +
moment-eslemeli NB sacilim); yalniz cizgiler ve veri kolonlari farklidir.

BU MODEL BAHIS AKISINDA KULLANILMAZ ve bugun yapisal olarak GIREMEZ:
`value._canonical_outcomes` 'cards' dalini tasimaz (fail-closed None),
`value._tradeable` catch-all False doner, `settle._leg_won` karti tanimaz
ve kart orani hic cekilmiyor. Hedef YALNIZ panel bilgisidir (IY/MS emsali).
Fiyat/kanit zinciri 2026-08-28 sondasiyla OLCULDU ve kapali: The Odds API
kartta 2 buro (pinnacle + mybookieag; EPL, kickoff-4h) < MIN_BOOKMAKERS=3.
>>> SERH (2026-08-31/09-01): o sonda regions=eu ile kostu, yani "UST SINIR
olcumu" DEGILDI, eu tabaniydi. Ayni sondada korner de 1 buro cikmisti ve
bes bolgeyle 11 olculdu (btts 2->21, IY 1->10). KART ekseni bes bolgede
HIC OLCULMEDI — yani bu satir bugun KANITSIZDIR (yanlis degil, olculmemis)
ve kart kapisi "buro yok" degil "KANIT yok" gerekcesiyle kapalidir. Nesine tarafi AYNI GUN DUZELTILDI (ekran goruntusuyle):
kart PUANI marketi (MTID=301, sari 1 / kirmizi 2) VAR ama yalniz gunun
buyuk maclarinda ve mac gunu (~%0,6 kapsam, marj ~%21, MBS=1) — ustelik
olcusu PUAN, bu modelin tahmini ADET. Yani kart kuponu icin konsensus +
kanit + settle/puan-ekseni engelleri suruyor; kupon akisina giris ayri
karar ve kendi kapili kanitini ister
(raporlar/market_genisletme_sondasi_2026-08-28.md §7).
"""

from typing import Any

import pandas as pd

from .corners import CornerModel

# Olculen dagilim penceresi: aktif liglerde ortalama toplam kart ~4-5;
# The Odds API'nin ana cizgisi 3.5 (2026-08-28 Palace-City sondasi).
LINES = (3.5, 4.5, 5.5)
MIN_MATCHES = 300  # korner esiginin aynisi


class CardModel(CornerModel):
    """CornerModel'in kart cizgileriyle calisan hali; mekanizma AYNIDIR."""

    LINES = LINES

    def fit(self, df: pd.DataFrame, as_of=None,
            cols: tuple[str, str] = ("h_kart", "a_kart")) -> "CardModel":
        super().fit(df, as_of=as_of, cols=cols)
        return self


# Hedef buyukluk secenekleri (2026-09-06 kesfi): piyasanin kart marketi
# ADET degil PUAN sayar — Nesine MTID 301 "Kart Puani" resmi tanim sari 1 /
# kirmizi 2; The Odds API `alternate_totals_cards` burolarinin cizgileri de
# ayni bantta. Uretim ('adet') DEGISMEDI; 'puan' yalniz arastirma/kalibrasyon
# icindir (arastirma/kart_kalibrasyon.py --hedef puan). FD notes.txt serhi:
# Ingiliz liglerinde ikinci sariyla gelen kirmizinin ILK sarisi HY'ye
# yazilmaz (Avrupa liglerinde yazilir) — E0'da puan hedefi kirmizi basina
# 1 eksik olabilir; sonuclandirma kurali bunu ayrica tasimali.
KART_HEDEFLERI = {
    "adet": ("(hy + hr)", "(ay + ar)"),
    "puan": ("(hy + 2 * hr)", "(ay + 2 * ar)"),
}


def load_card_data(conn, league: str, hedef: str = "adet") -> pd.DataFrame:
    """Ligin kartli bitmis maclari (h_kart/a_kart; varsayilan sari + kirmizi
    ADET, `hedef='puan'` ile sari 1 / kirmizi 2 PUAN — bkz. KART_HEDEFLERI).

    Cift-evren tek sayim politikasi korner yukleyicisiyle AYNI (Y-02):
    FD kapsamli liglerde yalniz 'finished'. DORT kolon da dolu olmali —
    FD'nin _stat'i HUCRE bazinda calisir (hy dolup ar bos kalabilir) ve
    eksik bilesenli toplam sessizce dusuk kart sayardi. 0 GECERLI bir
    olcumdur (kartsiz mac) — suzgec IS NOT NULL'dur, truthiness degil.
    """
    from .backtest import FOOTBALL_DATA_COVERED

    if hedef not in KART_HEDEFLERI:
        raise ValueError(f"bilinmeyen kart hedefi: {hedef!r}")
    h_ifade, a_ifade = KART_HEDEFLERI[hedef]
    statuses = ("finished",) if league in FOOTBALL_DATA_COVERED \
        else ("finished", "settled")
    df = pd.read_sql_query(
        f"""SELECT season, match_date, home_team, away_team,
                   {h_ifade} AS h_kart, {a_ifade} AS a_kart
            FROM matches
            WHERE league = ? AND hy IS NOT NULL AND ay IS NOT NULL
                  AND hr IS NOT NULL AND ar IS NOT NULL
                  AND status IN ({','.join('?' * len(statuses))})
            ORDER BY match_date""",
        conn, params=(league, *statuses),
    )
    df["match_date"] = pd.to_datetime(df["match_date"].str[:10])
    return df


def run_backtest(df: pd.DataFrame, retrain_days: int = 28,
                 xi: float = 0.001) -> pd.DataFrame:
    """corners.run_backtest'in kart kolonlu/cizgili esi (arastirma araci)."""
    from datetime import timedelta

    seasons = sorted(df["season"].dropna().unique())
    if len(seasons) < 3:
        raise ValueError("Kart backtesti icin en az 3 sezon veri gerekli.")
    test_df = df[df["season"].isin(seasons[2:])]

    records = []
    chunk_start = test_df["match_date"].min()
    last = test_df["match_date"].max()
    while chunk_start <= last:
        chunk_end = chunk_start + timedelta(days=retrain_days)
        chunk = test_df[(test_df["match_date"] >= chunk_start)
                        & (test_df["match_date"] < chunk_end)]
        if len(chunk):
            train = df[df["match_date"] < chunk_start]
            model = CardModel(xi=xi).fit(train, as_of=chunk_start)
            for row in chunk.itertuples():
                p = model.predict_total(row.home_team, row.away_team)
                rec = {"match_date": row.match_date,
                       "total": row.h_kart + row.a_kart,
                       "lambda": p["lambda_total"]}
                for line in LINES:
                    rec[f"p_over{line}"] = p[f"over{line}"]
                records.append(rec)
        chunk_start = chunk_end
    return pd.DataFrame(records)


def evaluate(results: pd.DataFrame) -> dict:
    """corners.evaluate'in kart cizgili esi (log-loss vs ex-post baz)."""
    import numpy as np

    out: dict[str, Any] = {"n": len(results),
           "mae": float((results["lambda"] - results["total"]).abs().mean()),
           "mean_total": float(results["total"].mean()),
           "lines": {}}
    for line in LINES:
        p = results[f"p_over{line}"].to_numpy().clip(1e-12, 1 - 1e-12)
        y = (results["total"] > line).to_numpy().astype(float)
        base = y.mean()
        base_ll = -(base * np.log(max(base, 1e-12))
                    + (1 - base) * np.log(max(1 - base, 1e-12)))
        out["lines"][line] = {
            "log_loss": float(-(y * np.log(p)
                                + (1 - y) * np.log(1 - p)).mean()),
            "baseline_log_loss": float(base_ll),
            "over_rate": float(base),
        }
    return out
