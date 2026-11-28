"""ROI kayit analizi (roi-analiz) fonksiyonlarinin testleri."""

import numpy as np
import pandas as pd
import pytest

from odds_sim import roi


def _rec(league="E0", devig="shin", date="2024-01-06", market="1x2",
         price=1.80, price_b365=1.75, p_est=0.60, won=True, stake=0.02):
    return {"league": league, "devig": devig, "date": pd.Timestamp(date),
            "market": market, "outcome": "H", "price": price,
            "price_b365": price_b365, "p_est": p_est,
            "ev": p_est * price - 1, "stake_kelly": stake, "won": won,
            "pnl_flat": (price - 1) if won else -1.0}


def test_bets_for_match_audit_alanlari():
    # v1.6.5 sema genislemesi (2. bagimsiz degerlendirici): kar atribusyonu
    # icin p_model/p_market ayri, en iyi fiyatin sirketi bookmaker'da
    preds = {"1x2": {"H": 0.60, "D": 0.25, "A": 0.15}}
    market_odds = {"1x2": {
        "bet365": {"H": 1.80, "D": 3.60, "A": 5.00},
        "max": {"H": 1.86, "D": 3.70, "A": 5.20},
    }}
    bets = roi._bets_for_match(preds, market_odds, devig="shin")
    assert len(bets) == 1  # yalniz H, EV esigini gecer
    b = bets[0]
    assert (b["bookmaker"], b["price"], b["price_b365"]) == ("max", 1.86, 1.80)
    assert b["p_model"] == pytest.approx(0.60)
    assert 0 < b["p_market"] < 1
    # p_est harmani kayitli bilesenlerden yeniden kurulabilmeli (audit)
    assert b["p_est"] == pytest.approx(
        roi.BLEND * b["p_model"] + (1 - roi.BLEND) * b["p_market"])


# --- KAPANIS ANAHTARI SIZINTISI (2026-09-07) -----------------------------
#
# Uc yerde "roi bunlari KENDILIGINDEN tuketmez" yaziyordu; olculdu ve YANLIS
# cikti (canli DB'de c'li anahtarlar kanonik donemin tamamina uzaniyordu ve
# suzgecsiz halde 1x2 hucrelerinin %33,2'sinde en iyi fiyati ELE GECIRIYORDU).
# Asagidaki uc test o iddiayi artik KOD olarak tutar.

def test_kapanis_burolari_fd_haritalariyla_ayni():
    """roi.KAPANIS_BUROLARI ile ingest haritalari sessizce ayrisamaz.

    Kume elle yazilir (roi'nin ingest moduluna calisma-zamani bagi olmasin)
    ama FD'ye YENI bir kapanis grubu eklenirse bu test kirilir ve ekleyen
    kisiyi "bu anahtar deftere girecek mi" sorusuna zorlar.
    """
    from odds_sim import football_data_uk as fd

    beklenen = ({b for b, _ in fd.TOTALS_CLOSING_COLUMNS.values()}
                | {b for b, _ in fd.CLOSING_1X2_COLUMNS.values()}
                | {b for b, _ in fd.CLOSING_1X2_PINNACLE_COLUMNS.values()})
    assert set(roi.KAPANIS_BUROLARI) == beklenen
    # erken (C'siz) set ASLA suzulmemeli — defterin fiyat evreni odur
    erken = {b for b, _ in fd.ODDS_COLUMNS.values()}
    assert not (erken & set(roi.KAPANIS_BUROLARI))

    # BOLUNME (partition) IDDIASI — asil kilit bu. Yukaridaki assert uc haritayi
    # ADIYLA sayar, yani ORAN_GRUPLARI'ye DORDUNCU bir grup eklenirse sessizce
    # yesil kalirdi; bu hatanin ILK dogus mekanizmasi tam olarak oydu
    # (CLOSING_1X2_COLUMNS 2026-09-06'da eklendi, roi tarafi guncellenmedi,
    # hicbir sey kirilmadi). ORAN_GRUPLARI ingest dongusunun TEK kaynagidir:
    # 'closing' bolumune yazilan her buro adi ya pre-closing'dir ya DISLANIR;
    # ucuncu bir sinif olamaz.
    yazilan = {b for _m, kolonlar in fd.ORAN_GRUPLARI
               for b, _o in kolonlar.values()}
    siniflandirilmis = erken | set(roi.DEFTER_DISI_BUROLAR)
    assert yazilan == siniflandirilmis, (
        "FD 'closing' bolumune siniflandirilmamis buro adi yaziyor: "
        f"{yazilan - siniflandirilmis}")
    # UC SINIF BIRBIRINDEN AYRIK olmali: tuketilen pre-closing / kapanis /
    # bekleyen. Ayni ad iki sinifta olursa "dislaniyor mu" sorusu okuyana
    # gore degisir.
    assert not (set(roi.KAPANIS_BUROLARI) & set(roi.BEKLEYEN_BUROLAR))
    assert not (erken & set(roi.BEKLEYEN_BUROLAR))
    # Bekleyen aile FD'nin C'siz haritalarindan gelir ve `c` ile BITMEZ
    bekleyen_fd = ({b for b, _ in fd.PRECLOSING_1X2_COLUMNS.values()}
                   | {b for b, _ in fd.PRECLOSING_TOTALS_COLUMNS.values()})
    assert set(roi.BEKLEYEN_BUROLAR) == bekleyen_fd
    assert not any(b.endswith("c") for b in roi.BEKLEYEN_BUROLAR)

    # Defterin BAHIS fiyati `max`tir ve o ad FD'den degil ext_odds'tan gelir;
    # muhafiz onu da kapsamali, yoksa tezin dayandigi anahtar kilidin DISINDA
    # kalir (ext_odds yeni bir ad yazarsa sessizce siniflandirilmamis olur).
    from odds_sim import ext_odds

    ext_adlar = {b for b, _m, _o in ext_odds.ODDS_MAP.values()}
    assert not (ext_adlar & set(roi.KAPANIS_BUROLARI))
    assert "max" in ext_adlar


