import numpy as np
import pandas as pd

from odds_sim import value
from odds_sim.value import _market_consensus, shin_probs


def _group(rows):
    return pd.DataFrame(rows, columns=["bookmaker", "outcome", "price"])


def test_shin_sums_to_one_and_corrects_longshot_bias():
    prices = [1.50, 4.20, 7.50]  # marjli 1X2
    shin = shin_probs(prices)
    pi = 1 / np.array(prices)
    prop = pi / pi.sum()
    assert abs(shin.sum() - 1) < 1e-8
    # Shin: favorinin olasiligi orantisala gore YUKSEK, surprizinki DUSUK olmali
    assert shin[0] > prop[0]
    assert shin[2] < prop[2]


def test_shin_marginless_input_unchanged():
    probs = np.array([0.5, 0.3, 0.2])
    shin = shin_probs(1 / probs)  # marjsiz oranlar
    assert np.allclose(shin, probs, atol=1e-6)


def test_margin_removed():
    # tek fiyat seti, 3 sirket: konsensus gecerli bir olasilik dagilimi olmali
    margin = 1.05
    group = _group([
        (b, o, 1 / (p * margin))
        for b in ("b1", "b2", "b3")
        for o, p in (("H", 0.5), ("D", 0.3), ("A", 0.2))
    ])
    consensus = _market_consensus(group)
    total = sum(v[0] for v in consensus.values())
    assert abs(total - 1) < 1e-6
    # Shin duzeltmesi: favori orantisal degerin (0.5) altina dusmemeli,
    # surpriz orantisal degeri (0.2) asmamali
    assert consensus["H"][0] >= 0.5 - 1e-9
    assert consensus["A"][0] <= 0.2 + 1e-9


def test_best_price_and_bookmaker():
    group = _group([
        ("dusuk", "H", 2.0), ("dusuk", "D", 3.0), ("dusuk", "A", 4.0),
        ("yuksek", "H", 2.2), ("yuksek", "D", 3.1), ("yuksek", "A", 4.5),
        ("orta", "H", 2.1), ("orta", "D", 3.05), ("orta", "A", 4.2),
    ])
    consensus = _market_consensus(group)
    assert consensus["H"][1] == 2.2 and consensus["H"][2] == "yuksek"
    assert consensus["A"][1] == 4.5 and consensus["A"][2] == "yuksek"


def test_insufficient_bookmakers():
    group = _group([("b1", "H", 2.0), ("b1", "D", 3.0), ("b1", "A", 4.0)])
    assert _market_consensus(group) is None


def _full_market(conn, mid, fetched=None):
    # varsayilan cekim zamani DINAMIK (1 saat once): I-07 tazelik kapisi
    # sabit tarihleri duvar saati ilerledikce bayatlatir — testler canli
    # akistaki gibi taze cekim kullanir
    from datetime import datetime, timedelta, timezone

    from odds_sim import db
    if fetched is None:
        fetched = (datetime.now(timezone.utc) - timedelta(hours=1)
                   ).strftime("%Y-%m-%dT%H:%M:%SZ")
    for b in ("b1", "b2", "b3"):
        for o, p in (("H", 2.0), ("D", 3.5), ("A", 4.0)):
            db.insert_odds(conn, mid, b, "1x2", o, p, fetched)


