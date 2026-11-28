"""monitor'un BILGI gostergeleri: xG tazeligi, Pinnacle-only CLV okumasi
(8. dis belge, 2026-08-20) ve FD arsiv tazeligi (2026-08-28, release
633878f — `fd_tazelik` + `print_monitor` SERH blogu). Ayrik-mac sayaci
test_readiness.py'de.

Ucu de KAPI DEGIL — CLV formulu (v1.6.5) ve N esigi degismedi; testler
gostergelerin dogru olcumu yaptigini ve kapi formulune dokunmadigini kilitler.
"""

from datetime import datetime, timezone

import pandas as pd

from odds_sim import db, monitor, odds_api


def _mac(conn, day, *, source="football-data.co.uk", xg=None, skor=True,
         lig="E0", ev="A", dep="B"):
    mid = db.upsert_match(conn, league=lig, match_date=day, home_team=ev,
                          away_team=dep, source=source,
                          fthg=1 if skor else None, ftag=0 if skor else None,
                          status="finished" if skor else "scheduled")
    if xg is not None:
        conn.execute("UPDATE matches SET xg_h=?, xg_a=? WHERE id=?",
                     (xg, xg, mid))
    conn.commit()
    return mid


def test_xg_tazelik_gecikmeyi_sayar(conn):
    # Son xG'den SONRA bitmis xG'siz maclar gecikmedir; bitmemis mac sayilmaz.
    _mac(conn, "2026-08-10", xg=1.2, ev="A1")
    _mac(conn, "2026-08-14", ev="A2")               # xG'siz bitmis -> gecikme
    _mac(conn, "2026-08-15", ev="A3")               # xG'siz bitmis -> gecikme
    _mac(conn, "2026-08-16", ev="A4", skor=False)   # bitmemis: sayilmaz
    t = {r["lig"]: r for r in monitor.xg_tazelik(conn)}
    assert t["E0"]["son_xg"] == "2026-08-10"
    assert t["E0"]["eksik"] == 2


def test_xg_tazelik_canli_satiri_saymaz(conn):
    # Canli (the-odds-api) satirinda xG KALICI NULL'dur (xg.py kaynak
    # suzgeci) — evren disi kalmali, yoksa her canli fikstur "gecikme"
    # gorunur ve gosterge surekli yanlis alarm uretirdi.
    _mac(conn, "2026-08-10", xg=1.0, ev="B1")
    _mac(conn, "2026-08-14T18:30:00Z", source="the-odds-api", ev="B2")
    t = {r["lig"]: r for r in monitor.xg_tazelik(conn)}
    assert t["E0"]["eksik"] == 0


def test_xg_tazelik_ayni_gun_iso_bicimi_gecikme_degil(conn):
    # Arsiv satirlari tarih-only, AF satirlari tam ISO tasir. Ham string
    # kiyasi ("2026-08-10T18:30..." > "2026-08-10") ayni gunun ISO'lu macini
    # son xG'den "sonra" sayardi — date() normalizasyonu bunun kilididir.
    _mac(conn, "2026-08-10", xg=1.0, ev="C1")
    _mac(conn, "2026-08-10T18:30:00Z", source="api-football", ev="C2")
    t = {r["lig"]: r for r in monitor.xg_tazelik(conn)}
    assert t["E0"]["eksik"] == 0


# ---- FD arsiv tazeligi (2026-08-28) ---------------------------------------
# Kesintinin BASLADIGINI Hakan'in ekran goruntusu, BITTIGINI rutin bir olcum
# haber vermisti; gosterge yoktu. Bedeli geri alinamaz (oran efemerdir).

_SIMDI = datetime(2026, 8, 24, 9, 0, tzinfo=timezone.utc)
# ZAMAN BOMBASI MUHAFIZI: fikstur tarihleri SABIT oldugu icin sezon da SABIT
# verilir. fd_tazelik sezonu artik `now`dan turetiyor (yani bu satir olmasa
# da bomba yok), ama testin ne olctugunu ACIK yazmak 2026-08-16 dersinin
# geregi: bir kapinin simetrigi eklenirken fikstürler de simetrik taranmali.
_SEZON = "2627"


def _fd(conn, day, *, lig="E0", ev="A", dep="B", xg=None, sezon="2627"):
    """football-data ARSIV satiri (sezon damgali + KART dolu).

    arsiv_ufku 2026-08-29'dan beri kaynak etiketini degil `hy` parmak
    izini olcer (kart yalniz FD'den gelir) — FD satiri gibi davranan
    fikstur kart da yazmali, yoksa ufuk onu gormez.
    """
    mid = db.upsert_match(conn, league=lig, match_date=day, home_team=ev,
                          away_team=dep, source="football-data.co.uk",
                          season=sezon, fthg=1, ftag=0, ftr="H",
                          hy=1, ay=2, hr=0, ar=0,
                          status="finished")
    if xg is not None:
        conn.execute("UPDATE matches SET xg_h=?, xg_a=? WHERE id=?",
                     (xg, xg, mid))
    conn.commit()
    return mid


