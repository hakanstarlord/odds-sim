"""Kart veri hatti (migration 4, 2026-08-25).

2026-08-25 model-veri denetiminin bulgusu: korner ve IY/MS modelleri ZATEN
canlida, kart ise TEK gercekten yeni model — ve verisi her gun indirdigimiz
FD dosyasinda (HY/AY/HR/AR) duruyor ama semada kolon olmadigi icin okunmadan
ATILIYORDU. Bu dosya o hattin dort halkasini kilitler:

    FD ingest -> upsert (COALESCE) -> merge backfill -> sync_match_stats

DOKTRIN: kart, korner ve ilk yariyla AYNI SINIF olcumdur (kapili bir SONUC
degil). Tam zaman skoru bilerek bu sinifin DISINDADIR — onu capraz-kaynak
kapisi altinda fetch_scores yazar.

BUGUN TUKETICISI YOKTUR (kart modeli yazilmadi); 2026-08-24'te acilan totals
kanit boru hattiyla ayni sinif bir VERI HATTIDIR.
"""

import sqlite3
from pathlib import Path

import pandas as pd

from odds_sim import db, football_data_uk as fd, settle


# Kart kolonlari OLMAYAN sema: migration 4'un gercekten calistigi yol.
_KARTSIZ_SEMA = """
CREATE TABLE matches (
    id INTEGER PRIMARY KEY, league TEXT NOT NULL, season TEXT,
    match_date TEXT NOT NULL, home_team TEXT NOT NULL, away_team TEXT NOT NULL,
    fthg INTEGER, ftag INTEGER, ftr TEXT, hc INTEGER, ac INTEGER,
    hthg INTEGER, htag INTEGER, htr TEXT,
    xg_h REAL, xg_a REAL, xg_source TEXT, xg_probed_at TEXT,
    status TEXT NOT NULL DEFAULT 'finished', source TEXT NOT NULL,
    external_id TEXT, void_reason TEXT,
    UNIQUE(league, match_date, home_team, away_team)
);
"""


def _kart_kolonlari(conn) -> set[str]:
    return {r[1] for r in conn.execute("PRAGMA table_info(matches)")} & {
        "hy", "ay", "hr", "ar"}


# --- 1. MIGRATION -------------------------------------------------------

def test_migration_4_kart_kolonlarini_ekler(tmp_path):
    yol = tmp_path / "eski.db"
    eski = sqlite3.connect(yol)
    eski.executescript(_KARTSIZ_SEMA)
    eski.execute("INSERT INTO matches (league, match_date, home_team, away_team,"
                 " fthg, ftag, ftr, hc, source) VALUES"
                 " ('E0','2026-08-01','A','B',1,0,'H',5,'football-data.co.uk')")
    eski.commit()
    assert _kart_kolonlari(eski) == set()   # baslangicta YOK
    eski.close()

    conn = db.connect(yol)
    db.init_db(conn)
    assert _kart_kolonlari(conn) == {"hy", "ay", "hr", "ar"}
    assert db.schema_version(conn) == db.SCHEMA_VERSION
    # mevcut olcum korunur: migration veri kaybettirmez
    assert conn.execute("SELECT hc FROM matches").fetchone()[0] == 5


def test_migration_4_FONKSIYONU_idempotent(tmp_path):
    """_migration_4'un KENDI muhafizini olcer.

    DIKKAT — bu testin ilk yazimi adini tasidigi seyi OLCMUYORDU: iki kez
    init_db cagirmak yetmez, cunku ikinci cagri 'v >= SCHEMA_VERSION' dalinda
    migration dongusune HIC girmez ve _migration_4 ikinci kez CAGRILMAZ.
    Yani ALTER'in tekrarlanmamasini saglayan sey fonksiyonun muhafizi degil
    kosucunun surum damgasi olurdu; muhafiz silinse test yine yesil kalirdi.
    Bu yuzden fonksiyon DOGRUDAN iki kez cagrilir."""
    conn = db.connect(tmp_path / "eski.db")
    conn.executescript(_KARTSIZ_SEMA)
    db._migration_4(conn)
    db._migration_4(conn)          # muhafiz yoksa "duplicate column name" atar
    assert _kart_kolonlari(conn) == {"hy", "ay", "hr", "ar"}