def test_value_picks_baslamis_maci_dislar(conn):
    # O-03: kickoff'u gecmis ama durumu hala 'scheduled' olan mac deger
    # listesine giremez — bayat sabah oraniyla fis kesilirdi
    from datetime import datetime, timedelta, timezone

    from odds_sim import db
    from odds_sim.model import model_name
    from odds_sim.value import value_picks

    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    started = db.upsert_match(conn, league="E0",
                              match_date=(now - timedelta(hours=2)).strftime(fmt),
                              home_team="Basladi", away_team="X",
                              status="scheduled", source="test")
    future = db.upsert_match(conn, league="E0",
                             match_date=(now + timedelta(hours=2)).strftime(fmt),
                             home_team="Gelecek", away_team="Y",
                             status="scheduled", source="test")
    for mid in (started, future):
        _full_market(conn, mid)
        for o, p in (("H", 0.6), ("D", 0.25), ("A", 0.15)):
            # DAMGA DINAMIK OLMAK ZORUNDA (_full_market'in I-07 notunun
            # tahmin ekseni karsiligi): DATA-02'nin MAX_PRED_AGE_H=36 kapisi
            # bu damgayi duvar saatine karsi olcer. Burada sabit
            # "2026-08-15T06:00:00Z" yaziliydi ve 2026-08-16T18:00Z'de
            # bayatlayip testi dusurdu — testin OLCTUGU sey (kickoff'u
            # gecmis macin elenmesi) degil, tahmin tazeligi kirilmisti.
            db.upsert_prediction(conn, mid, "1x2", o, p, model_name("E0"),
                                 now.strftime(fmt))
    conn.commit()
    picks = value_picks(conn, "E0", min_ev=-1.0)
    assert not picks.empty
    assert set(picks["match_id"]) == {future}


def test_value_picks_bayat_orani_dislar(conn, capsys):
    # I-07: son cekim MAX_ODDS_AGE_H'den eskiyse fiyat guvenilmez — panel
    # yalniz uyariyordu, secim kupon/golge defter akisina yine girebiliyordu.
    # Artik sert kapi: bayat mac+market listeye HIC girmez, nedeni yazilir.
    from datetime import datetime, timedelta, timezone

    from odds_sim import db
    from odds_sim.model import model_name
    from odds_sim.value import MAX_ODDS_AGE_H, value_picks

    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    taze = db.upsert_match(conn, league="E0",
                           match_date=(now + timedelta(hours=6)).strftime(fmt),
                           home_team="Taze", away_team="X",
                           status="scheduled", source="test")
    bayat = db.upsert_match(conn, league="E0",
                            match_date=(now + timedelta(hours=6)).strftime(fmt),
                            home_team="Bayat", away_team="Y",
                            status="scheduled", source="test")
    _full_market(conn, taze)  # 1 saat onceki cekim
    _full_market(conn, bayat,
                 fetched=(now - timedelta(hours=MAX_ODDS_AGE_H + 4)).strftime(fmt))
    for mid in (taze, bayat):
        for o, p in (("H", 0.6), ("D", 0.25), ("A", 0.15)):
            db.upsert_prediction(conn, mid, "1x2", o, p, model_name("E0"),
                                 now.strftime(fmt))
    conn.commit()
    picks = value_picks(conn, "E0", min_ev=-1.0)
    assert set(picks["match_id"]) == {taze}
    assert (picks["odds_age_h"] < 2).all()  # oran yasi ciktida tasinir
    assert "bayat oranla dislandi" in capsys.readouterr().out  # sessiz degil


def test_value_picks_bayat_tahmini_dislar(conn, capsys):
    # DATA-02: oran taze olsa da TAHMIN bayatsa (daily'nin predict adimi
    # dusmus) mac+market akisa giremez — dunku olasilik bugunun fiyatiyla
    # fis kesemez. I-07'nin simetrigi; kapi yalnizca sikilastirir.
    from datetime import datetime, timedelta, timezone

    from odds_sim import db
    from odds_sim.model import model_name
    from odds_sim.value import MAX_PRED_AGE_H, value_picks

    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    taze = db.upsert_match(conn, league="E0",
                           match_date=(now + timedelta(hours=6)).strftime(fmt),
                           home_team="TahminTaze", away_team="X",
                           status="scheduled", source="test")
    bayat = db.upsert_match(conn, league="E0",
                            match_date=(now + timedelta(hours=6)).strftime(fmt),
                            home_team="TahminBayat", away_team="Y",
                            status="scheduled", source="test")
    _full_market(conn, taze)   # oranlar IKI macta da taze (1 saatlik cekim)
    _full_market(conn, bayat)
    for mid, ne_zaman in ((taze, now),
                          (bayat, now - timedelta(hours=MAX_PRED_AGE_H + 1))):
        for o, p in (("H", 0.6), ("D", 0.25), ("A", 0.15)):
            db.upsert_prediction(conn, mid, "1x2", o, p, model_name("E0"),
                                 ne_zaman.strftime(fmt))
    conn.commit()
    picks = value_picks(conn, "E0", min_ev=-1.0)
    assert set(picks["match_id"]) == {taze}
    assert "bayat TAHMINLE dislandi" in capsys.readouterr().out  # sessiz degil


