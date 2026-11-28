import numpy as np
import pandas as pd
import pytest

from odds_sim import db, settle
from odds_sim.corners import CornerModel
from odds_sim.value import _line_of


@pytest.fixture(scope="module")
def fitted():
    """Bilinen korner guclerinde sentetik veri uret, modeli egit."""
    rng = np.random.default_rng(11)
    teams = [f"T{i}" for i in range(8)]
    attack = rng.normal(0, 0.25, 8)
    rows = []
    dates = pd.date_range("2024-08-01", periods=8, freq="90D")
    for rnd in range(8):
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if i == j:
                    continue
                lh = np.exp(1.65 + 0.15 + attack[i])   # ort ~6 ev korneri
                la = np.exp(1.65 + attack[j])
                rows.append({"home_team": h, "away_team": a,
                             "hc": rng.poisson(lh), "ac": rng.poisson(la),
                             "match_date": dates[rnd]})
    return CornerModel(xi=0.0).fit(pd.DataFrame(rows)), attack


def test_probabilities_consistent(fitted):
    model, _ = fitted
    p = model.predict_total("T0", "T1")
    for line in ("8.5", "9.5", "10.5"):
        assert abs(p[f"over{line}"] + p[f"under{line}"] - 1) < 1e-9
    assert p["over8.5"] >= p["over9.5"] >= p["over10.5"]  # cizgi buyudukce dusmeli
    assert p["lambda_total"] > 0


def test_attack_ordering_recovered(fitted):
    model, attack = fitted
    best, worst = int(np.argmax(attack)), int(np.argmin(attack))
    assert model.attack[model.teams[f"T{best}"]] > model.attack[model.teams[f"T{worst}"]]


def test_unknown_team_gets_league_average(fitted):
    model, _ = fitted
    p = model.predict_total("T0", "Hayalet")
    assert p["unknown"] == ["Hayalet"]


def test_leg_won_corners():
    assert settle._leg_won("corners", "over9.5", 1, 0, "H", hc=7, ac=4) is True
    assert settle._leg_won("corners", "under9.5", 1, 0, "H", hc=7, ac=4) is False
    assert settle._leg_won("corners", "over10.5", 1, 0, "H", hc=6, ac=4) is False
    # korner verisi henuz yoksa ayak beklemede kalmali
    assert settle._leg_won("corners", "over9.5", 1, 0, "H", hc=None, ac=None) is None


def test_line_grouping():
    assert _line_of("over9.5") == "9.5"
    assert _line_of("under10.5") == "10.5"
    assert _line_of("H") == ""
    assert _line_of("yes") == ""


def test_sync_match_stats(conn):
    # gecmis veri ikizi (kornerli, gg-aa-yyyy tarih) + odds-api sonuclanmis satiri
    db.upsert_match(conn, league="E0", match_date="2026-08-22",
                    home_team="Man United", away_team="Chelsea",
                    fthg=2, ftag=1, ftr="H", hc=7, ac=3,
                    status="finished", source="football-data.co.uk")
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-22T14:00:00Z",
                          home_team="Manchester United", away_team="Chelsea",
                          fthg=2, ftag=1, ftr="H",
                          status="settled", source="the-odds-api")
    n = settle.sync_match_stats(conn)
    assert n == 1
    hc, ac = conn.execute("SELECT hc, ac FROM matches WHERE id=?", (mid,)).fetchone()
    assert (hc, ac) == (7, 3)