def test_migration_4_GERCEK_v3_DB_yukseltir(tmp_path):
    """Sadece migration 4'un kaydini (SCHEMA_VERSION + MIGRATIONS girdisi) olcer.

    DIKKAT — kartsiz fikstur TEK BASINA yetmez: icinde 'meta' tablosu
    olmadigi icin init_db surumu 0 sayar ve migration 1..4'un TAMAMINI kosar,
    yani '4' girdisi ozel olarak kanitlanmis olmaz. Burada DB bilerek
    surum 3'e damgalanir; boylece kosan TEK migration 4'tur."""
    yol = tmp_path / "v3.db"
    eski = sqlite3.connect(yol)
    eski.executescript(_KARTSIZ_SEMA)
    eski.executescript(
        "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);"
        "INSERT INTO meta (key, value) VALUES ('schema_version', '3');")
    eski.commit()
    eski.close()

    conn = db.connect(yol)
    db.init_db(conn)
    assert _kart_kolonlari(conn) == {"hy", "ay", "hr", "ar"}
    assert db.schema_version(conn) == 4


def test_taze_kurulum_ve_migre_edilmis_sema_AYNI(tmp_path):
    """Migration 4'un SCHEMA ile ayrismadigini kilitler.

    Kolonu SCHEMA'ya ekleyip migration yazmayi (ya da tersini) unutmak bu
    depoda 'yeni tablo ekleyen surum schema_version'i degistirmez' sinifiyla
    ayni koru noktadir; sekil karsilastirmasi onu gorunur kilar."""
    eski_yol = tmp_path / "eski.db"
    e = sqlite3.connect(eski_yol)
    e.executescript(_KARTSIZ_SEMA)
    e.commit()
    e.close()
    migre = db.connect(eski_yol)
    db.init_db(migre)

    taze = db.connect(tmp_path / "taze.db")
    db.init_db(taze)

    def sekil(c):
        return {r[1] for r in c.execute("PRAGMA table_info(matches)")}

    assert sekil(migre) == sekil(taze)


# --- 2. FD INGEST -------------------------------------------------------

def test_fd_ingest_kart_kolonlarini_yazar(conn):
    df = pd.DataFrame({
        "Date": ["2026-08-08"], "HomeTeam": ["A"], "AwayTeam": ["B"],
        "FTHG": [1], "FTAG": [0], "FTR": ["H"],
        "HY": [3], "AY": [2], "HR": [0], "AR": [1],
    })
    fd.store_season(conn, "E0", "2627", df)
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches").fetchone() == (3, 2, 0, 1)


def test_fd_kart_kolonu_YOKSA_satir_dusmez(conn):
    """Opsiyonel-kolon sozlesmesi: HC/AC ile ayni.

    FD dosyalarinin hepsinde kart kolonu olmayabilir (ek-lig dosyalari
    tasimaz). Kolon yoklugu lig-sezon dongusunu KIRMAMALI, yalnizca NULL
    birakmali — aksi halde tek bir eksik kolon tum ligi dusururdu."""
    df = pd.DataFrame({
        "Date": ["2026-08-08"], "HomeTeam": ["A"], "AwayTeam": ["B"],
        "FTHG": [1], "FTAG": [0], "FTR": ["H"],
    })
    n, _ = fd.store_season(conn, "E0", "2627", df)
    assert n == 1
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches").fetchone() == (None, None, None, None)


def test_fd_bozuk_kart_hucresi_maci_dusurmez(conn):
    df = pd.DataFrame({
        "Date": ["2026-08-08"], "HomeTeam": ["A"], "AwayTeam": ["B"],
        "FTHG": [1], "FTAG": [0], "FTR": ["H"],
        "HY": ["bozuk"], "AY": [2], "HR": [None], "AR": [1],
    })
    n, _ = fd.store_season(conn, "E0", "2627", df)
    assert n == 1
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches").fetchone() == (None, 2, None, 1)


