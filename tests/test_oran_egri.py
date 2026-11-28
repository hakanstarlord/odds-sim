"""Oran-koşullu İY/MS eğrisi (oran_egri) + ht_ft karışımı + radar kolonu.

Dış doğrulama sınavının (arastirma/oran_egri_dis_sinav.py, 2026-08-30)
üretime bağladığı üç parçayı kilitler: tablo bütünlüğü, predict'in
`+htft-c1e` karışımı (xG harmanının veri-soyu kalıbıyla) ve radarın
"benzer oran profili geçmişi" alanı.
"""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from odds_sim import db, oran_egri, panel, predict
from odds_sim.model import model_name

# ---------- modül birim testleri ----------


def test_tablo_butunlugu():
    # 24 hücre × 9 sınıf; her satır bir olasılık dağılımı olmalı — satır
    # bozulursa (mutasyon: bir hücre değeri değişir) karışım sessizce
    # kütle kaybederdi.
    assert len(oran_egri.TABLO) == 24
    for satir in oran_egri.TABLO:
        assert len(satir) == len(oran_egri.SINIFLAR) == 9
        assert all(0.0 < x < 1.0 for x in satir)
        assert sum(satir) == pytest.approx(1.0, abs=1e-3)
    assert len(oran_egri.PH_KENAR) == 7 and len(oran_egri.PD_KENAR) == 2


def test_hucre_sinirlari():
    assert oran_egri.hucre(0.05, 0.05) == 0           # iki eksen de en alt
    assert oran_egri.hucre(0.99, 0.99) == 23          # iki eksen de en üst
    # kenar değeri kendinden önceki dilimde kalır (searchsorted 'right' eşleniği)
    k = oran_egri.PH_KENAR[0]
    assert oran_egri.hucre(k, 0.05) == 0
    assert oran_egri.hucre(k + 1e-9, 0.05) == 3


def test_karistir_aritmetik_ve_toplam():
    model = dict(zip(oran_egri.SINIFLAR, [1 / 9.0] * 9))
    karisik, w, egri = oran_egri.karistir(model, 0.70, 0.20)
    assert w == oran_egri.KARISIM_W == 0.5
    assert egri == oran_egri.frekanslar(0.70, 0.20)
    for s in oran_egri.SINIFLAR:
        assert karisik[s] == pytest.approx(0.5 * model[s] + 0.5 * egri[s])
    assert sum(karisik.values()) == pytest.approx(1.0, abs=1e-3)


def test_karistir_oransiz_saf_model():
    model = dict(zip(oran_egri.SINIFLAR, [1 / 9.0] * 9))
    karisik, w, egri = oran_egri.karistir(model, None, None)
    assert karisik == model and w == 0.0 and egri is None


def test_piyasa_1x2_son_cekim_ve_fail_closed(conn):
    m1 = db.upsert_match(conn, league="E0", match_date="2026-09-01",
                         home_team="A", away_team="B", status="scheduled",
                         source="t")
    m2 = db.upsert_match(conn, league="E0", match_date="2026-09-01",
                         home_team="C", away_team="D", status="scheduled",
                         source="t")
    # m1: eski çekim + YENİ çekim (yeni seçilmeli) + closing (dışlanmalı)
    for out, fiyat in (("H", 3.0), ("D", 3.0), ("A", 3.0)):
        db.insert_odds(conn, m1, "b1", "1x2", out, fiyat, "2026-08-01T10:00:00Z")
    for out, fiyat in (("H", 2.0), ("D", 4.0), ("A", 4.0)):
        db.insert_odds(conn, m1, "b1", "1x2", out, fiyat, "2026-08-02T10:00:00Z")
        db.insert_odds(conn, m1, "b2", "1x2", out, fiyat, "2026-08-02T10:00:00Z")
    for out, fiyat in (("H", 1.5), ("D", 5.0), ("A", 6.0)):
        db.insert_odds(conn, m1, "b1", "1x2", out, fiyat, "closing")
    # m2: A sonucu eksik -> sözlükte YER ALMAMALI (fail-closed)
    db.insert_odds(conn, m2, "b1", "1x2", "H", 2.0, "2026-08-02T10:00:00Z")
    db.insert_odds(conn, m2, "b1", "1x2", "D", 3.0, "2026-08-02T10:00:00Z")
    conn.commit()

    out = oran_egri.piyasa_1x2(conn, [m1, m2])
    assert set(out) == {m1}
    ph, pd_ = out[m1]
    inv = {"H": 1 / 2.0, "D": 1 / 4.0, "A": 1 / 4.0}
    top = sum(inv.values())
    assert ph == pytest.approx(inv["H"] / top)
    assert pd_ == pytest.approx(inv["D"] / top)


