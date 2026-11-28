"""Butce simulasyonu: damitma kapilari, MC dagilimi, esik davranisi,
ay ici durum ve ay kapanis projeksiyonu."""

from datetime import datetime, timezone

import pandas as pd
import pytest

from odds_sim import butce, db



_AKIS_GEREKLI = pytest.mark.skipif(
    not butce.STREAM_PATH.exists(),
    reason="backtest_stream.csv acik kopyada yok (ucuncu taraf oran verisi); "
           "kendi backtest'inizden 'butce-sim --yenile' ile uretilir")


def _roi_row(**kw):
    base = {"league": "E0", "devig": "shin", "date": "2023-09-02",
            "market": "1x2", "outcome": "H", "price": 1.8, "price_b365": 1.75,
            "p_est": 0.6, "ev": 0.05, "stake_kelly": 0.02, "won": True,
            "pnl_flat": 0.8}
    return base | kw


def test_distill_uretim_kapilari(tmp_path):
    rows = [
        _roi_row(),                                        # girer; kelly8 = 0.01
        _roi_row(devig="prop"),                            # devig filtresi
        _roi_row(price=2.5, outcome="A"),                  # 1x2 fiyat kapisi
        _roi_row(market="totals", outcome="over2.5",
                 price=2.0),                               # E0 alt/ust kapisi
        _roi_row(league="SP1", market="totals",
                 outcome="over2.5", price=2.0),            # girer
        _roi_row(league="SP1", market="totals",
                 outcome="under2.5", price=2.0, ev=0.20),  # MAX_EV kapisi
        _roi_row(league="N1"),                             # aday lig: akis disi
        _roi_row(),                                        # tekillestirme
    ]
    src = tmp_path / "roi.csv"
    out = tmp_path / "stream.csv"
    pd.DataFrame(rows).to_csv(src, index=False)
    n = butce.distill(src, out)
    s = pd.read_csv(out)
    assert n == len(s) == 2
    assert s["kelly8"].tolist() == pytest.approx([0.01, 0.01])  # ceyrek/2
    assert set(s["month"]) == {"2023-09"}
    # kimlik kolonlari audit icin korunur (2. degerlendirici, 2026-07-24)
    assert list(s.columns) == ["month", "date", "league", "market", "outcome",
                               "kelly8", "price", "won"]
    assert set(s["league"]) == {"E0", "SP1"}  # N1 (aday) girmedi
    assert set(s["date"]) == {"2023-09-02"}  # mac gunu blok cekilisi icin


def test_distill_match_id_varsa_tasinir(tmp_path):
    # roi_results yeni semayla (v1.6.5+) uretilmisse match_id akista korunur
    rows = [_roi_row(match_id=41), _roi_row(match_id=42, date="2023-09-03")]
    src = tmp_path / "roi.csv"
    out = tmp_path / "stream.csv"
    pd.DataFrame(rows).to_csv(src, index=False)
    butce.distill(src, out)
    s = pd.read_csv(out)
    assert sorted(s["match_id"].tolist()) == [41, 42]


def test_distill_mac_basina_tek_secim(tmp_path):
    # Ayni macin 1x2 VE alt/ust secimi: canli kupon havuzu (coupon._pool)
    # yalnizca EV-max secimi oynar — simulasyon akisi da ayni kurala uyar
    # (3. dis inceleme, 2026-07-24: 1339 -> 1229 ayak)
    rows = [
        _roi_row(match_id=7, ev=0.05),
        _roi_row(match_id=7, league="SP1", market="totals",
                 outcome="over2.5", price=2.0, ev=0.09),
        _roi_row(match_id=8, date="2023-09-03"),
    ]
    src = tmp_path / "roi.csv"
    out = tmp_path / "stream.csv"
    pd.DataFrame(rows).to_csv(src, index=False)
    n = butce.distill(src, out)
    s = pd.read_csv(out)
    assert n == 2 and sorted(s["match_id"]) == [7, 8]
    assert s.loc[s["match_id"] == 7, "market"].iloc[0] == "totals"  # EV-max