def _kapanis_yaz(conn, mid, book, market, fiyatlar):
    # uretimin yazdigi yolun KENDISI (db.insert_odds); ham SQL kopyalanirsa
    # sema teste gomulur ve kisit ihlali sessizce yutulur
    from odds_sim import db

    for outcome, price in fiyatlar.items():
        db.insert_odds(conn, mid, book, market, outcome, price, "closing")


def _kapanisli_mac(conn, gun="2025-01-05", takimlar=("A", "B")):
    from odds_sim import db

    mid = db.upsert_match(conn, league="TT", season="2425",
                          match_date=gun, home_team=takimlar[0],
                          away_team=takimlar[1], fthg=1, ftag=0, ftr="H",
                          status="finished", source="test")
    _kapanis_yaz(conn, mid, "bet365", "1x2", {"H": 2.00, "D": 3.60, "A": 4.00})
    _kapanis_yaz(conn, mid, "max", "1x2", {"H": 2.05, "D": 3.70, "A": 4.10})
    # GERCEK KAPANIS satirlari: her uc sonucta da pre-closing'in USTUNDE
    _kapanis_yaz(conn, mid, "maxc", "1x2", {"H": 2.60, "D": 4.20, "A": 4.80})
    _kapanis_yaz(conn, mid, "b365c", "1x2", {"H": 2.50, "D": 4.10, "A": 4.70})
    # TOTALS da sinanir: olculen etkinin DAHA BUYUK oldugu eksen orasi
    # (%37,8 vs %33,2) ve `market == "1x2"` diye daralmis bir suzgec yalniz
    # burada yakalanir
    _kapanis_yaz(conn, mid, "bet365", "totals",
                 {"over2.5": 1.90, "under2.5": 1.90})
    _kapanis_yaz(conn, mid, "avgc", "totals",
                 {"over2.5": 2.30, "under2.5": 2.10})
    # BEKLEYEN aile (Adim 0): pre-closing ama K1'e kadar tuketilmez.
    # Fiyatlari bilerek tuketilenlerin USTUNDE — suzgec kalkarsa en iyi
    # fiyati ELE GECIRIRLER ve test kirilir.
    _kapanis_yaz(conn, mid, "maxfd", "1x2", {"H": 2.40, "D": 4.00, "A": 4.50})
    _kapanis_yaz(conn, mid, "avgfd", "totals",
                 {"over2.5": 2.20, "under2.5": 2.05})
    conn.commit()
    return mid


def test_load_closing_kapanis_anahtarlarini_dislar(conn):
    mid = _kapanisli_mac(conn)
    yuk = roi._load_closing(conn, "TT")
    burolar = set(yuk[mid]["1x2"])
    assert burolar == {"bet365", "max"}, burolar
    assert not (burolar & set(roi.DEFTER_DISI_BUROLAR))
    # totals dali da suzulmeli (market bazli daralmaya karsi)
    assert set(yuk[mid]["totals"]) == {"bet365"}, yuk[mid]["totals"]


def test_yalniz_kapanis_anahtarli_mac_defter_evreninden_DUSER(conn):
    """Yalniz c'li satiri olan mac `_load_closing` ciktisinda HIC olmamali.

    run_roi_backtest o maci `mid not in closing` ile tumden atlar — yani
    suzgec fiyati degistirmekle kalmaz, evreni de daraltir. Davranis
    FAIL-CLOSED ve kasitlidir; kilitsiz birakilirsa ileride "bos sozluk
    yerine kismi sozluk" gibi bir refactor sessizce evreni geri acar.
    """
    from odds_sim import db

    mid = db.upsert_match(conn, league="TT", season="2425",
                          match_date="2025-01-06", home_team="C",
                          away_team="D", fthg=0, ftag=0, ftr="D",
                          status="finished", source="test")
    _kapanis_yaz(conn, mid, "maxc", "1x2", {"H": 2.60, "D": 4.20, "A": 4.80})
    conn.commit()
    assert mid not in roi._load_closing(conn, "TT")


