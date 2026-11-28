"""O-14 migration iskeleti + O-13 revizyon sayaclari.

Kabul olcutleri (hakem matrisi): surum damgali sirali migration, taze
kurulum == migre edilmis eski DB (sema esitligi), kosum oncesi otomatik
yedek, egitim girdilerinin TUMUNU temsil eden sayac + carpisma testleri.
"""

import glob
import os
import sqlite3
import stat

import pytest

from odds_sim import db, panel


# 2026-07 oncesi "eski" sema: sonradan ALTER'la eklenen kolonlar yok.
# _migration_1'in gercekten calistigi yol bu fiksturle sinanir.
_ESKI_SEMA = """
CREATE TABLE matches (
    id INTEGER PRIMARY KEY, league TEXT NOT NULL, season TEXT,
    match_date TEXT NOT NULL, home_team TEXT NOT NULL, away_team TEXT NOT NULL,
    fthg INTEGER, ftag INTEGER, ftr TEXT,
    status TEXT NOT NULL DEFAULT 'finished', source TEXT NOT NULL,
    external_id TEXT,
    UNIQUE(league, match_date, home_team, away_team)
);
CREATE TABLE odds (
    id INTEGER PRIMARY KEY,
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    bookmaker TEXT NOT NULL, market TEXT NOT NULL, outcome TEXT NOT NULL,
    price REAL NOT NULL, fetched_at TEXT NOT NULL,
    UNIQUE(match_id, bookmaker, market, outcome, fetched_at)
);
CREATE TABLE predictions (
    id INTEGER PRIMARY KEY,
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    market TEXT NOT NULL, outcome TEXT NOT NULL, prob REAL NOT NULL,
    model TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(match_id, market, outcome, model)
);
CREATE TABLE coupons (
    id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, kind TEXT NOT NULL,
    total_price REAL NOT NULL, win_prob REAL NOT NULL, ev REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE coupon_legs (
    id INTEGER PRIMARY KEY,
    coupon_id INTEGER NOT NULL REFERENCES coupons(id) ON DELETE CASCADE,
    match_id INTEGER NOT NULL REFERENCES matches(id),
    market TEXT NOT NULL, outcome TEXT NOT NULL, price REAL NOT NULL,
    prob REAL NOT NULL, bookmaker TEXT, result TEXT
);
CREATE TABLE platform_quotes (
    id INTEGER PRIMARY KEY,
    leg_id INTEGER NOT NULL UNIQUE REFERENCES coupon_legs(id) ON DELETE CASCADE,
    price REAL NOT NULL, recorded_at TEXT NOT NULL
);
"""


def _tablo_semasi(conn, tablo):
    # cid HARIC tam satir (ad, tip, notnull, dflt_value, pk): ALTER kolonu
    # sona ekler, taze sema araya koyar — sira farki mesru. Salt (ad, tip)
    # kiyasi NOT NULL/DEFAULT kaybini gormezdi (inceleme bulgusu).
    kolonlar = {tuple(r[1:]) for r in conn.execute(f"PRAGMA table_info({tablo})")}
    # UNIQUE dahil index'ler: table_info UNIQUE'i hic gostermez — tablo
    # yeniden kurulurken dusen UNIQUE ancak burada yakalanir (upsert'lerin
    # ON CONFLICT'i o kisita dayanir). Ada degil (unique, origin, kolonlar)
    # uclusune bakilir ki autoindex numaralandirmasi yanlis alarm vermesin.
    indeksler = set()
    for r in conn.execute(f"PRAGMA index_list({tablo})"):
        cols = tuple(x[2] for x in conn.execute(f"PRAGMA index_info({r[1]})"))
        indeksler.add((r[2], r[3], cols))
    return kolonlar, indeksler


