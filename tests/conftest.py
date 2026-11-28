import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odds_sim import db  # noqa: E402


@pytest.fixture(autouse=True)
def _snapshot_izolasyonu(tmp_path, monkeypatch):
    """Testler GERCEK data/ingest_snapshots'a yazmasin (2026-08-01 bulgusu).

    CI bunu INGEST_SNAPSHOTS=0 ile yapiyordu; YEREL kosum korumasizdi ve
    download_season'i cagiran testler kullanicinin veri dizinine dosya
    biraktiyordu. Snapshot yazicisini SINAYAN test kendi setenv'iyle acar.
    """
    monkeypatch.setenv("INGEST_SNAPSHOTS", "0")
    monkeypatch.setenv("INGEST_SNAPSHOT_DIR", str(tmp_path / "snapshots"))


@pytest.fixture(autouse=True)
def _db_izolasyonu(tmp_path, monkeypatch):
    """Testler GERCEK data/odds_sim.db'ye DOKUNMASIN (2026-08-25 bulgusu).

    Snapshot izolasyonuyla AYNI SINIF, tek fark ekseni: `app.py` modul
    duzeyinde `db.connect()` + `db.init_db(conn)` kosar (kendini onaran v1
    paneli — bilincli tasarim) ve `tests/test_panel_api.py` bir testinde
    `import app` yapar. ODDS_DB_PATH bos kalirsa `db.connect()` varsayilan
    yola, yani depodaki gercek deftere baglanir ve BEKLEYEN migration'lar
    duz bir `python -m pytest tests` kosumunda SESSIZCE uygulanir.

    OLCULDU (bu oturumda, migration 4 ile): yerel data/odds_sim.db
    schema_version 3 -> 4 gecti ve yaninda otomatik `bak-mig3to4-20260825`
    yedegi olustu. Veri kaybi yok (yalniz ADD COLUMN) ve sunucu etkilenmez
    (staging /tmp'de bos data/ ile kosar, readiness_check DB'yi klonlar) —
    ama depo doktrini "dagitim oncesi ZORUNLU canli kopya provasi" derken
    URETIM ANLIK GORUNTUSUNU tam da o yola koyar; tek bir dogrulama kosumu
    onu yeni semaya tasir ve ONCEKI release'in kodu (SchemaNewerError,
    OPS-02 fail-closed) o kopyayi bir daha ACAMAZ.

    Kendi yolunu ACIKCA veren fixture'lar etkilenmez: db.connect(db_path=...)
    argumani ODDS_DB_PATH'ten onceliklidir, ODDS_DB_PATH'i SINAYAN test de
    kendi monkeypatch'iyle ustune yazar.
    """
    monkeypatch.setenv("ODDS_DB_PATH", str(tmp_path / "izole.db"))


@pytest.fixture
def conn(tmp_path):
    """Bos semali gecici veritabani."""
    c = db.connect(tmp_path / "test.db")
    db.init_db(c)
    yield c
    c.close()


def stamp_odds(conn, legs, bookmaker="test-book"):
    """Ayaklarin fiyatini SU ANIN taze cekimi olarak odds tablosuna yazar.

    save_coupon'un fiyat-revizyonu siniri (Codex RISK-01/2. tur) ayagin
    fiyatinin son cekimde birebir bulunmasini ve cekimin taze olmasini
    ister — uretimde fiyat zaten odds tablosundan gelir, testler kupon
    kaydindan once bu damgayla ayni kosulu kurar."""
    from odds_sim import zaman

    ts = zaman.utc_now_iso()
    for leg in legs:
        db.insert_odds(conn, int(leg["match_id"]),
                       leg.get("bookmaker") or bookmaker,
                       str(leg["market"]), str(leg["outcome"]),
                       float(leg["price"]), ts)
    conn.commit()
