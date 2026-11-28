"""Tarihsel xG toplama (yol haritasi #2; kaynak kesfi 2026-07-24).

Uc kaynak, uc ayri erisim modeli:
- Understat (E0/SP1/I1/F1): getLeagueData/{lig}/{sezon} ucu, X-Requested-With
  basligi sart; tek istekte tum sezon (bedava, sezon 2014'ten bugune).
- API-Football (T1=203, B1=144): mac basina 1 istatistik istegi; ucretsiz
  plan SADECE 2022-2024 sezonlari + gunde 100 / dakikada 10 istek. Toplama
  bu yuzden damlatmali ve KALDIGI YERDEN DEVAM EDER (xg'si dolu mac atlanir);
  gunluk rutin her sabah bir dilim ceker, ~3 haftada tamamlanir.
- football-data HxG/AxG (2026-08-29; yalniz 2026-27 dosyalari): dort FD
  feeder'i + T1/B1 PRO YEDEGI. Bu modulden DEGIL,
  football_data_uk._fd_xg_isle -> apply_rows yolundan yazilir (fill-only:
  buradaki iki kaynagin degeri ASLA ezilmez); kapsam ve olcek olcumu
  raporlar/fd_hxg_kesif_2026-08-29.md.

xG, matches tablosuna yazilir (xg_h/xg_a/xg_source) — korner (hc/ac) ile
ayni desen. Eslesmeyen mac SESSIZCE uydurulmaz, sayilir ve raporlanir;
takim adi bosluklari teams.ALIASES'a eklenerek kapatilir.

Kullanim amaci MODEL VALIDASYONU (cift sinav: kalibrasyon + kapili ROI);
canli akisa girisi ancak o sinavla olur.
"""

import time
from datetime import datetime, timedelta, timezone

import requests

from . import http_client, ingest_validation, teams

UNDERSTAT_LEAGUES = {"E0": "EPL", "SP1": "La_liga", "I1": "Serie_A", "F1": "Ligue_1"}
UNDERSTAT_FIRST_SEASON = 2021


def understat_seasons(today=None):
    """2021'den icinde bulunulan sezona kadar (sezonlar Agustos'ta baslar).

    Sabit listeydi (2021-2025) — sezon donusunde yeni sezon eklenmeyi
    unutunca canli xG hic akmazdi (2026-07-24 kontrolu); artik dinamik.
    """
    from datetime import date

    today = today or date.today()
    son = today.year if today.month >= 8 else today.year - 1
    return range(UNDERSTAT_FIRST_SEASON, son + 1)
APIFOOTBALL_LEAGUES = {"T1": 203, "B1": 144}
APIFOOTBALL_FIRST_SEASON = 2022


def apifootball_seasons(today=None):
    """2022'den icinde bulunulan sezona kadar, YENIDEN ESKIYE.

    Sabit (2024, 2023, 2022) idi — ucretsiz plan siniriydi. Pro planla
    (2026-07-25) sezon kisiti kalkti; plan ucretsize duserse kisitli sezonun
    fixtures istegi API hatasiyla doner ve o sezon atlanir (zarif dusus).
    Yeniden-eskiye sira bilincli: xG kapsami yeni sezonlarda daha iyi
    (T1 2022'de HIC yok — 2026-07-24 kesfi, 69 istek bosa gitti; artik
    meta bayragiyla atlanir).
    """
    from datetime import date

    today = today or date.today()
    son = today.year if today.month >= 8 else today.year - 1
    return tuple(range(son, APIFOOTBALL_FIRST_SEASON - 1, -1))
_NO_XG_PROBE = 10  # ilk N istatistik yanitinda xG yoksa sezonda xG yok say

# Codex bulgu 1 (2026-08-08 incelemesi, 2026-08-11'de canlida dogrulandi):
# xG'siz donen mac hicbir iz birakmiyordu, ayni istek ERTESI GUN tekrar
# atiliyordu. Olculen israf 12 istek/gun (T1/2024 3 + B1/2024 3 + B1/2023 6)
# — Pro'da %0,16, ucretsiz planda kotanin %12'si ve BIRIKIMLI. Sezon bazli
# _NO_XG_PROBE esigi bu sinifi hic yakalayamiyordu: backlog'lar 2/2/5,
# esik 10 asla dolmuyor.
#
# Cozum S1 (rapor onerisi): isaret MAC bazina iner ve YASLANIR. Sagayici
# istatistigi sonradan yayinlarsa (sezon aci haftasi / playoff maclari tam
# bu sinifti) mac RETRY_DAYS sonra kendiliginden yeniden denenir — yani
# bulgu 3'un "tek yonlu bayrak" sikayeti bu eksende de kapanir.
XG_PROBE_RETRY_DAYS = 30


