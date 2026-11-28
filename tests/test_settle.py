"""Settlement: ayak/kupon cozumu, void yasam dongusu (Y-10), sayaclar (O-01)
ve orkestrasyon (O-02). Kuponlar farkli maclara kurulur — maruziyet kurali
(Y-03) ayni maca ikinci acik kupona kayit sinirinda izin vermez.
"""

from datetime import datetime, timezone

import pytest
from conftest import stamp_odds

from odds_sim import db, settle
from odds_sim.coupon import save_coupon


def _sv(conn, kind, legs, *args, **kw):
    """Fiyat-revizyonu siniri (Codex RISK-01/2. tur) icin ayaklari taze
    cekim olarak damgalayip kaydeder — uretimde fiyat zaten odds
    tablosundan gelir, testte ayni kosul damgayla kurulur."""
    stamp_odds(conn, legs)
    return save_coupon(conn, kind, legs, *args, **kw)


def _add_match(conn, h, a, dt="2099-01-01T12:00Z"):
    """Kayit siniri (Codex RISK-01) baslamis/sonuclanmis maca kuponu
    reddettigi icin maclar ONCE gelecekte planli acilir; sonuc, kuponlar
    kaydedildikten SONRA _finish ile islenir — gercek yasam dongusuyle
    ayni sira (kupon kickoff'tan once acilir, mac sonra oynanir)."""
    return db.upsert_match(conn, league="E0", match_date=dt, home_team=h,
                           away_team=a, status="scheduled", source="test")


def _finish(conn, mid, hg, ag, ftr, dt="2026-07-10T14:00:00Z"):
    conn.execute("UPDATE matches SET match_date=?, fthg=?, ftag=?, ftr=?, "
                 "status='settled' WHERE id=?", (dt, hg, ag, ftr, mid))
    conn.commit()


def _redate(conn, mid, dt):
    conn.execute("UPDATE matches SET match_date=? WHERE id=?", (dt, mid))
    conn.commit()


def test_settlement_and_report(conn):
    m1 = _add_match(conn, "A", "B")
    m2 = _add_match(conn, "C", "D")
    m3 = _add_match(conn, "E", "F")
    m4 = db.upsert_match(conn, league="E0", match_date="2099-01-01T12:00Z",
                         home_team="X", away_team="Y", status="scheduled", source="test")
    m5 = _add_match(conn, "G", "H2")
    m6 = _add_match(conn, "I", "J")
    m7 = _add_match(conn, "K", "L")
    m8 = _add_match(conn, "M", "N")

    won = _sv(conn, "combo", [
        {"match_id": m1, "market": "1x2", "outcome": "H", "price": 2.0, "p_est": 0.5},
        {"match_id": m2, "market": "totals", "outcome": "under2.5", "price": 1.8, "p_est": 0.55},
        {"match_id": m3, "market": "1x2", "outcome": "A", "price": 3.0, "p_est": 0.35},
    ], 10.8, 0.096, 0.04)
    lost = _sv(conn, "combo", [
        {"match_id": m5, "market": "1x2", "outcome": "A", "price": 2.0, "p_est": 0.5},
        {"match_id": m6, "market": "totals", "outcome": "under2.5", "price": 2.0, "p_est": 0.5},
    ], 4.0, 0.25, 0.0)
    btts_won = _sv(conn, "single", [
        {"match_id": m7, "market": "btts", "outcome": "yes", "price": 1.9, "p_est": 0.55},
    ], 1.9, 0.55, 0.045)
    still_open = _sv(conn, "combo", [
        {"match_id": m8, "market": "1x2", "outcome": "H", "price": 2.0, "p_est": 0.5},
        {"match_id": m4, "market": "1x2", "outcome": "H", "price": 2.0, "p_est": 0.5},
    ], 4.0, 0.25, 0.0)

    _finish(conn, m1, 2, 1, "H")                          # ev kazandi
    _finish(conn, m2, 0, 0, "D", "2026-07-10T16:00Z")     # golsuz
    _finish(conn, m3, 1, 3, "A", "2026-07-10T18:00Z")     # dep kazandi
    _finish(conn, m5, 1, 0, "H", "2026-07-10T20:00Z")
    _finish(conn, m6, 1, 1, "D", "2026-07-10T20:30Z")
    _finish(conn, m7, 2, 1, "H", "2026-07-10T21:00Z")
    _finish(conn, m8, 1, 0, "H", "2026-07-10T21:30Z")

    legs, coupons = settle.settle_coupons(conn)
    assert legs == 7      # m4 (fikstur) haric tum ayaklar cozuldu
    assert coupons == 3   # won + lost + btts_won kapandi
    statuses = dict(conn.execute("SELECT id, status FROM coupons"))
    assert statuses[won] == "won"
    assert statuses[lost] == "lost"
    assert statuses[btts_won] == "won"
    assert statuses[still_open] == "open"

    r = settle.report(conn)
    assert r["won"] == 2 and r["lost"] == 1 and r["open"] == 1
    assert abs(r["profit"] - 9.7) < 1e-9  # (10.8-1) + (1.9-1) - 1

    # O-01: ikinci kosuda yeni is yok — sayaclar SIFIR (eskiden ikinci deger
    # veritabanindaki TOPLAM kapali kupondu; (0,1) donerdi)
    assert settle.settle_coupons(conn) == (0, 0)


