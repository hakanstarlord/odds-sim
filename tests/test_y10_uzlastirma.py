"""Y-10 saglayici durum uzlastirmasi (2026-07-31).

72 saatlik zaman-asimi CIKARIMDI; reconcile_status gercek saglayici
durumunu getirir. Karar tespit-odaklidir: yalniz KESIN ad eslesmesinde
iptal-sinifi durum maci void'a cevirir; erteleme/gec-sonuc yalniz kalici
deftere (status_log) + alarma yazilir. Testler agsiz (fixture_statuses
monkeypatch'li).
"""

from datetime import datetime, timedelta, timezone

import pytest

from odds_sim import api_football, db, settle


FMT = "%Y-%m-%dT%H:%M:%SZ"


@pytest.fixture()
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.init_db(c)
    return c


def _gecmis_mac(conn, home="Galatasaray", away="Fenerbahçe", saat_once=6):
    kick = datetime.now(timezone.utc) - timedelta(hours=saat_once)
    return db.upsert_match(conn, league="T1", match_date=kick.strftime(FMT),
                           home_team=home, away_team=away,
                           status="scheduled", source="the-odds-api"), kick


def _af(monkeypatch, fixler):
    monkeypatch.setattr(api_football, "has_key", lambda: True)
    monkeypatch.setattr(api_football, "fixture_statuses",
                        lambda lg, d1, d2, sezon: fixler)


def test_log_status_idempotent(conn):
    mid, _ = _gecmis_mac(conn)
    assert db.log_status(conn, mid, "scheduled", "void", "timeout-72h", "x") == 1
    assert db.log_status(conn, mid, "scheduled", "void", "timeout-72h", "y") == 0
    n = conn.execute("SELECT COUNT(*) FROM status_log").fetchone()[0]
    assert n == 1


def test_void_stale_deftere_ve_nedene_yazar(conn):
    mid, _ = _gecmis_mac(conn, saat_once=100)  # 72 saati gecmis
    assert settle.void_stale_matches(conn) == 1
    st, neden = conn.execute(
        "SELECT status, void_reason FROM matches WHERE id=?", (mid,)).fetchone()
    assert (st, neden) == ("void", "zaman-asimi-72h")
    kayit = conn.execute(
        "SELECT old_status, new_status, source FROM status_log "
        "WHERE match_id=?", (mid,)).fetchone()
    assert kayit == ("scheduled", "void", "timeout-72h")
    settle.void_stale_matches(conn)  # ikinci kosum defteri cogaltmaz
    assert conn.execute("SELECT COUNT(*) FROM status_log").fetchone()[0] == 1


def test_saglayici_iptal_kesin_eslesme_void(conn, monkeypatch):
    mid, kick = _gecmis_mac(conn, saat_once=6)  # 72 saatten ONCE yakalanir
    cid = conn.execute(
        "INSERT INTO coupons (created_at, kind, total_price, win_prob, ev) "
        "VALUES ('t', 'single', 2.0, 0.5, 0.05)").lastrowid
    conn.execute(
        "INSERT INTO coupon_legs (coupon_id, match_id, market, outcome, "
        "price, prob) VALUES (?, ?, '1x2', 'H', 2.0, 0.5)", (cid, mid))
    _af(monkeypatch, [{"home": "Galatasaray", "away": "Fenerbahçe",
                       "kickoff": kick.strftime(FMT), "status": "CANC",
                       "goals_h": None, "goals_a": None}])
    sayac = settle.reconcile_status(conn, ["T1"])
    assert sayac["iptal_void"] == 1
    st, neden = conn.execute(
        "SELECT status, void_reason FROM matches WHERE id=?", (mid,)).fetchone()
    assert st == "void" and "saglayici-iptal" in neden
    assert conn.execute("SELECT result FROM coupon_legs WHERE match_id=?",
                        (mid,)).fetchone()[0] == "void"