def _canli_bitmis(conn, day, *, lig="E0", ev="C", dep="D"):
    """Sonuclanmis CANLI satir (season NULL — settle sezon yazmaz)."""
    mid = db.upsert_match(conn, league=lig, match_date=day, home_team=ev,
                          away_team=dep, source="the-odds-api",
                          fthg=1, ftag=0, ftr="H", status="settled")
    conn.commit()
    return mid


def test_fd_tazelik_gecikmeyi_ve_KAPSANMAYAN_maci_sayar(conn):
    _fd(conn, "2026-08-20")
    _canli_bitmis(conn, "2026-08-22T18:00:00Z", ev="C1")
    _canli_bitmis(conn, "2026-08-23T18:00:00Z", ev="C2")
    t = {r["lig"]: r for r in monitor.fd_tazelik(conn, now=_SIMDI, sezon=_SEZON)}["E0"]
    assert t["fd_son"] == "2026-08-20"
    assert t["bekleyen"] == 2
    assert t["gecikme_saat"] == 4 * 24 + 9        # 20 Agu 00:00 -> 24 Agu 09:00


def test_fd_tazelik_KESINTIDE_SUSMAZ_xg_tazelik_SUSAR(conn):
    """Gostergenin VARLIK SEBEBI: xg_tazelik bu arizada FAIL-OPEN.

    xg_tazelik'in evreni ARSIV satirlaridir; FD yayini durdugunda yeni
    arsiv satiri DOGMAZ, dolayisiyla 'son xG'den sonra xG'siz bitmis mac'
    sorgusu 0 doner ve gosterge YESIL yanar — tam da olcmesi gereken
    arizada susar. fd_tazelik ayni fiksturde CANLI taraftan sayar.
    """
    _fd(conn, "2026-08-20", xg=1.3)              # arsivin son satiri, xG'li
    _canli_bitmis(conn, "2026-08-22T18:00:00Z", ev="C1")
    _canli_bitmis(conn, "2026-08-23T18:00:00Z", ev="C2")

    xg = {r["lig"]: r for r in monitor.xg_tazelik(conn)}["E0"]
    fd = {r["lig"]: r for r in monitor.fd_tazelik(conn, now=_SIMDI, sezon=_SEZON)}["E0"]
    assert xg["eksik"] == 0          # kor: kesintiyi goremez
    assert fd["bekleyen"] == 2       # gorur ve kesinti uzadikca buyur


def test_fd_tazelik_dosya_HIC_acilmadiysa_sezonun_tamamini_sayar(conn):
    # FD satiri YOK: gecikme cozulemez ama kapsanmayan mac sayisi olculur.
    _canli_bitmis(conn, "2026-08-22T18:00:00Z", ev="C1")
    _canli_bitmis(conn, "2026-06-30T18:00:00Z", ev="C0")   # onceki sezon
    t = {r["lig"]: r for r in monitor.fd_tazelik(conn, now=_SIMDI, sezon=_SEZON)}["E0"]
    assert t["fd_son"] is None and t["gecikme_saat"] is None
    assert t["bekleyen"] == 1        # pencere disindaki 30 Haziran sayilmaz


def test_fd_tazelik_FIKSTUR_DURUNCA_susar(conn):
    # Arsiv guncel: kapsanmayan mac yok -> gosterge sessiz (yas alarmi
    # DEGIL gecikme olcusu; sezon arasinda yanlis pozitif uretmez).
    _fd(conn, "2026-08-23")
    _canli_bitmis(conn, "2026-08-22T18:00:00Z", ev="C1")
    t = {r["lig"]: r for r in monitor.fd_tazelik(conn, now=_SIMDI, sezon=_SEZON)}["E0"]
    # POZITIF CAPA: yalniz `bekleyen == 0` iddia etmek yetmez — gosterge
    # tumden bozulsa (orn. sorgu hep bos donse) o iddia yine gecerdi ve test
    # SESSIZCE olcumsuzlesirdi ("hatali konfigurasyon testi KIRMAZ, testi
    # ORTADAN KALDIRIR" sinifi). Ufkun okundugunu da kilitle.
    assert t["fd_son"] == "2026-08-23"
    assert t["bekleyen"] == 0


