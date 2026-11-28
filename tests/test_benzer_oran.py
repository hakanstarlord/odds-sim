"""Benzer oranlı geçmiş maçlar (benzer_oran) — panel bilgisi katmanı.

Değer iddiası yok (kopyalama stratejisi 5/5 negatif ölçüldü — modül
docstring'i); burada kilitlenen şey GÖSTERİMİN doğruluğu: komşu seçimi
en-yakın sıralı, özet frekanslar sayımla birebir, arşiv yokken sayfa
düşmez (None → bölüm çizilmez).
"""

import pytest

from odds_sim import benzer_oran, db


def _fixture_csv(tmp_path, monkeypatch, satirlar):
    yol = tmp_path / benzer_oran.DOSYA_ADI
    baslik = ("Division,MatchDate,HomeTeam,AwayTeam,FTHome,FTAway,"
              "HTHome,HTAway,OddHome,OddDraw,OddAway\n")
    yol.write_text(baslik + "\n".join(satirlar), encoding="utf-8")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "x.db")
    benzer_oran._MEMO.update({"yol": None, "veri": None})


def test_benzer_maclar_ozet_ve_en_yakin_siralama(tmp_path, monkeypatch):
    # Hedef profil ~(pH .62, pD .21): 1.50/4.50/6.00. Dort yakin komsu +
    # bir UZAK profil (dusuk favori) — uzak olan ornek listesinin SONUNA
    # duser (siralama mesafeyle).
    # Mesafeler BILEREK karisik sirada; monotonluk iddiasi TERS-YON
    # mutasyonunu (sort ascending=False) yakalar — dogrulandi. BILINEN
    # SINIR: "sort'u SIL" mutasyonu bu boyutta MASKELENIR, cunku numpy
    # argpartition kucuk dizide fiilen sirali birakiyor (ic davranis,
    # garanti degil) — ilk iki deneme bunu olctu; iddia yine de yonu ve
    # sirayi kilitler, dosya sirasi maskeleyemez (uzak satir ilkte).
    _fixture_csv(tmp_path, monkeypatch, [
        "D1,2021-05-01,U,V,0,0,0,0,2.80,3.30,2.60",   # UZAK profil
        "E0,2021-01-01,A,B,2,0,1,0,1.50,4.50,6.00",   # 1, IY 1-0
        "D1,2021-06-01,M,N,1,0,1,0,1.95,3.80,4.20",   # ORTA mesafe
        "E0,2021-02-01,C,D,1,1,0,1,1.52,4.40,5.90",   # X, IY 0-1
        "E0,2021-03-01,E,F,0,1,0,1,1.48,4.60,6.10",   # 2 (surpriz), IY 0-1 -> 2/2
        "E0,2021-04-01,G,H,3,1,,,1.55,4.30,5.80",     # 1, IY yok
    ])
    b = benzer_oran.benzer_maclar(0.62, 0.21)
    assert b is not None and b["n"] == 6 and b["n_iy"] == 5
    # ozet frekanslar sayimla birebir: MS 1={A,M,G}, X={U,C}, 2={E}
    assert b["ozet"]["ms1"] == pytest.approx(3 / 6, abs=1e-3)
    assert b["ozet"]["msx"] == pytest.approx(2 / 6, abs=1e-3)
    assert b["ozet"]["ms2"] == pytest.approx(1 / 6, abs=1e-3)
    # toplam goller 0,2,1,2,1,4 -> >=3 yalniz 3-1 maci
    assert b["ozet"]["o25"] == pytest.approx(1 / 6, abs=1e-3)
    # surpriz yalniz E-F (favori ev, dep kazandi); U-V'de fav dep ve mac X
    assert b["ozet"]["surpriz"] == pytest.approx(1 / 6, abs=1e-3)
    # IY'li 5 macta 2/1 ve 1/2 hic yok (E-F IY 0-1 MS 2 -> 2/2'dir)
    assert b["ozet"]["i21"] == 0.0 and b["ozet"]["i12"] == 0.0
    # SIRALAMA: orneklerin (oranlarindan yeniden kurulan) mesafeleri
    # monoton artan olmali — sort_values silinirse kirilir
    def mesafe(o):
        inv = [1.0 / x for x in o["oranlar"]]
        t = sum(inv)
        return abs(inv[0] / t - 0.62) + abs(inv[1] / t - 0.21)
    ms = [mesafe(o) for o in b["ornekler"]]
    assert ms == sorted(ms) and b["ornekler"][-1]["ev"] == "U"
    assert b["ornekler"][0]["oranlar"][0] == pytest.approx(1.50, abs=0.06)
    # IY'siz ornek None tasir (uydurma IY yok)
    gh = next(o for o in b["ornekler"] if o["ev"] == "G")
    assert gh["iy"] is None


def test_o25_sayimi_gol_toplamiyla(tmp_path, monkeypatch):
    # ayri, acik sayim: toplam gol >= 3 olan maclar
    _fixture_csv(tmp_path, monkeypatch, [
        "E0,2021-01-01,A,B,2,1,1,0,1.50,4.50,6.00",   # 3 gol -> ust
        "E0,2021-02-01,C,D,1,0,0,0,1.52,4.40,5.90",   # 1 gol -> alt
    ])
    b = benzer_oran.benzer_maclar(0.62, 0.21)
    assert b["ozet"]["o25"] == pytest.approx(0.5)
    assert b["ozet"]["ort_gol"] == pytest.approx(2.0)


