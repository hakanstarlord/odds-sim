"""Korner akisi (2026-08-18, Hakan karari): kapsamli kesif + kapanis + taban.

Korner orani event ucundan MAC BASINA 1 istekle gelir; buradaki testler
hedeflemenin ISTEK HARCAMADAN dogru daralttigini, cekim yolunun tek olu
olayla dusmedigini ve — asil kritik olani — korner ayaginin CLV kapanis
referansi alabildigini kilitler (kapanissiz korner ayagi clv_report'tan
duser ve kapsam on-sartini zamanla YAPISAL kilitlerdi). Resmi mock
noktasi http_client.get (I-06).
"""

import json
from datetime import datetime, timedelta, timezone

from odds_sim import db, odds_api
from odds_sim.football_data_uk import latest_season_code

NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)
_SPORT = {v: k for k, v in odds_api.SPORT_KEYS.items()}


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _mac(conn, league, hours_ahead, ext=None):
    # Takim adi ext'i de tasir: benzersizlik anahtari (league, match_date,
    # home, away) — ayni lig+saatte iki test maci ayni satira UPSERT olur
    # ve ikincisi ilkinin external_id'sini ezerdi (ilk yazimda birebir oldu).
    kim = ext or f"yok{hours_ahead}"
    return db.upsert_match(
        conn, league=league, match_date=_iso(NOW + timedelta(hours=hours_ahead)),
        home_team=f"H-{kim}", away_team=f"A-{kim}",
        status="scheduled", source="the-odds-api", external_id=ext)


def _fd_arsiv(conn, league):
    """Ligin GUNCEL sezon FD arsivini 'akiyor' isaretler (tek satir yeter).

    corner_targets on kosulu gercek bugunun sezon kodunu okur (NOW degil):
    ayni fonksiyonla yazariz ki test takvimle bayatlamasin. Kart dolu
    yazilir — arsiv_ufku 2026-08-29'dan beri `hy` parmak izini olcer."""
    db.upsert_match(conn, league=league, season=latest_season_code(),
                    match_date="2099-06-01", home_team=f"FD-ev-{league}",
                    away_team=f"FD-dep-{league}", status="finished",
                    source="football-data.co.uk", fthg=1, ftag=0, ftr="H",
                    hy=1, ay=1, hr=0, ar=0)


def _korner_cekimi(conn, mid, saat_once, fiyat=1.9):
    db.insert_odds(conn, mid, "b1", "corners", "over9.5", fiyat,
                   _iso(NOW - timedelta(hours=saat_once)))


def _korner_kuponu(conn, mid, status="open", market="corners"):
    cid = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source)
           VALUES (?, 'single', 1.9, 0.55, 0.045, ?, 'auto')""",
        (_iso(NOW - timedelta(days=1)), status)).lastrowid
    conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                    price, prob)
           VALUES (?, ?, ?, 'over9.5', 1.9, 0.55)""", (cid, mid, market))
    return cid


# ---- kesif hedeflemesi -----------------------------------------------------

def test_corner_targets_FD_AKMIYORSA_YINE_CEKER_ama_RAPOR_EDER(conn, capsys):
    """KAPI TASINDI (2026-08-31): FD arsivi akmasa da FIYAT cekilir.

    2026-08-18'de bu kontrol CEKIMI kapatiyordu. Olcum yerinin yanlis
    oldugunu gosterdi: oran EFEMERDIR (kickoff sonrasi ALINAMAZ) ve risk
    cekimde degil AYAK ACMADA dogar. Cekim serbest, ayak acma
    coupon.save_coupon'da fail-closed (asagidaki testler).

    Durum SESSIZ GECISTIRILMEZ: rapor satiri basilir, ama "atlandi"
    DEMEZ — operator var olmayan bir cekim arizasi aramasin."""
    _mac(conn, "I1", 10, ext="e-i1")
    conn.commit()
    assert odds_api.corner_targets(conn, {"I1"}, within_hours=36, now=NOW) ==         [(_SPORT["I1"], "e-i1")]
    out = capsys.readouterr().out
    assert "henuz akmiyor" in out and "cekilir" in out, out
    assert "korner kesfi atlandi" not in out, out