def test_settle_sayaci_cozulemeyen_ayagi_saymaz(conn):
    # O-01: sonuc geldi ama korner verisi yok — ayak COZULMEDI, sayilmaz
    # (eski donus (1,0) idi: bekleyen ayak "sonuclandi" gorunuyordu)
    #
    # FD ARSIVI BILEREK TAZE KURULUR (2026-08-31): korner ayak-acma kapisi
    # LIGIN arsiv ufkuna bakar, TEKIL macin hc/ac'sine degil. Yani kapi
    # gecilse bile o macin korneri gelmemis olabilir ve ayak cozulemez —
    # bu testin olctugu sinif tam olarak budur ve kapi tasindiktan SONRA da
    # ulasilabilir kalir (canlida olculdu: kapiyi gecerek cekilen 5 mac,
    # FD sonradan durunca cozulemez kaldi). Arsiv satiri olmasaydi test
    # kapiya takilir ve settle davranisini HIC olcmezdi.
    from datetime import timedelta as _td

    from odds_sim.football_data_uk import latest_season_code
    db.upsert_match(
        conn, league="E0", season=latest_season_code(),
        match_date=(datetime.now(timezone.utc) - _td(hours=24)
                    ).strftime("%Y-%m-%d"),
        home_team="FD-taze-ev", away_team="FD-taze-dep", status="finished",
        source="football-data.co.uk", fthg=1, ftag=0, ftr="H",
        hy=1, ay=1, hr=0, ar=0)
    mid = _add_match(conn, "Kor", "Ner")
    _sv(conn, "single", [
        {"match_id": mid, "market": "corners", "outcome": "over9.5",
         "price": 1.9, "p_est": 0.55}], 1.9, 0.55, 0.03)
    _finish(conn, mid, 1, 0, "H")
    assert settle.settle_coupons(conn) == (0, 0)


def test_void_lifecycle_stale_scheduled(conn):
    # Y-10: kickoff + 72 saat gecti, skor yok -> ayak void, mac void,
    # tek ayakli kupon void; rapor void'i SAYAR (eski kod KeyError veriyordu)
    mid = _add_match(conn, "Ert", "Iptal")
    cid = _sv(conn, "single", [
        {"match_id": mid, "market": "1x2", "outcome": "H", "price": 2.0, "p_est": 0.5},
    ], 2.0, 0.5, 0.0)
    _redate(conn, mid, "2026-07-01T18:00:00Z")   # kickoff gecti, skor yok
    s = settle.run_settlement(conn, now=datetime(2026, 7, 5, tzinfo=timezone.utc))
    assert s["voided"] == 1 and s["coupons"] == 1
    assert conn.execute("SELECT status FROM coupons WHERE id=?",
                        (cid,)).fetchone()[0] == "void"
    assert conn.execute("SELECT status FROM matches WHERE id=?",
                        (mid,)).fetchone()[0] == "void"
    r = settle.report(conn)
    assert r["void"] == 1 and r["won"] == 0 and r["lost"] == 0
    assert r["staked"] == 0.0        # pay iade: K/Z ve ROI'ye girmez
    settle.print_report(r)           # KeyError yok
    # readiness sayaci void ayagi kanit defterine SAYMAZ
    from odds_sim import monitor
    assert monitor.readiness(conn)["n"] == 0


