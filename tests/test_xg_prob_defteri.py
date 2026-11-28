"""xG prob defteri (Codex bulgu 1 + 3 + 6, 2026-08-11 kapanisi).

Bulgu 1 CANLIDA OLCULDU: gunluk rutin 12 istegi bosa harciyordu
(T1/2024 3 + B1/2024 3 + B1/2023 6). Kok neden kesin: kalici isaret yalniz
_NO_XG_PROBE=10 esiginde yaziliyordu, backlog'lar 2/2/5 oldugu icin esik
HIC dolmuyordu ve ayni istekler ertesi gun tekrarlaniyordu.

Buradaki ilk test o israfi BIREBIR uretir (2 sikisan mac, esigin cok
altinda) ve duzeltmeden sonra ikinci kosumun SIFIR istek harcadigini
olcer — yani testin kendisi bulguyu tasir, yalniz kodu degil.
"""

from datetime import datetime, timedelta, timezone

from odds_sim import db, xg


def _bitmis(conn, league, date, home, away):
    return db.upsert_match(conn, league=league, match_date=date,
                           home_team=home, away_team=away, source="test",
                           fthg=1, ftag=0, ftr="H")


def _af_ortami(monkeypatch, n_mac: int, xg_var: bool):
    """n_mac tane FT fikstur donen sahte AF; sayac ile birlikte."""
    from odds_sim import api_football as af

    sayac = {"fixtures": 0, "stats": 0}
    fixtures = {"response": [
        {"fixture": {"id": i, "status": {"short": "FT"},
                     "date": f"2022-09-{10 + i:02d}T18:00:00+00:00"},
         "teams": {"home": {"id": 100 + i, "name": f"Ev{i}"},
                   "away": {"id": 200 + i, "name": f"Dep{i}"}},
         "goals": {"home": 1, "away": 0}}
        for i in range(n_mac)]}

    def fake_get(path, **params):
        if path == "/fixtures":
            sayac["fixtures"] += 1
            return fixtures
        sayac["stats"] += 1
        fid = params["fixture"]
        if not xg_var:
            # istatistik VAR ama xG alani yok — canlida sikisan 9 macin sinifi
            return {"response": [
                {"team": {"id": 100 + fid}, "statistics": [
                    {"type": "Shots on Goal", "value": 3}]},
                {"team": {"id": 200 + fid}, "statistics": [
                    {"type": "Shots on Goal", "value": 2}]}]}
        return {"response": [
            {"team": {"id": 100 + fid}, "statistics": [
                {"type": "expected_goals", "value": "1.35"}]},
            {"team": {"id": 200 + fid}, "statistics": [
                {"type": "expected_goals", "value": "0.80"}]}]}

    monkeypatch.setattr(af, "_get", fake_get)
    return sayac


def _kur(conn, n_mac: int):
    for i in range(n_mac):
        _bitmis(conn, "T1", f"2022-09-{10 + i:02d}", f"Ev{i}", f"Dep{i}")


def test_sikisan_maclar_ertesi_gun_istek_harcamaz(conn, monkeypatch):
    """ÖLÇÜLEN BULGU: 2 sikisan mac -> her gun 3 istek. Artik 3 + 0."""
    _kur(conn, 2)
    sayac = _af_ortami(monkeypatch, 2, xg_var=False)

    xg.backfill(conn, api_limit=90, sleep_s=0)
    ilk = sayac["fixtures"] + sayac["stats"]
    assert ilk == 3, "ilk kosum: 1 fixtures + 2 istatistik"

    xg.backfill(conn, api_limit=90, sleep_s=0)
    assert sayac["fixtures"] + sayac["stats"] == ilk, (
        "ikinci kosum SIFIR istek harcamali — fixtures istegi bile atilmamali")


