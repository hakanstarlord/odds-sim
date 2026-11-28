"""Alternate totals sinav betigi (arastirma/alt_totals_sinavi.py) — protokol
raporlar/alt_totals_sinav_protokolu_2026-09-03.md.

Kilitlenenler: esikler donmus emsallerden okunur; cizgi sinifi mekanik;
cipali Poisson tersi kesin; tam cizgi push'u kosullu; rho kuyruga
dokunmaz (protokolun negatif kontrolu); evren kontrolu sonuc sizdirmaz;
esik dolmadan metrik uretilmez.
"""

import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.stats import poisson

KOK = Path(__file__).resolve().parents[1]
BETIK = KOK / "arastirma" / "alt_totals_sinavi.py"
PROTOKOL = KOK / "raporlar" / "alt_totals_sinav_protokolu_2026-09-03.md"


@pytest.fixture(scope="module")
def kod() -> str:
    return BETIK.read_text(encoding="utf-8")


def test_protokol_belgesi_var_ve_donmus():
    # raporlar/ dagitim artefaktinda YOKTUR (DENIED_PARTS): atlama DIZIN
    # yokluguna bagli, dosya yokluguna DEGIL (korner_sinavi testi emsali).
    if not PROTOKOL.parent.is_dir():
        pytest.skip("raporlar/ dagitim artefaktinda YOK (DENIED_PARTS)")
    metin = PROTOKOL.read_text(encoding="utf-8")
    assert "DONDURULDU" in metin and "Tek bakış" in metin
    assert "arastirma/alt_totals_sinavi.py" in metin
    assert "alt_totals_model.csv" in metin  # P1 on-sarti belgede


def test_esikler_DONMUS_EMSALLERDEN_okunur_elle_yazilmaz(kod):
    from arastirma import alt_totals_sinavi as s
    from odds_sim import backtest, roi, value

    assert s.MIN_MAC == roi.GATE_MIN_MATCHES
    assert s.MIN_MAC_GUNU == roi.GATE_MIN_DAYS
    assert s.MIN_CIZGI_GOZLEM == roi.GATE_MIN_BETS
    assert s.MIN_BURO == value.MIN_BOOKMAKERS
    assert s.DELTA_CAL == backtest.XI_GATE_DELTA
    assert s.KUYRUK == (3.5, 4.5, 5.5) and s.CAPA == 2.5
    for ad in ("roi.GATE_MIN_MATCHES", "roi.GATE_MIN_DAYS", "roi.GATE_MIN_BETS",
               "value.MIN_BOOKMAKERS", "backtest.XI_GATE_DELTA"):
        assert ad in kod, f"{ad} kaynakta okunmuyor — elle yazilmis olabilir"


def test_cizgi_sinifi_MEKANIK():
    from arastirma.alt_totals_sinavi import cizgi_sinifi

    assert cizgi_sinifi("over3.5") == ("yarim", 3.5, "over")
    assert cizgi_sinifi("under3.0") == ("tam", 3.0, "under")
    assert cizgi_sinifi("over2.25") == ("ceyrek", 2.25, "over")
    assert cizgi_sinifi("under2.75") == ("ceyrek", 2.75, "under")
    assert cizgi_sinifi("yes") == (None, None, None)


def test_capali_poisson_tersi_KESIN_ve_kuyruk_turetimi():
    from arastirma.alt_totals_sinavi import capali_lambda, poisson_over

    for p in (0.35, 0.5, 0.62):
        lam = capali_lambda(p)
        assert abs(poisson_over(lam, 2.5) - p) < 1e-10
        assert poisson_over(lam, 3.5) < p < poisson_over(lam, 1.5)


def test_model_over_yarim_ve_TAM_cizgi_push_kosullu():
    from arastirma.alt_totals_sinavi import ALT_TOTALS_MODEL_TAVAN, model_over

    lam = 2.6
    pt = np.array([poisson.pmf(k, lam) for k in range(ALT_TOTALS_MODEL_TAVAN)]
                  + [1.0 - poisson.cdf(ALT_TOTALS_MODEL_TAVAN - 1, lam)])
    assert abs(pt.sum() - 1.0) < 1e-12
    assert abs(model_over(pt, 2.5) - (1 - poisson.cdf(2, lam))) < 1e-12
    # tam cizgi 3.0: P(T>3 | T!=3) — push disari
    beklenen = (1 - poisson.cdf(3, lam)) / (1 - poisson.pmf(3, lam))
    assert abs(model_over(pt, 3.0) - beklenen) < 1e-12
    assert model_over(pt, 3.0) > model_over(pt, 3.5)  # kosullu > kosulsuz


def test_rho_KUYRUGA_dokunmaz(kod):
    """Protokol par.5 negatif kontrol 3: DC'nin rho duzeltmesi toplam >= 3
    kutlesini degistirmez — cipali Poisson (R1) ayni zamanda cipali DC'dir."""
    from arastirma.alt_totals_sinavi import kuyruk_rho_kontrolu

    for lh, la in ((1.2, 0.9), (1.9, 1.4), (0.8, 2.1)):
        assert kuyruk_rho_kontrolu(lh, la) < 1e-9


def test_merdiven_konsensusu_uretim_kuraliyla(monkeypatch):
    import pandas as pd

    from arastirma.alt_totals_sinavi import merdiven_konsensusu
    from odds_sim import value

    rows = []
    for b in ("b1", "b2", "b3"):
        rows += [(b, "over2.5", 1.9), (b, "under2.5", 1.9),
                 (b, "over3.5", 2.9), (b, "under3.5", 1.4)]
    rows += [("b4", "over3.5", 3.0)]                       # tek taraf: sayilmaz
    rows += [("b1", "over4.5", 5.0), ("b1", "under4.5", 1.15)]  # 1 buro < 3
    k = merdiven_konsensusu(pd.DataFrame(rows, columns=["bookmaker", "outcome", "price"]))
    assert set(k) == {2.5, 3.5}
    assert k[2.5]["buro"] == 3 and abs(k[2.5]["p_over"] - 0.5) < 1e-9
    assert k[3.5]["buro"] == 3 and k[3.5]["sinif"] == "yarim"
    assert value.MIN_BOOKMAKERS == 3


def _bos_db(tmp_path) -> Path:
    from odds_sim import db as dbmod

    db = tmp_path / "bos.db"
    c = sqlite3.connect(db)
    c.executescript(dbmod.SCHEMA)
    c.commit()
    c.close()
    return db


def test_evren_kontrolu_HICBIR_SONUC_BUYUKLUGU_basmaz(tmp_path):
    r = subprocess.run([sys.executable, str(BETIK), "--evren-kontrol",
                        "--db", str(_bos_db(tmp_path)),
                        "--model-defter", str(tmp_path / "yok.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    cikti = r.stdout.lower()
    for yasak in ("d ort", "curudu", "ayakta", "esik asildi", "birincil"):
        assert yasak not in cikti, f"evren kontrolu '{yasak}' basti — sonuc sizdi"
    assert "orneklem esikleri" in cikti


def test_esik_DOLMADAN_tam_sinav_METRIK_URETMEZ(tmp_path):
    r = subprocess.run([sys.executable, str(BETIK), "--db", str(_bos_db(tmp_path)),
                        "--model-defter", str(tmp_path / "yok.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    assert "SONUC: incomplete" in r.stdout
    assert "Metrik HESAPLANMADI" in r.stdout
    assert "CURUDU" not in r.stdout and "BIRINCIL" not in r.stdout
