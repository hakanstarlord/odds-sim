"""Deployment readiness canary: imports, read-only DB check and the panel v2
API canary (FastAPI TestClient in a temporary clone of the live DB).

TARIHCE: v1 (Streamlit) paneli 2026-09-02'de emekliye ayrildi; onun
AppTest kanaryasi (--app app.py / --ui-child) 4. fazda kaldirildi. v2
kanaryasi ayni gun 1. fazda gelmisti ve panelin tek kanaryasi oldu:
gecici DB klonunda TestClient ile /api/saglik, /api/kabuk, /api/ligler ve
/api/ozet. /api/ozet inis sayfasidir — model onbellegi, deger taramasi,
readiness/monitor ve kupon defteri sorgularinin tamamini exercise eder.
7. inceleme P-07'de olculmustu: status_log dusurulmus bir kopyada
/api/saglik 200 verirken /api/ozet 500 doner, yani /api/saglik tek basina
kanarya DEGILDIR; bu kanarya o siniftaki arizayi yayin degisiminden ONCE
yakalar.

Kanarya AYRI SURECTE kosar (modullerin ODDS_DB_PATH'i import aninda almasi
+ Windows'ta dosya taniticilarinin kesin kapanmasi) ve yalniz gecici KLON
DB'ye dokunur; gercek deftere yazim yolu yoktur.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path


# SERT KAPI: bu bes tablo YOKSA dagitim durur. Kume BILEREK SCHEMA'dan
# TURETILMEZ ve bu bir eksiklik degil TASARIM: SCHEMA'ya yeni bir tablo
# ekleyen surum dagitildiginda canli DB'de o tablo HENUZ YOKTUR (migration'i
# dagitimdan SONRAKI ilk cron/panel acilisi uygular), yani turetilmis bir
# sert kapi her tablo-ekleyen dagitimi otomatik rollback'e sokardi —
# 6. incelemenin P0-05'iyle ayni sinif hata. Cekirdek bes tablo ise HER
# surumde vardir ve yoklugu gercek arizadir.
REQUIRED_TABLES = {"matches", "odds", "predictions", "coupons", "coupon_legs"}

# v2 kanaryasinin dokundugu OKUMA uclari. Sira ucuzdan pahaliya; /api/ozet
# sonda cunku model fitleri onu bekletebilir (canli defterde 6 lig x ~1 sn).
API_KANARYA_YOLLARI = ("/api/saglik", "/api/kabuk", "/api/ligler", "/api/ozet")
API_CHILD_TIMEOUT = 240


def _sema_boslugu_bildir(conn) -> None:
    """SERT KAPI DEGIL, OLCUM (7. inceleme P-07).

    REQUIRED_TABLES cekirdek besi arar; kalan bes SCHEMA tablosu
    (execution_log / meta / platform_quotes / shadow_picks / status_log) ve
    TUM kolon ekseni hicbir yerde olculmuyordu. Olculdu: surumler ESITKEN
    status_log dusurulmus bir kopyada /api/saglik 200 verirken /api/ozet 500
    doner. Burasi dagitimi DUSURMEZ (yukaridaki gerekce), yalnizca gorunur
    kilar — "kapali sanilan kapi" bu depoda gercek bir maliyet sinifidir.
    """
    try:
        from odds_sim import db  # main() bu import'u zaten yapmis olur
        bosluk = db.schema_gap(conn)
    except Exception as e:      # olcum arizasi dagitimi dusurmemeli
        print(f"UYARI: sema sekli olculemedi: {e}")
        return
    if bosluk["tablo"] or bosluk["kolon"]:
        print("UYARI: kodun SCHEMA'sinda VAR, canli DB'de YOK — "
              f"tablo {bosluk['tablo']}, kolon {bosluk['kolon']}. "
              "Migration'i ilk cron/panel acilisi uygular; uygulanmazsa "
              "bu tablolara dokunan uclar 500 verir.")


def check_database(path: Path) -> None:
    if not path.is_file():
        raise RuntimeError(f"Veritabani bulunamadi: {path}")
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        result = conn.execute("PRAGMA quick_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"SQLite quick_check basarisiz: {result}")
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        missing = REQUIRED_TABLES - tables
        if missing:
            raise RuntimeError(f"Eksik tablolar: {sorted(missing)}")
        conn.execute("SELECT COUNT(*) FROM matches").fetchone()
        _sema_boslugu_bildir(conn)
    finally:
        conn.close()


def _clone_database(source: Path, target: Path) -> None:
    source_conn = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    target_conn = sqlite3.connect(target)
    try:
        source_conn.backup(target_conn)
    finally:
        target_conn.close()
        source_conn.close()


def _kanarya_ortami(root: Path, clone: Path) -> None:
    """Cocuk surecin ortami: kimlik kapali (yerel bypass modu — testlerle
    ayni kalip), tum yazim yollari gecici dizine. Gercek .env'in sirlari
    burada KULLANILMAZ."""
    os.environ["PANEL_AUTH_MODE"] = "disabled"
    os.environ["PANEL_ALLOW_INSECURE_LOCAL"] = "1"
    os.environ["PANEL_COOKIE_SECURE"] = "0"
    os.environ.setdefault("AUDIT_LOG_HMAC_KEY", "readiness-only-key-not-used-32-bytes")
    os.environ["ODDS_DB_PATH"] = str(clone)
    os.environ["AUDIT_LOG_PATH"] = str(root / "security_audit.jsonl")
    os.environ["INGEST_SNAPSHOT_DIR"] = str(root / "snapshots")


def _run_api(database: Path) -> None:
    """COCUK SUREC: v2 uygulamasini klon DB'yle kurar ve okuma uclarini gezer.

    Stdout'a YALNIZ `KANARYA:` onekli yol+durum satirlari yazar; ebeveyn
    bunlari dagitim gunlugune gecirir. Istisna metinleri (URL, baslik,
    saglayici cevabi icerebilir) ebeveynde gizli kalir.
    """
    from fastapi.testclient import TestClient

    from odds_sim import panel_api

    app = panel_api.create_app(db_path=database)
    with TestClient(app) as client:
        for yol in API_KANARYA_YOLLARI:
            cevap = client.get(yol)
            if cevap.status_code != 200:
                print(f"KANARYA: {yol} {cevap.status_code}")
                raise RuntimeError(f"v2 kanaryasi: {yol} {cevap.status_code}")
            if yol == "/api/saglik" and cevap.json().get("ok") is not True:
                print("KANARYA: /api/saglik ok:false")
                raise RuntimeError("v2 kanaryasi: /api/saglik ok degil")
        print(f"KANARYA: {len(API_KANARYA_YOLLARI)} v2 ucu 200")


def _cocuk_kostur(argv: list[str], timeout: int, etiket: str) -> None:
    result = subprocess.run(  # noqa: S603 - fixed interpreter/script and validated paths
        [sys.executable, str(Path(__file__).resolve()), *argv],
        env=os.environ.copy(), capture_output=True, text=True, timeout=timeout)
    # Yalniz cocugun KENDI yazdigi olcum satirlari gecirilir (yol + durum
    # kodu); istisna metni/geri iz basilmaz — sir sizintisi onlemi.
    for satir in result.stdout.splitlines():
        if satir.startswith("KANARYA:"):
            print(satir)
    if result.returncode:
        raise RuntimeError(
            f"{etiket} basarisiz (exit={result.returncode}); "
            "ayrinti sir sizintisini onlemek icin gizlendi.")


def check_api(database: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="odds-readiness-api-") as temporary:
        root = Path(temporary)
        clone = root / "odds_sim.db"
        _clone_database(database, clone)
        _kanarya_ortami(root, clone)
        _cocuk_kostur(["--db", str(clone), "--api-child"],
                      timeout=API_CHILD_TIMEOUT, etiket="v2 API kanaryasi")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--skip-api", action="store_true")
    parser.add_argument("--api-child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    # Kok = bu betigin bir ustu (release koku); odds_sim oradan import edilir.
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    import odds_sim.db  # noqa: F401
    import odds_sim.odds_api  # noqa: F401
    import odds_sim.predict  # noqa: F401
    import odds_sim.settle  # noqa: F401

    check_database(args.db)
    if args.api_child:
        _run_api(args.db)
    elif not args.skip_api:
        if not (root / "odds_sim" / "panel_api.py").is_file():
            raise RuntimeError("odds_sim/panel_api.py yok — panel v2 olmayan release")
        check_api(args.db)
    print("READINESS OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
