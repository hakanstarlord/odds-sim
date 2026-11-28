#!/usr/bin/env python3
"""SEC-01 kapanis kaniti: odds-secure-paths'e karsi symlink/hardlink
saldirilarini SANDBOX agacta dener — hepsi REDDEDILMELI, kurban dosyalara
dokunulmamali. SUNUCUDA ROOT ile kosulur (chown icin); Codex kabul olcutu
"deploy kullanicisi yaris testinde hicbir ayricalikli hedefi
etkileyememeli"nin dogrudan karsiligidir.

Kullanim (oturum):
  sudo python3 deploy/bin/sec01_saldiri_testi.py            # sandbox suiti
  sudo python3 deploy/bin/sec01_saldiri_testi.py --gercek   # + kurulu
      /usr/local/sbin/odds-secure-paths'i GERCEK agacta kosar (mutlu yol)

Cikti: her senaryo icin PASS/FAIL; herhangi bir FAIL -> cikis kodu 1.
"""
from __future__ import annotations

import grp
import importlib.util
import os
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

BURASI = Path(__file__).resolve().parent
HELPER = BURASI / "odds-secure-paths"
KURULU = "/usr/local/sbin/odds-secure-paths"

# Betik ROOT ile ve genellikle SALT-OKUR release icinde kosar. Asagidaki
# importlib yuklemesi helper'in yanina __pycache__ yazarsa release'in
# degismezligi bozulur ve BIR SONRAKI DAGITIM "release degistirilebilir
# durumda" diye reddedilir — 2026-08-08 oturumunda bizzat yasandi.
sys.dont_write_bytecode = True

hatalar: list[str] = []


def _sonuc(ad: str, kosul: bool, detay: str = "") -> None:
    durum = "PASS" if kosul else "FAIL"
    print(f"  [{durum}] {ad}" + (f" — {detay}" if detay and not kosul else ""))
    if not kosul:
        hatalar.append(ad)


