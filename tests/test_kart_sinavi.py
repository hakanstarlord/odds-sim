"""Kart sinav betiginin ON-KAYIT kilitleri (test_korner_sinavi ikizi).

Betik `arastirma/kart_sinavi.py`, protokol
`raporlar/kart_sinav_protokolu_2026-09-06.md`.
"""

import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
BETIK = KOK / "arastirma" / "kart_sinavi.py"
PROTOKOL = KOK / "raporlar" / "kart_sinav_protokolu_2026-09-06.md"


@pytest.fixture(scope="module")
def kod() -> str:
    return BETIK.read_text(encoding="utf-8")


def _bos_db(yol: Path) -> Path:
    from odds_sim import db as dbmod

    c = sqlite3.connect(yol)
    c.executescript(dbmod.SCHEMA)
    c.commit()
    c.close()
    return yol


def test_esikler_DONMUS_EMSALLERDEN_okunur_elle_yazilmaz(kod):
    assert re.search(r"^MIN_AYAK = roi\.GATE_MIN_BETS", kod, re.M)
    assert re.search(r"^MIN_MAC_GUNU = roi\.GATE_MIN_DAYS", kod, re.M)
    assert re.search(r"^MIN_LIG_MAC_GUNU = roi\.GATE_MIN_DAYS", kod, re.M)
    from arastirma import ileri_donem_sinavi, kart_sinavi as s
    assert s.DELTA_ROI == ileri_donem_sinavi.DELTA_ROI
    assert s.TOHUM == 20260906 and s.MARKET == "cards"
    assert s.PIN_DOSYA.endswith("kart_pin_olcum.csv")


def test_protokol_belgesi_VAR_ve_karsilikli_atif():
    if not PROTOKOL.parent.is_dir():
        pytest.skip("raporlar/ dagitim artefaktinda YOK (DENIED_PARTS)")
    assert PROTOKOL.is_file()
    metin = PROTOKOL.read_text(encoding="utf-8")
    assert "kart_sinavi.py" in metin and "KART_VALUE_LEAGUES" in metin
    assert "DONDURULDU" in metin
    assert PROTOKOL.name in BETIK.read_text(encoding="utf-8")


def test_evren_kontrolu_HICBIR_SONUC_BUYUKLUGU_basmaz(tmp_path):
    db = _bos_db(tmp_path / "bos.db")
    r = subprocess.run([sys.executable, str(BETIK), "--evren-kontrol",
                        "--db", str(db), "--pin", str(tmp_path / "yok.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    cikti = r.stdout.lower()
    for yasak in ("clv", "roi", "gecti", "kaldi", "alt sinir", "kelly"):
        assert yasak not in cikti, f"evren kontrolu '{yasak}' basti"
    assert "orneklem esikleri" in cikti


def test_esik_DOLMADAN_tam_sinav_METRIK_URETMEZ(tmp_path):
    db = _bos_db(tmp_path / "bos.db")
    r = subprocess.run([sys.executable, str(BETIK), "--db", str(db),
                        "--pin", str(tmp_path / "yok.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    assert "SONUC: incomplete" in r.stdout and "Metrik HESAPLANMADI" in r.stdout
    assert "gecti" not in r.stdout.replace("incomplete", "")


def test_evren_KOLON_DOGUMUYLA_sinirlanir(tmp_path):
    from arastirma import kart_sinavi as s

    eski = tmp_path / "eski.csv"
    eski.write_text("match_id,league,kickoff\n1,SP1,2026-09-06\n", encoding="utf-8")
    assert s._pin_defteri(str(eski)).empty
    yeni = tmp_path / "yeni.csv"
    yeni.write_text("match_id,league,kickoff,n_tam_kume\n1,SP1,2026-09-06,4\n"
                    "2,F1,2026-09-06,\n", encoding="utf-8")
    assert len(s._pin_defteri(str(yeni))) == 1
