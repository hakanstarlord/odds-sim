"""H2 fikstur baglami modulu testleri (arastirma modulu, canli akis disi)."""

import sqlite3

import pandas as pd
import pytest

from odds_sim import fixture_model as fm


@pytest.fixture()
def ctx(tmp_path):
    """Kucuk yapay fikstur veritabani."""
    p = tmp_path / "fx.db"
    conn = sqlite3.connect(p)
    conn.execute("""CREATE TABLE team_fixtures (
        our_team TEXT, league TEXT, season INTEGER, fixture_id INTEGER,
        match_date TEXT, comp_id INTEGER, comp_name TEXT, comp_type TEXT,
        opp_name TEXT, status TEXT)""")
    satirlar = [
        # A takimi: 1 Mart lig, 4 Mart Avrupa, 8 Mart lig -> 8 Mart'ta rest=4
        ("A", "E0", 2025, 1, "2026-03-01", 39, "Premier League", None, "X", "FT"),
        ("A", "E0", 2025, 2, "2026-03-04", 2, "UEFA Champions League", None, "Y", "FT"),
        ("A", "E0", 2025, 3, "2026-03-08", 39, "Premier League", None, "Z", "FT"),
        # B takimi: yalniz lig; 1 Mart ve 8 Mart -> rest=7
        ("B", "E0", 2025, 4, "2026-03-01", 39, "Premier League", None, "X", "FT"),
        ("B", "E0", 2025, 5, "2026-03-08", 39, "Premier League", None, "Z", "FT"),
        # C takimi: arada HAZIRLIK maci var, sayilmamali -> rest=7
        ("C", "E0", 2025, 6, "2026-03-01", 39, "Premier League", None, "X", "FT"),
        ("C", "E0", 2025, 7, "2026-03-05", 667, "Friendlies Clubs", None, "Y", "FT"),
        ("C", "E0", 2025, 8, "2026-03-08", 39, "Premier League", None, "Z", "FT"),
    ]
    conn.executemany("INSERT INTO team_fixtures VALUES (?,?,?,?,?,?,?,?,?,?)",
                     satirlar)
    conn.commit()
    conn.close()
    return fm.FixtureContext(p)


def test_rest_gun_cinsinden(ctx):
    """REGRESYON: rest GUN dondurmeli. Pandas [D] dizisini kolona yazarken
    [ns]'e cevirdiginde bu deger nanosaniye cikiyordu ve x_rest sessizce
    sabitleniyordu (2026-07-28)."""
    r = ctx.rest("B", "2026-03-08")
    assert r == 7.0, f"gun bekleniyordu, {r} geldi"
    assert ctx.rest("A", "2026-03-08") == 4.0   # Avrupa maci araya girdi
    assert ctx.rest("A", "2026-03-04") == 3.0


def test_hazirlik_maci_dislanir(ctx):
    """C takiminin 5 Mart hazirlik maci dinlenmeyi kesmemeli."""
    assert ctx.rest("C", "2026-03-08") == 7.0
    assert ctx.n_ham == 8 and ctx.n_resmi == 7


def test_ilk_mac_ve_bilinmeyen_takim(ctx):
    assert ctx.rest("B", "2026-03-01") is None      # oncesi yok
    assert ctx.rest("YOK", "2026-03-08") is None
    assert ctx.known("A") and not ctx.known("YOK")


def test_congestion_penceresi(ctx):
    # 8 Mart'ta A'nin son 14 gundeki resmi maci: 1 ve 4 Mart -> 2
    assert ctx.congestion("A", "2026-03-08") == 2.0
    assert ctx.congestion("B", "2026-03-08") == 1.0


def test_x_rest_donusumu():
    assert fm.x_rest(7) == pytest.approx(0.0)
    assert fm.x_rest(None) == 0.0
    assert fm.x_rest(float("nan")) == 0.0
    assert fm.x_rest(1) == fm.x_rest(2)      # alt kirpma
    assert fm.x_rest(30) == fm.x_rest(14)    # ust kirpma
    assert fm.x_rest(3) < 0 < fm.x_rest(12)


def test_features_spec_sirasi(ctx):
    f = ctx.features("A", "2026-03-08", fm.SPECS["S3"])
    assert len(f) == 3
    assert f[0] == pytest.approx(fm.x_rest(4))
    assert f[1] == 0.0          # 2026-03-08 Pazar -> midweek degil
    assert f[2] == pytest.approx(2.0 - fm.CONGESTION_REF)


def test_midweek_bayragi(ctx):
    # 2026-03-04 Carsamba -> 1 ; 2026-03-08 Pazar -> 0
    assert pd.Timestamp("2026-03-04").dayofweek == 2
    assert ctx.features("A", "2026-03-04", ("midweek",))[0] == 1.0
    assert ctx.features("A", "2026-03-08", ("midweek",))[0] == 0.0


def test_plasebo_dagilimi_korur(ctx):
    u = pd.DataFrame({
        "team": ["A", "B", "C"] * 4,
        "date": pd.to_datetime(
            ["2026-03-08", "2026-03-08", "2026-03-08"] * 4),
    }).drop_duplicates().reset_index(drop=True)
    pl = fm.PlaceboContext(ctx, u)
    gercek = sorted(x for x in (ctx.rest(t, d) for t, d in zip(u["team"], u["date"]))
                    if x is not None)
    karisik = sorted(x for x in (pl.rest(t, d) for t, d in zip(u["team"], u["date"]))
                     if x is not None)
    assert gercek == karisik, "plasebo dagilimi degistirmemeli"


def test_spec_listesi_dondurulmus():
    """Protokol §4: tam 3 spesifikasyon; sonradan eklenemez."""
    assert list(fm.SPECS) == ["S1", "S2", "S3"]
    assert fm.SPECS["S1"] == ("rest",)
    assert fm.SPECS["S3"] == ("rest", "midweek", "congestion")