# --- 3. UPSERT COALESCE -------------------------------------------------

def test_upsert_kart_olcumunu_NULL_ile_EZMEZ(conn):
    """Somut senaryo: ayni mac satirina once FD (kartli) sonra AF (kartsiz)
    yazar. COALESCE olmasaydi ikinci yazim olcumu silerdi."""
    ortak = dict(league="T1", match_date="2026-08-16", home_team="A",
                 away_team="B", source="football-data.co.uk")
    db.upsert_match(conn, hy=3, ay=2, hr=1, ar=0, fthg=1, ftag=0, ftr="H", **ortak)
    db.upsert_match(conn, fthg=1, ftag=0, ftr="H", **ortak)      # kartsiz tekrar
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches").fetchone() == (3, 2, 1, 0)


def test_upsert_kart_bos_satiri_SONRADAN_doldurur(conn):
    ortak = dict(league="T1", match_date="2026-08-16", home_team="A",
                 away_team="B", source="api-football")
    db.upsert_match(conn, fthg=1, ftag=0, ftr="H", **ortak)
    db.upsert_match(conn, hy=4, ay=1, hr=0, ar=0, **ortak)
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches").fetchone() == (4, 1, 0, 0)


# --- 4. MERGE BACKFILL --------------------------------------------------

def test_merge_kart_olcumunu_HEDEFE_TASIR(conn):
    """Amedspor sinifi: capraz-kaynak ikizinde FD satiri kartli, AF satiri
    kartsiz. Katlama kart olcumunu SESSIZCE yok etmemeli."""
    hedef = db.upsert_match(conn, league="T1", match_date="2026-08-16",
                            home_team="Amed", away_team="Erzurumspor FK",
                            source="api-football", fthg=3, ftag=0, ftr="H")
    conn.execute("UPDATE matches SET xg_h=1.15 WHERE id=?", (hedef,))
    kaynak = db.upsert_match(conn, league="T1", match_date="2026-08-16",
                             home_team="Amedspor", away_team="Erzurumspor FK",
                             source="football-data.co.uk", fthg=3, ftag=0,
                             ftr="H", hc=4, ac=4, hy=2, ay=5, hr=0, ar=1)
    dolan = db.merge_match_records(conn, hedef, kaynak)
    assert conn.execute(
        "SELECT hy, ay, hr, ar, hc FROM matches WHERE id=?",
        (hedef,)).fetchone() == (2, 5, 0, 1, 4)
    # gorunurluk: hangi kolonlarin kazanildigi RAPORLANIR (sessiz katlama yok)
    assert {"hy", "ay", "hr", "ar"} <= set(dolan)


def test_merge_hedefteki_karti_EZMEZ(conn):
    """POLITIKA: hedef kazanir, kaynak yalnizca NULL'lari doldurur."""
    hedef = db.upsert_match(conn, league="T1", match_date="2026-08-16",
                            home_team="Amed", away_team="X",
                            source="api-football", fthg=1, ftag=0, ftr="H",
                            hy=9, ay=9)
    kaynak = db.upsert_match(conn, league="T1", match_date="2026-08-16",
                             home_team="Amedspor", away_team="X",
                             source="football-data.co.uk", fthg=1, ftag=0,
                             ftr="H", hy=2, ay=5, hr=0, ar=1)
    db.merge_match_records(conn, hedef, kaynak)
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches WHERE id=?",
        (hedef,)).fetchone() == (9, 9, 0, 1)


# --- 5. ARSIV -> CANLI KOPYALAMA ---------------------------------------

def _ikiz(conn, *, canli_hc=None, canli_hy=None):
    """Canli (odds-api) satir + arsiv ikizi kurar; canli satirin id'sini doner."""
    canli = db.upsert_match(conn, league="E0", match_date="2026-08-08T18:30:00Z",
                            home_team="Man City", away_team="Arsenal",
                            source="the-odds-api", status="settled",
                            fthg=2, ftag=1, ftr="H", hc=canli_hc, hy=canli_hy)
    db.upsert_match(conn, league="E0", match_date="2026-08-08",
                    home_team="Man City", away_team="Arsenal",
                    source="football-data.co.uk", status="finished",
                    fthg=2, ftag=1, ftr="H", hc=7, ac=3,
                    hthg=1, htag=0, htr="H", hy=2, ay=4, hr=0, ar=1)
    conn.commit()
    return canli