def test_void_taze_mac_dokunulmaz(conn):
    # kickoff'un ustunden 72 saat gecmedi: erteleme penceresi acik, void yok
    db.upsert_match(conn, league="E0", match_date="2026-07-04T18:00:00Z",
                    home_team="Taze", away_team="Mac",
                    status="scheduled", source="test")
    now = datetime(2026, 7, 5, tzinfo=timezone.utc)
    assert settle.void_stale_matches(conn, now=now) == 0


def test_void_leg_kombine_etkin_oran(conn):
    # Y-10: kombinede void ayak oran 1.00 sayilir — kupon kalan ayaktan
    # kazanir, odeme kayitli 3.6 degil void-haric carpim (2.0)
    mv = _add_match(conn, "V", "W")
    mw = _add_match(conn, "Ka", "Za")
    cid = _sv(conn, "combo", [
        {"match_id": mv, "market": "1x2", "outcome": "H", "price": 1.8, "p_est": 0.6},
        {"match_id": mw, "market": "1x2", "outcome": "H", "price": 2.0, "p_est": 0.5},
    ], 3.6, 0.3, 0.08)
    _redate(conn, mv, "2026-07-01T18:00:00Z")            # kickoff gecti, skor yok
    _finish(conn, mw, 2, 0, "H", "2026-07-01T20:00:00Z")
    settle.run_settlement(conn, now=datetime(2026, 7, 5, tzinfo=timezone.utc))
    assert conn.execute("SELECT status FROM coupons WHERE id=?",
                        (cid,)).fetchone()[0] == "won"
    r = settle.report(conn)
    assert r["returned"] == pytest.approx(2.0)
    assert r["returned_slip"] == pytest.approx(1.98)


def test_pending_score_leagues_ayni_gun(conn):
    # Y-07: ayni gun baslamis mac ('T'li ISO) metin karsilastirmasinda
    # datetime('now') boslugundan buyuk sayilip atlaniyordu
    db.upsert_match(conn, league="E0", match_date="2026-07-10T18:00:00Z",
                    home_team="P", away_team="Q", status="scheduled", source="test")
    db.upsert_match(conn, league="SP1", match_date="2026-07-10T21:00:00Z",
                    home_team="R", away_team="S", status="scheduled", source="test")
    now = datetime(2026, 7, 10, 19, 0, tzinfo=timezone.utc)
    assert settle.pending_score_leagues(conn, now=now) == {"E0"}


def _score_event(hg=2, ag=1):
    return [{
        "id": "score-1", "completed": True,
        "commence_time": "2026-08-01T18:00:00Z",
        "home_team": "Home", "away_team": "Away",
        "scores": [{"name": "Home", "score": str(hg)},
                   {"name": "Away", "score": str(ag)}],
    }]


def test_fetch_scores_bozuk_olayi_atlar_digerlerini_sonuclandirir(conn, monkeypatch):
    # 2026-08-01 REGRESYON KILIDI: validate_score_events tumu-ya-hicti —
    # saglayici TEK maci eksik skorla dondurunce o sport_key'in HICBIR maci
    # sonuclanmiyor ve cmd_daily traceback ile oluyordu.
    def olay(i, eksik=False):
        skorlar = [{"name": f"Ev{i}", "score": "2"}, {"name": f"Dep{i}", "score": "1"}]
        return {"id": f"sc-{i}", "completed": True,
                "commence_time": "2026-08-01T18:00:00Z",
                "home_team": f"Ev{i}", "away_team": f"Dep{i}",
                "scores": skorlar[:1] if eksik else skorlar}

    mid = db.upsert_match(
        conn, league="E0", match_date="2026-08-01T18:00:00Z",
        home_team="Ev0", away_team="Dep0", status="scheduled",
        source="the-odds-api", external_id="sc-0")
    olaylar = [olay(i) for i in range(9)] + [olay(9, eksik=True)]
    monkeypatch.setattr(settle.odds_api, "_get", lambda *_a, **_k: (olaylar, {}))
    assert settle.fetch_scores(conn, ["soccer_epl"]) == 1
    assert conn.execute(
        "SELECT status FROM matches WHERE id=?", (mid,)).fetchone()[0] == "settled"


