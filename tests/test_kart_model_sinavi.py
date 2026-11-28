"""Kart modeli sinav betiginin ON-KAYIT kilitleri (2026-09-06).

Betik `arastirma/kart_model_sinavi.py`, protokol
`raporlar/kart_model_sinavi_onkayit_2026-09-06.md`.

Kilitler: delta DONMUS emsalden okunur; sabitler protokolle ayni;
`--evren-kontrol` sonuc buyuklugu basmaz; bos evrende "incomplete";
model mekanigi (olasilik tutarliligi, buzulme formulu) sentetik veride
calisir ve kucuk evrende VERI-YETERSIZ hukmu verir (gecer/kalir DEGIL).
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
BETIK = KOK / "arastirma" / "kart_model_sinavi.py"
PROTOKOL = KOK / "raporlar" / "kart_model_sinavi_onkayit_2026-09-06.md"


def _bos_db(yol: Path) -> Path:
    from odds_sim import db as dbmod

    c = sqlite3.connect(yol)
    c.executescript(dbmod.SCHEMA)
    c.commit()
    c.close()
    return yol


def _sentetik_db(yol: Path, sezon_sayisi: int = 4, takim: int = 10) -> Path:
    """Kucuk sentetik lig: takim yatkinliklari + denge etkisi + NB gurultu."""
    from odds_sim import db as dbmod

    c = dbmod.connect(yol)
    dbmod.init_db(c)
    rng = np.random.default_rng(7)
    takimlar = [f"T{i}" for i in range(takim)]
    yatkinlik = rng.normal(0, 0.2, takim)
    for s in range(sezon_sayisi):
        yil = 2021 + s
        sezon = f"{yil % 100:02d}{(yil + 1) % 100:02d}"
        maclar = [(h, a) for h in range(takim) for a in range(takim) if h != a]
        rng.shuffle(maclar)
        for j, (h, a) in enumerate(maclar):
            gun = pd.Timestamp(f"{yil}-08-10") + pd.Timedelta(days=int(j * 270 / len(maclar)))
            ph = float(np.clip(0.45 + 0.3 * (yatkinlik[h] - yatkinlik[a]), 0.1, 0.8))
            pa = float(np.clip(0.9 - ph - 0.25, 0.1, 0.8))
            denge = abs(ph - pa)
            lam_h = np.exp(np.log(1.9) + yatkinlik[h] - 0.8 * (denge - 0.3))
            lam_a = np.exp(np.log(2.2) + yatkinlik[a] - 0.8 * (denge - 0.3))
            hy, ay = rng.poisson(lam_h), rng.poisson(lam_a)
            hr, ar = rng.binomial(1, 0.08), rng.binomial(1, 0.1)
            mid = dbmod.upsert_match(c, league="E0", season=sezon,
                                     match_date=gun.strftime("%Y-%m-%dT19:00:00Z"),
                                     home_team=takimlar[h], away_team=takimlar[a],
                                     fthg=1, ftag=1, ftr="D", status="finished",
                                     source="football-data.co.uk",
                                     hy=int(hy), ay=int(ay), hr=int(hr), ar=int(ar))
            for outcome, p in (("H", ph), ("D", 1 - ph - pa), ("A", pa)):
                dbmod.insert_odds(c, mid, "avg", "1x2", outcome, round(1 / max(p, 0.05), 2),
                                  "closing")
    c.commit()
    c.close()
    return yol


@pytest.fixture(scope="module")
def kod() -> str:
    return BETIK.read_text(encoding="utf-8")


def test_delta_DONMUS_emsalden_okunur_sabitler_protokolle_ayni(kod):
    assert re.search(r"^DELTA_CAL = ileri\.DELTA_CAL", kod, re.M)
    kod_yorumsuz = "\n".join(satir.split("#")[0] for satir in kod.splitlines())
    assert "0.0005" not in kod_yorumsuz
    from arastirma import ileri_donem_sinavi, kart_model_sinavi as s
    assert s.DELTA_CAL == ileri_donem_sinavi.DELTA_CAL == 0.0005
    assert s.TOHUM == 20260906 and s.RETRAIN_DAYS == 28
    assert (s.YARI_OMUR_SEVIYE, s.YARI_OMUR_TAKIM) == (150.0, 365.0)
    assert s.FAZ_MIN_AGIRLIK == 60.0 and s.GUVENILIRLIK_TABANI == 0.05
    assert s.BETA_SINIR == (-3.0, 1.0) and s.MIN_TEST_MAC == 200


def test_protokol_VAR_ve_karsilikli_atif():
    """`raporlar/` dagitim artefaktinda YOK (DENIED_PARTS): DIZIN yoksa atla,
    dosya yoksa KIRIL (test_korner_sinavi / test_korner_feeder_havuzu emsali)."""
    if not PROTOKOL.parent.is_dir():
        pytest.skip("raporlar/ dagitim artefaktinda YOK - belge kilidi yalniz depo agacinda")
    assert PROTOKOL.is_file(), "on-kayit belgesi YOK"
    metin = PROTOKOL.read_text(encoding="utf-8")
    assert "kart_model_sinavi.py" in metin and "K1" in metin and "K2" in metin
    assert "yarı ömür 150" in metin and "365" in metin
    assert PROTOKOL.name in BETIK.read_text(encoding="utf-8")


def test_faz_ve_olasilik_tutarliligi():
    from arastirma import kart_model_sinavi as s
    assert [s.faz(m) for m in (8, 9, 10)] == ["erken"] * 3
    assert [s.faz(m) for m in (11, 12, 1, 2, 3)] == ["orta"] * 5
    assert [s.faz(m) for m in (4, 5, 6, 7)] == ["gec"] * 4
    p = [s.p_over(4.3, 12.0, line) for line in s.LINES]
    assert p[0] >= p[1] >= p[2] and 0 < p[2] < p[0] < 1
    import math
    poisson_ust = 1 - sum(np.exp(-4.3) * 4.3 ** i / math.factorial(i) for i in range(5))
    assert abs(s.p_over(4.3, None, 4.5) - poisson_ust) < 1e-9


def test_buzulme_formulu_guvenilirlikten():
    """r=0,4 ve yarim basina 17 mac -> m_mac = 17*0,6/0,4 = 25,5; r <= taban -> inf."""
    from arastirma import kart_model_sinavi as s
    m = s.KartModelSinav()
    rng = np.random.default_rng(3)
    takim = [f"T{i}" for i in range(12)]
    rows = []
    for sezon in ("2122", "2223"):
        for j in range(200):
            h, a = rng.choice(12, 2, replace=False)
            rows.append({"season": sezon, "match_date": pd.Timestamp("2021-08-01") + pd.Timedelta(days=j + (400 if sezon == "2223" else 0)),
                         "home_team": takim[h], "away_team": takim[a],
                         "y_h": float(rng.poisson(2 + 0.5 * (h % 3))), "y_a": float(rng.poisson(2))})
    df = pd.DataFrame(rows)
    df["y"] = df["y_h"] + df["y_a"]
    df["d"] = 0.3
    r, n = m.guvenilirlik(df, "rec")
    assert np.isfinite(r) and n > 10
    fitted = s.KartModelSinav().fit(df, pd.Timestamp("2023-06-01"))
    assert fitted.mu_l > 0 and 0 < fitted.s_h < 1
    assert s.BETA_SINIR[0] <= fitted.beta <= s.BETA_SINIR[1]
    # r <= taban -> takim etkisi kapali (rec sozlugu bos, tahmin lig ortalamasi)
    kapali = s.KartModelSinav()
    kapali.r_rec = 0.0
    assert kapali.predict("X", "Y", 0.3, 9)["bilinmeyen"] == 2


def test_evren_kontrolu_HICBIR_SONUC_BUYUKLUGU_basmaz(tmp_path):
    db = _bos_db(tmp_path / "bos.db")
    r = subprocess.run([sys.executable, str(BETIK), "--evren-kontrol", "--db", str(db)],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    cikti = r.stdout.lower()
    for yasak in ("log-loss", "ust95", "gecer", "kalir", "delta", "mae"):
        assert yasak not in cikti, f"evren kontrolu '{yasak}' basti"
    assert "evren kontrolu" in cikti


def test_bos_evrende_tam_sinav_METRIK_URETMEZ(tmp_path):
    db = _bos_db(tmp_path / "bos.db")
    r = subprocess.run([sys.executable, str(BETIK), "--db", str(db),
                        "--kanit", str(tmp_path / "kanit.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    assert "SONUC: incomplete" in r.stdout and "Metrik HESAPLANMADI" in r.stdout
    assert "GECER" not in r.stdout and "KALIR" not in r.stdout
    assert not (tmp_path / "kanit.csv").exists()


def test_sentetik_kucuk_evrende_mekanik_calisir_hukum_VERI_YETERSIZ(tmp_path):
    """Dort sezon x 90 mac: test kesiti 180 < 200 -> hukum yok ama dort kol da
    fit edilir, kayit uretilir (mekanik kilidi; gecer/kalir BASILMAZ)."""
    db = _sentetik_db(tmp_path / "sentetik.db")
    r = subprocess.run([sys.executable, str(BETIK), "--db", str(db), "--ligler", "E0",
                        "--kanit", str(tmp_path / "kanit.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    assert "VERI-YETERSIZ" in r.stdout
    assert "HUKUM: GECER" not in r.stdout and "HUKUM: KALIR" not in r.stdout
    k = pd.read_csv(tmp_path / "kanit.csv")
    assert {"ll_B0", "ll_B1", "ll_M", "ll_P", "mu_M"} <= set(k.columns)
    assert len(k) == 180 and k["ll_M"].notna().all()