def test_corner_targets_FD_GERIDEYSE_YINE_CEKER_gerekce_AYIRT_EDICI(conn, capsys):
    """Geride dali da cekimi durdurmaz; gerekce "akmiyor"dan AYRI kalir.

    Ayrim korunuyor (twin.py'nin arsiv-kapali dersi): "hic akmiyor" ile
    "akiyor ama geride" farkli operator eylemleri gerektirir."""
    _mac(conn, "I1", 10, ext="e-i1")
    db.upsert_match(
        conn, league="I1", season=latest_season_code(),
        match_date=_iso(NOW - timedelta(
            hours=odds_api.KORNER_FD_MAX_GECIKME_SAAT + 24)),
        home_team="FD-eski-ev", away_team="FD-eski-dep", status="finished",
        source="football-data.co.uk", fthg=1, ftag=0, ftr="H",
        hy=1, ay=1, hr=0, ar=0)
    conn.commit()
    assert odds_api.corner_targets(conn, {"I1"}, within_hours=36, now=NOW) ==         [(_SPORT["I1"], "e-i1")]
    out = capsys.readouterr().out
    assert "GERIDE" in out and "cekilir" in out, out
    assert "henuz akmiyor" not in out, out
    # ayak acmanin KAPALI oldugu ayni satirda soylenmeli (operator kapinin
    # nereye tasindigini log'dan ogrenebilmeli)
    assert "ACILAMAZ" in out or "save_coupon" in out, out


def test_corner_targets_FD_TAZEYSE_RAPOR_BASMAZ(conn, capsys):
    """Simetrik dal: saglikli durumda gurultu YOK.

    Bu olmadan yukaridaki iki test "her zaman raporla" mutasyonuyla da
    yesil gecerdi."""
    _mac(conn, "I1", 10, ext="e-i1")
    db.upsert_match(
        conn, league="I1", season=latest_season_code(),
        match_date=_iso(NOW - timedelta(
            hours=odds_api.KORNER_FD_MAX_GECIKME_SAAT - 24)),
        home_team="FD-taze-ev", away_team="FD-taze-dep", status="finished",
        source="football-data.co.uk", fthg=1, ftag=0, ftr="H",
        hy=1, ay=1, hr=0, ar=0)
    conn.commit()
    assert odds_api.corner_targets(conn, {"I1"}, within_hours=36, now=NOW) ==         [(_SPORT["I1"], "e-i1")]
    out = capsys.readouterr().out
    assert "GERIDE" not in out and "henuz akmiyor" not in out, out


# ---- ayak acma kapisi (kapinin TASINDIGI yer) ------------------------------

def _korner_ayagi(conn, lig="I1"):
    """Kaydedilmeye hazir korner ayagi (mac + taze fiyat damgasi)."""
    from tests.conftest import stamp_odds

    mid = db.upsert_match(conn, league=lig, match_date="2099-03-01T18:00Z",
                          home_team=f"KH-{lig}", away_team=f"KA-{lig}",
                          status="scheduled", source="the-odds-api")
    leg = {"match_id": mid, "market": "corners", "outcome": "over9.5",
           "price": 1.9, "p_est": 0.55}
    stamp_odds(conn, [leg])
    return leg


