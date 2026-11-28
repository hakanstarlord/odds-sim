"""Is kilidi (job lock) — cron kosumlarinin ust uste binmesini onler (Y-11).

Sunucuda 09:00 daily ve 12-23 arasi */30 fetch-closing ayni veritabanina ve
ayni API kotalarina dokunur. daily'nin xG dilimi 9+ dakika surebilir; asili
kalmis bir kosumun uzerine ikincisi binerse ayni istekler iki kez harcanir
(cifte kota) ve yazmalar cekisir. WAL + 30 sn busy timeout (db.connect)
ISLEM duzeyini korur; bu modul IS duzeyini korur.

Tasarim kararlari:
- Kilit CEKIRDEK kilididir (3. tur OPS-05, 2026-08-08): POSIX'te flock,
  Windows'ta bayt-araligi kilidi — sahiplik ACIK dosya tanimlayicisina
  baglidir, surec olunce kilit kendiliginden duser. Kilit dosyasi
  (data/<ad>.kilit) KALICIDIR ve asla silinmez: silme, "eski inode'da
  kilit / yeni inode'da ikinci sahip" yarisini geri getirirdi. Iceriktecki
  JSON yalniz BILGIDIR (holder/mesajlar) — sahiplik karari degildir.
  Onceki dosya-protokolu iki yarisla dusuruldu: bos-metadata penceresi
  (2. tur) ve devralma/geri-koyma yarisi (3. tur: A'nin gecikmis replace'i
  B'nin taze kilidini kapip C'ninkini ezebiliyordu — deterministik
  yeniden uretildi). Cekirdek kilidinde iki sinif da yapisal olarak yok.
- daily ile fetch-closing AYRI kilit tasir (kendi kendine binme her ikisinde
  de mumkun: elle + cron, ya da 30 dk'yi asan kapanis cekimi). Ek olarak
  fetch-closing daily AKTIFKEN de atlar (skip_if_active): daily zaten oran
  ceker, ust uste binmek yalniz kota yakar.
- Bayat kilit kavrami DEGISTI: olu surecin kilidi cekirdekce zaten
  serbesttir (PID yeniden kullanimi da anlamsizlasir). Yasayan ama ASILI
  kosum BILEREK devralinmaz — asili isin uzerine ikinci is bindirmek tam
  da bu modulun onledigi seydir; STALE_HOURS artik yalniz UYARI esigidir
  (stale_warning), mudahale insana kalir. Sessiz atlama yok: atlanan kosum
  nedenini stdout'a yazar (cron ciktisi data/daily.log'a akar).
"""

import functools
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .db import DB_PATH

LOCK_DIR = DB_PATH.parent
STALE_HOURS = 6.0  # en uzun mesru kosumun (daily ~15 dk) cok ustunde


# Windows bayt kilidi metadata bolgesinin DISINDA bir bayta konur:
# Windows kilitleri ZORUNLUDUR (mandatory) — 0. bayti kilitlemek, holder()
# gibi bilgi okuyucularin read cagrisini da engellerdi. EOF otesi bayt
# kilitlemek Windows'ta gecerlidir; POSIX flock zaten butun-dosya ve
# tavsiyedir (advisory), okumayi etkilemez.
_LOCK_BYTE = 1 << 20


