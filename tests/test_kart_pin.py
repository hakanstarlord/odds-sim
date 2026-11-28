"""Kart pin defteri — Nesine KART PUANI (MTID 301) fiyatlamasi (2026-09-06).

korner_fiyatla testlerinin ikizi: _stat_fiyatla market + MTID ile
parametrelendi; kart satirina korner marketi, korner satirina kart marketi
yazilmaz (market yalitimi).
"""

from odds_sim import nesine
from tests.test_korner_pin import _bulletin, _event, _ms, _satir


def _kart(line, alt, ust, mbs=1):
    return {"MTID": nesine.KART_MTID, "SOV": line, "MBS": mbs,
            "OCA": [{"N": 1, "O": alt}, {"N": 2, "O": ust}]}


def test_kart_mtid_301():
    assert nesine.KART_MTID == 301 and nesine.KART_MTID != nesine.KORNER_MTID


def test_kart_fiyatla_esler_mbs_ve_yon():
    b = _bulletin([_event("Arsenal", "Chelsea",
                          markets=[_ms(2.0, 3.4, 3.6), _kart(4.5, 1.80, 1.95, mbs=1)])])
    satirlar = [_satir("over4.5", market="cards"), _satir("under4.5", market="cards")]
    stats = nesine.kart_fiyatla(b, satirlar)
    assert stats["fiyatlanan"] == 2
    assert satirlar[0]["nesine_oran"] == 1.95 and satirlar[1]["nesine_oran"] == 1.80
    assert satirlar[0]["nesine_mbs"] == 1 and satirlar[0]["nesine_durum"] == "ok"


def test_kart_fiyatla_market_yalitimi():
    """Kart satiri korner marketinden, korner satiri kart marketinden
    fiyatlanmaz; korner_fiyatla kart satirina dokunmaz."""
    b = _bulletin([_event("Arsenal", "Chelsea",
                          markets=[_ms(2.0, 3.4, 3.6), _kart(4.5, 1.80, 1.95)])])
    korner_satir = _satir("over4.5", market="corners")
    kart_satir = _satir("over4.5", market="cards")
    nesine.korner_fiyatla(b, [korner_satir, kart_satir])
    assert kart_satir["nesine_durum"] is None            # korner yolu kart satirina dokunmadi
    assert korner_satir["nesine_durum"] == "market-yok"  # bultende korner marketi yok
    nesine.kart_fiyatla(b, [korner_satir, kart_satir])
    assert korner_satir["nesine_durum"] == "market-yok"  # kart yolu korner satirina dokunmadi
    assert kart_satir["nesine_durum"] == "ok"


def test_kart_fiyatla_cizgi_birebir():
    b = _bulletin([_event("Arsenal", "Chelsea",
                          markets=[_ms(2.0, 3.4, 3.6), _kart(3.5, 1.50, 2.40)])])
    satir = _satir("over4.5", market="cards")
    stats = nesine.kart_fiyatla(b, [satir])
    assert stats["cizgi_yok"] == 1 and satir["nesine_durum"] == "cizgi-yok"
