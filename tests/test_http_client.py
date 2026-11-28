"""I-06 ortak saglayici HTTP katmani: sinirli backoff'lu yeniden deneme.

Politika kilitleri: gecici hata (Timeout/ConnectionError/5xx) sinirli ve
ustel aralikli yeniden denenir; 4xx'ler (429 dahil) HIC yeniden denenmez
(anlami saglayiciya ozgu — api_football 61 sn bekler, odds_api aylik kota
sayar); son gecici-durum yaniti AYNEN doner (durum-kodu politikasi
cagiranin), aga cikamayan son deneme istisna yukseltir.
"""

import pytest
import requests

from odds_sim import http_client


class _Resp:
    def __init__(self, status):
        self.status_code = status

    def close(self):
        pass


def _sahte_session(monkeypatch, yanitlar):
    """Sirali yanit/istisna listesi; cagri sayacini dondurur."""
    durum = {"n": 0}

    def fake_get(url, params=None, headers=None, timeout=None):
        y = yanitlar[min(durum["n"], len(yanitlar) - 1)]
        durum["n"] += 1
        if isinstance(y, Exception):
            raise y
        return y

    monkeypatch.setattr(http_client.SESSION, "get", fake_get)
    return durum


def test_gecici_hata_sinirli_denenir_ve_toparlar(monkeypatch):
    durum = _sahte_session(monkeypatch, [_Resp(503), _Resp(500), _Resp(200)])
    beklemeler = []
    r = http_client.get("http://x", retries=2, backoff=1.5,
                        _sleep=beklemeler.append)
    assert r.status_code == 200 and durum["n"] == 3
    assert beklemeler == [1.5, 3.0]  # ustel: b, 2b


def test_gecici_hata_tukenince_son_yanit_doner(monkeypatch):
    # raise EDILMEZ: durum-kodu politikasi cagiranin (raise_for_status vb.)
    durum = _sahte_session(monkeypatch, [_Resp(503)])
    r = http_client.get("http://x", retries=2, _sleep=lambda s: None)
    assert r.status_code == 503 and durum["n"] == 3


def test_429_hic_yeniden_denenmez(monkeypatch):
    durum = _sahte_session(monkeypatch, [_Resp(429)])
    r = http_client.get("http://x", retries=2, _sleep=lambda s: None)
    assert r.status_code == 429 and durum["n"] == 1


def test_baglanti_hatasi_sonunda_yukselir(monkeypatch):
    durum = _sahte_session(monkeypatch, [requests.ConnectionError("x")])
    with pytest.raises(requests.ConnectionError):
        http_client.get("http://x", retries=2, _sleep=lambda s: None)
    assert durum["n"] == 3


def test_timeout_sonra_toparlama(monkeypatch):
    durum = _sahte_session(monkeypatch,
                           [requests.Timeout("t"), _Resp(200)])
    r = http_client.get("http://x", retries=2, _sleep=lambda s: None)
    assert r.status_code == 200 and durum["n"] == 2


def test_streaming_body_limit_is_enforced_before_full_download(monkeypatch):
    class StreamResponse:
        status_code = 200
        headers = {}

        def __init__(self):
            self.closed = False

        def iter_content(self, chunk_size):
            assert chunk_size <= 64 * 1024
            yield b"abcd"
            yield b"efgh"

        def close(self):
            self.closed = True

    response = StreamResponse()
    monkeypatch.setattr(http_client.SESSION, "get", lambda *_a, **_kw: response)
    with pytest.raises(http_client.ResponseTooLarge, match="boyut"):
        http_client.get("https://provider.invalid", retries=0, max_response_bytes=6)
    assert response.closed