def test_sync_AD_KOPRUSU_uzerinden_kart_kopyalar(conn):
    """sync_match_stats'in VAR OLMA SEBEBI iki ad evreninin farkli olmasidir.

    Testlerin tamami birebir ayni adi kullanirsa 'teams.map_name' dali HIC
    kosmaz ve fonksiyon sadece esitlik dalinda olculmus olur. Gercek vaka:
    canli odds-api 'Atletico Madrid' derken arsiv (football-data) 'Ath
    Madrid' der."""
    canli = db.upsert_match(conn, league="SP1",
                            match_date="2026-08-09T18:30:00Z",
                            home_team="Atletico Madrid", away_team="Malaga",
                            source="the-odds-api", status="settled",
                            fthg=2, ftag=0, ftr="H")
    db.upsert_match(conn, league="SP1", match_date="2026-08-09",
                    home_team="Ath Madrid", away_team="Malaga",
                    source="football-data.co.uk", status="finished",
                    fthg=2, ftag=0, ftr="H", hc=6, ac=2,
                    hthg=1, htag=0, htr="H", hy=1, ay=3, hr=0, ar=0)
    conn.commit()
    assert settle.sync_match_stats(conn) == 1
    assert conn.execute(
        "SELECT hc, hy, ay FROM matches WHERE id=?",
        (canli,)).fetchone() == (6, 1, 3)


def test_sync_KARDES_KOLON_bos_kalirsa_satir_DONMAZ(conn):
    """Temsilci-kolon hatasinin bir seviye asagidaki tekrari.

    FD'nin _stat'i HUCRE BAZINDA calisir: HY saglam / AY bozuk bir satir
    gercekten olusur (test_fd_bozuk_kart_hucresi_maci_dusurmez bunu zaten
    kanitliyor). Tetik yalniz 'hy'ye bakarsa, hy dolduktan sonra satir bir
    daha HIC taranmaz ve AY sonradan duzelse bile kalici bos kalir."""
    canli = db.upsert_match(conn, league="E0",
                            match_date="2026-08-08T18:30:00Z",
                            home_team="Man City", away_team="Arsenal",
                            source="the-odds-api", status="settled",
                            fthg=2, ftag=1, ftr="H", hc=7, ac=3,
                            hthg=1, htag=0, htr="H", hy=3)   # ay/hr/ar BOS
    arsiv = db.upsert_match(conn, league="E0", match_date="2026-08-08",
                            home_team="Man City", away_team="Arsenal",
                            source="football-data.co.uk", status="finished",
                            fthg=2, ftag=1, ftr="H", hc=7, ac=3,
                            hthg=1, htag=0, htr="H", hy=3)
    conn.commit()
    # arsiv sonradan tamamlanir (FD dosyasi tazelendi)
    conn.execute("UPDATE matches SET ay=5, hr=0, ar=1 WHERE id=?", (arsiv,))
    conn.commit()
    assert settle.sync_match_stats(conn) == 1
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches WHERE id=?",
        (canli,)).fetchone() == (3, 5, 0, 1)


def test_sync_match_stats_karti_arsivden_kopyalar(conn):
    canli = _ikiz(conn)
    assert settle.sync_match_stats(conn) == 1
    assert conn.execute(
        "SELECT hc, ac, htr, hy, ay, hr, ar FROM matches WHERE id=?",
        (canli,)).fetchone() == (7, 3, "H", 2, 4, 0, 1)


