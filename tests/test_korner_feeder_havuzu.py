"""Korner feeder havuzu sinav betiginin ON-KAYIT kilitleri.

Betik `arastirma/korner_feeder_havuzu_sinavi.py`, protokol
`raporlar/korner_feeder_havuzu_onkayit_2026-09-06.md`.

Kilitlenen sertler (test_korner_sinavi.py emsali):
- delta DONMUS emsalden (ileri_donem_sinavi.DELTA_CAL) okunur, elle yazilmaz;
- plasebo rotasyonu YABANCI feeder'dir (ortak takim yapisal olarak yok);
- `--evren-kontrol` HICBIR sonuc buyuklugu basmaz (sayaca bakmak serbest,
  sonuca bakmak degil);
- bos evrende tam sinav METRIK URETMEZ: "incomplete" karar DEGILDIR.
"""

import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
BETIK = KOK / "arastirma" / "korner_feeder_havuzu_sinavi.py"
PROTOKOL = KOK / "raporlar" / "korner_feeder_havuzu_onkayit_2026-09-06.md"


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


def test_delta_DONMUS_emsalden_okunur_elle_yazilmaz(kod):
    assert re.search(r"^DELTA_CAL = ileri\.DELTA_CAL", kod, re.M)
    # elle yazilmis 0.0005 YOK (yorumlar disinda)
    kod_yorumsuz = "\n".join(satir.split("#")[0] for satir in kod.splitlines())
    assert "0.0005" not in kod_yorumsuz
    from arastirma import ileri_donem_sinavi, korner_feeder_havuzu_sinavi as s
    assert s.DELTA_CAL == ileri_donem_sinavi.DELTA_CAL == 0.0005
    assert s.TOHUM == 20260906 and s.RETRAIN_DAYS == 28
    assert s.YENI_TAKIM_ESIK == 10 and s.MIN_YENI_MAC_HAVUZ == 150


def test_plasebo_YABANCI_feederdir():
    from arastirma import korner_feeder_havuzu_sinavi as s
    from odds_sim.backtest import FEEDER_LEAGUE

    for lig in s.LIGLER:
        assert s.PLASEBO[lig] != FEEDER_LEAGUE[lig]
        assert s.PLASEBO[lig] in FEEDER_LEAGUE.values()
    assert len(set(s.PLASEBO.values())) == len(s.LIGLER)  # her feeder bir kez


def test_protokol_VAR_ve_karsilikli_atif():
    """DAGITILAN ARTEFAKTTA `raporlar/` YOKTUR ve bu BILINCLIDIR
    (scripts/build_deploy_artifact.DENIED_PARTS). Test bu yuzden DIZIN
    yoksa atlanir — ama dizin VARSA ve belge yoksa KIRILIR (atlama sarti
    DIZIN yokluguna bagli, DOSYA yokluguna DEGIL; test_korner_sinavi emsali).

    ILK YAZIMDA BU ATLAMA YOKTU ve 2026-09-06 gece dagitimi STAGING
    KAPISINDA dustu (ba33916; canliya dokunulmadi) — ayni sinifin ikinci
    tekrari: yerel paket ve CI depo AGACINDA kosar, staging ARTEFAKTTA.
    """
    if not PROTOKOL.parent.is_dir():
        pytest.skip("raporlar/ dagitim artefaktinda YOK (DENIED_PARTS) — "
                    "belge kilidi yalniz depo agacinda anlamli")
    assert PROTOKOL.is_file(), "on-kayit belgesi YOK"
    metin = PROTOKOL.read_text(encoding="utf-8")
    assert "korner_feeder_havuzu_sinavi.py" in metin
    assert "tek bakış" in metin.lower() or "tek bakis" in metin.lower()
    assert PROTOKOL.name in BETIK.read_text(encoding="utf-8")


def test_evren_kontrolu_HICBIR_SONUC_BUYUKLUGU_basmaz(tmp_path):
    db = _bos_db(tmp_path / "bos.db")
    r = subprocess.run([sys.executable, str(BETIK), "--evren-kontrol",
                        "--db", str(db)], capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    cikti = r.stdout.lower()
    for yasak in ("log-loss", "ll_a", "ust95", "gecer", "kalir", "delta"):
        assert yasak not in cikti, f"evren kontrolu '{yasak}' basti"
    assert "orneklem esikleri" in cikti


def test_bos_evrende_tam_sinav_METRIK_URETMEZ(tmp_path):
    db = _bos_db(tmp_path / "bos.db")
    r = subprocess.run([sys.executable, str(BETIK), "--db", str(db),
                        "--kanit", str(tmp_path / "kanit.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    assert "SONUC: incomplete" in r.stdout
    assert "Metrik HESAPLANMADI" in r.stdout
    assert "GECER" not in r.stdout and "KALIR" not in r.stdout
    assert not (tmp_path / "kanit.csv").exists()