def test_korner_ayagi_FD_GERIDEYSE_KAYIT_SINIRINDA_REDDEDILIR(conn):
    """Kapinin yeni yeri: cekim serbest, AYAK ACMA fail-closed.

    Arsiv hic akmiyorsa da, akip GERIDE ise de ayak acilmaz — ikisinde de
    hc+ac gelmeyecegi icin ayak cozulemez ve maci maruziyette kilitler."""
    import pytest

    from odds_sim.coupon import CornerSettlementError, save_coupon

    leg = _korner_ayagi(conn)
    # (a) arsiv HIC akmiyor
    with pytest.raises(CornerSettlementError, match="akmiyor"):
        save_coupon(conn, "single", [leg], 1.9, 0.55, 0.045, source="test")
    # (b) akiyor ama TAVANIN otesinde geride.
    # DAMGA GERCEK DUVAR SAATINDEN: save_coupon `now` enjeksiyonu ALMAZ
    # (kayit siniri uretimde her zaman su ani okur), oysa corner_targets
    # testleri NOW=2099'u enjekte eder. 2099 damgali arsiv satiri gercek
    # zamana gore GELECEKTEDIR ve gecikme NEGATIF cikar — yani "bayat"
    # kurulmus sanilan fikstur fiilen TAZE olurdu (ilk yazimda birebir oldu).
    gercek_eski = (datetime.now(timezone.utc) - timedelta(
        hours=odds_api.KORNER_FD_MAX_GECIKME_SAAT + 24)).strftime("%Y-%m-%d")
    db.upsert_match(
        conn, league="I1", season=latest_season_code(),
        match_date=gercek_eski,
        home_team="FD-eski-ev", away_team="FD-eski-dep", status="finished",
        source="football-data.co.uk", fthg=1, ftag=0, ftr="H",
        hy=1, ay=1, hr=0, ar=0)
    conn.commit()
    with pytest.raises(CornerSettlementError, match="GERIDE"):
        save_coupon(conn, "single", [leg], 1.9, 0.55, 0.045, source="test")
    # red DEFTERE hicbir sey yazmamis olmali (guard BEGIN IMMEDIATE altinda)
    assert conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 0


def test_korner_ayagi_FD_TAZEYSE_KAYDEDILIR(conn):
    """Simetrik dal — bu olmadan "hep reddet" mutasyonu yakalanmazdi."""
    from odds_sim.coupon import save_coupon

    leg = _korner_ayagi(conn)
    # taze arsiv: gercek dun (yine duvar saatine gore — yukaridaki serh)
    db.upsert_match(
        conn, league="I1", season=latest_season_code(),
        match_date=(datetime.now(timezone.utc)
                    - timedelta(hours=24)).strftime("%Y-%m-%d"),
        home_team="FD-taze-ev", away_team="FD-taze-dep", status="finished",
        source="football-data.co.uk", fthg=1, ftag=0, ftr="H",
        hy=1, ay=1, hr=0, ar=0)
    conn.commit()
    cid = save_coupon(conn, "single", [leg], 1.9, 0.55, 0.045, source="test")
    assert cid and conn.execute(
        "SELECT COUNT(*) FROM coupon_legs WHERE coupon_id=?",
        (cid,)).fetchone()[0] == 1


def test_korner_DISI_ayak_FD_GECIKMESINDEN_ETKILENMEZ(conn):
    """Olcuyu YALNIZ korner tuketir: 1x2/totals ayagi hc+ac istemez.

    Guard'i "her ayakta kosur" haline getiren mutasyon burada kirilir."""
    from tests.conftest import stamp_odds

    from odds_sim.coupon import save_coupon

    mid = db.upsert_match(conn, league="I1", match_date="2099-03-02T18:00Z",
                          home_team="NH", away_team="NA",
                          status="scheduled", source="the-odds-api")
    leg = {"match_id": mid, "market": "1x2", "outcome": "H",
           "price": 1.8, "p_est": 0.6}
    stamp_odds(conn, [leg])
    # I1'in FD arsivi YOK — korner ayagi olsa reddedilirdi
    assert save_coupon(conn, "single", [leg], 1.8, 0.6, 0.08, source="test")


def test_CornerSettlementError_GATE_ERRORS_ICINDE():
    """Beklenen kapi reddi partiyi DUSURMEZ (M8 ilkesi).

    GATE_ERRORS'a girmezse tek bir korner adayi cmd_daily'i ve panelin
    kupon kaydetme dongusunu komple dusururdu."""
    from odds_sim import coupon

    assert coupon.CornerSettlementError in coupon.GATE_ERRORS


def test_korner_FD_gecikme_tavani_VOID_ESIGINDEN_turer():
    """Sabit ayna: KORNER_FD_MAX_GECIKME_SAAT == settle.VOID_AFTER_HOURS.

    Deger dogrudan yazilamaz (settle zaten odds_api'yi ithal eder, ters
    ithal DONGU olurdu), o yuzden aynalanir ve esitlik BURADA kilitlenir —
    MAX_PRICE_CORNERS = MAX_PRICE_TOTALS ile ayni kalip. Biri degisip
    oteki kalirsa gerekce sessizce bayatlar.
    """
    from odds_sim import settle

    assert odds_api.KORNER_FD_MAX_GECIKME_SAAT == settle.VOID_AFTER_HOURS, (
        "korner FD gecikme tavani settle.VOID_AFTER_HOURS'tan turer; "
        "ayrisiyorsa ya ayna ya gerekce guncellenmeli")