def test_sync_KORNERI_DOLU_kartsiz_satiri_ATLAMAZ(conn):
    """Secim sartinin genisletilmesinin ta kendisi.

    Eski sart 'hc IS NULL OR htr IS NULL' idi. Migration 4'ten ONCE
    sonuclanmis maclarin korneri ve ilk yarisi ZATEN doludur, yani o sart
    altinda satir bir daha HIC taranmaz ve kart kolonlari KALICI olarak bos
    kalirdi — hattin en sinsi kirilma noktasi budur."""
    canli = _ikiz(conn, canli_hc=7, canli_hy=None)
    conn.execute("UPDATE matches SET ac=3, hthg=1, htag=0, htr='H' WHERE id=?",
                 (canli,))
    conn.commit()
    assert settle.sync_match_stats(conn) == 1
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches WHERE id=?",
        (canli,)).fetchone() == (2, 4, 0, 1)


def test_sync_ARSIV_KAZANIR_canlidaki_degeri_tazeler(conn):
    """ALAN -> KAYNAK sozlesmesi: korner/IY/kart yalniz arsiv ikizinden gelir.

    Canli (odds-api) satirdaki ayni kolonlar zaten bir onceki sync'in
    KOPYASIDIR, ozgun olcum degil — dolayisiyla arsiv tazelendiginde canli
    satir da tazelenir. (hc icin 2026-08-25 oncesinde de boyleydi; kart
    kolonlari ayni sozlesmeye KATILIR, yeni bir politika getirmez.)"""
    canli = _ikiz(conn, canli_hy=8)
    settle.sync_match_stats(conn)
    assert conn.execute(
        "SELECT hy, ay FROM matches WHERE id=?", (canli,)).fetchone() == (2, 4)


def test_sync_DEGISIKLIK_YOKSA_YAZMAZ_onbellegi_dusurmez(conn):
    """No-op korumasi — tetigi genisletmenin urettigi regresyonun kilidi.

    Genis tetik yuzunden, arsiv ikizinde de kart yoksa satir HER kosumda
    yeniden secilir. Kosulsuz UPDATE, degeri degismese bile IKI GERCEK
    onbellegi dusururdu (ilk yazimda gerekce YANLIS onbellegi gosteriyordu —
    panel.odds_data_version 'odds'+'predictions' okur, rev_matches'i DEGIL;
    adversaryel inceleme yakaladi):
      - trg_rev_matches_u    -> rev_matches         -> panel_api._sonuc_paketi
      - trg_rev_matches_trained_u (WHEN NEW.ftr IS NOT NULL; sonuclanmis
        satirin ftr'si DOLUDUR) -> rev_matches_trained -> MODEL onbellegi
        (panel.model_data_version, 0,5-2,1 sn yeniden fit) — pahali olan bu."""
    canli = db.upsert_match(conn, league="E0",
                            match_date="2026-08-08T18:30:00Z",
                            home_team="Man City", away_team="Arsenal",
                            source="the-odds-api", status="settled",
                            fthg=2, ftag=1, ftr="H", hc=7, ac=3,
                            hthg=1, htag=0, htr="H")
    # arsiv ikizi KARTSIZ: hy hep NULL kalacak, yani satir her kosumda secilir
    db.upsert_match(conn, league="E0", match_date="2026-08-08",
                    home_team="Man City", away_team="Arsenal",
                    source="football-data.co.uk", status="finished",
                    fthg=2, ftag=1, ftr="H", hc=7, ac=3,
                    hthg=1, htag=0, htr="H")
    conn.commit()
    assert settle.sync_match_stats(conn) == 0          # yazim YOK
    rev0 = (db.data_revision(conn, "matches"),
            db.data_revision(conn, "matches_trained"))
    assert settle.sync_match_stats(conn) == 0          # tekrar: yine yazim yok
    assert (db.data_revision(conn, "matches"),
            db.data_revision(conn, "matches_trained")) == rev0   # IKISI DE SABIT
    assert conn.execute(
        "SELECT hy FROM matches WHERE id=?", (canli,)).fetchone()[0] is None