def test_value_picks_kanonik_sekli_tutmayan_marketi_reddeder(conn, capsys):
    # DATA-01: tum sirketler AYNI outcome'u kacirirsa (ortak parser
    # regresyonu hepsini ayni bicimde vurur) konsensus eksik kume uzerinden
    # normalize olur ve p_market sisirilirdi — artik gozlenen kume kanonik
    # kumeye ESIT degilse grup secim uretmez, nedeni yazilir.
    from datetime import datetime, timedelta, timezone

    from odds_sim import db
    from odds_sim.model import model_name
    from odds_sim.value import value_picks

    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    fetched = (now - timedelta(hours=1)).strftime(fmt)
    tam = db.upsert_match(conn, league="E0",
                          match_date=(now + timedelta(hours=6)).strftime(fmt),
                          home_team="SekilTam", away_team="X",
                          status="scheduled", source="test")
    eksik = db.upsert_match(conn, league="E0",
                            match_date=(now + timedelta(hours=6)).strftime(fmt),
                            home_team="SekilEksik", away_team="Y",
                            status="scheduled", source="test")
    _full_market(conn, tam)
    for b in ("b1", "b2", "b3"):   # beraberlik TUM sirketlerde eksik
        for o, p in (("H", 2.0), ("A", 4.0)):
            db.insert_odds(conn, eksik, b, "1x2", o, p, fetched)
    for mid in (tam, eksik):
        for o, p in (("H", 0.6), ("D", 0.25), ("A", 0.15)):
            db.upsert_prediction(conn, mid, "1x2", o, p, model_name("E0"),
                                 now.strftime(fmt))
    conn.commit()
    picks = value_picks(conn, "E0", min_ev=-1.0)
    assert set(picks["match_id"]) == {tam}
    assert ("kanonik sonuc kumesi tutmadigi icin dislandi"
            in capsys.readouterr().out)


def test_value_picks_tek_tarafli_totals_reddedilir(conn):
    # DATA-01 dejenere ucu: tek tarafli alt/ust grubu Shin'siz p_market=1.0
    # uretirdi (EV tavanina takilmasi tesaduftu); kanonik cift — ayni
    # cizginin over VE under'i — sart.
    from datetime import datetime, timedelta, timezone

    from odds_sim import db
    from odds_sim.model import model_name
    from odds_sim.value import value_picks

    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    fetched = (now - timedelta(hours=1)).strftime(fmt)
    mid = db.upsert_match(conn, league="E0",
                          match_date=(now + timedelta(hours=6)).strftime(fmt),
                          home_team="TekTarafli", away_team="Z",
                          status="scheduled", source="test")
    for b in ("b1", "b2", "b3"):   # yalniz over fiyatli, under hic yok
        db.insert_odds(conn, mid, b, "totals", "over2.5", 1.9, fetched)
    for o, p in (("over2.5", 0.55), ("under2.5", 0.45)):
        db.upsert_prediction(conn, mid, "totals", o, p, model_name("E0"),
                             now.strftime(fmt))
    conn.commit()
    assert value_picks(conn, "E0", min_ev=-1.0).empty


def test_value_picks_hepsi_bayatsa_bos_ama_kolonlu(conn):
    # tum adaylar elenirse sonuc BOS ama KOLONLU donmeli — ev filtresi ve
    # tuketiciler (app.py, coupon) KeyError almasin (test_combo_reach vaadi)
    from datetime import datetime, timedelta, timezone

    from odds_sim import db
    from odds_sim.model import model_name
    from odds_sim.value import MAX_ODDS_AGE_H, PICK_COLUMNS, value_picks

    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    mid = db.upsert_match(conn, league="E0",
                          match_date=(now + timedelta(hours=6)).strftime(fmt),
                          home_team="Bayat", away_team="Z",
                          status="scheduled", source="test")
    _full_market(conn, mid,
                 fetched=(now - timedelta(hours=MAX_ODDS_AGE_H + 1)).strftime(fmt))
    for o, p in (("H", 0.6), ("D", 0.25), ("A", 0.15)):
        db.upsert_prediction(conn, mid, "1x2", o, p, model_name("E0"),
                             now.strftime(fmt))
    conn.commit()
    picks = value_picks(conn, "E0", min_ev=-1.0)
    assert picks.empty
    assert list(picks.columns) == PICK_COLUMNS
    # kolon sozlesmesi SQL'in hic satir dondurmedigi yolda da ayni olmali
    # (sezon arasinin en yaygin bos durumu) — eskiden SQL kolonlari donerdi
    hic_veri_yok = value_picks(conn, "SP1", min_ev=-1.0)
    assert hic_veri_yok.empty
    assert list(hic_veri_yok.columns) == PICK_COLUMNS