def test_iyms_skorlar_mesafe_sayimla_birebir(tmp_path, monkeypatch):
    """2026-08-30 genişlemesi: İY/MS 9-hücre, en sık skorlar + 'diğer'
    payı ve yakınlık özeti — hepsi elle sayımla birebir. Sınıf adları
    oran_egri.SINIFLAR tek kaynağından (radar/karne dili)."""
    _fixture_csv(tmp_path, monkeypatch, [
        "E0,2021-01-01,A,B,2,0,1,0,1.50,4.50,6.00",   # İY 1/1, skor 2-0
        "E0,2021-01-02,C,D,1,1,0,1,1.50,4.50,6.00",   # İY 2/X, 1-1
        "E0,2021-01-03,E,F,0,1,0,1,1.50,4.50,6.00",   # İY 2/2, 0-1
        "E0,2021-01-04,G,H,3,1,1,1,1.50,4.50,6.00",   # İY X/1, 3-1
        "E0,2021-01-05,I,J,2,2,,,1.50,4.50,6.00",     # İY yok, 2-2
        "E0,2021-01-06,K,L,1,0,,,1.50,4.50,6.00",     # İY yok, 1-0
        "D1,2021-01-07,M,N,0,0,,,2.80,3.30,2.60",     # UZAK profil, 0-0
    ])
    b = benzer_oran.benzer_maclar(0.62, 0.21)
    assert b["n"] == 7 and b["n_iy"] == 4
    # 9 hücre eksiksiz ve paylar İY'si bilinen 4 maçtan
    assert set(b["iyms"]) == {"1/1", "1/X", "1/2", "X/1", "X/X", "X/2",
                              "2/1", "2/X", "2/2"}
    assert b["iyms"]["1/1"] == pytest.approx(0.25)
    assert b["iyms"]["X/1"] == pytest.approx(0.25)
    assert b["iyms"]["2/X"] == pytest.approx(0.25)
    assert b["iyms"]["2/2"] == pytest.approx(0.25)
    assert b["iyms"]["2/1"] == 0.0
    # i21/i12 ayrı hesap DEĞİL, iyms hücresinin kendisi
    assert b["ozet"]["i21"] == b["iyms"]["2/1"]
    assert b["ozet"]["i12"] == b["iyms"]["1/2"]
    # 7 farklı skor: ilk SKOR_N listede, kalan 1 maç 'diğer' payında
    assert len(b["skorlar"]) == benzer_oran.SKOR_N
    assert b["skor_diger"] == pytest.approx(1 / 7, abs=1e-3)
    assert sum(s["n"] for s in b["skorlar"]) == 6
    for s in b["skorlar"]:
        assert s["pay"] == pytest.approx(s["n"] / 7, abs=1e-3)
    # yakınlık: uzak D1 satırı maks'ı büyütür, medyan yakınlarda kalır
    assert b["mesafe"]["maks"] > b["mesafe"]["medyan"] >= 0
    assert b["mesafe"]["maks"] > 0.2


def test_iy_yokken_iyms_none_ve_skorlar_durur(tmp_path, monkeypatch):
    _fixture_csv(tmp_path, monkeypatch, [
        "E0,2021-01-01,A,B,2,0,,,1.50,4.50,6.00",
        "E0,2021-01-02,C,D,1,1,,,1.52,4.40,5.90",
    ])
    b = benzer_oran.benzer_maclar(0.62, 0.21)
    assert b["n_iy"] == 0 and b["iyms"] is None
    assert b["ozet"]["i21"] is None
    assert len(b["skorlar"]) == 2 and b["skor_diger"] == 0.0


def test_lig_suzgeci_ornek_n_ve_lig_adi(tmp_path, monkeypatch):
    """ligler süzgeci havuzu daraltır (boşaltırsa None), ornek_n örnek
    listesini sınırlar, lig_ad bilinen kodda ad / bilinmeyen kodda ham
    kod taşır (uydurma ad yok — fmt.league_short sözleşmesi)."""
    _fixture_csv(tmp_path, monkeypatch, [
        "E0,2021-01-01,A,B,2,0,1,0,1.50,4.50,6.00",
        "E0,2021-01-02,C,D,1,1,0,1,1.52,4.40,5.90",
        "ARG,2021-01-03,E,F,0,1,0,1,1.48,4.60,6.10",
    ])
    hepsi = benzer_oran.benzer_maclar(0.62, 0.21)
    assert hepsi["n"] == 3
    ligli = {o["lig"]: o["lig_ad"] for o in hepsi["ornekler"]}
    assert ligli["E0"] == "Premier Lig" and ligli["ARG"] == "ARG"

    b = benzer_oran.benzer_maclar(0.62, 0.21, ligler=["E0"])
    assert b["n"] == 2 and {o["lig"] for o in b["ornekler"]} == {"E0"}
    assert benzer_oran.benzer_maclar(0.62, 0.21, ligler=["T1"]) is None

    tek = benzer_oran.benzer_maclar(0.62, 0.21, ornek_n=1)
    assert tek["n"] == 3 and len(tek["ornekler"]) == 1


def test_arsiv_yoksa_none_ve_sayfa_dusmez(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "yok.db")
    benzer_oran._MEMO.update({"yol": None, "veri": None})
    assert benzer_oran.benzer_maclar(0.5, 0.25) is None


def test_api_benzer_blok_oransiz_macta_none(conn, tmp_path, monkeypatch):
    # macin 1X2 orani yoksa profil kurulamaz -> None (fail-closed;
    # _benzer_blok arsive hic gitmez)
    from odds_sim import panel_api
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "yok.db")
    benzer_oran._MEMO.update({"yol": None, "veri": None})
    mid = db.upsert_match(conn, league="E0", match_date="2099-01-01",
                          home_team="A", away_team="B", status="scheduled",
                          source="t")
    conn.commit()
    assert panel_api._benzer_blok(conn, mid) is None


def test_api_benzer_ara_ucu_devig_ve_validasyon(tmp_path, monkeypatch):
    """Elle oran araması ucu (2026-08-30): devig profili doğru, benzer
    bloğu dolu; uç/bozuk değer 422 (`?blend=nan` dersi — çıplak float
    sessizce boş dönerdi, Query(ge/le) 422 yapar)."""
    from fastapi.testclient import TestClient

    from odds_sim import panel_api
    _fixture_csv(tmp_path, monkeypatch, [
        "E0,2021-01-01,A,B,2,0,1,0,1.50,4.50,6.00",
        "E0,2021-02-01,C,D,1,1,0,1,1.52,4.40,5.90",
    ])
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    dbp = tmp_path / "api.db"
    c = db.connect(dbp)
    db.init_db(c)
    c.close()
    client = TestClient(panel_api.create_app(db_path=dbp))

    r = client.get("/api/benzer?h=1.50&x=4.50&a=6.00")
    assert r.status_code == 200
    d = r.json()
    inv = [1 / 1.50, 1 / 4.50, 1 / 6.00]
    t = sum(inv)
    assert d["profil"]["p1"] == pytest.approx(inv[0] / t, abs=1e-3)
    assert d["profil"]["p2"] == pytest.approx(inv[2] / t, abs=1e-3)
    assert d["benzer"] is not None and d["benzer"]["n"] == 2
    assert len(d["benzer"]["ornekler"]) == 2

    assert client.get("/api/benzer?h=0.5&x=3&a=3").status_code == 422
    assert client.get("/api/benzer?h=nan&x=3&a=3").status_code == 422
    assert client.get("/api/benzer?h=2.0&x=3.0").status_code == 422  # a eksik


