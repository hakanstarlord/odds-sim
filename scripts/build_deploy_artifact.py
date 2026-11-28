"""Build a content-addressed deployment artifact from an immutable source set.

Tracked files come from a clean Git worktree.  The only ignored files allowed
into the artifact are the generated, public UI assets under ``static/``.  Every
file is recorded in an internal SHA-256 manifest; the outer archive hash is
verified independently by the remote deploy script.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_ARTIFACT_BYTES = 300 * 1024 * 1024
WEBUI_DIST = "webui/dist"
WEBUI_STAMP = "webui/.build_stamp.json"
STATIC_RULES = {
    "static/ligler": {".png"},
    "static/takimlar": {".png"},
    "static/fonts": {".css", ".woff2"},
    # Panel v2 SPA'sinin BUILD CIKTISI (ADR-001). Kaynak degil URUN, ama
    # uretime giden sey tam olarak budur. '.map' BILEREK yok (kaynak zaten
    # izleniyor ve artefakta giriyor), '.json' da yok (PWA manifesti
    # '.webmanifest' uzantisiyla gelir). '.webp' Ozet hero'su icin
    # (arastirma/hero_hazirla.py): fotografik gorselde ayni kalitede PNG
    # 36 kat buyuk olculdu (29 KB -> 1.065 KB).
    WEBUI_DIST: {".css", ".html", ".ico", ".js", ".png", ".svg",
                 ".webmanifest", ".webp", ".woff", ".woff2"},
}
DENIED_PARTS = {
    ".git",
    ".claude",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "data",
    # ADR-001: npm zinciri BUILD-TIME'dir; node_modules uretime hicbir
    # kosulda gitmez. Git zaten yok sayiyor — bu, izlenen bir dosya
    # kazayla eklenirse kapinin da tutmasi icin.
    "node_modules",
    "output",
    "raporlar",
    "tmp",
}
DENIED_NAMES = {".env", "secrets.toml"}
DENIED_SECRET_SUFFIXES = {".key", ".p12", ".pem", ".pfx"}


# Sunucuda Linux araclarinin (cron, systemd, bash, sudoers) okudugu metin
# dosyalari: CR ("\r") bu araclar icin KIRICIDIR — cron dosyayi tumden yok
# sayar, bash "bad interpreter" / "\r: command not found" verir. 2026-09-03'te
# canlida yasandi: artefakt Windows calisma agacindan (core.autocrlf=true,
# eol niteligi yok) CRLF'li cron/systemd kopyalari tasidi, root oturumu
# onlari kurdu, cron "Syntax error, this crontab file will be ignored" deyip
# daily/fetch-closing'i 13:14'ten itibaren hic baslatmadi. .gitattributes
# (deploy/** eol=lf) ilk sigortadir; burasi ikincisi ve FAIL-CLOSED: CR
# tasiyan dosya PAKETLENMEZ — eksik artefakt, kirik cron'dan iyidir.
LF_ZORUNLU_PREFIXES = ("deploy/",)
LF_ZORUNLU_SUFFIXES = (".sh",)


def _lf_zorunlu(name: str) -> bool:
    return name.startswith(LF_ZORUNLU_PREFIXES) or name.endswith(LF_ZORUNLU_SUFFIXES)


class ArtifactError(RuntimeError):
    """The worktree cannot be packaged safely."""


def _git(*args: str, text: bool = True) -> str | bytes:
    executable = shutil.which("git")
    if not executable:
        raise ArtifactError("git calistirilabilir dosyasi bulunamadi")
    result = subprocess.run(  # noqa: S603 - fixed internal Git subcommands
        [executable, *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=text,
    )
    return result.stdout


def _clean_worktree() -> None:
    status = str(_git("status", "--porcelain", "--untracked-files=all")).strip()
    if status:
        preview = "\n".join(status.splitlines()[:20])
        raise ArtifactError(
            "Dagitim reddedildi: Git calisma agaci temiz degil. "
            "Degisiklikleri commit edin veya izlenmeyen dosyalari kaldirin:\n"
            f"{preview}"
        )


def _safe_name(name: str) -> str:
    posix = PurePosixPath(name)
    if posix.is_absolute() or not posix.parts or ".." in posix.parts:
        raise ArtifactError(f"Guvenli olmayan artefakt yolu: {name!r}")
    if "\\" in name or "\n" in name or "\r" in name:
        raise ArtifactError(f"Desteklenmeyen artefakt yolu: {name!r}")
    if any(part in DENIED_PARTS for part in posix.parts):
        raise ArtifactError(f"Yasakli yol artefakta giremez: {name}")
    if posix.name.casefold() in DENIED_NAMES or posix.suffix.casefold() in DENIED_SECRET_SUFFIXES:
        raise ArtifactError(f"Sir/ozel anahtar artefakta giremez: {name}")
    return posix.as_posix()


def _read_regular(path: Path, arcname: str) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ArtifactError(f"Yalniz normal dosyalar paketlenebilir: {arcname}")
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ArtifactError(f"Dosya boyut sinirini asiyor: {arcname} ({size} bayt)")
    return path.read_bytes()


def webui_source_digest() -> str:
    """webui/ altindaki IZLENEN kaynaklarin icerik ozeti.

    dist bu ozetin DISINDADIR: o urun, girdi degil.
    """
    parcalar = []
    tracked_raw = bytes(_git("ls-files", "-z", "--", "webui", text=False))
    for raw_name in sorted(tracked_raw.split(b"\0")):
        if not raw_name:
            continue
        name = _safe_name(raw_name.decode("utf-8"))
        data = _read_regular(ROOT / Path(name), name)
        parcalar.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
    return hashlib.sha256("".join(parcalar).encode("utf-8")).hexdigest()


def webui_dist_digest() -> str:
    """dist'in ICERIK ozeti.

    Kaynak ozeti tek basina "dist == build(kaynak)" iddiasini KANITLAMAZ:
    elle duzenlenmis ya da yarim kalmis bir dist, kaynaklar degismedigi
    surece sessizce gecerdi.
    """
    dist = ROOT / Path(WEBUI_DIST)
    parcalar = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  "
                f"{p.relative_to(ROOT).as_posix()}\n"
                for p in sorted(x for x in dist.rglob("*") if x.is_file())]
    return hashlib.sha256("".join(parcalar).encode("utf-8")).hexdigest()


def _check_webui_build() -> None:
    """SESSIZ BAYAT BUILD kapisi (ADR-001).

    webui/dist Git'te izlenmez; dolayisiyla _clean_worktree onu GOREMEZ ve
    CI'daki gizli-bilgi taramasi da goremez (secret_scan git ls-files
    okuyor). Bu kapi olmadan 'npm run build' unutuldugunda artefakt ESKI
    SPA ile — ya da hic SPA'siz — cikar ve dagitim yine "SAGLIK OK" derdi.
    """
    if not (ROOT / "webui" / "package.json").is_file():
        return                      # v2 oncesi agac: kapi devre disi
    dist = ROOT / Path(WEBUI_DIST)
    if not (dist / "index.html").is_file():
        raise ArtifactError(
            "Dagitim reddedildi: webui/dist/index.html yok. "
            "Once 'python scripts/build_webui.py' calistirin.")
    # Vite, webui/.env* icindeki VITE_* degerlerini BUNDLE'A GOMER ve o dosya
    # kok .gitignore'daki '.env' kurali yuzunden ne izlenir ne de taranir.
    if list((ROOT / "webui").glob(".env*")):
        raise ArtifactError(
            "Dagitim reddedildi: webui/.env* var — Vite bu degerleri bundle'a "
            "gomer, dosya Git'te izlenmez ve gizli-bilgi taramasina girmez.")
    izinli = STATIC_RULES[WEBUI_DIST]
    yabanci = sorted(p.relative_to(ROOT).as_posix() for p in dist.rglob("*")
                     if p.is_file() and p.suffix.lower() not in izinli)
    if yabanci:
        raise ArtifactError(
            "Dagitim reddedildi: webui/dist icinde izin listesinde OLMAYAN "
            "dosya(lar) var; sessizce atlanip uretimde EKSIK SPA'ya yol "
            f"acardi: {', '.join(yabanci[:10])}")
    try:
        damga = json.loads((ROOT / Path(WEBUI_STAMP)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ArtifactError(
            f"Dagitim reddedildi: webui build damgasi okunamadi ({WEBUI_STAMP}). "
            "'python scripts/build_webui.py' calistirin.") from None
    beklenen = webui_source_digest()
    if damga.get("kaynak_sha256") != beklenen:
        raise ArtifactError(
            "Dagitim reddedildi: webui/dist kaynaklardan ESKI (damga "
            f"{str(damga.get('kaynak_sha256'))[:12]}..., kaynak "
            f"{beklenen[:12]}...). 'python scripts/build_webui.py' calistirin.")
    if damga.get("dist_sha256") != webui_dist_digest():
        raise ArtifactError(
            "Dagitim reddedildi: webui/dist icerigi son build'den FARKLI "
            "(elle degistirilmis ya da yarim). "
            "'python scripts/build_webui.py' calistirin.")


def _selected_files() -> dict[str, bytes]:
    selected: dict[str, bytes] = {}
    tracked_raw = bytes(_git("ls-files", "-z", text=False))
    for raw_name in tracked_raw.split(b"\0"):
        if not raw_name:
            continue
        decoded = raw_name.decode("utf-8")
        parts = PurePosixPath(decoded).parts
        # Raporlar ve yerel arac dizinleri Git'te izleniyor olsa bile runtime
        # artefaktinin parcasi degildir; paket izin listesi bunlari atlar.
        if any(part in DENIED_PARTS for part in parts):
            continue
        name = _safe_name(decoded)
        selected[name] = _read_regular(ROOT / Path(name), name)
        if _lf_zorunlu(name) and b"\r" in selected[name]:
            raise ArtifactError(
                f"CRLF satir sonu: {name} — sunucuda cron/systemd/bash icin "
                "kirici (2026-09-03 kesintisi). 'git checkout -- <dosya>' ile "
                "LF'ye cekin (.gitattributes: deploy/** text eol=lf).")

    for root_name, extensions in STATIC_RULES.items():
        asset_root = ROOT / Path(root_name)
        if not asset_root.exists():
            continue
        for path in sorted(asset_root.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in extensions:
                continue
            name = _safe_name(path.relative_to(ROOT).as_posix())
            selected[name] = _read_regular(path, name)

    total = sum(len(data) for data in selected.values())
    if total > MAX_ARTIFACT_BYTES:
        raise ArtifactError(f"Artefakt boyut sinirini asiyor: {total} bayt")
    return selected


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes, mtime: int) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = len(data)
    info.mode = 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mtime = mtime
    tar.addfile(info, io.BytesIO(data))


def build(output: Path) -> dict[str, object]:
    _clean_worktree()
    _check_webui_build()
    commit = str(_git("rev-parse", "HEAD")).strip().lower()
    if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
        raise ArtifactError(f"Gecersiz Git commit kimligi: {commit!r}")
    commit_time = int(str(_git("show", "-s", "--format=%ct", "HEAD")).strip())

    files = _selected_files()
    files["RELEASE"] = (commit + "\n").encode("ascii")
    manifest = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n"
        for name, data in sorted(files.items())
    ).encode("utf-8")
    files["ARTIFACT_MANIFEST.sha256"] = manifest

    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=commit_time) as gz:
            with tarfile.open(fileobj=gz, mode="w") as tar:
                for name, data in sorted(files.items()):
                    _add_bytes(tar, name, data, commit_time)

    archive_sha = hashlib.sha256(output.read_bytes()).hexdigest()
    return {
        "artifact": str(output),
        "commit": commit,
        "sha256": archive_sha,
        "files": len(files),
        "bytes": output.stat().st_size,
        "deployment_id": f"{commit}-{archive_sha[:16]}",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        metadata = build(args.output)
    except (ArtifactError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"HATA: {exc}\n")
    print(json.dumps(metadata, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