def _modul():
    loader = SourceFileLoader("odds_secure_paths", str(HELPER))
    spec = importlib.util.spec_from_loader("odds_secure_paths", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _agac_kur(kok: Path) -> None:
    (kok / ".env").write_text("SIR=1\n")
    (kok / ".streamlit").mkdir()
    (kok / ".streamlit" / "secrets.toml").write_text("[oidc]\n")
    (kok / "data").mkdir()
    (kok / "data" / "odds_sim.db").write_text("db")
    (kok / "data" / "daily.log").write_text("log")
    # 2026-08-26: data/ kurali BEYAZ LISTE olmaktan cikip fail-closed'a
    # cevrildi (birinci seviyedeki HER dosya sertlestirilir). Dolayisiyla
    # "dokunulmadi" kontrolu artik AD kalibina degil SINIRA dayanmali:
    # derinlik-2 dosyasi ve kok dizindeki deploy dosyalari kapsam disidir.
    (kok / "data" / "roi_results.csv").write_text("kanit-defteri")
    (kok / "data" / "alt").mkdir()
    veri_disi = kok / "data" / "alt" / "ic.csv"
    veri_disi.write_text("derinlik-2")
    # umask'tan bagimsiz BILINEN taban: "dokunulmadi" olcumu bunun
    # degismedigini kanitlar (root umask'i 077 ise dosya 0600 dogar ve
    # "!= 0600" olcumu sahte FAIL verirdi — staging bulgusu 2026-08-08)
    os.chmod(veri_disi, 0o644)
    (kok / ".env.bak-eski").write_text("SIR=eski")
    os.chmod(kok / ".env.bak-eski", 0o644)


def main() -> int:
    if os.geteuid() != 0:
        print("HATA: root ile kosun (chown senaryolari icin)", file=sys.stderr)
        return 2
    mod = _modul()
    uid = pwd.getpwnam(mod.SERVICE_USER).pw_uid
    gid = grp.getgrnam(mod.SERVICE_GROUP).gr_gid

    print("== on kosul ==")
    korumali = Path("/proc/sys/fs/protected_hardlinks").read_text().strip()
    _sonuc("fs.protected_hardlinks=1 (deploy yabanci dosyaya hardlink kuramaz)",
           korumali == "1", f"deger={korumali}")

    tmp = Path(tempfile.mkdtemp(prefix="sec01_"))
    try:
        kurban_dizin = tmp / "kurban"
        kurban_dizin.mkdir()
        kurban = kurban_dizin / "gizli"
        kurban.write_text("dokunulmamali")
        os.chmod(kurban, 0o644)
        kurban_st = kurban.stat()
        kdizin_st = kurban_dizin.stat()

        def kurban_degismedi() -> bool:
            s, d = kurban.stat(), kurban_dizin.stat()
            return (s.st_uid == kurban_st.st_uid and s.st_gid == kurban_st.st_gid
                    and stat.S_IMODE(s.st_mode) == stat.S_IMODE(kurban_st.st_mode)
                    and d.st_uid == kdizin_st.st_uid
                    and stat.S_IMODE(d.st_mode) == stat.S_IMODE(kdizin_st.st_mode))

        print("== sandbox: mutlu yol ==")
        agac = tmp / "a_mutlu"
        agac.mkdir()
        _agac_kur(agac)
        mod.harden(str(agac), service_uid=uid, service_gid=gid)
        env_st = (agac / ".env").stat()
        data_st = (agac / "data").stat()
        db_st = (agac / "data" / "odds_sim.db").stat()
        _sonuc(".env root:servis 0640",
               env_st.st_uid == 0 and env_st.st_gid == gid
               and stat.S_IMODE(env_st.st_mode) == 0o640)
        _sonuc("data servis:servis 0700",
               data_st.st_uid == uid and stat.S_IMODE(data_st.st_mode) == 0o700)
        _sonuc("data/odds_sim.db servis 0600",
               db_st.st_uid == uid and stat.S_IMODE(db_st.st_mode) == 0o600)
        _sonuc("data/roi_results.csv servis 0600 (fail-closed kapsam)",
               stat.S_IMODE((agac / "data" / "roi_results.csv").stat().st_mode)
               == 0o600)
        bak_st = (agac / ".env.bak-eski").stat()
        _sonuc(".env.bak-* root:servis 0640",
               bak_st.st_uid == 0 and bak_st.st_gid == gid
               and stat.S_IMODE(bak_st.st_mode) == 0o640)
        _sonuc("derinlik-2 dosyaya dokunulmadi",
               stat.S_IMODE((agac / "data" / "alt" / "ic.csv").stat().st_mode)
               == 0o644)

        def saldiri(ad: str, kur) -> None:
            agac = tmp / f"s_{ad}"
            agac.mkdir()
            _agac_kur(agac)
            kur(agac)
            try:
                mod.harden(str(agac), service_uid=uid, service_gid=gid)
                _sonuc(f"{ad}: reddedildi", False, "harden HATASIZ dondu!")
            except mod.SecurePathError:
                _sonuc(f"{ad}: reddedildi", True)
            _sonuc(f"{ad}: kurban dokunulmadi", kurban_degismedi())

        print("== sandbox: saldirilar ==")

        def _data_symlink(a: Path) -> None:
            shutil.rmtree(a / "data")
            (a / "data").symlink_to(kurban_dizin, target_is_directory=True)

        def _env_symlink(a: Path) -> None:
            (a / ".env").unlink()
            (a / ".env").symlink_to(kurban)

        def _streamlit_symlink(a: Path) -> None:
            shutil.rmtree(a / ".streamlit")
            (a / ".streamlit").symlink_to(kurban_dizin,
                                          target_is_directory=True)

        def _env_hardlink(a: Path) -> None:
            (a / ".env").unlink()
            os.link(kurban, a / ".env")

        def _data_ici_symlink(a: Path) -> None:
            # dizin gecerli ama ICINDE veri-adli symlink var: -type f
            # esdegeri (is_file follow_symlinks=False) atlamali, chmod
            # hedefe sizmamali
            (a / "data" / "sahte.log").symlink_to(kurban)

        saldiri("data_dizini_symlink", _data_symlink)
        saldiri("env_dosyasi_symlink", _env_symlink)
        saldiri("streamlit_bilesen_symlink", _streamlit_symlink)
        saldiri("env_hardlink", _env_hardlink)

        # data icindeki symlink SESSIZCE atlanir (bash -type f ile ayni):
        agac2 = tmp / "s_data_ici"
        agac2.mkdir()
        _agac_kur(agac2)
        _data_ici_symlink(agac2)
        mod.harden(str(agac2), service_uid=uid, service_gid=gid)
        _sonuc("data icindeki symlink atlandi, kurban dokunulmadi",
               kurban_degismedi())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if "--gercek" in sys.argv[1:]:
        print("== gercek agac: kurulu yardimci ==")
        r = subprocess.run([KURULU], capture_output=True, text=True)  # noqa: S603 - sabit yol, oturum kaniti
        _sonuc("kurulu yardimci gercek agacta 'tamam' dedi",
               r.returncode == 0 and "tamam" in r.stdout,
               f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")

    print()
    if hatalar:
        print(f"SONUC: {len(hatalar)} FAIL — SEC-01 KAPANMADI: {hatalar}")
        return 1
    print("SONUC: tum senaryolar PASS — symlink/hardlink saldirilari "
          "reddediliyor, kurbanlara dokunulmadi (SEC-01 kapanis kaniti)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