def test_tradeable_gates():
    from odds_sim.value import _tradeable
    assert _tradeable("E0", "1x2", 1.80, 0.05) is True     # favori: acik
    assert _tradeable("E0", "1x2", 3.50, 0.05) is False    # yuksek oran: kapali
    assert _tradeable("SP1", "totals", 2.10, 0.05) is True  # beyaz liste ligi
    assert _tradeable("E0", "totals", 2.10, 0.05) is False  # liste disi lig
    assert _tradeable("SP1", "totals", 3.00, 0.05) is False  # oran tavani
    assert _tradeable("E0", "btts", 1.80, 0.05) is False    # ROI kaniti yok
    # IY 2026-08-08'de kapatildi (Codex MODEL-05): kendi ROI kaniti yok,
    # 1X2 sinirini odunclemek "kanitsiz market akisa giremez" ilkesini deler
    assert _tradeable("T1", "ht_1x2", 1.60, 0.05) is False


def test_default_model_name_follows_league_xi():
    # value/monitor, predict'in yazdigi lig-ayarli etiketi okumali; sabit ad
    # 0.002'li liglerde eski modeli okuyor, 0.0005'lilerde hic bulamiyordu.
    # 2026-07-25: canli model artik A+B ensemble'i — etiket harman agirligini
    # da tasir (+xgb-a0.5; cift sinav + onay), eski salt-A tahminleriyle
    # karismaz
    from odds_sim.model import LEAGUE_XI, model_name
    assert model_name("E0") == "dixon-coles-xi0.002+xgb-a0.5"
    assert model_name("B1") == "dixon-coles-xi0.0005+xgb-a0.5"
    assert model_name("BILINMEYEN") == "dixon-coles-xi0.001+xgb-a0.5"  # DEFAULT_XI
    for lg, xi in LEAGUE_XI.items():
        assert model_name(lg) == f"dixon-coles-xi{xi}+xgb-a0.5"


def test_record_shadow_first_snapshot_kept(conn):
    from odds_sim import db
    from odds_sim.value import record_shadow
    mid = db.upsert_match(conn, league="E0", match_date="2099-03-01T18:00Z",
                          home_team="GX", away_team="GY",
                          status="scheduled", source="test")
    row = {"match_id": mid, "league": "E0", "market": "1x2", "outcome": "H",
           "price": 1.85, "bookmaker": "b1", "p_model": 0.6, "p_market": 0.55,
           "p_est": 0.575, "ev": 0.064, "tradeable": True}
    assert record_shadow(conn, pd.DataFrame([row])) == 1
    # ikinci gun fiyat degisse de ILK anlik goruntu korunur (INSERT OR IGNORE)
    row2 = dict(row, price=1.70, ev=-0.02, tradeable=False)
    assert record_shadow(conn, pd.DataFrame([row2])) == 0
    price, trad = conn.execute(
        "SELECT price, tradeable FROM shadow_picks WHERE match_id=?",
        (mid,)).fetchone()
    assert price == 1.85 and trad == 1


def test_tradeable_ev_cap():
    # EV tavani: model piyasadan asiri ayristiginda (EV > %15) secim kapanir —
    # "model cok eminse muhtemelen yaniliyordur" ilkesinin kapisi
    from odds_sim.value import _tradeable
    assert _tradeable("E0", "1x2", 1.80, 0.15) is True    # tam sinirda: acik
    assert _tradeable("E0", "1x2", 1.80, 0.16) is False   # tavan ustu: kapali
    assert _tradeable("SP1", "totals", 2.10, 0.30) is False


