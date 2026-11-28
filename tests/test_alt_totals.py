"""Alternate totals merdiveni (2026-09-01, Hakan: "alternate totals'i yap").

ARASTIRMA AKIMI: piyasanin TAM gol dagilimi (0.5 ... 7.5), Dixon-Coles
skor matrisinin piyasa referansi. Buradaki testler UC seyi kilitler:
(1) hedefleme ISTEK HARCAMADAN daraltir (pencere + tazelik),
(2) merdiven AYRI market adiyla (`alt_totals`) yazilir ve bulk `totals`
    satirlariyla KARISMAZ,
(3) >>> KARAR AKISINA YAPISAL KAPALILIK — konsensus kurulamaz, tahmin
    yok, settle tanimaz. Bu ucu birden acilmadan alt_totals bahis
    uretemez; biri sessizce acilirsa test kirilir.
Resmi mock noktasi http_client.get (I-06).
"""

import json
from datetime import datetime, timedelta, timezone

from odds_sim import db, odds_api, settle, value

NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)
_SPORT = {v: k for k, v in odds_api.SPORT_KEYS.items()}


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _mac(conn, league, hours_ahead, ext):
    return db.upsert_match(
        conn, league=league, match_date=_iso(NOW + timedelta(hours=hours_ahead)),
        home_team=f"H-{ext}", away_team=f"A-{ext}", status="scheduled",
        source="the-odds-api", external_id=ext)


class _Resp:
    def __init__(self, payload, status=200, kalan="19000"):
        self.status_code = status
        self.content = json.dumps(payload).encode("utf-8")
        self.headers = {"x-requests-remaining": kalan,
                        "x-requests-used": "1000", "date": "d"}


def _merdiven(ev_id):
    """Gercek olculen bicim: cok cizgili, cizgi basina degisken buro."""
    def uc(pt, o, u):
        return [{"name": "Over", "point": pt, "price": o},
                {"name": "Under", "point": pt, "price": u}]
    return {"id": ev_id, "commence_time": _iso(NOW + timedelta(hours=10)),
            "home_team": f"H-{ev_id}", "away_team": f"A-{ev_id}",
            "bookmakers": [
                {"key": "pinnacle", "markets": [{"key": "alternate_totals",
                 "outcomes": uc(1.5, 1.25, 3.90) + uc(2.5, 1.95, 1.90)
                 + uc(3.5, 3.60, 1.30)}]},
                {"key": "b2", "markets": [{"key": "alternate_totals",
                 "outcomes": uc(2.5, 1.92, 1.88)
                 + [{"name": "Over", "price": 2.00}]}]}]}   # point'siz -> atlanir


# ---- hedefleme (istek harcamadan) -----------------------------------------

def test_alt_totals_targets_pencere_ve_tazelik(conn):
    m_yakin = _mac(conn, "I1", 10, "e-yakin")
    _mac(conn, "SP1", 100, "e-uzak")               # pencere disi
    m_taze = _mac(conn, "E0", 10, "e-taze")        # 2 saat once cekilmis
    db.insert_odds(conn, m_taze, "b1", odds_api.ALT_TOTALS_DB_MARKET,
                   "over2.5", 1.9, _iso(NOW - timedelta(hours=2)))
    m_bayat = _mac(conn, "F1", 10, "e-bayat")      # 30 saat once -> yeniden
    db.insert_odds(conn, m_bayat, "b1", odds_api.ALT_TOTALS_DB_MARKET,
                   "over2.5", 1.9, _iso(NOW - timedelta(hours=30)))
    conn.commit()

    hedef = odds_api.alt_totals_targets(
        conn, ["I1", "SP1", "E0", "F1"], within_hours=36, now=NOW)
    assert sorted(e for _, e in hedef) == ["e-bayat", "e-yakin"]
    assert all(s in _SPORT.values() for s, _ in hedef)
    assert m_yakin and m_taze  # kullanildi


def test_alt_totals_targets_BULK_totals_cekimini_TAZE_SAYMAZ(conn):
    """Tazelik kontrolu YALNIZ alt_totals marketine bakar.

    Bulk cekim ayni maca dakikalar once 'totals' yazmis olabilir; genel bir
    tazelik kontrolu merdiveni yanlislikla atlatirdi (korner yolundaki ayni
    ders)."""
    mid = _mac(conn, "I1", 10, "e1")
    db.insert_odds(conn, mid, "b1", "totals", "over2.5", 1.9, _iso(NOW))
    conn.commit()
    assert [e for _, e in odds_api.alt_totals_targets(
        conn, ["I1"], within_hours=36, now=NOW)] == ["e1"]


