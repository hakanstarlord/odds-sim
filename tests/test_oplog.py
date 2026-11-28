"""Gunluk rutin gunlugu ayristiricisi (data/daily.log).

Panelin "Son islemler" tablosu turetilmis dort satirdi; sunucudaki gercek
gunluk okunabiliyor. Ayristirici UYDURMAZ: kosum saati yalnizca baslik
satiri varsa doner, sure hic uretilmez.
"""

from odds_sim import oplog

ORNEK = """===== Cum 17.07.2026  0:56:00,70 =====
>> Oranlar cekiliyor...
T1 (soccer_turkey_super_league): 0 mac, 0 oran kaydedildi (kalan istek hakki: 496)
E0 (soccer_epl): 10 mac, 850 oran kaydedildi (kalan istek hakki: 494)
>> Sonuclar isleniyor...
soccer_epl: skorlar islendi (kalan istek hakki: 492)
>> Tahminler guncelleniyor...
T1: gecmis veri yok/yetersiz (0 mac)
"""

BASLIKSIZ = """>> Oranlar cekiliyor...
E0 (soccer_epl): 10 mac, 870 oran kaydedildi (kalan istek hakki: 386)
>> Gunluk kagit kuponlar kaydediliyor...
"""


def _yaz(tmp_path, metin, ad="daily.log"):
    p = tmp_path / ad
    p.write_text(metin, encoding="utf-8")
    return p


def test_adimlar_en_yeni_ustte(tmp_path):
    adimlar = oplog.son_adimlar(_yaz(tmp_path, ORNEK))
    assert [a["ad"] for a in adimlar] == [
        "Tahmin üret", "Sonuçları işle", "Oranları çek"]


def test_lig_satiri_ve_kota_ayristirilir(tmp_path):
    adimlar = oplog.son_adimlar(_yaz(tmp_path, ORNEK))
    oran = [a for a in adimlar if a["ad"] == "Oranları çek"][0]
    assert [x["lig"] for x in oran["ligler"]] == ["T1", "E0"]
    assert "850 oran kaydedildi" in oran["ligler"][1]["ozet"]
    # kota satirdan CIKARILIR (ozette tekrar etmesin), adima yazilir
    assert "kalan istek" not in oran["ligler"][1]["ozet"]
    assert oran["kota"] == 494          # adimdaki SON deger


def test_baslik_varsa_zaman_okunur_yoksa_none(tmp_path):
    assert oplog.son_adimlar(_yaz(tmp_path, ORNEK))[0]["zaman"] == "17.07.2026 0:56"
    # 2026-07-18'den sonra gunlukte baslik YOK — saat UYDURULMAZ
    adimlar = oplog.son_adimlar(_yaz(tmp_path, BASLIKSIZ, "b.log"))
    assert all(a["zaman"] is None for a in adimlar)


def test_son_kota_en_son_degeri_verir(tmp_path):
    assert oplog.son_kota(_yaz(tmp_path, ORNEK)) == 492
    assert oplog.son_kota(_yaz(tmp_path, BASLIKSIZ, "b.log")) == 386


def test_dosya_yok_veya_bos(tmp_path):
    assert oplog.son_adimlar(tmp_path / "yok.log") == []
    assert oplog.son_kota(tmp_path / "yok.log") is None
    assert oplog.son_adimlar(_yaz(tmp_path, "", "bos.log")) == []


def test_bozuk_satirlar_yutulur(tmp_path):
    bozuk = ">> Oranlar cekiliyor...\n\x00çöp satır\nE0 (x): ok\n"
    adimlar = oplog.son_adimlar(_yaz(tmp_path, bozuk, "c.log"))
    assert len(adimlar) == 1 and adimlar[0]["ligler"][0]["lig"] == "E0"


def test_limit_uygulanir(tmp_path):
    metin = "".join(f">> Adim {i}...\n" for i in range(20))
    assert len(oplog.son_adimlar(_yaz(tmp_path, metin, "d.log"), limit=5)) == 5


def test_basliksiz_yeni_kosum_eski_saati_MIRAS_ALMAZ(tmp_path):
    # CANLI gunlukte olculdu (2026-07-27): 18.07'den sonra cron ciktisinda
    # baslik yok; adim tekrar edince eski saat tasinirsa yeni kosuma YANLIS
    # zaman atfedilir. Tekrarda zaman dusmeli.
    metin = (
        "===== Cum 17.07.2026  0:56:00,70 =====\n"
        ">> Oranlar cekiliyor...\n"
        "E0 (soccer_epl): 10 mac, 850 oran kaydedildi (kalan istek hakki: 494)\n"
        ">> Tahminler guncelleniyor...\n"
        ">> Oranlar cekiliyor...\n"          # basliksiz YENI kosum
        "E0 (soccer_epl): 10 mac, 870 oran kaydedildi (kalan istek hakki: 386)\n"
        ">> Tahminler guncelleniyor...\n")
    adimlar = oplog.son_adimlar(_yaz(tmp_path, metin, "e.log"))
    # en yeni ustte: son iki adim basliksiz kosumdan -> zaman None
    assert adimlar[0]["zaman"] is None
    assert adimlar[1]["zaman"] is None and adimlar[1]["kota"] == 386
    # ilk kosumun adimlari saatini KORUR
    assert adimlar[-1]["zaman"] == "17.07.2026 0:56"