def test_open_coupon_score_waits_for_second_source(conn, monkeypatch):
    mid = db.upsert_match(
        conn, league="E0", match_date="2099-01-01T12:00Z",
        home_team="Home", away_team="Away", status="scheduled",
        source="the-odds-api", external_id="score-1")
    _sv(conn, "single", [
        {"match_id": mid, "market": "1x2", "outcome": "H",
         "price": 2.0, "p_est": 0.5}], 2.0, 0.5, 0.0)
    _redate(conn, mid, "2026-08-01T18:00:00Z")   # kupon acikken kickoff gecti
    monkeypatch.setattr(settle.odds_api, "_get", lambda *_a, **_k: (_score_event(), {}))
    # now enjekte edilmezse duvar saati 36 saatlik pencereyi asinca test
    # tek-kaynak yoluna sapar (2026-08-03'te kirmizi oldu) — kickoff+18 saat.
    an = datetime(2026, 8, 2, 12, 0, tzinfo=timezone.utc)
    assert settle.fetch_scores(conn, ["soccer_epl"], now=an) == 0
    assert conn.execute("SELECT status FROM matches WHERE id=?", (mid,)).fetchone()[0] == "scheduled"
    assert conn.execute("SELECT new_status FROM status_log").fetchone()[0] == "score-unverified"

    db.upsert_match(
        conn, league="E0", match_date="2026-08-01",
        home_team="Home", away_team="Away", fthg=2, ftag=1, ftr="H",
        status="finished", source="football-data.co.uk")
    assert settle.fetch_scores(conn, ["soccer_epl"], now=an) == 1
    assert conn.execute("SELECT status FROM matches WHERE id=?", (mid,)).fetchone()[0] == "settled"


def test_capraz_kaynak_beklemesi_48_saatte_tek_kaynakla_biter(conn, monkeypatch):
    # 2026-08-01: kapi suresiz bekliyordu, mac 72 saatte VOID oluyor ve ayak
    # N>=300 kanit sayacindan KALICI dusuyordu — kapi "bekle" degil "kaybet"ti.
    from datetime import datetime, timezone
    mid = db.upsert_match(
        conn, league="E0", match_date="2099-01-01T12:00Z",
        home_team="Home", away_team="Away", status="scheduled",
        source="the-odds-api", external_id="score-1")
    _sv(conn, "single", [
        {"match_id": mid, "market": "1x2", "outcome": "H",
         "price": 2.0, "p_est": 0.5}], 2.0, 0.5, 0.0)
    _redate(conn, mid, "2026-08-01T18:00:00Z")   # kupon acikken kickoff gecti
    monkeypatch.setattr(settle.odds_api, "_get", lambda *_a, **_k: (_score_event(), {}))

    erken = datetime(2026, 8, 2, 12, 0, tzinfo=timezone.utc)      # +18 saat
    assert settle.fetch_scores(conn, ["soccer_epl"], now=erken) == 0
    assert conn.execute("SELECT new_status FROM status_log").fetchone()[0] == \
        "score-unverified"

    gec = datetime(2026, 8, 3, 20, 0, tzinfo=timezone.utc)        # +50 saat
    assert settle.fetch_scores(conn, ["soccer_epl"], now=gec) == 1
    assert conn.execute(
        "SELECT status FROM matches WHERE id=?", (mid,)).fetchone()[0] == "settled"
    # provenance deftere yazildi: tek kaynakla sonuclandigi GORUNUR
    etiketler = {r[0] for r in conn.execute("SELECT new_status FROM status_log")}
    assert "score-single-source" in etiketler


