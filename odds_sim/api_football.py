"""API-Football (api-sports.io) istemcisi.

football-data.co.uk'dan (ve GitHub aynasindan) alinamayan liglerin — basta
Super Lig — gecmis mac sonuclarini ceker. Ucretsiz plan: gunde 100 istek,
dakikada 10 istek; erisilebilen sezonlar plana gore kisitli olabilir
(kisitli sezonlarda API hata dondurur, o sezon atlanir).

Anahtar .env dosyasindaki API_FOOTBALL_KEY'den okunur
(ucretsiz kayit: https://www.api-football.com).
"""

import os
import time

import requests

from . import http_client
from . import ingest_validation
from . import zaman

BASE_URL = "https://v3.football.api-sports.io"

# football-data kaynaklarindan gelmeyen ligler icin API-Football lig kimlikleri
# (kimlikler /leagues ucundan dogrulandi, 2026-07)
LEAGUE_IDS = {
    "T1": 203,    # Turkiye Super Lig
    "N1": 88,     # Hollanda Eredivisie
    "P1": 94,     # Portekiz Primeira Liga
    "B1": 144,    # Belcika Jupiler Pro Lig
    "G1": 197,    # Yunanistan Super Lig 1
    # alt ligler: yeni cikan takimlari gercek veriyle dereceleyebilmek icin
    "T1B": 204,   # TFF 1. Lig
    "E0B": 40,    # Ingiltere Championship
    "D1B": 79,    # Almanya 2. Bundesliga
    "SP1B": 141,  # Ispanya Segunda Division
    "I1B": 136,   # Italya Serie B
    "F1B": 62,    # Fransa Ligue 2
    # 2026-08-08 Hakan onayi (raporlar/b1b_mini_sinav_2026-08-08.md):
    # B1 feeder'siz TEK takip ligiydi, Beveren sinifi terfiler varsayilana
    # dusuyordu. Kimlik /leagues'ten dogrulandi; kapsam 2016-2026.
    "B1B": 145,   # Belcika Challenger Pro League
}

_FINISHED_STATUSES = {"FT", "AET", "PEN"}

# Y-10 durum probu kapsami: LEAGUE_IDS + football-data kapsamindaki bes
# buyuk lig. Bilerek AYRI sozluk — LEAGUE_IDS fetch-history'nin AF-yedek
# yolunu da secer; E0/D1/SP1/I1/F1'i oraya eklemek tarihsel ingest
# davranisini degistirirdi. Kimlikler iki gercek koşumda dogrulandi
# (arastirma/kapsam_denetimi.py 2026-07-25 + h2_fikstur_cek.py 2026-07-28).
PROBE_LEAGUE_IDS = {**LEAGUE_IDS,
                    "E0": 39, "D1": 78, "SP1": 140, "I1": 135, "F1": 61}

# Saglayici durum kisaltmalarinin siniflari (Y-10):
POSTPONED_STATUSES = {"PST", "TBD", "SUSP", "INT"}   # ertelendi/askida
CANCELLED_STATUSES = {"CANC", "ABD", "AWD", "WO"}    # oynanmayacak


def fixture_statuses(league: str, date_from: str, date_to: str,
                     season: int) -> list[dict]:
    """Lig + tarih araligindaki fiksturlerin saglayici durumlari (Y-10).

    Doner: [{home, away, kickoff, status, goals_h, goals_a}]. 1 istek.
    Plan kisitinda/agda hata ApiFootballError olarak yukselir — cagiran
    zarifce atlar (durum probu opsiyonel katmandir, rutini kesmez).
    """
    if league not in PROBE_LEAGUE_IDS:
        raise ApiFootballError(f"{league}: durum probu icin lig kimligi yok")
    data = _get("/fixtures", league=PROBE_LEAGUE_IDS[league], season=season,
                **{"from": date_from, "to": date_to})
    data = dogrula_fikstur(data, f"{league}/{season} durum probu")
    out = []
    for fx in data.get("response", []):
        out.append({
            "home": fx["teams"]["home"]["name"],
            "away": fx["teams"]["away"]["name"],
            "kickoff": fx["fixture"]["date"],
            "status": fx["fixture"]["status"]["short"],
            "goals_h": fx["goals"]["home"],
            "goals_a": fx["goals"]["away"],
        })
    return out


class ApiFootballError(Exception):
    pass


def dogrula_yanit(data: dict, etiket: str) -> dict:
    """Kabuk dogrulamasi; hatayi ApiFootballError'a indirger (bkz. dogrula_fikstur)."""
    try:
        return ingest_validation.validate_api_response(data)
    except ingest_validation.IngestValidationError as exc:
        raise ApiFootballError(f"{etiket}: yanit dogrulamasi basarisiz - {exc}") from None


def dogrula_fikstur(data: dict, etiket: str) -> dict:
    """Fikstur yanitini olay bazinda eler ve hatayi ApiFootballError'a indirger.

    Iki nedenle: (1) cagiranlar (fetch_history, xg.fetch_apifootball) yalniz
    ApiFootballError yakalar — ham IngestValidationError onlarin 'devam et'
    korumasini asip rutini oldururdu; (2) tek bozuk fikstur tum sezonu
    dusurmemeli. Toptan bozulma yine reddedilir."""
    try:
        data, elenen = ingest_validation.valid_api_fixtures(data)
    except ingest_validation.IngestValidationError as exc:
        raise ApiFootballError(
            f"{etiket}: fikstur dogrulamasi basarisiz - {exc}") from None
    if elenen:
        print(f"  UYARI {etiket}: {elenen} fikstur dogrulamadan gecmedi, atlandi")
    return data