def test_corner_targets_pencere_tekrar_lig_ve_kimlik(conn):
    for lg in ("I1", "SP1"):
        _fd_arsiv(conn, lg)
    hedef = _mac(conn, "I1", 10, ext="e-uygun")          # pencerede
    _mac(conn, "I1", 40, ext="e-uzak")                   # 36h disi
    taze = _mac(conn, "I1", 8, ext="e-taze")             # 6h once cekilmis
    _korner_cekimi(conn, taze, saat_once=6)
    eski = _mac(conn, "SP1", 8, ext="e-eski")            # 30h onceki cekim bayat
    _korner_cekimi(conn, eski, saat_once=30)
    _mac(conn, "I1", 5, ext=None)                        # external_id yok
    t1 = _mac(conn, "T1", 5, ext="e-t1")                 # lig listede degil
    _fd_arsiv(conn, "T1")
    conn.commit()

    hedefler = odds_api.corner_targets(conn, {"I1", "SP1"},
                                       within_hours=36, now=NOW)
    assert (_SPORT["I1"], "e-uygun") in hedefler
    assert (_SPORT["SP1"], "e-eski") in hedefler
    assert len(hedefler) == 2, hedefler
    assert all(eid != "e-t1" for _, eid in hedefler), \
        "lig suzgeci: T1 kalibrasyon kapisini gecmedi, hedeflenemez"
    # baska ligin cekimi hedef macin taze-atlamasini tetiklemez (regresyon):
    # taze kontrolu mac bazlidir, degistiyse bu sayi 2 olmazdi
    assert hedef is not None and t1 is not None


# ---- kapanis hedeflemesi ---------------------------------------------------

def test_corner_closing_targets_yalniz_acik_korner_ayagi(conn):
    yakin = _mac(conn, "I1", 2, ext="e-yakin")           # hedef
    _korner_kuponu(conn, yakin)
    tot = _mac(conn, "I1", 2, ext="e-totals")            # korner ayagi yok
    _korner_kuponu(conn, tot, market="totals")
    uzak = _mac(conn, "I1", 10, ext="e-uzak")            # pencere disi
    _korner_kuponu(conn, uzak)
    kapali = _mac(conn, "I1", 2, ext="e-kapali")         # kupon acik degil
    _korner_kuponu(conn, kapali, status="won")
    taze = _mac(conn, "I1", 2, ext="e-taze")             # 30 dk onceki cekim
    _korner_kuponu(conn, taze)
    _korner_cekimi(conn, taze, saat_once=0.5)
    conn.commit()

    assert odds_api.corner_closing_targets(conn, window_hours=3,
                                           min_gap_minutes=90, now=NOW) == \
        [(_SPORT["I1"], "e-yakin")]


def test_corner_closing_targets_bulk_cekim_korner_atlamasini_TETIKLEMEZ(conn):
    """Tazelik kontrolu YALNIZ korner marketine bakar: bulk kapanis
    (h2h+totals) az once yazmis olsa da korner referansi ondan olusmaz —
    genel kontrol korner cekimini yanlislikla atlatirdi."""
    mid = _mac(conn, "I1", 2, ext="e-bulk")
    _korner_kuponu(conn, mid)
    db.insert_odds(conn, mid, "b1", "1x2", "H", 1.8,
                   _iso(NOW - timedelta(minutes=10)))    # taze ama 1x2
    conn.commit()
    assert odds_api.corner_closing_targets(conn, now=NOW) == \
        [(_SPORT["I1"], "e-bulk")]


# ---- cekim yolu ------------------------------------------------------------

class _Resp:
    def __init__(self, payload, status=200, kalan="398"):
        self.status_code = status
        self.content = json.dumps(payload).encode("utf-8")
        self.headers = {"x-requests-remaining": kalan,
                        "x-requests-used": "102", "date": "d"}