def test_aksam_maci_esigi_ikinci_sabah_kosumunda_dolar(conn, monkeypatch):
    # 2026-08-09 canli vaka regresyon kilidi: 18:45Z kickoff'ta eski 36h
    # esigi ikinci sabahin 06:00Z kosumunu (+35.25h) 45 dakikayla iskaliyor,
    # yazim 59 saate sarkiyor ve [esik, 72h] void penceresine TEK kosum
    # kaliyordu (Club Brugge 3-0). Esik, ikinci sabah kosumundan ONCE
    # dolmali ki o gun daily aksarsa bile bir kosum haklari daha olsun.
    mid = db.upsert_match(
        conn, league="B1", match_date="2099-01-01T12:00Z",
        home_team="Home", away_team="Away", status="scheduled",
        source="the-odds-api", external_id="score-1")
    _sv(conn, "single", [
        {"match_id": mid, "market": "1x2", "outcome": "H",
         "price": 2.0, "p_est": 0.5}], 2.0, 0.5, 0.0)
    _redate(conn, mid, "2026-08-07T18:45:00Z")   # kupon acikken kickoff gecti
    monkeypatch.setattr(settle.odds_api, "_get",
                        lambda *_a, **_k: (_score_event(3, 0), {}))
    ikinci_sabah = datetime(2026, 8, 9, 6, 0, 10, tzinfo=timezone.utc)
    assert settle.fetch_scores(conn, ["soccer_belgium_first_div"],
                               now=ikinci_sabah) == 1
    assert conn.execute(
        "SELECT status FROM matches WHERE id=?", (mid,)).fetchone()[0] == "settled"
    etiketler = {r[0] for r in conn.execute("SELECT new_status FROM status_log")}
    assert "score-single-source" in etiketler


def test_tek_kaynak_skoru_sonradan_gelen_ikizle_denetleniyor(conn, monkeypatch):
    # 2026-08-01 denetimi: tek kaynakla yazilan skor 'settled' oluyor ve
    # void_played_audit'in kapsamindan CIKIYORDU — provenance yaziliyor ama
    # hicbir kod yolu bir daha bakmiyordu.
    from datetime import datetime, timezone
    mid = db.upsert_match(
        conn, league="E0", match_date="2099-01-01T12:00Z",
        home_team="Home", away_team="Away", status="scheduled",
        source="the-odds-api", external_id="score-1")
    _sv(conn, "single", [
        {"match_id": mid, "market": "1x2", "outcome": "H",
         "price": 2.0, "p_est": 0.5}], 2.0, 0.5, 0.0)
    _redate(conn, mid, "2026-08-01T18:00:00Z")   # kupon acikken kickoff gecti
    monkeypatch.setattr(settle.odds_api, "_get", lambda *_a, **_k: (_score_event(), {}))
    gec = datetime(2026, 8, 3, 20, 0, tzinfo=timezone.utc)
    assert settle.fetch_scores(conn, ["soccer_epl"], now=gec) == 1
    assert settle.single_source_recheck(conn) == 0        # ikiz henuz yok

    # ikinci kaynak SONRADAN geliyor ve CELISIYOR
    db.upsert_match(
        conn, league="E0", match_date="2026-08-01",
        home_team="Home", away_team="Away", fthg=0, ftag=3, ftr="A",
        status="finished", source="football-data.co.uk")
    assert settle.single_source_recheck(conn) == 1
    etiketler = {r[0] for r in conn.execute("SELECT new_status FROM status_log")}
    assert "score-late-conflict" in etiketler
    # skor GERIYE DONUK degistirilmez (defter kararliligi)
    assert conn.execute(
        "SELECT fthg, ftag FROM matches WHERE id=?", (mid,)).fetchone() == (2, 1)
    assert settle.single_source_summary(conn)["score-late-conflict"] == 1


def test_capraz_kaynak_gerekcesi_kaynak_yok_ile_eslesmedigi_ayirir(conn):
    # Ucu de tek None'a iniyordu ve deftere HER durumda 'kaynak gelmedi'
    # yaziliyordu; oysa 'kaynak ayakta ama ad eslesmedi' kapiyi ACAN hatadir.
    onay, gerekce = settle._historical_score_confirmation(
        conn, "E0", "2026-08-01", "Home", "Away", 2, 1)
    assert (onay, gerekce) == (None, "kaynak-yok")

    db.upsert_match(conn, league="E0", match_date="2026-08-01",
                    home_team="Baska", away_team="Takim", fthg=1, ftag=1,
                    ftr="D", status="finished", source="football-data.co.uk")
    onay, gerekce = settle._historical_score_confirmation(
        conn, "E0", "2026-08-01", "Home", "Away", 2, 1)
    assert (onay, gerekce) == (None, "eslesmedi")


