"""xG toplama: Understat ayristirma, mac eslestirme, API-Football xG cekme."""

import pytest

from odds_sim import db, xg


def _mac(conn, league, date, home, away, xg_h=None):
    mid = db.upsert_match(conn, league=league, match_date=date, home_team=home,
                          away_team=away, source="test", fthg=1, ftag=0, ftr="H")
    if xg_h is not None:
        conn.execute("UPDATE matches SET xg_h=?, xg_a=1.0, xg_source='t' "
                     "WHERE id=?", (xg_h, mid))
        conn.commit()
    return mid


def test_understat_rows_ayristirma():
    data = {"dates": [
        {"isResult": True, "datetime": "2022-08-05 19:00:00",
         "h": {"title": "Crystal Palace"}, "a": {"title": "Arsenal"},
         "xG": {"h": "1.20637", "a": "1.43601"}},
        {"isResult": False, "datetime": "2026-08-09 19:00:00",
         "h": {"title": "X"}, "a": {"title": "Y"}, "xG": {"h": None, "a": None}},
        {"isResult": True, "datetime": "2022-08-06 15:00:00",
         "h": {"title": "Bozuk"}, "a": {"title": "Kayit"}, "xG": {}},
    ]}
    rows = xg.understat_rows(data)
    assert len(rows) == 1                     # oynanmamis + bozuk elendi
    r = rows[0]
    assert (r["day"], r["home"], r["xg_h"]) == ("2022-08-05", "Crystal Palace",
                                                pytest.approx(1.20637))


def test_apply_rows_esler_ve_korur(conn):
    m1 = _mac(conn, "E0", "2022-08-05", "Crystal Palace", "Arsenal")
    _mac(conn, "E0", "2022-08-06", "Dolu FC", "Takim", xg_h=9.9)  # zaten dolu
    rows = [
        {"day": "2022-08-05", "home": "Crystal Palace", "away": "Arsenal",
         "xg_h": 1.2, "xg_a": 1.4},
        {"day": "2022-08-06", "home": "Dolu FC", "away": "Takim",
         "xg_h": 5.0, "xg_a": 5.0},
        {"day": "2022-08-07", "home": "Bilinmeyen", "away": "Kim",
         "xg_h": 1.0, "xg_a": 1.0},
    ]
    s = xg.apply_rows(conn, "E0", rows, "understat")
    assert (s["updated"], s["skipped"], s["unmatched"]) == (1, 1, 1)
    got = conn.execute("SELECT xg_h, xg_a, xg_source FROM matches WHERE id=?",
                       (m1,)).fetchone()
    assert got == (1.2, 1.4, "understat")
    # dolu mac ezilmedi
    assert conn.execute("SELECT xg_h FROM matches WHERE home_team='Dolu FC'"
                        ).fetchone()[0] == 9.9


def test_find_match_gun_kaymasi_ve_isim(conn):
    # UTC/yerel kaymasi: DB 15'inde, kaynak 16'sinda gosterebilir (+-1 gun);
    # isim varyanti teams.map_name normalizasyonuyla cozulur
    mid = _mac(conn, "E0", "2026-08-15", "Manchester United", "Leeds")
    assert xg._find_match(conn, "E0", "2026-08-16",
                          "Manchester United FC", "Leeds") == mid


def test_find_match_ertelenen_mac_benzersiz_cift(conn):
    # tarih penceresi tutmazsa sezon icinde benzersiz ev-deplasman cifti
    # aranir (Lyon-Strasbourg vakasi); cift tekil degilse uydurulmaz
    mid = _mac(conn, "F1", "2023-01-14", "Lyon", "Strasbourg")
    assert xg._find_match(conn, "F1", "2022-12-30", "Lyon", "Strasbourg") == mid
    _mac(conn, "F1", "2023-03-01", "Lyon", "Strasbourg")  # ikinci aday
    assert xg._find_match(conn, "F1", "2022-12-30", "Lyon", "Strasbourg") is None