def test_kapanis_anahtari_en_iyi_fiyati_ELE_GECIRMEZ(conn):
    """Suzgec kalkarsa bu test kirilir: fiyat 2.05 degil 2.60 secilirdi.

    Sizintinin defterdeki gorunumu tam olarak buydu — p_market
    (`bet365` = pre-closing) yerinde kalirken bahis fiyati kapanisa
    ziplayinca EV sisiyor.
    """
    mid = _kapanisli_mac(conn)
    yuk = roi._load_closing(conn, "TT")
    preds = {"1x2": {"H": 0.60, "D": 0.22, "A": 0.18}}
    bets = roi._bets_for_match(preds, yuk[mid], devig="shin")
    h = [b for b in bets if b["outcome"] == "H"]
    assert h, "H bahsi uretilmeliydi"
    assert (h[0]["bookmaker"], h[0]["price"]) == ("max", 2.05)
    assert h[0]["price_b365"] == 2.00  # piyasa referansi pre-closing kalir
    assert all(b["bookmaker"] not in roi.KAPANIS_BUROLARI for b in bets)
    # HAVUZ BUYUME EKSENI: suzgec kalkinca yalniz H'nin fiyati zipmaz,
    # D de EV esigini gecip bahse doner — roi.py'deki "ALT SINIR" serhinin
    # birim-test karsiligi (1x2'de tek bahis, totals'ta hic)
    assert [b["outcome"] for b in bets] == ["H"], bets


def test_single_pick_per_match_ev_max():
    # canli kupon havuzu kurali: mac basina EV yuksek TEK secim
    df = pd.DataFrame([
        {"match_id": 1, "ev": 0.05, "market": "1x2"},
        {"match_id": 1, "ev": 0.09, "market": "totals"},
        {"match_id": 2, "ev": 0.03, "market": "1x2"},
    ])
    t = roi.single_pick_per_match(df)
    assert len(t) == 2
    assert t.loc[t["match_id"] == 1, "market"].iloc[0] == "totals"


def test_merge_run_cogaltmaz_ve_yeni_semayi_tutar():
    # ayni donem yeniden kosulunca satirlar cogalmaz (3. dis inceleme);
    # keep='last' eski NaN'li satiri yeni semali satirla degistirir
    keys = ["league", "date", "market", "outcome", "price", "p_est"]
    eski = pd.DataFrame([{"league": "E0", "date": "2024-01-06",
                          "market": "1x2", "outcome": "H", "price": 1.8,
                          "p_est": 0.6, "match_id": np.nan, "run_id": "r1"}])
    yeni = eski.assign(match_id=41, run_id="r2")
    m = roi.merge_run(eski, yeni, keys)
    assert len(m) == 1
    assert m["match_id"].iloc[0] == 41 and m["run_id"].iloc[0] == "r2"
    assert roi.merge_run(None, yeni, keys).equals(yeni)


def test_stable_merge_yeniden_kosu_cogaltmaz():
    # Y-04 kapanisi: olay kimligi variant+mac+market+sonuc(+devig) — price/
    # p_est degisse de (model guncellemesi) ayni olay COGALMAZ, yenisi ezer
    eski = pd.DataFrame([{"variant": "A", "league": "E0", "devig": "shin",
                          "date": "2024-01-06", "match_id": 41, "market": "1x2",
                          "outcome": "H", "price": 1.80, "p_est": 0.60,
                          "run_id": "r1"}])
    yeni = eski.assign(price=1.84, p_est=0.61, run_id="r2")
    m = roi.stable_merge(eski, yeni, roi.STABLE_RESULT_KEYS)
    assert len(m) == 1
    assert m["price"].iloc[0] == 1.84 and m["run_id"].iloc[0] == "r2"


def test_stable_merge_varyantlar_ayrisir():
    # ayni olay A ve harman varyantlarinda AYRI satirlardir
    a = pd.DataFrame([{"variant": "A", "league": "E0", "devig": "shin",
                       "date": "2024-01-06", "match_id": 41, "market": "1x2",
                       "outcome": "H", "price": 1.80}])
    h = a.assign(variant="harman0.5", price=1.82)
    m = roi.stable_merge(a, h, roi.STABLE_RESULT_KEYS)
    assert len(m) == 2
    assert set(m["variant"]) == {"A", "harman0.5"}


def test_stable_merge_eski_matchidsiz_satirlar_cokmez():
    # eski kayitlarda match_id yok: ayni gun iki farkli macin ayni market/
    # sonuc olayi tek anahtara COKMEMELI (nobetci kimlik); variant'siz eski
    # satirlar A varsayilir ve yeni kosuyla tekillesmez
    eski = pd.DataFrame([
        {"league": "E0", "devig": "shin", "date": "2024-01-06",
         "market": "1x2", "outcome": "H", "price": 1.80},
        {"league": "E0", "devig": "shin", "date": "2024-01-06",
         "market": "1x2", "outcome": "H", "price": 2.10},
    ])
    yeni = pd.DataFrame([{"variant": "A", "league": "E0", "devig": "shin",
                          "date": "2024-01-06", "match_id": 41,
                          "market": "1x2", "outcome": "H", "price": 1.84}])
    m = roi.stable_merge(eski, yeni, roi.STABLE_RESULT_KEYS)
    assert len(m) == 3
    assert (m["variant"] == "A").all()


