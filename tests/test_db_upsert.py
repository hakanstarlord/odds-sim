"""upsert_match dis kimlik guncellemesi (kod inceleme Y-08) ve baglanti
PRAGMA'lari (Y-11): WAL + busy timeout.
"""

from odds_sim import db


def test_upsert_external_id_guncellenir(conn):
    a = dict(league="E0", match_date="2026-08-08T19:00:00Z", home_team="A",
             away_team="B", source="the-odds-api", status="scheduled")
    db.upsert_match(conn, **a, external_id="eski")
    # saglayici ayni mac icin yeni event id yayinladi: skorlar yeni id ile
    # gelir — eski id'de kalinsaydi mac sonsuza dek acik kalirdi
    db.upsert_match(conn, **a, external_id="yeni")
    assert conn.execute("SELECT external_id FROM matches").fetchone()[0] == "yeni"
    # id'siz (NULL) guncelleme mevcut kimligi korur
    db.upsert_match(conn, **a)
    assert conn.execute("SELECT external_id FROM matches").fetchone()[0] == "yeni"


def test_upsert_season_doldurulur(conn):
    a = dict(league="E0", match_date="2026-08-08", home_team="A", away_team="B",
             source="football-data.co.uk", status="finished")
    db.upsert_match(conn, **a)
    db.upsert_match(conn, **a, season="2627")
    assert conn.execute("SELECT season FROM matches").fetchone()[0] == "2627"
    db.upsert_match(conn, **a)  # season'siz guncelleme silmez
    assert conn.execute("SELECT season FROM matches").fetchone()[0] == "2627"


def test_connect_wal_modu(tmp_path):
    conn = db.connect(tmp_path / "w.db")
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()
