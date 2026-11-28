"""Y-11 is kilidi: cron kosumlari ust uste binmesin (cekisme testleri).

3. tur OPS-05 (2026-08-08): kilit CEKIRDEK kilididir (flock / Windows bayt
kilidi) — sahiplik acik fd'de, surec olunce kendiliginden duser; dosya
kalicidir, devralma yoktur. Cok surecli testler GERCEK alt sureclerle
kosar (tek surecli son-durum, kilit yarisinin kaniti sayilmaz — 3. tur
yontem notu). Testler agsiz ve tmp_path'lidir.
"""

import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from odds_sim import joblock

_KOK = Path(__file__).resolve().parents[1]


def test_acquire_release_dongusu(tmp_path):
    lock = joblock.acquire("is", lock_dir=tmp_path)
    assert lock is not None
    assert (tmp_path / "is.kilit").exists()
    lock.release()
    # dosya KALICIDIR (flock deseni: silme inode yarisi acar) ama kilit
    # serbesttir — yeniden edinilebilir
    assert (tmp_path / "is.kilit").exists()
    assert joblock.active("is", lock_dir=tmp_path) is False
    lock.release()  # cift release zararsiz
    tekrar = joblock.acquire("is", lock_dir=tmp_path)
    assert tekrar is not None
    tekrar.release()


def test_kilit_doluyken_ikinci_kosum_alamaz(tmp_path):
    lock = joblock.acquire("is", lock_dir=tmp_path)
    assert joblock.acquire("is", lock_dir=tmp_path) is None  # sahibi canli (biz)
    lock.release()
    assert joblock.acquire("is", lock_dir=tmp_path) is not None


