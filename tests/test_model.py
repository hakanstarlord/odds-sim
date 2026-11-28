import numpy as np
import pandas as pd
import pytest

from odds_sim.model import DixonColes


@pytest.fixture(scope="module")
def fitted():
    """Bilinen parametrelerle sentetik veri uret, modeli egit."""
    rng = np.random.default_rng(7)
    teams = [f"Takim{i}" for i in range(10)]
    attack = rng.normal(0, 0.3, 10)
    home_adv = 0.30
    rows = []
    dates = pd.date_range("2024-08-01", periods=6, freq="180D")
    for rnd in range(6):  # 6 devre = takim cifti basina 6 mac
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if i == j:
                    continue
                lh = np.exp(0.1 + home_adv + attack[i] - attack[j] * 0.5)
                la = np.exp(0.1 + attack[j] - attack[i] * 0.5)
                rows.append({
                    "home_team": h, "away_team": a,
                    "fthg": rng.poisson(lh), "ftag": rng.poisson(la),
                    "match_date": dates[rnd],
                })
    df = pd.DataFrame(rows)
    return DixonColes(xi=0.0).fit(df), attack


def test_home_advantage_recovered(fitted):
    model, _ = fitted
    assert 0.15 < model.home_adv < 0.45  # gercek deger 0.30


def test_attack_ordering_recovered(fitted):
    model, attack = fitted
    best, worst = int(np.argmax(attack)), int(np.argmin(attack))
    assert model.attack[model.teams[f"Takim{best}"]] > model.attack[model.teams[f"Takim{worst}"]]


def test_probabilities_sum_to_one(fitted):
    model, _ = fitted
    p = model.predict("Takim0", "Takim1")
    assert abs(p["home"] + p["draw"] + p["away"] - 1) < 1e-6
    assert abs(p["over25"] + p["under25"] - 1) < 1e-6


def test_unknown_team_flagged(fitted):
    model, _ = fitted
    p = model.predict("Takim0", "Hayalet FC")
    assert p["unknown"] == ["Hayalet FC"]
    # bilinmeyen takim zayif varsayilmali: ev sahibi belirgin favori olmali
    assert p["home"] > 0.45


def test_check_fit_kurallari():
    # O-05: ROUNDING kabulu kanitsiz olmasin — sonlu olmayan cozum ya da
    # baslangictan iyilesmemis objective uretim modeli olamaz
    from types import SimpleNamespace

    import numpy as np
    import pytest

    from odds_sim.model import check_fit

    x0 = np.zeros(2)

    def nll(p):
        return float(((p - 0.5) ** 2).sum() + 1.0)

    iyi = SimpleNamespace(x=np.array([0.5, 0.5]), fun=1.0, message="ROUNDING")
    check_fit(iyi, nll, x0, "test")          # gecerli cozum sorunsuz
    with pytest.raises(RuntimeError):        # sonlu olmayan parametre
        check_fit(SimpleNamespace(x=np.array([np.nan, 0.0]), fun=1.0,
                                  message="m"), nll, x0, "test")
    with pytest.raises(RuntimeError):        # objective baslangictan kotu
        check_fit(SimpleNamespace(x=np.array([2.0, 2.0]), fun=nll(np.array([2.0, 2.0])),
                                  message="m"), nll, x0, "test")


def test_check_fit_ilerlemesiz_cozum_reddedilir():
    # karsi-degerlendirme O-05: baslangicla ESIT (ilerlemesiz) cozum de
    # kabul edilmez — gercek fitlerde iyilesme binlerce nat'tir
    from types import SimpleNamespace

    import numpy as np
    import pytest

    from odds_sim.model import check_fit

    x0 = np.zeros(2)

    def nll(p):
        return float(((p - 0.5) ** 2).sum() + 1.0)

    esit = SimpleNamespace(x=x0.copy(), fun=nll(x0), message="ROUNDING")
    with pytest.raises(RuntimeError):
        check_fit(esit, nll, x0, "test")


def test_check_fit_mesaj_politikasi_merkezi():
    # O-05 kapanisi: sonlanma-mesaji politikasi artik check_fit'te — dort
    # fit noktasi ayni ROUNDING istisnasini kopyaliyordu. ROUNDING'li
    # basarisiz cikis (denetimlerden gecmek sartiyla) kabul, digeri RED.
    from types import SimpleNamespace

    import numpy as np
    import pytest

    from odds_sim.model import check_fit

    x0 = np.zeros(2)

    def nll(p):
        return float(((p - 0.5) ** 2).sum() + 1.0)

    kabul = SimpleNamespace(x=np.array([0.5, 0.5]), fun=1.0, success=False,
                            message="... ROUNDING errors prevent progress")
    check_fit(kabul, nll, x0, "test")  # kabul + gorunur log
    with pytest.raises(RuntimeError, match="basarisiz"):
        check_fit(SimpleNamespace(x=np.array([0.5, 0.5]), fun=1.0,
                                  success=False,
                                  message="ABNORMAL_TERMINATION_IN_LNSRCH"),
                  nll, x0, "test")


