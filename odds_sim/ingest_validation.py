"""Strict validation and content-addressed snapshots for upstream data."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .db import DB_PATH


MAX_RESPONSE_BYTES = 20 * 1024 * 1024
MAX_EVENTS = 5000
MAX_BOOKMAKERS = 100
MAX_MARKETS = 100
MAX_OUTCOMES = 100
MAX_NAME_LENGTH = 200
MIN_DECIMAL_ODDS = 1.001
MAX_DECIMAL_ODDS = 1000.0
# Toptan bozulma kapisi. Dogrulama iki katmanlidir: KABUK (liste tipi, uzunluk,
# zorunlu kolonlar) fail-closed reddedilir; TEKIL kayit ise elenir ve sayilir.
# Elenen oran bu esigi asarsa yanit/dosya artik "tekil saglayici ariza"
# degildir ve toptan reddedilir. Esik olmadan tek bozuk hucre butun gunluk
# rutini durduruyordu (2026-08-01 inceleme bulgusu).
MAX_BAD_ROW_RATIO = 0.2
SNAPSHOT_ROOT = DB_PATH.parent / "ingest_snapshots"
PROVIDER_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")


class IngestValidationError(ValueError):
    pass


def request_id() -> str:
    return uuid.uuid4().hex[:16]


def response_bytes(response: Any, provider: str, maximum: int = MAX_RESPONSE_BYTES) -> bytes:
    length = response.headers.get("content-length") if hasattr(response, "headers") else None
    if length is not None:
        try:
            parsed_length = int(length)
        except ValueError as exc:
            raise IngestValidationError(f"{provider}: gecersiz content-length") from exc
        if parsed_length < 0:
            raise IngestValidationError(f"{provider}: gecersiz content-length")
        if parsed_length > maximum:
            raise IngestValidationError(f"{provider}: yanit boyut sinirini asiyor")
    content = response.content
    if not isinstance(content, bytes):
        content = bytes(content)
    if len(content) > maximum:
        raise IngestValidationError(f"{provider}: yanit boyut sinirini asiyor")
    return content


def json_response(response: Any, provider: str, expected: type | tuple[type, ...]) -> Any:
    raw = response_bytes(response, provider)
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IngestValidationError(f"{provider}: bozuk JSON") from exc
    if not isinstance(data, expected):
        raise IngestValidationError(f"{provider}: beklenmeyen JSON kok tipi")
    return data


def finite_number(value: Any, *, name: str, minimum: float, maximum: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise IngestValidationError(f"{name}: sayi bekleniyordu") from exc
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise IngestValidationError(f"{name}: izin verilen aralik disinda")
    return number


def nonempty_text(value: Any, *, name: str) -> str:
    if not isinstance(value, str):
        raise IngestValidationError(f"{name}: metin bekleniyordu")
    result = value.strip()
    if not result or len(result) > MAX_NAME_LENGTH or any(ord(ch) < 32 for ch in result):
        raise IngestValidationError(f"{name}: bos, cok uzun veya kontrol karakterli")
    return result


def _iso_datetime(value: Any, name: str) -> str:
    text = nonempty_text(value, name=name)
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise IngestValidationError(f"{name}: gecersiz ISO tarih") from exc
    return text


def validate_odds_event(event: Any) -> dict:
    if not isinstance(event, dict):
        raise IngestValidationError("odds event nesne olmali")
    nonempty_text(event.get("id"), name="event.id")
    home = nonempty_text(event.get("home_team"), name="event.home_team")
    away = nonempty_text(event.get("away_team"), name="event.away_team")
    if home.casefold() == away.casefold():
        raise IngestValidationError("event takimlari ayni olamaz")
    _iso_datetime(event.get("commence_time"), "event.commence_time")
    bookmakers = event.get("bookmakers", [])
    if not isinstance(bookmakers, list) or len(bookmakers) > MAX_BOOKMAKERS:
        raise IngestValidationError("bookmakers listesi gecersiz")
    for bookmaker in bookmakers:
        if not isinstance(bookmaker, dict):
            raise IngestValidationError("bookmaker nesne olmali")
        nonempty_text(bookmaker.get("key"), name="bookmaker.key")
        markets = bookmaker.get("markets", [])
        if not isinstance(markets, list) or len(markets) > MAX_MARKETS:
            raise IngestValidationError("markets listesi gecersiz")
        for market in markets:
            if not isinstance(market, dict):
                raise IngestValidationError("market nesne olmali")
            nonempty_text(market.get("key"), name="market.key")
            # 'outcomes' ZORUNLU: tuketiciler (odds_api.fetch_odds ve
            # _fetch_event_market) market["outcomes"] ile dogrudan
            # indeksliyor. Varsayilanli .get ile kabul edilirse dogrulamayi
            # gecen olay tuketicide KeyError'a donusur ve olay bazli elemenin
            # verdigi garanti tam bu eksende bosa duser (2026-08-01 denetimi).
            if "outcomes" not in market:
                raise IngestValidationError("market.outcomes eksik")
            outcomes = market["outcomes"]
            if not isinstance(outcomes, list) or len(outcomes) > MAX_OUTCOMES:
                raise IngestValidationError("outcomes listesi gecersiz")
            for outcome in outcomes:
                if not isinstance(outcome, dict):
                    raise IngestValidationError("outcome nesne olmali")
                nonempty_text(outcome.get("name"), name="outcome.name")
                finite_number(
                    outcome.get("price"),
                    name="outcome.price",
                    minimum=MIN_DECIMAL_ODDS,
                    maximum=MAX_DECIMAL_ODDS,
                )
                if outcome.get("point") is not None:
                    finite_number(outcome["point"], name="outcome.point", minimum=-1000, maximum=1000)
    return event


def validate_odds_events(events: Any) -> list[dict]:
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise IngestValidationError("event listesi gecersiz veya cok buyuk")
    return [validate_odds_event(event) for event in events]


def validate_score_event(event: Any) -> dict:
    event = validate_odds_event(event)
    completed = event.get("completed")
    if not isinstance(completed, bool):
        raise IngestValidationError("score.completed boolean olmali")
    scores = event.get("scores")
    if scores is None and not completed:
        return event
    if not isinstance(scores, list) or len(scores) > 2:
        raise IngestValidationError("score listesi gecersiz")
    seen = set()
    for score in scores:
        if not isinstance(score, dict):
            raise IngestValidationError("score nesne olmali")
        name = nonempty_text(score.get("name"), name="score.name")
        if name not in {event["home_team"], event["away_team"]} or name in seen:
            raise IngestValidationError("score takim kimligi gecersiz")
        seen.add(name)
        value = finite_number(score.get("score"), name="score", minimum=0, maximum=99)
        if not value.is_integer():
            raise IngestValidationError("score tam sayi olmali")
    if completed and seen != {event["home_team"], event["away_team"]}:
        raise IngestValidationError("tamamlanmis macta iki skor da bulunmali")
    return event


def validate_score_events(events: Any) -> list[dict]:
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise IngestValidationError("event listesi gecersiz veya cok buyuk")
    return [validate_score_event(event) for event in events]


def _elenerek_dogrula(items: list, validator, label: str) -> tuple[list, int]:
    """Kayitlari TEK TEK dogrular; bozuk olani eler ve sayar.

    Toptan bozulma (elenen orani > MAX_BAD_ROW_RATIO) yine reddedilir.
    Cagiran, elenen sayisini GORUNUR bir uyari olarak basmak zorundadir —
    sessiz dusme bu projede kabul edilmiyor.
    """
    kabul: list = []
    elenen = 0
    for item in items:
        try:
            kabul.append(validator(item))
        # KEMER + ASKI: dogrulayici beklenmedik bir sekle KeyError/TypeError/
        # AttributeError ile tepki verirse bu, cagirana HAM istisna olarak
        # sizip 'yalniz IngestValidationError' sozlesmesini delerdi — tek
        # bozuk kayit yine tum yaniti dusururdu. Sozlesme burada, TEK
        # noktada garanti altina aliniyor (2026-08-01 denetimi).
        except (IngestValidationError, KeyError, TypeError, AttributeError):
            elenen += 1
    if items and elenen / len(items) > MAX_BAD_ROW_RATIO:
        raise IngestValidationError(
            f"{label}: {elenen}/{len(items)} kayit dogrulamadan gecmedi")
    return kabul, elenen


def valid_odds_events(events: Any) -> tuple[list[dict], int]:
    """Kabuk KATI, olay TOLERANSLI: (gecerli olaylar, elenen sayisi)."""
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise IngestValidationError("event listesi gecersiz veya cok buyuk")
    return _elenerek_dogrula(events, validate_odds_event, "event")


def valid_score_events(events: Any) -> tuple[list[dict], int]:
    """valid_odds_events'in skor yaniti karsiligi."""
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise IngestValidationError("event listesi gecersiz veya cok buyuk")
    return _elenerek_dogrula(events, validate_score_event, "score event")


