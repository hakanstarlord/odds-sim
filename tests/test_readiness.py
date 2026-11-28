"""Canliya gecis sayaci (readiness): uc kapinin durumu.

CLV karar kapisi v1.6.5: mac-gunu kumeli ort. log CLV %95 alt siniri > 0
(beat rate bilgi metrigi). Karar kagit defter bosken donduruldu.

Y-05 yeterlilik on-sartlari (kod inceleme 2026-07-24, defter YINE bosken;
formul degismedi): CLV yalniz GERCEK kapanisli ayaklardan olculur (kickoff'a
<=3 saat penceresindeki son cekim — sabah fiyatina geri dusus sahte pozitif
uretirdi) ve kapi icin kapsam >= %80, mac gunu >= 10, kume varyansi > 0 sarti
aranir.
"""

import pytest

from odds_sim import db, monitor


def test_readiness_bos_defter(conn):
    hz = monitor.readiness(conn)
    assert (hz["n"], hz["n_ok"], hz["ready"]) == (0, False, False)
    assert hz["clv_beat"] is None and hz["logloss"] is None
    assert hz["clv_mean"] is None and hz["clv_lo"] is None
    assert hz["clv_cov"] is None and hz["clv_days"] == 0
    assert hz["n_target"] == 300 and hz["clv_beat_info"] == 0.60


def _leg(conn, result, alinan, kapanis, source="auto", day="2026-08-15",
         closing=True, mid=None, acilis="2026-08-10T00:00:00Z"):
    """Sonuclanmis tek ayak. Mac 18:00'de baslar; 09:00 sabah cekimi (alinan
    fiyat) HER ZAMAN vardir ama kapanis PENCERESI disidir — referans olamaz.
    closing=True ise 16:30'da (pencere ici) gercek kapanis cekimi eklenir.
    mid verilirse yeni mac ACILMAZ, ayak o maca baglanir (cift-maruziyet
    senaryolari icin). acilis = kuponun created_at damgasi (varsayilan
    UFUK_DONUM oncesi — iki-donem testleri icin degistirilebilir).
    match_id dondurur."""
    kickoff = f"{day}T18:00:00Z"
    if mid is None:
        mid = db.upsert_match(conn, league="E0", match_date=kickoff,
                              home_team=f"H{alinan}{kapanis}{result}{source}{day}{closing}",
                              away_team="X", source="test", status="finished")
    cur = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source)
           VALUES (?, 'single', ?, 0.5, 0.05, ?, ?)""",
        (acilis, alinan, "won" if result == "won" else "lost", source))
    conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                    price, prob, result)
           VALUES (?, ?, '1x2', 'H', ?, 0.55, ?)""",
        (cur.lastrowid, mid, alinan, result))
    db.insert_odds(conn, mid, "pinnacle", "1x2", "H", alinan,
                   f"{day}T09:00:00Z")
    if closing:
        db.insert_odds(conn, mid, "pinnacle", "1x2", "H", kapanis,
                       f"{day}T16:30:00Z")
    conn.commit()
    return mid


def test_readiness_market_perf_ayri_anahtar_ve_duz_roi(conn):
    """7. inceleme acik kalemi (2026-09-03): market bazli performans AYRI
    anahtarda — `markets` sozlugunun tipi degismez (panel int(v) okur)."""
    _leg(conn, "won", 2.0, 1.9, day="2026-08-15")
    _leg(conn, "lost", 1.8, 1.7, day="2026-08-16")
    _leg(conn, "won", 3.0, 2.8, day="2026-08-17", source="manual")  # sayilmaz
    hz = monitor.readiness(conn)
    assert hz["markets"] == {"1x2": 2}
    assert set(hz["market_perf"]) == {"1x2"}
    p = hz["market_perf"]["1x2"]
    assert p["n"] == 2 and p["won"] == 1
    # duz ROI ayak fiyatindan: (2.0-1) + (-1) = 0 -> 0/2
    assert abs(p["roi_flat"] - 0.0) < 1e-9
    assert all(isinstance(v, int) for v in hz["markets"].values())


def test_readiness_clv_sayimi(conn):
    # 3 ayak ayni gunde: beat rate (bilgi) 2/3 ama TEK mac gunuyle guven
    # araligi kurulamaz -> karar kapisi muhafazakar tarafta KAPALI kalir
    _leg(conn, "won", 2.10, 2.00)
    _leg(conn, "lost", 1.90, 1.85)
    _leg(conn, "lost", 1.80, 1.95)
    hz = monitor.readiness(conn)
    assert hz["n"] == 3 and not hz["n_ok"]          # 3/300
    assert hz["clv_n"] == 3
    assert hz["clv_cov"] == pytest.approx(1.0)      # hepsi gercek kapanisli
    assert hz["clv_days"] == 1
    assert hz["clv_beat"] == pytest.approx(2 / 3)   # bilgi metrigi
    assert hz["clv_mean"] is not None
    assert hz["clv_lo"] is None and hz["clv_ok"] is False
    assert hz["logloss_n"] == 0                     # tahmin kaydi yok
    assert not hz["ready"]


