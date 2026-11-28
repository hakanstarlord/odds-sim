"""SQLite baglantisi ve sema."""

import os
import sqlite3
from pathlib import Path

from . import zaman

DB_PATH = Path(os.environ.get(
    "ODDS_DB_PATH",
    Path(__file__).resolve().parent.parent / "data" / "odds_sim.db",
))

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    id          INTEGER PRIMARY KEY,
    league      TEXT NOT NULL,          -- ornek: E0 (Premier Lig), T1 (Super Lig)
    season      TEXT,                   -- ornek: 2526 (sadece bitmis maclarda)
    match_date  TEXT NOT NULL,          -- ISO format: YYYY-MM-DD veya tam zaman
    home_team   TEXT NOT NULL,
    away_team   TEXT NOT NULL,
    fthg        INTEGER,                -- ev sahibi gol (bitmemisse NULL)
    ftag        INTEGER,                -- deplasman gol
    ftr         TEXT,                   -- sonuc: H/D/A
    hc          INTEGER,                -- ev sahibi korner (veri yoksa NULL)
    ac          INTEGER,                -- deplasman korner
    hthg        INTEGER,                -- ilk yari ev sahibi gol
    htag        INTEGER,                -- ilk yari deplasman gol
    htr         TEXT,                   -- ilk yari sonucu: H/D/A
    hy          INTEGER,                -- ev sahibi sari kart (veri yoksa NULL)
    ay          INTEGER,                -- deplasman sari kart
    hr          INTEGER,                -- ev sahibi kirmizi kart
    ar          INTEGER,                -- deplasman kirmizi kart
                                        -- KART KOLONLARI (migration 4,
                                        -- 2026-08-25): kaynak football-data'nin
                                        -- HY/AY/HR/AR kolonlaridir. hc/ac ile
                                        -- AYNI SINIF olcumdur — kapili bir
                                        -- sonuc DEGIL — dolayisiyla ayni
                                        -- yollardan gecerler: upsert COALESCE,
                                        -- _MERGE_STAT_COLUMNS, sync_match_stats.
                                        -- BUGUN TUKETICISI YOKTUR: kart modeli
                                        -- yazilmadi; bu salt VERI HATTIDIR
                                        -- (2026-08-24 totals boru hatti emsali).
                                        -- Kolonu bugun acmanin gerekcesi
                                        -- olculdu: FD sezon dosyasi KUMULATIF
                                        -- ve budama kodu yok, yani kolon bir
                                        -- kez acilinca gecmis maclar bir
                                        -- sonraki daily'de GERIYE DONUK dolar.
    xg_h        REAL,                   -- ev sahibi xG (kaynak: xg_source)
    xg_a        REAL,                   -- deplasman xG
    xg_source   TEXT,                   -- understat | api-football
    xg_probed_at TEXT,                  -- son AF istatistik probunun UTC gunu;
                                        -- xG'siz donen mac isaretlenir ki ayni
                                        -- istek her gun tekrarlanmasin (bulgu 1).
                                        -- XG_PROBE_RETRY_DAYS sonra yeniden
                                        -- denenir — tek yonlu bayrak DEGIL.
    status      TEXT NOT NULL DEFAULT 'finished',  -- finished | scheduled |
                                        -- settled: odds-api satiri sonuclandi.
                                        -- 'finished' YAPILMAZ ki gecmis veri
                                        -- setindeki ikiziyle karismasin
                                        -- (settle.py:5). Sonuclanmis mac arayan
                                        -- sorgu IKISINI birden saymalidir —
                                        -- yalniz 'finished' aramak canli
                                        -- defteri tumden gorunmez yapar.
    source      TEXT NOT NULL,          -- football-data.co.uk | the-odds-api
    external_id TEXT,                   -- kaynagin kendi mac kimligi
    void_reason TEXT,                   -- Y-10: void'un nedeni (zaman-asimi |
                                        -- saglayici-iptal ...); NULL = void degil
    UNIQUE(league, match_date, home_team, away_team)
);

-- Y-10 kalici uzlastirma defteri: mac durumunun olagandisi gecisleri
-- (zaman-asimi void, saglayici iptal/erteleme tespiti, olcum kaybi,
-- gec-sonuc) kalici satirla kaydedilir — denetimler her kosumda yeniden
-- hesap yerine defterden okunur, alarm izi kaybolmaz. UNIQUE: ayni mac
-- icin ayni kaynak+durum tekrar kosumda COGALMAZ (idempotent).
CREATE TABLE IF NOT EXISTS status_log (
    id          INTEGER PRIMARY KEY,
    match_id    INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    old_status  TEXT NOT NULL,
    new_status  TEXT NOT NULL,          -- void | postponed | iptal-suphesi |
                                        -- gec-sonuc | score-* (tek kaynak
                                        -- denetimi) | cift-maruziyet (M1:
                                        -- birlestirme ayni maca iki acik
                                        -- kupon birakti)
    source      TEXT NOT NULL,          -- timeout-72h | api-football | fd-ikiz
    reason      TEXT,
    detected_at TEXT NOT NULL,
    UNIQUE(match_id, source, new_status)
);

CREATE TABLE IF NOT EXISTS odds (
    id         INTEGER PRIMARY KEY,
    match_id   INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    bookmaker  TEXT NOT NULL,           -- ornek: bet365, pinnacle, avg (piyasa ortalamasi)
    market     TEXT NOT NULL,           -- 1x2 | totals
    outcome    TEXT NOT NULL,           -- H/D/A veya over2.5/under2.5
    price      REAL NOT NULL,           -- ondalik oran
    fetched_at TEXT NOT NULL,           -- cekilme zamani; tarihsel ingest icin 'closing'
    -- DIKKAT: 'closing' bir BOLUM ANAHTARIDIR, semantik iddia DEGIL.
    -- 2026-08-18 olcumu: hem ext_odds hem football_data_uk yolu FD'nin
    -- C EKSIZ (PRE-CLOSING) kolonlarini yazar; gercek kapanis bu bolume
    -- yalniz ek-lig dosyalarindan (EXTRA_COLUMN_MAP, DUZ adlarla — orada
    -- c soneki OLUSMAZ) girer. DUZELTME (2026-09-07): burada "ve CANLI
    -- kapanis cekiminde (odds_api, kickoff-3sa penceresi)" yaziyordu ve
    -- YANLISTI — odds_api bu bolume HIC yazmaz (yalnizca
    -- `fetched_at != 'closing'` ile OKUR; yazim daima ISO damgadir).
    -- Ayrinti ext_odds.py.
    -- 2026-09-06: 1X2 KAPANIS da yazilir — C'li set, `c` SONEKLI buro
    -- anahtarlariyla (b365c/maxc/avgc: CLOSING_1X2_COLUMNS; pinnaclec AYRI
    -- grupta: CLOSING_1X2_PINNACLE_COLUMNS). Erken/kapanis ayrimi anahtar
    -- adindadir; kanonik defter tarafinda UYGULAYAN yer
    -- roi.KAPANIS_BUROLARI'dir (ad ayrimi tek basina yetmez).
    UNIQUE(match_id, bookmaker, market, outcome, fetched_at)
);

CREATE TABLE IF NOT EXISTS predictions (
    id         INTEGER PRIMARY KEY,
    match_id   INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    market     TEXT NOT NULL,           -- 1x2 | totals | btts
    outcome    TEXT NOT NULL,           -- H/D/A, over2.5/under2.5, yes
    prob       REAL NOT NULL,           -- model olasiligi (0-1)
    model      TEXT NOT NULL,           -- ornek: dixon-coles-xi0.001
    created_at TEXT NOT NULL,
    fallback   INTEGER NOT NULL DEFAULT 0,  -- 1: takim(lar) icin varsayilan guc kullanildi
    -- veri soyu (bagimsiz teknik inceleme P1, 2026-07-25): gecmis karar
    -- yalniz kayittan yeniden kurulabilsin
    w_eff      REAL,                    -- maca uygulanan xG harman agirligi (0 = salt A;
                                        -- NULL = harman kapsami disi market, or. korner)
    p_a        REAL,                    -- Model A'nin ayni sonuc olasiligi
    p_b        REAL,                    -- Model B'nin ayni sonuc olasiligi (w=0 ise NULL)
    train_until TEXT,                   -- egitim verisindeki son mac tarihi (kesim kaniti)
    b_scales   TEXT,                    -- Model B kaynak olcek carpanlari (JSON; B yoksa NULL)
    UNIQUE(match_id, market, outcome, model)
);

