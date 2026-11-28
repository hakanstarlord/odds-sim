"""Golge defterin TEKRARLI ikizi: pick_snapshots (2026-09-07, Hakan
"veri hattı önerisini uygula").

NEDEN VAR: `shadow_picks` UNIQUE(match_id, market, outcome) tasir, yani
anahtar basina yalniz ILK taramayi tutar. Bu, iki seyi YAPISAL olarak
olculemez kilar ve ikisi de raporlarla belgeli:
  (1) `p_est` suruklenmesi (buharlasma protokolu §7.1'in L2 siniri);
  (2) karar gununun havuzu geriye donuk kurulunca GERCEGINDEN KUCUK cikar
      (raporlar/golge_a2_mekanizma_2026-09-07.md L1) — o olcumde dal E2
      ARTIK cikti ve artik payin 0,50'si tam bu yanlilik yuzunden GERCEK
      DEGIL UST SINIR sayildi.

Kilitlenenler: (1) her tarama YENI satir birakir (shadow_picks'in tersi);
(2) AYNI tarama iki kez kosarsa satir COGALMAZ (UNIQUE'te taken_at var);
(3) bos aday cercevesi 0 doner ve tabloya dokunmaz; (4) YAPISAL KAPALILIK —
tabloyu HICBIR modul OKUMAZ, karar akisi adini bile anmaz (yazan value.py
ve tetikleyen cli.py haric); (5) sema sekli /api/saglik'in okudugu
expected_shape'e girer.
"""
from pathlib import Path

import pandas as pd

from odds_sim import db, value

KOK = Path(__file__).parents[1] / "odds_sim"


def _mac(conn, ad="GX"):
    return db.upsert_match(conn, league="E0", match_date="2099-03-01T18:00Z",
                           home_team=ad, away_team="GY", status="scheduled",
                           source="test")


def _satir(mid, **ek):
    r = {"match_id": mid, "league": "E0", "market": "1x2", "outcome": "H",
         "price": 1.85, "bookmaker": "b1", "p_model": 0.6, "p_market": 0.55,
         "p_est": 0.575, "ev": 0.064, "tradeable": True}
    r.update(ek)
    return r


def test_her_tarama_yeni_satir_birakir(conn, monkeypatch):
    """shadow_picks'in TERSI: ayni secim ikinci taramada YENIDEN yazilir.

    Bu testin butun anlami budur — fotograf hatti tam olarak golge
    defterin ILK-goruntu sinirini kapatmak icin var; tekrar yazmazsa
    hicbir ise yaramaz."""
    mid = _mac(conn)
    monkeypatch.setattr(value.zaman, "utc_now_iso",
                        lambda: "2026-09-07T06:00:00Z")
    assert value.record_pick_snapshot(conn, pd.DataFrame([_satir(mid)])) == 1
    # ertesi gun: fiyat ve tradeable degisti — IKISI DE saklanir
    monkeypatch.setattr(value.zaman, "utc_now_iso",
                        lambda: "2026-09-08T06:00:00Z")
    assert value.record_pick_snapshot(
        conn, pd.DataFrame([_satir(mid, price=1.70, ev=-0.02,
                                   tradeable=False)])) == 1
    satirlar = conn.execute(
        "SELECT taken_at, price, tradeable FROM pick_snapshots "
        "WHERE match_id = ? ORDER BY taken_at", (mid,)).fetchall()
    assert satirlar == [("2026-09-07T06:00:00Z", 1.85, 1),
                        ("2026-09-08T06:00:00Z", 1.70, 0)]
    # golge defter AYNI girdilerde tek satirda kalir (sozlesme farki)
    value.record_shadow(conn, pd.DataFrame([_satir(mid)]))
    value.record_shadow(conn, pd.DataFrame([_satir(mid, price=1.70)]))
    assert conn.execute(
        "SELECT COUNT(*) FROM shadow_picks WHERE match_id = ?",
        (mid,)).fetchone()[0] == 1


def test_ayni_tarama_iki_kez_kosarsa_cogalmaz(conn, monkeypatch):
    """Retry / elle ikinci kosum defteri sismemeli (UNIQUE'te taken_at var)."""
    mid = _mac(conn)
    monkeypatch.setattr(value.zaman, "utc_now_iso",
                        lambda: "2026-09-07T06:00:00Z")
    df = pd.DataFrame([_satir(mid)])
    assert value.record_pick_snapshot(conn, df) == 1
    assert value.record_pick_snapshot(conn, df) == 0
    assert conn.execute("SELECT COUNT(*) FROM pick_snapshots").fetchone()[0] == 1


def test_bos_cerceve_sifir_doner(conn):
    assert value.record_pick_snapshot(conn, pd.DataFrame()) == 0
    assert conn.execute("SELECT COUNT(*) FROM pick_snapshots").fetchone()[0] == 0


def test_coklu_secim_tek_taramada(conn, monkeypatch):
    mid1, mid2 = _mac(conn, "GX"), _mac(conn, "GZ")
    monkeypatch.setattr(value.zaman, "utc_now_iso",
                        lambda: "2026-09-07T06:00:00Z")
    df = pd.DataFrame([_satir(mid1), _satir(mid1, outcome="A", price=4.2),
                       _satir(mid2, market="totals", outcome="over2.5")])
    assert value.record_pick_snapshot(conn, df) == 3


def test_karar_akisina_yapisal_kapali():
    """Tabloyu HICBIR modul OKUMAZ; karar akisi adini bile anmaz.

    Yazan value.py'dir (record_shadow'un emsali) ve tetikleyen cli.py —
    ikisi izin listesindedir; db.py semayi tasir. Yeni bir OKUYUCU bu
    testi ve gerekcesini degistirmek ZORUNDA (oran yorungesi kilidinin
    ayni kalibi)."""
    metin = {p.name: p.read_text(encoding="utf-8") for p in KOK.glob("*.py")}
    anan = sorted(ad for ad, t in metin.items() if "pick_snapshots" in t)
    assert anan == ["cli.py", "db.py", "value.py"], anan
    okuyan = sorted(ad for ad, t in metin.items() if "FROM pick_snapshots" in t)
    assert okuyan == [], okuyan
    # yazan modul de yalniz INSERT eder
    assert "SELECT" not in metin["value.py"].split("record_pick_snapshot")[1][:1400]
    for karar in ("coupon.py", "settle.py", "monitor.py", "panel.py",
                  "butce.py", "predict.py", "roi.py", "model.py",
                  "backtest.py", "esikler.py", "panel_api.py"):
        assert "pick_snapshots" not in metin.get(karar, ""), karar


def test_sema_seklinde_var():
    """Yeni TABLO schema_version'i degistirmez (db.py'nin P-07 notu) —
    ama /api/saglik'in okudugu SEKIL karsilastirmasina girmeli, yoksa
    dusurulmus bir kopya sessizce saglikli gorunur."""
    sekil = db.expected_shape()
    assert "pick_snapshots" in sekil
    assert {"taken_at", "match_id", "market", "outcome", "p_est", "ev",
            "tradeable"} <= sekil["pick_snapshots"]


def test_daily_fotografi_sessiz_gecmez():
    """cli daily: satir sayisi BASILIR — 'fotograf alinmadi' ile 'aday
    yoktu' ayni sey degildir (ufuk kirpmasinin emsali)."""
    cli = (KOK / "cli.py").read_text(encoding="utf-8")
    assert "record_pick_snapshot" in cli
    assert "Tekrarli fotograf" in cli