def test_athletic_club_takma_adi(conn):
    mid = _mac(conn, "SP1", "2022-09-10", "Ath Bilbao", "Espanol")
    assert xg._find_match(conn, "SP1", "2022-09-10",
                          "Athletic Club", "Espanyol") == mid


def test_af_expected_goals_cikarimi():
    resp = [
        {"team": {"id": 645}, "statistics": [
            {"type": "Shots on Goal", "value": 5},
            {"type": "expected_goals", "value": "1.90"}]},
        {"team": {"id": 646}, "statistics": [
            {"type": "expected_goals", "value": "3.47"}]},
        {"team": {"id": 647}, "statistics": [
            {"type": "expected_goals", "value": None}]},  # bos deger atlanir
    ]
    out = xg._af_expected_goals(resp)
    assert out == {645: pytest.approx(1.90), 646: pytest.approx(3.47)}


def test_apifootball_xg_yok_sezonu_kalici_isaretler(conn, monkeypatch):
    """T1/2022 vakasi: sezonda xG yoksa ilk 10 sondadan sonra kalici bayrak
    atilir, sonraki cagrilar kota harcamaz (69 istek dersi)."""
    from odds_sim import api_football as af

    for i in range(15):
        _mac(conn, "T1", f"2022-09-{10 + i:02d}", f"Ev{i}", f"Dep{i}")
    fixtures = {"response": [
        {"fixture": {"id": i, "status": {"short": "FT"},
                     "date": f"2022-09-{10 + i:02d}T18:00:00+00:00"},
         "teams": {"home": {"id": 100 + i, "name": f"Ev{i}"},
                   "away": {"id": 200 + i, "name": f"Dep{i}"}},
         "goals": {"home": 0, "away": 0}}
        for i in range(15)]}

    def fake_get(path, **params):
        if path == "/fixtures":
            return fixtures
        return {"response": [{"team": {"id": 1}, "statistics": [
            {"type": "Shots on Goal", "value": 3}]}]}   # xG alani hic yok

    monkeypatch.setattr(af, "_get", fake_get)
    s = xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    assert s["xg_yok"] is True
    assert s["requests"] == 11            # 1 fixtures + 10 sonda, 50 degil
    s2 = xg.fetch_apifootball(conn, "T1", 2022, limit=50, sleep_s=0)
    assert s2.get("xg_yok") and s2["requests"] == 0


def test_coverage_tablosu(conn):
    _mac(conn, "T1", "2023-09-16", "A", "B", xg_h=1.5)
    _mac(conn, "T1", "2023-09-17", "C", "D")
    rows = {r[0]: (r[1], r[2]) for r in xg.coverage(conn)}
    assert rows["T1"] == (2, 1)
    xg.print_coverage(conn)  # cizdirme patlamamali


