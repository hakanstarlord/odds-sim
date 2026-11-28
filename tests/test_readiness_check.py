"""scripts/readiness_check.py — v2 API kanaryasi (v1 kapatma turu 1. faz, 2026-09-02).

Kanarya AYRI SURECTE kosar; burada gercek cocuk surec baslatilir (mekanizma
degil, uctan uca davranis olculur). Bos-defterde gecmesi ve 7. inceleme
P-07'nin gercek sinifini (status_log dusurulmus kopya: /api/saglik 200,
/api/ozet 500) YAKALAMASI ayri ayri iddia edilir.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from odds_sim import db

KOK = Path(__file__).resolve().parents[1]
BETIK = KOK / "scripts" / "readiness_check.py"


def _modul():
    spec = importlib.util.spec_from_file_location("readiness_check", BETIK)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _defter(tmp_path: Path) -> Path:
    p = tmp_path / "kanarya.db"
    c = db.connect(p)
    db.init_db(c)
    c.close()
    return p


def test_api_kanaryasi_bos_defterde_gecer(tmp_path):
    mod = _modul()
    mod.check_api(_defter(tmp_path))  # istisna yok = gecti


def test_api_kanaryasi_status_log_dusmus_kopyayi_yakalar(tmp_path):
    """/api/saglik'in GOREMEDIGI ariza: status_log tablosu yok -> /api/ozet 500.
    Tek basina /api/saglik kanarya olsaydi bu dagitim yesil gecerdi."""
    mod = _modul()
    p = _defter(tmp_path)
    c = db.connect(p)
    c.execute("DROP TABLE status_log")
    c.commit()
    c.close()
    with pytest.raises(RuntimeError, match="v2 API kanaryasi"):
        mod.check_api(p)


def test_main_app_olmadan_calisir_ve_kanaryayi_kosar(tmp_path):
    """Tek argumanla (--db) kosar: v2 kanaryasi + READINESS OK. (Streamlit
    AppTest ve --app 2026-09-02 4. fazda kaldirildi.)"""
    p = _defter(tmp_path)
    sonuc = subprocess.run(  # noqa: S603 - sabit yorumlayici + repo betigi
        [sys.executable, str(BETIK), "--db", str(p)],
        capture_output=True, text=True, timeout=300, cwd=str(KOK))
    assert sonuc.returncode == 0, sonuc.stdout + sonuc.stderr
    assert "READINESS OK" in sonuc.stdout
    assert "KANARYA: 4 v2 ucu 200" in sonuc.stdout