def test_api_benzer_blok_oranli_macta_dolu(conn, tmp_path, monkeypatch):
    from odds_sim import panel_api
    _fixture_csv(tmp_path, monkeypatch, [
        "E0,2021-01-01,A,B,2,0,1,0,1.50,4.50,6.00",
        "E0,2021-02-01,C,D,1,1,0,1,1.52,4.40,5.90",
    ])
    mid = db.upsert_match(conn, league="E0", match_date="2099-01-01",
                          home_team="X", away_team="Y", status="scheduled",
                          source="t")
    for out, f in (("H", 1.50), ("D", 4.50), ("A", 6.00)):
        db.insert_odds(conn, mid, "b1", "1x2", out, f, "2026-08-30T08:00:00Z")
    conn.commit()
    b = panel_api._benzer_blok(conn, mid)
    assert b is not None and b["n"] == 2 and len(b["ornekler"]) == 2
    # "Oran arama'da aç" köprüsü: profili üreten HAM üçlü blokta taşınır
    # (bürolar-ortası ortalama — burada tek büro, fiyatın kendisi)
    assert b["giris_oran"] == [1.50, 4.50, 6.00]


def _b365_mac(conn, tarih, ev, dep, hg, ag, h, x, a, iy=(0, 0)):
    mid = db.upsert_match(conn, league="E0", match_date=tarih, home_team=ev,
                          away_team=dep, fthg=hg, ftag=ag,
                          ftr="H" if hg > ag else ("A" if ag > hg else "D"),
                          status="finished", source="t")
    conn.execute("UPDATE matches SET hthg=?, htag=? WHERE id=?",
                 (iy[0], iy[1], mid))
    for out, f in (("H", h), ("D", x), ("A", a)):
        db.insert_odds(conn, mid, "bet365", "1x2", out, f, "closing")
    return mid


def test_bet365_maclar_ham_oran_ve_birebir(conn):
    """Bet365 birebir modu (2026-08-30 gece): HAM oran mesafesi (devig
    YOK), birebir sayaci +-0.01, ozet sayimla birebir."""
    _b365_mac(conn, "2024-01-01", "A", "B", 2, 0, 2.10, 3.40, 3.60)  # birebir
    _b365_mac(conn, "2024-02-01", "C", "D", 0, 1, 2.11, 3.41, 3.61)  # birebir
    _b365_mac(conn, "2024-03-01", "E", "F", 1, 1, 2.30, 3.30, 3.10)  # yakin
    _b365_mac(conn, "2024-04-01", "G", "H", 3, 0, 1.20, 6.00, 12.0)  # uzak
    conn.commit()
    b = benzer_oran.bet365_maclar(conn, 2.10, 3.40, 3.60)
    assert b is not None and b["n"] == 4
    assert b["birebir"] == 2
    # ornekler ham-oran mesafesiyle sirali: uzak (1.20'lik) en sonda
    assert b["ornekler"][-1]["ev"] == "G"
    assert b["ornekler"][0]["oranlar"] == [2.10, 3.40, 3.60]
    # ozet: MS 1={A,G}, X={E}, 2={C}; surpriz yalniz C (fav ev, dep kazandi)
    assert b["ozet"]["ms1"] == pytest.approx(0.5)
    assert b["ozet"]["surpriz"] == pytest.approx(0.25)


def test_bet365_ornek_birebir_bayragi_ve_lig_suzgeci(conn):
    """Örnek satırındaki `birebir` bayrağı sayaçla AYNI tanımdan türer
    (SPA rozeti ayrı bir eşikle sessizce ayrışamaz); lig süzgeci
    defter havuzunda da çalışır."""
    _b365_mac(conn, "2024-01-01", "A", "B", 2, 0, 2.10, 3.40, 3.60)
    _b365_mac(conn, "2024-02-01", "C", "D", 0, 1, 2.30, 3.30, 3.10)
    mid = _b365_mac(conn, "2024-03-01", "E", "F", 1, 1, 2.10, 3.40, 3.60)
    conn.execute("UPDATE matches SET league='T1' WHERE id=?", (mid,))
    conn.commit()
    b = benzer_oran.bet365_maclar(conn, 2.10, 3.40, 3.60)
    assert b["birebir"] == 2
    bayrak = {o["ev"]: o["birebir"] for o in b["ornekler"]}
    assert bayrak == {"A": True, "E": True, "C": False}
    assert {o["lig_ad"] for o in b["ornekler"]} == {"Premier Lig",
                                                    "Süper Lig"}
    t1 = benzer_oran.bet365_maclar(conn, 2.10, 3.40, 3.60, ligler=["T1"])
    assert t1["n"] == 1 and t1["birebir"] == 1
    assert benzer_oran.bet365_maclar(conn, 2.1, 3.4, 3.6,
                                     ligler=["SP1"]) is None


def test_bet365_maclar_bos_havuzda_none(conn):
    assert benzer_oran.bet365_maclar(conn, 2.0, 3.0, 4.0) is None


def test_api_benzer_ara_kaynak_b365(tmp_path, monkeypatch):
    """kaynak=b365 ucu defterden arar (arsiv CSV'si olmasa bile calisir);
    gecersiz kaynak 422."""
    from fastapi.testclient import TestClient

    from odds_sim import panel_api
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "yok.db")
    benzer_oran._MEMO.update({"yol": None, "veri": None})
    dbp = tmp_path / "api.db"
    c = db.connect(dbp)
    db.init_db(c)
    _b365_mac(c, "2024-01-01", "A", "B", 2, 0, 2.10, 3.40, 3.60)
    c.commit()
    c.close()
    client = TestClient(panel_api.create_app(db_path=dbp))
    r = client.get("/api/benzer?h=2.10&x=3.40&a=3.60&kaynak=b365")
    assert r.status_code == 200
    d = r.json()
    assert d["benzer"] is not None and d["benzer"]["birebir"] == 1
    assert client.get(
        "/api/benzer?h=2&x=3&a=4&kaynak=hepsi").status_code == 422


