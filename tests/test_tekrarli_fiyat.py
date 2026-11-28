"""Ayni buro + ayni secim icin BIRDEN COK fiyat (2026-09-01).

GERCEK VAKA: bes bolgeli korner cekimi `fanduel`'i akisa soktu ve fanduel
TEK market nesnesinde IKI merdiven gonderiyor (49 outcome, 25 anahtarin
24'u cift, ayirt edici alan YOK). `insert_odds` INSERT OR IGNORE oldugu
icin payload sirasindaki ILK fiyat sessizce kazaniyordu — yani secim
KEYFIYDI. Olculen etki en iyi fiyatta ort 0.032 / maks 0.12 ve bir vakada
MAX_PRICE_CORNERS kapisini ceviriyordu.

Buradaki testler UC seyi kilitler: (1) secim DETERMINISTIK ve en dusuk
fiyat kazanir, (2) tekillestirme SESSIZ degil, (3) payload SIRASI sonucu
DEGISTIRMEZ (asil kusur buydu).
Resmi mock noktasi http_client.get (I-06).
"""

import json
from datetime import datetime, timedelta, timezone

from odds_sim import db, odds_api

NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)
_SPORT = {v: k for k, v in odds_api.SPORT_KEYS.items()}


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class _Resp:
    def __init__(self, payload, status=200, kalan="19000"):
        self.status_code = status
        self.content = json.dumps(payload).encode("utf-8")
        self.headers = {"x-requests-remaining": kalan,
                        "x-requests-used": "1000", "date": "d"}


def _fanduel_olay(ev_id, ters=False):
    """Gercek fanduel yapisi: TEK market nesnesi, ayni (name, point) IKI kez.

    A merdiveni once, B sonra (ters=True ile sira degisir). Gercek olculen
    ornek: Celta 9.5 over A=2.52 / B=2.40 — A, MAX_PRICE_CORNERS=2.5'in
    USTUNDE, B ALTINDA."""
    a = [{"name": "Over", "point": 9.5, "price": 2.52},
         {"name": "Under", "point": 9.5, "price": 1.55}]
    b = [{"name": "Over", "point": 9.5, "price": 2.40},
         {"name": "Under", "point": 9.5, "price": 1.60}]
    sira = (b + a) if ters else (a + b)
    return {"id": ev_id, "commence_time": _iso(NOW + timedelta(hours=6)),
            "home_team": f"Ev-{ev_id}", "away_team": f"Dep-{ev_id}",
            "bookmakers": [
                {"key": "fanduel", "markets": [
                    {"key": "alternate_totals_corners", "outcomes": sira}]},
                {"key": "pinnacle", "markets": [
                    {"key": "alternate_totals_corners", "outcomes": [
                        {"name": "Over", "point": 9.5, "price": 1.90},
                        {"name": "Under", "point": 9.5, "price": 1.85}]}]}]}


def _oranlar(conn, buro):
    return dict(conn.execute(
        """SELECT outcome, price FROM odds
           WHERE market='corners' AND bookmaker=?""", (buro,)).fetchall())


# ---- saf yardimci ---------------------------------------------------------

def test_tekil_fiyatlar_EN_DUSUGU_secer():
    bk = _fanduel_olay("e1")["bookmakers"][0]
    fiyat, tekrar = odds_api.tekil_fiyatlar(
        bk, "alternate_totals_corners", lambda o: odds_api._corner_outcome(o, None))
    assert fiyat == {"over9.5": 2.40, "under9.5": 1.55}, \
        "her secimde EN DUSUK fiyat kalmali"
    assert tekrar == 2, "collapse edilen tekrar sayisi raporlanmali"


def test_tekil_fiyatlar_PAYLOAD_SIRASINDAN_BAGIMSIZ():
    """ASIL KUSUR BUYDU: eskiden sira sonucu belirliyordu."""
    duz = odds_api.tekil_fiyatlar(
        _fanduel_olay("e1")["bookmakers"][0], "alternate_totals_corners",
        lambda o: odds_api._corner_outcome(o, None))
    ters = odds_api.tekil_fiyatlar(
        _fanduel_olay("e1", ters=True)["bookmakers"][0], "alternate_totals_corners",
        lambda o: odds_api._corner_outcome(o, None))
    assert duz == ters, "iki merdiven sirasi ayni sonucu vermeli"