def test_find_match_tam_tarih_onceligi(conn):
    # 2026-07-24 xG kaymasi vakasi: 'Atletico Madrid' o donemde 'Real
    # Madrid'e de uyuyordu ve pencerede iki aday olusuyordu. P0 duzeltmesi
    # (2026-07-25, tek-token subset kapandi) kok nedeni oldurdu — artik
    # Real satiri aday bile degil; Atletico sorgusu komsu gunde bile dogru
    # maci bulur. TAM TARIH onceligi + cozulemeyen belirsizlikte None
    # kurali, gercek cift-aday senaryosuyla (ayni cift kisa arayla iki kez —
    # ertelenen ilk mac + tekrar) ayrica korunur.
    from odds_sim import db, xg

    a = db.upsert_match(conn, league="SP1", season="2526",
                        match_date="2025-12-03", home_team="Ath Bilbao",
                        away_team="Real Madrid", fthg=0, ftag=3, ftr="A",
                        source="football-data.co.uk", status="finished")
    b = db.upsert_match(conn, league="SP1", season="2526",
                        match_date="2025-12-06", home_team="Ath Bilbao",
                        away_team="Ath Madrid", fthg=1, ftag=0, ftr="H",
                        source="football-data.co.uk", status="finished")
    assert xg._find_match(conn, "SP1", "2025-12-06",
                          "Athletic Club", "Atletico Madrid") == b
    assert xg._find_match(conn, "SP1", "2025-12-03",
                          "Athletic Club", "Real Madrid") == a
    # kok neden kapali: komsu gun sorgusunda tek aday var, dogru bulunur
    assert xg._find_match(conn, "SP1", "2025-12-05",
                          "Athletic Club", "Atletico Madrid") == b

    # gercek cift-aday: ayni cift 3 gun icinde iki satir (ertelenme/tekrar)
    c = db.upsert_match(conn, league="SP1", season="2526",
                        match_date="2025-12-09", home_team="Ath Bilbao",
                        away_team="Ath Madrid", fthg=2, ftag=2, ftr="D",
                        source="football-data.co.uk", status="finished")
    assert xg._find_match(conn, "SP1", "2025-12-09",
                          "Athletic Club", "Atletico Madrid") == c  # tam tarih
    assert xg._find_match(conn, "SP1", "2025-12-07",
                          "Athletic Club", "Atletico Madrid") is None  # uydurma yok


def test_understat_sezonlari_dinamik():
    # sabit liste sezon donusunde yeni sezonu kacirirdi — Agustos pivotu
    from datetime import date

    from odds_sim import xg

    assert list(xg.understat_seasons(date(2026, 7, 24))) == [2021, 2022, 2023, 2024, 2025]
    assert list(xg.understat_seasons(date(2026, 8, 10)))[-1] == 2026  # sezon basladi
    assert list(xg.understat_seasons(date(2027, 3, 1)))[-1] == 2026


def test_apifootball_sezonlari_dinamik():
    # sabit (2024, 2023, 2022) ucretsiz plan siniriydi; Pro (2026-07-25) ile
    # guncel sezona kadar acilir — Agustos pivotu understat ile ayni, sira
    # yeniden-eskiye (xG kapsami yeni sezonlarda daha iyi)
    from datetime import date

    from odds_sim import xg

    assert xg.apifootball_seasons(date(2026, 7, 25)) == (2025, 2024, 2023, 2022)
    assert xg.apifootball_seasons(date(2026, 8, 10))[0] == 2026  # yeni sezon basta
    assert xg.apifootball_seasons(date(2027, 3, 1))[0] == 2026


def test_eksik_understat_sezonlari(conn):
    # yalniz eksigi olan sezonlar hedeflenir; kapsam disi tarih elenir
    from datetime import date

    from odds_sim import db, xg

    db.upsert_match(conn, league="F1", season="2526", match_date="2026-05-17",
                    home_team="Nantes", away_team="Toulouse", fthg=0, ftag=0,
                    ftr="D", source="football-data.co.uk", status="finished")
    db.upsert_match(conn, league="F1", season="2627", match_date="2026-08-09",
                    home_team="Lyon", away_team="Marseille", fthg=2, ftag=1,
                    ftr="H", source="football-data.co.uk", status="finished")
    db.upsert_match(conn, league="F1", season="2425", match_date="2024-09-01",
                    home_team="Nice", away_team="Brest", fthg=1, ftag=0,
                    ftr="H", source="football-data.co.uk", status="finished")
    conn.execute("UPDATE matches SET xg_h=1.0, xg_a=1.0, xg_source='understat' "
                 "WHERE home_team='Nice'")  # 2425'te eksik yok
    sez = xg._eksik_understat_sezonlari(conn, "F1", today=date(2026, 8, 10))
    assert sez == {2025, 2026}  # eksikler: Nantes (2025) + Lyon (2026)