def test_taze_kurulum_guncel_surumle_damgalanir(conn):
    assert db.schema_version(conn) == db.SCHEMA_VERSION
    # tohum satirlarinin VARLIGI kilitlenir (data_revision yoksa da 0 dondugu
    # icin ">= 0" totolojiydi — inceleme bulgusu): tohum yoksa trigger'in
    # "UPDATE meta ... WHERE key" ifadesi sessiz no-op olur, sayac sonsuza
    # dek 0 kalir ve onbellek hic dusmez
    for t in ("matches", "odds", "predictions", "matches_trained"):
        row = conn.execute("SELECT value FROM meta WHERE key = ?",
                           (f"rev_{t}",)).fetchone()
        assert row is not None, f"rev_{t} tohumu eksik"
        assert int(row[0]) >= 0


def test_taze_kurulumda_migration_kosmaz_yedek_alinmaz(tmp_path, capsys):
    c = db.connect(tmp_path / "taze.db")
    db.init_db(c)
    c.close()
    assert "migration" not in capsys.readouterr().out
    assert glob.glob(str(tmp_path / "*.bak-mig*")) == []


def test_eski_db_migre_edilir_sema_taze_kurulumla_esit(tmp_path, capsys):
    eski = db.connect(tmp_path / "eski.db")
    eski.executescript(_ESKI_SEMA)
    eski.execute("INSERT INTO matches (league, match_date, home_team, away_team,"
                 " fthg, ftag, ftr, source) VALUES ('E0', '2024-01-01', 'A', 'B',"
                 " 1, 0, 'H', 't')")
    eski.commit()
    db.init_db(eski)
    out = capsys.readouterr().out
    assert "DB migration 1 uygulandi" in out  # kosumu loglanir (O-14)
    assert db.schema_version(eski) == db.SCHEMA_VERSION
    # veri korunur
    assert eski.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1

    taze = db.connect(tmp_path / "taze.db")
    db.init_db(taze)
    for tablo in ("matches", "odds", "predictions", "coupons",
                  "coupon_legs", "platform_quotes"):
        assert _tablo_semasi(eski, tablo) == _tablo_semasi(taze, tablo), tablo
    # trigger'lar eski DB'de de kurulur
    esk_trg = {r[0] for r in eski.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger'")}
    taz_trg = {r[0] for r in taze.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger'")}
    assert esk_trg == taz_trg and len(taz_trg) == 12
    eski.close()
    taze.close()


def test_yolsuz_memory_db_migre_edilir_yedek_atlanir(capsys):
    # db.py _backup_before_migration sozlesmesi: yol-suz (':memory:')
    # baglantida yedek atlanir, migration yine uygulanir
    c = sqlite3.connect(":memory:")
    c.executescript(_ESKI_SEMA)
    db.init_db(c)
    out = capsys.readouterr().out
    assert "DB migration 1 uygulandi" in out
    assert "yedek:" not in out  # log yalniz yedek varsa '(yedek: ...)' yazar
    assert db.schema_version(c) == db.SCHEMA_VERSION
    c.close()


def test_migration_oncesi_otomatik_yedek(tmp_path):
    eski = db.connect(tmp_path / "eski.db")
    eski.executescript(_ESKI_SEMA)
    eski.execute("INSERT INTO matches (league, match_date, home_team, away_team,"
                 " source) VALUES ('E0', '2024-01-01', 'A', 'B', 't')")
    eski.commit()
    db.init_db(eski)
    eski.close()
    yedekler = glob.glob(str(tmp_path / "eski.db.bak-mig0to*"))
    assert len(yedekler) == 1
    # yedek MIGRATION ONCESI hali tasir: yeni kolonlar yok, veri var
    bak = sqlite3.connect(yedekler[0])
    bak_cols = {r[1] for r in bak.execute("PRAGMA table_info(matches)")}
    assert "xg_h" not in bak_cols
    assert bak.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    assert bak.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    bak.close()


@pytest.mark.skipif(os.name != "posix", reason="dosya kipi POSIX'e ozgu")
def test_migration_yedegi_UMASK_GEVSEK_OLSA_DA_0600_dogar(tmp_path):
    """Yedek dogusta ozel olmali; sonraki dagitimin normalize etmesine kalmamali.

    2026-08-26 canli bulgusu: sqlite3.connect yedek dosyasini 0666 & ~umask
    ile yaratiyordu, yani 09:00 cron'unun umask 022'si altinda canli
    defterin TAM kopyasi 0644 dogdu (bak-mig3to4-20260826). Kardes
    yedeklerin 0600 gorunmesi yaniltiyordu: onlari SONRAKI dagitimda
    odds-secure-paths normalize etmisti. data/ 0700 oldugu icin bugun
    ULASILAMAZDI — bu derinlemesine savunmadir.
    """
    eski = db.connect(tmp_path / "eski.db")
    eski.executescript(_ESKI_SEMA)
    eski.commit()
    onceki = os.umask(0o022)   # cron'un tipik umask'i; testin ANLAMI budur
    try:
        db.init_db(eski)
    finally:
        os.umask(onceki)
    eski.close()
    yedekler = glob.glob(str(tmp_path / "eski.db.bak-mig0to*"))
    assert len(yedekler) == 1
    kip = stat.S_IMODE(os.stat(yedekler[0]).st_mode)
    assert kip == 0o600, f"yedek kipi {oct(kip)} — grup/dunya okuyabiliyor"


def test_yeni_semali_db_fail_closed(tmp_path):
    # OPS-02 (2026-08-10, sert fail-closed karari): DB koddan yeniyse eski
    # kod SESSIZCE calismaz — hicbir sey yazmadan aciklayici hatayla durur.
    # Senaryo: migration'li release sonrasi elle rollback.
    c = db.connect(tmp_path / "gelecek.db")
    db.init_db(c)
    c.execute("INSERT OR REPLACE INTO meta(key, value) "
              "VALUES ('schema_version', ?)", (str(db.SCHEMA_VERSION + 1),))
    c.commit()
    with pytest.raises(db.SchemaNewerError) as e:
        db.init_db(c)
    # mesaj iki surumu ve kurtarma yollarini soyler
    assert f"DB v{db.SCHEMA_VERSION + 1}" in str(e.value)
    assert "bak-mig" in str(e.value)
    # yazim OLMADI: surum degismedi, yedek dosyasi acilmadi
    assert db.schema_version(c) == db.SCHEMA_VERSION + 1
    assert glob.glob(str(tmp_path / "*.bak-mig*")) == []
    c.close()


def test_yedek_sema_ddlinden_once_alinir(tmp_path):
    # Codex OPS-02 ikinci bulgusu: executescript(SCHEMA) yedekten ONCE
    # kosuyordu — yedek "migration oncesi" degildi, yeni DDL'i (trigger'lar)
    # iceriyordu. Artik yedek SCHEMA'dan da once: eski semali DB'nin
    # yedeginde SCHEMA'nin 12 trigger'indan hicbiri olmamali.
    eski = db.connect(tmp_path / "eski.db")
    eski.executescript(_ESKI_SEMA)
    eski.commit()
    db.init_db(eski)
    eski.close()
    yedekler = glob.glob(str(tmp_path / "eski.db.bak-mig0to*"))
    assert len(yedekler) == 1
    bak = sqlite3.connect(yedekler[0])
    n_trigger = bak.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'"
    ).fetchone()[0]
    assert n_trigger == 0
    bak.close()


def test_init_db_idempotent(tmp_path, capsys):
    c = db.connect(tmp_path / "t.db")
    db.init_db(c)
    v = db.schema_version(c)
    rev = db.data_revision(c, "matches")
    db.init_db(c)  # ikinci kosum: no-op
    assert db.schema_version(c) == v
    assert db.data_revision(c, "matches") == rev
    assert "migration" not in capsys.readouterr().out
    assert glob.glob(str(tmp_path / "*.bak-mig*")) == []
    c.close()


def test_revizyon_sayaci_her_mutasyonda_artar(conn):
    r0 = db.data_revision(conn, "matches")
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-15T18:00:00Z",
                          home_team="A", away_team="B", status="scheduled",
                          source="t")
    conn.commit()
    r1 = db.data_revision(conn, "matches")
    assert r1 > r0                                    # ekleme
    conn.execute("UPDATE matches SET xg_h = 1.4, xg_a = 0.9, "
                 "xg_source = 'understat' WHERE id = ?", (mid,))
    conn.commit()
    r2 = db.data_revision(conn, "matches")
    assert r2 > r1   # xG geri-doldurmasi — eski anahtarin kor noktasi
    conn.execute("UPDATE matches SET home_team = 'A FK' WHERE id = ?", (mid,))
    conn.commit()
    r3 = db.data_revision(conn, "matches")
    assert r3 > r2   # ad duzeltmesi — eski anahtarin kor noktasi
    conn.execute("DELETE FROM matches WHERE id = ?", (mid,))
    conn.commit()
    assert db.data_revision(conn, "matches") > r3     # silme


