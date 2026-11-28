"""align_scheduled_match — TAKIM ADI degisikligi ekseni (2026-07-29).

Tarih kaymasi ekseni test_db_upsert.py'de. Buradaki senaryo: saglayici bir
macin takim adini duzeltince eski kaydin bulunamayip IKINCI satir acilmasi
(hayalet kayit). Tetikleyici gercek vaka: T1 2026-08-14 Galatasaray -
'Akhisar Belediyespor', gercekte rakip Corum FK.

En kritik testler BIRLESTIRMEMESI gerekenlerdir — kural gevsek olursa
gercekten farkli maclar birlesir ve bu SESSIZ bir veri kaybidir.
"""

import sqlite3

import pytest

from odds_sim import db


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    db.init_db(c)
    return c


def _ekle(conn, **kw):
    kw.setdefault("league", "T1")
    kw.setdefault("status", "scheduled")
    kw.setdefault("source", "the-odds-api")
    return db.upsert_match(conn, **kw)


def _maclar(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT league, match_date, home_team, away_team FROM matches ORDER BY id")]


# ---- BIRLESTIRMELI ---------------------------------------------------------

def test_ad_degisikligi_external_id_ile(conn):
    """R1: saglayici id'yi korur, adi duzeltir -> tek kayit kalmali."""
    eski = _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
                 away_team="Akhisar Belediyespor", external_id="ev1")
    conn.execute("INSERT INTO odds (match_id, market, outcome, bookmaker, price, fetched_at)"
                 " VALUES (?,?,?,?,?,?)", (eski, "1x2", "H", "bk", 1.2, "t"))
    conn.commit()
    n = db.align_scheduled_match(
        conn, league="T1", match_date="2026-08-14T18:30:00Z",
        home_team="Galatasaray", away_team="Çorum FK", external_id="ev1")
    assert n == 1
    assert _maclar(conn) == [("T1", "2026-08-14T18:30:00Z", "Galatasaray", "Çorum FK")]
    # bagli oran kaydi korundu (kayit tasindi, silinmedi)
    assert conn.execute("SELECT COUNT(*) FROM odds WHERE match_id=?", (eski,)).fetchone()[0] == 1


def test_ad_degisikligi_ayni_slot_ortak_takim(conn):
    """R2: id degismis olsa bile ayni an + ortak takim -> ayni mac."""
    _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
          away_team="Akhisar Belediyespor", external_id="eski-id")
    n = db.align_scheduled_match(
        conn, league="T1", match_date="2026-08-14T18:30:00Z",
        home_team="Galatasaray", away_team="Çorum FK", external_id="YENI-id")
    assert n == 1
    assert _maclar(conn) == [("T1", "2026-08-14T18:30:00Z", "Galatasaray", "Çorum FK")]
    assert conn.execute("SELECT external_id FROM matches").fetchone()[0] == "YENI-id"


def test_deplasman_takimi_ortak_olabilir(conn):
    """Ortak takim DEPLASMANDA da olabilir (ev sahibinin adi degismis)."""
    _ekle(conn, match_date="2026-08-16T18:30:00Z", home_team="Erzurum BB",
          away_team="Amed SK")
    n = db.align_scheduled_match(
        conn, league="T1", match_date="2026-08-16T18:30:00Z",
        home_team="Erzurumspor FK", away_team="Amed SK")
    assert n == 1
    assert _maclar(conn) == [("T1", "2026-08-16T18:30:00Z", "Erzurumspor FK", "Amed SK")]


def test_hedef_zaten_varsa_birlestirir(conn):
    """Hayalet zaten olusmussa (bu duzeltmeden onceki veri) temizlenmeli."""
    hayalet = _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
                    away_team="Akhisar Belediyespor", external_id="ev1")
    dogru = _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
                  away_team="Çorum FK", external_id="ev1")
    assert hayalet != dogru
    db.align_scheduled_match(
        conn, league="T1", match_date="2026-08-14T18:30:00Z",
        home_team="Galatasaray", away_team="Çorum FK", external_id="ev1")
    assert _maclar(conn) == [("T1", "2026-08-14T18:30:00Z", "Galatasaray", "Çorum FK")]


# ---- BIRLESTIRMEMELI (kritik) ---------------------------------------------