# Codex bulgu 5: API-Football, kod tabaninin "sessiz basarisizlik BAGIRMALI"
# kalibinin TEK istisnasiydi — odds-api'nin kota/401 raporlamasinin karsiligi
# AF'de hic yoktu. Iki meta damgasi tutulur; monitor son DENEMENIN sonucunu
# okur. Yas TEK BASINA alarm sebebi DEGILDIR: backlog bosken AF'ye hic istek
# gitmez ve damga mesru sekilde eskir — alarm yalnizca "son deneme
# BASARISIZ" halinde calar (yanlis pozitif uretmeyen tek kural).
AF_OK_META = "af_son_basarili"
AF_HATA_META = "af_son_hata"


def af_saglik_kaydet(conn, ok: bool, mesaj: str = "") -> None:
    from . import db as db_mod

    damga = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if ok:
        db_mod.set_meta(conn, AF_OK_META, damga)
    else:
        db_mod.set_meta(conn, AF_HATA_META, f"{damga} {mesaj}"[:500])


def _probe_fresh_since(now=None) -> str:
    """Bu UTC gununden ITIBAREN atilan prob 'taze' sayilir (yeniden denenmez)."""
    now = now or datetime.now(timezone.utc)
    return (now - timedelta(days=XG_PROBE_RETRY_DAYS)).strftime("%Y-%m-%d")


def _mark_probed(conn, mid: int, now=None) -> None:
    """Maca 'istatistigi soruldu, xG yoktu' damgasi (UTC gunu — I-04 ilkesi)."""
    now = now or datetime.now(timezone.utc)
    conn.execute("UPDATE matches SET xg_probed_at = ? WHERE id = ?",
                 (now.strftime("%Y-%m-%d"), mid))


def af_pending_count(conn, league: str, season: int, now=None) -> int:
    """Sezonda xG'si eksik ve YAKINDA PROBLANMAMIS mac sayisi.

    backfill bunu okur: sayi 0 ise sezon icin /fixtures istegi bile
    ATILMAZ. Eskiden ham 'xG'si eksik mac' sayilirdi, o yuzden kalici
    sikisan maclar her gun bir fixtures + N istatistik istegi harciyordu."""
    return conn.execute(
        """SELECT COUNT(*) FROM matches
           WHERE league = ? AND ftr IS NOT NULL AND xg_h IS NULL
                 AND source != 'the-odds-api'
                 AND match_date BETWEEN ? AND ?
                 AND (xg_probed_at IS NULL OR xg_probed_at < ?)""",
        (league, f"{season}-07-01", f"{season + 1}-07-01",
         _probe_fresh_since(now))).fetchone()[0]
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
       "X-Requested-With": "XMLHttpRequest"}