def test_find_match_oddsapi_kaydina_yazmaz(conn):
    # Canli sezonda ayni mac FD-finished + OA-settled iki satir: xG
    # gecmis-evren (FD) kaydina yazilmali; iki aday tam-tarih kuralini
    # kilitlememeli (2026-07-24 sezon hazirlik taramasi).
    from odds_sim import db, xg

    db.upsert_match(conn, league="E0", match_date="2026-08-15T14:00:00Z",
                    home_team="Manchester City", away_team="Everton",
                    fthg=2, ftag=0, ftr="H", source="the-odds-api",
                    status="settled", external_id="ev2")
    fd = db.upsert_match(conn, league="E0", season="2627",
                         match_date="2026-08-15", home_team="Man City",
                         away_team="Everton", fthg=2, ftag=0, ftr="H",
                         source="football-data.co.uk", status="finished")
    mid = xg._find_match(conn, "E0", "2026-08-15", "Manchester City", "Everton")
    assert mid == fd


def test_af_xg_anahtar_izin_listesi():
    # O-12: 'expected' geçen HER alan degil — expected_assists / expected_
    # goals_against xG sanilmasin; yalniz dogrulanmis anahtarlar okunur
    from odds_sim.xg import _af_expected_goals

    yanit = [{"team": {"id": 7}, "statistics": [
        {"type": "Expected Goals", "value": "1.42"},
        {"type": "expected_assists", "value": "0.9"},
        {"type": "Expected Goals Against", "value": "2.1"},
    ]}]
    assert _af_expected_goals(yanit) == {7: 1.42}


def test_backlog_oa_ikizini_eksik_saymaz(conn):
    # O-12 (karsi-degerlendirme): OA ikizi kanonik politikayla xG ALMAZ —
    # backlog onu 'eksik' sayarsa sezon hic tamamlanmis gorunmez, her gun
    # bosa Understat/AF istegi atilirdi
    from datetime import date

    from odds_sim import db
    from odds_sim.xg import _eksik_understat_sezonlari

    db.upsert_match(conn, league="E0", season="2526", match_date="2025-09-10",
                    home_team="A", away_team="B", fthg=1, ftag=0, ftr="H",
                    source="football-data.co.uk", status="finished")
    conn.execute("UPDATE matches SET xg_h=1.2, xg_a=0.7, xg_source='understat'")
    db.upsert_match(conn, league="E0", match_date="2025-09-10T18:00:00Z",
                    home_team="A", away_team="B", fthg=1, ftag=0, ftr="H",
                    source="the-odds-api", status="settled", external_id="e1")
    conn.commit()
    assert _eksik_understat_sezonlari(conn, "E0",
                                      today=date(2025, 10, 1)) == set()


# ---------------------------------------------------------------------------
# H3 girdi kapisi (5. bagimsiz kod incelemesi, 2026-08-14)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bozuk", [
    float("inf"),          # gurultulu: predict_league'i RuntimeError ile oldururdu
    float("nan"),
    -3.0,                  # negatif xG anlamsiz
    1e9,                   # SESSIZ olan ve asil tehlikeli olan: kaynak
                           # olcegini cokertip O KAYNAKTAN GELEN HER SATIRI
                           # yeniden olcekliyordu (uctan uca olculdu:
                           # pH 0,3276 -> 0,1685) — istisna yok, uyari yok
    xg.MAX_XG + 0.01,
])
def test_H3_bozuk_xg_YAZILMAZ_ve_GORUNUR_sayilir(conn, capsys, bozuk):
    mid = _mac(conn, "E0", "2022-08-05", "Crystal Palace", "Arsenal")
    s = xg.apply_rows(conn, "E0", [
        {"day": "2022-08-05", "home": "Crystal Palace", "away": "Arsenal",
         "xg_h": bozuk, "xg_a": 1.4}], "understat")
    assert s["updated"] == 0 and s["elenen"] == 1
    assert conn.execute("SELECT xg_h, xg_a, xg_source FROM matches WHERE id=?",
                        (mid,)).fetchone() == (None, None, None)
    assert "ELENDI" in capsys.readouterr().out   # sessiz dusme YOK