def test_simulate_matchdays_mdd_baslangic_tepesini_sayar():
    # Hep kaybeden akis: 12 aylik yolun TAMAMI drawdown'dur — ilk gunun
    # kaybi da sayilir (3. dis inceleme; eski formul ilk gunu tepe sayip
    # bir gunluk kaybi MDD disinda birakirdi)
    s = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, False)] * 10)
    t = butce.simulate_matchdays(s, [4000], n_sims=50, seed=1)
    # gunluk kayip 10 ayak x 50 TL; 12 aylik yol = 12 gun => MDD tam -6000
    assert t.iloc[0]["mdd_medyan"] == pytest.approx(-6000.0)
    assert t.iloc[0]["sualti_medyan_ay"] == pytest.approx(12.0)


def _stream(rows):
    return pd.DataFrame(rows, columns=["month", "date", "kelly8", "price", "won"])


def test_simulate_hep_kazanan_akis():
    s = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, True)] * 20)
    table, sims = butce.simulate(s, [4000], n_sims=500)
    r = table.iloc[0]
    # tavan pay 4.000 TL'de tam 50 TL; hep kazanan akista zarar olasiligi 0
    assert (r["kapsam"], r["ort_bahis"]) == (1.0, 50.0)
    assert r["p_zarar"] == 0.0 and r["p5"] > 0
    assert 4000.0 in sims


def test_simulate_esik_alti_akis_yok():
    s = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, True)] * 20)
    table, sims = butce.simulate(s, [3000], n_sims=100)
    r = table.iloc[0]
    assert r["kapsam"] == 0.0 and pd.isna(r["p_zarar"])
    assert 3000.0 not in sims
    butce.print_table(table)  # NaN satiri cizdirme patlamamali


def test_simulate_kapsam_ve_determinizm():
    s = _stream([("2023-09", "2023-09-02", 0.0125, 1.9, True)] * 10
                + [("2023-10", "2023-10-07", 0.005, 1.9, False)] * 10)
    t1, _ = butce.simulate(s, [4000], n_sims=300, seed=11)
    t2, _ = butce.simulate(s, [4000], n_sims=300, seed=11)
    assert t1.iloc[0]["kapsam"] == 0.5           # 10/20 ayak 50 TL'ye yetisir
    assert t1.iloc[0]["ayak_ay"] == 5.0          # 10 oynanabilir / 2 ay
    assert t1.equals(t2)                          # ayni tohum, ayni tablo


def test_scenario_banks_mevcut_kasa_eklenir():
    banks = butce.scenario_banks(7000)
    assert 7000.0 in banks and banks == sorted(banks)
    assert butce.scenario_banks(0) == sorted(butce.LADDER)


@_AKIS_GEREKLI
def test_paket_akisi_gemide():
    # dagitimla sunucuya giden damitilmis akis: var, dolu, beklenen kolonlar
    s = butce.load_stream()
    for col in ("month", "date", "league", "market", "outcome",
                "kelly8", "price", "won"):
        assert col in s.columns
    assert set(s["league"]) <= set(butce.ACTIVE_LEAGUES)  # aday lig yok
    assert len(s) > 1000 and s["month"].nunique() >= 20
    assert s["date"].nunique() > 200  # mac gunu bloklari icin yeterli gun
    assert (s["kelly8"] <= 0.0125 + 1e-12).all()


def test_simulate_max_stake_kirpar():
    # 8.000 TL'de tavan pay 100 TL eder; platform max 60 -> 60'a kirpilir
    s = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, True)] * 20)
    t, _ = butce.simulate(s, [8000], n_sims=100, max_stake=60)
    assert t.iloc[0]["ort_bahis"] == 60.0
    # celiskili max < min: akis kapanir (dusuk tutar yasak degil ama min alti)
    t2, _ = butce.simulate(s, [8000], n_sims=100, max_stake=30)
    assert t2.iloc[0]["kapsam"] == 0.0