def _kernel_lock_try(fd: int) -> bool:
    """Cekirdek kilidini BLOKLAMADAN dener; basarida True.

    sys.platform kontrolu BILEREK (os.name degil): mypy platform
    daraltmasini bunu taniyarak yapar (Linux CI'da msvcrt dalini
    denetlemeye kalkmasin — _pid_alive'daki windll emsali)."""
    try:
        if sys.platform == "win32":
            import msvcrt
            os.lseek(fd, _LOCK_BYTE, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _kernel_unlock(fd: int) -> None:
    try:
        if sys.platform == "win32":
            import msvcrt
            os.lseek(fd, _LOCK_BYTE, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def _read_info(path: Path) -> dict | None:
    """Kilit dosyasini okur; bozuksa None (bayat sayilir)."""
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        int(info["pid"])
        datetime.strptime(info["started_at"], "%Y-%m-%dT%H:%M:%SZ")
        return info
    except (OSError, ValueError, KeyError, TypeError):
        return None


def stale_warning(info: dict | None,
                  stale_hours: float = STALE_HOURS) -> str | None:
    """Kilit sahibinin yasi tavani asiyorsa uyari metni; yoksa None.

    Devralma YOKTUR (3. tur karari): cokme cekirdekce zaten serbest
    birakilir; yasayan-ama-asili kosumun uzerine ikinci is bindirmek bu
    modulun onledigi seyin ta kendisidir. Tavan asimi yalniz YUKSEK SESLE
    soylenir (guard atlama mesaji + kalici defter), mudahale insana kalir."""
    if not info:
        return None
    try:
        started = datetime.strptime(
            str(info["started_at"]),
            "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None
    age_h = (datetime.now(timezone.utc) - started).total_seconds() / 3600.0
    if age_h <= stale_hours:
        return None
    return (f"DIKKAT: kilit {age_h:.1f} saattir tutuluyor (tavan "
            f"{stale_hours:.0f} sa) — asili kosum olabilir, elle inceleyin.")


class JobLock:
    def __init__(self, path: Path, fd: int):
        self.path = path
        self._fd = fd
        self.acquired = True

    def release(self) -> None:
        if not self.acquired:
            return
        self.acquired = False
        # Dosya SILINMEZ (flock deseninin kurali): silme, baska surecin az
        # once actigi eski inode ile yeni olusan inode'un AYRI kilitler
        # tasimasina yol acardi. Eski protokolun release yarisi da
        # (oku-kontrol-sil penceresi, 3. tur bulgusu) boylece tumden yok.
        _kernel_unlock(self._fd)
        try:
            os.close(self._fd)
        except OSError:
            pass


def _lock_path(name: str, lock_dir=None) -> Path:
    d = Path(lock_dir) if lock_dir is not None else LOCK_DIR
    return d / f"{name}.kilit"


def acquire(name: str, lock_dir=None,
            stale_hours: float = STALE_HOURS) -> JobLock | None:
    """Kilidi almayi dener; basarida JobLock (release() cagrilmali),
    baska kosum aktifse None doner.

    Sahiplik CEKIRDEK kilididir (3. tur OPS-05): dosya O_CREAT ile acilir
    (asla silinmez), flock/bayt-kilidi denenir; tutan surec olunce kilit
    kendiliginden duser. JSON metadata kilit ALINDIKTAN sonra yazilir ve
    yalniz bilgidir — bozuk/eski icerik sahipligi degistiremez, dolayisiyla
    eski protokolun bos-metadata ve devralma yarislari yapisal olarak yok.

    stale_hours sahiplik icin KULLANILMAZ (imza geriye uyumluluk +
    stale_warning esigi): asili canli kosum devralinmaz, raporlanir."""
    path = _lock_path(name, lock_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    # 2 deneme: (a) active() probe'unun mikrosaniyelik sahte-dolu penceresi
    # kisa bir ikinci denemeyle asilir; (b) dosya disaridan silinip yeniden
    # olusursa (gecis donemi/elle mudahale) inode kontrolu yeniden dener.
    # Gercek dolu kilit iki denemede de doludur — karar ~50 ms gecikir.
    for deneme in range(2):
        try:
            fd = os.open(path, flags, 0o600)
        except OSError:
            return None
        if not _kernel_lock_try(fd):
            os.close(fd)
            if deneme == 0:
                time.sleep(0.05)
                continue
            return None
        # kimlik dogrulamasi: kilitledigimiz fd HALA path'teki dosya mi?
        # (biri dosyayi silip yeniden olusturduysa eski inode'u kilitlemis
        # oluruz; yeni gelen yeni inode'u kilitler — iki "sahip". Yeni
        # protokol dosyayi hic silmez; bu kontrol gecis emniyetidir.)
        try:
            ayni = os.stat(path).st_ino == os.fstat(fd).st_ino
        except OSError:
            ayni = False
        if not ayni:
            _kernel_unlock(fd)
            os.close(fd)
            continue
        veri = json.dumps({"pid": os.getpid(),
                           "started_at": datetime.now(timezone.utc)
                           .strftime("%Y-%m-%dT%H:%M:%SZ")}).encode("utf-8")
        try:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, veri)
        except OSError:
            pass  # bilgi yazilamasa da sahiplik cekirdekte — kilit gecerli
        return JobLock(path, fd)
    return None


def holder(name: str, lock_dir=None) -> dict | None:
    """Kilidi tutan kosumun bilgisi (yoksa None) — atlama mesajlari icin."""
    path = _lock_path(name, lock_dir)
    if not path.exists():
        return None
    return _read_info(path)


def active(name: str, lock_dir=None,
           stale_hours: float = STALE_HOURS) -> bool:
    """Kilit su anda CANLI bir kosum tarafindan tutuluyor mu?

    Cekirdek kilidi PROBE edilir: alinabiliyorsa serbesttir (aninda geri
    verilir). Probe mikrosaniyelik EX kilidi tuttugu icin ayni anda kosan
    gercek bir acquire sahte-dolu gorebilir — acquire'in kisa ikinci
    denemesi o pencereyi pratikte kapatir. stale_hours geriye uyumluluk
    icin durur; sahiplik kararina girmez."""
    path = _lock_path(name, lock_dir)
    if not path.exists():
        return False
    try:
        fd = os.open(path, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return False
    try:
        if _kernel_lock_try(fd):
            _kernel_unlock(fd)
            return False
        return True
    finally:
        os.close(fd)


def acquire_wait(name: str, wait_seconds: float, lock_dir=None,
                 poll_seconds: float = 2.0, _sleep=None) -> JobLock | None:
    """acquire()'in SINIRLI BEKLEYEN hali; sure dolunca None doner.

    Neden gerekli: ortak 'mutation' mutex'i panel mutasyonlariyla cron
    isini ayni kilide bagladi. Beklemesiz halde, 08:58'de panelden
    baslatilan kisa bir islem 09:00'i asarsa cron 'daily' kosumu KOMPLE
    atlaniyordu — o gun oran/settlement/tahmin/kupon hic kosmuyor ve cron
    hata dondurmedigi icin uyari da cikmiyordu (2026-08-01 bulgusu).
    """
    lock = acquire(name, lock_dir=lock_dir)
    if lock is not None or wait_seconds <= 0:
        return lock
    # CAGRI aninda cozulur: varsayilan arguman olarak baglanirsa guard()
    # uzerinden gelen cagrilarda monkeypatch etkisiz kalir (ve test paketi
    # gercekten uyur).
    uyu = _sleep or time.sleep
    adim = poll_seconds if poll_seconds > 0 else 2.0   # <=0 mesgul-bekleme yapardi
    kalan = wait_seconds
    while kalan > 0:
        uyu(min(adim, kalan))
        kalan -= adim
        lock = acquire(name, lock_dir=lock_dir)
        if lock is not None:
            return lock
    return None


SKIP_LOG = "atlanan_kosumlar.log"
SKIP_LOG_MAX_BYTES = 512 * 1024


def _atlama_yaz(name: str, mesaj: str, lock_dir=None) -> None:
    """Atlanan kosumu kalici deftere yazar (hata ASLA cagirani kesmez)."""
    try:
        d = Path(lock_dir) if lock_dir is not None else LOCK_DIR
        d.mkdir(parents=True, exist_ok=True)
        yol = d / SKIP_LOG
        if yol.exists() and yol.stat().st_size > SKIP_LOG_MAX_BYTES:
            yol.unlink()          # defter tavani: sinirsiz buyume yok
        damga = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with yol.open("a", encoding="utf-8") as f:
            f.write(f"{damga}\t{name}\t{mesaj}\n")
    except OSError:
        pass


def son_atlamalar(days: int = 7, lock_dir=None) -> list[tuple[str, str]]:
    """Son `days` gunun atlanan kosumlari [(damga, is adi)] — monitor icin."""
    d = Path(lock_dir) if lock_dir is not None else LOCK_DIR
    yol = d / SKIP_LOG
    if not yol.exists():
        return []
    sinir = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    out = []
    try:
        for satir in yol.read_text(encoding="utf-8").splitlines():
            parca = satir.split("\t", 2)
            if len(parca) >= 2 and parca[0] >= sinir:
                out.append((parca[0], parca[1]))
    except OSError:
        return []
    return out


def guard(name: str, skip_if_active: tuple = (), mutex: str | None = None,
          mutex_wait_seconds: float = 0):
    """CLI komutunu is kilidiyle sarar: kilit alinamazsa komut HIC kosmaz,
    nedeni stdout'a yazilir (cron ciktisiyla data/daily.log'da gorunur)."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            # skip_if_active mutex'ten ONCE: 'daily aktifken fetch-closing
            # atlanir' Y-11 kurali bilincli ve bilgilendirici bir erken
            # cikistir. Mutex once alinsaydi cagiran, asla gelmeyecek bir
            # kilidi bosuna bekler ve genel 'ortak is kilidi' mesajini
            # gorurdu (nedeni soylemeyen mesaj).
            for other in skip_if_active:
                if active(other):
                    info = holder(other) or {}
                    uyari = stale_warning(info)
                    print(f"Y-11 is kilidi: '{other}' kosumu aktif "
                          f"(PID {info.get('pid', '?')}, baslangic "
                          f"{info.get('started_at', '?')}) - '{name}' atlandi."
                          + (f" {uyari}" if uyari else ""))
                    return None
            # KENDI is kilidi mutex BEKLEMESINDEN ONCE alinir. Ters sirada
            # 'elle + cron ayni anda daily' vakasi ATLANMIYOR, sadece SIRAYA
            # giriyordu: birinci kosum bitince bekleyen surec mutex'i aliyor
            # ve 'daily' kilidi o an bos oldugu icin rutini bastan sona
            # IKINCI KEZ kosuyordu (10 odds-api istegi + 20 skor kredisi +
            # 85 API-Football istegi bosa). Bu sira ayrica mutex beklerken
            # active('daily') korlugunu da kapatir. Kilitlenme riski yok:
            # 'mutation' kilidini bekleyen tek yer guard'dir, run_mutation
            # beklemesiz acquire eder (dongusel bekleme olusmaz).
            lock = acquire(name)
            if lock is None:
                info = holder(name) or {}
                uyari = stale_warning(info)
                print(f"Y-11 is kilidi: baska bir '{name}' kosumu aktif "
                      f"(PID {info.get('pid', '?')}, baslangic "
                      f"{info.get('started_at', '?')}) - bu kosum atlandi."
                      + (f" {uyari}" if uyari else ""))
                return None
            try:
                mutex_lock = (acquire_wait(mutex, mutex_wait_seconds)
                              if mutex else None)
                if mutex and mutex_lock is None:
                    info = holder(mutex) or {}
                    mesaj = (f"Y-11 ortak is kilidi: '{mutex}' aktif "
                             f"(PID {info.get('pid', '?')}, baslangic "
                             f"{info.get('started_at', '?')}) - '{name}' atlandi "
                             f"({mutex_wait_seconds:.0f} sn beklendi).")
                    print(mesaj)
                    # Cron exit 0 doner; tek iz stdout olursa "bugun daily
                    # kosmadi" hicbir yerde gorunmez. Atlama KALICI deftere
                    # yazilir ve monitor'de raporlanir (2026-08-01 denetimi).
                    _atlama_yaz(name, mesaj)
                    return None
                try:
                    return fn(*args, **kwargs)
                finally:
                    if mutex_lock is not None:
                        mutex_lock.release()
            finally:
                lock.release()
        return wrapper
    return deco


def retry_locked(fn, attempts: int = 3, base_wait: float = 2.0,
                 _sleep=time.sleep):
    """'database is locked' hatasini SINIRLI sayida yeniden dener (Y-11).

    db.connect'in 30 sn busy timeout'u olagan cekismeyi zaten karsilar; bu
    sarmalayici o sureyi asan artik vakalar icindir. Baska OperationalError
    turleri aninda yukselir; attempts sonunda hata oldugu gibi yukselir —
    sonsuz dongu yok.
    """
    for i in range(attempts):
        try:
            return fn()
        except sqlite3.OperationalError as e:
            if "locked" not in str(e).lower() or i == attempts - 1:
                raise
            wait = base_wait * (2 ** i)
            print(f"Veritabani kilitli (deneme {i + 1}/{attempts}), "
                  f"{wait:.0f} sn beklenip yeniden denenecek...")
            _sleep(wait)