def _olay(ev_id, kickoff):
    return {"id": ev_id, "commence_time": _iso(kickoff),
            "home_team": f"Ev-{ev_id}", "away_team": f"Dep-{ev_id}",
            "bookmakers": [{"key": "pinnacle", "markets": [{
                "key": "alternate_totals_corners",
                "outcomes": [{"name": "Over", "point": 9.5, "price": 1.90},
                             {"name": "Under", "point": 9.5, "price": 1.85}]}]}]}


def test_fetch_corner_events_oran_yazar_kota_kaydeder(conn, monkeypatch, capsys):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    istekler = []

    def sahte_get(url, **kw):
        istekler.append(url)
        ev_id = url.split("/events/")[1].split("/")[0]
        return _Resp(_olay(ev_id, NOW + timedelta(hours=6)))

    monkeypatch.setattr(odds_api.http_client, "get", sahte_get)
    n = odds_api.fetch_corner_events(
        conn, [(_SPORT["I1"], "ev-1"), (_SPORT["SP1"], "ev-2")])

    assert len(istekler) == 2, "hedef basina TAM 1 istek"
    assert n == 4                                    # 2 mac x over+under
    rows = conn.execute(
        """SELECT m.external_id, o.outcome, o.price FROM odds o
           JOIN matches m ON m.id = o.match_id
           WHERE o.market = 'corners' ORDER BY 1, 2""").fetchall()
    assert [(r[0], r[1]) for r in rows] == \
        [("ev-1", "over9.5"), ("ev-1", "under9.5"),
         ("ev-2", "over9.5"), ("ev-2", "under9.5")]
    # sonuc adi fetch_corners ile AYNI cevirici: 'over9.5' (bosluk/buyuk yok)
    assert db.get_meta(conn, "odds_api_remaining") == "398", \
        "kota olcumu kaydedilmeli (taban bir sonraki kosumda bunu okur)"
    assert "2/2 mac icin 4 oran" in capsys.readouterr().out


def test_fetch_corner_events_uc_basamak_sinir_disi_fiyat_OLAYI_DUSURMEZ(conn, monkeypatch, capsys):
    """Hakan "korner'e de tasi" (2026-09-06): korner nobeti 05/06-09'da
    Roma-Atalanta, Parma-Monza ve Getafe-Celta'nin korner cekimi
    `outcome.price: izin verilen aralik disinda` ile TUMDEN dusmustu
    (kredi harcandi, 0 satir). Yuk suzgeci varsayilan olarak (parametre
    verilmeden) model cizgileri disini dogrulamadan ONCE atar; yalniz
    corners.LINES yazilir."""
    from odds_sim import corners

    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    olay = _olay("ev-uc", NOW + timedelta(hours=6))
    olay["bookmakers"][0]["markets"][0]["outcomes"] += [
        {"name": "Over", "point": 3.5, "price": 1.0},        # < MIN_DECIMAL_ODDS
        {"name": "Under", "point": 3.5, "price": 1500.0},    # > MAX_DECIMAL_ODDS
        {"name": "Over", "point": 12.5, "price": 6.0},       # kullanilmayan basamak
        {"name": "Over", "point": 8.5, "price": 1.45}]       # model cizgisi, kalir
    monkeypatch.setattr(odds_api.http_client, "get", lambda url, **kw: _Resp(olay))
    n = odds_api.fetch_corner_events(conn, [(_SPORT["I1"], "ev-uc")])
    assert n == 3, "9.5 cifti + 8.5 ust yazilmali; olay dusmemeli"
    assert {r[0] for r in conn.execute("SELECT outcome FROM odds WHERE market='corners'")} == \
        {"over9.5", "under9.5", "over8.5"}
    assert "atlandi" not in capsys.readouterr().out
    assert 8.5 in corners.LINES and 12.5 not in corners.LINES


