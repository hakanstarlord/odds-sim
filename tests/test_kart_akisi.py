"""Kart akisi (2026-09-06, Hakan "onerilenleri uygula"): korner paketinin
IKIZI — kesif hedefleme, yarim-cizgi suzgeci, kapanis hedefleri, gun ici
tur, deger kapisi (fiyat tavani + lig kapisi), sonuclandirma (puan + Ingiliz
ikinci-sari bandi), kupon FD kapisi, esik sayaclari, etiketler, daily/closing
kablolamasi ve gosterim-disi ligler. Korner testlerinin yardimcilari
(tests.test_korner_akisi) yeniden kullanilir: iki market AYNI disiplinde.
"""

import inspect
from datetime import datetime, timedelta, timezone

import pytest

from odds_sim import db, esikler, fmt, kart_model, odds_api, settle, value
from odds_sim.football_data_uk import latest_season_code
from tests.test_korner_akisi import NOW, _Resp, _fd_arsiv, _iso, _mac

_SPORT = {v: k for k, v in odds_api.SPORT_KEYS.items()}


# ---- sabit kilitleri --------------------------------------------------------

def test_kart_sabitleri_aile_devri_ve_lig_kumesi():
    assert value.MAX_PRICE_CARDS == value.MAX_PRICE_TOTALS  # ihtiyat, aile devri
    assert value.KART_VALUE_LEAGUES == {"SP1", "F1"}
    # yalniz M ureticisinin sinavi gectigi VE uretimde var olan ligler
    assert value.KART_VALUE_LEAGUES <= set(kart_model.KART_M_LEAGUES)
    assert value.KART_VALUE_LEAGUES <= set(value.ACTIVE_LEAGUES)
    assert odds_api.KART_API_MARKET == "alternate_totals_cards"
    assert odds_api.KART_DB_MARKET == "cards"
    assert value.KART_PIN_DOSYA == "kart_pin_olcum.csv"


# ---- sonuc cevirici: yarim cizgi ---------------------------------------------

def test_card_outcome_yalniz_yarim_cizgi():
    assert odds_api._card_outcome({"name": "Over", "point": 4.5}, None) == "over4.5"
    assert odds_api._card_outcome({"name": " Under ", "point": 3.5}, None) == "under3.5"
    # tam cizgi PUSH tasir -> fail-closed
    assert odds_api._card_outcome({"name": "Over", "point": 4.0}, None) is None
    assert odds_api._card_outcome({"name": "Over", "point": 5}, None) is None
    assert odds_api._card_outcome({"name": "Over"}, None) is None
    assert odds_api._card_outcome({"name": "Over", "point": "x"}, None) is None


# ---- kesif hedefleme ---------------------------------------------------------

def test_card_targets_pencere_tazelik_ve_market_yalitimi(conn, capsys):
    _fd_arsiv(conn, "SP1")
    _mac(conn, "SP1", 6, ext="k-yakin")
    _mac(conn, "SP1", 60, ext="k-uzak")
    taze = _mac(conn, "SP1", 8, ext="k-taze")
    korner_taze = _mac(conn, "SP1", 9, ext="k-korner")
    db.insert_odds(conn, taze, "b1", "cards", "over4.5", 1.9, _iso(NOW - timedelta(hours=2)))
    # KORNER cekimi taze olan mac KART hedefi olmaya devam eder (market yalitimi)
    db.insert_odds(conn, korner_taze, "b1", "corners", "over9.5", 1.9,
                   _iso(NOW - timedelta(hours=2)))
    conn.commit()
    hedef = odds_api.card_targets(conn, {"SP1"}, within_hours=36, now=NOW)
    assert (_SPORT["SP1"], "k-yakin") in hedef
    assert (_SPORT["SP1"], "k-korner") in hedef
    assert (_SPORT["SP1"], "k-taze") not in hedef   # 20 saatlik tazelik
    assert (_SPORT["SP1"], "k-uzak") not in hedef   # pencere disi
    assert "kart FIYATI" not in capsys.readouterr().out  # arsiv taze: rapor yok


