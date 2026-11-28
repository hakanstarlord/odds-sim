"""LOO konsensus sinav betigi (arastirma/loo_sinavi.py) — protokol
raporlar/loo_konsensus_sinav_protokolu_2026-09-03.md.

Korner sinavi testlerinin kardesi: esikler donmus emsallerden OKUNUR,
evren kontrolu sonuc buyuklugu SIZDIRMAZ, esik dolmadan metrik URETILMEZ,
K2 kumesi tanimi (LOO'nun ACTIGI satir) mekanik olarak dogru.
"""

import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

KOK = Path(__file__).resolve().parents[1]
BETIK = KOK / "arastirma" / "loo_sinavi.py"
PROTOKOL = KOK / "raporlar" / "loo_konsensus_sinav_protokolu_2026-09-03.md"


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
    assert "arastirma/loo_sinavi.py" in metin


def test_esikler_DONMUS_EMSALLERDEN_okunur_elle_yazilmaz(kod):
    from arastirma import ileri_donem_sinavi, loo_sinavi
    from odds_sim import backtest, roi

    assert loo_sinavi.MIN_MAC == roi.GATE_MIN_MATCHES
    assert loo_sinavi.MIN_MAC_GUNU == roi.GATE_MIN_DAYS
    assert loo_sinavi.MIN_SATIR_K2 == roi.GATE_MIN_BETS
    assert loo_sinavi.DELTA_CAL == backtest.XI_GATE_DELTA == ileri_donem_sinavi.DELTA_CAL
    assert loo_sinavi.DELTA_ROI == ileri_donem_sinavi.DELTA_ROI
    assert loo_sinavi.EV_ESIK == roi.EV_THRESHOLD
    for ad in ("roi.GATE_MIN_MATCHES", "roi.GATE_MIN_DAYS", "roi.GATE_MIN_BETS",
               "backtest.XI_GATE_DELTA", "ileri_donem_sinavi.DELTA_ROI",
               "roi.EV_THRESHOLD"):
        assert ad in kod, f"{ad} kaynakta okunmuyor — elle yazilmis olabilir"


def test_ev_esigi_daily_min_ev_ile_AYNI():
    """K2 'LOO-acilan' tanimi daily'nin min_ev'iyle ayni esigi kullanmali;
    daily cli.py'de literal 0.02 yazar (value_picks(min_ev=0.02))."""
    from arastirma import loo_sinavi

    cli = (KOK / "odds_sim" / "cli.py").read_text(encoding="utf-8")
    assert "min_ev=0.02" in cli
    assert loo_sinavi.EV_ESIK == 0.02


def test_loo_acilan_tanimi_MEKANIK():
    from arastirma import loo_sinavi
    from odds_sim import value

    lig = sorted(value.TOTALS_VALUE_LEAGUES)[0]
    e = loo_sinavi.EV_ESIK
    # yerlesik EV esigin altinda, LOO EV ustunde ve fiyat tavan altinda -> ACILAN
    assert loo_sinavi.loo_acilan(lig, "totals", 1.9, e - 0.005, e + 0.01)
    # ikisi de esigi geciyor -> acilan DEGIL (kiyas kolu)
    assert not loo_sinavi.loo_acilan(lig, "totals", 1.9, e + 0.01, e + 0.02)
    assert loo_sinavi.ikisinde_acik(lig, "totals", 1.9, e + 0.01, e + 0.02)
    # LOO EV esigi geciyor ama fiyat tavani ustunde -> kapidan gecmez
    assert not loo_sinavi.loo_acilan(lig, "totals", value.MAX_PRICE_TOTALS + 0.5,
                                     e - 0.01, e + 0.05)
    # p_loo None (fail-closed) -> hicbir kumede degil
    assert not loo_sinavi.loo_acilan(lig, "totals", 1.9, e - 0.01, None)
    assert not loo_sinavi.ikisinde_acik(lig, "totals", 1.9, e + 0.01, float("nan"))


def test_gun_kumeli_yardimcilar_tutarli():
    from arastirma import loo_sinavi

    rng = np.random.default_rng(1)
    # gunler arasi GERCEK sacilim olsun ki aralik dejenere olmasin (ayni
    # gun toplamlariyla bootstrap sabit doner ve kiyas yuvarlamaya kalir)
    gun = [f"g{i % 8}" for i in range(80)]
    d = np.array([0.01 * (int(g[1]) - 3.5) + rng.normal(0, 0.002) for g in gun])
    ort, lo, hi = loo_sinavi.gun_kumeli_ortalama(d, gun, rng)
    assert lo < ort < hi and abs(ort - d.mean()) < 1e-12
    alt = loo_sinavi.gun_kumeli_fark_alt_sinir(
        np.full(30, 0.1), [f"g{i % 5}" for i in range(30)],
        np.full(30, 0.0), [f"h{i % 5}" for i in range(30)], rng)
    assert alt <= 0.1 + 1e-12
    ll = loo_sinavi.bernoulli_ll([0.5, 0.9], [1, 0])
    assert abs(ll[0] - np.log(2)) < 1e-12 and abs(ll[1] + np.log(0.1)) < 1e-12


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
                        "--defter", str(tmp_path / "yok.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    cikti = r.stdout.lower()
    for yasak in ("log-loss farki", "roi", "gecti", "kaldi", "alt sinir", "plasebo"):
        assert yasak not in cikti, f"evren kontrolu '{yasak}' basti — sonuc sizdi"
    assert "orneklem esikleri" in cikti


def test_esik_DOLMADAN_tam_sinav_METRIK_URETMEZ(tmp_path):
    r = subprocess.run([sys.executable, str(BETIK), "--db", str(_bos_db(tmp_path)),
                        "--defter", str(tmp_path / "yok.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    assert "SONUC: incomplete" in r.stdout
    assert "Metrik HESAPLANMADI" in r.stdout
    assert "GECTI" not in r.stdout and "K1 — kalibrasyon" not in r.stdout