# ---------- predict entegrasyonu ----------


def _lig_kur_iyli(conn, league, oran_yaz):
    rng = np.random.default_rng(7)
    teams = [f"{league}T{i:02d}" for i in range(12)]
    guc = dict(zip(teams, np.linspace(1.5, 0.7, len(teams))))
    for season, yil in (("2324", 2023), ("2425", 2024)):
        day = pd.Timestamp(f"{yil}-08-01")
        ciftler = [(h, a) for i, h in enumerate(teams) for a in teams[i + 1:]]
        for h, a in ciftler + [(a, h) for h, a in ciftler]:
            lh, la = 1.3 * guc[h] / guc[a], 0.9 * guc[a] / guc[h]
            hg, ag = int(rng.poisson(lh)), int(rng.poisson(la))
            h1, a1 = min(hg, int(rng.integers(0, 2))), min(ag, int(rng.integers(0, 2)))
            mid = db.upsert_match(
                conn, league=league, season=season,
                match_date=day.strftime("%Y-%m-%d"), home_team=h,
                away_team=a, fthg=hg, ftag=ag,
                ftr="H" if hg > ag else ("A" if ag > hg else "D"),
                status="finished", source="test")
            # halves.load_ht_data `htr IS NOT NULL` süzer — htr şart
            htr = "H" if h1 > a1 else ("A" if a1 > h1 else "D")
            conn.execute("UPDATE matches SET hthg=?, htag=?, htr=? WHERE id=?",
                         (h1, a1, htr, mid))
            day += pd.Timedelta(hours=10)
    gelecek = (pd.Timestamp.now(tz="UTC")
               + pd.Timedelta(days=2)).strftime("%Y-%m-%dT18:00:00Z")
    mid = db.upsert_match(conn, league=league, match_date=gelecek,
                          home_team=teams[0], away_team=teams[1],
                          status="scheduled", source="test")
    if oran_yaz:
        for out, fiyat in (("H", 1.60), ("D", 4.20), ("A", 5.50)):
            db.insert_odds(conn, mid, "b1", "1x2", out, fiyat,
                           "2026-08-29T10:00:00Z")
    conn.commit()
    return mid


def test_predict_ht_ft_egri_karisimi(conn):
    """Oranlı maçta ht_ft: etiket +htft-c1e, w_eff=0.5, veri soyu xG
    kalıbıyla (prob = 0.5*p_a + 0.5*p_b, p_b = eğri frekansı birebir)."""
    mid = _lig_kur_iyli(conn, "VV", oran_yaz=True)
    predict.predict_league(conn, "VV")
    satirlar = conn.execute(
        "SELECT outcome, prob, model, w_eff, p_a, p_b FROM predictions "
        "WHERE match_id=? AND market='ht_ft'", (mid,)).fetchall()
    assert len(satirlar) == 9
    etiketler = {r[2] for r in satirlar}
    assert etiketler == {model_name("VV") + "+htft-c1e"}
    ph, pd_ = oran_egri.piyasa_1x2(conn, [mid])[mid]
    egri = oran_egri.frekanslar(ph, pd_)
    for out, prob, _, w, pa, pb in satirlar:
        assert w == 0.5 and pa is not None
        assert pb == pytest.approx(egri[out], abs=1e-9)
        assert prob == pytest.approx(0.5 * pa + 0.5 * pb, abs=1e-9)


def test_predict_ht_ft_oransiz_saf_model(conn):
    """Oranı olmayan maçta karışım w=0 ile saf modele düşer (xG
    degradation kalıbı); etiket yine c1e — mekanizmanın kimliği sabit,
    uygulanma durumu satır-düzeyi soyda (w_eff/p_b)."""
    mid = _lig_kur_iyli(conn, "WW", oran_yaz=False)
    predict.predict_league(conn, "WW")
    satirlar = conn.execute(
        "SELECT prob, model, w_eff, p_a, p_b FROM predictions "
        "WHERE match_id=? AND market='ht_ft'", (mid,)).fetchall()
    assert len(satirlar) == 9
    for prob, et, w, pa, pb in satirlar:
        assert et == model_name("WW") + "+htft-c1e"
        assert w == 0.0 and pb is None
        assert prob == pytest.approx(pa, abs=1e-9)