def test_yuk_suzgeci_sec_yalniz_model_cizgili_marketler():
    """Korner ve kart suzgeci var; alternate_totals (arastirma merdiveni)
    BILEREK yok — o akimda cizgi suzgeci oranin amacini bozar."""
    from odds_sim import cards, corners

    assert odds_api.yuk_suzgeci_sec(odds_api.ALT_TOTALS_API_MARKET) is None
    assert odds_api.yuk_suzgeci_sec("h2h") is None
    ham = {"bookmakers": [{"key": "x", "markets": [
        {"key": odds_api.KORNER_API_MARKET,
         "outcomes": [{"name": "Over", "point": 14.5, "price": 40.0},
                      {"name": "Over", "point": 10.5, "price": 2.1},
                      {"name": "Over", "point": "9.5", "price": 1.7},
                      {"name": "Over", "point": None, "price": 1.7}]},
        {"key": odds_api.KART_API_MARKET,
         "outcomes": [{"name": "Over", "point": 0.5, "price": 1.0},
                      {"name": "Over", "point": 4.5, "price": 1.9}]},
        {"key": odds_api.ALT_TOTALS_API_MARKET,
         "outcomes": [{"name": "Over", "point": 0.5, "price": 1.0}]}]}]}
    suz = odds_api.yuk_suzgeci_sec(odds_api.KORNER_API_MARKET)(ham)
    m = suz["bookmakers"][0]["markets"]
    assert [o["point"] for o in m[0]["outcomes"]] == [10.5, "9.5"]      # yalniz corners.LINES
    assert len(m[1]["outcomes"]) == 2 and len(m[2]["outcomes"]) == 1    # diger marketlere dokunmaz
    odds_api.yuk_suzgeci_sec(odds_api.KART_API_MARKET)(ham)
    assert [o["point"] for o in m[1]["outcomes"]] == [4.5]
    assert len(m[2]["outcomes"]) == 1                                   # alt_totals yine dokunulmadi
    assert set(corners.LINES) == {8.5, 9.5, 10.5} and set(cards.LINES) == {3.5, 4.5, 5.5}