CREATE TABLE IF NOT EXISTS coupons (
    id          INTEGER PRIMARY KEY,
    created_at  TEXT NOT NULL,
    kind        TEXT NOT NULL,           -- single | combo
    total_price REAL NOT NULL,           -- toplam oran (kombinede carpim)
    win_prob    REAL NOT NULL,           -- modelin kupon tutma olasiligi
    ev          REAL NOT NULL,           -- beklenen deger (0.05 = %5)
    status      TEXT NOT NULL DEFAULT 'open',  -- open | won | lost | void
    source      TEXT NOT NULL DEFAULT 'manual', -- manual | auto (gunluk rutin)
    stake_share REAL,                    -- Kelly/8 kasa payi (kayit aninda)
    stake_tl    REAL                     -- TL tutar; 0 = min alti (oynanmaz),
                                         -- NULL = kayitta kasa tanimsizdi
);

CREATE TABLE IF NOT EXISTS coupon_legs (
    id        INTEGER PRIMARY KEY,
    coupon_id INTEGER NOT NULL REFERENCES coupons(id) ON DELETE CASCADE,
    match_id  INTEGER NOT NULL REFERENCES matches(id),
    market    TEXT NOT NULL,
    outcome   TEXT NOT NULL,
    price     REAL NOT NULL,             -- kupona yazilan oran
    prob      REAL NOT NULL,             -- secimin tahmini olasiligi
    bookmaker TEXT,                      -- en iyi orani veren sirket
    result    TEXT                       -- won | lost | void | NULL (beklemede)
);

