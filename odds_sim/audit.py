"""Append-only, HMAC chained security audit log for panel mutations."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import DB_PATH


DEFAULT_LOG_PATH = DB_PATH.parent / "security_audit.jsonl"
MAX_LOG_BYTES = 20 * 1024 * 1024
SENSITIVE_KEY = re.compile(r"(secret|token|password|cookie|api.?key|authorization)", re.I)


class AuditError(RuntimeError):
    pass


def _key() -> bytes:
    value = os.environ.get("AUDIT_LOG_HMAC_KEY", "").encode("utf-8")
    if len(value) < 32:
        raise AuditError("AUDIT_LOG_HMAC_KEY en az 32 bayt olmali; mutasyon reddedildi.")
    return value


def _sanitize(value: Any, key: str = "") -> Any:
    if SENSITIVE_KEY.search(key):
        return "<redacted>"
    if isinstance(value, dict):
        return {str(k)[:100]: _sanitize(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize(v) for v in value[:100]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value[:500] if isinstance(value, str) else value
    return repr(value)[:500]


def _canonical(event: dict[str, Any]) -> bytes:
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _path(path: Path | None, *, yazma: bool = False) -> Path:
    # `path or ...` yerine acik None kontrolu: DAVRANIS AYNIDIR (Path'in
    # __bool__/__len__'i yoktur, yani her Path ornegi dogrudur), degisen
    # yalniz mypy'nin `or` sag operandini asiri-yukleme baglamini kaybederek
    # `str | Path | None` cikarmasi — `os.environ.get(k, DEFAULT_LOG_PATH)`
    # tek basina `str | Path` doner ve DEFAULT_LOG_PATH bir Path'tir, yani
    # None asla olusamaz (yanlis pozitif, calisma zamani hatasi degil).
    result = Path(path if path is not None
                  else os.environ.get("AUDIT_LOG_PATH", DEFAULT_LOG_PATH))
    result.parent.mkdir(parents=True, exist_ok=True)
    try:
        result.parent.chmod(0o700)
    except OSError:
        pass
    if result.is_symlink():
        raise AuditError("Audit gunlugu symlink olamaz.")
    if result.exists():
        mode = stat.S_IMODE(result.stat().st_mode)
        # Windows chmod, ACL modelini POSIX mode bitlerine birebir yansitmaz;
        # uretim Linux'ta bu kontrol fail-closed uygulanir.
        if os.name != "nt" and mode & 0o077:
            raise AuditError("Audit gunlugu grup/diger kullanicilara acik; mutasyon reddedildi.")
        # Boyut kapisi YALNIZ yazma yolunda. Okuma yolunda da uygulanmasi,
        # 20 MB'i asan bir defterde verify_chain'i (salt-okur denetim) VE
        # rotate_key'i (mesajin onerdigi TEK arsivleme yolu) da kapatiyordu —
        # kontrolun kendini kilitlemesi sinifi (2026-08-01 denetimi).
        if yazma and result.stat().st_size > MAX_LOG_BYTES:
            raise AuditError("Audit gunlugu boyut sinirini asti; arsivlenmeden mutasyon yapilamaz.")
    return result


def _anchor_path(log_path: Path) -> Path:
    return log_path.with_name(log_path.name + ".anchor")


def _read_anchor(log_path: Path) -> tuple[str, int] | None:
    anchor = _anchor_path(log_path)
    if anchor.is_symlink():
        raise AuditError("Audit capasi symlink olamaz.")
    if not anchor.exists():
        return None
    try:
        data = json.loads(anchor.read_text(encoding="utf-8"))
        return str(data["hmac"]), int(data["count"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise AuditError("Audit capasi okunamiyor; mutasyon reddedildi.") from exc


def _write_anchor(log_path: Path, final_hmac: str, count: int) -> None:
    """Zincirin UCUNU ayri bir dosyaya muhurler.

    Neden: HMAC zinciri yalniz SATIR ICI degisikligi yakalar — son N satiri
    kesmek ya da dosyayi tamamen silmek dogrulamayi GECIYORDU (olculdu,
    2026-08-01). Capa ile artik uzunluk ve son HMAC de karsilastiriliyor.
    SINIR (durustce): her IKI dosyaya da yazabilen bir saldirgan ikisini
    birden tutarli sekilde yeniden yazabilir; capa, kismi/dikkatsiz
    mudahaleyi ve kazara kaybi yakalar, kok yetkili silmeyi degil.
    """
    anchor = _anchor_path(log_path)
    # uuid SART (operations._write_state ile ayni kalip): yalniz PID iceren ad
    # bayat bir tmp dosyasiyla carpisip O_EXCL'de FileExistsError veriyordu ve
    # eski `finally` bizim YARATMADIGIMIZ dosyayi siliyordu (2026-08-01).
    tmp = anchor.with_name(f".{anchor.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    payload = json.dumps({"hmac": final_hmac, "count": count},
                         sort_keys=True, separators=(",", ":"))
    try:
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except OSError as exc:
        raise AuditError("Audit capasi yazilamadi.") from exc
    try:  # temizlik YALNIZ dosyayi biz yarattiysak calisir
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, anchor)
    except OSError as exc:
        raise AuditError("Audit capasi yazilamadi.") from exc
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def chain_state(path: Path | None = None,
                key: bytes | None = None) -> tuple[Path, str, int]:
    """(gunluk yolu, son HMAC, satir sayisi) — zinciri ve capayi dogrular."""
    log_path = _path(path)
    key = key or _key()
    previous = "0" * 64
    sayac = 0
    if log_path.exists():
        with log_path.open("r", encoding="utf-8") as stream:
            for number, line in enumerate(stream, start=1):
                try:
                    event = json.loads(line)
                    claimed = event.pop("hmac")
                except (json.JSONDecodeError, KeyError, AttributeError) as exc:
                    raise AuditError(f"Audit zinciri bozuk (satir {number}).") from exc
                if event.get("previous_hmac") != previous:
                    raise AuditError(f"Audit zinciri kopuk (satir {number}).")
                actual = hmac.new(key, _canonical(event), hashlib.sha256).hexdigest()
                if not hmac.compare_digest(str(claimed), actual):
                    raise AuditError(
                        f"Audit HMAC dogrulamasi basarisiz (satir {number}).")
                previous = actual
                sayac = number
    capa = _read_anchor(log_path)
    if capa is not None:
        beklenen_hmac, beklenen_sayac = capa
        if sayac < beklenen_sayac:
            raise AuditError(
                f"Audit gunlugu KISALTILMIS: capa {beklenen_sayac} satir "
                f"diyor, dosyada {sayac} satir var.")
        if sayac == beklenen_sayac and not hmac.compare_digest(previous, beklenen_hmac):
            raise AuditError("Audit capasi son HMAC ile uyusmuyor.")
        # Capa gunlukten SONRA yazildigi icin mesru gecikme TAM OLARAK 1
        # satirdir. Daha fazla geride kalmis capa, altina inmeyen budamayi
        # sessizce serbest birakiyordu (olculdu: capa count=1 iken 5->2
        # budama GECIYORDU, 2026-08-01 denetimi).
        if sayac > beklenen_sayac + 1:
            raise AuditError(
                f"Audit capasi BAYAT: {beklenen_sayac} satir diyor, dosyada "
                f"{sayac} satir var (mesru fark en fazla 1).")
    return log_path, previous, sayac


def verify_chain(path: Path | None = None) -> str:
    """Verify the complete chain and return the final HMAC (or 64 zeros)."""
    return chain_state(path)[1]


def ensure_ready(path: Path | None = None) -> None:
    verify_chain(path)


def rotate_key(new_key: str, path: Path | None = None) -> Path:
    """Zinciri ESKI anahtarla dogrular, arsivler ve YENI anahtarla devam eder.

    Neden gerekli: _key() her cagrida ortamdan okunur ve verify_chain her
    mutasyonun onunde kosar. Anahtar dondurulunce eski satirlar
    dogrulanamiyor, dolayisiyla TUM panel mutasyonlari kalici olarak
    kilitleniyordu ve tek 'cozum' kanit defterini silmekti — yani kontrolun
    kendisi onu yok etmeye zorluyordu (2026-08-01 bulgusu).

    Arsiv dosyasi SILINMEZ: yeni zincirin ilk kaydi arsivin son HMAC'ini ve
    SHA-256'sini tasir, boylece kesintisiz iz korunur. Cagiran, donusten
    SONRA .env'deki AUDIT_LOG_HMAC_KEY'i yeni degerle guncellemelidir.
    Arsivin dondurulen ADI dondurulur.
    """
    from . import joblock

    yeni = new_key.encode("utf-8")
    if len(yeni) < 32:
        raise AuditError("Yeni AUDIT_LOG_HMAC_KEY en az 32 bayt olmali.")
    # Panel mutasyonlariyla ayni kilit altinda: aksi halde chain_state ile
    # arsivleme arasina giren bir kayit, arsivin gercek icerigiyle
    # archived_events/archived_final_hmac degerlerini uyusmaz birakirdi.
    kilit = joblock.acquire("mutation")
    if kilit is None:
        raise AuditError("Baska bir mutasyon aktif; rotasyon yapilmadi.")
    try:
        return _rotate_locked(yeni, path)
    finally:
        kilit.release()


def _rotate_locked(yeni: bytes, path: Path | None) -> Path:
    log_path, son_hmac, sayac = chain_state(path)   # eski anahtarla TAM dogrulama
    if not log_path.exists():
        raise AuditError("Donusturulecek audit gunlugu yok.")
    if hmac.compare_digest(yeni, _key()):
        raise AuditError("Yeni anahtar mevcut anahtarla ayni.")

    arsiv = log_path.with_name(f"{log_path.stem}.{son_hmac[:16]}.jsonl")
    if arsiv.exists():
        raise AuditError(f"Arsiv zaten var: {arsiv.name}")
    ozet = hashlib.sha256(log_path.read_bytes()).hexdigest()
    # SIRA KRITIK: capa ONCE silinir. Ters sirada (once arsivle, sonra capayi
    # sil) arada bir kesinti 'gunluk YOK + capa N satir diyor' halini birakir;
    # o halde verify_chain, append_event VE rotate_key'in kendisi de ayni
    # KISALTILMIS hatasini verir — sistem kurtarilamaz sekilde kilitlenirdi
    # (kosturularak dogrulandi, 2026-08-01 denetimi). Bu sirada yarim kalan
    # hal 'capa yok + gunluk var' olur; capa yoklugu zaten hosgorulen taraftir.
    capa = _anchor_path(log_path)
    if capa.exists():
        capa.unlink()
    os.replace(log_path, arsiv)
    try:
        arsiv.chmod(0o400)
    except OSError:
        pass

    append_event(
        actor="operator",
        action="audit_key_rotated",
        outcome="succeeded",
        request_id=son_hmac[:32],
        details={"archive": arsiv.name, "archive_sha256": ozet,
                 "archived_events": sayac, "archived_final_hmac": son_hmac},
        path=path,
        key=yeni,
    )
    return arsiv


def verify_archives(path: Path | None = None) -> list[dict]:
    """Rotasyon arsivlerini zincirdeki KAYITLA karsilastirir.

    rotate_key her arsivin adini ve SHA-256'sini yeni zincirin ilk kaydina
    yaziyordu ama hicbir kod bunu OKUMUYORDU — 'kesintisiz iz' iddiasinin
    dayanagi denetlenmemis kaliyordu (2026-08-01 denetimi). Doner: her arsiv
    icin {'archive', 'durum'} (durum: tamam / eksik / ozet-uyusmuyor / symlink).
    """
    log_path = _path(path)
    sonuc: list[dict] = []
    if not log_path.exists():
        return sonuc
    # HMAC anahtari GEREKMEZ: burada zincirin gecerliligi degil, arsiv
    # dosyasinin kayitli ozetle ayni olup olmadigi denetleniyor. Zincir
    # dogrulamasi chain_state'in isidir.
    with log_path.open("r", encoding="utf-8") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("action") != "audit_key_rotated":
                continue
            ayrinti = event.get("details") or {}
            ad = str(ayrinti.get("archive", ""))
            beklenen = str(ayrinti.get("archive_sha256", ""))
            hedef = log_path.with_name(ad) if ad else None
            if not ad or hedef is None or not hedef.exists():
                sonuc.append({"archive": ad, "durum": "eksik"})
                continue
            if hedef.is_symlink():
                sonuc.append({"archive": ad, "durum": "symlink"})
                continue
            gercek = hashlib.sha256(hedef.read_bytes()).hexdigest()
            sonuc.append({
                "archive": ad,
                "durum": "tamam" if hmac.compare_digest(gercek, beklenen)
                         else "ozet-uyusmuyor"})
    return sonuc


def health(path: Path | None = None) -> dict:
    """Denetim defterinin sagligi (monitor/readiness icin, salt-okur).

    Capa YOKLUGU burada gorunur hale gelir: chain_state onu bilincli olarak
    hosgoruyor (kaza kilitlemesin) ama sessiz kalmasi 'durust kapi' ilkesine
    aykiriydi.
    """
    log_path = _path(path)
    durum: dict = {"gunluk_var": log_path.exists(),
                   "capa_var": _anchor_path(log_path).exists(),
                   "zincir": "bos", "arsivler": []}
    try:
        _, _, sayac = chain_state(path)
        durum["zincir"] = "tamam" if sayac else "bos"
        durum["satir"] = sayac
        durum["arsivler"] = verify_archives(path)
    except AuditError as exc:
        durum["zincir"] = f"HATA: {exc}"
    return durum


def append_event(
    *,
    actor: str,
    action: str,
    outcome: str,
    request_id: str,
    details: dict[str, Any] | None = None,
    path: Path | None = None,
    key: bytes | None = None,
) -> None:
    key = key or _key()
    _path(path, yazma=True)   # boyut kapisi YALNIZ yazma yolunda
    log_path, previous, sayac = chain_state(path, key=key)
    event: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "actor": actor[:254],
        "action": action[:100],
        "outcome": outcome[:30],
        "request_id": request_id[:100],
        "details": _sanitize(details or {}),
        "previous_hmac": previous,
    }
    event["hmac"] = hmac.new(key, _canonical(event), hashlib.sha256).hexdigest()
    flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY
    fd = os.open(log_path, flags, 0o600)
    try:
        os.write(fd, (_canonical(event) + b"\n"))
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        log_path.chmod(0o600)
    except OSError:
        pass
    # Capa gunlukten SONRA yazilir: arada cokme olursa capa bir satir geride
    # kalir (sayac < beklenen degil, sayac > beklenen) ve dogrulama gecer —
    # yani kaza sistemi kilitlemez, yalniz KISALTMA yakalanir.
    _write_anchor(log_path, event["hmac"], sayac + 1)