def validate_api_fixture(fixture: Any) -> dict:
    if not isinstance(fixture, dict):
        raise IngestValidationError("fixture nesne olmali")
    try:
        fixture_data = fixture["fixture"]
        teams = fixture["teams"]
        goals = fixture["goals"]
        int(fixture_data["id"])
        _iso_datetime(fixture_data["date"], "fixture.date")
        nonempty_text(fixture_data["status"]["short"], name="fixture.status")
        home = nonempty_text(teams["home"]["name"], name="fixture.home")
        away = nonempty_text(teams["away"]["name"], name="fixture.away")
    except (KeyError, TypeError, ValueError) as exc:
        raise IngestValidationError("fixture zorunlu alanlari eksik") from exc
    if home.casefold() == away.casefold():
        raise IngestValidationError("fixture takimlari ayni olamaz")
    # goals SOZLUK olmali ve iki anahtari da TASIMALI (deger None olabilir):
    # api_football.fetch_season fx["goals"]["home"] ile dogrudan indeksliyor.
    # Eskiden `goals.get(side)` kullaniliyordu; `"goals": {}` dogrulamayi
    # geciyor sonra tuketicide KeyError veriyordu, `"goals": []` ise
    # dogrulayicinin KENDISINDE AttributeError firlatip (IngestValidationError
    # degil) elemeyi ve ApiFootballError indirgemesini birden deliyordu.
    if not isinstance(goals, dict) or not {"home", "away"} <= set(goals):
        raise IngestValidationError("fixture.goals gecersiz")
    for side in ("home", "away"):
        if goals[side] is not None:
            finite_number(goals[side], name=f"goals.{side}", minimum=0, maximum=99)
    return fixture