def test_api_benzer_limit_ve_ligset(tmp_path, monkeypatch):
    """`limit` yalnız örnek listesini kırpar (özet aynı komşulardan),
    `ligset` kaba gruptur (aktif = value.ACTIVE_LEAGUES, t1 = Türkiye);
    uç değerler 422."""
    from fastapi.testclient import TestClient

    from odds_sim import panel_api
    _fixture_csv(tmp_path, monkeypatch, [
        "E0,2021-01-01,A,B,2,0,1,0,1.50,4.50,6.00",
        "T1,2021-01-02,C,D,1,1,0,1,1.52,4.40,5.90",
        "ARG,2021-01-03,E,F,0,1,0,1,1.48,4.60,6.10",
    ])
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    dbp = tmp_path / "api.db"
    c = db.connect(dbp)
    db.init_db(c)
    c.close()
    client = TestClient(panel_api.create_app(db_path=dbp))

    r = client.get("/api/benzer?h=1.50&x=4.50&a=6.00&limit=1").json()
    assert r["benzer"]["n"] == 3 and len(r["benzer"]["ornekler"]) == 1

    r = client.get("/api/benzer?h=1.50&x=4.50&a=6.00&ligset=t1").json()
    assert r["benzer"]["n"] == 1
    assert {o["lig"] for o in r["benzer"]["ornekler"]} == {"T1"}

    # aktif grup ARG'yi eler (value.ACTIVE_LEAGUES üyesi değil)
    r = client.get("/api/benzer?h=1.50&x=4.50&a=6.00&ligset=aktif").json()
    assert {o["lig"] for o in r["benzer"]["ornekler"]} == {"E0", "T1"}

    # iyms bloğu uçtan da gelir (serileştirici düşürmez)
    r = client.get("/api/benzer?h=1.50&x=4.50&a=6.00").json()
    assert r["benzer"]["iyms"]["1/1"] == pytest.approx(1 / 3, abs=1e-3)
    assert r["benzer"]["mesafe"]["maks"] >= 0

    assert client.get(
        "/api/benzer?h=2&x=3&a=4&limit=0").status_code == 422
    assert client.get(
        "/api/benzer?h=2&x=3&a=4&limit=25").status_code == 422
    assert client.get(
        "/api/benzer?h=2&x=3&a=4&ligset=hepsi").status_code == 422



# --- Canlı defter uzantısı (2026-09-04, Hakan: "verilerimiz sürekli
# güncellensin"): arşiv kesitinden SONRAKİ bitmiş FD maçları havuza girer.

_ARSIV_3 = [
    "E0,2021-01-01,A,B,2,0,1,0,1.50,4.50,6.00",
    "E0,2023-02-01,C,D,1,1,0,1,1.52,4.40,5.90",
    "E0,2025-06-01,E,F,0,1,0,1,1.48,4.60,6.10",   # kesit gunu (arsivin sonu)
]


def _ek_sifirla():
    benzer_oran._EK_MEMO.update({"anahtar": None, "veri": None, "birlesik": None})


def _db_mac(conn, tarih, ev, dep, fthg, ftag, hthg, htag, oranlar,
            buro="avg", fetched="closing", bitmis=True, lig="E0"):
    ftr = None
    if bitmis:
        ftr = "H" if fthg > ftag else ("A" if ftag > fthg else "D")
    cur = conn.execute(
        "INSERT INTO matches (league, match_date, home_team, away_team, fthg, "
        "ftag, ftr, hthg, htag, status, source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (lig, tarih, ev, dep, fthg if bitmis else None, ftag if bitmis else None,
         ftr, hthg, htag, "settled" if bitmis else "scheduled",
         "football-data.co.uk"))
    mid = cur.lastrowid
    for out, p in zip(("H", "D", "A"), oranlar):
        conn.execute("INSERT INTO odds (match_id, bookmaker, market, outcome, "
                     "price, fetched_at) VALUES (?,?,?,?,?,?)",
                     (mid, buro, "1x2", out, p, fetched))
    conn.commit()
    return mid


def test_canli_defter_uzantisi_kesitten_sonrakileri_ekler(tmp_path, monkeypatch, conn):
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _db_mac(conn, "2026-08-30T18:00:00Z", "Yeni", "Mac", 2, 0, 1, 0,
            (1.50, 4.50, 6.00))
    b = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert b is not None
    assert b["n"] == 4 and b["ek_n"] == 1 and b["ek_son"] == "2026-08-30"
    evler = [o["ev"] for o in b["ornekler"]]
    assert "Yeni" in evler
    yeni = next(o for o in b["ornekler"] if o["ev"] == "Yeni")
    assert yeni["tarih"] == "2026-08-30" and yeni["iy"] == "1-0" and yeni["skor"] == "2-0"
    assert yeni["lig"] == "E0" and yeni["oranlar"] == [1.5, 4.5, 6.0]
    assert b["pencere"].endswith("2026")
    # IY'si bilinen sayaci uzantiyi da sayar
    assert b["n_iy"] == 4


def test_uzanti_kesit_gunu_ve_oncesini_eklemez(tmp_path, monkeypatch, conn):
    # cift sayim yapisal olarak imkansiz: kesit ARSIVDEN olculur, kesit gunu
    # ve oncesi (arsivde zaten var sayilir) DB'den alinmaz
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _db_mac(conn, "2025-06-01", "Kesit", "Gunu", 1, 0, 0, 0, (1.50, 4.50, 6.00))
    _db_mac(conn, "2024-01-01", "Eski", "Mac", 1, 0, 0, 0, (1.50, 4.50, 6.00))
    b = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert b is not None and b["ek_n"] == 0 and b["ek_son"] is None
    assert b["n"] == 3


def test_uzanti_bitmemis_ve_avg_disi_satirlari_almaz(tmp_path, monkeypatch, conn):
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _db_mac(conn, "2026-08-30", "Bitmemis", "Mac", 0, 0, None, None,
            (1.50, 4.50, 6.00), bitmis=False)
    _db_mac(conn, "2026-08-31", "Yalniz", "Bet365", 1, 0, 0, 0,
            (1.50, 4.50, 6.00), buro="bet365")
    _db_mac(conn, "2026-09-01", "Canli", "Cekim", 1, 0, 0, 0,
            (1.50, 4.50, 6.00), fetched="2026-09-01T06:00:00Z")
    b = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert b is not None and b["ek_n"] == 0 and b["n"] == 3


def test_uzanti_conn_verilmeyince_havuz_yalniz_arsiv(tmp_path, monkeypatch, conn):
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _db_mac(conn, "2026-08-30", "Yeni", "Mac", 2, 0, 1, 0, (1.50, 4.50, 6.00))
    b = benzer_oran.benzer_maclar(0.62, 0.21)
    assert b is not None and b["n"] == 3 and b["ek_n"] == 0 and b["ek_son"] is None