def test_simulate_matchdays_blok_ve_dayaniklilik():
    # tek gunluk hep kazanan akis: zarar yok, su alti suresi 0
    s = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, True)] * 10)
    t = butce.simulate_matchdays(s, [4000], n_sims=100)
    r = t.iloc[0]
    assert r["p_zarar"] == 0.0 and r["mdd_medyan"] == 0.0
    assert r["sualti_medyan_ay"] == 0.0
    # iki gun, biri toplu kayip gunu: blok cekilis gunun ayaklarini birlikte
    # tasir — tek ceklisin K/Z'si ya tumu kazanc ya tumu kayip olmali
    s2 = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, True)] * 5
                 + [("2023-09", "2023-09-09", 0.0125, 2.0, False)] * 5)
    t2 = butce.simulate_matchdays(s2, [4000], n_sims=400, seed=3)
    # ay = 2 mac gunu cekilisi; en kotu ay, kayip gununu (5 ayak x -50 TL
    # BIRLIKTE) iki kez cekmektir: -500. IID olsaydi en kotu ay yine -500
    # olurdu ama olasiligi (0.5^10) ihmal edilebilirdi; blokta 0.25 — P5
    # tam bu toplu kayip senaryosunu gorur (korelasyonun amaci bu).
    assert t2.iloc[0]["p5"] == pytest.approx(2 * -5 * 50.0)
    # determinizm
    t3 = butce.simulate_matchdays(s2, [4000], n_sims=400, seed=3)
    assert t2.equals(t3)


# ---- ay ici durum (Faz 3) ----

NOW = datetime(2026, 8, 10, 12, 0, tzinfo=timezone.utc)  # ay ortasi: yerel
# saat dilimi ne olursa olsun gun ayni ayda kalir (test makineden bagimsiz)


def _coupon(conn, created, status, price, stake_tl, leg_price=None):
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-15",
                          home_team=f"H{created}{status}{price}{stake_tl}",
                          away_team="X", source="test", status="scheduled")
    cur = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source, stake_share, stake_tl)
           VALUES (?, 'single', ?, 0.5, 0.05, ?, 'test', 0.01, ?)""",
        (created, price, status, stake_tl))
    conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome, price, prob)
           VALUES (?, ?, '1x2', 'H', ?, 0.5)""",
        (cur.lastrowid, mid, leg_price or price))
    conn.commit()


def test_month_status_defteri(conn):
    agu = "2026-08-10T00:00:00Z"
    _coupon(conn, agu, "won", 2.0, 80.0)     # +80; slip: 80*(1.98-1)=+78.4
    _coupon(conn, agu, "lost", 2.0, 50.0)    # -50
    _coupon(conn, agu, "open", 2.0, 70.0)    # acik risk 70
    _coupon(conn, agu, "lost", 2.0, 0.0)     # min alti — sayilir, K/Z'ye girmez
    _coupon(conn, "2026-07-01T00:00:00Z", "won", 2.0, 60.0)  # onceki ay: haric
    # Codex RISK-02 kabul testi: ONCEKI ayda acilmis, HALA acik kupon bu
    # ayin acik riskine DAHILDIR (ay defteri won/lost cohort'ta kalir).
    # Kasa katmansiz (stake NULL) acik kupon TL riskine girmez ama
    # open_n_all'da sayilir — Kuponlarim sayfasiyla ayni adet.
    _coupon(conn, "2026-07-20T00:00:00Z", "open", 2.0, 40.0)
    conn.execute("""INSERT INTO coupons (created_at, kind, total_price,
                                         win_prob, ev, status, source)
                    VALUES ('2026-07-25T00:00:00Z', 'single', 2.0, 0.5,
                            0.05, 'open', 'test')""")
    conn.commit()
    st = butce.month_status(conn, now=NOW, bank=6000)
    assert st["month"] == "2026-08"
    assert (st["won"], st["lost"], st["open_n"], st["skipped"]) == (1, 1, 2, 1)
    assert st["open_n_all"] == 3
    assert st["pnl"] == pytest.approx(30.0)
    assert st["pnl_slip"] == pytest.approx(78.4 - 50.0)
    assert st["open_risk"] == pytest.approx(70.0 + 40.0)
    assert 0.0 < st["remaining_frac"] < 1.0
    # firsat maliyeti: atlanan (min alti) SONUCLANMIS kupon, pay x kasa
    # sanal tutariyla olculur — kaybeden 0.01 x 6000 = -60 TL
    assert st["skipped_pnl"] == pytest.approx(-60.0)
    # kasa verilmezse sanal K/Z hesaplanmaz (0 kalir)
    assert butce.month_status(conn, now=NOW)["skipped_pnl"] == 0.0