def test_damga_yaslaninca_yeniden_denenir(conn, monkeypatch):
    """Tek yonlu bayrak DEGIL: RETRY_DAYS sonra mac yeniden sorulur."""
    _kur(conn, 2)
    sayac = _af_ortami(monkeypatch, 2, xg_var=False)
    xg.backfill(conn, api_limit=90, sleep_s=0)
    assert sayac["stats"] == 2

    # damgayi esigin bir gun otesine yaslandir
    eski = (datetime.now(timezone.utc)
            - timedelta(days=xg.XG_PROBE_RETRY_DAYS + 1)).strftime("%Y-%m-%d")
    conn.execute("UPDATE matches SET xg_probed_at = ?", (eski,))
    conn.commit()

    assert xg.af_pending_count(conn, "T1", 2022) == 2
    xg.backfill(conn, api_limit=90, sleep_s=0)
    assert sayac["stats"] == 4, "yaslanan damga yeniden denenmeli"


def test_saglayici_sonradan_yayinlarsa_xg_yazilir(conn, monkeypatch):
    """Yaslanmis damgadan sonra xG gelirse yazilir ve damga anlamsizlasir."""
    _kur(conn, 2)
    _af_ortami(monkeypatch, 2, xg_var=False)
    xg.backfill(conn, api_limit=90, sleep_s=0)
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE xg_h IS NOT NULL"
                        ).fetchone()[0] == 0

    eski = (datetime.now(timezone.utc)
            - timedelta(days=xg.XG_PROBE_RETRY_DAYS + 1)).strftime("%Y-%m-%d")
    conn.execute("UPDATE matches SET xg_probed_at = ?", (eski,))
    conn.commit()
    _af_ortami(monkeypatch, 2, xg_var=True)      # saglayici artik yayinladi
    xg.backfill(conn, api_limit=90, sleep_s=0)
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE xg_h IS NOT NULL"
                        ).fetchone()[0] == 2


def test_xg_gelen_mac_damgalanmaz(conn, monkeypatch):
    _kur(conn, 2)
    _af_ortami(monkeypatch, 2, xg_var=True)
    xg.backfill(conn, api_limit=90, sleep_s=0)
    assert conn.execute(
        "SELECT COUNT(*) FROM matches WHERE xg_probed_at IS NOT NULL"
    ).fetchone()[0] == 0


def test_af_pending_count_taze_damgalari_dusurur(conn, monkeypatch):
    _kur(conn, 2)
    assert xg.af_pending_count(conn, "T1", 2022) == 2
    _af_ortami(monkeypatch, 2, xg_var=False)
    xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    assert xg.af_pending_count(conn, "T1", 2022) == 0


def test_sezon_bayragi_esikte_hala_yazilir(conn, monkeypatch):
    """_NO_XG_PROBE mekanizmasi KORUNDU (S3 onerisi bilerek alinmadi):
    gercekten kapsanmayan sezon (T1/2022, 69 istek bosa gitmisti) hala
    sezon bazli kalici bayrak alir."""
    _kur(conn, 15)
    _af_ortami(monkeypatch, 15, xg_var=False)
    s = xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    assert s["xg_yok"] is True
    assert s["requests"] == 11              # 1 fixtures + 10 sonda
    assert db.get_meta(conn, "xg_af_yok_T1_2022")


def test_bayragi_sil_geri_donus_yolu(conn):
    """Bulgu 3: set_meta'nin karsiligi yoktu."""
    db.set_meta(conn, "xg_af_yok_T1_2022", "2026-08-11")
    assert db.delete_meta(conn, "xg_af_yok_T1_2022") is True
    assert db.get_meta(conn, "xg_af_yok_T1_2022") is None
    assert db.delete_meta(conn, "xg_af_yok_T1_2022") is False


def test_bayrak_silinince_sezon_yeniden_denenir(conn, monkeypatch):
    _kur(conn, 15)
    _af_ortami(monkeypatch, 15, xg_var=False)
    xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    sayac = _af_ortami(monkeypatch, 15, xg_var=True)
    assert xg.fetch_apifootball(conn, "T1", 2022, limit=50,
                                sleep_s=0).get("xg_yok") is True
    assert sayac["fixtures"] == 0                  # bayrak istegi kesiyor
    db.delete_meta(conn, "xg_af_yok_T1_2022")
    # damgalar da yaslandirilmali: bayrak ayri eksen
    eski = (datetime.now(timezone.utc)
            - timedelta(days=xg.XG_PROBE_RETRY_DAYS + 1)).strftime("%Y-%m-%d")
    conn.execute("UPDATE matches SET xg_probed_at = ?", (eski,))
    conn.commit()
    s = xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    # ilk kosum esikte 10 macta durmustu, 5'i hic problanmamisti; bayrak
    # silinip damgalar yaslaninca 15'inin TAMAMI yeniden denenir
    assert s["updated"] == 15 and sayac["fixtures"] == 1


