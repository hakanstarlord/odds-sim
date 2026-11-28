"""Korner sinav betiginin ON-KAYIT kilitleri.

Betik `arastirma/korner_sinavi.py`, protokol
`raporlar/korner_sinav_protokolu_2026-09-01.md` (cipa 430aa91bf8).

Kilitlenen sertler:
- esikler BASKA belgelerin DONMUS sabitlerinden gelir ve elle yazilmaz —
  degistirmek o belgeleri degistirmeyi gerektirir (tek bakis kuralinin
  mekanigi budur);
- `--evren-kontrol` modu HICBIR sonuc buyuklugu hesaplamaz (sizinti
  korumasi: sayaca bakmak serbest, sonuca bakmak degil);
- esikler DOLMADAN tam sinav metrik URETMEZ — "incomplete" karar
  DEGILDIR ve "gecti" ile karistirilamaz.

Neden bu testler var: bu depoda "hatali konfigurasyon testi KIRMAZ, testi
ORTADAN KALDIRIR" sinifi DORT kez tekrarladi. Bir sinav betiginde o sinif
en pahali hali alir — esik sessizce dusurulurse sinav yine "kosar" ve
yine bir sonuc basar.
"""

import subprocess
import sys
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
BETIK = KOK / "arastirma" / "korner_sinavi.py"
PROTOKOL = KOK / "raporlar" / "korner_sinav_protokolu_2026-09-01.md"


@pytest.fixture(scope="module")
def kod() -> str:
    return BETIK.read_text(encoding="utf-8")


def test_esikler_DONMUS_EMSALLERDEN_okunur_elle_yazilmaz(kod):
    """Y-09'un min-N ucluSU ve ileri donem protokolunun DELTA_ROI'si.

    Sayilar elle yazilirsa emsal degisince SESSIZCE ayrisirlar; okunursa
    ayrisamazlar. Emsal: KORNER_FD_MAX_GECIKME_SAAT <-> VOID_AFTER_HOURS.
    """
    from arastirma import korner_sinavi
    from odds_sim import monitor, roi

    assert korner_sinavi.MIN_AYAK == roi.GATE_MIN_BETS
    assert korner_sinavi.MIN_MAC_GUNU == roi.GATE_MIN_DAYS
    assert korner_sinavi.MIN_LIG_MAC_GUNU == roi.GATE_MIN_DAYS
    assert roi.GATE_MIN_DAYS == monitor.CLV_MIN_DAYS  # ayni tabani paylasirlar
    assert "roi.GATE_MIN_BETS" in kod and "roi.GATE_MIN_DAYS" in kod, \
        "esikler sabit olarak ELLE yazilmis — emsalden okunmali"


def test_delta_roi_ileri_donem_protokoluyle_AYNI(kod):
    from arastirma import ileri_donem_sinavi, korner_sinavi

    assert korner_sinavi.DELTA_ROI == ileri_donem_sinavi.DELTA_ROI, (
        "ROI zararsizlik esigi dondurulmus ileri donem protokolunden "
        "sapti — protokol degistirilemez, betik duzeltilir")