def test_fetch_corner_events_olu_olay_partiyi_dusurmez(conn, monkeypatch, capsys):
    """M8 kalibi: saglayicinin tek olu/ertelenmis olayi (404) o hedefi
    atlar, kalanlar denenir — eskiden benzer dongulerde ilk hata tum
    partiyi olduruyordu."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")

    def sahte_get(url, **kw):
        ev_id = url.split("/events/")[1].split("/")[0]
        if ev_id == "ev-olu":
            return _Resp({}, status=404)
        return _Resp(_olay(ev_id, NOW + timedelta(hours=6)))

    monkeypatch.setattr(odds_api.http_client, "get", sahte_get)
    n = odds_api.fetch_corner_events(
        conn, [(_SPORT["I1"], "ev-olu"), (_SPORT["I1"], "ev-sag")])

    assert n == 2, "ikinci hedef yazilmali"
    out = capsys.readouterr().out
    assert "ev-olu" in out and "atlandi" in out, "atlama SESSIZ olamaz"
    assert "1/2 mac icin 2 oran" in out


def test_korner_kota_tabani(conn):
    assert odds_api.korner_kota_uygun(conn) == (True, None)     # olcum yok
    db.set_meta(conn, "odds_api_remaining", "100")
    assert odds_api.korner_kota_uygun(conn) == (False, 100)
    db.set_meta(conn, "odds_api_remaining", str(odds_api.KORNER_KOTA_TABANI))
    assert odds_api.korner_kota_uygun(conn) == (True, odds_api.KORNER_KOTA_TABANI)
    db.set_meta(conn, "odds_api_remaining", "bozuk")
    assert odds_api.korner_kota_uygun(conn) == (True, None)     # fail-open


# ---- CLV entegrasyonu (kapanis genisletmesinin var olma sebebi) ------------

def test_clv_korner_ayagi_kapanis_referansi_alir(conn):
    """Kapanis penceresinde korner cekimi VARSA ayak clv_report'a girer;
    yalniz sabah cekimi olan ayak duser. Dusen ayak clv_n'e girmez ama N
    paydasinda kalir — kapanis genisletmesi olmadan kapsam on-sarti
    (clv_n/n >= %80) korner payi buyudukce yapisal kilitlenirdi."""
    from odds_sim import monitor

    kickoff = "2026-08-01T18:00:00Z"

    def _ayak(ev, mid_suffix):
        mid = db.upsert_match(conn, league="I1", match_date=kickoff,
                              home_team=f"{ev}{mid_suffix}", away_team=f"B{mid_suffix}",
                              status="finished", source="t", fthg=1, ftag=0,
                              ftr="H", hc=6, ac=5)
        cid = conn.execute(
            """INSERT INTO coupons (created_at, kind, total_price, win_prob,
                                    ev, status, source)
               VALUES ('2026-08-01T09:00:00Z', 'single', 1.9, 0.55, 0.045,
                       'won', 'auto')""").lastrowid
        conn.execute(
            """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                        price, prob, result)
               VALUES (?, ?, 'corners', 'over9.5', 1.9, 0.55, 'won')""",
            (cid, mid))
        return mid

    kapanisli = _ayak("K", 1)
    db.insert_odds(conn, kapanisli, "pinnacle", "corners", "over9.5", 1.80,
                   "2026-08-01T17:00:00Z")             # kickoff-1h: pencerede
    kapanissiz = _ayak("S", 2)
    db.insert_odds(conn, kapanissiz, "pinnacle", "corners", "over9.5", 1.80,
                   "2026-08-01T08:00:00Z")             # yalniz sabah cekimi
    conn.commit()

    clv = monitor.clv_report(conn)
    assert len(clv) == 1, "kapanissiz korner ayagi dusmali (dropna)"
    satir = clv.iloc[0]
    assert float(satir["alinan"]) == 1.9 and float(satir["kapanis"]) == 1.80
    assert bool(satir["pinnacle"])


# ---- akis kilitleri (daily + fetch-closing bu adimlari kaybedemez) ---------

def test_daily_ve_closing_korner_adimlarini_TASIR():
    """cmd_daily kesif adimini (kota tabani + value sabitleriyle),
    cmd_fetch_closing kapanis adimini tasimali. Adim silinirse ya da
    pencere/lig ekseni value'dan kopar sabit yazilirsa bu test kirilir —
    'kapi var ama kosmuyor' sinifina karsi (H4 emsali)."""
    import inspect

    from odds_sim import cli

    daily = inspect.getsource(cli.cmd_daily)
    assert "korner_kota_uygun" in daily
    assert "corner_targets" in daily
    assert "value.CORNER_VALUE_LEAGUES" in daily, \
        "lig ekseni value'dan gelmeli (tek kaynak)"
    assert "value.MAX_ODDS_AGE_H" in daily, \
        "pencere value'dan gelmeli — sabit yazilirsa tazelik kapisiyla ayrisir"

    closing = inspect.getsource(cli.cmd_fetch_closing)
    assert "corner_closing_targets" in closing
    assert "fetch_corner_events" in closing
    assert "korner_gunici_kesif" in closing, \
        "gun ici kesif turu (2026-08-31) fetch-closing'den dusmemeli"
    assert "value.CORNER_VALUE_LEAGUES" in closing, \
        "gun ici kesfin lig ekseni de value'dan gelmeli (tek kaynak)"


# ---- gun ici kesif turu (2026-08-31, Hakan karari) -------------------------

def test_korner_gunici_kesif_kadans_ve_damga(conn, monkeypatch):
    """Tur damgasi ISTEK FIRTINASINI keser ve `now`'dan yazilir.

    Kadans kontrolu silinirse ikinci cagri m3'u hemen ceker (istek 3 olur)
    ve test kirilir. Damga duvar saatinden yazilsaydi (zaman.utc_now_iso)
    2099'lu NOW'a gore hep 'cok eski' okunur, kadans HIC engellemezdi —
    ayni mutasyon ayni assert'e takilir ('now enjeksiyonu yarim olamaz'
    dersi, fd_tazelik emsali)."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    istekler = []

    def sahte_get(url, **kw):
        istekler.append(url)
        ev_id = url.split("/events/")[1].split("/")[0]
        return _Resp(_olay(ev_id, NOW + timedelta(hours=6)))

    monkeypatch.setattr(odds_api.http_client, "get", sahte_get)
    m1 = _mac(conn, "I1", 6, ext="gi-1")
    m2 = _mac(conn, "SP1", 6, ext="gi-2")
    conn.commit()

    n = odds_api.korner_gunici_kesif(conn, ["I1", "SP1"], now=NOW)
    assert len(istekler) == 2 and n == 4, "ilk tur iki hedefi cekmeli"
    assert db.get_meta(conn, "korner_gunici_son") == "2099-01-01T12:00:00Z", \
        "damga now'DAN yazilmali (duvar saatinden degil)"

    _mac(conn, "I1", 6, ext="gi-3")  # yeni, cekilmemis hedef
    conn.commit()
    n2 = odds_api.korner_gunici_kesif(conn, ["I1", "SP1"],
                                      now=NOW + timedelta(minutes=30))
    assert n2 == 0 and len(istekler) == 2, \
        "tur araligi dolmadan yeni hedef bile cekilmez (kadans)"

    # fetch'in yazdigi damga DUVAR SAATIDIR (enjekte edilemez) ve 2099'lu
    # NOW'a gore hep bayat okunur — 20h esigini bu testte olcebilmek icin
    # m1/m2'ye NOW-bazli taze korner cekimi elle damgalanir (zaman-bombasi
    # sinifi: enjekte edilen zaman ile duvar saati ayni testte karismaz).
    _korner_cekimi(conn, m1, saat_once=1)
    _korner_cekimi(conn, m2, saat_once=1)
    conn.commit()
    n3 = odds_api.korner_gunici_kesif(conn, ["I1", "SP1"],
                                      now=NOW + timedelta(hours=2, minutes=30))
    assert n3 == 2 and len(istekler) == 3, \
        "aralik dolunca yalniz cekilmemis hedef cekilir (20h esigi digerlerini korur)"