def test_ayni_slottaki_farkli_maclar_birlesmez(conn):
    """REGRESYON — gercek veriden: canli DB'de ayni lig+slotta birden cok
    mac olan 11 grup var (normal lig programi). Hicbirinde ortak takim yok;
    kural bunlari birlestirmemeli."""
    gercek = [
        ("F1", "2026-08-22T18:45:00Z", [("Le Mans FC", "Brest"), ("Nice", "Lorient"),
                                        ("Toulouse", "Lyon"), ("Troyes", "Paris FC")]),
        ("E0", "2026-08-22T14:00:00Z", [("Everton", "Crystal Palace"),
                                        ("Ipswich Town", "Sunderland"),
                                        ("Nottingham Forest", "Leeds United")]),
        ("I1", "2026-08-22T16:30:00Z", [("Udinese", "Como"), ("Inter Milan", "Monza")]),
        ("T1", "2026-08-15T16:00:00Z", [("Kasimpasa SK", "Trabzonspor"),
                                        ("Torku Konyaspor", "Çaykur Rizespor")]),
    ]
    for lg, tarih, ciftler in gercek:
        for ev, dep in ciftler:
            _ekle(conn, league=lg, match_date=tarih, home_team=ev, away_team=dep)
    onceki = _maclar(conn)
    # her birini yeniden upsert et (gunluk fetch-odds davranisi)
    for lg, tarih, ciftler in gercek:
        for ev, dep in ciftler:
            db.align_scheduled_match(conn, league=lg, match_date=tarih,
                                     home_team=ev, away_team=dep)
    assert _maclar(conn) == onceki, "ayni slottaki farkli maclar birlestirildi"


def test_farkli_slot_ortak_takim_birlesmez(conn):
    """Ortak takim var ama kickoff FARKLI -> iki ayri mac (or. rovans veya
    ayni haftanin baska maci). R2 tarih toleransi tanimaz."""
    _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
          away_team="Akhisar Belediyespor")
    db.align_scheduled_match(conn, league="T1", match_date="2026-08-21T18:30:00Z",
                             home_team="Galatasaray", away_team="Çorum FK")
    assert len(_maclar(conn)) == 1  # yeni kayit upsert_match'te acilir, align dokunmaz
    assert _maclar(conn)[0][3] == "Akhisar Belediyespor"


def test_rol_degisimi_birlesmez(conn):
    """A-B ile B-A ayni anda olamaz; kural iki takim da ortaksa eslesmez."""
    _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
          away_team="Fenerbahce")
    n = db.align_scheduled_match(conn, league="T1", match_date="2026-08-14T18:30:00Z",
                                 home_team="Fenerbahce", away_team="Galatasaray")
    assert n == 0


def test_farkli_lig_birlesmez(conn):
    _ekle(conn, league="T1", match_date="2026-08-14T18:30:00Z",
          home_team="Galatasaray", away_team="Akhisar Belediyespor")
    n = db.align_scheduled_match(conn, league="E0", match_date="2026-08-14T18:30:00Z",
                                 home_team="Galatasaray", away_team="Çorum FK")
    assert n == 0


def test_sonuclanmis_mac_birlesmez(conn):
    """Yalniz 'scheduled' kayitlar hizalanir; oynanmis mac dokunulmaz."""
    db.upsert_match(conn, league="T1", match_date="2026-08-14T18:30:00Z",
                    home_team="Galatasaray", away_team="Akhisar Belediyespor",
                    source="football-data", status="finished", fthg=2, ftag=0, ftr="H")
    n = db.align_scheduled_match(conn, league="T1", match_date="2026-08-14T18:30:00Z",
                                 home_team="Galatasaray", away_team="Çorum FK")
    assert n == 0


# ---- idempotans ------------------------------------------------------------

def test_idempotent(conn):
    _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
          away_team="Akhisar Belediyespor", external_id="ev1")
    for _ in range(3):
        db.align_scheduled_match(conn, league="T1",
                                 match_date="2026-08-14T18:30:00Z",
                                 home_team="Galatasaray", away_team="Çorum FK",
                                 external_id="ev1")
    assert _maclar(conn) == [("T1", "2026-08-14T18:30:00Z", "Galatasaray", "Çorum FK")]


def test_degisiklik_yoksa_dokunmaz(conn):
    """Normal gunluk akis: ad da tarih de ayni -> hicbir sey yapilmamali."""
    _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
          away_team="Çorum FK", external_id="ev1")
    n = db.align_scheduled_match(conn, league="T1",
                                 match_date="2026-08-14T18:30:00Z",
                                 home_team="Galatasaray", away_team="Çorum FK",
                                 external_id="ev1")
    assert n == 0


def test_tarih_kaymasi_hala_calisiyor(conn):
    """Mevcut eksen bozulmadi: ayni takimlar, kaymis tarih."""
    _ekle(conn, match_date="2026-08-14T18:30:00Z", home_team="Galatasaray",
          away_team="Çorum FK", external_id="ev1")
    n = db.align_scheduled_match(conn, league="T1",
                                 match_date="2026-08-15T20:00:00Z",
                                 home_team="Galatasaray", away_team="Çorum FK",
                                 external_id="ev1")
    assert n == 1
    assert _maclar(conn) == [("T1", "2026-08-15T20:00:00Z", "Galatasaray", "Çorum FK")]
