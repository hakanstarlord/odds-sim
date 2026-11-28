"""HTFT-State v1 testleri (arastirma modulu, bahis akisi disi)."""

import numpy as np
import pandas as pd
import pytest

from odds_sim import halves, htft_state
from odds_sim.model import DixonColes


@pytest.fixture()
def model():
    """Kucuk yapay ligle egitilmis Dixon-Coles."""
    rng = np.random.default_rng(3)
    takim = [f"T{i}" for i in range(8)]
    satir = []
    gun = pd.Timestamp("2025-08-01")
    for hafta in range(30):
        for i in range(0, 8, 2):
            satir.append({"home_team": takim[i], "away_team": takim[i + 1],
                          "fthg": rng.poisson(1.5), "ftag": rng.poisson(1.2),
                          "match_date": gun + pd.Timedelta(days=7 * hafta)})
        takim = takim[1:] + takim[:1]
    return DixonColes(xi=0.001).fit(pd.DataFrame(satir))


def test_a0_esdegerligi(model):
    """state=None ciktisi halves.predict_halves ile BIREBIR ayni olmali.

    predict_htft, 2Y'nin tam izgarasi yerine marjin dagilimini kullanir
    (hiz). Bu test o kisayolun matematiksel esdegerligini kilitler."""
    a = halves.predict_halves(model, "T0", "T1", rho=0.45)
    b = htft_state.predict_htft(model, "T0", "T1", rho=0.45, state=None)
    for k in halves.IYMS_OUTCOMES:
        assert b["iyms"][k] == pytest.approx(a["iyms"][k], abs=1e-9), k
    for k in ("H", "D", "A"):
        assert b["ht"][k] == pytest.approx(a["ht"][k], abs=1e-12)


def test_olasiliklar_toplami_bir(model):
    for spec in htft_state.SPECS.values():
        st = htft_state.SecondHalfState(spec)
        st.beta = np.full(len(spec), 0.05)
        p = htft_state.predict_htft(model, "T0", "T1", 0.45, st)
        assert sum(p["iyms"].values()) == pytest.approx(1.0, abs=1e-9)
        assert all(v >= 0 for v in p["iyms"].values())


def test_ht_skor_dagilimi(model):
    """IY skor sozlugu (IY/MS radari, 2026-08-28): 9 hucre + 'diger' TAM
    1'e tamamlanir — 'diger' grid KUYRUGUNU da icerir; sum9'a normalize
    etmek 3+ gollu yarilarin kutlesini sessizce yok ederdi (mutasyonla
    dogrulandi). IY dagilimi state'ten BAGIMSIZDIR (state yalniz 2Y'yi
    kosullar) — radar A0/C1 ayirt etmeden okuyabilir."""
    p = htft_state.predict_htft(model, "T0", "T1", rho=0.45, state=None)
    skor = p["ht_skor"]
    beklenen = {f"{i}-{j}" for i in (0, 1, 2) for j in (0, 1, 2)} | {"diger"}
    assert set(skor) == beklenen
    assert sum(skor.values()) == pytest.approx(1.0, abs=1e-12)
    assert skor["diger"] > 0
    # IY beraberligi 3x3 kosegeninin ust kumesidir (3-3, 4-4... da D'dir)
    assert p["ht"]["D"] >= skor["0-0"] + skor["1-1"] + skor["2-2"] - 1e-12
    st = htft_state.SecondHalfState(htft_state.SPECS["C1"])
    st.beta = np.full(1, 0.1)
    p2 = htft_state.predict_htft(model, "T0", "T1", rho=0.45, state=st)
    assert p2["ht_skor"] == skor

    # YUKSEK-lambda senaryosu + BAGIMSIZ yeniden hesap: 'diger' tam olarak
    # "3x3 disinda kalan HER SEY"dir (1 - g1[:3,:3]). Yanlis bolgeden
    # hesaplanirsa (orn. yalniz iki tarafin da 3+ oldugu kose) burada
    # gorunur bicimde sapar. NOT: grid kuyrugu (g1.sum() vs 1) bu grid
    # boyutunda < 1e-12 — o eksen sayisal olarak ANLAMSIZ, ilk mutasyon
    # denemesinde olculdu; kilitlenen eksen BOLGE dogrulugudur.
    class _SabitModel:
        mu = float(np.log(4.0))
        home_adv = 0.0

        def _rating(self, takim):
            return 0.0, 0.0, False

    buyuk = htft_state.predict_htft(_SabitModel(), "A", "B", rho=0.5,
                                    state=None)["ht_skor"]
    assert sum(buyuk.values()) == pytest.approx(1.0, abs=1e-9)
    g1 = halves._half_grid(2.0, 2.0)  # ayni yari-lambda'lar (4.0 * 0.5)
    assert buyuk["diger"] == pytest.approx(1.0 - float(g1[:3, :3].sum()),
                                           abs=1e-9)
    assert buyuk["diger"] > 0.3  # kutle gercekten 3x3'un disinda