# ---- cekim yolu -----------------------------------------------------------

def test_fetch_alt_totals_merdiveni_AYRI_MARKETE_yazar(conn, monkeypatch, capsys):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    istek = []

    def sahte(url, **kw):
        istek.append(kw.get("params", {}))
        return _Resp(_merdiven(url.split("/events/")[1].split("/")[0]))

    monkeypatch.setattr(odds_api.http_client, "get", sahte)
    n = odds_api.fetch_alt_totals(conn, [(_SPORT["I1"], "ev-1")])

    assert len(istek) == 1, "hedef basina TAM 1 istek"
    assert istek[0]["regions"] == odds_api.ALT_TOTALS_REGIONS == "eu", \
        "bolge eu — burada konsensus KAPISI yok, genisletme ayri karar"
    assert istek[0]["markets"] == "alternate_totals"
    assert n == 8, "pinnacle 3 cizgi x2 + b2 1 cizgi x2 (point'siz atlanir)"

    rows = conn.execute(
        """SELECT bookmaker, outcome, price FROM odds
           WHERE market = ? ORDER BY bookmaker, outcome""",
        (odds_api.ALT_TOTALS_DB_MARKET,)).fetchall()
    assert [(r[0], r[1]) for r in rows] == [
        ("b2", "over2.5"), ("b2", "under2.5"),
        ("pinnacle", "over1.5"), ("pinnacle", "over2.5"), ("pinnacle", "over3.5"),
        ("pinnacle", "under1.5"), ("pinnacle", "under2.5"), ("pinnacle", "under3.5")]
    assert conn.execute(
        "SELECT COUNT(*) FROM odds WHERE market='totals'").fetchone()[0] == 0, \
        "bulk totals defteri KIRLENMEMELI — iki kaynak ayri market adinda"
    assert "Alt-totals: 1/1 mac icin 8 oran" in capsys.readouterr().out


def _pinnacle_merdiveni(payload):
    for bk in payload["bookmakers"]:
        if bk["key"] == "pinnacle":
            for m in bk["markets"]:
                if m["key"] == "alternate_totals":
                    return m["outcomes"]
    raise AssertionError("pinnacle alternate_totals yok")