def test_run_roi_backtest_harman_variant_ve_w(conn):
    # sinav yolu: harman kosusu calib/bahis kayitlarina variant + w yazar,
    # xG'li egitim penceresi esik ustundeyse w > 0 gorulur
    import numpy as np

    from odds_sim import backtest, db

    rng = np.random.default_rng(11)
    teams = [f"K{i:02d}" for i in range(12)]
    guc = dict(zip(teams, np.linspace(1.5, 0.7, len(teams))))
    for season, yil in (("2223", 2022), ("2324", 2023), ("2425", 2024)):
        day = pd.Timestamp(f"{yil}-08-01")
        ciftler = [(h, a) for i, h in enumerate(teams) for a in teams[i + 1:]]
        for h, a in ciftler + [(a, h) for h, a in ciftler]:  # cift devre
                lh, la = 1.3 * guc[h] / guc[a], 0.9 * guc[a] / guc[h]
                hg, ag = int(rng.poisson(lh)), int(rng.poisson(la))
                ftr = "H" if hg > ag else ("A" if ag > hg else "D")
                mid = db.upsert_match(
                    conn, league="TT", season=season,
                    match_date=day.strftime("%Y-%m-%d"), home_team=h,
                    away_team=a, fthg=hg, ftag=ag, ftr=ftr,
                    status="finished", source="test")
                conn.execute(
                    "UPDATE matches SET xg_h=?, xg_a=?, xg_source='understat' "
                    "WHERE id=?",
                    (max(0.05, lh + rng.normal(0, 0.1)),
                     max(0.05, la + rng.normal(0, 0.1)), mid))
                if season == "2425":  # test sezonuna kapanis orani
                    for book, kat in (("bet365", 1.0), ("max", 1.02)):
                        for market, oc, price in (
                                ("1x2", "H", 2.10), ("1x2", "D", 3.40),
                                ("1x2", "A", 3.60),
                                ("totals", "over2.5", 1.95),
                                ("totals", "under2.5", 1.95)):
                            conn.execute(
                                """INSERT OR IGNORE INTO odds
                                   (match_id, bookmaker, market, outcome,
                                    price, fetched_at)
                                   VALUES (?, ?, ?, ?, ?, 'closing')""",
                                (mid, book, market, oc, round(price * kat, 2)))
                day += pd.Timedelta(hours=10)
    conn.commit()

    goals_df = backtest.load_league(conn, "TT")
    records, calib = roi.run_roi_backtest(conn, goals_df, "TT",
                                          retrain_days=10_000,
                                          blend_alpha=0.5)
    assert not calib.empty
    assert (calib["variant"] == "harman0.5").all()
    assert (calib["w"] > 0).any()  # 264 xG'li egitim maci esigin ustunde
    if not records.empty:
        assert (records["variant"] == "harman0.5").all()
        assert {"w"}.issubset(records.columns)


def test_run_roi_backtest_model_factory_kancasi(conn):
    # A1 state-space sinavi kancasi (8. dis belge, 2026-08-21): factory
    # taban modeli kurar, variant etiketi factory.label'dan okunur; baska
    # taban degisikligiyle (fixture/prior/blend_alpha) BIRLESMEZ — tek ana
    # mekanizma kurali. Varsayilan (factory=None) yolun degismedigini
    # mevcut testler kilitliyor.
    from odds_sim import backtest, db
    from odds_sim.model import DixonColes

    rng = np.random.default_rng(7)
    teams = [f"F{i}" for i in range(8)]
    for season, yil in (("2223", 2022), ("2324", 2023), ("2425", 2024)):
        day = pd.Timestamp(f"{yil}-08-01")
        for i, h in enumerate(teams):
            for a in teams[i + 1:]:
                hg, ag = int(rng.poisson(1.4)), int(rng.poisson(1.1))
                ftr = "H" if hg > ag else ("A" if ag > hg else "D")
                mid = db.upsert_match(
                    conn, league="TT2", season=season,
                    match_date=day.strftime("%Y-%m-%d"), home_team=h,
                    away_team=a, fthg=hg, ftag=ag, ftr=ftr,
                    status="finished", source="test")
                if season == "2425":
                    for market, oc, price in (
                            ("1x2", "H", 2.10), ("1x2", "D", 3.40),
                            ("1x2", "A", 3.60),
                            ("totals", "over2.5", 1.95),
                            ("totals", "under2.5", 1.95)):
                        conn.execute(
                            """INSERT OR IGNORE INTO odds
                               (match_id, bookmaker, market, outcome,
                                price, fetched_at)
                               VALUES (?, ?, ?, ?, ?, 'closing')""",
                            (mid, "bet365", market, oc, price))
                day += pd.Timedelta(hours=10)
    conn.commit()
    goals_df = backtest.load_league(conn, "TT2")

    cagri = []

    def factory(*, train, as_of, xi, league):
        cagri.append((len(train), league))
        return DixonColes(xi=xi).fit(train, as_of=as_of)

    factory.label = "A1-test"
    _, calib = roi.run_roi_backtest(conn, goals_df, "TT2",
                                    retrain_days=10_000,
                                    model_factory=factory)
    assert cagri and cagri[0][1] == "TT2"
    assert not calib.empty
    assert (calib["variant"] == "A1-test").all()
    with pytest.raises(ValueError):
        roi.run_roi_backtest(conn, goals_df, "TT2",
                             model_factory=factory, blend_alpha=0.5)
    with pytest.raises(ValueError):
        roi.run_roi_backtest(conn, goals_df, "TT2",
                             model_factory=factory, prior={"kappa": 1.0})


