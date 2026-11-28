"""SEC-01: odds-secure-paths FD-tabanli yardimcinin AYRICALIKSIZ testleri.

Yardimci yol adi kullanmaz (O_NOFOLLOW + dir_fd + fchown/fchmod) — symlink
kontrolu ile kullanim ayni atomik acilistadir. Buradaki testler root
istemez: sahiplik cagrilari mevcut kullanici/grupla yapilir (no-op chown
ayricaliksiz da serbesttir), izin (mode) sonuclari gercek olculur.
Root'lu uctan uca kanit sunucuda deploy/bin/sec01_saldiri_testi.py ile
(oturum adimi). POSIX-only: Windows'ta toplanir ama atlanir (CI ubuntu
kosar); tmp_path bileseninde symlink olmayan duz Linux /tmp varsayilir.
"""

import importlib.util
import os
import stat
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.name == "nt", reason="O_NOFOLLOW/dir_fd/fchown POSIX — CI ubuntu kosar")

_YOL = Path(__file__).resolve().parents[1] / "deploy" / "bin" / "odds-secure-paths"


@pytest.fixture(scope="module")
def mod():
    loader = SourceFileLoader("odds_secure_paths", str(_YOL))
    spec = importlib.util.spec_from_loader("odds_secure_paths", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


@pytest.fixture
def agac(tmp_path):
    kok = tmp_path / "opt"
    kok.mkdir()
    (kok / ".env.bak-20260807").write_text("SIR=eski")  # yedek de SIRDIR
    (kok / "PREVIOUS").write_text("abc123")             # deploy'un: DOKUNULMAZ
    (kok / ".env").write_text("SIR=1\n")
    (kok / ".streamlit").mkdir()
    (kok / ".streamlit" / "secrets.toml").write_text("[oidc]\n")
    (kok / "data").mkdir()
    (kok / "data" / "odds_sim.db").write_text("db")
    (kok / "data" / "odds_sim.db-wal").write_text("wal")
    (kok / "data" / "daily.log").write_text("log")
    (kok / "data" / "roi_results.csv").write_text("kanit-defteri")
    (kok / "data" / "backup_state.json").write_text("{}")
    (kok / "data" / "alt").mkdir()
    (kok / "data" / "alt" / "ic.csv").write_text("derinlik-2")
    return kok


def _harden(mod, kok):
    mod.harden(str(kok), service_uid=os.getuid(), service_gid=os.getgid(),
               root_uid=os.getuid())


def _mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def test_mutlu_yol_izinler(mod, agac):
    # "Dokunulmadi" olcumu UMASK'TAN BAGIMSIZ olmali: dosya bilinen bir
    # modla damgalanir, sonra o modun DEGISMEDIGI dogrulanir. Onceki hal
    # (mode != 0600) sunucuda kirildi — deploy kullanicisinin umask'i 077
    # oldugu icin dosya zaten 0600 doguyordu ve olcum anlamsizdi (CI'da
    # umask 022 ile geciyordu; staging kapisi yakaladi, 2026-08-08).
    # SINIR ARTIK DERINLIKTE VE DIZINDE, ad kalibinda DEGIL (2026-08-26).
    ic = agac / "data" / "alt" / "ic.csv"
    prev = agac / "PREVIOUS"
    os.chmod(ic, 0o644)    # noqa: S103 - dokunulmadigi kanitlanacak BILINEN taban
    os.chmod(prev, 0o644)  # noqa: S103 - ayni gerekce (deploy'un kok dosyasi)
    _harden(mod, agac)
    assert _mode(agac / ".env") == 0o640
    assert _mode(agac / ".env.bak-20260807") == 0o640  # yedek de SIRDIR
    assert _mode(agac / ".streamlit") == 0o711
    assert _mode(agac / ".streamlit" / "secrets.toml") == 0o640
    assert _mode(agac / "data") == 0o700
    assert _mode(agac / "data" / "odds_sim.db") == 0o600
    assert _mode(agac / "data" / "odds_sim.db-wal") == 0o600
    assert _mode(agac / "data" / "daily.log") == 0o600
    # 2026-08-26: bunlar ESKI beyaz listeye GIRMIYORDU ve canlida 0644/0664
    # bulundu — roi_results.csv KANONIK ROI defteridir.
    assert _mode(agac / "data" / "roi_results.csv") == 0o600
    assert _mode(agac / "data" / "backup_state.json") == 0o600
    # SINIR: derinlik-2 dosyasi ve deploy'un kok dosyasi DOKUNULMAZ
    assert _mode(ic) == 0o644
    assert _mode(prev) == 0o644


def test_data_kapsami_BEYAZ_LISTE_DEGIL(mod, agac):
    """Fail-open beyaz liste 2026-08-26'da fail-closed'a cevrildi.

    Eski kural ad kalibina bakiyordu; LISTEDE OLMAYAN her yeni dosya
    sessizce korumasiz kaliyordu. Canlida olculen bedeli: roi_results.csv /
    roi_calib.csv / Matches_ext.csv 0644, loo_olcum.csv + backup_state.json
    0664. Bu test hic gorulmemis bir uzanti kullanir: ad kalibina donulurse
    kirilir.
    """
    yeni = agac / "data" / "hic_gorulmemis.uzanti"
    yeni.write_text("x")
    os.chmod(yeni, 0o644)  # noqa: S103 - sertlestirilecegi kanitlanacak taban
    _harden(mod, agac)
    assert _mode(yeni) == 0o600


def test_data_muafiyeti_ACIK_ve_bugun_BOS(mod):
    """Muafiyet bir KONFIGURASYONDUR; sessizce dolarsa kapsam geri daralir.

    Hatali konfigurasyon testi KIRMAZ, testi ORTADAN KALDIRIR (depoda
    ucuncu tekrari: SPLIT_IDENTITIES, CROSS_LEAGUE_IDENTITIES, MIGRATIONS).
    """
    assert mod._DATA_MUAF == frozenset(), (
        "data/ muafiyeti bugun BOS olmali; ekleme yapildiysa gerekcesi "
        "_DATA_MUAF yorumuna yazilmali")


def test_env_yedegi_sertlestirilir_deploy_kok_dosyalari_dokunulmaz(mod, agac):
    """.env.bak-* sirri aynen tasir; .deploy.lock/PREVIOUS deploy'undur.

    2026-08-24'te .env.bak-20260807 0644 deploy:deploy bulundu ve icinde
    GUNCEL API_FOOTBALL_KEY vardi. Desen DAR: yalniz '.env' ve '.env.*'.
    """
    kilit = agac / ".deploy.lock"
    kilit.write_text("pid")
    os.chmod(kilit, 0o644)  # noqa: S103 - dokunulmadigi kanitlanacak taban
    _harden(mod, agac)
    assert _mode(agac / ".env.bak-20260807") == 0o640
    assert _mode(kilit) == 0o644


def test_data_dizini_symlink_reddedilir(mod, agac, tmp_path):
    kurban = tmp_path / "kurban"
    kurban.mkdir()
    (kurban / "gizli").write_text("x")
    os.chmod(kurban, 0o755)  # noqa: S103 - kurbanin BILINEN sabiti: test tam bu degerin degismedigini kanitlar
    import shutil
    shutil.rmtree(agac / "data")
    (agac / "data").symlink_to(kurban, target_is_directory=True)
    with pytest.raises(mod.SecurePathError):
        _harden(mod, agac)
    assert _mode(kurban) == 0o755          # kurbana dokunulmadi
    assert (kurban / "gizli").exists()


def test_env_symlink_reddedilir(mod, agac, tmp_path):
    kurban = tmp_path / "gizli"
    kurban.write_text("x")
    os.chmod(kurban, 0o644)
    (agac / ".env").unlink()
    (agac / ".env").symlink_to(kurban)
    with pytest.raises(mod.SecurePathError):
        _harden(mod, agac)
    assert _mode(kurban) == 0o644


def test_env_hardlink_reddedilir(mod, agac, tmp_path):
    kurban = tmp_path / "gizli"
    kurban.write_text("x")
    (agac / ".env").unlink()
    os.link(kurban, agac / ".env")         # nlink=2: sertlestirme kurbani
    with pytest.raises(mod.SecurePathError):  # da etkilerdi — red
        _harden(mod, agac)


def test_eksik_veya_yanlis_tip_reddedilir(mod, agac):
    (agac / ".env").unlink()
    with pytest.raises(mod.SecurePathError):
        _harden(mod, agac)
    (agac / ".env").mkdir()                # dosya yerine dizin: tip ihlali
    with pytest.raises(mod.SecurePathError):
        _harden(mod, agac)


def test_data_icindeki_symlink_sessizce_atlanir(mod, agac, tmp_path):
    # bash '-type f' esdegeri: dizin GECERLI ama icinde veri-adli symlink
    # var — atlanir, hedefe chmod sizmasi olmaz
    kurban = tmp_path / "gizli"
    kurban.write_text("x")
    os.chmod(kurban, 0o644)
    (agac / "data" / "sahte.log").symlink_to(kurban)
    _harden(mod, agac)
    assert _mode(kurban) == 0o644


def test_kok_dizin_modu_sabitlenir(mod, agac):
    # SEC-01 (2026-08-08): canli kok 777 idi — dunyaya yazilabilir bir kokte
    # symlink takasi deploy hesabi OLMADAN da kurulabilir. Elle duzeltme
    # yeni kurulumda kaybolmasin diye mod her kosumda zorlanir.
    os.chmod(agac, 0o777)  # noqa: S103 - duzeltilecegi kanitlanan bilincli kotu hal
    _harden(mod, agac)
    assert _mode(agac) == 0o755