def _find_match(conn, league: str, day: str, home: str, away: str):
    """Lig + tarih(+-1 gun) + iki takim adi eslesmesiyle DB macini bulur.

    Tarih penceresi tutmazsa (ertelenen mac kaynaklarda farkli gune
    yazilabilir) ayni sezon yarisinda (+-270 gun) BENZERSIZ ev-deplasman
    cifti aranir — cift sezonda bir kez oynandigi icin tekillik guvenli,
    birden fazla aday cikarsa uydurmak yerine eslesmemis sayilir.
    """
    d = datetime.strptime(day, "%Y-%m-%d")
    # birincil pencere +-3 gun: kaynaklar ayni maci 1-2 gun farkli yazabiliyor
    # (ayni cift 3 gun icinde iki kez oynanamaz, guvenli); tutmazsa sezon
    # yarisi genisliginde benzersiz cift aramasi. Birden cok aday tutarsa
    # TAM TARIH eslesmesi kazanir; o da tekillestirmezse uydurmak yerine
    # eslesmemis sayilir — bulanik ad eslemesi komsu maclari da tutturabilir
    # ('Atletico Madrid' normalize'da 'real' gurultu dusmesiyle 'Real
    # Madrid'e de uyar; 2026-07-24: Bilbao-Atletico xG'si 3 gun onceki
    # Bilbao-Real macina yazilmisti).
    for genislik in (3, 270):
        # yalniz GECMIS-VERI evreni: canli sezonda ayni mac odds-api
        # kaydinda da (settled) bulunur — iki aday tam-tarih kuralini
        # kilitler ve xG yanlis evrene yazilabilirdi. Model egitimi
        # finished/gecmis kayitlari kullanir; xG oraya yazilir.
        cands = conn.execute(
            """SELECT id, home_team, away_team, date(match_date) FROM matches
               WHERE league = ? AND source != 'the-odds-api'
                     AND date(match_date) BETWEEN date(?) AND date(?)""",
            (league, (d - timedelta(days=genislik)).strftime("%Y-%m-%d"),
             (d + timedelta(days=genislik)).strftime("%Y-%m-%d"))).fetchall()
        bulunan = [(mid, gun) for mid, h, a, gun in cands
                   if teams.map_name(home, [h]) and teams.map_name(away, [a])]
        if not bulunan:
            continue
        if len(bulunan) == 1:
            return bulunan[0][0]
        tam = [mid for mid, gun in bulunan if gun == day]
        return tam[0] if len(tam) == 1 else None
    return None


# H3 girdi kapisi (5. bagimsiz inceleme, 2026-08-14). TAVAN VERIDEN
# SECILDI (canli defter, 2026-08-15: 9.346 mac / 18.692 takim-maci xG'si):
# olculen azami 7,11 (Elche-Barcelona, understat), 6'nin uzerinde 5 gozlem,
# 8'in uzerinde SIFIR, negatif SIFIR. 10,0 tavani olculen azaminin ~1,4
# katidir — hicbir mesru degeri elemez, ama bozuk girdiyi keser.
#
# ASIL TEHLIKE `inf` DEGIL SESSIZ BUYUK DEGER: `inf` gunluk tahmin isini
# gurultuyle olduruyor (RuntimeError: ABNORMAL, 0 tahmin satiri), oysa tek
# bir sonlu-ama-absurd satir (1e9) xg_model'in kaynak olcegini
# 0,9667 -> 8,23e-07'ye cokertiyor ve O KAYNAKTAN GELEN HER SATIRI yeniden
# olcekliyor: uctan uca olculdu, pH 0,3276 -> 0,1685, over2.5 0,4537 ->
# 0,2298, istisna yok, uyari yok, 7 tahmin satiri normal gibi yazildi.
# backtest.load_league'de tarih penceresi olmadigi icin etki KALICI.
#
# Kapi TEK BOGAZ NOKTASINA konuldu: understat (apply_rows) ve api-football
# yollarinin ikisi de buradan yazar, yani yeni bir kaynak eklense de
# kapiyi atlayamaz.
MAX_XG = 10.0


def _gecerli_xg(deger, nerede: str) -> float | None:
    """Sonlu ve [0, MAX_XG] araliginda mi — degilse None (ve GORUNUR uyari).

    Eleme sessiz olamaz: "kac satir elendi" sayisi cagiranin stats'inda
    doner, yoksa bozuk kaynak 'islendi' diye raporlanirdi.
    """
    try:
        return ingest_validation.finite_number(
            deger, name=nerede, minimum=0.0, maximum=MAX_XG)
    except ingest_validation.IngestValidationError as e:
        print(f"  UYARI: xG girdisi ELENDI ({e}); deger: {deger!r}")
        return None


def _write_xg(conn, mid: int, xg_h: float, xg_a: float, source: str) -> bool:
    """xG'yi yazar; girdi kapisindan gecmezse YAZMAZ ve False doner."""
    h = _gecerli_xg(xg_h, f"{source} mac {mid} xg_h")
    a = _gecerli_xg(xg_a, f"{source} mac {mid} xg_a")
    if h is None or a is None:
        return False
    conn.execute(
        "UPDATE matches SET xg_h = ?, xg_a = ?, xg_source = ? WHERE id = ?",
        (h, a, source, mid))
    return True


