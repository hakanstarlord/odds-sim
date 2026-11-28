from odds_sim import db
from odds_sim.backtest import load_league


def _add(conn, league, date, h, a, status="finished", season=None):
    db.upsert_match(conn, league=league, match_date=date, home_team=h, away_team=a,
                    fthg=1, ftag=0, ftr="H", status=status, season=season, source="test")


def test_feeder_league_included(conn):
    _add(conn, "T1", "2024-09-01", "Galatasaray", "Rizespor", season="2425")
    _add(conn, "T1B", "2024-09-01", "Bodrum FK", "Sakaryaspor", season="2425")
    df = load_league(conn, "T1")
    assert set(df["league"]) == {"T1", "T1B"}
    df_top = load_league(conn, "T1", include_feeder=False)
    assert set(df_top["league"]) == {"T1"}


def test_b1_feeder_karari_kalici(conn):
    # 2026-08-08 Hakan onayi: B1 feeder'siz TEK takip ligiydi (Beveren
    # sinifi terfiler varsayilana dusuyordu); B1B = Challenger Pro League
    # (api-football 145) eklendi. Bu test karari kilitler — girdi sessizce
    # silinirse Belcika terfileri yeniden korumasiz kalir.
    from odds_sim.api_football import LEAGUE_IDS
    from odds_sim.backtest import FEEDER_LEAGUE

    assert FEEDER_LEAGUE.get("B1") == "B1B"
    assert LEAGUE_IDS.get("B1B") == 145
    _add(conn, "B1", "2025-08-10", "Royal Antwerp", "Gent", season="2526")
    _add(conn, "B1B", "2025-08-10", "SK Beveren", "Deinze", season="2526")
    df = load_league(conn, "B1")
    assert set(df["league"]) == {"B1", "B1B"}


def test_settled_included_only_outside_football_data(conn):
    # T1/B1 2026-07-24'te FD kapsamina girdi: settled artik onlarda da
    # egitim disi (cift sayim riski); kapsam disi orn. N1'de settled tek
    # sonuc kaynagidir, egitime girer
    _add(conn, "N1", "2025-08-10T18:00:00Z", "Ajax", "PSV", status="settled")
    _add(conn, "T1", "2025-08-10T18:00:00Z", "Besiktas", "Konyaspor", status="settled")
    _add(conn, "E0", "2025-08-10T15:00:00Z", "Arsenal", "Chelsea", status="settled")
    _add(conn, "E0", "2025-08-11", "Fulham", "Everton", status="finished", season="2526")
    assert len(load_league(conn, "N1")) == 1     # kapsam disi: settled girer
    assert len(load_league(conn, "T1")) == 0     # FD kapsaminda: girmez
    assert len(load_league(conn, "E0")) == 1     # settled E0 girmez (cift sayim riski)


def test_missing_season_derived_from_date(conn):
    _add(conn, "N1", "2025-08-10T18:00:00Z", "Ajax", "PSV", status="settled")
    _add(conn, "N1", "2026-02-01T18:00:00Z", "PSV", "Ajax", status="settled")
    df = load_league(conn, "N1")
    assert set(df["season"]) == {"2526"}  # Agustos ve Subat ayni sezona dusmeli


def test_cift_evren_tek_sayim(conn):
    # Sezon icinde ayni mac iki satirdir: odds-api 'settled' (kuponlu) +
    # football-data 'finished' (gecmis veri). T1 artik FD kapsaminda —
    # egitim yalniz finished'i almali, ayni mac IKI KEZ sayilmamali
    # (2026-07-24 sezon hazirlik taramasi).
    from odds_sim import db
    from odds_sim.backtest import load_league

    db.upsert_match(conn, league="T1", match_date="2026-08-08T19:00:00Z",
                    home_team="Galatasaray", away_team="Kocaelispor",
                    fthg=3, ftag=0, ftr="H", source="the-odds-api",
                    status="settled", external_id="ev1")
    db.upsert_match(conn, league="T1", season="2627", match_date="2026-08-08",
                    home_team="Galatasaray", away_team="Kocaelispor",
                    fthg=3, ftag=0, ftr="H", source="football-data.co.uk",
                    status="finished")
    df = load_league(conn, "T1", include_feeder=False)
    assert len(df) == 1
    assert df.iloc[0]["season"] == "2627"