# ---------- c1e etiketi ve OKUYUCULARI ----------
# Tarayici dogrulamasinin yakaladigi gercek hata: predict '+e' ekini satir
# ici kuruyordu ve iki mac-detay okuyucusu (v1 app.py + v2 panel_api)
# c1e'yi bilmiyordu — ilk c1e predict'inden sonra IY/MS karti 'tahmin yok'
# gosterecekti. Etiket artik TEK kaynaktan (htft_state.label_for_egri).


def test_label_for_egri_tek_kaynak():
    from odds_sim import htft_state
    assert htft_state.label_for_egri("X").endswith("+htft-c1e")
    assert htft_state.label_for_egri("X") == htft_state.label_for("X") + "e"


def test_htft_preds_c1e_oncelikli(conn):
    from odds_sim import htft_state, panel
    base = model_name("E0")
    mid = db.upsert_match(conn, league="E0", match_date="2099-01-01",
                          home_team="A", away_team="B", status="scheduled",
                          source="t")
    for o in oran_egri.SINIFLAR:
        db.upsert_prediction(conn, mid, "ht_ft", o, 0.5, htft_state.label_for(base),
                             "2026-08-29T06:00:00Z")
        db.upsert_prediction(conn, mid, "ht_ft", o, 0.1,
                             htft_state.label_for_egri(base),
                             "2026-08-30T06:00:00Z")
    conn.commit()
    etiketler = (htft_state.label_for_egri(base), htft_state.label_for(base),
                 base)
    okunan = panel.htft_preds(conn, mid, etiketler)
    assert okunan and all(v == pytest.approx(0.1) for v in okunan.values())


def test_mac_detay_okuyuculari_c1e_etiketini_bilir():
    # v1 + v2 okuyuculari yeni soyu TEK kaynaktan tanimali; cagri silinirse
    # kart sessizce 'tahmin yok' gosterir — bu test onu gorunur kilar.
    from pathlib import Path
    kok = Path(__file__).resolve().parent.parent
    # (v1 app.py 2026-09-02'de silindi; okuyucu artik yalniz v2)
    for dosya in ("odds_sim/panel_api.py",):
        icerik = (kok / dosya).read_text(encoding="utf-8")
        assert "label_for_egri" in icerik, f"{dosya} c1e etiketini okumuyor"


# ---------- radar kolonu ----------


def test_radar_gecmis_alani(conn):
    et_htft = model_name("E0") + "+htft-c1e"
    now = datetime.now(timezone.utc)

    def mac(ev, dep, saat=6):
        return db.upsert_match(
            conn, league="E0",
            match_date=(now + timedelta(hours=saat)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            home_team=ev, away_team=dep, status="scheduled", source="t")

    iyms9 = {s: round(1 / 9, 4) for s in oran_egri.SINIFLAR}
    m1 = mac("Oranli", "Mac")
    m2 = mac("Oransiz", "Mac")
    for m in (m1, m2):
        for o, p in iyms9.items():
            db.upsert_prediction(conn, m, "ht_ft", o, p, et_htft,
                                 "2026-08-15T06:00:00Z")
    for out, fiyat in (("H", 1.50), ("D", 4.50), ("A", 6.00)):
        db.insert_odds(conn, m1, "b1", "1x2", out, fiyat,
                       "2026-08-29T10:00:00Z")
    conn.commit()

    radar = {m["match_id"]: m for m in panel.htft_radar(conn)}
    assert set(radar) == {m1, m2}
    inv = {"H": 1 / 1.50, "D": 1 / 4.50, "A": 1 / 6.00}
    top = sum(inv.values())
    beklenen = oran_egri.frekanslar(inv["H"] / top, inv["D"] / top)
    assert radar[m1]["gecmis"] == pytest.approx(beklenen)
    assert radar[m2]["gecmis"] is None   # oran yok -> uydurma frekans yok