def test_stale_warning_esigi():
    # Devralma YOK (3. tur karari): yas tavani yalniz uyari uretir.
    # Cokme cekirdekce serbest kalir; asili canli kosum raporlanir.
    from datetime import datetime, timedelta, timezone

    taze = {"pid": 1, "started_at": datetime.now(timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert joblock.stale_warning(taze) is None
    eski = {"pid": 1, "started_at": (datetime.now(timezone.utc)
            - timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert "asili kosum" in joblock.stale_warning(eski)
    assert joblock.stale_warning(None) is None
    assert joblock.stale_warning({"started_at": "bozuk"}) is None


def test_bozuk_veya_artik_dosya_edinmeyi_engellemez(tmp_path):
    # Icerik yalniz BILGIDIR: kimse cekirdek kilidini tutmuyorsa bozuk/eski
    # dosya edinmeyi engellemez; edinim metadata'yi tazeler
    p = tmp_path / "is.kilit"
    p.write_text("{bozuk json", encoding="utf-8")
    lock = joblock.acquire("is", lock_dir=tmp_path)
    assert lock is not None
    info = json.loads(p.read_text(encoding="utf-8"))
    assert info["pid"] == os.getpid()
    lock.release()


def test_edinim_sonrasi_metadata_tam_ve_artik_dosya_yok(tmp_path):
    lock = joblock.acquire("is", lock_dir=tmp_path)
    info = json.loads((tmp_path / "is.kilit").read_text(encoding="utf-8"))
    assert info["pid"] == os.getpid() and info["started_at"]
    # eski protokolun gecici/devralma artiklari olusmaz
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob("*.devral")) == []
    lock.release()


# ---- cok surecli cekirdek-kilit testleri (3. tur kabul olcutu) -------------

_TUTUCU = r"""
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from odds_sim import joblock
d = Path(sys.argv[2])
lock = joblock.acquire("is", lock_dir=d)
print("ACQ" if lock else "MISS", flush=True)
if lock:
    while not (d / "birak").exists():
        time.sleep(0.05)
    lock.release()
    print("REL", flush=True)
"""


def _tutucu_baslat(tmp_path):
    return subprocess.Popen(
        [sys.executable, "-c", _TUTUCU, str(_KOK), str(tmp_path)],
        stdout=subprocess.PIPE, text=True, bufsize=1, cwd=str(_KOK))


def test_cokmus_surecin_kilidi_kendiliginden_duser(tmp_path):
    # Cekirdek kilidinin ANA vaadi: sahip surec OLUNCE kilit serbest kalir
    # (eski dosya protokolunde bu, PID/yas sezgileriyle taklit ediliyordu
    # ve devralma yarislari uretiyordu)
    proc = _tutucu_baslat(tmp_path)
    try:
        assert proc.stdout.readline().strip() == "ACQ"
        assert joblock.acquire("is", lock_dir=tmp_path) is None  # cocuk tutuyor
        assert joblock.active("is", lock_dir=tmp_path) is True
        proc.kill()                      # cokme: release HIC kosmaz
        proc.wait(timeout=10)
        son = time.monotonic() + 10
        lock = None
        while lock is None and time.monotonic() < son:
            lock = joblock.acquire("is", lock_dir=tmp_path)
        assert lock is not None, "cokmus surecin kilidi serbest kalmadi"
        lock.release()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


_YARISCI = r"""
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from odds_sim import joblock
d = Path(sys.argv[2])
print("READY", flush=True)
while not (d / "go").exists():
    time.sleep(0.01)
lock = joblock.acquire("is", lock_dir=d)
print("ACQ" if lock else "MISS", flush=True)
if lock:
    while not (d / "birak").exists():
        time.sleep(0.05)
    lock.release()
"""


def test_uc_surecli_cekisme_tek_kazanan(tmp_path):
    # 3. tur kabul olcutu: uc AYRI surec ayni anda (go bariyeriyle) edinmeyi
    # dener — kazanan tuttugu surece digerleri MISS almali
    procs = [subprocess.Popen(
        [sys.executable, "-c", _YARISCI, str(_KOK), str(tmp_path)],
        stdout=subprocess.PIPE, text=True, bufsize=1, cwd=str(_KOK))
        for _ in range(3)]
    try:
        for p in procs:
            assert p.stdout.readline().strip() == "READY"
        (tmp_path / "go").write_text("")          # bariyer acilir
        sonuclar = [p.stdout.readline().strip() for p in procs]
        assert sorted(sonuclar) == ["ACQ", "MISS", "MISS"], sonuclar
        assert joblock.active("is", lock_dir=tmp_path) is True
        (tmp_path / "birak").write_text("")       # kazanan birakir
        for p in procs:
            p.wait(timeout=10)
        assert joblock.active("is", lock_dir=tmp_path) is False
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=10)


def test_active_dongusu(tmp_path):
    assert joblock.active("is", lock_dir=tmp_path) is False
    lock = joblock.acquire("is", lock_dir=tmp_path)
    assert joblock.active("is", lock_dir=tmp_path) is True
    lock.release()
    assert joblock.active("is", lock_dir=tmp_path) is False


def test_guard_kosar_ve_kilidi_birakir(tmp_path, monkeypatch):
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    calls = []

    @joblock.guard("gunluk")
    def komut(args):
        calls.append(args)
        # kosum sirasinda kilit dosyasi tutulmali
        assert joblock.active("gunluk", lock_dir=tmp_path)
        return "ok"

    assert komut(1) == "ok"
    assert calls == [1]
    assert not joblock.active("gunluk", lock_dir=tmp_path)


def test_guard_doluysa_atlar_ve_mesaj_yazar(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    calls = []

    @joblock.guard("gunluk")
    def komut(args):
        calls.append(args)

    lock = joblock.acquire("gunluk", lock_dir=tmp_path)
    assert komut(2) is None
    assert calls == []  # komut HIC kosmadi
    out = capsys.readouterr().out
    assert "atlandi" in out and str(os.getpid()) in out  # sessiz atlama yok
    lock.release()


def test_guard_skip_if_active(tmp_path, monkeypatch, capsys):
    # fetch-closing daily AKTIFKEN atlar (cifte kota korumasi)
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)

    @joblock.guard("kapanis", skip_if_active=("gunluk",))
    def komut(args):
        return "kostu"

    daily = joblock.acquire("gunluk", lock_dir=tmp_path)
    assert komut(0) is None
    assert "gunluk" in capsys.readouterr().out
    daily.release()
    assert komut(0) == "kostu"


def test_guard_hata_yolunda_kilidi_birakir(tmp_path, monkeypatch):
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)

    @joblock.guard("gunluk")
    def patlar(args):
        raise RuntimeError("kirildi")

    with pytest.raises(RuntimeError):
        patlar(0)
    assert not joblock.active("gunluk", lock_dir=tmp_path)


def test_guard_ortak_mutex_panel_ve_cli_yarisini_engeller(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    calls = []

    @joblock.guard("cli-yazma", mutex="mutation")
    def komut():
        calls.append(1)

    panel = joblock.acquire("mutation", lock_dir=tmp_path)
    assert panel is not None
    try:
        assert komut() is None
        assert not calls
        assert "ortak is kilidi" in capsys.readouterr().out
    finally:
        panel.release()
    komut()
    assert calls == [1]


def test_guard_mutex_icin_sinirli_bekler_sonra_kosar(tmp_path, monkeypatch):
    # 2026-08-01: beklemesiz mutex, 09:00'a denk gelen KISA bir panel islemi
    # yuzunden gunluk rutini KOMPLE atlatiyordu (kanit defteri bir gun kaybi).
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    panel = joblock.acquire("mutation", lock_dir=tmp_path)
    assert panel is not None
    kosum = []

    def sahte_uyku(_s):
        if panel.path.exists():       # ilk uykuda panel islemi biter
            panel.release()

    monkeypatch.setattr(joblock.time, "sleep", sahte_uyku)

    @joblock.guard("gunluk", mutex="mutation", mutex_wait_seconds=30)
    def komut():
        kosum.append(1)

    komut()
    assert kosum == [1], "mutex serbest kalmasina ragmen kosum atlandi"


def test_guard_kendi_kilidi_doluyken_mutex_beklemez(tmp_path, monkeypatch, capsys):
    # REGRESYON KILIDI (2026-08-01 denetimi): mutex beklemesi kendi is
    # kilidinden ONCE alininca 'elle + cron ayni anda daily' vakasi
    # ATLANMIYOR, SIRAYA giriyordu — birinci kosum bitince ikincisi rutini
    # bastan sona TEKRAR kosuyor ve kotayi ikinci kez yakiyordu.
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    uyku = []
    monkeypatch.setattr(joblock.time, "sleep", lambda s: uyku.append(s))
    kosum = []

    @joblock.guard("gunluk", mutex="mutation", mutex_wait_seconds=900)
    def komut():
        kosum.append(1)

    birinci = joblock.acquire("gunluk", lock_dir=tmp_path)   # kosan daily
    assert birinci is not None
    try:
        assert komut() is None
        assert not kosum, "ikinci daily siraya girip kostu"
        # acquire'in 50 ms'lik probe yeniden-denemesi MUAF: yakalanan
        # regresyon mutex POLL beklemesidir (2 sn'lik adimlar)
        assert [s for s in uyku if s > 0.1] == [], \
            "kendi kilidi doluyken mutex beklendi"
        assert "baska bir 'gunluk' kosumu aktif" in capsys.readouterr().out
    finally:
        birinci.release()


def test_guard_mutex_suresi_dolunca_atlar(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    panel = joblock.acquire("mutation", lock_dir=tmp_path)
    monkeypatch.setattr(joblock.time, "sleep", lambda _s: None)
    kosum = []

    @joblock.guard("gunluk", mutex="mutation", mutex_wait_seconds=4)
    def komut():
        kosum.append(1)

    try:
        assert komut() is None and not kosum
        assert "sn beklendi" in capsys.readouterr().out
        # Atlama KALICI deftere yazilmali: cron exit 0 donduyor, stdout tek
        # iz olursa "bugun daily kosmadi" hicbir yerde gorunmuyordu.
        atlanan = joblock.son_atlamalar(lock_dir=tmp_path)
        assert [ad for _, ad in atlanan] == ["gunluk"]
    finally:
        panel.release()


def test_guard_skip_if_active_mutexten_once_bakar(tmp_path, monkeypatch, capsys):
    # daily hem 'daily' hem 'mutation' kilidini tutar. fetch-closing'in
    # NEDENI soyleyen Y-11 mesajini gormesi lazim; mutex once alinsaydi
    # asla gelmeyecek kilidi bosuna bekler ve genel mesaji basardi.
    monkeypatch.setattr(joblock, "LOCK_DIR", tmp_path)
    daily = joblock.acquire("daily", lock_dir=tmp_path)
    mutex = joblock.acquire("mutation", lock_dir=tmp_path)
    uyku = []
    monkeypatch.setattr(joblock.time, "sleep", lambda s: uyku.append(s))

    @joblock.guard("fetch-closing", skip_if_active=("daily",), mutex="mutation",
                   mutex_wait_seconds=300)
    def komut():
        raise AssertionError("kosmamaliydi")

    try:
        assert komut() is None
        cikti = capsys.readouterr().out
        assert "'daily' kosumu aktif" in cikti and "ortak is kilidi" not in cikti
        assert uyku == [], "mutex bosuna beklendi"
    finally:
        mutex.release()
        daily.release()


def test_retry_locked_sinirli_dener_sonra_yukselir():
    denemeler = []

    def hep_kilitli():
        denemeler.append(1)
        raise sqlite3.OperationalError("database is locked")

    with pytest.raises(sqlite3.OperationalError):
        joblock.retry_locked(hep_kilitli, attempts=3, _sleep=lambda s: None)
    assert len(denemeler) == 3  # sonsuz dongu yok


def test_retry_locked_gecici_kilitte_toparlar():
    durum = {"n": 0}

    def bir_kez_kilitli():
        durum["n"] += 1
        if durum["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return 42

    assert joblock.retry_locked(bir_kez_kilitli, _sleep=lambda s: None) == 42
    assert durum["n"] == 2


def test_retry_locked_baska_hatayi_yeniden_denemez():
    denemeler = []

    def baska_hata():
        denemeler.append(1)
        raise sqlite3.OperationalError("no such table: yok")

    with pytest.raises(sqlite3.OperationalError):
        joblock.retry_locked(baska_hata, _sleep=lambda s: None)
    assert len(denemeler) == 1  # yalniz 'locked' yeniden denenir