def test_incomplete_bookmaker_excluded():
    # b4 sadece H fiyatlamis: konsensusa girmemeli ama en iyi oran olabilmeli
    group = _group([
        ("b1", "H", 2.0), ("b1", "D", 3.0), ("b1", "A", 4.0),
        ("b2", "H", 2.0), ("b2", "D", 3.0), ("b2", "A", 4.0),
        ("b3", "H", 2.0), ("b3", "D", 3.0), ("b3", "A", 4.0),
        ("b4", "H", 9.9),
    ])
    consensus = _market_consensus(group)
    assert consensus["H"][1] == 9.9  # en iyi oran b4'ten
    # ama konsensus olasiligi 3 tam sirketten gelmeli (9.9 onu bozmamali)
    assert consensus["H"][0] > 0.4


def test_fallback_tahmin_bahis_akisina_giremez(conn):
    # Karsi-degerlendirme (2026-07-25) politika kapanisi: bilinmeyen takimda
    # davranis DURDURMA degil ACIK FALLBACK'tir — tahmin fallback=1 ile
    # yazilir, panel gosterebilir AMA value/kupon akisi varsayilan olarak
    # DISLAR (include_fallback=False). Bu test politikayi kilitler.
    from odds_sim import db
    from odds_sim.model import model_name
    from odds_sim.value import value_picks

    mid = db.upsert_match(conn, league="E0", match_date="2099-01-01T15:00:00Z",
                          home_team="Unknown FC", away_team="Arsenal",
                          status="scheduled", source="test")
    _full_market(conn, mid)
    for oc, p in (("H", 0.5), ("D", 0.3), ("A", 0.2)):
        db.upsert_prediction(conn, mid, "1x2", oc, p, model_name("E0"),
                             "2099-01-01T00:00:00Z", fallback=True)
    conn.commit()
    assert value_picks(conn, "E0", min_ev=-1.0).empty   # akis DISI (varsayilan)
    dahil = value_picks(conn, "E0", min_ev=-1.0, include_fallback=True)
    assert not dahil.empty                              # bilinclice acilabilir


# ---- kapi gerekcesi (2026-07-27) ------------------------------------------
# _tradeable bugune kadar yalniz True/False donduruyordu; panel "kupon disi"
# diyebiliyor ama NEDEN'ini soyleyemiyordu. gate_reason ayni sabitleri okur.

def test_gate_reason_gecen_secimde_bos():
    # 1X2, 2.00 alti oran, EV tavaninin altinda -> gecer
    assert value.gate_reason("E0", "1x2", 1.85, 0.05) == ""


def test_gate_reason_ev_tavani_once_gelir():
    # hem EV tavani hem oran kapisi ihlal ediliyor: EV gerekcesi oncelikli
    r = value.gate_reason("E0", "1x2", 3.50, 0.30)
    assert "EV tavanı" in r


def test_gate_reason_1x2_oran_kapisi():
    r = value.gate_reason("E0", "1x2", 2.40, 0.05)
    assert "Maç sonucu kapısı" in r and "2,00" in r.replace(".", ",")


def test_gate_reason_totals_lig_kapisi():
    assert "E0" not in value.TOTALS_VALUE_LEAGUES
    r = value.gate_reason("E0", "totals", 1.90, 0.05)
    assert "Alt/üst kapısı" in r
    for lg in value.TOTALS_VALUE_LEAGUES:
        assert lg in r


def test_gate_reason_totals_oran_kapisi():
    lg = sorted(value.TOTALS_VALUE_LEAGUES)[0]
    r = value.gate_reason(lg, "totals", 2.80, 0.05)
    assert "Alt/üst kapısı" in r and "2,80" not in r


def test_gate_reason_btts():
    assert "Karşılıklı gol" in value.gate_reason("E0", "btts", 1.80, 0.05)