def understat_rows(data: dict) -> list[dict]:
    """getLeagueData yanitindan sonuclanmis maclarin xG satirlari."""
    rows = []
    for m in data.get("dates", []):
        if not m.get("isResult"):
            continue
        try:
            rows.append({"day": str(m["datetime"])[:10],
                         "home": m["h"]["title"], "away": m["a"]["title"],
                         "xg_h": float(m["xG"]["h"]), "xg_a": float(m["xG"]["a"])})
        except (KeyError, TypeError, ValueError):
            continue
    return rows


def apply_rows(conn, league: str, rows: list[dict], source: str,
               overwrite: bool = False) -> dict:
    """xG satirlarini DB maclarina isler; (islenen, eslesmeyen) sayar.

    'elenen': girdi kapisindan (H3) gecmeyen satirlar — GORUNUR sayilir,
    yoksa bozuk kaynak 'islendi' diye raporlanirdi.
    """
    stats = {"updated": 0, "unmatched": 0, "skipped": 0, "elenen": 0}
    filled = {r[0] for r in conn.execute(
        "SELECT id FROM matches WHERE league = ? AND xg_h IS NOT NULL",
        (league,))}
    for r in rows:
        mid = _find_match(conn, league, r["day"], r["home"], r["away"])
        if mid is None:
            stats["unmatched"] += 1
            continue
        if mid in filled and not overwrite:
            stats["skipped"] += 1
            continue
        if not _write_xg(conn, mid, r["xg_h"], r["xg_a"], source):
            stats["elenen"] += 1
            continue
        stats["updated"] += 1
    conn.commit()
    return stats


def fetch_understat(conn, league: str, season: int, timeout: int = 30) -> dict:
    code = UNDERSTAT_LEAGUES[league]
    try:
        resp = http_client.get(
            f"https://understat.com/getLeagueData/{code}/{season}",
            headers=_UA, timeout=timeout,
            max_response_bytes=ingest_validation.MAX_RESPONSE_BYTES)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError) as e:
        print(f"  {league}/{season}: Understat cekilemedi — {e}")
        return {"updated": 0, "unmatched": 0, "skipped": 0, "hata": True}
    return apply_rows(conn, league, understat_rows(data), "understat")


# xG stat anahtari izin listesi (O-12): 'expected' GECEN her alan degil —
# expected_assists / expected_goals_against gibi metrikler xG sanilmasin.
# AF'nin dogrulanmis etiketi 'expected_goals' (2026-07-24 T1 testi, 7/7).
_XG_STAT_KEYS = {"expected_goals", "xg"}


def _af_expected_goals(stat_response: list) -> dict:
    """/fixtures/statistics yanitindan takim_id -> xG."""
    out = {}
    for taraf in stat_response:
        for s in taraf.get("statistics", []):
            key = str(s.get("type", "")).strip().lower().replace(" ", "_")
            if key in _XG_STAT_KEYS:
                try:
                    out[taraf["team"]["id"]] = float(s["value"])
                except (KeyError, TypeError, ValueError):
                    pass
    return out