def test_capraz_kaynak_CELISKISI_beklemeyle_asilmaz(conn, monkeypatch):
    # Iki kaynak farkli skor diyorsa sonuc gercekten bilinmiyordur: sure
    # dolsa bile otomatik yazilmaz (void yolu + alarm dogru davranistir).
    from datetime import datetime, timezone
    mid = db.upsert_match(
        conn, league="E0", match_date="2099-01-01T12:00Z",
        home_team="Home", away_team="Away", status="scheduled",
        source="the-odds-api", external_id="score-1")
    _sv(conn, "single", [
        {"match_id": mid, "market": "1x2", "outcome": "H",
         "price": 2.0, "p_est": 0.5}], 2.0, 0.5, 0.0)
    _redate(conn, mid, "2026-08-01T18:00:00Z")   # kupon acikken kickoff gecti
    db.upsert_match(
        conn, league="E0", match_date="2026-08-01",
        home_team="Home", away_team="Away", fthg=0, ftag=3, ftr="A",
        status="finished", source="football-data.co.uk")
    monkeypatch.setattr(settle.odds_api, "_get", lambda *_a, **_k: (_score_event(), {}))
    gec = datetime(2026, 8, 5, 20, 0, tzinfo=timezone.utc)        # +98 saat
    assert settle.fetch_scores(conn, ["soccer_epl"], now=gec) == 0
    assert conn.execute(
        "SELECT status FROM matches WHERE id=?", (mid,)).fetchone()[0] == "scheduled"
    assert conn.execute("SELECT new_status FROM status_log").fetchone()[0] == \
        "score-conflict"


def test_open_coupon_conflicting_score_is_quarantined(conn, monkeypatch):
    mid = db.upsert_match(
        conn, league="E0", match_date="2099-01-01T12:00Z",
        home_team="Home", away_team="Away", status="scheduled",
        source="the-odds-api", external_id="score-1")
    _sv(conn, "single", [
        {"match_id": mid, "market": "1x2", "outcome": "H",
         "price": 2.0, "p_est": 0.5}], 2.0, 0.5, 0.0)
    _redate(conn, mid, "2026-08-01T18:00:00Z")   # kupon acikken kickoff gecti
    db.upsert_match(
        conn, league="E0", match_date="2026-08-01",
        home_team="Home", away_team="Away", fthg=0, ftag=3, ftr="A",
        status="finished", source="football-data.co.uk")
    monkeypatch.setattr(settle.odds_api, "_get", lambda *_a, **_k: (_score_event(), {}))
    assert settle.fetch_scores(conn, ["soccer_epl"]) == 0
    assert conn.execute("SELECT new_status FROM status_log").fetchone()[0] == "score-conflict"


def test_leg_won_totals_and_btts():
    assert settle._leg_won("totals", "over2.5", 2, 1, "H") is True
    assert settle._leg_won("totals", "under2.5", 2, 1, "H") is False
    assert settle._leg_won("totals", "over2.5", 1, 1, "D") is False
    assert settle._leg_won("btts", "yes", 1, 1, "D") is True
    assert settle._leg_won("btts", "yes", 2, 0, "H") is False
    assert settle._leg_won("bilinmeyen", "x", 1, 1, "D") is None


def test_void_played_audit_ikizde_sonuc(conn):
    # Y-10 (karsi-degerlendirme, tespit-odakli uzlastirma): void mac ikizde
    # sonucluysa OLCUM KAYBI olarak raporlanir; kupon geri ACILMAZ
    db.upsert_match(conn, league="E0", match_date="2026-07-01T18:00:00Z",
                    home_team="Kayip", away_team="Skor",
                    status="scheduled", source="test", external_id="k1")
    settle.void_stale_matches(conn, now=datetime(2026, 7, 5, tzinfo=timezone.utc))
    assert settle.void_played_audit(conn) == []     # ikiz yok: kayit yok
    db.upsert_match(conn, league="E0", match_date="2026-07-01",
                    home_team="Kayip", away_team="Skor", fthg=2, ftag=0,
                    ftr="H", source="football-data.co.uk", status="finished")
    conn.commit()
    audit = settle.void_played_audit(conn)
    assert len(audit) == 1 and audit[0][4] == "H"