def test_card_targets_FD_akmiyorsa_yine_ceker_ve_kart_diye_raporlar(conn, capsys):
    _mac(conn, "F1", 6, ext="f-1")
    conn.commit()
    hedef = odds_api.card_targets(conn, {"F1"}, within_hours=36, now=NOW)
    assert (_SPORT["F1"], "f-1") in hedef
    out = capsys.readouterr().out
    assert "kart FIYATI yine de cekilir" in out and "F1" in out


# ---- cekim ----------------------------------------------------------------

def _kart_olayi(ev_id, kickoff, tam_cizgi=False):
    outcomes = [{"name": "Over", "point": 4.5, "price": 2.10},
                {"name": "Under", "point": 4.5, "price": 1.72}]
    if tam_cizgi:
        outcomes += [{"name": "Over", "point": 4.0, "price": 1.80},
                     {"name": "Under", "point": 4.0, "price": 2.00}]
    return {"id": ev_id, "commence_time": _iso(kickoff),
            "home_team": f"Ev-{ev_id}", "away_team": f"Dep-{ev_id}",
            "bookmakers": [{"key": "pinnacle", "markets": [{
                "key": "alternate_totals_cards", "outcomes": outcomes}]}]}


def test_fetch_card_events_yazar_tam_cizgiyi_duser_kota_kaydeder(conn, monkeypatch, capsys):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    istekler = []

    def sahte_get(url, **kw):
        istekler.append((url, kw.get("params", {})))
        ev_id = url.split("/events/")[1].split("/")[0]
        return _Resp(_kart_olayi(ev_id, NOW + timedelta(hours=6), tam_cizgi=True))

    monkeypatch.setattr(odds_api.http_client, "get", sahte_get)
    n = odds_api.fetch_card_events(conn, [(_SPORT["SP1"], "ev-k1")])
    assert len(istekler) == 1
    assert istekler[0][1].get("markets") == "alternate_totals_cards"
    assert istekler[0][1].get("regions") == odds_api.CORNER_REGIONS
    assert n == 2, "tam cizgi (4.0) satirlari DUSMELI, yalniz 4.5 yazilir"
    rows = conn.execute("SELECT market, outcome, price FROM odds ORDER BY outcome").fetchall()
    assert rows == [("cards", "over4.5", 2.10), ("cards", "under4.5", 1.72)]
    assert db.get_meta(conn, "odds_api_remaining") == "398"
    out = capsys.readouterr().out
    assert "Kart: 1/1 mac icin 2 oran" in out


