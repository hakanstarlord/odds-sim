"""Ortak saglayici HTTP katmani (kod inceleme I-06, 2026-07-31).

Bes saglayici modulu (odds_api, api_football, football_data_uk, nesine,
xg/understat) kendi requests.get cagrisini tasiyordu: baglanti havuzu yok,
gecici ag hatasinda tek deneme, zaman asimi politikasi daginik. Bu katman
TEK Session (baglanti yeniden kullanimi) + varsayilan timeout + gecici
hatalar icin SINIRLI ustel backoff verir ve testlerin resmi mock noktasidir
(saglayici testleri http_client.get'i yamalar).

BILEREK korunan saglayici politikalari (tek-tip-retry hedefi ABARTILMAZ;
bunlar bilincli tasarimdir ve saglayici modulunde kalir):
- api_football: 429'da 61 sn bekle + tek tekrar (dakikalik hiz siniri)
- odds_api: 429 yeniden DENENMEZ (aylik kota — beklemek getirmez), 401
  ozel mesaj
- football_data_uk: ana site dusunce AYNAYA gecis + kodlama sirasi
- nesine: her hatada None-don (sessiz dus; daily rutinini kesmez)
Hata esleme (OddsApiError/ApiFootballError/...) de saglayici modulunde.
"""

import time

import requests

SESSION = requests.Session()
DEFAULT_TIMEOUT = 30
# gecici sinif: sunucu tarafi anlik hatalar — sinirli yeniden deneme anlamli.
# 4xx'ler (429 dahil) BILEREK haric: anlamlari saglayiciya ozgu, cagiran
# karar verir.
TRANSIENT_STATUSES = (500, 502, 503, 504)


class ResponseTooLarge(requests.RequestException):
    """Upstream body exceeded the configured streaming limit."""


def _read_capped(resp: requests.Response, maximum: int) -> None:
    if maximum <= 0:
        raise ValueError("max_response_bytes pozitif olmali")
    length = resp.headers.get("content-length")
    if length is not None:
        try:
            parsed = int(length)
        except ValueError as exc:
            resp.close()
            raise ResponseTooLarge("gecersiz content-length") from exc
        if parsed < 0 or parsed > maximum:
            resp.close()
            raise ResponseTooLarge("yanit boyut sinirini asiyor")
    chunks = []
    total = 0
    try:
        for chunk in resp.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > maximum:
                raise ResponseTooLarge("yanit boyut sinirini asiyor")
            chunks.append(chunk)
        resp._content = b"".join(chunks)
        resp._content_consumed = True
    finally:
        resp.close()


def get(url: str, *, params=None, headers=None, timeout=DEFAULT_TIMEOUT,
        retries: int = 2, backoff: float = 1.5,
        max_response_bytes: int | None = None,
        _sleep=time.sleep) -> requests.Response:
    """GET + gecici hatada sinirli ustel backoff (I-06).

    retries: Timeout/ConnectionError/5xx icin EK deneme sayisi. Son deneme
    de gecici-durum koduyla donerse yanit AYNEN dondurulur (raise edilmez):
    durum-kodu politikasi cagirana aittir (raise_for_status vb. — davranis
    koruma). Aga cikamayan son deneme istisnayi yukseltir.
    """
    deneme = 0
    while True:
        try:
            kwargs = {"params": params, "headers": headers, "timeout": timeout}
            if max_response_bytes is not None:
                kwargs["stream"] = True
            resp = SESSION.get(url, **kwargs)
        except (requests.ConnectionError, requests.Timeout):
            if deneme >= retries:
                raise
            _sleep(backoff * (2 ** deneme))
            deneme += 1
            continue
        if resp.status_code in TRANSIENT_STATUSES and deneme < retries:
            resp.close()
            _sleep(backoff * (2 ** deneme))
            deneme += 1
            continue
        if max_response_bytes is not None:
            _read_capped(resp, max_response_bytes)
        return resp