def test_saglayici_iptal_suphede_void_yapmaz(conn, monkeypatch):
    # deplasman adi eslesmiyor: KESIN degil -> yalniz defter kaydi, mac durur
    mid, kick = _gecmis_mac(conn, saat_once=6)
    _af(monkeypatch, [{"home": "Galatasaray", "away": "Bilinmeyen Kulup",
                       "kickoff": kick.strftime(FMT), "status": "CANC",
                       "goals_h": None, "goals_a": None}])
    sayac = settle.reconcile_status(conn, ["T1"])
    assert sayac["iptal_void"] == 0 and sayac["iptal_suphesi"] == 1
    assert conn.execute("SELECT status FROM matches WHERE id=?",
                        (mid,)).fetchone()[0] == "scheduled"
    assert conn.execute(
        "SELECT new_status FROM status_log WHERE match_id=?",
        (mid,)).fetchone()[0] == "iptal-suphesi"


def test_erteleme_ve_gec_sonuc_yalniz_defter(conn, monkeypatch):
    mid1, kick1 = _gecmis_mac(conn, saat_once=6)
    mid2, kick2 = _gecmis_mac(conn, home="Beşiktaş", away="Trabzonspor",
                              saat_once=8)
    _af(monkeypatch, [
        {"home": "Galatasaray", "away": "Fenerbahçe",
         "kickoff": kick1.strftime(FMT), "status": "PST",
         "goals_h": None, "goals_a": None},
        {"home": "Beşiktaş", "away": "Trabzonspor",
         "kickoff": kick2.strftime(FMT), "status": "FT",
         "goals_h": 2, "goals_a": 1},
    ])
    sayac = settle.reconcile_status(conn, ["T1"])
    assert sayac["erteleme"] == 1 and sayac["gec_sonuc"] == 1
    # iki mac da scheduled kalir; skor OTOMATIK yazilmaz (tespit-odakli)
    for mid in (mid1, mid2):
        st, hg = conn.execute("SELECT status, fthg FROM matches WHERE id=?",
                              (mid,)).fetchone()
        assert st == "scheduled" and hg is None
    # ikinci kosum sayaclari cogaltmaz (defter idempotent)
    sayac2 = settle.reconcile_status(conn, ["T1"])
    assert sayac2["erteleme"] == 0 and sayac2["gec_sonuc"] == 0


def test_anahtar_yoksa_zarifce_atlar(conn, monkeypatch):
    _gecmis_mac(conn)
    monkeypatch.setattr(api_football, "has_key", lambda: False)
    assert settle.reconcile_status(conn, ["T1"]) == {
        "atlandi": "API_FOOTBALL_KEY yok"}


def test_sorunlu_mac_yoksa_istek_yok(conn, monkeypatch):
    monkeypatch.setattr(api_football, "has_key", lambda: True)

    def patlar(*a, **k):
        raise AssertionError("sorunlu mac yokken istek atilmamali")

    monkeypatch.setattr(api_football, "fixture_statuses", patlar)
    sayac = settle.reconcile_status(conn, ["T1"])
    assert sayac["sorunlu"] == 0 and sayac["istek"] == 0


def test_fd_ikiz_denetimi_deftere_yazar(conn):
    # void mac + ayni gun finished ikiz -> gec-sonuc defter kaydi (tek kez)
    kick = datetime.now(timezone.utc) - timedelta(hours=100)
    mid = db.upsert_match(conn, league="T1", match_date=kick.strftime(FMT),
                          home_team="Galatasaray", away_team="Fenerbahçe",
                          status="scheduled", source="the-odds-api")
    settle.void_stale_matches(conn)
    db.upsert_match(conn, league="T1", match_date=kick.strftime("%Y-%m-%d"),
                    home_team="Galatasaray", away_team="Fenerbahçe",
                    fthg=2, ftag=0, ftr="H", status="finished", source="fd")
    kayip = settle.void_played_audit(conn)
    assert len(kayip) == 1
    settle.void_played_audit(conn)  # ikinci kosum cogaltmaz
    n = conn.execute(
        "SELECT COUNT(*) FROM status_log WHERE match_id=? AND source='fd-ikiz'",
        (mid,)).fetchone()[0]
    assert n == 1