def test_H2_celiskili_skor_rapora_sayaclara_ve_panele_YAYILIR(conn):
    """5. bagimsiz inceleme (2026-08-14): celiski `status_log`'da duruyordu
    ama report/readiness onu HIC okumuyordu ve panelde izi yoktu — kanit
    sayaclari tartismali bir skoru sessizce KESIN sayiyordu.

    Skor geriye donuk DEGISTIRILMEZ (belgeli karar, kor otomatik duzeltme
    yeni risk acar); degisen tek sey sayinin gorunur olmasi.
    """
    from odds_sim import monitor, panel

    temiz_mac = _add_match(conn, "Temiz", "Rakip")
    celiskili_mac = _add_match(conn, "Celiskili", "Rakip")
    _sv(conn, "single", [{"match_id": temiz_mac, "market": "1x2",
                          "outcome": "H", "price": 2.0, "p_est": 0.5}],
        2.0, 0.5, 0.0, source="auto")
    _sv(conn, "single", [{"match_id": celiskili_mac, "market": "1x2",
                          "outcome": "H", "price": 3.0, "p_est": 0.4}],
        3.0, 0.4, 0.2, source="auto")
    _finish(conn, temiz_mac, 2, 1, "H")
    _finish(conn, celiskili_mac, 1, 0, "H", "2026-07-10T16:00Z")
    settle.settle_coupons(conn)
    # ikinci kaynak SONRADAN celisti (single_source_recheck'in yazdigi satir)
    db.log_status(conn, celiskili_mac, "settled", "score-late-conflict",
                  "cross-source", "ikinci kaynak SONRADAN celisti")
    conn.commit()

    assert settle.conflict_summary(conn) == {
        "matches": 1, "legs": 1, "legs_auto": 1, "coupons": 1}

    r = settle.report(conn)
    assert r["won"] == 2                              # skor DEGISMEDI
    assert abs(r["profit"] - 3.0) < 1e-9              # (2-1) + (3-1)
    assert r["conflict"]["legs"] == 1
    # DUYARLILIK: "bu kuponlar cikarilsa" okumasi — N>=300 okunmadan once
    # sorulacak soru budur
    temiz = r["conflict"]["clean"]
    assert temiz["settled"] == 1 and temiz["won"] == 1
    assert abs(temiz["profit"] - 1.0) < 1e-9
    assert abs(temiz["roi"] - 1.0) < 1e-9

    hz = monitor.readiness(conn)
    assert hz["n"] == 2, "celiskili ayak N'den DUSURULMEZ"
    assert hz["n_conflict"] == 1 and hz["conflict_matches"] == 1
    assert hz["ready"] is False   # serh dorduncu bir kapi DEGIL

    # Panel: rozet ayagin kendisinde (v1 ve v2 AYNI sorgudan okur)
    legs = panel.coupon_legs_all(conn)
    isaret = dict(zip(legs["match_id"], legs["celiskili"]))
    assert isaret[celiskili_mac] == 1 and isaret[temiz_mac] == 0


def test_H2_celiski_yokken_rapor_serh_tasimaz(conn):
    """Bugunun canli hali: 0 celiski. Serh bloklari sifirlanir ve
    'celiskisiz' okumasi ana raporla AYNI olur — yoksa panelde bos bir
    uyari kutusu her gun durur."""
    mid = _add_match(conn, "A", "B")
    _sv(conn, "single", [{"match_id": mid, "market": "1x2", "outcome": "H",
                          "price": 2.0, "p_est": 0.5}], 2.0, 0.5, 0.0)
    _finish(conn, mid, 2, 1, "H")
    settle.settle_coupons(conn)
    r = settle.report(conn)
    assert r["conflict"]["matches"] == 0 and r["conflict"]["legs"] == 0
    assert r["conflict"]["clean"]["profit"] == r["profit"]
    assert r["conflict"]["clean"]["settled"] == r["won"] + r["lost"]