def test_evren_kontrolu_HICBIR_SONUC_BUYUKLUGU_basmaz(tmp_path):
    """Sizinti korumasi. Esikler dolmadan sayacı gormek MESRUDUR (nobet
    her gun bakar); sonucu gormek DEGILDIR — gorulmus sonuc uzerine esik
    ayarlamak tam da tek bakis kuralinin yasakladigi seydir."""
    db = tmp_path / "bos.db"
    import sqlite3

    from odds_sim import db as dbmod

    c = sqlite3.connect(db)
    c.executescript(dbmod.SCHEMA)
    c.commit()
    c.close()
    r = subprocess.run([sys.executable, str(BETIK), "--evren-kontrol",
                        "--db", str(db), "--pin", str(tmp_path / "yok.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    cikti = r.stdout.lower()
    for yasak in ("clv", "roi", "gecti", "kaldi", "alt sinir", "kelly"):
        assert yasak not in cikti, (
            f"evren kontrolu '{yasak}' bastı — sonuc buyuklugu sizdi")
    assert "orneklem esikleri" in cikti


def test_esik_DOLMADAN_tam_sinav_METRIK_URETMEZ(tmp_path):
    """`incomplete` bir KARAR DEGILDIR ve 'gecti' ile karistirilamaz."""
    db = tmp_path / "bos.db"
    import sqlite3

    from odds_sim import db as dbmod

    c = sqlite3.connect(db)
    c.executescript(dbmod.SCHEMA)
    c.commit()
    c.close()
    r = subprocess.run([sys.executable, str(BETIK), "--db", str(db),
                        "--pin", str(tmp_path / "yok.csv")],
                       capture_output=True, text=True, cwd=KOK)
    assert r.returncode == 0, r.stderr
    assert "SONUC: incomplete" in r.stdout
    assert "Metrik HESAPLANMADI" in r.stdout
    assert "gecti" not in r.stdout.replace("incomplete", "")


def test_evren_KOLON_DOGUMUYLA_sinirlanir(tmp_path):
    """Sinav evrenini TARIH degil `n_tam_kume` kolonunun varligi cizer.

    Eski (regions=eu) pin satirlari o kolonu TASIMAZ; tarih suzgeciyle
    ayirmak damga yorumuna baglı olurdu, kolon dogumu MEKANIKTIR.
    """
    import pandas as pd

    from arastirma.korner_sinavi import _pin_defteri

    eski = tmp_path / "eski.csv"
    pd.DataFrame([{"league": "SP1", "kickoff": "2026-08-29T19:00:00Z",
                   "n_bookmakers": 1}]).to_csv(eski, index=False)
    assert len(_pin_defteri(str(eski))) == 0, \
        "n_tam_kume kolonu olmayan eski defter evrene GIRMEMELI"

    karma = tmp_path / "karma.csv"
    pd.DataFrame([
        {"league": "SP1", "kickoff": "2026-08-29T19:00:00Z",
         "n_tam_kume": None},
        {"league": "SP1", "kickoff": "2026-09-03T19:00:00Z",
         "n_tam_kume": 7},
    ]).to_csv(karma, index=False)
    assert len(_pin_defteri(str(karma))) == 1


def test_protokol_belgesi_VAR_ve_cipa_commit_tasiyor():
    """Betik bir belgeye atif veriyor; belge yoksa atif bos guvencedir —
    bu protokolun duzeltmek icin yazildigi kusurun ta kendisi.

    >>> DAGITILAN ARTEFAKTTA `raporlar/` YOKTUR ve bu BILINCLIDIR
    (scripts/build_deploy_artifact.DENIED_PARTS: "Raporlar ve yerel arac
    dizinleri Git'te izleniyor olsa bile runtime artefaktinin parcasi
    degildir"). Test bu yuzden DIZIN yoksa atlanir — ama dizin VARSA ve
    belge yoksa KIRILIR. Atlama sarti DIZIN yokluguna baglidir, DOSYA
    yokluguna DEGIL: aksi halde belgeyi silmek testi sessizce
    "atlanmis" yapardi ve bu, deponun "hatali konfigurasyon testi
    KIRMAZ, testi ORTADAN KALDIRIR" sinifinin ta kendisi olurdu.

    ILK YAZIMDA BU ATLAMA YOKTU ve dagitimi STAGING KAPISI DUSURDU
    (canliya dokunulmadan). Kayda deger: CI YESILDI — CI depo agacinda
    kosar, staging DAGITILAN ARTEFAKTTA. Ikisi ayni sey degildir.
    """
    if not PROTOKOL.parent.is_dir():
        pytest.skip("raporlar/ dagitim artefaktinda YOK (DENIED_PARTS) — "
                    "belge kilidi yalniz depo agacinda anlamli")
    assert PROTOKOL.is_file(), "on-kayit belgesi YOK"
    metin = PROTOKOL.read_text(encoding="utf-8")
    # Cekim GOVDESI aranir, cekimi DEGIL: "DONDURULMUS taslak" -> "DONDURULDU
    # (Hakan onayi)" gecisi mesrudur ve testi kirmamali; kirilmasi gereken
    # sey donmusluk IDDIASININ kalkmasidir.
    assert "DONDURUL" in metin and "Çıpa commit" in metin
    assert "430aa91bf8" in metin
    # uc kademeli serh belgede LITERAL olarak gecmeli
    assert "konsensüs kurulabilirdi" in metin and "kâr edilirdi" in metin
    # KARAR DALLARI: sinavi gecemeyen aday YERLESIGE giremez — bu on-taahhut
    # belgeden silinirse protokol disisiz kalir ve "zararsiz+kanitsiz" geri
    # gelir (deponun REDDEDILENLER doktrini).
    assert "CORNER_VALUE_LEAGUES" in metin and "boşaltılır" in metin
    assert "kanıtın YOKLUĞU, kanıt sayılmaz" in metin


def test_ornekleme_birimi_MAC_GUNU_kalir(kod):
    """Satir-bazli bootstrap araligi YAPAY olarak daraltir: ayni macin
    over/under'i ve ayni gunun maclari bagimsiz DEGILDIR."""
    assert "gun_kumeli" in kod or "_gun_kumeli_alt_sinir" in kod
    assert "mac_gunu" in kod
    assert "TOHUM" in kod, "bootstrap tohumsuz — kosum yeniden uretilemez"