def test_sifir_sacilim_ve_az_gun_kapi_acamaz(conn):
    # Kod inceleme Y-05 senaryosu: 4 gun x 2 ayak, hepsi ayni +%1 —
    # gunler-arasi sacilim sifir oldugundan alt sinir = ortalama cikip
    # kapiyi ACABILIYORDU. Artik dejenere sacilim (SE=0) aralik sayilmaz
    # ve 10 mac-gunu tabani dolmadan kapi acilmaz.
    for day in ("2026-08-01", "2026-08-08", "2026-08-15", "2026-08-22"):
        _leg(conn, "won", 2.02, 2.00, day=day)
        _leg(conn, "lost", 2.02, 2.00, day=day)
    hz = monitor.readiness(conn)
    assert hz["clv_n"] == 8 and hz["clv_days"] == 4
    assert hz["clv_mean"] == pytest.approx(0.00995, abs=1e-4)  # ln(1.01)
    assert hz["clv_lo"] is None        # SE=0: aralik kurulamamis sayilir
    assert hz["clv_ok"] is False


def test_kapi_gercekci_kosullarda_acilir(conn):
    # 10 mac gunu, gunler arasi gercek sacilim, tam kapsam: alt sinir
    # pozitif VE yeterlilik sartlari dolu -> CLV kapisi ACIK. ready yine
    # False (N=20/300, log-loss verisi yok) — kapilar bagimsiz.
    days = [f"2026-08-{d:02d}" for d in range(1, 11)]
    for i, day in enumerate(days):
        alinan = 2.02 if i % 2 == 0 else 2.03
        _leg(conn, "won", alinan, 2.00, day=day)
        _leg(conn, "lost", alinan, 2.00, day=day)
    hz = monitor.readiness(conn)
    assert hz["clv_n"] == 20 and hz["clv_days"] == 10
    assert hz["clv_cov"] == pytest.approx(1.0)
    assert hz["clv_lo"] is not None and hz["clv_lo"] > 0
    assert hz["clv_ok"] is True
    assert not hz["ready"]


def test_dusuk_kapanis_kapsami_kapiyi_kapatir(conn):
    # Ayni guclu CLV serisi + kapanis cekimi OLMAYAN 6 ayak: sabah fiyatina
    # geri dusus YOK (Y-05 sahte-pozitif engeli) -> o ayaklar olcum disi,
    # kapsam 20/26 ~ %77 < %80 -> istatistik pozitif olsa da kapi KAPALI.
    days = [f"2026-08-{d:02d}" for d in range(1, 11)]
    for i, day in enumerate(days):
        alinan = 2.02 if i % 2 == 0 else 2.03
        _leg(conn, "won", alinan, 2.00, day=day)
        _leg(conn, "lost", alinan, 2.00, day=day)
    for day in days[:6]:
        _leg(conn, "won", 2.50, 2.00, day=day, closing=False)
    hz = monitor.readiness(conn)
    assert hz["n"] == 26
    assert hz["clv_n"] == 20                 # kapanissiz ayak CLV'ye girmedi
    assert hz["clv_cov"] == pytest.approx(20 / 26)
    assert hz["clv_lo"] is not None and hz["clv_lo"] > 0
    assert hz["clv_ok"] is False


def test_readiness_asimetri_beat_gecer_kapi_gecirmez(conn):
    # Kapinin varlik sebebi (Defter A kusuru): her gunde 3 ayak +%1 yakalar,
    # 2 ayak -%2.5 kacirir -> beat %60 (eski kapi GECERDI) ama ortalama log
    # CLV negatif -> yeni kapi kapali.
    for day in ("2026-08-01", "2026-08-08", "2026-08-15",
                "2026-08-22", "2026-08-29"):
        for _ in range(3):
            _leg(conn, "won", 2.02, 2.00, day=day)      # +%1
        for _ in range(2):
            _leg(conn, "lost", 1.95, 2.00, day=day)     # -%2.5
    hz = monitor.readiness(conn)
    assert hz["clv_beat"] == pytest.approx(0.60)        # eski esik tam sinirda
    assert hz["clv_mean"] < 0
    assert hz["clv_ok"] is False


def test_readiness_manuel_ayak_sayilmaz(conn):
    # Kanit defteri = otomatik akis; elle acilan kupon (yangin merdiveni)
    # N ve CLV kapilarina girmez (2. bagimsiz degerlendirici, 2026-07-24).
    _leg(conn, "won", 2.10, 2.00)                    # auto: sayilir
    _leg(conn, "won", 2.30, 2.00, source="manual")   # manuel: sayilmaz
    hz = monitor.readiness(conn)
    assert hz["n"] == 1 and hz["n_manual"] == 1
    assert hz["clv_n"] == 1
    assert hz["clv_cov"] == pytest.approx(1.0)
    assert hz["clv_beat"] == pytest.approx(1.0)      # manuel CLV katilmadi
    assert hz["markets"] == {"1x2": 1}               # kirilim da auto-only