def test_eski_anahtar_carpismasi_sayacla_cozulur(conn):
    # Eski anahtar SUM(fthg*10+ftag) idi: (1,0) ve (0,10) ayni toplami (10)
    # uretir — iki FARKLI skor duzeltmesi anahtari degistirmeyebilirdi.
    # Sayac monoton: her duzeltme anahtari degistirir.
    mid = db.upsert_match(conn, league="E0", match_date="2024-01-01",
                          home_team="A", away_team="B", fthg=1, ftag=0,
                          ftr="H", source="t")
    conn.commit()
    v0 = db.data_revision(conn, "matches")
    conn.execute("UPDATE matches SET fthg = 0, ftag = 10, ftr = 'A' "
                 "WHERE id = ?", (mid,))
    conn.commit()
    assert db.data_revision(conn, "matches") != v0


def test_panel_anahtari_yerinde_tahmin_guncellemesini_gorur(conn):
    # O-13'un belgeli boslugu: ayni mac+market+model tahmini yeniden yazilinca
    # COUNT(predictions) degismezdi, eski odds_data_version anahtari sabit
    # kalirdi. Revizyon sayaci UPDATE trigger'iyla artar.
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-15T18:00:00Z",
                          home_team="A", away_team="B", status="scheduled",
                          source="t")
    db.upsert_prediction(conn, mid, "1x2", "H", 0.50, "m", "2026-08-14T06:00Z")
    conn.commit()
    v0 = panel.odds_data_version(conn)
    db.upsert_prediction(conn, mid, "1x2", "H", 0.55, "m", "2026-08-15T06:00Z")
    conn.commit()
    assert panel.odds_data_version(conn) != v0