def test_sync_TAM_ZAMAN_skorunu_TASIMAZ(conn):
    """Sinir kontrolu: kart eklendi diye skor kapisi yan yoldan acilmadi.

    fthg/ftag/ftr'yi fetch_scores capraz-kaynak kapisi altinda yazar
    (34h tek-kaynak / 72h void); sync_match_stats onlara DOKUNMAMALI."""
    canli = db.upsert_match(conn, league="E0",
                            match_date="2026-08-08T18:30:00Z",
                            home_team="Man City", away_team="Arsenal",
                            source="the-odds-api", status="settled")
    db.upsert_match(conn, league="E0", match_date="2026-08-08",
                    home_team="Man City", away_team="Arsenal",
                    source="football-data.co.uk", status="finished",
                    fthg=2, ftag=1, ftr="H", hy=2, ay=4)
    conn.commit()
    settle.sync_match_stats(conn)
    row = conn.execute(
        "SELECT fthg, ftag, ftr, hy FROM matches WHERE id=?", (canli,)).fetchone()
    assert row[:3] == (None, None, None)   # skor TASINMADI
    assert row[3] == 2                     # kart TASINDI


# --- 6. SIFIR TUZAGI ----------------------------------------------------

def test_kart_SIFIRI_gecerli_olcumdur_dort_halkada_da_elenmez(conn):
    """0 kart GECERLI bir olcumdur ama Python'da falsy — klasik sessiz kayip.

    Kirmizi kart kolonlari (hr/ar) maclarin ezici cogunlugunda 0'dir, yani
    bu ozel deger DEGIL, NORMAL HALDIR. Hatti dort halkada da 'yok' ile
    'sifir' ayrimi uzerinde kilitleriz:
      1) _stat  -> int(float("0")) == 0, None DEGIL
      2) upsert -> SQL COALESCE NULL'a bakar, falsy'ye DEGIL
      3) merge  -> 'h is None and k is not None' (truthiness DEGIL)
      4) sync   -> 'a if a is not None else m' (truthiness DEGIL)
    Herhangi biri 'if k:' kalibina kayarsa bu test kirilir."""
    # 1) FD ingest: sifir yazilmali, None degil
    df = pd.DataFrame({
        "Date": ["2026-08-08"], "HomeTeam": ["A"], "AwayTeam": ["B"],
        "FTHG": [1], "FTAG": [0], "FTR": ["H"],
        "HY": [0], "AY": [0], "HR": [0], "AR": [0],
    })
    fd.store_season(conn, "E0", "2627", df)
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches").fetchone() == (0, 0, 0, 0)

    # 2) upsert: sifir olcumu sonraki kartsiz yazimda KORUNUR
    db.upsert_match(conn, league="E0", match_date="2026-08-08",
                    home_team="A", away_team="B",
                    source="football-data.co.uk", fthg=1, ftag=0, ftr="H")
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches").fetchone() == (0, 0, 0, 0)

    # 3) merge: kaynaktaki SIFIR hedefteki NULL'u doldurmali
    hedef = db.upsert_match(conn, league="T1", match_date="2026-08-16",
                            home_team="Amed", away_team="X",
                            source="api-football", fthg=1, ftag=0, ftr="H")
    kaynak = db.upsert_match(conn, league="T1", match_date="2026-08-16",
                             home_team="Amedspor", away_team="X",
                             source="football-data.co.uk", fthg=1, ftag=0,
                             ftr="H", hy=0, ay=0, hr=0, ar=0)
    dolan = db.merge_match_records(conn, hedef, kaynak)
    assert {"hy", "ay", "hr", "ar"} <= set(dolan)     # SIFIR da "dolan"dir
    assert conn.execute(
        "SELECT hy, ay, hr, ar FROM matches WHERE id=?",
        (hedef,)).fetchone() == (0, 0, 0, 0)

    # 4) sync: arsivdeki SIFIR canli satira TASINIR ve no-op korumasi
    #    sifiri "degismedi" saymaz
    canli = db.upsert_match(conn, league="SP1",
                            match_date="2026-08-09T18:30:00Z",
                            home_team="Celta", away_team="Alaves",
                            source="the-odds-api", status="settled",
                            fthg=1, ftag=1, ftr="D")
    db.upsert_match(conn, league="SP1", match_date="2026-08-09",
                    home_team="Celta", away_team="Alaves",
                    source="football-data.co.uk", status="finished",
                    fthg=1, ftag=1, ftr="D", hc=0, ac=0,
                    hthg=0, htag=0, htr="D", hy=0, ay=0, hr=0, ar=0)
    conn.commit()
    assert settle.sync_match_stats(conn) == 1         # SIFIR yazim SAYILIR
    assert conn.execute(
        "SELECT hc, ac, hy, ay, hr, ar FROM matches WHERE id=?",
        (canli,)).fetchone() == (0, 0, 0, 0, 0, 0)


