"""Turkce bicimlendirme (DESIGN.md §3.4) — panel yuzeyinin tek kaynagi.

app.py test edilemedigi icin bicimler odds_sim/fmt.py'de tutulur; bu test
DESIGN.md tablosundaki ORNEKLERI birebir kilitler.
"""

import math

from odds_sim import fmt


def test_design_tablosu_ornekleri():
    # DESIGN.md §3.4 "Dogru ornek" kolonu
    assert fmt.tl(25000) == "25.000 ₺"
    assert fmt.tl(1248, signed_=True) == "+1.248 ₺"
    assert fmt.tl(-300, signed_=True) == "-300 ₺"
    assert fmt.odds(2.05) == "2,05"
    assert fmt.pct(0.189, signed_=True) == "+18,9%"
    assert fmt.pct(-0.14, signed_=True) == "-14,0%"
    assert fmt.pct(0.582) == "58,2%"
    assert fmt.score(0.982) == "0,982"
    assert fmt.num(126556) == "126.556"


def test_yasakli_bicimler_uretilmez():
    """`+%18,9`, `%+18,9`, `25,000 ₺` ve `2.05` bicimleri kullanilmaz."""
    p = fmt.pct(0.189, signed_=True)
    assert not p.startswith("%") and not p.startswith("+%")
    assert p.endswith("%")
    assert "," not in fmt.tl(25000).split("₺")[0].strip()[-3:]  # 25.000 (25,000 degil)
    assert "." not in fmt.odds(2.05)


def test_eksik_veri_sifirla_doldurulmaz():
    """DESIGN.md §9.4: eksik alan `—` ile gosterilir, 0 ile degil."""
    for f in (fmt.num, fmt.signed, fmt.odds, fmt.pct, fmt.tl, fmt.score):
        assert f(None) == fmt.DASH
        assert f(float("nan")) == fmt.DASH
    assert fmt.num(0) == "0"          # gercek sifir gosterilir
    assert fmt.tl(0) == "0 ₺"


def test_isaret_ve_ondalik():
    assert fmt.signed(1.25) == "+1,25"
    assert fmt.signed(-0.4) == "-0,40"
    assert fmt.num(2.71, 2) == "2,71"
    assert fmt.pct(0.5) == "50,0%"
    assert fmt.pct(0.5, 0) == "50%"
    # binlik ayraci ondalikla karismaz
    assert fmt.num(1234567.89, 2) == "1.234.567,89"


def test_nan_gecerli_sayi_ile_karismaz():
    assert fmt.pct(math.nan) == fmt.DASH
    assert fmt.pct(0.0) == "0,0%"


def test_bookmaker_label_bilinen_anahtar():
    # ham anahtar kullaniciya gosterilmez (DESIGN.md §13)
    assert fmt.bookmaker_label("betfair_ex_eu") == "Betfair Exchange"
    assert fmt.bookmaker_label("onexbet") == "1xBet"
    assert fmt.bookmaker_label("sport888") == "888sport"


def test_bookmaker_label_bilinmeyen_anahtar_bicimlenir():
    # yedek UYDURMAZ, yalnizca bicimlendirir
    assert fmt.bookmaker_label("yeni_site_uk") == "Yeni Site Uk"
    assert fmt.bookmaker_label(None) == fmt.DASH


def test_market_label_bilinen_ve_ham():
    assert fmt.market_label("1x2") == "Maç Sonucu"
    assert fmt.market_label("bilinmeyen") == "bilinmeyen"  # uydurulmaz


def test_outcome_label_market_sozlesmeleri():
    assert fmt.outcome_label("1x2", "H") == "1"
    assert fmt.outcome_label("ht_1x2", "D") == "İY X"
    # kelime sirasi markete gore FARKLI ve bilincli: totals 'Üst 2.5',
    # korner '9.5 Üst'
    assert fmt.outcome_label("totals", "over2.5") == "Üst 2.5"
    assert fmt.outcome_label("totals", "under2.5") == "Alt 2.5"
    assert fmt.outcome_label("corners", "over9.5") == "9.5 Üst"
    assert fmt.outcome_label("btts", "yes") == "KG Var"
    assert fmt.outcome_label("ht_ft", "1/X") == "1/X"  # oldugu gibi
    assert fmt.outcome_label("1x2", "garip") == "garip"


def test_pick_label_birlesik():
    assert fmt.pick_label("totals", "over2.5") == "Üst/Alt · Üst 2.5"


def test_LEAGUE_NAMES_akis_ve_feeder_liglerinin_TAMAMINI_kapsar():
    """Bilinmeyen kod OLDUGU GIBI doner — yani eksik ad SESSIZ bir hatadir.

    Canlida goruldu (2026-08-15): B1B 2026-08-08'de feeder olarak eklenmis
    ama adi yazilmamisti; Sonuclar sayfasi besleme ligleri acikken lig
    cipinde ve mac satirinda ham 'B1B' gosteriyordu — kardeslerinin hepsi
    okunur ad tasirken. Yeni bir lig/feeder eklenince bu test kirilir.

    LEAGUE_SHORT BILEREK kapsam disi: docstring'i 'bilinmeyen kod oldugu
    gibi doner'i dar yerlesim icin ACIK bir tercih olarak yaziyor (alt lig
    adlari uzundur ve kisa kolona sigmaz).
    """
    from odds_sim import backtest, value

    beklenen = set(value.ACTIVE_LEAGUES) | set(backtest.FEEDER_LEAGUE.values())
    eksik = sorted(beklenen - set(fmt.LEAGUE_NAMES))
    assert not eksik, f"fmt.LEAGUE_NAMES'te ad yok: {eksik}"