def test_model_anahtari_scheduled_churnunden_etkilenmez(conn):
    # daily/fetch-closing scheduled fikstürü her koşumda AYNI değerlerle
    # yeniden upsert eder; UPDATE trigger'ı değer değişmese de ateşlenir.
    # Genel sayaç artar (bilinçli) ama model anahtarı eğitime daraltılmış
    # sayacı okur — eğitim verisi değişmeden model önbelleği düşmemeli.
    db.upsert_match(conn, league="E0", match_date="2026-08-15T18:00:00Z",
                    home_team="A", away_team="B", status="scheduled",
                    source="t")
    conn.commit()
    v0 = panel.model_data_version(conn)
    g0 = db.data_revision(conn, "matches")
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-15T18:00:00Z",
                          home_team="A", away_team="B", status="scheduled",
                          source="t")  # birebir ayni yeniden-upsert
    conn.commit()
    assert panel.model_data_version(conn) == v0   # model anahtari sabit
    assert db.data_revision(conn, "matches") > g0  # genel sayac isler
    # scheduled -> finished gecisi EGITIM verisidir: anahtar dusmeli
    conn.execute("UPDATE matches SET fthg = 2, ftag = 0, ftr = 'H', "
                 "status = 'finished' WHERE id = ?", (mid,))
    conn.commit()
    assert panel.model_data_version(conn) != v0


def test_model_anahtari_xg_geri_doldurmasini_gorur(conn):
    mid = db.upsert_match(conn, league="E0", match_date="2024-01-01",
                          home_team="A", away_team="B", fthg=2, ftag=1,
                          ftr="H", source="t")
    conn.commit()
    v0 = panel.model_data_version(conn)
    conn.execute("UPDATE matches SET xg_h = 1.8, xg_a = 0.7, "
                 "xg_source = 'understat' WHERE id = ?", (mid,))
    conn.commit()
    assert panel.model_data_version(conn) != v0