def test_fd_tazelik_TEMMUZDA_kor_degil(conn):
    """Iki sezon konvansiyonu TEMMUZ'da ayrisir; karistirmak gostergeyi
    tam da varlik sebebi olan ayda kor birakiyordu.

    football_data_uk.latest_season_code AGUSTOS'tan sayar, zaman.sezon_kodu
    TEMMUZ'dan. Ilk yazim FD kodunu alip zaman penceresini kuruyordu:
    15 Temmuz 2026'da kod '2526' -> pencere 2025-07..2026-07 -> o ay oynanan
    maclar YAPISAL OLARAK sayilmiyordu (gostergenin kendi elestirdigi
    fail-open kusuru). MUTASYON: kodu latest_season_code()'a geri cevir.
    """
    _canli_bitmis(conn, "2026-07-15T18:00:00Z", ev="C1")

    def _oku(gun):
        return {r["lig"]: r for r in monitor.fd_tazelik(conn, now=gun)}["E0"]

    # TEK BASINA temmuz okumasi YETMEZ: duvar saati agustostayken hatali
    # surum de kazara dogru pencereyi kurar ve test yilin 11 ayinda VAKUM
    # gecerdi (kacindigimiz sinifin ta kendisi). O yuzden ayni fikstur IKI
    # ANDAN okunur — sonuc `now`a gore DEGISMEK zorunda.
    temmuz = _oku(datetime(2026, 7, 20, 9, 0, tzinfo=timezone.utc))
    haziran = _oku(datetime(2026, 6, 20, 9, 0, tzinfo=timezone.utc))
    assert temmuz["fd_son"] is None  # FD yeni sezon dosyasi agustosa kadar yok
    assert temmuz["bekleyen"] == 1   # 15 Temmuz maci YENI sezona ait
    assert haziran["bekleyen"] == 0  # ayni mac ONCEKI sezonun penceresinde yok


def test_fd_tazelik_SEZONU_da_now_dan_turetir(conn):
    """`now` fonksiyonun TAMAMINI kontrol etmeli — yarim enjeksiyon bomba."""
    _fd(conn, "2026-08-20")
    _canli_bitmis(conn, "2026-08-22T18:00:00Z", ev="C1")
    yakin = {r["lig"]: r for r in monitor.fd_tazelik(conn, now=_SIMDI)}["E0"]
    uzak = {r["lig"]: r for r in monitor.fd_tazelik(
        conn, now=datetime(2030, 3, 1, 9, 0, tzinfo=timezone.utc))}["E0"]
    assert yakin["fd_son"] == "2026-08-20" and yakin["bekleyen"] == 1
    # 2029-30 sezonunda o satirlarin hicbiri yok: sezon `now`dan turedigi
    # icin sonuc DEGISIR. Turemeseydi iki cagri ayni seyi dondururdu.
    assert uzak["fd_son"] is None and uzak["bekleyen"] == 0


def test_fd_tazelik_AF_etiketli_satirdaki_FD_verisini_gorur(conn):
    """B1 artefakti (2026-08-29) gosterge duzeyinde.

    25 Agu'da B1 api-football ile zorlandi; FD ayni maclari ayni gece
    yayinlayip COALESCE ile kartlari o satirlara yazdi ama `source`
    etiketi AF kaldi (upsert_match source'u guncellemez). Source-suzgecli
    eski ufuk alti maci goremeyip 318 saatlik HAYALET gecikme ve
    "+6 FD arsivinde olmayan mac" basiyordu (gercek ~157 saat / 0).
    MUTASYON: arsiv_ufku'yu source suzgecine geri cevir -> kirilir.
    """
    _fd(conn, "2026-08-16")
    # AF-etiketli ama FD verisi tasiyan satir (COALESCE sonrasi hal)
    db.upsert_match(conn, league="E0", season=_SEZON,
                    match_date="2026-08-23", home_team="AF-ev",
                    away_team="AF-dep", source="api-football",
                    fthg=1, ftag=0, ftr="H", hy=2, ay=1, hr=0, ar=0,
                    status="finished")
    _canli_bitmis(conn, "2026-08-22T18:00:00Z", ev="C1")   # ufuk ONCESI
    conn.commit()
    t = {r["lig"]: r
         for r in monitor.fd_tazelik(conn, now=_SIMDI, sezon=_SEZON)}["E0"]
    assert t["fd_son"] == "2026-08-23"
    assert t["bekleyen"] == 0


# ---- print_monitor FD blogu ----------------------------------------------
# `print_monitor` `now` ALMAZ, yani gercek veriyle kurulan bir test duvar
# saatine baglanir (aynen kacindigimiz bomba). Veri fonksiyonu ZATEN yukarida
# test edildi; burada olculen sey PRINT MANTIGIDIR, o yuzden fd_tazelik
# sahtelenir. Blok `cmd_daily` icinden kosar — patlarsa gunluk rutini dusurur.