def test_fetch_alt_totals_yer_tutucu_basamak_OLAYI_DUSURMEZ(conn, monkeypatch, capsys):
    """ON-KAYIT raporlar/alt_totals_yer_tutucu_onkayit_2026-09-06.md (Hakan
    "uygula"): canlida onexbet Under 7.5 @1,00 (tek basamak) butun olayi
    dusuruyordu (34 olay / son uc daily ~%50 kayip). Yer tutucu basamak
    dogrulama ONCESI atilir, karsi taraf (gercek kotasyon) KALIR, olay
    yazilir, SERH satiri sayar."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    yuk = _merdiven("ev-yt")
    _pinnacle_merdiveni(yuk).extend([{"name": "Under", "point": 7.5, "price": 1.0},
                                     {"name": "Over", "point": 7.5, "price": 50.0}])
    monkeypatch.setattr(odds_api.http_client, "get", lambda url, **kw: _Resp(yuk))
    n = odds_api.fetch_alt_totals(conn, [(_SPORT["I1"], "ev-yt")])
    assert n == 9, "8 normal satir + Over 7.5 (gercek kotasyon); Under 7.5 @1.00 YOK"
    rows = {r[0] for r in conn.execute(
        "SELECT outcome FROM odds WHERE market = ? AND bookmaker = 'pinnacle'",
        (odds_api.ALT_TOTALS_DB_MARKET,))}
    assert "over7.5" in rows and "under7.5" not in rows
    out = capsys.readouterr().out
    assert "Alt-totals: 1/1 mac icin 9 oran" in out and "atlandi" not in out
    assert "SERH: 1 yer-tutucu basamak" in out and "1 olayda" in out
    assert "[cizgi: 7.5x1]" in out, "on-kayit beklentisi (uc cizgi) daily.log'dan okunabilmeli"
    assert odds_api.ALT_TOTALS_YER_TUTUCU_ONKAYIT in out


def test_fetch_alt_totals_yer_tutucu_YALNIZ_1_00_sinifi_fail_closed_korunur(conn, monkeypatch, capsys):
    """Suzgec yalniz fiyat < MIN sinifini atar; > MAX ve sayi-disi fiyat
    dogrulamaya gider ve olay ESKISI GIBI dusur (bozuk yuk korumasi
    gevsemedi). Diger marketlere dokunmaz."""
    from odds_sim import ingest_validation as iv

    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    yuk = _merdiven("ev-max")
    _pinnacle_merdiveni(yuk).append({"name": "Over", "point": 7.5, "price": 1500.0})
    monkeypatch.setattr(odds_api.http_client, "get", lambda url, **kw: _Resp(yuk))
    assert odds_api.fetch_alt_totals(conn, [(_SPORT["I1"], "ev-max")]) == 0
    assert "atlandi - outcome.price" in capsys.readouterr().out

    ham = {"bookmakers": [{"key": "x", "markets": [
        {"key": "alternate_totals", "outcomes": [{"name": "Under", "point": 0.5, "price": 1.0},
                                                 {"name": "Over", "point": 0.5, "price": 0.0},
                                                 {"name": "Over", "point": 1.5, "price": "1.0"},
                                                 {"name": "Under", "point": 1.5, "price": 1.001}]},
        {"key": "alternate_totals_corners", "outcomes": [{"name": "Over", "point": 4.5, "price": 1.0}]}]}]}
    suz, atilan = odds_api._yer_tutucu_suz(ham, "alternate_totals")
    assert atilan == [0.5, 0.5]
    m = suz["bookmakers"][0]["markets"]
    assert [o["price"] for o in m[0]["outcomes"]] == ["1.0", 1.001], \
        "sayi-disi fiyat dogrulamaya kalir; tam MIN sinirdaki fiyat gecerli"
    assert len(m[1]["outcomes"]) == 1, "korner marketine dokunmaz"
    assert iv.MIN_DECIMAL_ODDS == 1.001


def test_yer_tutucu_ON_KAYIT_belgesi_VAR():
    import pathlib

    import pytest

    kok = pathlib.Path(__file__).resolve().parents[1]
    belge = kok / odds_api.ALT_TOTALS_YER_TUTUCU_ONKAYIT
    if not belge.parent.is_dir():
        pytest.skip("raporlar/ dagitim artefaktinda YOK (DENIED_PARTS)")
    metin = belge.read_text(encoding="utf-8")
    assert belge.is_file() and "_yer_tutucu_suz" in metin and "MIN_DECIMAL_ODDS" in metin
    assert "alt_totals_sinav_protokolu_2026-09-03.md" in metin


def test_fetch_alt_totals_olu_olay_partiyi_dusurmez(conn, monkeypatch, capsys):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")

    def sahte(url, **kw):
        ev = url.split("/events/")[1].split("/")[0]
        return _Resp({}, status=404) if ev == "olu" else _Resp(_merdiven(ev))

    monkeypatch.setattr(odds_api.http_client, "get", sahte)
    n = odds_api.fetch_alt_totals(
        conn, [(_SPORT["I1"], "olu"), (_SPORT["SP1"], "sag")])
    assert n == 8
    out = capsys.readouterr().out
    assert "olu" in out and "atlandi" in out, "atlama SESSIZ olamaz"


# ---- >>> KARAR AKISINA YAPISAL KAPALILIK (bu dosyanin asil isi) -----------

def test_alt_totals_KONSENSUS_KURULAMAZ():
    """DATA-01 sekil kapisi alt_totals'i TANIMAZ -> p_market hic hesaplanmaz.

    Birisi _canonical_outcomes'a alt_totals eklerse bu test kirilir ve karar
    BILINCLI olmak zorunda kalir (kanitsiz market ilkesi: predict bugun
    totals'ta yalniz 2.5 yaziyor, 1.5/3.5 icin ne tahmin ne kanit var)."""
    for cizgi in ("", "2.5", "3.5"):
        assert value._canonical_outcomes(odds_api.ALT_TOTALS_DB_MARKET, cizgi) is None


def test_alt_totals_SETTLE_TANIMAZ():
    """settle._leg_won alt_totals icin None dondurmeli (sonuclanamaz).

    Skor TAM VERILIR (3-1, ftr=H) — yani None donusunun sebebi eksik veri
    DEGIL, marketin TANINMAMASIDIR. Kiyas capasi: ayni skorla 'totals'
    over2.5 True doner, yani test 'her sey None doner' diye bos yere
    gecmiyor."""
    kw = dict(hg=3, ag=1, ftr="H")
    assert settle._leg_won(odds_api.ALT_TOTALS_DB_MARKET, "over2.5", **kw) is None
    assert settle._leg_won("totals", "over2.5", **kw) is True, \
        "capa: taninan market ayni skorla karar uretebiliyor"


def test_alt_totals_DEFTERDE_AYRI_MARKET_ADI():
    """Ad bicimi bulk totals ile AYNI ('over2.5') ama market adi AYRI.

    Ayni market adini paylassalardi iki farkli buro derinligi ve iki farkli
    cekim ani tek kolonda karisirdi ('ayni ada iki olcum' sinifi)."""
    assert odds_api.ALT_TOTALS_DB_MARKET == "alt_totals" != "totals"
    o = {"name": "Over", "point": 2.5, "price": 1.9}
    assert odds_api._alt_totals_outcome(o) == "over2.5"
    assert odds_api._alt_totals_outcome({"name": "Over", "price": 1.9}) is None


def test_daily_alt_totals_adimini_TASIR():
    """cmd_daily adimi kaybetmemeli ve pencere/kota ekseni ALT_TOTALS
    DALININ KENDISINDE olmali.

    >>> ILK YAZIMDA BU TEST BOSTU (2026-09-01 adversaryel turu buldu):
    `'korner_kota_uygun' in kaynak` ve `'value.MAX_ODDS_AGE_H' in kaynak`
    iddialari cmd_daily'nin ZATEN VAR OLAN korner blogundan tatmin
    oluyordu, yani "alt_totals dalindan kota tabanini kaldir" mutasyonu
    YAKALANMIYORDU. Bu, deponun UC kez cezalandirdigi "hatali
    konfigurasyon testi KIRMAZ, testi ORTADAN KALDIRIR" sinifinin
    dorduncu tekrariydi. Cozum: kaynak alt_totals DILIMINE bolunur."""
    import inspect

    from odds_sim import cli

    kaynak = inspect.getsource(cli.cmd_daily)
    assert "alt_totals_targets" in kaynak
    assert "fetch_alt_totals" in kaynak

    # YALNIZ alt_totals dilimi: adimin basligindan fetch cagrisinin sonuna
    bas = kaynak.index("Alternate totals merdiveni")
    dilim = kaynak[bas:kaynak.index("fetch_alt_totals", bas) + 200]
    assert "korner_kota_uygun" in dilim, \
        "kota tabani ALT_TOTALS DALINDA da kontrol edilmeli (korner blogu sayilmaz)"
    assert "value.MAX_ODDS_AGE_H" in dilim, \
        "pencere ALT_TOTALS DALINDA value'dan gelmeli — sabit yazilirsa ayrisir"


def test_PREDICT_totals_cizgi_kumesi_KILITLI(conn):
    """>>> ONLEYICI KILIT (2026-09-01 adversaryel turu): totals CIZGI
    KAPISI ZATEN ACIK ve alt_totals dogal freni kaldiriyor.

    Olculdu: `_canonical_outcomes('totals', line)` HER cizgiyi tanir,
    `settle._leg_won` totals'i her cizgide sonuclandirir ve bulk `totals`
    marketinde son 7 gunde ALTI cizgi MIN_BOOKMAKERS=3'u geciyor
    (2.5->17 buro, 3.5->16, 1.5->13, 3.0->7, 2.0->6, 2.25->3). Bugun
    3.5'in kupon adayi OLMAMASININ TEK sebebi `predict`'in yalnizca 2.5
    yazmasidir — bir KOD SABITI degil, bir YAN ETKI.

    Bu test o yan etkiyi ACIK BIR SOZLESMEYE cevirir: predict'in totals
    cizgi kumesi degisirse (or. over3.5 eklenirse) test kirilir ve karar
    BILINCLI olmak zorunda kalir. `_tradeable`'a cizgi kapisi eklemek bir
    KAPI SABITI degisikligidir ve AYRI karardir (bu turda YAPILMADI)."""
    import inspect

    from odds_sim import predict

    kaynak = inspect.getsource(predict)
    for cizgi in ("3.5", "1.5", "4.5", "3.0"):
        assert f"over{cizgi}" not in kaynak and f"'{cizgi}'" not in kaynak, \
            (f"predict totals'ta {cizgi} cizgisi yaziyor gorunuyor — bu bir "
             "KAPI ACILISIDIR: _canonical_outcomes ve settle o cizgiyi zaten "
             "tanir, yani aday ANINDA oynanabilir olur. Karar bilincli mi?")
    assert "2.5" in kaynak, "capa: 2.5 cizgisi gercekten kaynakta geciyor"
