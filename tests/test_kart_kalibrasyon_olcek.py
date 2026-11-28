"""Kart kalibrasyon olcegi sinavinin ON-KAYIT kilitleri (2026-09-06).

Betik `arastirma/kart_kalibrasyon_olcek_sinavi.py`, protokol
`raporlar/kart_kalibrasyon_olcek_onkayit_2026-09-06.md`.
"""

import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

KOK = Path(__file__).resolve().parents[1]
BETIK = KOK / "arastirma" / "kart_kalibrasyon_olcek_sinavi.py"
PROTOKOL = KOK / "raporlar" / "kart_kalibrasyon_olcek_onkayit_2026-09-06.md"


def _bos_db(yol: Path) -> Path:
    from odds_sim import db as dbmod

    c = sqlite3.connect(yol)
    c.executescript(dbmod.SCHEMA)
    c.commit()
    c.close()
    return yol


def test_sabitler_donmus_emsalden_ve_izgara():
    from arastirma import ileri_donem_sinavi, kart_kalibrasyon_olcek_sinavi as s

    kod = BETIK.read_text(encoding="utf-8")
    assert re.search(r"^DELTA_CAL = ileri\.DELTA_CAL", kod, re.M)
    assert s.DELTA_CAL == ileri_donem_sinavi.DELTA_CAL and s.TOHUM == 20260906
    assert s.GAMMA_IZGARA[0] == 0.30 and s.GAMMA_IZGARA[-1] == 1.0 and len(s.GAMMA_IZGARA) == 15
    assert s.KARAR_LIGLERI == ("SP1", "F1", "P1")


def test_protokol_var_ve_atif():
    if not PROTOKOL.parent.is_dir():
        pytest.skip("raporlar/ dagitim artefaktinda YOK (DENIED_PARTS)")
    assert PROTOKOL.is_file()
    metin = PROTOKOL.read_text(encoding="utf-8")
    assert "kart_kalibrasyon_olcek_sinavi.py" in metin and "KALIBRASYON_OLCEK" in metin
    assert PROTOKOL.name in BETIK.read_text(encoding="utf-8")


def test_gamma_bir_ham_modeli_verir_ve_buzulme_ust_ceyregi_ceker():
    from arastirma import kart_kalibrasyon_olcek_sinavi as s

    k = pd.DataFrame({"base": [4.0] * 4, "mu_ham": [3.0, 4.0, 5.0, 6.0],
                      "k": [12.0] * 4, "total": [3, 4, 6, 7]})
    ll1 = s.ll_gamma(k, 1.0)
    from odds_sim import kart_model
    beklenen = [np.mean([s._ll(kart_model.p_over(m, 12.0, line), t, line) for line in kart_model.LINES])
                for m, t in zip(k["mu_ham"], k["total"])]
    assert np.allclose(ll1, beklenen)
    # gamma < 1: mu'ler base'e yaklasir
    mu5 = k["base"] * (k["mu_ham"] / k["base"]) ** 0.5
    assert (abs(mu5 - 4.0) <= abs(k["mu_ham"] - 4.0) + 1e-12).all()


def test_evren_kontrolu_sonuc_basmaz(tmp_path):
    db = _bos_db(tmp_path / "bos.db")
    r = subprocess.run([sys.executable, str(BETIK), "--evren-kontrol", "--db", str(db)],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    cikti = r.stdout.lower()
    for yasak in ("gamma*", "log-loss", "gecer", "kalir", "delta"):
        assert yasak not in cikti


def test_bos_evrende_incomplete(tmp_path):
    db = _bos_db(tmp_path / "bos.db")
    r = subprocess.run([sys.executable, str(BETIK), "--db", str(db),
                        "--kanit", str(tmp_path / "k.csv")], capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    assert "SONUC: incomplete" in r.stdout and "Metrik HESAPLANMADI" in r.stdout
    assert not (tmp_path / "k.csv").exists()