def fetch_apifootball(conn, league: str, season: int, limit: int,
                      sleep_s: float = 6.5, now=None) -> dict:
    """T1/B1 icin damlatmali xG toplama; limit kadar istatistik istegi harcar.

    Donus stats'ina 'requests' anahtari eklenir (fixtures listesi dahil).
    xg'si dolu maclar sorgulanmaz — komut kaldigi yerden devam eder;
    xG'siz donen mac damgalanir (XG_PROBE_RETRY_DAYS) ve o sure boyunca
    yeniden sorulmaz.
    """
    from . import api_football as af
    from . import db as db_mod

    stats = {"updated": 0, "unmatched": 0, "requests": 0, "kalan": 0,
             "damgali": 0}
    if limit <= 0:
        return stats
    bayrak = f"xg_af_yok_{league}_{season}"
    if db_mod.get_meta(conn, bayrak):
        return stats | {"xg_yok": True}
    lid = APIFOOTBALL_LEAGUES[league]
    # Codex bulgu 6: sayac eskiden BASARIDAN SONRA artiyordu — basarisiz
    # istek gercek kota harcar ama butceden dusmezdi. Istek atilmadan once
    # sayilir; boylece 'budget -= s["requests"]' gercegi gosterir.
    stats["requests"] += 1
    try:
        r = af._get("/fixtures", league=lid, season=season)
        r = af.dogrula_fikstur(r, f"{league}/{season} xg")
    except af.ApiFootballError as e:
        print(f"  {league}/{season}: fixtures alinamadi — {e}")
        af_saglik_kaydet(conn, False, f"{league}/{season} fixtures: {e}")
        return stats | {"hata": True}
    af_saglik_kaydet(conn, True)
    fixtures = [f for f in r.get("response", [])
                if f["fixture"]["status"]["short"] == "FT"]

    taze_sinir = _probe_fresh_since(now)
    # DB'de xg'si eksik VE yakinda problanmamis maclara eslesen fixture'lar
    bekleyen = []
    gorulen_ids = set()
    for f in fixtures:
        day = f["fixture"]["date"][:10]
        mid = _find_match(conn, league, day,
                          f["teams"]["home"]["name"], f["teams"]["away"]["name"])
        if mid is None:
            stats["unmatched"] += 1
            continue
        gorulen_ids.add(mid)
        row = conn.execute(
            "SELECT xg_h, xg_probed_at FROM matches WHERE id = ?",
            (mid,)).fetchone()
        if row and row[0] is not None:
            continue
        if row and row[1] and row[1] >= taze_sinir:
            stats["damgali"] += 1  # yakinda soruldu, xG yoktu — tekrar sorma
            continue
        bekleyen.append((f, mid))

    # /fixtures yaniti o lig+sezon icin OTORITEDIR: bekleyen macimiz yanitta
    # HIC gecmiyorsa "AF bu maci bilmiyor" bilgisidir ve damgayi hak eder.
    # CANLI KOPYA PROVASINDA OLCULDU (2026-08-11): B1/2023'te tam boyle bir
    # mac var (DB'de 6 bekleyen, AF fiksturune eslesen 5). Damgalanmasaydi
    # af_pending_count HIC sifirlanmaz, backfill her gun 1 fixtures istegi
    # harcamaya devam ederdi — yani duzeltme 12->0 degil 12->1 kalirdi.
    # Bos yanitta ASLA damgalanmaz: bozuk/degradeli yanit tum sezonu
    # sessizce kapatabilirdi.
    if fixtures:
        for (mid,) in conn.execute(
                """SELECT id FROM matches
                   WHERE league = ? AND ftr IS NOT NULL AND xg_h IS NULL
                         AND source != 'the-odds-api'
                         AND match_date BETWEEN ? AND ?
                         AND (xg_probed_at IS NULL OR xg_probed_at < ?)""",
                (league, f"{season}-07-01", f"{season + 1}-07-01", taze_sinir)):
            if mid not in gorulen_ids:
                _mark_probed(conn, mid, now)
                stats["af_bilmiyor"] = stats.get("af_bilmiyor", 0) + 1

    xg_gorulmedi = 0
    for f, mid in bekleyen:
        if stats["requests"] >= limit:
            break
        time.sleep(sleep_s)  # dakikada 10 istek siniri
        stats["requests"] += 1  # bulgu 6: istekten ONCE
        try:
            ist = af._get("/fixtures/statistics", fixture=f["fixture"]["id"])
            ist = af.dogrula_yanit(ist, f"{league}/{season} istatistik")
        except af.ApiFootballError as e:
            print(f"  {league}/{season}: istatistik hatasi — {e}")
            af_saglik_kaydet(conn, False, f"{league}/{season} istatistik: {e}")
            break
        af_saglik_kaydet(conn, True)
        xg = _af_expected_goals(ist.get("response", []))
        h_id = f["teams"]["home"]["id"]
        a_id = f["teams"]["away"]["id"]
        if h_id in xg and a_id in xg:
            if _write_xg(conn, mid, xg[h_id], xg[a_id], "api-football"):
                stats["updated"] += 1
                if stats["updated"] % 25 == 0:
                    conn.commit()  # saatlik dokum yarida kalirsa ilerleme kaybolmasin
                continue
            # H3: kaynak xG dondurdu ama deger kapiyi gecmedi. Maci
            # damgalariz — bozuk deger yarin da bozuk gelir ve damgasiz
            # birakmak "her gun 1 istek" sinifini (migration 3 ile
            # kapatilan bulgu) geri acardi. 'xg_gorulmedi' sayacina
            # GIRMEZ: sezon kapsanmiyor demek degil, bu satir bozuk demek.
            stats["elenen"] = stats.get("elenen", 0) + 1
            _mark_probed(conn, mid, now)
            continue
        # xG YOK: maci damgala (bulgu 1) — bu istek yarin tekrarlanmayacak
        _mark_probed(conn, mid, now)
        stats["damgali"] += 1
        if not stats["updated"]:
            # sezon basindan beri tek xG gorulmediyse kaynak bu sezonu
            # kapsamiyor demektir: kota yakmayi birak, kalici isaretle
            xg_gorulmedi += 1
            if xg_gorulmedi >= _NO_XG_PROBE:
                # I-04: naif yerel tarih UTC ilkesinin tek istisnasiydi —
                # meta bayragi da UTC gunuyle yazilir
                db_mod.set_meta(conn, bayrak,
                                (now or datetime.now(timezone.utc))
                                .strftime("%Y-%m-%d"))
                print(f"  {league}/{season}: ilk {xg_gorulmedi} macta xG yok — "
                      "sezon API-Football'da kapsanmiyor, kalici atlanacak. "
                      f"Geri almak icin: fetch-xg --bayragi-sil {league} {season}")
                stats["xg_yok"] = True
                break
    conn.commit()
    stats["kalan"] = 0 if stats.get("xg_yok") else max(0, len(bekleyen) - stats["updated"])
    return stats


