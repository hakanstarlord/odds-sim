import numpy as np
import pandas as pd
import pytest

from odds_sim import settle
from odds_sim.halves import DEFAULT_RHO, half_share, predict_halves
from odds_sim.model import DixonColes


@pytest.fixture(scope="module")
def model():
    rng = np.random.default_rng(3)
    teams = [f"T{i}" for i in range(6)]
    rows = []
    dates = pd.date_range("2024-08-01", periods=6, freq="90D")
    for rnd in range(6):
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if i == j:
                    continue
                rows.append({"home_team": h, "away_team": a,
                             "fthg": rng.poisson(1.6), "ftag": rng.poisson(1.1),
                             "match_date": dates[rnd]})
    return DixonColes(xi=0.0).fit(pd.DataFrame(rows))


def test_half_share():
    df = pd.DataFrame({"fthg": [2] * 300, "ftag": [1] * 300,
                       "hthg": [1] * 300, "htag": [0] * 300})
    assert abs(half_share(df) - 1 / 3) < 1e-9  # 3 golun 1'i ilk yarida


def test_half_share_insufficient_data():
    df = pd.DataFrame({"fthg": [2], "ftag": [1], "hthg": [1], "htag": [0]})
    assert half_share(df) == DEFAULT_RHO


def test_predict_halves_consistency(model):
    p = predict_halves(model, "T0", "T1", rho=0.45)
    assert abs(sum(p["ht"].values()) - 1) < 1e-6
    assert abs(sum(p["iyms"].values()) - 1) < 1e-6
    # IY/MS marjinali ilk yari dagilimini vermeli
    for iy, key in (("1", "H"), ("X", "D"), ("2", "A")):
        marginal = sum(v for k, v in p["iyms"].items() if k.startswith(iy + "/"))
        assert abs(marginal - p["ht"][key]) < 0.01
    # ilk yarida beraberlik, mac sonundakinden daha olasi olmali
    assert p["ht"]["D"] > 0.25


def test_unknown_team_flagged(model):
    p = predict_halves(model, "T0", "Hayalet", rho=0.45)
    assert p["unknown"] == ["Hayalet"]


def test_leg_won_ht_markets():
    assert settle._leg_won("ht_1x2", "H", 2, 1, "H", htr="H") is True
    assert settle._leg_won("ht_1x2", "D", 2, 1, "H", htr="H") is False
    assert settle._leg_won("ht_1x2", "H", 2, 1, "H", htr=None) is None  # IY verisi yok
    assert settle._leg_won("ht_ft", "X/1", 2, 1, "H", htr="D") is True
    assert settle._leg_won("ht_ft", "1/1", 2, 1, "H", htr="D") is False
    assert settle._leg_won("ht_ft", "2/X", 1, 1, "D", htr="A") is True