def test_simulate_month_close_deterministik_uclar():
    s = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, True)] * 20)
    bitti = {"pnl": 100.0, "open_n": 0, "remaining_frac": 0.0}
    r = butce.simulate_month_close(s, 4000, bitti, n_sims=200)
    assert (r["p_zarar"], r["n_kalan"], r["medyan"]) == (0.0, 0, 100.0)
    ekside = {"pnl": -100.0, "open_n": 0, "remaining_frac": 0.0}
    assert butce.simulate_month_close(s, 4000, ekside, n_sims=200)["p_zarar"] == 1.0


def test_simulate_month_close_kalan_cekilis():
    # hep kazanan havuz: eksideki ay bile kalan cekilislerle artiya doner
    s = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, True)] * 20)
    st = {"pnl": -30.0, "open_n": 2, "remaining_frac": 0.5}
    r = butce.simulate_month_close(s, 4000, st, n_sims=200)
    assert r["n_kalan"] == 12                 # 2 acik + 20/ay * 0.5
    assert r["p_zarar"] == 0.0 and r["medyan"] > 0
    # akis kapali kasada (3k) kalan cekilis yapilamaz: sonuclanan neyse o
    r2 = butce.simulate_month_close(s, 3000, st, n_sims=200)
    assert (r2["n_kalan"], r2["p_zarar"], r2["medyan"]) == (0, 1.0, -30.0)


def test_month_status_ust_ay_siniri(conn):
    # O-07: yarim-acik aralik — gecmis ay raporu sonraki ayin kuponlarini
    # saymamali (eskiden yalniz alt sinir vardi; Agustos raporu Eylul
    # kaybini da topluyordu)
    from datetime import datetime, timezone

    for created, tl in (("2026-08-10T12:00:00Z", 100.0),
                        ("2026-09-02T12:00:00Z", 70.0)):
        conn.execute(
            """INSERT INTO coupons (created_at, kind, total_price, win_prob,
                                    ev, status, stake_tl, stake_share)
               VALUES (?, 'single', 2.0, 0.5, 0.05, 'lost', ?, 0.01)""",
            (created, tl))
    conn.commit()
    hz = butce.month_status(conn, now=datetime(2026, 8, 20, tzinfo=timezone.utc))
    assert hz["month"].startswith("2026-08")
    assert hz["lost"] == 1 and hz["staked"] == 100.0   # Eylul kuponu disarida
    assert hz["pnl"] == -100.0


# ---- senaryo tablosu durum etiketi (2026-07-27) ----------------------------
# Etiket YENI YARGI uretmez: olculen kapsami YAZILI esiklerle karsilastirir.

def test_flow_status_esik_alti_akis_kapali():
    metin, cip = butce.flow_status(3000, 0.99, esik=4000)
    assert metin == "Akış kapalı" and cip == "bad"


def test_flow_status_kapsam_cizgisi():
    esik = 4000
    dar = butce.flow_status(10000, butce.FLOW_COVERAGE_LINE - 0.01, esik)
    genis = butce.flow_status(10000, butce.FLOW_COVERAGE_LINE, esik)
    assert dar[0] == "Dar akış" and dar[1] == "warn"
    assert genis[0] == "Geniş akış"


def test_flow_status_kapsam_yoksa_bos():
    assert butce.flow_status(10000, float("nan"), 4000)[0] == ""
    assert butce.flow_status(10000, None, 4000)[0] == ""


def test_flow_status_guvenlik_ima_eden_etiket_yok():
    # DESIGN.md §13: garanti/kesinlik dili yasak — referanstaki
    # "Konforlu"/"Güçlü" etiketleri hicbir kasada uretilmemeli
    yasak = {"Konforlu", "Güçlü", "Güvenli"}
    for kasa in (2000, 4000, 10000, 60000):
        for kapsam in (0.0, 0.5, 0.9, 1.0):
            assert butce.flow_status(kasa, kapsam, 4000)[0] not in yasak