def test_korner_gunici_kesif_penceresi_dar(conn, monkeypatch):
    """Pencere 14 saat: yarinki mac (20h) hedeflenmez — acilmamis markete
    her turda bos istek atilmasin. Hedefsiz tur da DAMGA yazar (FD serh
    satirlari closing.log'a tur kadansiyla dusmeli, her 30 dk degil)."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    istekler = []
    monkeypatch.setattr(odds_api.http_client, "get",
                        lambda url, **kw: istekler.append(url) or _Resp({}))
    _mac(conn, "I1", 20, ext="uzak-1")
    conn.commit()
    n = odds_api.korner_gunici_kesif(conn, ["I1"], now=NOW)
    assert n == 0 and istekler == [], "pencere disi mac icin istek atilmaz"
    assert db.get_meta(conn, "korner_gunici_son"), "hedefsiz tur damga yazmali"


def test_korner_gunici_kesif_kota_tabani(conn, monkeypatch):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    istekler = []
    monkeypatch.setattr(odds_api.http_client, "get",
                        lambda url, **kw: istekler.append(url) or _Resp({}))
    db.set_meta(conn, "odds_api_remaining", "100")  # < KORNER_KOTA_TABANI
    _mac(conn, "I1", 6, ext="kota-1")
    conn.commit()
    n = odds_api.korner_gunici_kesif(conn, ["I1"], now=NOW)
    assert n == 0 and istekler == [], "taban altinda kesif istegi atilmaz"


def test_fetch_corner_events_bolge_seti(conn, monkeypatch):
    """Korner event cekimi CORNER_REGIONS ile gider (2026-08-31 sondasi:
    eu 1 buro -> bes bolge 11 buro; regions 'eu'ya dondurulurse konsensus
    yolu sessizce geri kapanir — bu test onu gorunur kirar)."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    params_kaydi = []

    def sahte_get(url, **kw):
        params_kaydi.append(kw.get("params", {}))
        ev_id = url.split("/events/")[1].split("/")[0]
        return _Resp(_olay(ev_id, NOW + timedelta(hours=6)))

    monkeypatch.setattr(odds_api.http_client, "get", sahte_get)
    odds_api.fetch_corner_events(conn, [(_SPORT["I1"], "ev-b1")])
    assert params_kaydi and params_kaydi[0].get("regions") == odds_api.CORNER_REGIONS
    bolgeler = set(odds_api.CORNER_REGIONS.split(","))
    assert "eu" in bolgeler and "us" in bolgeler and len(bolgeler) >= 4, \
        "bolge seti eu'ya daraltilirsa korner konsensusu yapisal kapanir"
