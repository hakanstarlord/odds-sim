"""I-04 merkezi zaman yardimcisi: UTC damga + yerel gosterim tek kaynak.

Eskiden UTC damga kalibi ~14 modulde elle tekrarlaniyordu; yerel gosterim
app.local_time ve notify._local_time'da iki ayri kopyaydi (farkli
formatlarla ayrisabilirlerdi).
"""

import re
from datetime import datetime, timezone

from odds_sim import zaman


def test_utc_now_iso_bicimi():
    s = zaman.utc_now_iso()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", s)
    # gercekten UTC ve simdiye yakin
    t = datetime.strptime(s, zaman.UTC_FMT).replace(tzinfo=timezone.utc)
    assert abs((datetime.now(timezone.utc) - t).total_seconds()) < 60


def test_to_local_donusumu_makine_diliminden_bagimsiz_dogru():
    # beklenen deger ayni stdlib yolundan bagimsizca kurulur — test hangi
    # makinede kosarsa kossun kendi yerel dilimiyle tutarli olmali
    utc = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    beklenen = utc.astimezone().strftime("%d.%m.%Y %H:%M")
    assert zaman.to_local("2026-01-15T12:00:00Z") == beklenen
    # kisa format (notify sozlesmesi)
    beklenen_kisa = utc.astimezone().strftime("%d.%m %H:%M")
    assert zaman.to_local("2026-01-15T12:00:00Z", fmt="%d.%m %H:%M") == beklenen_kisa


def test_to_local_bozuk_girdi_aynen_doner():
    assert zaman.to_local("bozuk-tarih") == "bozuk-tarih"
    assert zaman.to_local(None) == "None"
    assert zaman.to_local("NaT") == "NaT"


def test_notify_kisa_format_delege_edildi():
    from odds_sim.notify import _local_time

    utc = datetime(2026, 3, 1, 9, 30, tzinfo=timezone.utc)
    assert _local_time("2026-03-01T09:30:00Z") == \
        utc.astimezone().strftime("%d.%m %H:%M")


# ---- local_day_bounds: panel tarih filtresinin gun -> damga cevrimi ------
#
# Panel filtreleri YEREL gun konusur, defter UTC saklar. Cevrim tek yerde
# olmali: her uc kendi gun tanimini uretirse "bugun" iki sayfada iki farkli
# kume gosterir.


def test_local_day_bounds_yerel_gunu_YARI_ACIK_utc_pencereye_cevirir():
    alt, ust = zaman.local_day_bounds("2026-08-14", "2026-08-14")
    # beklenen deger ayni stdlib yolundan BAGIMSIZCA kurulur: test hangi
    # dilimde kosarsa kossun kendi yerel gunuyle tutarli olmali
    bekle_alt = datetime(2026, 8, 14, tzinfo=zaman.LOCAL_TZ)
    bekle_ust = datetime(2026, 8, 15, tzinfo=zaman.LOCAL_TZ)
    assert alt == bekle_alt.astimezone(timezone.utc).strftime(zaman.UTC_FMT)
    # UST SINIR ERTESI GUNUN 00:00'idir (yari acik): '23:59:59' yazilsaydi
    # gunun son yarim saniyesinde kaydedilmis satir kaybolurdu
    assert ust == bekle_ust.astimezone(timezone.utc).strftime(zaman.UTC_FMT)
    # tek gunluk pencere gercekten 24 saat
    t_alt = datetime.strptime(alt, zaman.UTC_FMT)
    t_ust = datetime.strptime(ust, zaman.UTC_FMT)
    assert (t_ust - t_alt).total_seconds() == 24 * 3600


def test_local_day_bounds_tek_yonlu_ve_bos_aralik():
    assert zaman.local_day_bounds(None, None) == (None, None)
    alt, ust = zaman.local_day_bounds("2026-08-14", None)
    assert alt is not None and ust is None
    alt2, ust2 = zaman.local_day_bounds(None, "2026-08-14")
    assert alt2 is None and ust2 is not None


def test_local_day_bounds_ters_aralik_ve_bozuk_bicim_reddedilir():
    """Sessiz duzeltme (swap) ve sessiz bos sonuc YASAK: cagiran uc bunu
    kullaniciya donuk 400'e cevirir, kullanici 'kupon yok' saniyordu."""
    import pytest

    with pytest.raises(ValueError):
        zaman.local_day_bounds("2026-08-16", "2026-08-14")
    for bozuk in ("14.08.2026", "2026-02-31", "2026-13-01", "bugun"):
        with pytest.raises(ValueError):
            zaman.local_day_bounds(bozuk, None)
    # BOS = "sinir yok", hata DEGIL (tek yonlu/kapali filtre bu yoldan gecer)
    assert zaman.local_day_bounds("", "") == (None, None)
    # Sifir dolgusuz ay/gun KABUL EDILIR ve dogru cozulur: bicim
    # sertligi UCTA (Query pattern=GUN_DESENI) uygulanir, burada anlam
    # dogru oldugu surece reddetmek gereksiz katilik olurdu.
    assert zaman.local_day_bounds("2026-8-14", None)[0] == \
        zaman.local_day_bounds("2026-08-14", None)[0]


def test_local_day_bounds_ayni_gun_sinirini_verir_ki_iki_uc_ayrismasin():
    """Kuponlarim listeyi SUNUCUDA, seriyi ISTEMCIDE suzer; ikisi de ayni
    gun sinirini kullanmali. Sunucu tarafinin sozlesmesi: gun basi DAHIL,
    ertesi gun basi HARIC."""
    alt, ust = zaman.local_day_bounds("2026-08-14", "2026-08-16")
    gun_basi = datetime(2026, 8, 14, tzinfo=zaman.LOCAL_TZ)
    assert alt == gun_basi.astimezone(timezone.utc).strftime(zaman.UTC_FMT)
    # 16 Agustos 23:59 hala pencerede olmali -> ust sinir 17 Agustos 00:00
    son = datetime(2026, 8, 17, tzinfo=zaman.LOCAL_TZ)
    assert ust == son.astimezone(timezone.utc).strftime(zaman.UTC_FMT)


def test_butce_ay_siniri_acik_tz_ile_deterministik(tmp_path):
    # I-04: month_status'un ay siniri artik acik tz alabiliyor — UTC verince
    # sinir makine diliminden bagimsiz UTC ay basidir
    from odds_sim import butce, db

    conn = db.connect(tmp_path / "t.db")
    db.init_db(conn)
    # ay siniri acisindan ayirt edici an: UTC'de 31 Temmuz 22:00, Istanbul
    # gibi +3 dilimlerde 1 Agustos'tur — tz=UTC verilince sonuc makine
    # diliminden bagimsiz Temmuz olmali (tz verilmezse eski davranis surer)
    now = datetime(2026, 7, 31, 22, 0, tzinfo=timezone.utc)
    r = butce.month_status(conn, now=now, tz=timezone.utc)
    assert r["month"] == "2026-07"
    conn.close()