def coverage(conn) -> list[tuple]:
    """Lig bazinda xG kapsami (bitmis maclar, 2021-08 sonrasi).

    Odds-api kayitlari sayilmaz: canli sezonda ayni mac orada da (settled)
    bulunur — kapsam yuzdesini yapay dusururdu; xG gecmis-evren kaydindadir."""
    return conn.execute(
        """SELECT league, COUNT(*) AS n,
                  SUM(CASE WHEN xg_h IS NOT NULL THEN 1 ELSE 0 END) AS dolu
           FROM matches
           WHERE ftr IS NOT NULL AND match_date >= '2021-08-01'
                 AND source != 'the-odds-api'
                 AND league IN ('E0','SP1','I1','F1','T1','B1')
           GROUP BY league ORDER BY league""").fetchall()


def print_coverage(conn) -> None:
    print("\n  xG kapsami (2021-08'den beri bitmis maclar):")
    for league, n, dolu in coverage(conn):
        print(f"    {league:4s}: {dolu:5d}/{n:5d}  (%{100 * dolu / n:.0f})")


def probe_status(conn, now=None) -> dict:
    """xG prob defterinin ozeti: damgali maclar + acik sezon bayraklari.

    Bulgu 3'un gorunurluk ayagi: kalici bayrak eskiden HICBIR yerde
    raporlanmiyordu — 'neden bu sezon hic denenmiyor' sorusunun cevabi
    yalnizca DB'yi elle sorgulayarak bulunabiliyordu."""
    taze = _probe_fresh_since(now)
    damgali = conn.execute(
        """SELECT league, COUNT(*), MIN(xg_probed_at), MAX(xg_probed_at)
           FROM matches WHERE xg_probed_at IS NOT NULL AND xg_h IS NULL
           GROUP BY league ORDER BY league""").fetchall()
    bayraklar = conn.execute(
        "SELECT key, value FROM meta WHERE key LIKE 'xg_af_yok_%' "
        "ORDER BY key").fetchall()
    taze_n = conn.execute(
        "SELECT COUNT(*) FROM matches WHERE xg_probed_at >= ? AND xg_h IS NULL",
        (taze,)).fetchone()[0]
    return {"damgali": damgali, "bayraklar": bayraklar, "taze_n": taze_n,
            "taze_sinir": taze}