def test_ayni_gun_cift_fiksturde_kesin_aday_oncelikli(conn, monkeypatch):
    # Ayni gun iki eslesen fikstur: API sirasi KISMI eslesmeyi (PST) one
    # koyuyor, gercek KESIN eslesme (CANC) listede sonra. Kesin aday
    # oncelenmezse iptal golgede kalirdi (inceleme bulgusu — bu test
    # duzeltme oncesinde KIRMIZIYDI).
    mid, kick = _gecmis_mac(conn, saat_once=6)
    _af(monkeypatch, [
        {"home": "Galatasaray", "away": "Baska Kulup",
         "kickoff": kick.strftime(FMT), "status": "PST",
         "goals_h": None, "goals_a": None},
        {"home": "Galatasaray", "away": "Fenerbahçe",
         "kickoff": kick.strftime(FMT), "status": "CANC",
         "goals_h": None, "goals_a": None},
    ])
    sayac = settle.reconcile_status(conn, ["T1"])
    assert sayac["iptal_void"] == 1
    assert conn.execute("SELECT status FROM matches WHERE id=?",
                        (mid,)).fetchone()[0] == "void"


def test_merge_defter_kaydini_tasir(conn):
    # Y-10 defter izi merge'de KAYBOLMAZ: PST kaydi alan mac, tarih
    # duzeltmesiyle kopyasina birlestirilince kayit hedefe tasinmali —
    # CASCADE eskiden sessizce siliyordu (inceleme bulgusu, majör).
    eski_kick = datetime.now(timezone.utc) - timedelta(hours=6)
    yeni_kick = eski_kick + timedelta(days=2)
    eski = db.upsert_match(conn, league="T1",
                           match_date=eski_kick.strftime(FMT),
                           home_team="Galatasaray", away_team="Fenerbahçe",
                           status="scheduled", source="the-odds-api")
    yeni = db.upsert_match(conn, league="T1",
                           match_date=yeni_kick.strftime(FMT),
                           home_team="Galatasaray", away_team="Fenerbahçe",
                           status="scheduled", source="the-odds-api")
    db.log_status(conn, eski, "scheduled", "postponed", "api-football", "PST")
    db.merge_match_records(conn, target_id=yeni, old_id=eski)
    conn.commit()
    kayit = conn.execute(
        "SELECT match_id, new_status FROM status_log").fetchall()
    assert kayit == [(yeni, "postponed")]


def test_monitor_defter_bolumunu_basar(conn, capsys):
    # 7 gunluk defter SQL'i (JOIN + detected_at datetime karsilastirmasi)
    # her test kosumunda gercekten calissin — kolon/format kaymasi canlida
    # degil burada patlasin
    from odds_sim import monitor

    mid, _ = _gecmis_mac(conn, saat_once=100)
    settle.void_stale_matches(conn)
    monitor.print_monitor(conn)
    out = capsys.readouterr().out
    assert "Durum uzlastirma defteri" in out
    assert "timeout-72h" in out and "Galatasaray" in out


# --- Codex bulgu 4 + 5 (2026-08-11 kapanisi) --------------------------------

def test_bos_yanit_saglik_gibi_raporlanmaz(conn, capsys, monkeypatch):
    """BULGU 4: bos /fixtures yaniti eskiden SESSIZ geciyordu.

    dogrula_fikstur bos listeyi reddetmez (genel olarak mesru), ama BURADA
    anomalidir: kickoff'u gecmis maci OLAN bir lig+tarih araligini soruyoruz.
    Eski kodda hicbir mac eslesmezdi, tum sayaclar 0 kalirdi ve cikti
    "sorun yok" gibi okunurdu — ucretsiz plana dususun 200 + bos response
    bicimi (rapor bolum 7 acik soru 1) tam bu dala duserdi.
    """
    _af(monkeypatch, [])          # 200 + bos response
    _gecmis_mac(conn)
    rec = settle.reconcile_status(conn, ["T1"])
    assert rec["bos_yanit"] == 1
    assert rec["istek"] == 1          # istek GERCEKTEN harcandi, sayilmali
    assert rec["erteleme"] == rec["iptal_void"] == rec["gec_sonuc"] == 0
    out = capsys.readouterr().out
    assert "BOS yanit" in out


def test_af_saglik_son_deneme_basarisizsa_uyarir(conn, capsys):
    """BULGU 5: AF'nin hicbir kota/saglik gostergesi yoktu."""
    from odds_sim import monitor, xg

    xg.af_saglik_kaydet(conn, True)
    st = monitor.apifootball_status(conn)
    assert st["ok"] and not st["hata_taze"]

    xg.af_saglik_kaydet(conn, False, "kota bitti")
    st = monitor.apifootball_status(conn)
    assert st["hata_taze"] is True and "kota bitti" in st["hata"]

    monitor.print_monitor(conn)
    out = capsys.readouterr().out
    assert "API-Football son denemesi BASARISIZ" in out