def test_tekil_fiyatlar_TEKRARSIZ_BUROYU_bozmaz():
    bk = _fanduel_olay("e1")["bookmakers"][1]        # pinnacle, tekrarsiz
    fiyat, tekrar = odds_api.tekil_fiyatlar(
        bk, "alternate_totals_corners", lambda o: odds_api._corner_outcome(o, None))
    assert fiyat == {"over9.5": 1.90, "under9.5": 1.85}
    assert tekrar == 0, "tekrar yoksa sayac 0 kalmali (SERH satiri basilmasin)"


def test_tekil_fiyatlar_AYNI_ANAHTARLI_IKI_MARKET_NESNESINI_de_birlestirir():
    """Olculen fanduel TEK nesne gonderiyordu; kural yine de genis tutuldu."""
    bk = {"key": "x", "markets": [
        {"key": "alternate_totals_corners", "outcomes": [
            {"name": "Over", "point": 9.5, "price": 2.52}]},
        {"key": "alternate_totals_corners", "outcomes": [
            {"name": "Over", "point": 9.5, "price": 2.40}]}]}
    fiyat, tekrar = odds_api.tekil_fiyatlar(
        bk, "alternate_totals_corners", lambda o: odds_api._corner_outcome(o, None))
    assert fiyat == {"over9.5": 2.40} and tekrar == 1


# ---- uctan uca: cekim yolu ------------------------------------------------

def test_fetch_corner_events_tekrarli_buroyu_TEKILLESTIRIR(conn, monkeypatch, capsys):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    monkeypatch.setattr(odds_api.http_client, "get",
                        lambda url, **kw: _Resp(_fanduel_olay("ev-1")))
    n = odds_api.fetch_corner_events(conn, [(_SPORT["I1"], "ev-1")])

    assert n == 4, "iki buro x iki secim = 4 satir (tekrar yazilmaz)"
    assert _oranlar(conn, "fanduel") == {"over9.5": 2.40, "under9.5": 1.55}
    assert _oranlar(conn, "pinnacle") == {"over9.5": 1.90, "under9.5": 1.85}, \
        "temiz buro etkilenmemeli"
    out = capsys.readouterr().out
    assert "tekrarli sonuc tekillestirildi" in out, "tekillestirme SESSIZ olamaz"