@pytest.mark.parametrize("gecerli", [0.0, 1.43601, 7.11049, xg.MAX_XG])
def test_H3_mesru_deger_ELENMEZ(conn, gecerli):
    """Tavan VERIDEN secildi: canli defterde olculen azami 7,11 (9.346 mac),
    8'in uzerinde sifir gozlem. Kapi hicbir mesru degeri dusurmemeli."""
    mid = _mac(conn, "E0", "2022-08-05", "Crystal Palace", "Arsenal")
    s = xg.apply_rows(conn, "E0", [
        {"day": "2022-08-05", "home": "Crystal Palace", "away": "Arsenal",
         "xg_h": gecerli, "xg_a": 1.4}], "understat")
    assert (s["updated"], s["elenen"]) == (1, 0)
    assert conn.execute("SELECT xg_h FROM matches WHERE id=?",
                        (mid,)).fetchone()[0] == pytest.approx(gecerli)


def test_H3_kapi_TEK_BOGAZ_NOKTASINDA(conn):
    """Kapi _write_xg'de: api-football yolu apply_rows'u KULLANMIYOR
    (dogrudan yazar), iki kaynaga ayri kapi konsa biri unutulurdu."""
    mid = _mac(conn, "T1", "2023-08-05", "Fenerbahçe", "İstanbulspor")
    assert xg._write_xg(conn, mid, 1e9, 0.27, "api-football") is False
    assert conn.execute("SELECT xg_h FROM matches WHERE id=?",
                        (mid,)).fetchone()[0] is None
    assert xg._write_xg(conn, mid, 5.8, 0.27, "api-football") is True
    assert conn.execute("SELECT xg_h, xg_source FROM matches WHERE id=?",
                        (mid,)).fetchone() == (5.8, "api-football")


def test_apply_rows_understat_2026_parma_alias_ve_rol_degisimi(conn):
    # 2026-09-04 olcumu (canli, salt-okur): Understat 2026-27'de Parma'yi
    # 'Parma Calcio 1913' yaziyor -> _find_match'in tek-elemanli map_name'i
    # cozemiyordu, I1'de iki mac xG'siz kaldi. Cozum teams.ALIASES; bu test
    # ingest yolunun TAMAMINI (apply_rows -> _find_match -> map_name) surer.
    m_parma = _mac(conn, "I1", "2026-08-22", "Parma", "Cagliari")
    # Ayni gunun ikinci bulgusu: F1 Rennes-Paris SG'yi Understat 'Paris Saint
    # Germain'-'Rennes' (ev/dep TERS) veriyor; ad alias'la cozulur ama rol
    # degisimi BILEREK eslesmez (fail-closed: yanlis maca xG yazmaktansa bos).
    m_rennes = _mac(conn, "F1", "2026-08-23", "Rennes", "Paris SG")
    s = xg.apply_rows(conn, "I1", [
        {"day": "2026-08-22", "home": "Parma Calcio 1913", "away": "Cagliari",
         "xg_h": 1.1, "xg_a": 0.9}], "understat")
    assert s["updated"] == 1 and s["unmatched"] == 0
    assert conn.execute("SELECT xg_h, xg_source FROM matches WHERE id = ?",
                        (m_parma,)).fetchone() == (1.1, "understat")
    s2 = xg.apply_rows(conn, "F1", [
        {"day": "2026-08-23", "home": "Paris Saint Germain", "away": "Rennes",
         "xg_h": 2.0, "xg_a": 0.5}], "understat")
    assert s2["updated"] == 0 and s2["unmatched"] == 1
    assert conn.execute("SELECT xg_h FROM matches WHERE id = ?",
                        (m_rennes,)).fetchone() == (None,)