def test_uzanti_memosu_db_revizyonuyla_tazelenir(tmp_path, monkeypatch, conn):
    # FD tazelemesi yeni satir yazinca (rev_matches/rev_odds artar) memo
    # eskimeli; aksi halde panel gunlerce ayni havuzu gosterirdi
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _db_mac(conn, "2026-08-30", "Ilk", "Mac", 2, 0, 1, 0, (1.50, 4.50, 6.00))
    b1 = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    _db_mac(conn, "2026-09-02", "Ikinci", "Mac", 0, 2, 0, 1, (1.50, 4.50, 6.00))
    b2 = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert b1["ek_n"] == 1 and b2["ek_n"] == 2 and b2["ek_son"] == "2026-09-02"


def test_uzanti_lig_suzgecine_uyar(tmp_path, monkeypatch, conn):
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _db_mac(conn, "2026-08-30", "Turk", "Mac", 2, 0, 1, 0, (1.50, 4.50, 6.00),
            lig="T1")
    b = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn, ligler=["T1"])
    assert b is not None and b["n"] == 1 and b["ornekler"][0]["ev"] == "Turk"



def test_canli_defterden_en_yakinlar_ayri_listede(tmp_path, monkeypatch, conn):
    # 11 arsiv satiri hedefe uzanti satirindan DAHA yakin: ana listede (8)
    # uzanti gorunmez — 230K arsivde uzanti ~%2'dir ve nadiren en-yakin-200'e
    # girer; "dun oynanan yakin oranli mac" sorusu ornekler_yeni'yle
    # yanitlanir (ayni mesafe, yalniz uzanti, en fazla YENI_N).
    arsiv = [f"E0,2021-01-{i:02d},A{i},B{i},1,0,1,0,1.50,4.50,6.00"
             for i in range(1, 11)]
    arsiv.append("E0,2025-06-01,E,F,0,1,0,1,1.48,4.60,6.10")
    _fixture_csv(tmp_path, monkeypatch, arsiv)
    _ek_sifirla()
    _db_mac(conn, "2026-09-03", "Dun", "Oynandi", 2, 1, 1, 1, (1.60, 4.20, 5.50))
    b = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert b is not None and b["ek_n"] == 1 and b["n"] == 12
    assert all(o["ev"] != "Dun" for o in b["ornekler"])
    assert [o["ev"] for o in b["ornekler_yeni"]] == ["Dun"]
    assert b["ornekler_yeni"][0]["tarih"] == "2026-09-03"
    assert b["ornekler_yeni"][0]["oranlar"] == [1.6, 4.2, 5.5]
    # conn verilmezse liste bos (alan her zaman var: SPA sekli sabit)
    assert benzer_oran.benzer_maclar(0.62, 0.21)["ornekler_yeni"] == []



def test_b365_modunda_yakin_tarihli_en_yakinlar_ayri_listede(tmp_path, monkeypatch, conn):
    # Hakan 2026-09-04: "Bet365 modunda da en yakinlari ayri goster". Havuz
    # kendi defterimiz; "yeni" esigi genel modla AYNI arsiv kesiti (2025-06-01).
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    for i in range(1, 11):
        _db_mac(conn, f"2024-01-{i:02d}", f"Eski{i}", "Mac", 1, 0, 1, 0,
                (1.50, 4.50, 6.00), buro="bet365")
    _db_mac(conn, "2026-09-03T18:30:00Z", "Dun", "Oynandi", 2, 1, 1, 1,
            (1.60, 4.20, 5.50), buro="bet365")
    b = benzer_oran.bet365_maclar(conn, 1.50, 4.50, 6.00)
    assert b is not None and b["n"] == 11
    assert b["ek_n"] == 1 and b["ek_son"] == "2026-09-03"
    assert all(o["ev"] != "Dun" for o in b["ornekler"])       # ana liste: 8 eski
    assert [o["ev"] for o in b["ornekler_yeni"]] == ["Dun"]
    assert b["ornekler_yeni"][0]["birebir"] is False
    assert b["ornekler_yeni"][0]["oranlar"] == [1.6, 4.2, 5.5]
    # arsiv yoksa kesit tanimsiz: ozellik susar, sayfa dusmez
    benzer_oran._MEMO.update({"yol": None, "veri": None})
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "yok" / "x.db")
    b2 = benzer_oran.bet365_maclar(conn, 1.50, 4.50, 6.00)
    assert b2["ornekler_yeni"] == [] and b2["ek_n"] == 0 and b2["ek_son"] is None



# --- İkiz uzantısı (2026-09-04, Hakan: "1'i uygula, ikizi ekle"): FD ikizi
# henüz olmayan bitmiş odds-api fikstürleri havuza girer; FD gelince düşer.