def test_basarisiz_istek_butceden_duser(conn, monkeypatch):
    """Bulgu 6: sayac basaridan SONRA artiyordu — basarisiz /fixtures
    gercek kota harcar ama butceden dusmezdi."""
    from odds_sim import api_football as af

    def patlayan(path, **params):
        raise af.ApiFootballError("kota bitti")

    monkeypatch.setattr(af, "_get", patlayan)
    _kur(conn, 2)
    s = xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    assert s.get("hata") is True
    assert s["requests"] == 1, "harcanan istek butcede gorunmeli"


def test_probe_status_defteri_raporlar(conn, monkeypatch):
    _kur(conn, 2)
    _af_ortami(monkeypatch, 2, xg_var=False)
    xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    db.set_meta(conn, "xg_af_yok_B1_2022", "2026-07-25")
    st = xg.probe_status(conn)
    assert st["damgali"][0][0] == "T1" and st["damgali"][0][1] == 2
    assert st["taze_n"] == 2
    assert ("xg_af_yok_B1_2022", "2026-07-25") in st["bayraklar"]
    xg.print_probe_status(conn)  # cizdirme patlamamali


def test_migration_3_mevcut_dbye_kolonu_ekler(tmp_path):
    """Canli DB semasi 2'de; migration 3 kolonu eklemeli."""
    import sqlite3

    yol = tmp_path / "eski.db"
    conn = sqlite3.connect(yol)
    conn.executescript(db.SCHEMA)
    conn.execute("ALTER TABLE matches DROP COLUMN xg_probed_at")
    conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', '2')")
    conn.commit()
    conn.close()

    conn = sqlite3.connect(yol)
    db.init_db(conn)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(matches)")]
    assert "xg_probed_at" in cols
    assert db.schema_version(conn) == db.SCHEMA_VERSION
    conn.close()


def test_af_fiksturunde_hic_gecmeyen_mac_da_damgalanir(conn, monkeypatch):
    """CANLI KOPYA PROVASINDA BULUNDU (2026-08-11) — birim testler goremezdi.

    Gercek veride B1/2023'te DB'de bekleyen ama AF fiksturunde HIC gecmeyen
    bir mac var (DB 6 bekleyen / AF eslesen 5). O mac hicbir zaman
    problanmadigi icin damga da alamiyordu; af_pending_count asla
    sifirlanmaz ve backfill HER GUN 1 fixtures istegi harcamaya devam
    ederdi. Yani duzeltme 12->0 degil 12->1 kalirdi.
    """
    _kur(conn, 3)                      # DB'de 3 bekleyen mac
    sayac = _af_ortami(monkeypatch, 2, xg_var=False)   # AF yalniz 2'sini biliyor
    s = xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    assert s["af_bilmiyor"] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM matches WHERE xg_probed_at IS NOT NULL"
    ).fetchone()[0] == 3               # 2 problanan + 1 AF'de olmayan
    assert xg.af_pending_count(conn, "T1", 2022) == 0
    xg.backfill(conn, api_limit=90, sleep_s=0)
    assert sayac["fixtures"] == 1, "ikinci kosumda fixtures istegi de atilmamali"


def test_bos_yanitta_hicbir_mac_damgalanmaz(conn, monkeypatch):
    """Degradeli/bos yanit tum sezonu SESSIZCE kapatmamali."""
    _kur(conn, 3)
    _af_ortami(monkeypatch, 0, xg_var=False)     # /fixtures bos liste
    s = xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    assert s.get("af_bilmiyor", 0) == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM matches WHERE xg_probed_at IS NOT NULL"
    ).fetchone()[0] == 0
    assert xg.af_pending_count(conn, "T1", 2022) == 3