def test_marjinal_tutarlilik(model):
    """IY marjinalleri: iyms sinif toplamlari ht dagilimiyla uyusmali."""
    st = htft_state.SecondHalfState(("lead",))
    st.beta = np.array([-0.05])
    p = htft_state.predict_htft(model, "T0", "T1", 0.45, st)
    for iy, anahtar in (("1", "H"), ("X", "D"), ("2", "A")):
        toplam = sum(p["iyms"][f"{iy}/{ms}"] for ms in "1X2")
        assert toplam == pytest.approx(p["ht"][anahtar], abs=1e-6)


def test_lead_katsayisi_yonu(model):
    """b_lead<0: onde olan takim 2Y'de daha az atar -> geri donus (2/1, 1/2)
    olasiligi A0'a gore ARTAR."""
    a0 = htft_state.predict_htft(model, "T0", "T1", 0.45, None)
    st = htft_state.SecondHalfState(("lead",))
    st.beta = np.array([-0.10])
    a1 = htft_state.predict_htft(model, "T0", "T1", 0.45, st)
    assert a1["iyms"]["2/1"] > a0["iyms"]["2/1"]
    assert a1["iyms"]["1/2"] > a0["iyms"]["1/2"]


def _egitim_cercevesi(n=400, seed=5):
    rng = np.random.default_rng(seed)
    hthg = rng.poisson(0.7, n)
    htag = rng.poisson(0.6, n)
    # gercek etki: onde olan takim 2Y'de daha az atar
    d = hthg - htag
    g2h = rng.poisson(np.exp(np.log(0.8) - 0.15 * d))
    g2a = rng.poisson(np.exp(np.log(0.7) + 0.15 * d))
    return pd.DataFrame({
        "match_date": pd.date_range("2025-08-01", periods=n, freq="D"),
        "hthg": hthg, "htag": htag,
        "fthg": hthg + g2h, "ftag": htag + g2a,
        "home_team": "A", "away_team": "B",
    })


def test_fit_gercek_etkiyi_bulur():
    df = _egitim_cercevesi()
    n = len(df)
    st = htft_state.SecondHalfState(("lead",)).fit_base(
        df, np.full(n, 0.8), np.full(n, 0.7))
    assert st.beta[0] < -0.05, f"negatif lead etkisi bekleniyordu: {st.beta}"
    assert st.n_fit == n


def test_plasebo_etkiyi_yok_eder():
    """Karistirilmis devre durumuyla fit edilen beta 0'a yakin olmali."""
    df = _egitim_cercevesi()
    n = len(df)
    pl = htft_state.shuffle_states(df)
    st = htft_state.SecondHalfState(("lead",)).fit_base(
        pl, np.full(n, 0.8), np.full(n, 0.7))
    assert abs(st.beta[0]) < 0.05, f"plasebo sinyal uretti: {st.beta}"


def test_plasebo_2y_gollerini_bozmaz():
    """Kovaryat sahte, SONUC gercek: g2h/g2a karistirmadan once hesaplanir,
    yoksa fthg-hthg negatife duser ve satirlar elenirdi."""
    df = _egitim_cercevesi()
    pl = htft_state.shuffle_states(df)
    assert (pl["g2h"] == df["fthg"] - df["hthg"]).all()
    assert (pl["g2a"] == df["ftag"] - df["htag"]).all()
    assert (pl["g2h"] >= 0).all()
    # devre skoru gercekten karisti mi (hepsi ayni kalmadi)
    assert not (pl["hthg"].to_numpy() == df["hthg"].to_numpy()).all()


def test_spec_listesi_dondurulmus():
    assert list(htft_state.SPECS) == ["C1", "C2", "C3"]
    assert htft_state.SPECS["C1"] == ("lead",)
    assert htft_state.SPECS["C3"] == ("lead", "open", "tot")


# ---- canli baglanti (predict.py -> predictions.model) ----------------------

def test_canli_spec_c1():
    """Dissal gecerlilik sinavi C1'i birakti; C2'ye gecis YENI sinav ister."""
    assert htft_state.LIVE_SPEC == "C1"


def test_etiket_ayri_ve_kararli():
    """ht_ft satirlari ayri etiket tasimali — uretici degisti (A0 -> C1),
    eski tahminlerle karismamali (model.label_for disiplini)."""
    taban = "dixon-coles-xi0.002+xgb-a0.5"
    et = htft_state.label_for(taban)
    assert et != taban
    assert et.startswith(taban)
    assert et.endswith("+htft-c1")
    assert htft_state.label_for(taban) == et      # deterministik


def test_veri_yoksa_none_doner(tmp_path):
    """Graceful degradation: yeterli IY verisi yoksa None -> cagiran taraf
    A0'a duser ve etiket de A0 kalir (xg_model'deki w=0 ile ayni ruh)."""
    import sqlite3

    from odds_sim import db as db_mod
    conn = sqlite3.connect(tmp_path / "bos.db")
    db_mod.init_db(conn)
    htft_state._LIVE_STATE.clear()
    try:
        assert htft_state.fit_live_state(conn) is None
    finally:
        htft_state._LIVE_STATE.clear()