def print_probe_status(conn, now=None) -> None:
    st = probe_status(conn, now)
    print(f"\n  xG prob defteri (yeniden deneme {XG_PROBE_RETRY_DAYS} gun):")
    if not st["damgali"]:
        print("    damgali mac yok")
    for league, n, ilk, son in st["damgali"]:
        print(f"    {league:4s}: {n:4d} damgali mac  (ilk {ilk}, son {son})")
    print(f"    bunlarin {st['taze_n']} tanesi TAZE "
          f"(>= {st['taze_sinir']}) — bugun istek harcamaz")
    if st["bayraklar"]:
        print("  Kalici sezon bayraklari (fetch-xg --bayragi-sil ile silinir):")
        for key, value in st["bayraklar"]:
            print(f"    {key} = {value}")


def _eksik_understat_sezonlari(conn, league: str, today=None) -> set[int]:
    """xG'si eksik bitmis maclarin sezonlari (Understat kapsami icinde).

    Sezon yili Agustos pivotuyla mac tarihinden turetilir; kapsam disi
    (2021 oncesi / gelecek) sezonlar elenir."""
    gecerli = set(understat_seasons(today))
    sezonlar = set()
    # kanonik politika (O-12 karsi-degerlendirme): OA ikizi xG almaz
    # (_find_match source filtresi) — eksik sayilirsa sezon hic tamamlanmaz,
    # her gun bosa istek atilirdi
    for (t,) in conn.execute(
            """SELECT date(match_date) FROM matches
               WHERE league = ? AND ftr IS NOT NULL AND xg_h IS NULL
                     AND source != 'the-odds-api'
                     AND match_date >= '2021-08-01'""", (league,)):
        yil, ay = int(t[:4]), int(t[5:7])
        sezonlar.add(yil if ay >= 8 else yil - 1)
    return sezonlar & gecerli


def backfill(conn, api_limit: int = 90, sleep_s: float = 6.5) -> None:
    """Tarihsel toplama: Understat (tek seferde) + API-Football dilimi.

    Gunluk rutinden api_limit kadar cagrilir; API-Football backlog'u
    bitince istek harcamaz (fixtures kontrolu de atlanir). sleep_s
    varsayilani ucretsiz plan hiz siniri (10/dk) icindir; Pro planda
    dusurulebilir (CLI --bekleme).
    """
    for league in UNDERSTAT_LEAGUES:
        # yalniz EKSIGI OLAN sezonlar cekilir: sezon icinde her gun tek
        # istek (guncel sezon) yeter; tarihi tek-tuk eksikler (or. Understat
        # sonradan islerse) kendi sezonlariyla taranmaya devam eder
        for season in sorted(_eksik_understat_sezonlari(conn, league)):
            s = fetch_understat(conn, league, season)
            # H3: elenen satir SESSIZ dusmez — 'updated/unmatched' sifir
            # olsa bile eleme varsa satir basilir, yoksa bozuk kaynak
            # "saglayici henuz yayinlamadi" ile ayirt edilemezdi.
            if s.get("updated") or s.get("unmatched") or s.get("elenen"):
                elendi = f", {s['elenen']} ELENDI" if s.get("elenen") else ""
                print(f"  {league}/{season} (understat): {s['updated']} islendi, "
                      f"{s['unmatched']} eslesmedi{elendi}")
    budget = api_limit
    for league in APIFOOTBALL_LEAGUES:
        for season in apifootball_seasons():
            if budget <= 2:
                break
            # Codex bulgu 1: ham "xG'si eksik mac" sayilirsa kalici sikisan
            # maclar her gun bir /fixtures + N istatistik istegi harcar.
            # Yakinda problanmislar dusuldugunde sayi 0'a inip sezon
            # TAMAMEN atlanir — fixtures istegi bile atilmaz.
            if not af_pending_count(conn, league, season):
                continue
            s = fetch_apifootball(conn, league, season, limit=budget,
                                  sleep_s=sleep_s)
            budget -= s["requests"]
            damga = f", {s['damgali']} damgali" if s.get("damgali") else ""
            if s.get("af_bilmiyor"):
                damga += f", {s['af_bilmiyor']} AF'de yok"
            if s.get("elenen"):   # H3 girdi kapisi
                damga += f", {s['elenen']} ELENDI"
            print(f"  {league}/{season} (api-football): {s['updated']} islendi, "
                  f"{s['unmatched']} eslesmedi, {s['kalan']} bekliyor{damga} "
                  f"({s['requests']} istek)")
    print_coverage(conn)