def _api_key() -> str:
    key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not key:
        raise ApiFootballError(
            "API_FOOTBALL_KEY bulunamadi. https://www.api-football.com adresinden "
            "ucretsiz anahtar alip .env dosyasina API_FOOTBALL_KEY=... olarak ekleyin."
        )
    return key


def has_key() -> bool:
    return bool(os.environ.get("API_FOOTBALL_KEY", "").strip())


def _get(path: str, **params) -> dict:
    correlation = ingest_validation.request_id()
    try:
        resp = http_client.get(BASE_URL + path, params=params,
                               headers={"x-apisports-key": _api_key()},
                               max_response_bytes=ingest_validation.MAX_RESPONSE_BYTES)
        if resp.status_code == 429:  # dakikalik hiz siniri: bekleyip bir kez tekrar dene
            time.sleep(61)
            resp = http_client.get(BASE_URL + path, params=params,
                                   headers={"x-apisports-key": _api_key()},
                                   max_response_bytes=ingest_validation.MAX_RESPONSE_BYTES)
        if resp.status_code >= 400:
            raise ApiFootballError(
                f"API-Football HTTP {resp.status_code} dondurdu "
                f"(istek kimligi: {correlation}).")
        data = ingest_validation.json_response(resp, "api-football", dict)
        data = ingest_validation.validate_api_response(data)
        ingest_validation.snapshot_json("api-football", data)
    except ApiFootballError:
        raise
    except (requests.RequestException, ingest_validation.IngestValidationError, OSError):
        # ag/HTTP/bozuk-JSON hatalari tek tipe indirgenir: cagiranlar
        # (fetch_history, xg.fetch_apifootball) ApiFootballError yakalayip
        # kaldigi yerden devam eder — uzun dokumde ham HTTPError akisi
        # kirip o ana kadarki ilerlemeyi riske atmasin
        raise ApiFootballError(
            f"API-Football istegi veya yanit dogrulamasi basarisiz "
            f"(istek kimligi: {correlation}).") from None
    if data.get("errors"):
        raise ApiFootballError(
            f"API-Football saglayici hatasi dondurdu "
            f"(istek kimligi: {correlation}).")
    return data


def fetch_season(conn, league: str, start_year: int) -> int:
    """Bir sezonun bitmis maclarini indirir. Kaydedilen mac sayisini dondurur.

    start_year: sezonun basladigi yil (2023 -> 2023-24 sezonu).
    """
    from . import db, teams
    from .football_data_uk import _known_history_teams

    league_id = LEAGUE_IDS[league]
    season_code = f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"
    # Saglayici adi HAM yazilirdi; ayni kulup sezondan sezona farkli
    # yazilinca (2024-25 D1B ingest'i "1. FC Kaiserslautern", oncekiler
    # "FC Kaiserslautern") ikinci bir takim kimligi olusup model ratingi
    # boluyordu — 2026-07-28'de D1B'de 8, I1B'de 2 vaka (bkz. team_merge).
    # football_data_uk.store_season'daki kanoniklestirmenin AYNISI burada da
    # uygulanir. Evren sezon basinda bir kez okunur; eslesmeyen ad (gercekten
    # yeni/terfi eden takim) aynen girer.
    known = _known_history_teams(conn, league)
    _canon_cache: dict[str, str] = {}

    def _canon(name: str) -> str:
        ad = name.strip()
        if ad not in _canon_cache:
            _canon_cache[ad] = teams.canonical_name(ad, known)
        return _canon_cache[ad]

    page, saved = 1, 0
    while True:
        # ucretsiz plan 'page' parametresini reddediyor; ilk istekte gonderilmez
        params = {"league": league_id, "season": start_year}
        if page > 1:
            params["page"] = page
        data = _get("/fixtures", **params)
        data = dogrula_fikstur(data, f"{league}/{start_year}")
        for fx in data["response"]:
            if fx["fixture"]["status"]["short"] not in _FINISHED_STATUSES:
                continue
            hg, ag = fx["goals"]["home"], fx["goals"]["away"]
            if hg is None or ag is None:
                continue
            ftr = "H" if hg > ag else ("A" if ag > hg else "D")
            ht = fx.get("score", {}).get("halftime", {})
            hthg, htag = ht.get("home"), ht.get("away")
            htr = None
            if hthg is not None and htag is not None:
                htr = "H" if hthg > htag else ("A" if htag > hthg else "D")
            db.upsert_match(
                conn,
                league=league,
                season=season_code,
                match_date=fx["fixture"]["date"][:10],
                home_team=_canon(fx["teams"]["home"]["name"]),
                away_team=_canon(fx["teams"]["away"]["name"]),
                fthg=int(hg), ftag=int(ag), ftr=ftr,
                hthg=hthg, htag=htag, htr=htr,
                status="finished",
                source="api-football",
                external_id=str(fx["fixture"]["id"]),
            )
            saved += 1
        paging = data.get("paging", {})
        if paging.get("current", 1) >= paging.get("total", 1):
            break
        page += 1
        time.sleep(6)  # ucretsiz plan: dakikada 10 istek
    conn.commit()
    return saved


def fetch_history(conn, league: str, season_codes: list[str]) -> int:
    """Verilen sezon kodlarini ('2122' gibi) indirir. Toplam mac sayisini dondurur."""

    from . import db

    total = 0
    for code in season_codes:
        start_year = 2000 + int(code[:2])
        try:
            n = fetch_season(conn, league, start_year)
        except ApiFootballError as e:
            print(f"{league} {code}: api-football hatasi — {e}")
            continue
        print(f"{league} {code}: {n} mac kaydedildi [api-football]")
        total += n
        time.sleep(6)
    if total:
        db.set_meta(conn, "history_updated_at",
                    zaman.utc_now_iso())
    return total