def test_scenario_slice_tek_anahtar():
    # Codex UI-02: satir ve histogram orneklemi AYNI kasadan gelir; biri
    # eksikse ikisi de None (yarim gorunum cizilmez)
    table = pd.DataFrame({"kasa": [10000.0, 16000.0], "p5": [-500.0, -700.0]})
    sims = {10000.0: [1.0], 16000.0: [2.0]}
    row, s = butce.scenario_slice(table, sims, 16000)
    assert row["kasa"] == 16000.0 and s == [2.0]
    assert butce.scenario_slice(table, {10000.0: [1.0]}, 16000) == (None, None)
    assert butce.scenario_slice(table, sims, 0) == (None, None)
    assert butce.scenario_slice(table, sims, None) == (None, None)


def test_acik_maruziyet_parity_butce_kuponlarim(conn):
    # Codex RISK-02 kalani (2. tur): Butce (month_status) ile Kuponlarim
    # (settle.report) ayni acik adet/riski gormeli — iki sayfa ayrisamaz
    from odds_sim import settle

    _coupon(conn, "2026-07-20T00:00:00Z", "open", 2.0, 40.0)   # onceki ay
    _coupon(conn, "2026-08-10T00:00:00Z", "open", 2.0, 70.0)   # bu ay
    conn.execute("""INSERT INTO coupons (created_at, kind, total_price,
                                         win_prob, ev, status, source)
                    VALUES ('2026-08-11T00:00:00Z', 'single', 2.0, 0.5,
                            0.05, 'open', 'test')""")           # kasa katmansiz
    conn.commit()
    st = butce.month_status(conn, now=NOW, bank=6000)
    r = settle.report(conn)
    assert st["open_n_all"] == r["open"] == 3
    assert st["open_risk"] == pytest.approx(110.0)
    assert r["tl"]["open_risk"] == pytest.approx(110.0)


def test_onceki_ay_acigi_projeksiyona_girer(conn):
    # RISK-02 kabul olcutu (2. tur): onceki aydan tasan acik kupon ay
    # kapanis simulasyonundaki kalan-cekilis sayisini degistirmeli
    s = _stream([("2023-09", "2023-09-02", 0.0125, 2.0, True)] * 20)
    st0 = butce.month_status(conn, now=NOW, bank=6000)
    r0 = butce.simulate_month_close(s, 6000, st0, n_sims=100)
    _coupon(conn, "2026-07-20T00:00:00Z", "open", 2.0, 60.0)
    st1 = butce.month_status(conn, now=NOW, bank=6000)
    r1 = butce.simulate_month_close(s, 6000, st1, n_sims=100)
    assert st1["open_n"] == st0["open_n"] + 1
    assert r1["n_kalan"] == r0["n_kalan"] + 1


def test_month_status_skipped_settled_ayri_sayilir(conn):
    """'skipped' ACIK min-alti kuponlari da sayar ama 'skipped_pnl' yalniz
    SONUCLANMISLARDAN birikir — panel "5 kupon · sanal K/Z" derken iki farkli
    populasyonu tek cumlede birlestiriyordu. Paydayi ayri raporluyoruz."""
    _coupon(conn, "2026-08-05T00:00:00Z", "lost", 2.0, 0.0)   # min alti, sonuclandi
    _coupon(conn, "2026-08-06T00:00:00Z", "open", 2.0, 0.0)   # min alti, ACIK
    st = butce.month_status(conn, now=NOW, bank=6000)
    assert st["skipped"] == 2
    assert st["skipped_settled"] == 1


@_AKIS_GEREKLI
def test_stream_summary_paket_akisiyla_uyumlu():
    """Kaynak kunyesi ELLE yazilmaz: v1 caption'i '1.229 ayak / 21 ay / 6 lig'
    diye sabitliyordu ve akis yenilenince sessizce bayatlardi."""
    k = butce.stream_summary(butce.load_stream())
    assert k["ayak"] == 1229 and k["ay"] == 21 and len(k["ligler"]) == 6
    assert k["pencere_bas"] <= k["pencere_son"]
    # market bilesimi durustluk bilgisidir: bu akis agirlikla alt/ust
    assert {m["ad"] for m in k["market_dagilimi"]} == {"totals", "1x2"}
    assert sum(m["n"] for m in k["market_dagilimi"]) == k["ayak"]


@_AKIS_GEREKLI
def test_stream_summary_bos_akista_patlamaz():
    k = butce.stream_summary(butce.load_stream().iloc[0:0])
    assert k["ayak"] == 0 and k["ligler"] == [] and k["pencere_bas"] is None