def test_fetch_card_events_uc_basamak_sinir_disi_fiyat_OLAYI_DUSURMEZ(conn, monkeypatch, capsys):
    """CANLIDA OLCULDU (2026-09-06, ilk kart kesfi): merdivenin 0.5/6.5
    basamaklari 1,00 gibi sinir-disi fiyat tasiyor ve dogrulama butun olayi
    reddediyordu (9 hedefin 3'u dustu, istek harcandi). Yuk suzgeci model
    cizgileri disini dogrulamadan ONCE atar."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    olay = _kart_olayi("ev-uc", NOW + timedelta(hours=6))
    olay["bookmakers"][0]["markets"][0]["outcomes"] += [
        {"name": "Over", "point": 0.5, "price": 1.0},        # < MIN_DECIMAL_ODDS
        {"name": "Under", "point": 0.5, "price": 1500.0},    # > MAX_DECIMAL_ODDS
        {"name": "Over", "point": 6.5, "price": 12.0}]       # kullanilmayan basamak
    monkeypatch.setattr(odds_api.http_client, "get", lambda url, **kw: _Resp(olay))
    n = odds_api.fetch_card_events(conn, [(_SPORT["SP1"], "ev-uc")])
    assert n == 2, "4.5 satirlari yazilmali; olay dusmemeli"
    assert {r[0] for r in conn.execute("SELECT outcome FROM odds WHERE market='cards'")} == {"over4.5", "under4.5"}
    assert "atlandi" not in capsys.readouterr().out
    # suzgec tek basina: yalniz cards.LINES kalir, korner marketine dokunmaz
    from odds_sim import cards
    ham = {"bookmakers": [{"key": "x", "markets": [
        {"key": "alternate_totals_cards", "outcomes": [{"name": "Over", "point": 6.5, "price": 12.0},
                                                       {"name": "Over", "point": 3.5, "price": 1.5}]},
        {"key": "alternate_totals_corners", "outcomes": [{"name": "Over", "point": 13.5, "price": 5.0}]}]}]}
    suz = odds_api._kart_yuk_suzgeci(ham)
    assert [o["point"] for o in suz["bookmakers"][0]["markets"][0]["outcomes"]] == [3.5]
    assert len(suz["bookmakers"][0]["markets"][1]["outcomes"]) == 1
    assert 3.5 in cards.LINES


def test_fetch_card_events_olu_olay_partiyi_dusurmez(conn, monkeypatch, capsys):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")

    def sahte_get(url, **kw):
        ev_id = url.split("/events/")[1].split("/")[0]
        if ev_id == "ev-olu":
            return _Resp({}, status=404)
        return _Resp(_kart_olayi(ev_id, NOW + timedelta(hours=6)))

    monkeypatch.setattr(odds_api.http_client, "get", sahte_get)
    n = odds_api.fetch_card_events(conn, [(_SPORT["F1"], "ev-olu"), (_SPORT["F1"], "ev-sag")])
    assert n == 2
    out = capsys.readouterr().out
    assert "ev-olu" in out and "kart cekimi atlandi" in out


# ---- kapanis hedefleri ve gun ici tur ------------------------------------

def _kupon(conn, mid, market, outcome="over4.5"):
    cid = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev, status, source)
           VALUES (?, 'single', 1.9, 0.55, 0.045, 'open', 'auto')""",
        (_iso(NOW - timedelta(days=1)),)).lastrowid
    conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome, price, prob)
           VALUES (?, ?, ?, ?, 1.9, 0.55)""", (cid, mid, market, outcome))
    return cid


def test_card_closing_targets_yalniz_acik_kart_ayagi(conn):
    kart = _mac(conn, "SP1", 2, ext="c-kart")
    korner = _mac(conn, "SP1", 2, ext="c-korner")
    _kupon(conn, kart, "cards")
    _kupon(conn, korner, "corners", "over9.5")
    conn.commit()
    hedef = odds_api.card_closing_targets(conn, window_hours=3, now=NOW)
    assert hedef == [(_SPORT["SP1"], "c-kart")]
    # korner kapanisi kart ayagini gormez (simetri)
    assert odds_api.corner_closing_targets(conn, window_hours=3, now=NOW) == [(_SPORT["SP1"], "c-korner")]


def test_kart_gunici_kesif_ayri_damga_ve_kadans(conn, monkeypatch):
    cagrilar = []
    monkeypatch.setattr(odds_api, "fetch_card_events", lambda c, t: cagrilar.append(t) or 2)
    _fd_arsiv(conn, "SP1")
    _mac(conn, "SP1", 5, ext="g-1")
    conn.commit()
    assert odds_api.kart_gunici_kesif(conn, {"SP1"}, now=NOW) == 2
    assert db.get_meta(conn, "kart_gunici_son") == _iso(NOW)
    assert db.get_meta(conn, "korner_gunici_son") is None  # korner damgasina dokunmaz
    # ayni tur penceresinde ikinci cagri SESSIZ
    assert odds_api.kart_gunici_kesif(conn, {"SP1"}, now=NOW + timedelta(hours=1)) == 0
    assert len(cagrilar) == 1


# ---- deger kapisi -----------------------------------------------------------

def test_tradeable_kart_fiyat_tavani_ve_canonical():
    assert value._tradeable("SP1", "cards", value.MAX_PRICE_CARDS, 0.05) is True
    assert value._tradeable("SP1", "cards", value.MAX_PRICE_CARDS + 0.01, 0.05) is False
    assert value._tradeable("SP1", "cards", 1.9, value.MAX_EV + 0.01) is False
    assert value._canonical_outcomes("cards", "4.5") == {"over4.5", "under4.5"}
    assert value._canonical_outcomes("cards", "") is None
    assert "Kart" in value.gate_reason("SP1", "cards", 3.0, 0.05)
    assert esikler.golge_sinifi("SP1", "cards", 1.9, 0.05) == "kart-lig-kapisi"


def _kart_deger_verisi(conn, lig):
    from odds_sim.model import model_name

    now = datetime.now(timezone.utc)
    f = "%Y-%m-%dT%H:%M:%SZ"
    mid = db.upsert_match(conn, league=lig, match_date=(now + timedelta(hours=5)).strftime(f),
                          home_team=f"Kart-{lig}", away_team="X", status="scheduled", source="test")
    cekildi = (now - timedelta(hours=1)).strftime(f)
    for b in ("b1", "b2", "b3"):
        for o, p in (("over4.5", 1.9), ("under4.5", 1.9)):
            db.insert_odds(conn, mid, b, "cards", o, p, cekildi)
    # EV = (0.5*0.62 + 0.5*0.5)*1.9 - 1 = +6.4% (>= %2, MAX_EV %15 altinda)
    for o, p in (("over4.5", 0.62), ("under4.5", 0.38)):
        db.upsert_prediction(conn, mid, "cards", o, p, model_name(lig), cekildi)
    conn.commit()
    return mid


def test_kart_lig_kapisi_value_picks_icinde(conn, capsys):
    _kart_deger_verisi(conn, "I1")      # aktif lig ama KART_VALUE_LEAGUES disi
    picks = value.value_picks(conn, "I1", min_ev=-1.0)
    assert "cards" not in set(picks["market"])
    assert "kart marketi deger analizine kapali" in capsys.readouterr().out
    assert value.gate_reason("I1", "cards", 1.9, 0.05) == ""  # lig kapisi value_picks'te


def test_kart_acik_ligde_value_picks_tradeable_pin_defteri(conn):
    _kart_deger_verisi(conn, "SP1")
    pin: list[dict] = []
    picks = value.value_picks(conn, "SP1", min_ev=-1.0, pin_topla=pin)
    kart = picks[picks["market"] == "cards"]
    assert len(kart) == 2 and bool(kart[kart["outcome"] == "over4.5"]["tradeable"].iloc[0])
    # pin defteri satiri kart icin de yazilir (P1 on-sarti: alti kolon)
    kart_pin = [r for r in pin if r["market"] == "cards"]
    assert kart_pin and {"p_market", "ev", "tradeable", "n_tam_kume", "cekim_bolgeleri",
                         "odds_age_h"} <= set(kart_pin[0])
    assert all(r["market"] == "cards" for r in kart_pin)


def test_pin_yazicilar_marketi_ayirir(tmp_path):
    satirlar = [{"market": "corners", "match_id": 1, "league": "SP1", "kickoff": "2026-09-06"},
                {"market": "cards", "match_id": 1, "league": "SP1", "kickoff": "2026-09-06"}]
    assert value.kart_pin_yaz(satirlar, tmp_path / "k.csv") == 1
    assert value.korner_pin_yaz(satirlar, tmp_path / "c.csv") == 1
    assert "cards" in (tmp_path / "k.csv").read_text(encoding="utf-8")
    assert "cards" not in (tmp_path / "c.csv").read_text(encoding="utf-8")
    assert value.kart_pin_yaz([satirlar[0]], tmp_path / "bos.csv") == 0


# ---- sonuclandirma ----------------------------------------------------------

def test_kart_puan_araligi_ve_leg_won():
    assert settle.kart_puan_araligi("SP1", 2, 1, 1, 0) == (5, 5)   # 2+2 + 1+0
    assert settle.kart_puan_araligi("E0", 2, 1, 1, 0) == (5, 6)    # Ingiliz: +kirmizi
    assert settle.kart_puan_araligi("SP1", None, 1, 1, 0) is None
    ll = settle._leg_won
    assert ll("cards", "over4.5", 1, 0, "H", kart=(5, 5)) is True
    assert ll("cards", "under4.5", 1, 0, "H", kart=(5, 5)) is False
    assert ll("cards", "over4.5", 1, 0, "H", kart=(4, 4)) is False
    assert ll("cards", "over4.5", 1, 0, "H", kart=None) is None          # veri gelmedi
    assert ll("cards", "over4.5", 1, 0, "H", kart=(4, 5)) is None        # belirsizlik bandi
    assert ll("cards", "under4.5", 1, 0, "H", kart=(4, 5)) is None
    assert ll("cards", "over3.5", 1, 0, "H", kart=(4, 5)) is True        # bant ustu
    assert ll("cards", "over5.5", 1, 0, "H", kart=(4, 5)) is False       # bant alti


def test_settle_coupons_kart_ayagini_puanla_cozer(conn):
    mid = db.upsert_match(conn, league="SP1", match_date="2026-08-30T18:00Z",
                          home_team="A", away_team="B", fthg=1, ftag=1, ftr="D",
                          status="finished", source="football-data.co.uk",
                          hy=2, ay=1, hr=1, ar=0)          # puan 5
    cid = _kupon(conn, mid, "cards", "over4.5")
    conn.commit()
    settle.settle_coupons(conn)
    assert conn.execute("SELECT result FROM coupon_legs WHERE coupon_id=?", (cid,)).fetchone()[0] == "won"
    assert conn.execute("SELECT status FROM coupons WHERE id=?", (cid,)).fetchone()[0] == "won"


# ---- kupon FD kapisi ---------------------------------------------------------

def _kart_ayagi(conn, lig="SP1"):
    from tests.conftest import stamp_odds

    mid = db.upsert_match(conn, league=lig, match_date="2099-03-01T18:00Z",
                          home_team=f"KH-{lig}", away_team=f"KA-{lig}",
                          status="scheduled", source="the-odds-api")
    leg = {"match_id": mid, "market": "cards", "outcome": "over4.5",
           "price": 1.9, "p_est": 0.55}
    stamp_odds(conn, [leg])
    return leg


def test_kart_ayagi_FD_akmiyorsa_reddedilir_tazeyse_kaydedilir(conn):
    from odds_sim.coupon import CornerSettlementError, save_coupon

    leg = _kart_ayagi(conn)
    with pytest.raises(CornerSettlementError, match="kart ayagi"):
        save_coupon(conn, "single", [leg], 1.9, 0.55, 0.045, source="test")
    db.upsert_match(conn, league="SP1", season=latest_season_code(),
                    match_date=(datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%d"),
                    home_team="FD-taze-ev", away_team="FD-taze-dep", status="finished",
                    source="football-data.co.uk", fthg=1, ftag=0, ftr="H", hy=1, ay=1, hr=0, ar=0)
    conn.commit()
    cid = save_coupon(conn, "single", [leg], 1.9, 0.55, 0.045, source="test")
    assert cid


# ---- esik sayaclari, etiketler, kablolama ----------------------------------

def test_kart_protokol_sayaci_ve_pano(conn, tmp_path):
    k = esikler.kart_protokol_sayaci(conn, tmp_path)
    assert k["kart_ayak_toplam"] == 0 and k["lig_min_gun"] == 0 and k["pin_satir"] == 0
    satirlar = esikler.kanit_esikleri(conn, tmp_path)
    kart = [s for s in satirlar if s["grup_kod"] == "kart"]
    assert {s["anahtar"] for s in kart} >= {"kart_ayak", "kart_gun", "kart_lig_gun", "kart_pin"}
    assert esikler.GRUPLAR["kart"].startswith("Kart sınav protokolü")


def test_etiketler_ve_gosterim_disi():
    assert fmt.market_label("cards") == "Kart puanı"
    assert fmt.outcome_label("cards", "over4.5") == "4.5 Üst"
    assert fmt.pick_label("cards", "under3.5") == "Kart puanı · 3.5 Alt"
    assert kart_model.KART_GOSTERIM_DISI == ("N1", "T1", "D1")
    assert kart_model.uretici_adi("N1") == "gosterim-disi"
    assert not set(kart_model.KART_GOSTERIM_DISI) & value.KART_VALUE_LEAGUES


def test_daily_ve_closing_kart_adimlarini_TASIR():
    from odds_sim import cli, predict

    daily = inspect.getsource(cli.cmd_daily)
    for parca in ("card_targets", "fetch_card_events", "value.KART_VALUE_LEAGUES",
                  "kart_pin_yaz", "nesine.kart_fiyatla"):
        assert parca in daily, parca
    closing = inspect.getsource(cli.cmd_fetch_closing)
    for parca in ("card_closing_targets", "fetch_card_events", "kart_gunici_kesif",
                  "value.KART_VALUE_LEAGUES"):
        assert parca in closing, parca
    kaynak = inspect.getsource(predict.predict_league)
    assert "KART_GOSTERIM_DISI" in kaynak and "DELETE FROM predictions" in kaynak