def test_readiness_ayrik_mac_sayaci(conn):
    # 8. dis belge (2026-08-20) M4 — 20810 sinifinin mekanigi: ayni maca iki
    # sonuclanmis auto ayak dustugunde N sayaci ayak sayar (sisik), yeni
    # n_distinct AYRIK maci sayar. Okuma kurali (2026-08-15): karar esigi
    # okunurken ayrik mac esastir. ready hesabi DEGISMEDI.
    mid = _leg(conn, "won", 2.10, 2.00)
    _leg(conn, "lost", 1.90, 1.85, mid=mid)          # AYNI mac, ikinci kupon
    _leg(conn, "won", 2.05, 2.00, day="2026-08-16")  # ayri mac
    hz = monitor.readiness(conn)
    assert hz["n"] == 3
    assert hz["n_distinct"] == 2
    assert hz["ready"] is False


def test_readiness_ayrik_mac_manuel_karismaz(conn):
    # n_distinct de yalniz auto evreninden sayar — manuel ayak ne N'e ne
    # ayrik-mac sayacina girer (kanit defteri popülasyonu tek kural).
    mid = _leg(conn, "won", 2.10, 2.00)
    _leg(conn, "won", 2.30, 2.00, source="manual", mid=mid)
    hz = monitor.readiness(conn)
    assert hz["n"] == 1 and hz["n_manual"] == 1
    assert hz["n_distinct"] == 1


def test_readiness_ufuksuz_donem_sayaci(conn):
    # Iki-donem serhinin mekanigi (8. dis belge M7 ara-yolu): UFUK_DONUM
    # oncesi acilan kuponlarin sonuclanmis ayaklari n_ufuksuz'da sayilir;
    # manuel ayak yine karismaz. ready hesabi DEGISMEDI.
    _leg(conn, "won", 2.10, 2.00)                                # varsayilan: ufuksuz
    _leg(conn, "lost", 1.90, 1.85, acilis="2026-08-13T12:00:00Z")  # ufuksuz
    _leg(conn, "won", 2.05, 2.00, acilis="2026-08-14T06:00:00Z")   # tam sinirda: ufuklu
    _leg(conn, "won", 2.20, 2.00, acilis="2026-08-16T09:10:00Z")   # ufuklu
    _leg(conn, "won", 2.30, 2.00, source="manual")                 # manuel: sayilmaz
    hz = monitor.readiness(conn)
    assert hz["n"] == 4
    assert hz["n_ufuksuz"] == 2
    assert hz["ready"] is False


def test_clv_donem_bilgi_iki_dilim_ve_tek_dilim():
    import pandas as pd
    # Eski dilim iyimser senaryo: ufuksuz ayaklar kapanisi daha cok yener.
    df = pd.DataFrame({
        "alinan":  [2.20, 2.20, 2.02, 2.02],
        "kapanis": [2.00, 2.00, 2.00, 2.00],
        "acilis":  ["2026-08-01T00:00:00Z", "2026-08-05T00:00:00Z",
                    "2026-08-14T06:00:00Z", "2026-08-16T00:00:00Z"]})
    don = monitor.clv_donem_bilgi(df)
    assert don is not None
    assert (don["eski_n"], don["yeni_n"]) == (2, 2)
    assert don["eski_log"] > don["yeni_log"]
    # Tek dilime dusen defter (ufuksuz kuyruk erimis): satir susar.
    assert monitor.clv_donem_bilgi(df[df["acilis"] >= "2026-08-14"]) is None
    assert monitor.clv_donem_bilgi(df.iloc[0:0]) is None
    # acilis kolonu olmayan cerceve (eski cagiran): None, patlama yok.
    assert monitor.clv_donem_bilgi(df.drop(columns=["acilis"])) is None


def test_clv_gate_bos_ve_tek_gun():
    import pandas as pd
    bos = monitor.clv_gate(pd.DataFrame(columns=["alinan", "kapanis", "mac_gunu"]))
    assert bos == {"clv_mean": None, "clv_lo": None, "clv_ok": False,
                   "clv_days": 0}
    tek = monitor.clv_gate(pd.DataFrame({
        "alinan": [2.1, 2.2], "kapanis": [2.0, 2.0],
        "mac_gunu": ["2026-08-01", "2026-08-01"]}))
    assert tek["clv_mean"] > 0 and tek["clv_lo"] is None
    assert tek["clv_days"] == 1
    assert tek["clv_ok"] is False