def test_fetch_corner_events_PAYLOAD_SIRASI_defteri_DEGISTIRMEZ(
        conn, monkeypatch):
    """Ayni maci iki payload sirasiyla cekmek AYNI defteri uretmeli.

    ESKI DAVRANISTA: A once ise over9.5=2.52 (MAX_PRICE_CORNERS=2.5 USTU,
    kupon disi), B once ise 2.40 (ALTI, uygun) — yani saglayicinin sirasi
    ayagin uygunlugunu ceviriyordu."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    for ters in (False, True):
        conn.execute("DELETE FROM odds")
        monkeypatch.setattr(odds_api.http_client, "get",
                            lambda url, _t=ters, **kw: _Resp(_fanduel_olay("ev-1", _t)))
        odds_api.fetch_corner_events(conn, [(_SPORT["I1"], "ev-1")])
        assert _oranlar(conn, "fanduel")["over9.5"] == 2.40, \
            f"sira (ters={ters}) sonucu degistirmemeli"


def test_fetch_odds_bulk_yolu_da_tekillestirir(conn, monkeypatch, capsys):
    """Bulk yolda tekrar OLCULMEDI ama iki yol AYNI kurali uygulamali;
    ayrica 'spreads' akimi bu sinifa karsi hic sinanmamisti."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    # DUSUK fiyat ONCE gelir: boylece "son kazanir" ile "en dusuk kazanir"
    # AYRISIR. (Ilk yazimda dusuk fiyat sondaydi ve mutasyon KACTI —
    # fikstur ayirt edici degildi.)
    olay = [{"id": "b1", "commence_time": _iso(NOW + timedelta(hours=6)),
             "home_team": "Ev", "away_team": "Dep",
             "bookmakers": [{"key": "fanduel", "markets": [
                 {"key": "totals", "outcomes": [
                     {"name": "Over", "point": 2.5, "price": 1.95},
                     {"name": "Over", "point": 2.5, "price": 2.10},
                     {"name": "Under", "point": 2.5, "price": 1.80}]},
                 {"key": "spreads", "outcomes": [
                     {"name": "Ev", "point": -1.0, "price": 2.20},
                     {"name": "Ev", "point": -1.0, "price": 2.30}]}]}]}]
    monkeypatch.setattr(odds_api.http_client, "get", lambda url, **kw: _Resp(olay))
    odds_api.fetch_odds(conn, ["soccer_italy_serie_a"])

    assert dict(conn.execute(
        "SELECT outcome, price FROM odds WHERE market='totals'").fetchall()) == \
        {"over2.5": 1.95, "under2.5": 1.80}
    assert dict(conn.execute(
        "SELECT outcome, price FROM odds WHERE market='spreads'").fetchall()) == \
        {"home-1.0": 2.20}
    out = capsys.readouterr().out
    assert "tekrarli sonuc tekillestirildi" in out
    assert "BULK yolda tekrar BEKLENMIYORDU" in out, \
        "bulk'ta tekrar SINIF GENISLEMESIDIR, ayri uyari almali"


def test_fetch_odds_bulk_PAYLOAD_SIRASINDAN_bagimsiz(conn, monkeypatch):
    """Bulk yolda da sira sonucu degistirmemeli (korner yolunun aynasi)."""
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")

    def olay(ters):
        f = [{"name": "Over", "point": 2.5, "price": 1.95},
             {"name": "Over", "point": 2.5, "price": 2.10}]
        return [{"id": "b1", "commence_time": _iso(NOW + timedelta(hours=6)),
                 "home_team": "Ev", "away_team": "Dep",
                 "bookmakers": [{"key": "fanduel", "markets": [
                     {"key": "totals",
                      "outcomes": (f[::-1] if ters else f)}]}]}]

    for ters in (False, True):
        conn.execute("DELETE FROM odds")
        monkeypatch.setattr(odds_api.http_client, "get",
                            lambda url, _t=ters, **kw: _Resp(olay(_t)))
        odds_api.fetch_odds(conn, ["soccer_italy_serie_a"])
        assert conn.execute(
            "SELECT price FROM odds WHERE market='totals'").fetchone()[0] == 1.95, \
            f"bulk sira (ters={ters}) sonucu degistirmemeli"


def test_insert_odds_INSERT_OR_IGNORE_hala_idempotent(conn):
    """Tekillestirme parse aninda yapilir; insert_odds semantigi DEGISMEDI.

    Ayni cekimin iki kez kosmasi kopya satir uretmemeli (idempotans) —
    duzeltmenin insert_odds'a TASINMADIGININ kilidi.

    IKINCI fiyat BILEREK DAHA DUSUK: boylece "ILK kazanir" (IGNORE) ile
    "en dusuk kazanir" AYRISIR. (Ilk yazimda ikinci fiyat yuksekti ve
    insert_odds'u MIN-guncellemeye ceviren mutasyon KACMISTI.)"""
    mid = db.upsert_match(conn, league="I1", match_date=_iso(NOW),
                          home_team="A", away_team="B", status="scheduled",
                          source="test")
    db.insert_odds(conn, mid, "b1", "corners", "over9.5", 1.90, "t1")
    db.insert_odds(conn, mid, "b1", "corners", "over9.5", 1.50, "t1")
    assert conn.execute(
        "SELECT price FROM odds WHERE match_id=?", (mid,)).fetchall() == [(1.90,)], \
        "insert_odds INSERT OR IGNORE kalmali — tekillestirme PARSE aninda"