def test_af_saglik_yas_tek_basina_alarm_degildir(conn):
    """Backlog bosken AF'ye istek gitmez; damga mesru eskir — yas alarm
    olsaydi her sessiz gun yanlis pozitif uretirdi."""
    from odds_sim import monitor, xg

    xg.af_saglik_kaydet(conn, True)
    conn.execute("UPDATE meta SET value = '2020-01-01T00:00:00Z' "
                 "WHERE key = ?", (xg.AF_OK_META,))
    conn.commit()
    st = monitor.apifootball_status(conn)
    assert st["hata_taze"] is False and st["yas_saat"] > 40000


def test_sezon_sinirinda_iki_istek_atilir(conn, monkeypatch):
    """BULGU 7: sezon yalniz EN GEC mactan turetiliyordu.

    Haziran (onceki sezon) + Temmuz (yeni sezon) sorunlu maci birlikte
    varken tek istek yeni sezonla atiliyordu; Haziran maci yanitta HIC
    donmedigi icin sessizce atlaniyordu — gercek bir CANC/PST gorunmez
    olurdu. Artik (lig, sezon) ciftine gore gruplanir.
    """
    haziran = datetime(2026, 6, 20, 18, 0, tzinfo=timezone.utc)
    temmuz = datetime(2026, 7, 20, 18, 0, tzinfo=timezone.utc)
    for kick, h, a in ((haziran, "Galatasaray", "Fenerbahçe"),
                       (temmuz, "Beşiktaş", "Trabzonspor")):
        db.upsert_match(conn, league="T1", match_date=kick.strftime(FMT),
                        home_team=h, away_team=a, status="scheduled",
                        source="the-odds-api")
    sorulan = []

    monkeypatch.setattr(api_football, "has_key", lambda: True)
    monkeypatch.setattr(api_football, "fixture_statuses",
                        lambda lg, d1, d2, sezon: sorulan.append(
                            (lg, d1, d2, sezon)) or [])
    settle.reconcile_status(conn, ["T1"], now=datetime(2026, 8, 1,
                                                       tzinfo=timezone.utc))
    assert len(sorulan) == 2, f"sezon basina bir istek beklenir: {sorulan}"
    assert {s[3] for s in sorulan} == {2025, 2026}


def test_tek_sezonda_hala_tek_istek(conn, monkeypatch):
    """Bulgu 7 duzeltmesi normal halde EK ISTEK URETMEMELI."""
    _gecmis_mac(conn, home="Galatasaray", away="Fenerbahçe")
    _gecmis_mac(conn, home="Beşiktaş", away="Trabzonspor", saat_once=8)
    sorulan = []
    monkeypatch.setattr(api_football, "has_key", lambda: True)
    monkeypatch.setattr(api_football, "fixture_statuses",
                        lambda lg, d1, d2, sezon: sorulan.append(sezon) or [])
    settle.reconcile_status(conn, ["T1"])
    assert len(sorulan) == 1


def _acik_kupon(conn, mid, price=2.0, outcome="H"):
    """Verilen maca ACIK tekli kupon (fiyat damgasiyla — RISK-01 siniri)."""
    from conftest import stamp_odds
    from odds_sim.coupon import save_coupon

    leg = {"match_id": mid, "market": "1x2", "outcome": outcome,
           "price": price, "p_est": 0.5}
    stamp_odds(conn, [leg])
    return save_coupon(conn, "single", [leg], price, 0.5, 0.0, source="auto")