-- Golge defter: gunluk taramada EV esigini gecen TUM adaylarin ilk anlik
-- goruntusu (kupona girsin girmesin). Kapilarin eledigi adaylarin ("false
-- negative") firsat maliyeti, tarihsel fiyat defteri gunluk football-data
-- tazelemesiyle doldukca ekstra API maliyeti olmadan analiz edilir.
-- (Eskiden "ext_odds guncellemesi" yaziyordu; xgabora deposu OLU ve o yol
-- zaten PRE-CLOSING fiyat tasiyor — 2026-08-11 ve 08-18 olcumleri.)
-- UNIQUE: secim basina ILK gorulen fiyat saklanir (bahis anina en yakin an).
CREATE TABLE IF NOT EXISTS shadow_picks (
    id          INTEGER PRIMARY KEY,
    recorded_at TEXT NOT NULL,
    match_id    INTEGER NOT NULL REFERENCES matches(id),
    league      TEXT,
    market      TEXT NOT NULL,
    outcome     TEXT NOT NULL,
    price       REAL,
    bookmaker   TEXT,
    p_model     REAL,
    p_market    REAL,
    p_est       REAL,
    ev          REAL,
    tradeable   INTEGER,
    UNIQUE(match_id, market, outcome)
);

-- Golge defterin TEKRARLI ikizi (2026-09-07, Hakan "veri hattı önerisini
-- uygula"). Gerekce OLCULDU, tahmin edilmedi: shadow_picks
-- UNIQUE(match_id, market, outcome) tasir, yani anahtar basina yalniz ILK
-- taramayi tutar. Bu iki seyi yapisal olarak olculemez kilar:
--   (1) `p_est` SURUKLENMESI — rutin her gun YENIDEN FIT edilmis modelin o
--       gunku olasiligiyla karar verir, defter ise ilk taramanin p_est'ini
--       tasir (buharlasma protokolu §7.1'in L2 siniri);
--   (2) KARAR GUNUNUN HAVUZU — geriye donuk kurulunca gerceginden KUCUK
--       cikar, cunku o gun EV esigini ILK KEZ asan aday defterde YOKTUR.
-- Ikisi de raporlarla belgeli: raporlar/golge_a2_mekanizma_2026-09-07.md
-- (dal E2 ARTIK, artik pay 0,50 ve L1 yanliligi yuzunden UST SINIR) ve
-- raporlar/golge_fiyat_buharlasmasi_2026-09-07.md.
-- Bu tablo shadow_picks'i DEGISTIRMEZ, YANINA yazar: her taramada o anin
-- fotografi. UNIQUE'e `taken_at` girdigi icin ayni tarama iki kez kosarsa
-- (retry) satir COGALMAZ, ertesi gun COGALIR — istenen tam budur.
-- SALT ARASTIRMA: karar akisina yapisal olarak KAPALIDIR — value/coupon/
-- settle/monitor/panel bu tablodan OKUMAZ (tests/test_pick_snapshots.py
-- kilidi). Maliyet: 0 API istegi (veri zaten bellekte), gunde ~50-90 satir.
CREATE TABLE IF NOT EXISTS pick_snapshots (
    id        INTEGER PRIMARY KEY,
    taken_at  TEXT NOT NULL,          -- tarama damgasi (parti)
    match_id  INTEGER NOT NULL REFERENCES matches(id),
    league    TEXT,
    market    TEXT NOT NULL,
    outcome   TEXT NOT NULL,
    price     REAL,
    bookmaker TEXT,
    p_model   REAL,
    p_market  REAL,
    p_est     REAL,
    ev        REAL,
    tradeable INTEGER,
    UNIQUE(taken_at, match_id, market, outcome)
);
CREATE INDEX IF NOT EXISTS idx_pick_snapshots_secim
    ON pick_snapshots(match_id, market, outcome);

-- Turkiye makas olcumu (kagit donem protokolu): kupon ayaginin fis fiyatina
-- karsilik kullanicinin PLATFORMUNDAKI orani. Ortalama makas, canliya gecis
-- oncesi roi-analiz slippage senaryolarina gercek girdi olur.
CREATE TABLE IF NOT EXISTS platform_quotes (
    id          INTEGER PRIMARY KEY,
    leg_id      INTEGER NOT NULL UNIQUE REFERENCES coupon_legs(id) ON DELETE CASCADE,
    price       REAL NOT NULL,           -- platformdaki oran
    recorded_at TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT 'manuel',  -- manuel | nesine (otomatik)
    ref_price   REAL,                    -- olcum anindaki uluslararasi en iyi
                                         -- oran (ayni-sabah makas referansi;
                                         -- NULL ise fis fiyatina dusulur)
    mbs         INTEGER                  -- iddaa minimum bahis sayisi (6. tur):
                                         -- 1=tekli oynanir; 2/3 = kupon en az
                                         -- o kadar ayakli olmali; NULL=bilinmiyor
);

-- Canli islem gunlugu (8. tur): kupon platforma girilirken gorulen ANLIK
-- toplam oran + karar. Iptal kayitlari, sabah yakalanan degerin piyasaca
-- ne hizla fiyatlandiginin olcusudur (CLV tamamlayicisi).
CREATE TABLE IF NOT EXISTS execution_log (
    id          INTEGER PRIMARY KEY,
    coupon_id   INTEGER NOT NULL REFERENCES coupons(id) ON DELETE CASCADE,
    action      TEXT NOT NULL,           -- oynandi | iptal (taban alti)
    seen_price  REAL NOT NULL,           -- islem aninda ekrandaki toplam oran
    recorded_at TEXT NOT NULL
);

-- ORAN YORUNGESI (2026-09-04, Hakan karari: "2'yi uygula, konsensus
-- yorungesini kur"): her bulk cekimin (daily / closing / yorunge turu)
-- mac x market x sonuc basina KONSENSUS fotografi — buro sayisi, burolar-
-- ortasi ortalama fiyat, Pinnacle fiyati. Ham buro satirlari YAZILMAZ (odds
-- tablosunun buyume sinifi bilerek disarida birakildi; yorunge turu ham
-- satir hic yazmaz). ARASTIRMA AKIMI: karar akisina yapisal olarak kapali
-- (tuketicisi yok, tests/test_yorunge.py kilitler); sorulari 'fiyat
-- hareketi', 'kapanisa karsi gercek kacirilan', golge defterin eksik ekseni.
CREATE TABLE IF NOT EXISTS oran_yorungesi (
    id          INTEGER PRIMARY KEY,
    match_id    INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    market      TEXT NOT NULL,           -- 1x2 | totals | spreads (bulk marketleri)
    outcome     TEXT NOT NULL,           -- odds tablosuyla AYNI ad (H/D/A, over2.5, home-1.25)
    snapshot_at TEXT NOT NULL,           -- cekim ani (UTC); ayni an = ayni fotograf
    kaynak      TEXT NOT NULL,           -- daily | closing | yorunge | fetch-odds | bulk
    n_buro      INTEGER NOT NULL,        -- fiyat veren buro sayisi
    ort_fiyat   REAL NOT NULL,           -- aritmetik ortalama (ondalik oran)
    pin_fiyat   REAL,                    -- pinnacle fiyati (o an yoksa NULL)
    UNIQUE(match_id, market, outcome, snapshot_at)
);

-- YARI BAZLI ISTATISTIK (2026-09-06, Hakan "AF yari verisini de bagla"):
-- api-football /fixtures/statistics?half=true — arsiv maci x donem
-- (mac | iy | 2y) basina ev/dep 17 istatistik. SALT GOSTERIM (Sonuclar
-- detayi); karar akisina, modele, settle'a GIRMEZ. Bos yanit TUM
-- kolonlari NULL satirla isaretlenir (cekim damgasi yeniden deneme
-- esigi). Kolon listesi odds_sim/donem_istatistik.KOLONLAR ile BIREBIR
-- (tests/test_donem_istatistik.py kilidi). xG buradan matches.xg_h'ye
-- yalniz fill-only gecer (xg._write_xg kapisi).
CREATE TABLE IF NOT EXISTS donem_istatistik (
    id          INTEGER PRIMARY KEY,
    match_id    INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    donem       TEXT NOT NULL,           -- mac | iy | 2y
    fixture_id  INTEGER,                 -- saglayici mac kimligi
    kaynak      TEXT NOT NULL,           -- api-football
    cekim       TEXT NOT NULL,           -- UTC cekim ani
    ev_sut_isabet   INTEGER, dep_sut_isabet   INTEGER,
    ev_sut_dis      INTEGER, dep_sut_dis      INTEGER,
    ev_sut          INTEGER, dep_sut          INTEGER,
    ev_sut_blok     INTEGER, dep_sut_blok     INTEGER,
    ev_sut_ceza     INTEGER, dep_sut_ceza     INTEGER,
    ev_sut_uzak     INTEGER, dep_sut_uzak     INTEGER,
    ev_faul         INTEGER, dep_faul         INTEGER,
    ev_korner       INTEGER, dep_korner       INTEGER,
    ev_ofsayt       INTEGER, dep_ofsayt       INTEGER,
    ev_topla        INTEGER, dep_topla        INTEGER,
    ev_sari         INTEGER, dep_sari         INTEGER,
    ev_kirmizi      INTEGER, dep_kirmizi      INTEGER,
    ev_kurtaris     INTEGER, dep_kurtaris     INTEGER,
    ev_pas          INTEGER, dep_pas          INTEGER,
    ev_pas_isabet   INTEGER, dep_pas_isabet   INTEGER,
    ev_pas_yuzde    INTEGER, dep_pas_yuzde    INTEGER,
    ev_xg           REAL, dep_xg           REAL,
    UNIQUE(match_id, donem)
);
CREATE INDEX IF NOT EXISTS idx_donem_match ON donem_istatistik(match_id);

-- Buro bazli oran yorungesi (2026-09-06, Hakan "gercek piyasa acilisi —
-- Bet365"): api-football /odds (bookmaker 8 = Bet365) gunluk fotografi.
-- Bir fiksturu ILK gordugumuz fotograf = Bet365 ACILISI (AF kickoff'tan
-- ~14 gune kadar listeler), kapanis turunda <=3 sa kala son fotograf =
-- Bet365 KAPANISI. Anahtar AF fikstur kimligi: canli odds-api satiri 14 gun
-- once henuz YOK; `match_id` arsiv (FD) satiri dogunca GECIKMELI dolar
-- (buro_yorungesi.cozumle). Arastirma/gosterim akimi — tek tuketici
-- benzer_oran (Oran Arama Bet365 'acilis' turu); tests/test_buro_yorungesi.py
-- kilitler (okuyucu listesi + karar modulleri adi anmaz).
CREATE TABLE IF NOT EXISTS buro_yorungesi (
    id          INTEGER PRIMARY KEY,
    fixture_id  INTEGER NOT NULL,        -- api-football fikstur kimligi
    league      TEXT NOT NULL,
    kickoff     TEXT NOT NULL,           -- UTC (zaman.UTC_FMT)
    home_team   TEXT NOT NULL,           -- saglayici (AF) adi
    away_team   TEXT NOT NULL,
    match_id    INTEGER REFERENCES matches(id) ON DELETE SET NULL,
    bookmaker   TEXT NOT NULL,           -- bet365
    market      TEXT NOT NULL,           -- 1x2 | totals
    outcome     TEXT NOT NULL,           -- H/D/A | over2.5/under2.5
    snapshot_at TEXT NOT NULL,           -- bizim cekim ani (UTC)
    guncelleme  TEXT,                    -- saglayicinin kendi update damgasi
    price       REAL NOT NULL,
    UNIQUE(fixture_id, bookmaker, market, outcome, snapshot_at)
);
CREATE INDEX IF NOT EXISTS idx_buro_yorunge_fikstur
    ON buro_yorungesi(fixture_id, snapshot_at);
CREATE INDEX IF NOT EXISTS idx_buro_yorunge_match ON buro_yorungesi(match_id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_matches_league_date ON matches(league, match_date);
CREATE INDEX IF NOT EXISTS idx_odds_match ON odds(match_id);
CREATE INDEX IF NOT EXISTS idx_yorunge_match ON oran_yorungesi(match_id, snapshot_at);

-- O-13 revizyon sayaclari: egitim/karar girdisi uc tablonun HER mutasyonu
-- (INSERT/UPDATE/DELETE — takim-birlestir, align, xG geri-doldurma, yerinde
-- upsert dahil) tablo basina sayaci artirir. Onbellek anahtarlari satir
-- sayisi/toplam turevi yerine bu sayaclari okur: yerinde guncelleme ve
-- ad/tarih duzeltmesi kor noktasi yok, toplam carpismasi yok. Sayac tohum
-- satirlari init_db'de OKU-ONCE eklenir (SCHEMA'da kosulsuz INSERT OR
-- IGNORE her acilista yazma kilidi aliyordu — inceleme bulgusu).

CREATE TRIGGER IF NOT EXISTS trg_rev_matches_i AFTER INSERT ON matches
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_matches'; END;
CREATE TRIGGER IF NOT EXISTS trg_rev_matches_u AFTER UPDATE ON matches
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_matches'; END;
CREATE TRIGGER IF NOT EXISTS trg_rev_matches_d AFTER DELETE ON matches
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_matches'; END;

CREATE TRIGGER IF NOT EXISTS trg_rev_odds_i AFTER INSERT ON odds
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_odds'; END;
CREATE TRIGGER IF NOT EXISTS trg_rev_odds_u AFTER UPDATE ON odds
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_odds'; END;
CREATE TRIGGER IF NOT EXISTS trg_rev_odds_d AFTER DELETE ON odds
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_odds'; END;

CREATE TRIGGER IF NOT EXISTS trg_rev_predictions_i AFTER INSERT ON predictions
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_predictions'; END;
CREATE TRIGGER IF NOT EXISTS trg_rev_predictions_u AFTER UPDATE ON predictions
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_predictions'; END;
CREATE TRIGGER IF NOT EXISTS trg_rev_predictions_d AFTER DELETE ON predictions
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_predictions'; END;

-- Egitime DARALTILMIS matches sayaci (inceleme bulgusu): daily/fetch-closing
-- her kosumda scheduled fiksturleri AYNI degerlerle yeniden upsert eder ve
-- SQLite UPDATE trigger'i deger degismese de ateslenir — genel rev_matches
-- bu churn'le gunde birkac kez artar. Model egitimi yalniz ftr'li (bitmis)
-- satirlari okur (backtest.load_league); model onbellek anahtari bu yuzden
-- su daraltilmis sayaci okur: scheduled churn dokunmaz, scheduled->finished
-- gecisi, skor/ad duzeltmesi, xG geri-doldurma ve takim-birlestir yakalanir.
CREATE TRIGGER IF NOT EXISTS trg_rev_matches_trained_i AFTER INSERT ON matches
WHEN NEW.ftr IS NOT NULL
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_matches_trained'; END;
CREATE TRIGGER IF NOT EXISTS trg_rev_matches_trained_u AFTER UPDATE ON matches
WHEN NEW.ftr IS NOT NULL OR OLD.ftr IS NOT NULL
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_matches_trained'; END;
CREATE TRIGGER IF NOT EXISTS trg_rev_matches_trained_d AFTER DELETE ON matches
WHEN OLD.ftr IS NOT NULL
BEGIN UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev_matches_trained'; END;
"""


def connect(db_path: Path | None = None,
            check_same_thread: bool = True) -> sqlite3.Connection:
    """SQLite baglantisi (WAL + FK acik).

    check_same_thread VARSAYILAN OLARAK TRUE kalir — cron/CLI/Streamlit
    icin dogru olan budur. YALNIZ panel v2 API'si False verir ve gerekcesi
    dar: FastAPI sync bagimlilik jeneratorunu is parcacigi havuzunda kosar,
    kurulum ile temizligi FARKLI thread'lere dusurebilir ve `conn.close()`
    "SQLite objects created in a thread can only be used in that same
    thread" ile patlar. Ariza ARALIKLIDIR (havuz ayni thread'i secerse
    gorunmez) ve yanit URETILDIKTEN SONRA oldugu icin kimi istek 200
    donerken kimi duser — 2026-08-11'de canlida boyle yakalandi.
    Es zamanli PAYLASIM yok: her istek KENDI baglantisini acar, yalnizca
    ardisik olarak baska bir thread'e dusebilir.
    """
    selected = db_path if db_path is not None else os.environ.get("ODDS_DB_PATH", str(DB_PATH))
    db_path = Path(selected)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Panel (Streamlit) ve cron ayni dosyaya yazar: WAL okuyucu-yazar
    # bloklasmasini kaldirir, timeout kilitli yazmada 30 sn bekletir —
    # 'database is locked' yarim is birakmasin (kod inceleme Y-11).
    conn = sqlite3.connect(db_path, timeout=30,
                           check_same_thread=check_same_thread)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


# O-14 migration iskeleti: SCHEMA her zaman NIHAI haldir (taze kurulum tam
# semayla acilir ve dogrudan guncel surumle damgalanir); eski DB'ler sirali,
# surum damgali, tek-transaction migration'larla ayni noktaya tasinir.
# Bekleyen migration varsa once otomatik dosya yedegi alinir. CHECK kisiti
# eklemek SQLite'ta tablo yeniden kurmayi gerektirir — o is bu iskelet
# uzerine AYRI bir migration olarak gelir (bilincli erteleme).
SCHEMA_VERSION = 4


def schema_version(conn) -> int:
    row = conn.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    return int(row[0]) if row else 0


class SchemaNewerError(RuntimeError):
    """OPS-02 fail-closed (Hakan karari, 2026-08-10): DB semasi calisan
    koddan YENI — eski kod yeni semada CALISTIRILMAZ. Yalniz migration'li
    release sonrasi ELLE rollback'te bilincli adim ister; otomatik deploy
    kanaryasini etkilemez (migration'i ilk cron uygular, kanarya ondan
    once kosar — O-13 canli kaniti, RELEASE cf2d4c8)."""


def data_revision(conn, table: str) -> int:
    """O-13: tablonun mutasyon sayaci (SCHEMA'daki trigger'lar artirir).

    Onbellek anahtarlari bunu okur — eski satir-sayisi/toplam turevlerinin
    aksine yerinde guncelleme (ayni anahtarli tahminin yeniden yazilmasi),
    takim adi/tarih duzeltmesi ve xG geri-doldurmasi dahil HER degisiklikte
    artar; iki farkli degisikligin ayni anahtari uretmesi (carpisma) mumkun
    degildir (sayac monoton).
    """
    row = conn.execute(
        "SELECT value FROM meta WHERE key = ?", (f"rev_{table}",)).fetchone()
    return int(row[0]) if row else 0


def _migration_1(conn) -> None:
    """2026-07 oncesinde acilmis DB'lere sonradan eklenen kolonlar (eski
    ad-hoc ALTER blogu oldugu gibi buraya tasindi — O-14). Kolon-varsa
    korumali: taze/guncel DB'lerde no-op, bu yuzden surumsuz eski canli
    DB'ye (ilk kosum: surum 0) guvenle uygulanir."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(predictions)")]
    if "fallback" not in cols:
        conn.execute("ALTER TABLE predictions ADD COLUMN fallback INTEGER NOT NULL DEFAULT 0")
    for col in ("w_eff", "p_a", "p_b"):  # veri soyu (2026-07-25)
        if col not in cols:
            conn.execute(f"ALTER TABLE predictions ADD COLUMN {col} REAL")
    for col in ("train_until", "b_scales"):  # veri soyu 2. dalga (karsi-degerlendirme)
        if col not in cols:
            conn.execute(f"ALTER TABLE predictions ADD COLUMN {col} TEXT")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(coupons)")]
    if "source" not in cols:
        conn.execute("ALTER TABLE coupons ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'")
    for col in ("stake_share", "stake_tl"):
        if col not in cols:
            conn.execute(f"ALTER TABLE coupons ADD COLUMN {col} REAL")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(platform_quotes)")]
    if cols and "source" not in cols:
        conn.execute("ALTER TABLE platform_quotes ADD COLUMN source "
                     "TEXT NOT NULL DEFAULT 'manuel'")
    if cols and "ref_price" not in cols:
        conn.execute("ALTER TABLE platform_quotes ADD COLUMN ref_price REAL")
    if cols and "mbs" not in cols:
        conn.execute("ALTER TABLE platform_quotes ADD COLUMN mbs INTEGER")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(matches)")]
    for col, typ in (("hc", "INTEGER"), ("ac", "INTEGER"),
                     ("hthg", "INTEGER"), ("htag", "INTEGER"), ("htr", "TEXT"),
                     ("xg_h", "REAL"), ("xg_a", "REAL"), ("xg_source", "TEXT")):
        if col not in cols:
            conn.execute(f"ALTER TABLE matches ADD COLUMN {col} {typ}")


def _migration_2(conn) -> None:
    """Y-10 uzlastirma: matches.void_reason kolonu (status_log tablosu
    CREATE IF NOT EXISTS ile SCHEMA'dan gelir, migration istemez)."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(matches)")]
    if "void_reason" not in cols:
        conn.execute("ALTER TABLE matches ADD COLUMN void_reason TEXT")


def _migration_3(conn) -> None:
    """xG prob defteri: matches.xg_probed_at (Codex bulgu 1+3).

    Eskiden xG'siz donen mac hicbir iz birakmiyordu; ayni istek her gun
    tekrarlaniyordu (olculdu: 12 istek/gun). Sezon bazli xg_af_yok_* bayragi
    ise TEK YONLUYDU. Bu kolon isareti MAC bazina indirir ve yaslandirir."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(matches)")]
    if "xg_probed_at" not in cols:
        conn.execute("ALTER TABLE matches ADD COLUMN xg_probed_at TEXT")


def _migration_4(conn) -> None:
    """Kart veri hatti: matches.hy/ay/hr/ar (2026-08-25).

    2026-08-25 model-veri denetiminin bulgusu: korner ve IY/MS modelleri
    ZATEN canlida, kart ise TEK gercekten yeni model ve verisi diskte
    bekliyor — ama semada kart kolonu HIC yoktu, yani her gun indirdigimiz
    FD dosyasindaki HY/AY/HR/AR okunmadan atiliyordu.

    ACELE OLMAMASININ SEBEBI de olculdu ve kolonu bugun acmayi UCUZ kilar:
    cmd_daily her gun guncel sezonun TUM CSV'sini yeniden indirir, FD sezon
    dosyasi KUMULATIFTIR ve ingest_validation'da budama/retention kodu
    YOKTUR — dolayisiyla kolon acilinca gecmis maclar bir sonraki koseumda
    kendiliginden GERIYE DONUK dolar; gunluk damla kayip yoktur."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(matches)")]
    for col in ("hy", "ay", "hr", "ar"):
        if col not in cols:
            conn.execute(f"ALTER TABLE matches ADD COLUMN {col} INTEGER")


MIGRATIONS = [
    (1, "tarihsel kolon eklemeleri (predictions/coupons/platform_quotes/matches)",
     _migration_1),
    (2, "Y-10 uzlastirma: matches.void_reason", _migration_2),
    (3, "xG prob defteri: matches.xg_probed_at", _migration_3),
    (4, "kart veri hatti: matches.hy/ay/hr/ar", _migration_4),
]


# --- SEMA SEKLI: surum DEGIL sekil karsilastirmasi -----------------------
# 7. bagimsiz inceleme (2026-08-18) P-07. Raporun onerdigi duzeltme
# "health'te BEKLENEN SEMA SURUMUNU kontrol edin"di ve bu sinifa YAPISAL
# OLARAK KORDUR: yeni TABLO ekleyen surum schema_version'i HIC degistirmez
# (status_log / shadow_picks / execution_log / platform_quotes MIGRATIONS'ta
# degil, SCHEMA icinde CREATE TABLE IF NOT EXISTS ile gelir). OLCULDU:
# surumler ESITKEN status_log dusurulmus bir kopyada /api/saglik 200 verirken
# /api/ozet 500 doner — yani VARSAYILAN INIS SAYFASI.
#
# KOK NEDEN BELIRTIDEN DERIN: v1 Streamlit paneli acilista init_db cagirdigi
# icin kendini ONARIYORDU; v2 yeniden yazimi bunu sessizce dusurdu ve yerine
# hicbir sey koymadi. Bu yardimcilar o boslugu OLCULEBILIR kilar.
#
# SALT OKUR: verilen baglantiya YAZMAZ (panel query_only altinda cagirir);
# referans sekil AYRI bir :memory: DB'de kurulur.


def schema_shape(conn) -> dict[str, set[str]]:
    """Bir DB'nin sekli: {tablo: {kolon}}. sqlite ic tablolari haric."""
    out: dict[str, set[str]] = {}
    for (ad,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%'").fetchall():
        out[ad] = {r[1] for r in conn.execute(
            f'PRAGMA table_info("{ad}")').fetchall()}
    return out


_BEKLENEN_SEKIL: dict[str, set[str]] | None = None


def expected_shape() -> dict[str, set[str]]:
    """Kodun SCHEMA'sindan taze bir :memory: DB kurup seklini dondurur.

    SCHEMA migration'larla eklenen kolonlari da TASIR (olculdu: void_reason
    ve xg_probed_at ikisi de SCHEMA icinde), yani taze DB guncel seklin
    tamamidir. Sonuc memo'lanir — SCHEMA bir sabittir.
    """
    global _BEKLENEN_SEKIL
    if _BEKLENEN_SEKIL is None:
        ref = sqlite3.connect(":memory:")
        try:
            ref.executescript(SCHEMA)
            _BEKLENEN_SEKIL = schema_shape(ref)
        finally:
            ref.close()
    return _BEKLENEN_SEKIL


def schema_gap(conn) -> dict[str, list[str]]:
    """KODDA VAR ama DB'de YOK olanlar: {"tablo": [...], "kolon": [...]}.

    Yon BILINCLI OLARAK TEK TARAFLI: fazla tablo/kolon (eski surumun
    kalintisi ya da yeni bir migration) ARIZA DEGILDIR; arizayi ureten sey
    kodun bekledigi bir seyin OLMAMASIDIR. Kolonlar "tablo.kolon" biciminde.
    """
    beklenen, mevcut = expected_shape(), schema_shape(conn)
    eksik_tablo = sorted(set(beklenen) - set(mevcut))
    eksik_kolon = sorted(
        f"{t}.{k}" for t, kolonlar in beklenen.items() if t in mevcut
        for k in kolonlar - mevcut[t])
    return {"tablo": eksik_tablo, "kolon": eksik_kolon}


def log_status(conn, match_id: int, old_status: str, new_status: str,
               source: str, reason: str | None, now: str | None = None) -> int:
    """Y-10 uzlastirma defterine kayit (idempotent: ayni mac+kaynak+durum
    ikinci kosumda cogalmaz). Eklenen satir sayisini dondurur."""
    now = now or zaman.utc_now_iso()
    # OKU-ONCE: satir zaten varken INSERT OR IGNORE bile yazma kilidi acar
    # (rowcount=0 olsa dahi) — void_played_audit paneli her acilista buraya
    # ugradigi icin salt-okur yol yazar hale gelirdi (init_db tohumlariyla
    # ayni inceleme bulgusu). INSERT OR IGNORE yaris sigortasi olarak kalir.
    if conn.execute(
            "SELECT 1 FROM status_log WHERE match_id=? AND source=? "
            "AND new_status=?", (match_id, source, new_status)).fetchone():
        return 0
    cur = conn.execute(
        """INSERT OR IGNORE INTO status_log
           (match_id, old_status, new_status, source, reason, detected_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (match_id, old_status, new_status, source, reason, now))
    return cur.rowcount


def _backup_before_migration(conn, from_v: int) -> tuple[str | None, str | None]:
    """O-14 kabulu: migration uygulanmadan ONCE dosya yedegi.

    (gecici_yol, kalici_yol) dondurur; :memory: baglantilarinda (test)
    (None, None). Yedek GECICI ada alinir ve cagiran, migration'i GERCEKTEN
    uyguladigi anda (BEGIN IMMEDIATE altinda, surum kontrolunden sonra)
    os.replace ile kalici ada yerlestirir. Iki inceleme bulgusunun bilesik
    cozumu: (1) kilitsiz dogrudan-kalici yedek, yarisi kaybeden surecin
    migration-SONRASI kopyasiyla ezilebiliyordu; (2) yedegi kilit ALTINDA
    almak ise KILITLENIYOR — kendi IMMEDIATE kilidimiz altinda conn.backup
    sonsuza dek bekler (2026-07-31'de olculdu: python backup SQLITE_BUSY'de
    suresiz yeniden dener). Gecici ad + kilit altinda atomik yerlestirme
    ikisini birden cozer: kaybedenin kopyasi hic yerlesmez, backup kilitsiz
    kosar."""
    row = [r for r in conn.execute("PRAGMA database_list") if r[1] == "main"][0]
    path = row[2]
    if not path:
        return None, None
    from datetime import datetime, timezone

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    dst_path = f"{path}.bak-mig{from_v}to{SCHEMA_VERSION}-{stamp}"
    tmp_path = f"{dst_path}.tmp{os.getpid()}"
    # Yedek DOGUSTA ozel olmali. sqlite3.connect dosyayi 0666 & ~umask ile
    # yaratir; cron'un umask 022'si altinda bu, canli defterin TAM kopyasinin
    # 0644 dogmasi demektir (2026-08-26'da canlida olculdu:
    # bak-mig3to4-20260826). Kardes yedeklerin 0600 gorunmesi YANILTICIYDI —
    # onlari SONRAKI dagitimda odds-secure-paths normalize etmisti, yani
    # koruma dosyanin dogusunda degil GERIYE DONUKTU ve iki olay arasindaki
    # pencerede acikta kaliyordu. Dosyayi once kendimiz 0600 ile yaratiriz;
    # os.replace inode'u korudugu icin kalici yedek de 0600 olur.
    # data/ zaten 0700 (SEC-01) — bu derinlemesine savunmadir, tek hat degil.
    os.close(os.open(tmp_path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600))
    os.chmod(tmp_path, 0o600)  # dosya zaten varsa O_CREAT kipi degistirmez
    dst = sqlite3.connect(tmp_path)
    try:
        conn.backup(dst)
    finally:
        dst.close()
    return tmp_path, dst_path


def init_db(conn: sqlite3.Connection) -> None:
    fresh = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='matches'"
    ).fetchone() is None
    if not fresh:
        # OPS-02 fail-closed: surum kontrolu HER yazimdan (SCHEMA DDL'i
        # dahil) ONCE. Eskiden v > SCHEMA_VERSION sessizce donuyordu —
        # migration'li release sonrasi elle rollback'te eski kod yeni semada
        # calisir, ustelik executescript yeni DB'ye dokunmus olurdu.
        # meta tablosu surumleme oncesi cok eski DB'de olmayabilir: v=0.
        has_meta = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone() is not None
        v = schema_version(conn) if has_meta else 0
        if v > SCHEMA_VERSION:
            row = [r for r in conn.execute("PRAGMA database_list")
                   if r[1] == "main"][0]
            raise SchemaNewerError(
                f"DB semasi koddan YENI (DB v{v} > kod v{SCHEMA_VERSION}); "
                "eski kod yeni semada calistirilmaz. Kurtarma: (1) ileri "
                "surume geri don (roll-forward) YA DA (2) migration oncesi "
                f"otomatik yedegi ({row[2] or 'DB'}.bak-mig*) BILINCLI "
                "kararla geri yukle — yedek migration anindan eskidir, "
                "sonraki yazimlar kaybolur.")
        if v < SCHEMA_VERSION:
            # yedek kilit DISINDA ve SCHEMA DDL'inden de ONCE alinir: anlik
            # goruntu gercekten migration-ONCESI olsun (Codex OPS-02 ikinci
            # bulgusu — executescript yedekten once kosuyordu). Kilit
            # altinda conn.backup KILITLENIR (_backup_before_migration
            # docstring'i).
            bak_tmp, bak_hedef = _backup_before_migration(conn, v)
    conn.executescript(SCHEMA)
    # sayac tohumlari OKU-ONCE: kosulsuz INSERT OR IGNORE satirlar mevcutken
    # bile yazma kilidi aliyordu — init_db her CLI/panel acilisinda kostugu
    # icin bu, baska yazariyla gereksiz cekisme demekti (inceleme bulgusu)
    for k in ("rev_matches", "rev_odds", "rev_predictions",
              "rev_matches_trained"):
        if conn.execute("SELECT 1 FROM meta WHERE key = ?",
                        (k,)).fetchone() is None:
            conn.execute("INSERT OR IGNORE INTO meta(key, value) "
                         "VALUES (?, '0')", (k,))
    if fresh:
        conn.execute("INSERT OR REPLACE INTO meta(key, value) "
                     "VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        conn.commit()
        return
    conn.commit()  # tohum eklendiyse kapat — asagidaki BEGIN IMMEDIATE
    if v >= SCHEMA_VERSION:  # acik ortulu transaction'la catisamasin
        return
    bak = None
    try:
        for num, desc, fn in MIGRATIONS:
            if num <= v:
                continue
            # tek transaction + BEGIN IMMEDIATE (Y-03 deseni): panel ve cron
            # ayni anda init_db kosarsa migration'i yalniz biri uygular —
            # kilit alindiktan sonra surum yeniden okunur
            conn.execute("BEGIN IMMEDIATE")
            try:
                v2 = schema_version(conn)
                if v2 >= num:
                    conn.execute("COMMIT")
                    continue
                if bak is None and bak_tmp is not None and bak_hedef is not None:
                    # yalniz GERCEK migrator yedegi kalici ada yerlestirir —
                    # yarisi kaybedenin kopyasi kalici yedegi ezemez
                    os.replace(bak_tmp, bak_hedef)
                    bak, bak_tmp = bak_hedef, None
                fn(conn)
                conn.execute("INSERT OR REPLACE INTO meta(key, value) "
                             "VALUES ('schema_version', ?)", (str(num),))
                conn.execute("COMMIT")
            except Exception:
                # conn.rollback() durum farkindaliklidir: SQLITE_FULL/IOERR
                # gibi SQLite'in transaction'i KENDI geri aldigi hallerde
                # no-op olur — ciplak "ROLLBACK" orada 'no transaction is
                # active' firlatip asil hatayi maskeliyordu (deneyle olculdu)
                conn.rollback()
                raise
            # flush sart: migration'i panel sureci uygularsa blok-tamponlu
            # stdout satiri journald'a hic dusurmeyebilir (uzun omurlu surec,
            # tampon dolmaz); cron/CLI cikista zaten bosaltir
            print(f"DB migration {num} uygulandi: {desc}"
                  + (f" (yedek: {bak})" if bak else ""), flush=True)
    finally:
        if bak_tmp is not None:  # kaybeden surecin gecici kopyasi kalmasin
            try:
                os.remove(bak_tmp)
            except OSError:
                pass


def upsert_match(conn, *, league, match_date, home_team, away_team, source,
                 season=None, fthg=None, ftag=None, ftr=None, hc=None, ac=None,
                 hthg=None, htag=None, htr=None,
                 hy=None, ay=None, hr=None, ar=None,
                 status="finished", external_id=None) -> int:
    """Maci ekler; zaten varsa sonuc alanlarini gunceller. matches.id dondurur.

    external_id de guncellenir (Y-08): saglayici ayni mac icin yeni event
    id yayinlarsa eski id'de kalmak skor eslesmesini sonsuza dek kirardi;
    id'siz (NULL) guncellemeler mevcut kimligi korur. season ayni kuralla
    doldurulur (OA kayitlari season tasimasin diye NULL gonderir)."""
    conn.execute(
        """INSERT INTO matches (league, season, match_date, home_team, away_team,
                                fthg, ftag, ftr, hc, ac, hthg, htag, htr,
                                hy, ay, hr, ar,
                                status, source, external_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(league, match_date, home_team, away_team) DO UPDATE SET
               fthg = COALESCE(excluded.fthg, fthg),
               ftag = COALESCE(excluded.ftag, ftag),
               ftr  = COALESCE(excluded.ftr, ftr),
               hc   = COALESCE(excluded.hc, hc),
               ac   = COALESCE(excluded.ac, ac),
               hthg = COALESCE(excluded.hthg, hthg),
               htag = COALESCE(excluded.htag, htag),
               htr  = COALESCE(excluded.htr, htr),
               -- kart kolonlari hc/ac ile AYNI politikaya tabidir: gelen
               -- NULL mevcut olcumu EZMEZ. Onemi somut — ayni mac satirina
               -- once AF (kartsiz) sonra FD (kartli) yazabilir ya da tersi;
               -- COALESCE olmadan ikinci yazim birincinin olcumunu silerdi.
               hy   = COALESCE(excluded.hy, hy),
               ay   = COALESCE(excluded.ay, ay),
               hr   = COALESCE(excluded.hr, hr),
               ar   = COALESCE(excluded.ar, ar),
               season = COALESCE(excluded.season, season),
               external_id = COALESCE(excluded.external_id, external_id),
               status = excluded.status""",
        (league, season, match_date, home_team, away_team,
         fthg, ftag, ftr, hc, ac, hthg, htag, htr, hy, ay, hr, ar,
         status, source, external_id),
    )
    row = conn.execute(
        "SELECT id FROM matches WHERE league=? AND match_date=? AND home_team=? AND away_team=?",
        (league, match_date, home_team, away_team),
    ).fetchone()
    return row[0]


def _merge_exposure_check(conn, target_id: int, old_id: int) -> int:
    """M1: birlestirme AYNI GERCEK MACA iki acik kupon birakiyor mu?

    5. bagimsiz inceleme (2026-08-14) bulgusu ve projenin TEK gerceklesmis
    kanit kirlenmesi: iki kopya kayit ayri mac sanildigi icin maruziyet
    kapisi (Y-03) ikisine de kupon acilmasina izin verir; birlestirme
    sonrasi ayaklar tek maca dusunce ayni olay N'e ve ayni CLV gun kumesine
    IKI KEZ girer. Canli defterde birebir olculdu (2026-08-15): mac 20810
    (SP1, 19 Agustos) -> kupon 25 + 33, ikisi de auto, ikisi de
    totals/over2.5.

    KARAR Y-10 doktrini: otomatik void YOK (kupon geri acilmaz/kapatilmaz —
    defter kararliligi), kalici defter kaydi + alarm VAR. Kontrol
    `align_scheduled_match` yerine BURAYA yazildi: ikinci giris yolu
    `team_merge._rename_one` aksi halde acik kalirdi.

    Kayit idempotenttir (status_log UNIQUE) ve birlestirmeyi ENGELLEMEZ —
    kopya kayitlarin birlesmesi dogru islemdir, yanlis olan cift kupondur.
    """
    acik = conn.execute(
        """SELECT DISTINCT c.id FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           WHERE l.match_id IN (?, ?) AND c.status = 'open'
           ORDER BY c.id""", (target_id, old_id)).fetchall()
    if len(acik) < 2:
        return 0
    kupon = ", ".join(f"#{r[0]}" for r in acik)
    n = log_status(
        conn, target_id, "scheduled", "cift-maruziyet", "merge",
        f"birlestirme sonrasi ayni maca {len(acik)} ACIK kupon: {kupon} "
        f"(kopya kayit {old_id} -> {target_id}); kupon otomatik "
        "kapatilmaz, kanit sayaclari elle degerlendirilmeli")
    print(f"UYARI: mac {target_id} birlestirmesi CIFT MARUZIYET birakiyor "
          f"({len(acik)} acik kupon: {kupon}) — defter kaydi yazildi, kupon "
          "otomatik kapatilmadi (Y-10: tespit-odakli)")
    return n


# Merge'de hedefteki BOSLUKLARI kaynaktan dolduran OLCUM kolonlari.
#
# NEDEN VAR (2026-08-24, Amedspor vakasi): merge_match_records bagli
# kayitlari (odds/predictions/coupon_legs/...) tasiyip eski satiri SILIYORDU,
# ama matches'in kendi olcum kolonlarina hic dokunmuyordu. Capraz KAYNAK
# ikizlerinde iki satir birbirini TAMAMLAR — olculdu: 2026-08-16 Amed maci
# football-data satirinda hc=4 / xg_h=NULL, api-football satirinda
# xg_h=1.15 / hc=NULL tasiyordu. Katlama, silinen satirin olcumunu SESSIZCE
# yok ederdi; hangi satirin hedef oldugu ad yonune bagli oldugu icin
# kaybedilen kolon da rastgele degisirdi. YON YAPISALDIR: birlestirme
# bilgi-fakiri AF satirini HEDEF, bilgi-zengini FD satirini KAYNAK yapar.
#
# POLITIKA: HEDEF KAZANIR, kaynak yalnizca NULL'lari doldurur. Merge hicbir
# mevcut degeri EZMEZ; yalnizca bilgi ekler.
#
# ILK YARI (hthg/htag/htr) LISTEDE — ve bu bilincli bir DUZELTMEDIR.
# Ilk yazimda "skor" sayilip H2 gerekcesiyle disarida birakilmisti; inceleme
# turunda bunun YANLIS KOLONLARA uygulandigi olculdu: settle.sync_match_stats
# ilk yariyi hc/ac ile AYNI sorguda ve AYNI tetikleyiciyle arsiv ikizinden
# canli satira kopyalar (tetik 2026-08-25'te _KOL'dan TURETILIR hale geldi;
# bu yorum bilerek DIZE ALINTILAMAZ — bayat alinti kilidin kendi kuyrugunu
# isirmasi sinifidir, makas turunun dersi) — yani
# deponun KENDI kodu ilk yariyi bir OLCUM sayar, kapili bir sonuc degil.
# Tuketicileri de olcum tarafindadir: halves.estimate_rho, backtest-ht,
# htft_state (canli '+htft-c1' etiketi), Sonuclar sayfasinin IY kolonu.
#
# TAM ZAMAN SKORU (fthg/ftag/ftr) DISARIDA — gerekce buraya AITTIR:
# onlari settle.fetch_scores yazar ve yazim capraz-kaynak kapisina baglidir
# (34h tek-kaynak / 72h void); kupon sonuclanmasini ve N sayacini surerler.
# Merge'in o kapiyi yan yoldan atlatan bir skor yazim yolu acmasi istenmez.
# Boslukta kalan tam-zaman skoru, kapisiz doldurulmus skordan iyidir.
#
# xg_probed_at LISTEDE DEGIL — o bir OLCUM DEGIL, NEGATIF ONBELLEKTIR.
# xg._mark_probed'in anlami "istatistik soruldu, xG yoktu"; xg.af_pending_count
# ve backfill'in secim sorgusu onu '(xg_probed_at IS NULL OR xg_probed_at < ?)'
# ile ISTEK ATMAMA kosulu olarak okur (XG_PROBE_RETRY_DAYS=30). Yani bu kolonda
# NULL "henuz sorulmadi", dolu "sorma" demektir ve FAIL-SAFE YON TERSTIR:
# doldurmak bilgi eklemez, gelecekteki bir olcum FIRSATINI kaldirir. Ustelik
# capraz-kaynak vakasinda tasinan damga OLGUSAL OLARAK YANLIS olur — damga
# FD satirina "AF bu maci bilmiyor" diye basilir, oysa AF maci bilir ve
# yalnizca ikize eslemistir; merge o belirsizligi zaten cozer. Olculdu:
# xg_probed_at tasininca af_pending_count(T1,2026) 1 -> 0 dusuyor, yani
# hedefe 30 gun boyunca TEK istek atilmaz.
#
# KART KOLONLARI (hy/ay/hr/ar) LISTEDE — gerekce ilk yarininkiyle AYNI:
# bunlar kapili bir SONUC degil OLCUMDUR ve capraz-kaynak ikizinde tam da
# hc/ac gibi davranirlar (FD satiri kartli, AF satiri kartsiz gelir). Listede
# olmasalardi Amedspor sinifi bir katlama, silinen satirin kart olcumunu
# SESSIZCE yok ederdi — yani _merge_stat_backfill'in var olma sebebi olan
# hatanin birebir tekrari.
_MERGE_STAT_COLUMNS = ("hc", "ac", "hthg", "htag", "htr",
                       "hy", "ay", "hr", "ar",
                       "xg_h", "xg_a", "xg_source")


def _merge_stat_backfill(conn, target_id: int, old_id: int) -> list[str]:
    """Hedefteki NULL olcum kolonlarini kaynaktan doldurur. Dolan kolonlari doner."""
    kolonlar = ", ".join(_MERGE_STAT_COLUMNS)
    hedef = conn.execute(
        f"SELECT {kolonlar} FROM matches WHERE id=?", (target_id,)).fetchone()
    kaynak = conn.execute(
        f"SELECT {kolonlar} FROM matches WHERE id=?", (old_id,)).fetchone()
    if hedef is None or kaynak is None:
        return []
    dolan = [ad for ad, h, k in zip(_MERGE_STAT_COLUMNS, hedef, kaynak)
             if h is None and k is not None]
    if dolan:
        conn.execute(
            "UPDATE matches SET " + ", ".join(f"{ad}=?" for ad in dolan)
            + " WHERE id=?",
            (*[kaynak[_MERGE_STAT_COLUMNS.index(ad)] for ad in dolan], target_id))
    return dolan


def merge_match_records(conn, target_id: int, old_id: int) -> list[str]:
    """old_id macinin tum bagli kayitlarini target_id'ye tasir, kaydi siler.

    Ayni gercek macin kopya kayitlarini birlestirmek icindir (bkz.
    align_scheduled_match). Kupon ayaklari ve olcumler hedefe tasinir;
    odds/predictions/shadow_picks'te hedefle cakisan satirlar hedeftekiler
    lehine birakilir (tahminler hedefte daha guncel egitimle uretilmistir;
    shadow'da ilk-fiyat ilkesinden kucuk sapma kabul edilir). status_log
    da tasinir (Y-10 defter izi merge'de kaybolmaz — PST kaydi alan mac
    tam da tarih duzeltmesiyle merge'e giren mactir; CASCADE eskiden
    kaydi sessizce siliyordu, inceleme bulgusu).

    matches'in KENDI olcum kolonlari da _merge_stat_backfill ile hedefteki
    BOSLUKLARA doldurulur (2026-08-24 bulgusu): eskiden yalnizca bagli
    kayitlar tasiniyor, eski satir olcumleriyle birlikte siliniyordu.
    """
    _merge_exposure_check(conn, target_id, old_id)
    dolan = _merge_stat_backfill(conn, target_id, old_id)
    conn.execute("UPDATE coupon_legs SET match_id=? WHERE match_id=?",
                 (target_id, old_id))
    for table in ("odds", "predictions", "shadow_picks", "status_log"):
        conn.execute(f"UPDATE OR IGNORE {table} SET match_id=? WHERE match_id=?",
                     (target_id, old_id))
        conn.execute(f"DELETE FROM {table} WHERE match_id=?", (old_id,))
    conn.execute("DELETE FROM matches WHERE id=?", (old_id,))
    return dolan


def _align_renamed(conn, *, league, match_date, home_team, away_team,
                   external_id, tolerance_days: int) -> int:
    """Fikstur TAKIM ADI degisikligini mevcut kayda uygular.

    align_scheduled_match yalnizca TARIH kaymasini yakaliyordu; anahtari
    (lig, ev, deplasman) oldugundan saglayici bir takimin adini duzeltince
    eski kayit bulunamiyor, upsert IKINCI satir aciyor ve eskisi oranlariyla
    birlikte hayalet kayit olarak kaliyordu — tarih kaymasindaki 2026-07-24
    vakasinin (14 ciftte kopya, birinde cift kupon) kapsanmayan ekseni.

    Tespit IKI dar kuralla yapilir; ikisi de "ayni gercek mac" icin KESIN
    kanit ister, benzerlik/bulaniklik YOK:

      R1 (birincil) external_id ayni. Saglayicinin kendi mac kimligi;
         2026-07-29'da olculdu: id gunler boyunca sabit kaliyor. Yine de
         tek basina yeterli sayilmaz — Y-08 saglayicinin ayni mac icin
         YENI id yayinlayabildigini belgeliyor, o yuzden R2 var.
      R2 (yedek) ayni lig + TAM AYNI kickoff ani + takimlardan TAM BIRI
         ortak. Bir takim ayni anda iki maca cikamaz, dolayisiyla ortak
         takimli iki kayit ayni mactir.

    R2'de tarih toleransi BILEREK YOKTUR: ad ve tarihin ayni anda
    degismesine izin vermek kurali "yakin tarihli, bir takimi ortak iki
    mac" gibi MESRU cifitleri de yakalayacak kadar gevsetirdi. Rol degisimi
    (A-B -> B-A) de kapsam disidir: iki takim da ortaksa R2 eslesmez.
    """
    adaylar = []
    if external_id:
        adaylar = conn.execute(
            """SELECT id FROM matches
               WHERE league=? AND external_id=? AND status='scheduled'
                     AND (home_team!=? OR away_team!=?)
                     AND ABS(julianday(match_date) - julianday(?)) <= ?
               ORDER BY id""",
            (league, external_id, home_team, away_team, match_date,
             tolerance_days)).fetchall()
    if not adaylar:
        adaylar = conn.execute(
            """SELECT id FROM matches
               WHERE league=? AND match_date=? AND status='scheduled'
                     AND ((home_team=? AND away_team!=?)
                          OR (away_team=? AND home_team!=?))
               ORDER BY id""",
            (league, match_date, home_team, away_team,
             away_team, home_team)).fetchall()
    if not adaylar:
        return 0

    row = conn.execute(
        """SELECT id FROM matches
           WHERE league=? AND match_date=? AND home_team=? AND away_team=?""",
        (league, match_date, home_team, away_team)).fetchone()
    target = row[0] if row else None
    n = 0
    for (old_id,) in adaylar:
        if old_id == target:
            continue
        if target is None:
            conn.execute(
                """UPDATE matches SET home_team=?, away_team=?, match_date=?,
                       external_id=COALESCE(?, external_id) WHERE id=?""",
                (home_team, away_team, match_date, external_id, old_id))
            target = old_id
        else:
            merge_match_records(conn, target, old_id)
        n += 1
    return n


def align_scheduled_match(conn, *, league, match_date, home_team, away_team,
                          external_id=None, tolerance_days: int = 14) -> int:
    """Fikstur tarih degisikligini MEVCUT kayda uygular; kopya kaydi onler.

    The Odds API sezon fiksturunu once yer tutucu tarihle yayinlayip sonra
    kesinlestirir (saat kaymalari ve yeni event id dahil). matches'in UNIQUE
    anahtari tarihi icerdiginden dogrudan upsert yeni satir yaratirdi: ayni
    gercek mac iki kayit olur, mac-bazli maruziyet korumasi delinir ve
    hayalet kayit asla sonuclanmaz (2026-07-24 kesfi: 14 ciftte kopya,
    birinde cift kupon). Bu fonksiyon her event upsert'inden ONCE cagrilir:
    toleranstaki (varsayilan +-14 gun; sezonda ayni ciftin rovansi aylar
    sonra oldugundan guvenli) eski 'scheduled' kaydi yeni tarihe tasir;
    yeni tarihli kayit da zaten olusmussa ikisini birlestirir. Donus:
    islenen eski kayit sayisi.

    TAKIM ADI degisikligi ayri bir eksendir ve once _align_renamed ile
    ele alinir (2026-07-29); orada eski kaydin adlari yeni adlara tasindigi
    icin asagidaki tarih gecisi de dogru kayit uzerinde calisir.
    """
    n_ad = _align_renamed(conn, league=league, match_date=match_date,
                          home_team=home_team, away_team=away_team,
                          external_id=external_id,
                          tolerance_days=tolerance_days)
    olds = conn.execute(
        """SELECT id FROM matches
           WHERE league=? AND home_team=? AND away_team=? AND status='scheduled'
                 AND match_date != ?
                 AND ABS(julianday(match_date) - julianday(?)) <= ?
           ORDER BY id""",
        (league, home_team, away_team, match_date, match_date,
         tolerance_days)).fetchall()
    if not olds:
        if n_ad:
            conn.commit()
        return n_ad
    row = conn.execute(
        "SELECT id FROM matches WHERE league=? AND match_date=? AND home_team=? AND away_team=?",
        (league, match_date, home_team, away_team)).fetchone()
    target = row[0] if row else None
    n = 0
    for (old_id,) in olds:
        if target is None:
            conn.execute(
                """UPDATE matches SET match_date=?,
                       external_id=COALESCE(?, external_id) WHERE id=?""",
                (match_date, external_id, old_id))
            target = old_id
        else:
            merge_match_records(conn, target, old_id)
        n += 1
    conn.commit()
    return n + n_ad


def set_meta(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
    conn.commit()


def get_meta(conn, key: str, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def delete_meta(conn, key: str) -> bool:
    """Meta anahtarini siler; silinen satir olduysa True.

    Codex bulgu 3: xg_af_yok_* gibi KALICI bayraklarin geri donus yolu yoktu
    (set_meta vardi, karsiligi yoktu) — sağlayici sezonu sonradan yayinlarsa
    bayrak elle temizlenemiyordu. CLI karsiligi: fetch-xg --bayragi-sil."""
    cur = conn.execute("DELETE FROM meta WHERE key = ?", (key,))
    conn.commit()
    return cur.rowcount > 0


def upsert_prediction(conn, match_id, market, outcome, prob, model, created_at,
                      fallback=False, w_eff=None, p_a=None, p_b=None,
                      train_until=None, b_scales=None) -> None:
    conn.execute(
        """INSERT INTO predictions (match_id, market, outcome, prob, model,
                                    created_at, fallback, w_eff, p_a, p_b,
                                    train_until, b_scales)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(match_id, market, outcome, model) DO UPDATE SET
               prob = excluded.prob, created_at = excluded.created_at,
               fallback = excluded.fallback, w_eff = excluded.w_eff,
               p_a = excluded.p_a, p_b = excluded.p_b,
               train_until = excluded.train_until, b_scales = excluded.b_scales""",
        (match_id, market, outcome, prob, model, created_at, int(fallback),
         w_eff, p_a, p_b, train_until, b_scales),
    )


def insert_odds(conn, match_id, bookmaker, market, outcome, price, fetched_at) -> None:
    conn.execute(
        """INSERT OR IGNORE INTO odds (match_id, bookmaker, market, outcome, price, fetched_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (match_id, bookmaker, market, outcome, price, fetched_at),
    )