def test_gate_reason_tradeable_ile_tutarli():
    # iki fonksiyon AYRISAMAZ: gecen her secimde gerekce bos, gecmeyen her
    # secimde dolu olmali (kapi sabitleri tek kaynak)
    for lg in ("E0", "SP1", "I1", "B1", "F1", *value.IZLEME_LEAGUES):
        for mkt in ("1x2", "ht_1x2", "totals", "btts", "corners"):
            for price in (1.40, 1.95, 2.10, 2.60, 4.00):
                for ev in (0.01, 0.10, 0.19):
                    gecti = value._tradeable(lg, mkt, price, ev)
                    reason = value.gate_reason(lg, mkt, price, ev)
                    assert gecti == (reason == ""), (lg, mkt, price, ev)


def test_drop_started_kickoff_suzgeci():
    # Codex RISK-01 (gosterim ayagi): onbellekten donen taramada kickoff'u
    # gecmis satir HER cizimde dusurulur
    now = pd.Timestamp("2026-08-08T12:00:00Z")
    df = pd.DataFrame({"date": ["2026-08-08T11:30", "2026-08-08T13:00"],
                       "ev": [0.1, 0.2]})
    out = value.drop_started(df, now=now)
    assert list(out["ev"]) == [0.2]
    assert value.drop_started(pd.DataFrame()).empty  # bos cerceve sessiz


def test_drop_started_karisik_bicimde_satir_yutar():
    """OLCULMUS SINIR (belgeleniyor, DUZELTILMIYOR): cerceve KARISIK tarih
    bicimi tasirsa pandas ortak bir bicim cikaramaz ve `errors='coerce'`
    uyusmayanlari NaT yapar; NaT > now False oldugu icin o satir — kickoff'u
    GELECEKTE olsa bile — sessizce duser.

    Yon FAIL-CLOSED (bayat satir gostermektense saklar), bu yuzden bugun
    zararsiz: value_picks yalniz 'scheduled' fikstur okur ve onlarin
    match_date'i odds-api'den tam ISO gelir. Ama football-data bir scheduled
    satiri TARIH-ONLY ile guncellerse aday sessizce kaybolur — teshis edilmesi
    zor bir sinif oldugu icin testle isaretli."""
    now = pd.Timestamp("2026-08-01T00:00:00Z")
    df = pd.DataFrame({"date": ["2026-12-09", "2026-08-21T19:00", "2026-12-10"],
                       "ev": [0.1, 0.2, 0.3]})
    out = value.drop_started(df, now=now)
    assert list(out["ev"]) == [0.1, 0.3]      # ortadaki YUTULDU
    # tek bicimde ayni satir KALIR — sorun bicim KARISIMI
    tek = pd.DataFrame({"date": ["2026-08-21T19:00"], "ev": [0.2]})
    assert list(value.drop_started(tek, now=now)["ev"]) == [0.2]


def test_korner_lig_kapisi_value_picks_icinde(conn, capsys):
    """CORNER_VALUE_LEAGUES kapisi value_picks ICINDE uygulaniyor ama
    hicbir testi yoktu. Kapali ligde korner satiri listeye HIC girmez ve
    nedeni yazilir; gate_reason ise bu ligi BILMEZ (bos doner) — kural:
    gerekce YALNIZ value_picks ciktisina uygulanir."""
    from datetime import datetime, timedelta, timezone

    from odds_sim import db, value as v
    from odds_sim.model import model_name

    now = datetime.now(timezone.utc)
    f = "%Y-%m-%dT%H:%M:%SZ"
    mid = db.upsert_match(conn, league="E0",
                          match_date=(now + timedelta(hours=5)).strftime(f),
                          home_team="Korner", away_team="X",
                          status="scheduled", source="test")
    cekildi = (now - timedelta(hours=1)).strftime(f)
    for b in ("b1", "b2", "b3"):
        for o, p in (("over9.5", 1.8), ("under9.5", 2.0)):
            db.insert_odds(conn, mid, b, "corners", o, p, cekildi)
    for o, p in (("over9.5", 0.75), ("under9.5", 0.25)):
        db.upsert_prediction(conn, mid, "corners", o, p, model_name("E0"),
                             cekildi)
    conn.commit()
    picks = v.value_picks(conn, "E0", min_ev=-1.0)   # E0 korner kapisinda DEGIL
    assert "corners" not in set(picks["market"])
    assert "korner marketi deger analizine kapali" in capsys.readouterr().out
    # gate_reason lig kapisini BILMEZ: kapali ligin kornerinde bos doner
    assert v.gate_reason("E0", "corners", 1.8, 0.05) == ""


