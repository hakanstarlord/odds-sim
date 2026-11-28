"""Korner/IY egitim yukleyicileri: cift-evren tek sayim (kod inceleme Y-02).

sync_match_stats korner/IY istatistigini odds-api 'settled' ikizine kopyalar;
FD kapsamli liglerde egitim yalniz 'finished' kaynagi almali — yoksa ayni
gercek mac iki gozlem olup lig ortalamalarini ve saclim parametresini bozar
(1X2'deki load_league politikasinin ikizi, 2026-07-24).
"""

from odds_sim import db
from odds_sim.corners import load_corner_data
from odds_sim.halves import load_ht_data


def _twin(conn, league):
    # ayni gercek mac iki satir: OA 'settled' (istatistik kopyalanmis) +
    # FD 'finished' (asil kaynak) — tarih formati farkli, UNIQUE ayirir
    db.upsert_match(conn, league=league, match_date="2026-08-08T19:00:00Z",
                    home_team="Ev", away_team="Dep", fthg=2, ftag=1, ftr="H",
                    hc=6, ac=4, hthg=1, htag=0, htr="H",
                    source="the-odds-api", status="settled", external_id="ev1")
    db.upsert_match(conn, league=league, season="2627", match_date="2026-08-08",
                    home_team="Ev", away_team="Dep", fthg=2, ftag=1, ftr="H",
                    hc=6, ac=4, hthg=1, htag=0, htr="H",
                    source="football-data.co.uk", status="finished")


def test_korner_cift_evren_tek_sayim(conn):
    _twin(conn, "E0")
    df = load_corner_data(conn, "E0")
    assert len(df) == 1


def test_iy_cift_evren_tek_sayim(conn):
    _twin(conn, "T1")
    df = load_ht_data(conn, "T1")
    assert len(df) == 1


def test_kapsam_disi_ligde_settled_egitime_girer(conn):
    # FD kapsami disinda (orn. N1) settled tek sonuc kaynagi olabilir —
    # dislanmaz (load_league ile ayni istisna)
    db.upsert_match(conn, league="N1", match_date="2026-08-08T19:00:00Z",
                    home_team="Ajax", away_team="PSV", fthg=1, ftag=1, ftr="D",
                    hc=5, ac=5, hthg=0, htag=0, htr="D",
                    source="the-odds-api", status="settled", external_id="ev2")
    assert len(load_corner_data(conn, "N1")) == 1
    assert len(load_ht_data(conn, "N1")) == 1