def validate_api_response(data: Any) -> dict:
    if not isinstance(data, dict):
        raise IngestValidationError("API-Football kok nesnesi gecersiz")
    response = data.get("response")
    if not isinstance(response, list) or len(response) > MAX_EVENTS:
        raise IngestValidationError("API-Football response listesi gecersiz veya cok buyuk")
    paging = data.get("paging", {})
    if not isinstance(paging, dict):
        raise IngestValidationError("API-Football paging nesnesi gecersiz")
    return data


def validate_api_fixtures(data: Any) -> dict:
    data = validate_api_response(data)
    for fixture in data["response"]:
        validate_api_fixture(fixture)
    return data


def valid_api_fixtures(data: Any) -> tuple[dict, int]:
    """Kabuk KATI, fikstur TOLERANSLI: (elenmis yanit, elenen sayisi)."""
    data = validate_api_response(data)
    fixtures, elenen = _elenerek_dogrula(
        data["response"], validate_api_fixture, "fixture")
    return {**data, "response": fixtures}, elenen


def snapshot_bytes(provider: str, content: bytes, *, suffix: str) -> str:
    """Persist a content-addressed raw snapshot and return its SHA-256."""
    digest = hashlib.sha256(content).hexdigest()
    if os.environ.get("INGEST_SNAPSHOTS", "1") == "0":
        return digest
    if not PROVIDER_RE.fullmatch(provider):
        raise IngestValidationError("gecersiz snapshot saglayici adi")
    if len(content) > MAX_RESPONSE_BYTES:
        raise IngestValidationError("snapshot boyut sinirini asiyor")
    root = Path(os.environ.get("INGEST_SNAPSHOT_DIR", SNAPSHOT_ROOT)) / provider
    root.mkdir(parents=True, exist_ok=True)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    target = root / f"{digest}.{suffix}.gz"
    if target.is_symlink():
        raise IngestValidationError("snapshot hedefi symlink olamaz")
    if target.exists():
        return digest
    temporary = root / f".{digest}.{uuid.uuid4().hex}.tmp"
    try:
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as stream:
                stream.write(content)
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(temporary, target)
        try:
            target.chmod(0o600)
        except OSError:
            pass
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
    return digest


def snapshot_json(provider: str, data: Any) -> str:
    content = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return snapshot_bytes(provider, content, suffix="json")