def _sahte_fd(monkeypatch, *satirlar):
    monkeypatch.setattr(monitor, "fd_tazelik", lambda c, *a, **k: list(satirlar))


def test_print_monitor_FD_SERHINI_basar(conn, capsys, monkeypatch):
    _sahte_fd(monkeypatch, {"lig": "E0", "fd_son": "2026-08-20",
                            "gecikme_saat": 200.0, "bekleyen": 3})
    monitor.print_monitor(conn)
    cikti = capsys.readouterr().out
    assert "FD arsiv gecikmesi" in cikti
    assert "E0 son FD 2026-08-20" in cikti
    assert "+3 FD arsivinde olmayan mac" in cikti
    # E0 korner ligi DEGIL -> gerceklesemeyecek kayip iddia EDILMEMELI
    assert "korner AYAK ACMA kapisi SU AN kapali" not in cikti


def test_print_monitor_KORNER_KAPISI_kapaliyken_ONLEYICI_uyari(conn, capsys,
                                                               monkeypatch):
    """bekleyen == 0 ama gecikme tavani asmis: eski tetik SESSIZDI.

    Turlar arasi/milli arada arsiv guncel olabilir ama son ARSIVLENEN mactan
    bu yana 72 saat gecmisse o ligde korner AYAGI acilamaz. Uyari o an
    gelmezse durum ancak kupon uretilmeye calisilinca gorulur.

    METIN KILIDI (2026-09-03): cumle 2026-08-31'e (8a16cce) kadar "korner
    KESFI kapali ... korner fiyati cekilmiyor" diyordu ve kapi CEKIMDEN
    AYAK ACMAYA tasininca BAYATLADI. Bayatlik canli olculdu: 2026-09-03
    daily'sinde uyari SP1 icin basilirken AYNI kosumda SP1'in korneri
    cekildi (1 mac / 102 oran / 9 buro). Asagidaki iki iddia birlikte
    kilitler — yenisi basilmali, eskisi GERI GELMEMELI.
    """
    _sahte_fd(monkeypatch, {"lig": "SP1", "fd_son": "2026-08-31",
                            "gecikme_saat": 273.0, "bekleyen": 0})
    monitor.print_monitor(conn)
    cikti = capsys.readouterr().out
    assert "korner AYAK ACMA kapisi SU AN kapali: SP1" in cikti
    # Kapali olanin CEKIM olmadigi ACIKCA soylenmeli.
    assert "Korner FIYATI cekilmeye devam eder" in cikti
    # BAYAT CUMLE YASAGI: cekimin durdugunu ima eden eski hal geri gelemez.
    assert "korner kesfi SU AN kapali" not in cikti
    assert "korner fiyati cekilmiyor" not in cikti
    # Tavan ELLE yazilmaz, sabitten turer (makas SLIP_ROI_KELLY kalibi).
    assert f"{odds_api.KORNER_FD_MAX_GECIKME_SAAT} saat tavani" in cikti


def test_print_monitor_FD_SERHI_gereksizken_BASILMAZ(conn, capsys, monkeypatch):
    _sahte_fd(monkeypatch, {"lig": "E0", "fd_son": "2026-08-23",
                            "gecikme_saat": 10.0, "bekleyen": 0})
    monitor.print_monitor(conn)
    assert "FD arsiv gecikmesi" not in capsys.readouterr().out


def test_clv_pinnacle_bilgi_alt_kume_ve_bos():
    # Karisik referans (pinnacle=0 satirlari en-iyi-fiyat fallback'i)
    # ortalamayi sisirir; bilgi fonksiyonu AYNI clv_gate'i yalniz
    # pinnacle==1 alt kumesine uygular — kapi formulune dokunmaz.
    df = pd.DataFrame({
        "alinan":  [2.10, 2.10, 2.60, 2.60],
        "kapanis": [2.00, 2.00, 2.00, 2.00],
        "mac_gunu": ["2026-08-01", "2026-08-02", "2026-08-01", "2026-08-02"],
        "pinnacle": [1, 1, 0, 0]})
    bilgi = monitor.clv_pinnacle_bilgi(df)
    assert bilgi is not None and bilgi["n"] == 2
    karma = monitor.clv_gate(df)
    assert bilgi["clv_mean"] < karma["clv_mean"]
    # Pinnacle'siz kume ve bos cerceve: None (satir uydurulmaz)
    assert monitor.clv_pinnacle_bilgi(df[df["pinnacle"] == 0]) is None
    assert monitor.clv_pinnacle_bilgi(df.iloc[0:0]) is None