def test_korner_fiyat_tavani():
    """P0-06 (2026-08-16, Hakan karari): korner dali KOSULSUZ True
    donuyordu — 1X2'de 2.00, alt/ust'te 2.50 tavan varken kornerde HIC
    tavan yoktu ve asimetri gerekcesizdi.

    Olculdu (gercek CornerModel fiti): korner adil fiyatlari I1'de
    1,14-8,20 / SP1'de 1,16-7,08 araligina yayiliyor, yani 1X2'de ROI'nin
    -%35,6'ya dustugu uzun-ihtimal rejimine ULASIYOR. Tavan ihtiyatidir
    (kornerin kapili ROI kaniti yok) ve alt/ust ailesinden TURETILIR.
    """
    from odds_sim import value as v

    assert v.MAX_PRICE_CORNERS == v.MAX_PRICE_TOTALS, (
        "korner tavani alt/ust ailesinden turetilir — kendi ROI kaniti "
        "gelene kadar ondan AYRILMAZ")
    # tavanin altinda gecer, ustunde gecmez
    assert v._tradeable("I1", "corners", v.MAX_PRICE_CORNERS, 0.05)
    assert not v._tradeable("I1", "corners", v.MAX_PRICE_CORNERS + 0.01, 0.05)
    # olculen kuyruk (adil fiyat 8,20'ye kadar cikiyordu) artik KAPALI
    assert not v._tradeable("I1", "corners", 8.20, 0.05)
    # gerekce kullaniciya SEBEBINI soyler ve sayiyi sabitten okur
    neden = v.gate_reason("I1", "corners", 8.20, 0.05)
    assert f"{v.MAX_PRICE_CORNERS:.2f}" in neden
    assert neden and v.gate_reason("I1", "corners", 1.80, 0.05) == ""


# ---- Izleme ligleri (2026-09-05): panel + golge defter, bahis akisi DEGIL ----

def test_izleme_ligi_hicbir_markette_akisa_giremez():
    # ACTIVE_LEAGUES disindaki lig, fiyat/EV ne olursa olsun kupona giremez:
    # 2026-09-05'e kadar ORTUK olan 1X2 lig kapisi (oranlar yalniz aktif
    # ligler icin cekiliyordu) izleme ligleriyle ACIK kapiya cevrildi.
    for lg in value.IZLEME_LEAGUES:
        assert lg not in value.ACTIVE_LEAGUES
        for mkt in ("1x2", "totals", "corners", "btts", "ht_1x2"):
            for price, ev in ((1.50, 0.05), (1.95, 0.10), (2.20, 0.03)):
                assert value._tradeable(lg, mkt, price, ev) is False, (lg, mkt)
                r = value.gate_reason(lg, mkt, price, ev)
                assert "İzleme ligi" in r and "akış" in r.lower()
    # aktif ligde 1X2 davranisi DEGISMEDI (yalniz sikilastirma)
    assert value._tradeable("E0", "1x2", 1.80, 0.05) is True


def test_izleme_ligleri_tanimli_ve_ayrik():
    # izleme ligi oran cekebilmeli (sport_key), tarihsel veri alabilmeli
    # (football-data ana semasi) ve panelde adlandirilabilmeli; akis
    # kumesiyle kesisimi bos, PANEL_LEAGUES ikisinin sirali birlesimi.
    from odds_sim import fmt, football_data_uk, odds_api
    assert not set(value.IZLEME_LEAGUES) & set(value.ACTIVE_LEAGUES)
    assert value.PANEL_LEAGUES == (*value.ACTIVE_LEAGUES, *value.IZLEME_LEAGUES)
    for lg in value.IZLEME_LEAGUES:
        assert lg in odds_api.SPORT_KEYS.values()
        assert lg in football_data_uk.LEAGUES
        assert fmt.league_label(lg) != lg