def test_M1_merge_CIFT_MARUZIYETI_deftere_yazar_ve_uyarir(conn, capsys):
    """M1 (5. bagimsiz inceleme, 2026-08-14): iki kopya kayit AYRI mac
    sanildigi icin maruziyet kapisi ikisine de kupon actirir; birlestirme
    ayaklari tek maca indirince ayni olay N'e ve AYNI CLV gun kumesine iki
    kez girer. Canli defterde birebir olculdu (mac 20810 -> kupon 25 + 33).

    Kontrol `align_scheduled_match`'e DEGIL merge'in kendisine yazildi:
    ikinci giris yolu team_merge._rename_one aksi halde acik kalirdi.
    """
    kick = datetime.now(timezone.utc) + timedelta(days=3)
    eski = db.upsert_match(conn, league="SP1", match_date=kick.strftime(FMT),
                           home_team="Atlético Madrid", away_team="Málaga",
                           status="scheduled", source="the-odds-api")
    yeni = db.upsert_match(conn, league="SP1",
                           match_date=(kick + timedelta(days=1)).strftime(FMT),
                           home_team="Atlético Madrid", away_team="Málaga",
                           status="scheduled", source="the-odds-api")
    k1 = _acik_kupon(conn, eski, 1.78)
    k2 = _acik_kupon(conn, yeni, 1.84)     # AYRI mac sanildigi icin gecti

    db.merge_match_records(conn, target_id=yeni, old_id=eski)
    conn.commit()

    kayit = conn.execute(
        """SELECT match_id, new_status, source, reason FROM status_log
           WHERE new_status = 'cift-maruziyet'""").fetchall()
    assert len(kayit) == 1
    mid, _st, kaynak, neden = kayit[0]
    assert mid == yeni and kaynak == "merge"
    assert f"#{k1}" in neden and f"#{k2}" in neden
    # Y-10 doktrini: otomatik void/kapatma YOK — birlestirme de ENGELLENMEZ
    assert {r[0] for r in conn.execute("SELECT status FROM coupons")} == {"open"}
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE id=?",
                        (eski,)).fetchone()[0] == 0
    assert "CIFT MARUZIYET" in capsys.readouterr().out
    # idempotent: ayni mac icin ikinci kayit acilmaz
    db._merge_exposure_check(conn, yeni, eski)
    assert conn.execute("SELECT COUNT(*) FROM status_log "
                        "WHERE new_status='cift-maruziyet'").fetchone()[0] == 1


def test_M1_tek_acik_kupon_varken_merge_SESSIZ(conn, capsys):
    """Yanlis alarm yok: normal birlestirme (tek kupon) defter kaydi acmaz."""
    kick = datetime.now(timezone.utc) + timedelta(days=3)
    eski = db.upsert_match(conn, league="SP1", match_date=kick.strftime(FMT),
                           home_team="A", away_team="B",
                           status="scheduled", source="the-odds-api")
    yeni = db.upsert_match(conn, league="SP1",
                           match_date=(kick + timedelta(days=1)).strftime(FMT),
                           home_team="A", away_team="B",
                           status="scheduled", source="the-odds-api")
    _acik_kupon(conn, eski)
    db.merge_match_records(conn, target_id=yeni, old_id=eski)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM status_log "
                        "WHERE new_status='cift-maruziyet'").fetchone()[0] == 0
    assert "CIFT MARUZIYET" not in capsys.readouterr().out


def test_M1_monitor_ACIK_cift_maruziyeti_defterden_bagimsiz_uyarir(conn, capsys):
    """Alarm bugunun DURUMUNA bakar, merge kaydina degil: canli vaka
    (20810) bu kod yazilmadan once birlesmisti — defter satiri yok ama
    kirlenme duruyor. Panelin turuncu rozetiyle ayni sorgu."""
    from odds_sim import monitor

    kick = datetime.now(timezone.utc) + timedelta(days=3)
    mid = db.upsert_match(conn, league="SP1", match_date=kick.strftime(FMT),
                          home_team="Atlético Madrid", away_team="Málaga",
                          status="scheduled", source="the-odds-api")
    _acik_kupon(conn, mid, 1.78)
    # ikinci kupon maruziyet kapisini asmadan DOGRUDAN yazilir (merge'in
    # geride biraktigi hal — kayit siniri o an iki ayri mac goruyordu)
    conn.execute("INSERT INTO coupons (created_at, kind, total_price, "
                 "win_prob, ev, status, source) VALUES "
                 "('2026-07-24T06:00:34Z','single',1.84,0.5,0.08,'open','auto')")
    cid = conn.execute("SELECT MAX(id) FROM coupons").fetchone()[0]
    conn.execute("INSERT INTO coupon_legs (coupon_id, match_id, market, "
                 "outcome, price, prob) VALUES (?,?,'1x2','H',1.84,0.5)",
                 (cid, mid))
    conn.commit()

    monitor.print_monitor(conn)
    out = capsys.readouterr().out
    assert "CIFT MARUZIYET (M1)" in out
    assert "Atlético Madrid - Málaga" in out