def test_apply_gates_structural():
    df = pd.DataFrame([
        _rec(),                                        # gecer
        _rec(devig="proportional"),                    # shin degil: elenir
        _rec(price=2.50, price_b365=2.40),             # 1x2 oran tavani: elenir
        _rec(market="totals", league="SP1", price=2.40, price_b365=2.30),  # gecer
        _rec(market="totals", league="E0", price=2.40, price_b365=2.30),   # lig disi
        _rec(market="totals", league="SP1", price=2.80, price_b365=2.70),  # oran tavani
    ])
    gated = roi.apply_gates(df)
    assert len(gated) == 2
    assert set(gated["market"]) == {"1x2", "totals"}


def test_scenario_frame_reprices_and_drops():
    # max fiyatta EV %8 ile acilan bahis, Bet365 fiyatinda EV negatife
    # dustugu icin o senaryoda ACILMAMALI
    df = pd.DataFrame([
        _rec(price=1.80, price_b365=1.62, p_est=0.60),  # b365: ev=-0.028 -> dusur
        _rec(price=1.90, price_b365=1.86, p_est=0.56),  # b365: ev=+0.042 -> kalir
    ])
    gated = roi.apply_gates(df)
    base = roi.scenario_frame(gated, gated["price"])
    b365 = roi.scenario_frame(gated, gated["price_b365"])
    assert len(base) == 2
    assert len(b365) == 1
    # kalan bahsin kar/zarari ve payi efektif fiyattan hesaplanmali
    assert b365["pnl_eff"].iloc[0] == pytest.approx(0.86)
    assert (b365["stake_eff"] <= roi.KELLY_CAP + 1e-12).all()


def test_scenario_frame_applies_ev_cap():
    # EV tavani (%15) senaryo fiyatindan uygulanir: asiri ayrisan secim dusur
    df = pd.DataFrame([_rec(price=1.95, price_b365=1.95, p_est=0.65)])  # ev=%26.75
    gated = roi.apply_gates(df)
    assert len(roi.scenario_frame(gated, gated["price"])) == 0