# --- 7. GELECEGE DONUK CIRCIR -------------------------------------------

def test_MIGRATIONS_numaralari_SCHEMA_VERSION_ile_kilitli():
    """Migration'i SCHEMA'ya ekleyip KAYDETMEYI unutma sinifini kokten kapatir.

    Adversaryel inceleme (2026-08-25) bu boslugu somut mutasyonla gosterdi:
    ALTER'lar _migration_1'e tasinip SCHEMA_VERSION 3'te birakilinca ve
    MIGRATIONS'tan 4. kayit silinince 982 testin HICBIRI kirilmiyordu — oysa
    canli (surum damgali) bir DB'de init_db 'v >= SCHEMA_VERSION' dalina
    girip kolonlari HIC eklemez ve ilk FD ingest'i 'no column named hy' ile
    patlar (cmd_daily zinciri duser).

    Bu, deponun belgeli "hatali konfigurasyon testi KIRMAZ, testi ORTADAN
    KALDIRIR" sinifinin ucuncu tekrariydi (onceki ikisi: SPLIT_IDENTITIES ve
    CROSS_LEAGUE_IDENTITIES tablolari). Tek satirlik iddia sinifi kapatir ve
    HER gelecek migration icin kendiliginden calisir."""
    numaralar = [n for n, _, _ in db.MIGRATIONS]
    assert numaralar == list(range(1, db.SCHEMA_VERSION + 1)), (
        f"MIGRATIONS numaralari {numaralar}, SCHEMA_VERSION {db.SCHEMA_VERSION} "
        "— sirali/bosluksuz olmali ve sonuncusu SCHEMA_VERSION'a esit olmali")
    # aciklama alanlari bos olmasin (migration gunlugu operatore basilir)
    assert all(str(d).strip() for _, d, _ in db.MIGRATIONS)


def test_TEST_KOSUMU_gercek_deftere_baglanamaz(tmp_path):
    """conftest._db_izolasyonu fixture'inin KENDISINI kilitler.

    Fixture bir KONFIGURASYONDUR: silinirse hicbir test kirilmaz, yalnizca
    testler sessizce gercek data/odds_sim.db'ye baglanmaya baslar ve bekleyen
    migration'lar orada uygulanir (2026-08-25'te birebir yasandi: yerel defter
    v3 -> v4). Bu, deponun belgeli "hatali konfigurasyon testi KIRMAZ, testi
    ORTADAN KALDIRIR" sinifidir — o yuzden konfigurasyonun kendisi iddia edilir.

    Migration'la dogrudan ilgili: SCHEMA_VERSION'i her artiran tur bu tehlikeyi
    yeniden acar, ve tehlikenin bedeli "dagitim oncesi canli kopya provasi"
    doktrininde en yuksektir (uretim anlik goruntusu tam da o yola konur)."""
    import os

    yol = os.environ.get("ODDS_DB_PATH")
    assert yol, "ODDS_DB_PATH ayarli degil — testler GERCEK deftere baglanir"
    varsayilan = (Path(db.__file__).resolve().parent.parent
                  / "data" / "odds_sim.db")
    assert Path(yol).resolve() != varsayilan.resolve(), (
        f"ODDS_DB_PATH gercek defteri gosteriyor: {yol}")
    # ve gercekten yazilabilir gecici bir yol olmali
    c = db.connect()
    db.init_db(c)
    assert db.schema_version(c) == db.SCHEMA_VERSION
    c.close()
