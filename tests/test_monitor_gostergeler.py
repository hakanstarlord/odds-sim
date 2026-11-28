"""monitor'un 2026-09-01'de eklenen IKI gostergesi: icra fiyati kapsami ve
restic depo butunluk damgasi.

IKISI DE KAPI DEGIL SERHTIR — `readiness`/`ready` hesabina, CLV formulune
(v1.6.5, dondurulmus) ve hicbir kapi sabitine dokunmazlar. Testler (a)
olcumun dogru oldugunu, (b) esiklerin TEK KAYNAKLA hizali kaldigini,
(c) `print_monitor`'un yeni bloklarinin GERCEKTEN kostugunu kilitler.

(c) sebepsiz degil: 2026-08-28 turunda `print_monitor`'un yeni blogunun
1010 testin hicbirinde kosmadigi olculdu — oysa `cmd_daily` onu her gun
cagirir ve patlarsa rutini DUSURUR. O sinif burada bastan kapatiliyor.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest

from odds_sim import db, monitor


def _ayak(conn, *, result="won", source="auto", kotasyon=None, ev="H"):
    """Sonuclanmis (ya da result=None ile acik) tek ayak; kotasyon verilirse
    platform_quotes satiri da yazilir. match_id/leg_id ikilisi doner."""
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-15T18:00:00Z",
                          home_team=f"H{ev}{result}{source}{kotasyon}",
                          away_team="X", source="test", status="finished")
    cur = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source)
           VALUES ('2026-08-10T00:00:00Z', 'single', 1.9, 0.5, 0.05,
                   'settled', ?)""", (source,))
    leg = conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                    price, prob, result)
           VALUES (?, ?, '1x2', 'H', 1.9, 0.55, ?)""",
        (cur.lastrowid, mid, result)).lastrowid
    if kotasyon is not None:
        conn.execute(
            """INSERT INTO platform_quotes (leg_id, price, recorded_at, source)
               VALUES (?, ?, '2026-08-14T10:00:00Z', 'nesine')""",
            (leg, kotasyon))
    conn.commit()
    return mid, leg


# --------------------------------------------------------------------------
# 1) Icra fiyati kapsami
# --------------------------------------------------------------------------

def test_icra_kapsami_bos_defterde_susar(conn):
    k = monitor.icra_kapsami(conn)
    assert k["n"] == 0 and k["kapsam"] is None and k["yeterli"] is None
    assert k["esik"] == monitor.KAPSAM_MIN


def test_icra_kapsami_olculen_ayagi_sayar(conn):
    _ayak(conn, kotasyon=1.85, ev="A")
    _ayak(conn, kotasyon=None, ev="B")
    k = monitor.icra_kapsami(conn)
    assert (k["n"], k["olculen"]) == (2, 1)
    assert k["kapsam"] == pytest.approx(0.5)
    assert k["yeterli"] is False


def test_icra_kapsami_VOID_ve_MANUEL_ve_ACIK_ayagi_HARIC_tutar(conn):
    """Uc dislama da GEREKCELIDIR ve ucu de ayri sebeple:
    - void: bahis iade edilir, icra fiyatinin karsiligi yok;
    - manual: kanit defteri yalniz source='auto' sayar (2. degerlendirici);
    - sonuclanmamis: ayak hala fiyatlanabilir, kayip degil BEKLEYIS.
    Ucu de paydaya girseydi kapsam YAPAY olarak dusuk gorunurdu.
    """
    _ayak(conn, kotasyon=1.85, ev="A")                       # sayilir
    _ayak(conn, result="void", kotasyon=None, ev="B")        # void
    _ayak(conn, source="manual", kotasyon=None, ev="C")      # elle
    _ayak(conn, result=None, kotasyon=None, ev="D")          # acik
    k = monitor.icra_kapsami(conn)
    assert (k["n"], k["olculen"], k["kapsam"]) == (1, 1, 1.0)
    assert k["yeterli"] is True


def test_kapsam_esigi_DONDURULMUS_protokolle_AYNI():
    """KAPSAM_MIN, ileri_donem_sinav_protokolu'nun (2026-07-25) zorunlu
    gerceklesen-fiyat bacaginin esiginin AYNASIDIR. Protokol DONDURULMUSTUR:
    ayrisirlarsa yanlis olan monitor tarafidir ve bu test onu soyler.

    Emsal: KORNER_FD_MAX_GECIKME_SAAT <-> settle.VOID_AFTER_HOURS aynalamasi.
    """
    from arastirma import ileri_donem_sinavi

    assert monitor.KAPSAM_MIN == ileri_donem_sinavi.GERCEKLESEN_MIN_KAPSAM, (
        "monitor.KAPSAM_MIN dondurulmus protokolun esiginden sapti — "
        "protokol degistirilemez, monitor duzeltilir")


def test_icra_kapsami_readiness_ve_CLV_kapisina_DOKUNMAZ(conn):
    """Gosterge SERHTIR: eklendikten sonra kapi cikti sozlesmesi degismemeli
    (panel yuzeyleri readiness anahtarlarina bagli — 6. incelemenin P0-05
    sinifi: gosterge eklemek kapiyi dusuremez)."""
    _ayak(conn, kotasyon=None, ev="Z")
    hz = monitor.readiness(conn)
    assert "icra_kapsami" not in hz and "kapsam" not in hz
    assert hz["ready"] is False


# --------------------------------------------------------------------------
# 2) restic depo butunluk damgasi
# --------------------------------------------------------------------------

def _damga(tmp_path, **alanlar):
    p = tmp_path / "backup_check.json"
    p.write_text(json.dumps(alanlar), encoding="utf-8")
    return p


def test_butunluk_damgasi_yoksa_kurulum_bekliyor(tmp_path):
    d = monitor.backup_check_status(tmp_path / "yok.json")
    assert d == {"var": False, "yas_gun": None, "damga": None, "durum": None}


def test_butunluk_damgasi_ok_yasini_gun_olarak_verir(tmp_path):
    an = (datetime.now(timezone.utc) - timedelta(days=3)
          ).strftime("%Y-%m-%dT%H:%M:%SZ")
    d = monitor.backup_check_status(_damga(tmp_path, last_run_utc=an,
                                           durum="ok"))
    assert d["var"] and d["durum"] == "ok"
    assert d["yas_gun"] == pytest.approx(3, abs=0.1)


def test_BOZUK_butunluk_damgasi_SONSUZ_yas_sayilir(tmp_path):
    """backup_status ile AYNI fail-safe yon: bozuk damga bayat damgadan daha
    az suphe cekmemeli. Sessizce 'taze' saymak, gostergeyi kendi arizasinda
    yesil yakardi."""
    d = monitor.backup_check_status(_damga(tmp_path, last_run_utc="ÇÖP"))
    assert d["yas_gun"] == float("inf") and d["damga"] == "BOZUK"


def test_butunluk_damgasi_HATA_durumunu_tasir(tmp_path):
    an = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    d = monitor.backup_check_status(_damga(tmp_path, last_run_utc=an,
                                           durum="HATA", cikis=1))
    assert d["durum"] == "HATA" and d["yas_gun"] < 1


# --------------------------------------------------------------------------
# 3) print_monitor GERCEKTEN kosuyor mu (cmd_daily her gun cagirir)
# --------------------------------------------------------------------------

def test_print_monitor_yeni_bloklari_BASAR_ve_patlamaz(conn, capsys, tmp_path,
                                                       monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    _ayak(conn, kotasyon=None, ev="P")     # kapsam 0/1 -> ESIK ALTI dali
    monitor.print_monitor(conn)
    cikti = capsys.readouterr().out
    assert "Icra fiyati kapsami (VEKIL)" in cikti
    assert "ESIK ALTI" in cikti and "EFEMERDIR" in cikti
    assert "VEKIL: sinavin evreni gated BACKTEST akisidir" in cikti
    assert "Yedek butunluk kontrolu: damga yok" in cikti


def test_print_monitor_butunluk_HATASINI_bagirir(conn, capsys, tmp_path,
                                                 monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    an = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / "data" / "backup_check.json").write_text(
        json.dumps({"last_run_utc": an, "durum": "HATA", "cikis": 1}),
        encoding="utf-8")
    monitor.print_monitor(conn)
    cikti = capsys.readouterr().out
    assert "butunluk kontrolu BASARISIZ" in cikti
    assert "prune BILEREK atlandi" in cikti


def test_print_monitor_BAYAT_butunluk_damgasini_bagirir(conn, capsys, tmp_path,
                                                        monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    eski = (datetime.now(timezone.utc)
            - timedelta(days=monitor.BACKUP_CHECK_STALE_DAYS + 2)
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / "data" / "backup_check.json").write_text(
        json.dumps({"last_run_utc": eski, "durum": "ok"}), encoding="utf-8")
    monitor.print_monitor(conn)
    assert "butunluk kontrolu" in capsys.readouterr().out
