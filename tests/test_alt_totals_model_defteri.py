"""Alt-totals MODEL defteri (2026-09-03; alt totals sinav protokolunun
on-sarti P1 — raporlar/alt_totals_sinav_protokolu_2026-09-03.md).

Kilitlenen sertler (LOO/pin defterlerinin kardesi):
- satir YALNIZ merdiveni cekilmis (odds.market='alt_totals') yaklasan mac
  icin dogar; merdivensiz mac deftere girmez,
- marjinal skor matrisinden turer: toplami 1, P(toplam>2.5) predictions'a
  yazilan over2.5 ile BIREBIR (yeniden kurulum dogrulamasi),
- karar akisina SIFIR etki: predictions tablosu ve predict_league donusu
  parametre verilse de verilmese de AYNI,
- predictions'a 'alt_totals' YAZILMAZ (yapisal kapalilik korunur),
- yazici _defter_yaz'dan gecer (recorded_at damgasi, sema-guvenli append).
"""

import numpy as np
import pandas as pd

from odds_sim import db, predict, value
from odds_sim.odds_api import ALT_TOTALS_DB_MARKET


def _lig_kur(conn, league, seed=7):
    """test_predict_harman._lig_kur'un kucuk kopyasi: 12 takim, 3 sezon,
    iki yaklasan mac (biri merdivenli, biri merdivensiz)."""
    rng = np.random.default_rng(seed)
    teams = [f"{league}T{i:02d}" for i in range(12)]
    guc = dict(zip(teams, np.linspace(1.5, 0.7, len(teams))))
    for season, yil in (("2223", 2022), ("2324", 2023), ("2425", 2024)):
        day = pd.Timestamp(f"{yil}-08-01")
        ciftler = [(h, a) for i, h in enumerate(teams) for a in teams[i + 1:]]
        for h, a in ciftler + [(a, h) for h, a in ciftler]:
            lh, la = 1.3 * guc[h] / guc[a], 0.9 * guc[a] / guc[h]
            hg, ag = int(rng.poisson(lh)), int(rng.poisson(la))
            db.upsert_match(
                conn, league=league, season=season,
                match_date=day.strftime("%Y-%m-%d"), home_team=h,
                away_team=a, fthg=hg, ftag=ag,
                ftr="H" if hg > ag else ("A" if ag > hg else "D"),
                status="finished", source="test")
            day += pd.Timedelta(hours=10)
    gelecek = (pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=3))
    m1 = db.upsert_match(conn, league=league,
                         match_date=gelecek.strftime("%Y-%m-%dT18:00:00Z"),
                         home_team=teams[0], away_team=teams[1],
                         status="scheduled", source="test")
    m2 = db.upsert_match(conn, league=league,
                         match_date=gelecek.strftime("%Y-%m-%dT20:00:00Z"),
                         home_team=teams[2], away_team=teams[3],
                         status="scheduled", source="test")
    # yalniz m1'in merdiveni var (iki anlik goruntu — son damga eslesmeli)
    for fa in ("2026-09-02T06:00:00Z", "2026-09-03T06:00:00Z"):
        for b in ("b1", "b2", "b3"):
            for o, p in (("over2.5", 1.9), ("under2.5", 1.9),
                         ("over3.5", 2.9), ("under3.5", 1.4)):
                db.insert_odds(conn, m1, b, ALT_TOTALS_DB_MARKET, o, p, fa)
    conn.commit()
    return m1, m2


def test_satir_yalniz_MERDIVENLI_mac_icin_ve_marjinal_tutarli(conn):
    m1, m2 = _lig_kur(conn, "AT")
    topla: list[dict] = []
    sonuc = predict.predict_league(conn, "AT", alt_totals_topla=topla)
    assert len(sonuc) == 2
    assert [s["match_id"] for s in topla] == [m1]
    s = topla[0]
    assert s["merdiven_fetched_at"] == "2026-09-03T06:00:00Z"  # SON damga
    kutular = [s[f"p_total_{k}"] for k in range(predict.ALT_TOTALS_MODEL_TAVAN)]
    kutular.append(s[f"p_total_{predict.ALT_TOTALS_MODEL_TAVAN}p"])
    assert abs(sum(kutular) - 1.0) < 1e-9
    assert all(k >= 0 for k in kutular)
    # yeniden kurulum: marjinalden P(toplam>2.5) == predictions over2.5
    p_over25 = 1.0 - sum(kutular[:3])
    yazilan = conn.execute(
        """SELECT prob FROM predictions WHERE match_id=? AND market='totals'
           AND outcome='over2.5'""", (m1,)).fetchone()[0]
    assert abs(p_over25 - yazilan) < 1e-9
    assert abs(s["p_over25"] - yazilan) < 1e-9
    assert s["model"] == predict.label_for(predict.get_xi("AT"))


def test_karar_akisina_SIFIR_etki(conn):
    """Parametre verilse de verilmese de predictions ve donus AYNI; ve
    'alt_totals' predictions'a yazilmaz (yapisal kapalilik)."""
    _lig_kur(conn, "AU")
    once = predict.predict_league(conn, "AU")
    tablo_once = conn.execute(
        "SELECT match_id, market, outcome, prob FROM predictions "
        "ORDER BY 1, 2, 3").fetchall()
    conn.execute("DELETE FROM predictions")
    conn.commit()
    topla: list[dict] = []
    sonra = predict.predict_league(conn, "AU", alt_totals_topla=topla)
    tablo_sonra = conn.execute(
        "SELECT match_id, market, outcome, prob FROM predictions "
        "ORDER BY 1, 2, 3").fetchall()
    assert len(topla) == 1
    assert [(r["match_id"], r["pH"], r["over25"]) for r in once] == \
        [(r["match_id"], r["pH"], r["over25"]) for r in sonra]
    assert [(m, mk, o, round(p, 12)) for m, mk, o, p in tablo_once] == \
        [(m, mk, o, round(p, 12)) for m, mk, o, p in tablo_sonra]
    assert conn.execute(
        "SELECT COUNT(*) FROM predictions WHERE market='alt_totals'"
    ).fetchone()[0] == 0


def test_yazici_defter_yaz_uzerinden(tmp_path):
    yol = tmp_path / value.ALT_TOTALS_MODEL_DOSYA
    satir = {"match_id": 1, "league": "E0", "kickoff": "k", "home": "a",
             "away": "b", "model": "m", "merdiven_fetched_at": "f", "w": 0.5,
             "lambda_home": 1.2, "lambda_away": 1.0, "p_over25": 0.5}
    for k in range(predict.ALT_TOTALS_MODEL_TAVAN):
        satir[f"p_total_{k}"] = 0.09
    satir[f"p_total_{predict.ALT_TOTALS_MODEL_TAVAN}p"] = 0.1
    assert value.alt_totals_model_yaz([], yol) == 0
    assert value.alt_totals_model_yaz([satir], yol) == 1
    assert value.alt_totals_model_yaz([satir], yol) == 1
    df = pd.read_csv(yol)
    assert len(df) == 2 and df.columns[0] == "recorded_at"
    assert "p_total_10p" in df.columns
