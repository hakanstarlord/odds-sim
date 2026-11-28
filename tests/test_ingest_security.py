import json

import pytest
import requests

from odds_sim import api_football, http_client, ingest_validation, odds_api


def _response(status, payload, *, url="https://provider.invalid/path"):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(payload).encode("utf-8")
    response.headers = {"content-type": "application/json"}
    response.url = url
    return response


def _event(price=2.1):
    return {
        "id": "event-1",
        "commence_time": "2026-08-01T18:00:00Z",
        "home_team": "Home",
        "away_team": "Away",
        "bookmakers": [{
            "key": "book",
            "markets": [{
                "key": "h2h",
                "outcomes": [{"name": "Home", "price": price}],
            }],
        }],
    }


def test_odds_api_http_error_never_contains_key_or_url(monkeypatch):
    secret = "SENTINEL_REALISTIC_SECRET_123456"
    monkeypatch.setenv("ODDS_API_KEY", secret)
    monkeypatch.setenv("INGEST_SNAPSHOTS", "0")
    monkeypatch.setattr(
        http_client, "get",
        lambda *_a, **_kw: _response(
            500, {}, url=f"https://api.the-odds-api.com/v4/odds?apiKey={secret}"))
    with pytest.raises(odds_api.OddsApiError) as caught:
        odds_api._get("/sports/x/odds")
    message = str(caught.value)
    assert secret not in message
    assert "the-odds-api.com" not in message
    assert "HTTP 500" in message


def test_odds_api_connection_error_is_redacted(monkeypatch):
    secret = "SENTINEL_REALISTIC_SECRET_123456"
    monkeypatch.setenv("ODDS_API_KEY", secret)

    def fail(*_args, **_kwargs):
        raise requests.ConnectionError(f"failed url apiKey={secret}")

    monkeypatch.setattr(http_client, "get", fail)
    with pytest.raises(odds_api.OddsApiError) as caught:
        odds_api._get("/sports")
    assert secret not in str(caught.value)
    assert caught.value.__cause__ is None


def test_odds_event_schema_rejects_nonfinite_and_extreme_prices():
    with pytest.raises(ingest_validation.IngestValidationError):
        ingest_validation.validate_odds_events([_event(float("nan"))])
    with pytest.raises(ingest_validation.IngestValidationError):
        ingest_validation.validate_odds_events([_event(1001)])
    assert ingest_validation.validate_odds_events([_event(2.1)])[0]["id"] == "event-1"


def _skor_olayi(idx=0, eksik=False):
    olay = _event()
    olay["id"] = f"sc-{idx}"
    olay["home_team"], olay["away_team"] = f"Ev{idx}", f"Dep{idx}"
    olay["completed"] = True
    olay["scores"] = [{"name": f"Ev{idx}", "score": "2"},
                      {"name": f"Dep{idx}", "score": "1"}]
    if eksik:
        olay["scores"] = olay["scores"][:1]   # saglayici geciciligi
    return olay


def test_valid_odds_events_tekil_bozugu_eler_toptani_reddeder():
    # 2026-08-01: tumu-ya-hic dogrulama tek bozuk fiyat yuzunden TUM cekimi
    # (ve cmd_daily'i) dusuruyordu. Kabuk ve toptan bozulma hala fail-closed.
    kabul, elenen = ingest_validation.valid_odds_events(
        [_event(2.1) for _ in range(9)] + [_event(float("nan"))])
    assert len(kabul) == 9 and elenen == 1
    with pytest.raises(ingest_validation.IngestValidationError, match="dogrulamadan"):
        ingest_validation.valid_odds_events(
            [_event(2.1)] + [_event(float("nan")) for _ in range(4)])
    with pytest.raises(ingest_validation.IngestValidationError, match="gecersiz"):
        ingest_validation.valid_odds_events("liste degil")


def test_valid_score_events_eksik_skorlu_olayi_eler():
    kabul, elenen = ingest_validation.valid_score_events(
        [_skor_olayi(i) for i in range(9)] + [_skor_olayi(9, eksik=True)])
    assert len(kabul) == 9 and elenen == 1


def test_valid_api_fixtures_tekil_bozuk_fiksturu_eler():
    def fikstur(i, bozuk=False):
        return {"fixture": {"id": i, "date": "2026-08-01T18:00:00+00:00",
                            "status": {"short": "FT"}},
                "teams": {"home": {"name": "Ev" if not bozuk else ""},
                          "away": {"name": "Dep"}},
                "goals": {"home": 1, "away": 0}}

    data = {"response": [fikstur(i) for i in range(9)] + [fikstur(9, bozuk=True)],
            "paging": {}}
    elenmis, elenen = ingest_validation.valid_api_fixtures(data)
    assert len(elenmis["response"]) == 9 and elenen == 1


def test_response_size_cap_uses_header_before_body():
    response = _response(200, [])
    response.headers["content-length"] = str(ingest_validation.MAX_RESPONSE_BYTES + 1)
    with pytest.raises(ingest_validation.IngestValidationError, match="boyut"):
        ingest_validation.response_bytes(response, "provider")


def test_api_football_never_echoes_header_secret(monkeypatch):
    secret = "SENTINEL_NOT_A_REAL_HEADER_SECRET_123456"
    monkeypatch.setenv("API_FOOTBALL_KEY", secret)

    def fail(*_args, **_kwargs):
        raise requests.ConnectionError(f"headers x-apisports-key={secret}")

    monkeypatch.setattr(http_client, "get", fail)
    with pytest.raises(api_football.ApiFootballError) as caught:
        api_football._get("/fixtures")
    assert secret not in str(caught.value)
    assert caught.value.__cause__ is None
