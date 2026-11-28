"""Fikstur tarih degisikligi hizalamasi (align_scheduled_match).

The Odds API sezon fiksturunu yer tutucu tarihle yayinlayip sonra
kesinlestirir; UNIQUE anahtar tarihi icerdiginden dogrudan upsert kopya
mac yaratirdi (2026-07-24 kesfi: 14 ciftte hayalet kayit, birinde
maruziyet korumasi delinip cift kupon acildi).
"""

from odds_sim import db


def _sched(conn, date, home="Atletico", away="Malaga", eid=None):
    return db.upsert_match(conn, league="SP1", match_date=date,
                           home_team=home, away_team=away,
                           source="the-odds-api", status="scheduled",
                           external_id=eid)


def test_align_tarih_degisikligini_mevcut_kayda_uygular(conn):
    old_id = _sched(conn, "2026-08-16T19:00:00Z", eid="aaa")
    db.insert_odds(conn, old_id, "bet365", "1x2", "H", 1.80,
                   "2026-07-19T09:00:00Z")
    n = db.align_scheduled_match(conn, league="SP1",
                                 match_date="2026-08-19T19:00:00Z",
                                 home_team="Atletico", away_team="Malaga",
                                 external_id="bbb")
    new_id = _sched(conn, "2026-08-19T19:00:00Z", eid="bbb")
    assert n == 1 and new_id == old_id           # ayni kayit tasindi
    rows = conn.execute("SELECT match_date, external_id FROM matches "
                        "WHERE home_team='Atletico'").fetchall()
    assert rows == [("2026-08-19T19:00:00Z", "bbb")]
    # eski oranlar kayitta durur (fiyat tarihi kaybolmaz)
    assert conn.execute("SELECT COUNT(*) FROM odds WHERE match_id=?",
                        (old_id,)).fetchone()[0] == 1


def test_align_olusmus_kopyayi_birlestirir(conn):
    # kopya cift zaten olusmus: eski (hayalet, kuponlu) + yeni kayit
    old_id = _sched(conn, "2026-08-16T19:00:00Z", eid="aaa")
    new_id = _sched(conn, "2026-08-19T19:00:00Z", eid="bbb")
    db.insert_odds(conn, old_id, "bet365", "1x2", "H", 1.80,
                   "2026-07-19T09:00:00Z")
    db.insert_odds(conn, new_id, "bet365", "1x2", "H", 1.75,
                   "2026-07-24T09:00:00Z")
    cur = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source)
           VALUES ('2026-07-19T09:05:00Z','single',1.8,0.6,0.08,'open','auto')""")
    conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome, price, prob)
           VALUES (?, ?, '1x2', 'H', 1.8, 0.6)""", (cur.lastrowid, old_id))
    # cakisan tahmin: hedefteki (daha guncel egitim) kalmali
    for mid, prob in ((old_id, 0.58), (new_id, 0.61)):
        conn.execute(
            """INSERT INTO predictions (match_id, market, outcome, prob, model, created_at)
               VALUES (?, '1x2', 'H', ?, 'dc-test', '2026-07-19T09:00:00Z')""",
            (mid, prob))
    n = db.align_scheduled_match(conn, league="SP1",
                                 match_date="2026-08-19T19:00:00Z",
                                 home_team="Atletico", away_team="Malaga",
                                 external_id="bbb")
    assert n == 1
    assert conn.execute("SELECT COUNT(*) FROM matches "
                        "WHERE home_team='Atletico'").fetchone()[0] == 1
    # kupon ayagi gercek kayda tasindi; hayalete bagli hicbir sey kalmadi
    assert conn.execute("SELECT match_id FROM coupon_legs").fetchall() == [(new_id,)]
    assert conn.execute("SELECT COUNT(*) FROM odds WHERE match_id=?",
                        (new_id,)).fetchone()[0] == 2  # iki fetch ani birlesti
    assert conn.execute("SELECT prob FROM predictions").fetchall() == [(0.61,)]


def test_align_tolerans_disina_dokunmaz(conn):
    # sezonun rovans maci (ayni cift, aylar sonra) ayri kayit KALMALI
    _sched(conn, "2026-08-16T19:00:00Z", eid="ilk")
    n = db.align_scheduled_match(conn, league="SP1",
                                 match_date="2027-01-10T19:00:00Z",
                                 home_team="Atletico", away_team="Malaga")
    _sched(conn, "2027-01-10T19:00:00Z", eid="rovans")
    assert n == 0
    assert conn.execute("SELECT COUNT(*) FROM matches "
                        "WHERE home_team='Atletico'").fetchone()[0] == 2


def test_align_finished_maca_dokunmaz(conn):
    # tarihsel (finished) kayit hizalamaya girmez
    db.upsert_match(conn, league="SP1", match_date="2026-08-14T19:00:00Z",
                    home_team="Atletico", away_team="Malaga",
                    source="ext", status="finished", fthg=2, ftag=0, ftr="H")
    n = db.align_scheduled_match(conn, league="SP1",
                                 match_date="2026-08-19T19:00:00Z",
                                 home_team="Atletico", away_team="Malaga")
    assert n == 0