def test_check_fit_olcekli_tolerans():
    # O-05: sabit 1e-9 tolerans binlerce nat'lik objective'de anlamsizdi —
    # tolerans 1e-9 * max(1, |nll0|) olcekli; kil payi "iyilesme" patolojidir
    from types import SimpleNamespace

    import numpy as np
    import pytest

    from odds_sim.model import check_fit

    x0 = np.zeros(2)

    def nll(p):
        return 10_000.0 + float((p ** 2).sum())

    kil_payi = SimpleNamespace(x=np.array([0.1, 0.1]), fun=10_000.0 - 1e-8,
                               message="ok")
    with pytest.raises(RuntimeError, match="iyilesmedi"):
        check_fit(kil_payi, nll, x0, "test")  # 1e-8 < tol=1e-5
    gercek = SimpleNamespace(x=np.array([0.1, 0.1]), fun=9_999.0, message="ok")
    check_fit(gercek, nll, x0, "test")        # 1.0'lik iyilesme gecer


def test_check_fit_yuksek_gradyan_reddi():
    # O-05: kalibrasyonlu tavan (MAX_GRAD_NORM=0.15; olculen max 0.0129) —
    # normalize gradyan asarsa fit yakinsamamis demektir
    from types import SimpleNamespace

    import numpy as np
    import pytest

    from odds_sim.model import MAX_GRAD_NORM, check_fit

    x0 = np.zeros(2)

    def nll(p):
        return float(((p - 0.5) ** 2).sum() + 1.0)

    kotu = SimpleNamespace(x=np.array([0.5, 0.5]), fun=1.0, message="ok",
                           jac=np.array([MAX_GRAD_NORM * 2, 0.0]))
    with pytest.raises(RuntimeError, match="gradyan"):
        check_fit(kotu, nll, x0, "test", weight_total=1.0)
    iyi = SimpleNamespace(x=np.array([0.5, 0.5]), fun=1.0, message="ok",
                          jac=np.array([MAX_GRAD_NORM * 0.5, 0.0]))
    check_fit(iyi, nll, x0, "test", weight_total=1.0)   # tavan altinda
    check_fit(kotu, nll, x0, "test")                    # weight yoksa atlanir


def test_check_fit_iyilesme_sarti_kapatilabilir():
    # HTFT beta=0 mesru cozumdur ("durum etkisi yok") — require_improvement
    # kapaliyken esitlik kabul, diger denetimler yine acik
    from types import SimpleNamespace

    import numpy as np
    import pytest

    from odds_sim.model import check_fit

    x0 = np.zeros(2)

    def nll(p):
        return float(((p - 0.5) ** 2).sum() + 1.0)

    esit = SimpleNamespace(x=x0.copy(), fun=nll(x0), message="ok")
    check_fit(esit, nll, x0, "test", require_improvement=False)
    with pytest.raises(RuntimeError):  # sonluluk denetimi yine calisir
        check_fit(SimpleNamespace(x=np.array([np.nan, 0.0]), fun=1.0,
                                  message="ok"),
                  nll, x0, "test", require_improvement=False)


def test_check_fit_sinir_aktif_gradyan_projekte_edilir():
    # L-BFGS-B yakinsamayi PROJEKTE gradyanla tanimlar: sinira yapismis
    # parametrede DISARI iten ham jac bileseni mesru kisitli cozumde de
    # buyuktur (canli ornek: G1 rho=-0.15 sinirinda) — normdan dislanmali.
    from types import SimpleNamespace

    import numpy as np
    import pytest

    from odds_sim.model import MAX_GRAD_NORM, check_fit

    x0 = np.zeros(2)

    def nll(p):
        return float(((p - 0.5) ** 2).sum() + 1.0)

    bounds = [(-0.15, 0.15), (-3, 3)]
    # ilk parametre ALT sinirda ve gradyan asagi itiyor (g>0): projekte 0
    sinirda = SimpleNamespace(x=np.array([-0.15, 0.5]), fun=1.0, message="ok",
                              jac=np.array([MAX_GRAD_NORM * 5, 0.0]))
    check_fit(sinirda, nll, x0, "test", weight_total=1.0, bounds=bounds)
    # ayni buyuk bilesen IC noktadaysa yine yakalanir
    icte = SimpleNamespace(x=np.array([0.0, 0.5]), fun=1.0, message="ok",
                           jac=np.array([MAX_GRAD_NORM * 5, 0.0]))
    with pytest.raises(RuntimeError, match="gradyan"):
        check_fit(icte, nll, x0, "test", weight_total=1.0, bounds=bounds)
    # sinirda ama ICERI iten (g<0 alt sinirda) bilesen de yakalanir —
    # projeksiyon yalniz fizibil olmayan yonu dislar
    iceri = SimpleNamespace(x=np.array([-0.15, 0.5]), fun=1.0, message="ok",
                            jac=np.array([-MAX_GRAD_NORM * 5, 0.0]))
    with pytest.raises(RuntimeError, match="gradyan"):
        check_fit(iceri, nll, x0, "test", weight_total=1.0, bounds=bounds)