def _api_mac(conn, tarih, ev, dep, fthg, ftag, fiyatlar, lig="E0",
             status="settled", burolar=("pinnacle", "betfair_ex_eu")):
    ftr = "H" if fthg > ftag else ("A" if ftag > fthg else "D")
    cur = conn.execute(
        "INSERT INTO matches (league, match_date, home_team, away_team, fthg, "
        "ftag, ftr, hthg, htag, status, source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (lig, tarih, ev, dep, fthg, ftag, ftr, 1, 0, status, "the-odds-api"))
    mid = cur.lastrowid
    for k, buro in enumerate(burolar):
        for out, p in zip(("H", "D", "A"), fiyatlar):
            # ikinci buro biraz farkli fiyatlar: ortalama ölçülebilsin
            conn.execute("INSERT INTO odds (match_id, bookmaker, market, outcome, "
                         "price, fetched_at) VALUES (?,?,?,?,?,?)",
                         (mid, buro, "1x2", out, p + 0.10 * k,
                          "2026-09-03T16:00:00Z"))
    conn.commit()
    return mid


def test_ikiz_uzantisi_fd_ikizi_olmayan_odds_api_macini_alir(tmp_path, monkeypatch, conn):
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _api_mac(conn, "2026-09-03T18:30:00Z", "Anderlecht", "Kortrijk", 1, 0,
             (1.50, 4.50, 6.00))
    b = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert b is not None and b["ek_n"] == 1 and b["ek_ikiz_n"] == 1
    assert b["ek_son"] == "2026-09-03"
    y = b["ornekler_yeni"][0]
    assert y["ev"] == "Anderlecht" and y["skor"] == "1-0"
    # fiyat: iki buronun ortalamasi (1.50/1.60 -> 1.55 ...), IY bilerek bos
    assert y["oranlar"] == [1.55, 4.55, 6.05] and y["iy"] is None
    assert b["n_iy"] == 3        # IY paydasi yalniz arsiv (3 satirin ucu)


def test_ikiz_uzantisi_fd_ikizi_gelince_odds_api_satiri_duser(tmp_path, monkeypatch, conn):
    # ayni gercek mac: FD satiri farkli yazimla (kopru cozer) -> odds-api
    # satiri ALINMAZ, havuzda tek satir (FD, IY'li) kalir
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _api_mac(conn, "2026-09-03T18:30:00Z", "Manchester City", "Manchester United",
             2, 1, (1.50, 4.50, 6.00))
    _db_mac(conn, "2026-09-03", "Man City", "Man United", 2, 1, 1, 0,
            (1.52, 4.40, 5.90))
    b = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert b["ek_n"] == 1 and b["ek_ikiz_n"] == 0
    y = b["ornekler_yeni"]
    assert len(y) == 1 and y[0]["ev"] == "Man City" and y[0]["iy"] == "1-0"


def test_ikiz_uzantisi_ayni_gun_baska_mac_ikiz_sayilmaz(tmp_path, monkeypatch, conn):
    # FD'de ayni gun BASKA bir mac var (aday var, tutmuyor = ESLESMEDI) ->
    # odds-api maci ALINIR; scheduled/ftr'siz olan alinmaz
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    # ad evreni: Liverpool/Everton FD havuzunda BASKA bir gunde var (kopru cozer)
    _db_mac(conn, "2026-08-20", "Liverpool", "Everton", 1, 1, 0, 0, (1.50, 4.50, 6.00))
    _db_mac(conn, "2026-09-03", "Arsenal", "Chelsea", 1, 1, 0, 0, (2.10, 3.40, 3.60))
    _api_mac(conn, "2026-09-03T18:30:00Z", "Liverpool", "Everton", 3, 0,
             (1.50, 4.50, 6.00))
    _api_mac(conn, "2026-09-05T18:30:00Z", "Bitmemis", "Mac", 0, 0,
             (1.50, 4.50, 6.00), status="scheduled")
    b = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert b["ek_n"] == 3 and b["ek_ikiz_n"] == 1
    evler = {o["ev"] for o in b["ornekler_yeni"]}
    assert "Liverpool" in evler and "Bitmemis" not in evler


# ---- oran turu: kapanis / ilk gorus + hareket (2026-09-06, Hakan "uygula") ----
# Kilitlenenler: kapanis havuzu FD `avgc` satirlarindan ve erken (`avg`)
# ciftinden hareket; ilk gorus / kendi kapanisimiz oran_yorungesi'nden (kapanis
# yalniz <=3 sa penceresinde ve FD ufkunun otesinde); hareket suzgeci esik +
# yon; erken havuzda cift yok; API dogrulamalari; Bet365 kapanisi b365c.


def _tur_sifirla():
    benzer_oran._TUR_MEMO.update({"anahtar": None, "kapanis": None, "ilk": None})


def _kapanisli_mac(conn, tarih, ev, dep, fthg, ftag, erken, kapanis, lig="E0",
                   iy=(0, 0)):
    mid = _db_mac(conn, tarih, ev, dep, fthg, ftag, iy[0], iy[1], erken,
                  buro="avg", lig=lig)
    for out, p in zip(("H", "D", "A"), kapanis):
        conn.execute("INSERT INTO odds (match_id, bookmaker, market, outcome, "
                     "price, fetched_at) VALUES (?,?,?,?,?,?)",
                     (mid, "avgc", "1x2", out, p, "closing"))
    conn.commit()
    return mid


def _yorunge_mac(conn, kickoff, ev, dep, fthg, ftag, fotolar, lig="E0"):
    """fotolar: [(snapshot_at, (h, x, a)), ...] — oran_yorungesi 1x2 konsensusu."""
    ftr = "H" if fthg > ftag else ("A" if ftag > fthg else "D")
    cur = conn.execute(
        "INSERT INTO matches (league, match_date, home_team, away_team, fthg, "
        "ftag, ftr, status, source) VALUES (?,?,?,?,?,?,?,?,?)",
        (lig, kickoff, ev, dep, fthg, ftag, ftr, "settled", "the-odds-api"))
    mid = cur.lastrowid
    for snap, (h, x, a) in fotolar:
        for out, p in zip(("H", "D", "A"), (h, x, a)):
            conn.execute(
                "INSERT INTO oran_yorungesi (match_id, market, outcome, snapshot_at, "
                "kaynak, n_buro, ort_fiyat, pin_fiyat) VALUES (?,?,?,?,?,?,?,?)",
                (mid, "1x2", out, snap, "yorunge", 5, p, None))
    conn.commit()
    return mid


def _p1(h, x, a):
    inv = (1 / h, 1 / x, 1 / a)
    return inv[0] / sum(inv)


def test_kapanis_havuzu_avgc_ve_hareket_erken_ciftinden(conn):
    _tur_sifirla()
    # A: ev kisalmis (para eve), B: ev acilmis (para deplasmana)
    _kapanisli_mac(conn, "2026-09-05", "A", "B", 2, 0, (2.00, 3.50, 3.80), (1.80, 3.60, 4.40))
    _kapanisli_mac(conn, "2026-09-05", "C", "D", 0, 1, (2.00, 3.50, 3.80), (2.30, 3.40, 3.20))
    ph = _p1(1.80, 3.60, 4.40)
    b = benzer_oran.benzer_maclar(ph, 1 / 3.60 / (1 / 1.8 + 1 / 3.6 + 1 / 4.4),
                                  conn=conn, tur="kapanis")
    assert b is not None and b["n"] == 2 and b["tur"] == "kapanis"
    ornek = {o["ev"]: o for o in b["ornekler"]}
    assert ornek["A"]["oranlar"] == [1.8, 3.6, 4.4]          # ANA fiyat = kapanis
    assert ornek["A"]["oranlar2"] == [2.0, 3.5, 3.8]         # cift = erken
    assert ornek["A"]["hareket"] == pytest.approx(_p1(1.8, 3.6, 4.4) - _p1(2.0, 3.5, 3.8), abs=1e-4)
    assert ornek["A"]["hareket"] > 0 > ornek["C"]["hareket"]
    assert b["hareket_n"] == 2 and b["hareket_ort"] == pytest.approx(
        (ornek["A"]["hareket"] + ornek["C"]["hareket"]) / 2, abs=1e-4)
    # kapanis satiri olmayan mac (yalniz avg) kapanis havuzuna GIRMEZ
    _db_mac(conn, "2026-09-05", "E", "F", 1, 1, 0, 0, (2.0, 3.5, 3.8), buro="avg")
    _tur_sifirla()
    b2 = benzer_oran.benzer_maclar(ph, 0.2, conn=conn, tur="kapanis")
    assert b2["n"] == 2


def test_hareket_suzgeci_yon_ve_esik(conn):
    _tur_sifirla()
    _kapanisli_mac(conn, "2026-09-05", "A", "B", 2, 0, (2.00, 3.50, 3.80), (1.80, 3.60, 4.40))
    _kapanisli_mac(conn, "2026-09-05", "C", "D", 0, 1, (2.00, 3.50, 3.80), (2.30, 3.40, 3.20))
    _kapanisli_mac(conn, "2026-09-05", "K", "L", 1, 1, (2.00, 3.50, 3.80), (2.01, 3.50, 3.79))  # < 1 puan
    ev = benzer_oran.benzer_maclar(0.45, 0.28, conn=conn, tur="kapanis", hareket="ev")
    dep = benzer_oran.benzer_maclar(0.45, 0.28, conn=conn, tur="kapanis", hareket="dep")
    assert [o["ev"] for o in ev["ornekler"]] == ["A"]
    assert [o["ev"] for o in dep["ornekler"]] == ["C"]
    hepsi = benzer_oran.benzer_maclar(0.45, 0.28, conn=conn, tur="kapanis")
    assert hepsi["n"] == 3


def test_ilk_gorus_ve_kendi_kapanisimiz_yorungeden(conn):
    _tur_sifirla()
    # kickoff 2026-09-05 18:00Z; ilk fotograf T-150 sa, son fotograf T-2 sa (pencerede)
    _yorunge_mac(conn, "2026-09-05T18:00:00Z", "Ev", "Dep", 1, 0,
                 [("2026-08-30T12:00:00Z", (2.40, 3.30, 3.00)),
                  ("2026-09-05T16:00:00Z", (2.00, 3.50, 3.60))])
    # ikinci mac: son fotograf T-5 sa -> kapanis havuzuna GIRMEZ, ilk goruse girer
    _yorunge_mac(conn, "2026-09-06T18:00:00Z", "Uzak", "Son", 0, 0,
                 [("2026-09-01T12:00:00Z", (1.90, 3.60, 4.00)),
                  ("2026-09-06T13:00:00Z", (1.95, 3.55, 3.90))])
    ilk = benzer_oran.benzer_maclar(_p1(2.4, 3.3, 3.0), 0.27, conn=conn, tur="ilk")
    assert ilk["n"] == 2 and ilk["tur"] == "ilk" and ilk["ek_n"] == 2
    o = next(x for x in ilk["ornekler"] if x["ev"] == "Ev")
    assert o["oranlar"] == [2.4, 3.3, 3.0] and o["oranlar2"] == [2.0, 3.5, 3.6]
    assert o["hareket"] == pytest.approx(_p1(2.0, 3.5, 3.6) - _p1(2.4, 3.3, 3.0), abs=1e-4)
    assert o["iy"] is None                       # odds-api satiri: IY BILEREK bos
    kap = benzer_oran.benzer_maclar(_p1(2.0, 3.5, 3.6), 0.27, conn=conn, tur="kapanis")
    assert [x["ev"] for x in kap["ornekler"]] == ["Ev"]      # 'Uzak' pencere disi
    assert kap["ornekler"][0]["oranlar"] == [2.0, 3.5, 3.6]
    assert kap["ornekler_yeni"] and kap["ornekler_yeni"][0]["ev"] == "Ev"   # kendi cekimimiz


def test_yorunge_kapanisi_FD_ufkunun_gerisinde_alinmaz(conn):
    _tur_sifirla()
    _kapanisli_mac(conn, "2026-09-10", "FD", "Mac", 1, 0, (2.0, 3.5, 3.8), (1.9, 3.6, 4.0))
    _yorunge_mac(conn, "2026-09-05T18:00:00Z", "Eski", "Yor", 1, 0,
                 [("2026-09-01T12:00:00Z", (2.0, 3.5, 3.8)), ("2026-09-05T17:00:00Z", (1.9, 3.6, 4.0))])
    _yorunge_mac(conn, "2026-09-12T18:00:00Z", "Yeni", "Yor", 1, 0,
                 [("2026-09-08T12:00:00Z", (2.0, 3.5, 3.8)), ("2026-09-12T17:00:00Z", (1.9, 3.6, 4.0))])
    kap = benzer_oran.benzer_maclar(_p1(1.9, 3.6, 4.0), 0.27, conn=conn, tur="kapanis")
    assert sorted(o["ev"] for o in kap["ornekler"]) == ["FD", "Yeni"]


def test_erken_havuzunda_hareket_yok_ve_tur_dogrulama(tmp_path, monkeypatch, conn):
    _fixture_csv(tmp_path, monkeypatch, _ARSIV_3)
    _ek_sifirla()
    _tur_sifirla()
    assert benzer_oran.benzer_maclar(0.62, 0.21, conn=conn, tur="erken", hareket="ev") is None
    assert benzer_oran.benzer_maclar(0.62, 0.21, conn=None, tur="kapanis") is None
    assert benzer_oran.benzer_maclar(0.62, 0.21, conn=conn, tur="kapanis") is None  # bos havuz
    with pytest.raises(ValueError):
        benzer_oran.benzer_maclar(0.62, 0.21, conn=conn, tur="acilis")
    erken = benzer_oran.benzer_maclar(0.62, 0.21, conn=conn)
    assert erken["tur"] == "erken" and erken["hareket_n"] == 0
    assert all("hareket" not in o for o in erken["ornekler"])


def test_tur_memosu_yorunge_yazilinca_tazelenir(conn):
    _tur_sifirla()
    assert benzer_oran.benzer_maclar(0.5, 0.27, conn=conn, tur="ilk") is None
    _yorunge_mac(conn, "2026-09-05T18:00:00Z", "Ev", "Dep", 1, 0,
                 [("2026-08-30T12:00:00Z", (2.0, 3.5, 3.6))])
    b = benzer_oran.benzer_maclar(_p1(2.0, 3.5, 3.6), 0.27, conn=conn, tur="ilk")
    assert b is not None and b["n"] == 1
    assert "hareket" not in b["ornekler"][0]      # tek fotograf: cift yok


def test_bet365_kapanis_havuzu_b365c(conn):
    mid = _b365_mac(conn, "2026-09-05", "A", "B", 2, 0, 1.80, 3.60, 4.40)
    for out, p in zip(("H", "D", "A"), (1.70, 3.70, 4.80)):
        conn.execute("INSERT INTO odds (match_id, bookmaker, market, outcome, price, "
                     "fetched_at) VALUES (?,?,?,?,?,?)",
                     (mid, "b365c", "1x2", out, p, "closing"))
    conn.commit()
    erken = benzer_oran.bet365_maclar(conn, 1.80, 3.60, 4.40)
    kapanis = benzer_oran.bet365_maclar(conn, 1.70, 3.70, 4.80, tur="kapanis")
    assert erken["ornekler"][0]["oranlar"] == [1.8, 3.6, 4.4]
    assert kapanis["ornekler"][0]["oranlar"] == [1.7, 3.7, 4.8] and kapanis["birebir"] == 1
    with pytest.raises(ValueError):
        benzer_oran.bet365_maclar(conn, 1.8, 3.6, 4.4, tur="ilk")
    # kapanis turunde cift = erken (bet365): hareket = p1(b365c) - p1(bet365)
    o = kapanis["ornekler"][0]
    assert o["oranlar2"] == [1.8, 3.6, 4.4] and o["hareket"] > 0
    assert kapanis["tur"] == "kapanis" and kapanis["hareket_n"] == 1
    assert "hareket" not in erken["ornekler"][0] and erken["hareket_n"] == 0
    with pytest.raises(ValueError):
        benzer_oran.bet365_maclar(conn, 1.8, 3.6, 4.4, hareket="ev")


def _b365_foto(conn, fid, mid, kickoff, snap, h, x, a):
    for out, p in zip(("H", "D", "A"), (h, x, a)):
        conn.execute(
            "INSERT INTO buro_yorungesi (fixture_id, league, kickoff, home_team, "
            "away_team, match_id, bookmaker, market, outcome, snapshot_at, price) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (fid, "E0", kickoff, "A", "B", mid, "bet365", "1x2", out, snap, p))
    conn.commit()


def test_bet365_acilis_havuzu_buro_yorungesinden_ve_hareket(conn):
    """'acilis' turu (2026-09-06): ana fiyat = buronun ILK fotografi
    (buro_yorungesi), cift = kendi <=3 sa kapanis fotografimiz; hareket =
    p1(kapanis) - p1(acilis). Cozulmemis fikstur havuzda yok."""
    mid = _b365_mac(conn, "2026-09-05", "A", "B", 2, 0, 1.80, 3.60, 4.40)
    _b365_foto(conn, 11, mid, "2026-09-05T14:00:00Z", "2026-08-28T09:00:00Z", 2.30, 3.30, 3.20)
    _b365_foto(conn, 11, mid, "2026-09-05T14:00:00Z", "2026-09-05T13:00:00Z", 2.00, 3.50, 3.70)
    _b365_foto(conn, 12, None, "2026-09-05T16:00:00Z", "2026-08-28T09:00:00Z", 2.30, 3.30, 3.20)
    b = benzer_oran.bet365_maclar(conn, 2.30, 3.30, 3.20, tur="acilis")
    assert b["tur"] == "acilis" and b["n"] == 1 and b["birebir"] == 1
    o = b["ornekler"][0]
    assert o["oranlar"] == [2.3, 3.3, 3.2] and o["oranlar2"] == [2.0, 3.5, 3.7]
    assert o["hareket"] == round(_p1(2.0, 3.5, 3.7) - _p1(2.3, 3.3, 3.2), 4) > 0
    assert b["hareket_n"] == 1 and b["hareket_ort"] == o["hareket"]
    assert benzer_oran.bet365_maclar(conn, 2.30, 3.30, 3.20, tur="acilis", hareket="ev")["n"] == 1
    assert benzer_oran.bet365_maclar(conn, 2.30, 3.30, 3.20, tur="acilis", hareket="dep") is None
    # erken havuz bu satirlari GORMEZ (FD bet365 satiri ayri sinif)
    assert benzer_oran.bet365_maclar(conn, 2.30, 3.30, 3.20)["birebir"] == 0


def test_api_benzer_tur_ve_hareket_dogrulamasi(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from odds_sim import panel_api
    _fixture_csv(tmp_path, monkeypatch, [
        "E0,2021-01-01,A,B,2,0,1,0,1.50,4.50,6.00",
    ])
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    dbp = tmp_path / "api.db"
    c = db.connect(dbp)
    db.init_db(c)
    _tur_sifirla()
    _kapanisli_mac(c, "2026-09-05", "K", "L", 2, 0, (1.55, 4.40, 5.90), (1.45, 4.60, 6.50))
    c.close()
    client = TestClient(panel_api.create_app(db_path=dbp))
    r = client.get("/api/benzer?h=1.45&x=4.60&a=6.50&tur=kapanis")
    assert r.status_code == 200
    d = r.json()["benzer"]
    assert d["tur"] == "kapanis" and d["n"] == 1 and d["ornekler"][0]["hareket"] > 0
    assert client.get("/api/benzer?h=1.45&x=4.60&a=6.50&tur=kapanis&hareket=ev").status_code == 200
    assert client.get("/api/benzer?h=1.45&x=4.60&a=6.50&hareket=ev").status_code == 422
    assert client.get("/api/benzer?h=1.45&x=4.60&a=6.50&kaynak=b365&tur=ilk").status_code == 422
    assert client.get("/api/benzer?h=1.45&x=4.60&a=6.50&tur=acilis").status_code == 422
    # acilis yalniz Bet365 havuzunda; bos havuz 200 + benzer None
    r2 = client.get("/api/benzer?h=1.45&x=4.60&a=6.50&kaynak=b365&tur=acilis&hareket=ev")
    assert r2.status_code == 200 and r2.json()["benzer"] is None
    # erken (varsayilan) havuz eskisi gibi
    assert client.get("/api/benzer?h=1.50&x=4.50&a=6.00").json()["benzer"]["tur"] == "erken"