def test_risk_metrics_mdd_and_growth():
    frame = pd.DataFrame({
        "date": [pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-08")],
        "stake_eff": [0.025, 0.025],
        "pnl_eff": [1.0, -1.0],  # once kazanc, sonra kayip
    })
    risk = roi.risk_metrics(frame)
    assert risk["n"] == 2
    # kasa: 1.0 -> 1.025 -> 1.025*0.975; MDD son gunun dususu
    assert risk["buyume"] == pytest.approx(1.025 * 0.975 - 1)
    assert risk["mdd"] == pytest.approx(-0.025)


def _calib(league, model_good, n=40):
    # kazanan/kaybeden donusumlu maclar; piyasa hep 0.5 der, iyi model dogru
    # yone 0.8 olasilik verir, kotu model ters yone
    rows = []
    for i in range(n):
        won = i % 2 == 0
        p_model = (0.8 if won else 0.2) if model_good else (0.2 if won else 0.8)
        rows.append({"league": league, "date": "2024-01-01", "market": "totals",
                     "p_model": p_model, "p_market": 0.5, "won": won})
    return rows


def test_league_skill_sign():
    calib = pd.DataFrame(_calib("IYI", True) + _calib("KOTU", False))
    table = roi.league_skill_table(calib).set_index("league")
    assert table.loc["IYI", "skill"] > 0    # blend piyasayi yener
    assert table.loc["KOTU", "skill"] < 0   # model piyasayi bozar


def test_recommended_totals_leagues_two_criteria():
    # A: skill+ ve ROI+ -> onerilir; B: skill+ ama ROI- -> dislanir;
    # C: ROI+ ama skill- -> dislanir
    calib = pd.DataFrame(_calib("A", True) + _calib("B", True)
                         + _calib("C", False))
    def bet(league, won):
        return {"league": league, "devig": "shin", "market": "totals",
                "price": 2.0, "ev": 0.05, "stake_kelly": 0.02,
                "pnl_flat": 1.0 if won else -1.0}
    records = pd.DataFrame(
        [bet("A", True), bet("A", True), bet("A", False)]      # ROI +
        + [bet("B", False), bet("B", False)]                   # ROI -
        + [bet("C", True), bet("C", True)])                    # ROI +
    assert roi.recommended_totals_leagues(records, calib) == {"A"}


# ---- Y-09: lig kapisi istatistik disiplini (2026-07-31) --------------------

def test_holm_duzeltme():
    duz = roi._holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert duz["a"] == pytest.approx(0.03)   # 3 * 0.01
    assert duz["c"] == pytest.approx(0.06)   # 2 * 0.03
    assert duz["b"] == pytest.approx(0.06)   # 1 * 0.04 -> monotonluk 0.06
    assert roi._holm({"tek": 0.02}) == {"tek": pytest.approx(0.02)}


def test_gun_kumeli_oran_gun_duzeyinde_orneklenir():
    # Iki gun: (+1/1) ve (-1/1). Gun-kumeli yeniden orneklemede istatistik
    # yalniz {-1, 0, +1} olabilir (AA/AB/BB); satir duzeyi karisim baska
    # deger uretirdi — kumeleme semantigi burada kilitli.
    rng = np.random.default_rng(0)
    orn = roi._gun_kumeli_oran(np.array([1.0, -1.0]), np.array([1.0, 1.0]),
                               rng, 500)
    assert set(np.unique(orn)) <= {-1.0, 0.0, 1.0}
    assert len(set(np.unique(orn))) == 3  # ucu de gorulmeli (500 cekiliste)


def test_gun_kumeli_oran_agirlikli_havuzlama():
    # Paydasi FARKLI iki gun: istatistik ileri_donem_sinavi.py concat kalibi
    # gibi ratio-of-sums'tir — AA=4/8=0.5, AB=1/5=0.2, BB=-2/2=-1. Gun-orani-
    # ortalamasi (mean-of-ratios) AB'de -0.25 verirdi; esit-gun-boylu diger
    # fiksturlerin goremedigi bu "sadelestirme" burada kilitli (inceleme).
    rng = np.random.default_rng(0)
    orn = roi._gun_kumeli_oran(np.array([2.0, -1.0]), np.array([4.0, 1.0]),
                               rng, 500)
    assert set(np.round(np.unique(orn), 10)) == {0.5, 0.2, -1.0}


def test_iut_holm_iki_ayri_aileden_daha_siki():
    # Capraz sinir vakasi: iki ligin biri skill'de digeri ROI'de 0.04 tasir.
    # Iki AYRI ailede Holm ikisini de gecirirdi (her ailede 0.001x2=0.002 ve
    # 0.04x1=0.04 < 0.05); IUT p=max ile tek ailede 0.04x2=0.08 -> ikisi de
    # KALIR. Tablo geneli FWER %5 garantisinin arastirilabilir kaniti.
    q = roi._iut_holm({"A": 0.04, "B": 0.001}, {"A": 0.001, "B": 0.04})
    assert q["A"] == pytest.approx(0.08)
    assert q["B"] == pytest.approx(0.08)


def _y09_gunler(n_gun):
    return [f"2024-{1 + d // 28:02d}-{1 + d % 28:02d}" for d in range(n_gun)]


def _y09_calib(league, n_gun, mac_gunde, p_dogru):
    # piyasa 0.5; model dogru yone p_dogru verir -> her mac ayni pozitif
    # (p_dogru > 0.5) skill katkisi tasir (deterministik)
    rows = []
    for d, date in enumerate(_y09_gunler(n_gun)):
        for i in range(mac_gunde):
            won = (d + i) % 2 == 0
            rows.append({"league": league, "date": date, "market": "totals",
                         "p_model": p_dogru if won else 1 - p_dogru,
                         "p_market": 0.5, "won": won})
    return rows


def _y09_bahisler(league, gun_sonuclari, bahis_gunde=10, price=2.0):
    # gun_sonuclari: gun basina True (gunun tum bahisleri kazanir) / False —
    # gun ici tam korelasyon: kumeli bootstrap'in olctugu gercek belirsizlik
    rows = []
    for won, date in zip(gun_sonuclari, _y09_gunler(len(gun_sonuclari))):
        for _ in range(bahis_gunde):
            rows.append({"league": league, "devig": "shin",
                         "market": "totals", "date": date, "price": price,
                         "ev": 0.05, "stake_kelly": 0.02,
                         "pnl_flat": (price - 1.0) if won else -1.0})
    return rows


def test_gate_gecer_kalir_ve_veri_yetersiz():
    # GUCLU: 20 gun, hepsi kazancli (gun-kumeli dagilim tamamen pozitif),
    # skill deterministik pozitif -> GECER. SANSLI-KUCUK: ayni ROI profili
    # ama 5 gun / 50 bahis -> esikler onu teste HIC sokmaz (VERI-YETERSIZ;
    # p-avlamaya kapali on-kayitli dislama).
    calib = pd.DataFrame(_y09_calib("GUC", 15, 12, 0.7)     # 180 mac
                         + _y09_calib("SAN", 15, 12, 0.7))
    records = pd.DataFrame(_y09_bahisler("GUC", [True] * 20)
                           + _y09_bahisler("SAN", [True] * 5))
    tablo = roi.league_gate_table(records, calib).set_index("league")
    assert tablo.loc["GUC", "karar"] == "GECER"
    assert tablo.loc["GUC", "roi_alt"] > 0
    assert tablo.loc["SAN", "karar"] == "VERI-YETERSIZ"
    assert np.isnan(tablo.loc["SAN", "roi_p"])


def test_gate_iki_aile_birden_gerekir():
    # Skill deterministik pozitif AMA ROI gurultulu (7 kazancli / 5 kayipli
    # gun, gun ici tam korelasyon): nokta ROI pozitif olsa da gun-kumeli
    # belirsizlik buyuk -> KALIR. Nokta tahmini olsaydi gecerdi — Y-09'un
    # kapattigi acik tam buydu.
    calib = pd.DataFrame(_y09_calib("ORT", 15, 12, 0.7))
    records = pd.DataFrame(
        _y09_bahisler("ORT", [True] * 7 + [False] * 5))
    tablo = roi.league_gate_table(records, calib).set_index("league")
    assert tablo.loc["ORT", "roi_kelly"] > 0        # nokta tahmini pozitif
    assert tablo.loc["ORT", "karar"] == "KALIR"     # disiplin gecirtmez


def test_gate_deterministik_ve_girdi_sirasindan_bagimsiz():
    calib_a = _y09_calib("A1", 15, 12, 0.7)
    calib_b = _y09_calib("B1", 15, 12, 0.65)
    rec_a = _y09_bahisler("A1", [True] * 20)
    rec_b = _y09_bahisler("B1", [True] * 15 + [False] * 5)
    t1 = roi.league_gate_table(pd.DataFrame(rec_a + rec_b),
                               pd.DataFrame(calib_a + calib_b))
    t2 = roi.league_gate_table(pd.DataFrame(rec_b + rec_a),
                               pd.DataFrame(calib_b + calib_a))
    pd.testing.assert_frame_equal(t1, t2)  # tohum lig adindan turetilir


def test_nb_dispersion_recovery():
    # NB uretilmis veride MLE, gercek sacilimi yaklasik bulmali
    rng = np.random.default_rng(0)
    mu = rng.uniform(2.0, 3.2, 4000)
    r_true = 3.0
    goals = rng.negative_binomial(r_true, r_true / (r_true + mu))
    assert 2.0 < roi._fit_nb_dispersion(mu, goals) < 4.5


def test_nb_dispersion_poisson_data_finds_none():
    # saf Poisson veride sacilim bulunmamali: r ust sinira kosar (Poisson limiti)
    rng = np.random.default_rng(0)
    mu = np.full(4000, 2.6)
    goals = rng.poisson(mu)
    assert roi._fit_nb_dispersion(mu, goals) > 100


def test_nb_overlay_beats_poisson_on_overdispersed_data():
    from scipy.stats import poisson

    rng = np.random.default_rng(1)
    n = 1200
    mu = rng.uniform(2.0, 3.2, n)
    r_true = 2.5
    goals = rng.negative_binomial(r_true, r_true / (r_true + mu))
    calib = pd.DataFrame({
        "league": "SENTETIK", "market": "totals",
        "date": pd.date_range("2023-01-01", periods=n, freq="D").strftime("%Y-%m-%d"),
        "p_model": 1 - poisson.cdf(2, mu),  # Poisson varsayimli model
        "p_market": 0.5, "won": goals >= 3, "mu": mu, "goals": goals,
    })
    table = roi.nb_overlay_table(calib)
    toplam = table[table["league"] == "TOPLAM"].iloc[0]
    assert toplam["fark"] > 0  # NB overlay Poisson'u yenmeli


def test_risk_metrics_scale_and_brake_soften_drawdown():
    # 20 ardil kayip: pay olcegi ve fren MDD'yi sigalastirmali
    frame = pd.DataFrame({
        "date": pd.date_range("2024-01-01", periods=20, freq="D"),
        "stake_eff": 0.025, "pnl_eff": -1.0,
    })
    plain = roi.risk_metrics(frame)
    half = roi.risk_metrics(frame, stake_scale=0.5)
    braked = roi.risk_metrics(frame, brake=(0.15, 0.5))
    assert half["mdd"] > plain["mdd"]      # daha az negatif
    assert braked["mdd"] > plain["mdd"]
    # fren yalnizca esik asilinca devreye girer: ilk gunler tam pay
    assert braked["mdd"] < half["mdd"]


def test_zip_pi_recovery_and_null():
    rng = np.random.default_rng(2)
    mu = rng.uniform(2.0, 3.2, 4000)
    # %8 "kilit mac" enjekte edilmis veri: pi geri bulunmali
    goals = np.where(rng.random(4000) < 0.08, 0, rng.poisson(mu))
    assert 0.05 < roi._fit_zip_pi(mu, goals) < 0.12
    # saf Poisson veride sisirme bulunmamali
    assert roi._fit_zip_pi(mu, rng.poisson(mu)) < 0.02


def _alpha_calib(model_informed):
    # 800 gunluk sentetik alt/ust serisi: gercek olasilik piyasada (veya
    # modelde); diger kaynak bilgisiz sabit 0.5
    rng = np.random.default_rng(3)
    n = 800
    p_true = rng.uniform(0.35, 0.65, n)
    won = rng.random(n) < p_true
    return pd.DataFrame({
        "league": "S", "market": "totals", "outcome": "over2.5",
        "date": pd.date_range("2023-01-01", periods=n, freq="D").strftime("%Y-%m-%d"),
        "p_model": p_true if model_informed else 0.5,
        "p_market": 0.5 if model_informed else p_true,
        "won": won, "mu": 2.6, "goals": 3,
    })


def test_alpha_table_learns_direction():
    # piyasa bilgili -> alfa dusuk secilmeli ve 0.5'i yenmeli
    t_market = roi.alpha_table(_alpha_calib(False)).iloc[0]
    assert t_market["fark"] > 0 and t_market["alpha_med"] <= 0.3
    # model bilgili -> alfa yuksek secilmeli
    t_model = roi.alpha_table(_alpha_calib(True)).iloc[0]
    assert t_model["fark"] > 0 and t_model["alpha_med"] >= 0.7


def test_ev_bucket_table_counts():
    df = pd.DataFrame([
        _rec(p_est=0.58, price=1.80),   # ev %4.4  -> 2-5%
        _rec(p_est=0.60, price=1.80),   # ev %8    -> 8-12%
        _rec(p_est=0.70, price=1.80),   # ev %26   -> 20%+
    ])
    table = roi.ev_bucket_table(roi.apply_gates(df))
    by = dict(zip(table["dilim"].astype(str), table["bahis"]))
    assert by["2-5%"] == 1 and by["8-12%"] == 1 and by["20%+"] == 1


# --- ANA METRIK: nokta tahmini + gun-kumeli aralik (7. inceleme, 2026-08-18)


def _ana_metrik_defteri():
    """Aktif ligde, iki ayagi ayni maca dusen kucuk bir kapili defter.

    Fiyatlar 2.00 tavaninin altinda, EV'ler pencerede; bir ayagin EV'si
    SLIP SONRASI esigin altina duser (ucuncu satirin ayirt edici vakasi).
    """
    rows = []
    for i in range(12):
        gun = f"2024-01-{i + 1:02d}"
        # ayni macin iki secimi: tekillestirme gorunumunun konusu
        rows.append(_rec(league="E0", date=gun, price=1.90, p_est=0.58,
                         won=(i % 2 == 0), stake=0.02))
        rows.append(_rec(league="E0", date=gun, price=1.80, p_est=0.60,
                         won=(i % 3 == 0), stake=0.02))
        # EV'si tam esigin ustunde: %1 slip onu esigin ALTINA dusurur
        rows.append(_rec(league="E0", date=gun, price=1.70, p_est=0.6005,
                         won=(i % 2 == 1), stake=0.01))
    df = pd.DataFrame(rows)
    df["match_id"] = np.repeat(np.arange(12), 3) * 10 + [0, 0, 1] * 12
    return df


def test_headline_metric_table_aralik_nokta_tahminini_KAPSAR():
    """Aralik nokta tahminini iceren, gun-kumeli ve DETERMINISTIK olmali."""
    t = roi.headline_metric_table(_ana_metrik_defteri(), 0.01)
    assert len(t) == 3, "uc satir beklenir (tam akis / tek secim / EV slipli)"
    for r in t.itertuples():
        assert r.duz_alt <= r.duz <= r.duz_ust, f"{r.ad}: duz aralik disinda"
        assert r.kelly_alt <= r.kelly <= r.kelly_ust, f"{r.ad}: kelly disinda"
        assert r.gun > 0 and r.n > 0
    # tohumlu: ikinci kosum birebir ayni
    t2 = roi.headline_metric_table(_ana_metrik_defteri(), 0.01)
    pd.testing.assert_frame_equal(t, t2)


def test_headline_metrik_UCUNCU_SATIR_EV_kapisini_SLIPLI_fiyattan_uygular():
    """Yayinlanan satir EV penceresini MAX fiyattan uygular, slip'i SONRA.

    7. bagimsiz inceleme turunda olculdu (kanonik defterde 1229 -> 1019
    ayak): slipli fiyatta EV'si esigin altina duesen ayaklar yayinlanan
    satirda hala sayiliyor, oysa canli akis (value.py) EV'yi tarama anindaki
    fiyattan hesaplar ve o ayaklari ACMAZ. Ucuncu satir bu farki gorunur
    kilar; kaybolursa metrik sessizce iyimser tarafa doner.
    """
    t = roi.headline_metric_table(_ana_metrik_defteri(), 0.01)
    yayin = t[t["ad"].str.contains("uretim GORUNUMU")].iloc[0]
    slipli = t[t["ad"].str.contains("EV slipli")].iloc[0]
    assert slipli.n < yayin.n, (
        "slipli fiyattan EV penceresi DAHA AZ ayak birakmali — "
        f"yayin {yayin.n}, slipli {slipli.n}")


def test_single_pick_per_match_EV_KOLONU_secilebilir():
    """Senaryo ayagi yeniden fiyatliyorsa secim de o EV'den yapilmali."""
    df = pd.DataFrame([
        {"match_id": 1, "ev": 0.09, "ev_eff": 0.02, "market": "1x2"},
        {"match_id": 1, "ev": 0.05, "ev_eff": 0.04, "market": "totals"},
    ])
    assert roi.single_pick_per_match(df)["market"].iloc[0] == "1x2"
    assert roi.single_pick_per_match(
        df, ev_col="ev_eff")["market"].iloc[0] == "totals"
