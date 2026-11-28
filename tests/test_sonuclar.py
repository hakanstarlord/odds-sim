"""Sonuclar sayfasi: sezon penceresi + ikiz birlestirme (2026-08-15).

Bu dosyanin varlik sebebi TEK bir risk: ayni gercek mac veritabaninda IKI
satirdir (canli akis + arsiv ikizi) ve birlestirme kirilirsa kullanici ayni
maci iki kez gorur ya da istatistigi kaybeder. Yerel defter bu ikiz cifti
HIC icermiyor (status='settled' = 0 satir), yani kural ancak sentetik
fikturle sinanabilir — asagidaki testlerin cogu MUTASYONLA dogrulandi
(eski/yanlis davranis geri konup testin kirildigi goruldu).
"""

import pytest
from fastapi.testclient import TestClient

from odds_sim import db, panel, panel_api, twin, zaman

CANLI = "the-odds-api"
ARSIV = "football-data.co.uk"


@pytest.fixture(autouse=True)
def _sonuc_onbellegi_temiz():
    """Sezon paketi onbellegi SUREC OMURLUDUR.

    Anahtar (sezon, feeder) + revizyon sayaclaridir; DB YOLUNU icermez
    (mevcut _DEGER_CACHE ile ayni emsal — uretimde bir surec tek deftere
    hizmet eder). Testlerde her tmp veritabani ayni tohum sayaclariyla
    basladigi icin temizlenmezse bir test digerinin paketini okur.
    """
    panel_api._SONUC_CACHE.clear()
    yield
    panel_api._SONUC_CACHE.clear()


@pytest.fixture
def api(tmp_path, monkeypatch):
    """(yazilabilir baglanti, salt-okur API istemcisi) — ayni dosya."""
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    yol = tmp_path / "sonuc.db"
    c = db.connect(yol)
    db.init_db(c)
    yield c, TestClient(panel_api.create_app(db_path=yol))
    c.close()


def _canli(conn, *, lig="E0", tarih="2026-08-10T18:30:00Z",
           ev="Man City", dep="Arsenal", skor=(2, 1), status="settled",
           **kw) -> int:
    ftr = None
    if skor:
        ftr = "H" if skor[0] > skor[1] else ("A" if skor[1] > skor[0] else "D")
    return db.upsert_match(conn, league=lig, match_date=tarih, home_team=ev,
                           away_team=dep, source=CANLI, status=status,
                           fthg=skor[0] if skor else None,
                           ftag=skor[1] if skor else None, ftr=ftr, **kw)


def _arsiv(conn, *, lig="E0", tarih="2026-08-10", ev="Man City",
           dep="Arsenal", skor=(2, 1), korner=(7, 3), iy=(1, 0),
           sezon="2627", xg=None, kart=None) -> int:
    """`kart` = (hy, ay, hr, ar); None -> kart kolonlari NULL kalir (eski
    testlerin evreni degismez)."""
    ftr = "H" if skor[0] > skor[1] else ("A" if skor[1] > skor[0] else "D")
    htr = "H" if iy[0] > iy[1] else ("A" if iy[1] > iy[0] else "D")
    hy, ay, hr, ar = kart if kart else (None, None, None, None)
    mid = db.upsert_match(conn, league=lig, match_date=tarih, home_team=ev,
                          away_team=dep, source=ARSIV, status="finished",
                          season=sezon, fthg=skor[0], ftag=skor[1], ftr=ftr,
                          hc=korner[0], ac=korner[1],
                          hthg=iy[0], htag=iy[1], htr=htr,
                          hy=hy, ay=ay, hr=hr, ar=ar)
    if xg:
        conn.execute("UPDATE matches SET xg_h=?, xg_a=?, xg_source=? WHERE id=?",
                     (xg[0], xg[1], "understat", mid))
    return mid


def _mac(sonuc, ev):
    return next(v for v in sonuc["maclar"] if v["ev"] == ev)


# ---- sezon penceresi ------------------------------------------------------

def test_sezon_kodu_TEMMUZDA_yeni_sezona_gecer():
    from datetime import date
    # OLCULDU: cipa 8 olsaydi 89 satir yanlis sezona duserdi — B1 dort
    # sezonun dordunde temmuzda basliyor (gercek ornek 2025-07-25).
    assert zaman.sezon_kodu(date(2026, 6, 30)) == "2526"
    assert zaman.sezon_kodu(date(2026, 7, 1)) == "2627"
    assert zaman.sezon_kodu(date(2025, 7, 25)) == "2526"


def test_sezon_penceresi_YARI_ACIK():
    assert zaman.sezon_penceresi("2627") == ("2026-07-01", "2027-07-01")


def test_sezon_penceresi_SABITTEN_turer_kodda_ikinci_kez_yazilmaz():
    # MUTASYON: SEZON_BASLANGIC_AYI=8 -> pencere de kaymali. Ilk yazimda
    # '07-01' literaldi ve sabit degisince kod ile pencere AYRISIYORDU.
    ay = int(zaman.sezon_penceresi("2627")[0].split("-")[1])
    assert ay == zaman.SEZON_BASLANGIC_AYI


def test_B1_temmuz_acilis_haftasi_DOGRU_sezonda(conn):
    # MUTASYON: SEZON_BASLANGIC_AYI=8 yapilinca bu mac 2526 penceresinden
    # duser (olculdu: cipa 8 olsaydi 89 satir yanlis sezona giderdi;
    # B1 dort sezonun dordunde temmuzda basliyor).
    _arsiv(conn, lig="B1", tarih="2025-07-25", ev="Genk", dep="Gent",
           sezon="2526")
    conn.commit()
    assert len(panel.season_results(conn, sezon="2526")["maclar"]) == 1
    assert panel.season_results(conn, sezon="2627")["maclar"] == []


def test_pencere_SINIR_GUNLERI(conn):
    # Yari acik [bas, bit): 1 Temmuz ICERIDE, 30 Haziran onceki sezonda.
    _arsiv(conn, tarih="2026-07-01", ev="Ilk", dep="Gun")
    _arsiv(conn, tarih="2026-06-30", ev="Onceki", dep="Sezon", sezon="2526")
    conn.commit()
    r = panel.season_results(conn, sezon="2627")
    assert [v["ev"] for v in r["maclar"]] == ["Ilk"]


def test_arsiv_aday_penceresi_gun_MODIFIKATORUYLE_genisler(conn):
    # Sezonun ILK gunundeki canli macin ikizi arsivde bir onceki gune
    # yazilmis olabilir; aday sorgusu date(?, '-1 day') ile genisler.
    # MUTASYON: date() modifikatorunu kaldirmak bu ikizi bulunamaz yapar.
    _canli(conn, tarih="2026-07-01T00:30:00Z")
    _arsiv(conn, tarih="2026-06-30", sezon="2526")
    conn.commit()
    r = panel.season_results(conn, sezon="2627")
    assert len(r["maclar"]) == 1 and r["maclar"][0]["ikiz"] == twin.ESLESTI


# ---- ikiz birlestirme -----------------------------------------------------

def test_ikiz_TEK_satira_iner_ve_istatistigi_arsivden_alir(conn):
    _canli(conn)
    _arsiv(conn, xg=(2.4, 0.9))
    conn.commit()
    r = panel.season_results(conn, sezon="2627")
    assert len(r["maclar"]) == 1
    v = r["maclar"][0]
    assert v["ikiz"] == twin.ESLESTI
    assert v["canli_id"] and v["arsiv_id"]
    assert (v["ev_gol"], v["dep_gol"]) == (2, 1)
    assert (v["korner_ev"], v["korner_dep"]) == (7, 3)
    assert (v["iy_ev"], v["iy_dep"]) == (1, 0)
    assert v["xg_ev"] == 2.4 and v["xg_kaynak"] == "understat"


def test_kopru_kirilinca_satir_sayisi_ARTAR_tekillestirme_kosuyor(conn, monkeypatch):
    # MUTASYON TESTI: birlestirme calismasaydi zaten iki satir gorurduk,
    # yani "1 satir" iddiasi ancak KIRILABILDIGINDE anlamlidir.
    _canli(conn, ev="Man City", dep="Arsenal")
    _arsiv(conn, ev="Man City", dep="Arsenal")
    conn.commit()
    assert len(panel.season_results(conn, sezon="2627")["maclar"]) == 1
    monkeypatch.setattr(twin, "match_twin",
                        lambda *a, **k: (None, twin.ESLESMEDI))
    assert len(panel.season_results(conn, sezon="2627")["maclar"]) == 2


def test_gun_toleransi_gece_yarisini_gecen_maci_birlestirir(conn):
    # 22:00Z kickoff arsivde ERTESI gune yazilabilir. MUTASYON: tolerans 0.
    _canli(conn, tarih="2026-08-10T22:00:00Z")
    _arsiv(conn, tarih="2026-08-11")
    conn.commit()
    r = panel.season_results(conn, sezon="2627")
    assert len(r["maclar"]) == 1 and r["maclar"][0]["ikiz"] == twin.ESLESTI


def test_coklu_aday_FAIL_CLOSED_ilk_eslesen_kazanmaz():
    # settle.sync_match_stats "ilk eslesen kazanir" der; panel DEMEZ.
    idx, gerekce = twin.match_twin("A", "B", [("A", "B"), ("A", "B")])
    assert idx is None and gerekce == twin.COKLU_ADAY


def test_eslesme_ADAY_SIRASINA_duyarsiz():
    assert twin.match_twin("A", "B", [("X", "Y"), ("A", "B")]) == (1, twin.ESLESTI)
    assert twin.match_twin("A", "B", [("A", "B"), ("X", "Y")]) == (0, twin.ESLESTI)


def test_aday_yokken_gerekce_AD_DEGIL_KAYNAK(conn):
    # MUTASYON: match_twin'de ad kontrolu aday kontrolunun ONUNE alinirsa
    # sezon basinda TUM satirlar "ad-cozulmedi" der ve kullanici var olmayan
    # bir ad sorunu arar. Yerel defterde birebir goruldu.
    assert twin.match_twin(None, None, [])[1] == twin.KAYNAK_YOK
    _canli(conn, ev="Yeni", dep="Takim")
    conn.commit()
    v = panel.season_results(conn, sezon="2627")["maclar"][0]
    assert v["ikiz"] == twin.ARSIV_KAPALI


# ---- arsiv ufku: "gelmedi" ile "tutmadi" ayrimi (2026-08-28) --------------

def _canli_es(sonuc, ev, dep):
    """Ev+deplasman ile TEKIL secim: ayni ada sahip arsiv satiri olabilir."""
    return next(v for v in sonuc["maclar"] if v["ev"] == ev and v["dep"] == dep)


def test_arsiv_UFKUN_OTESINDE_eslesmedi_DEMEZ(conn):
    """Gercek vaka (Hakan panelden bildirdi, 2026-08-26).

    25.08 SP1 Valencia-Real Betis "Eslesmedi" diyordu. Sebep ad koprusu
    DEGILDI — iki ad da arsiv evreninde var ve cozuluyor; FD'nin SP1 2627
    dosyasi 24.08'de bitiyordu. Ama +-1 gun toleransi 24.08'in satirlarini
    "aday" saydigi icin `adaylar` bos degil, match_twin KAYNAK_YOK dalina
    HIC girmiyor ve isim cifti tutmayinca ESLESMEDI yaziliyordu.
    """
    _arsiv(conn, lig="SP1", tarih="2026-08-24", ev="Valencia", dep="Malaga")
    _arsiv(conn, lig="SP1", tarih="2026-08-24", ev="Betis", dep="Deportivo")
    _canli(conn, lig="SP1", tarih="2026-08-25T19:00:00Z",
           ev="Valencia", dep="Betis")
    conn.commit()
    v = _canli_es(panel.season_results(conn, sezon="2627"), "Valencia", "Betis")
    # MUTASYON: panel.py'deki `elif ... ARSIV_GERIDE` dali kaldirilirsa
    # gerekce ESLESMEDI'ye doner ve operatoru KOPRUYU incelemeye gonderir.
    assert v["ikiz"] == twin.ARSIV_GERIDE


def test_ufkun_otesi_AD_COZULMEDI_gerekcesini_YUTMAZ(conn):
    # GUARD (a): dal yalniz ESLESMEDI'yi devralir. AD_COZULMEDI ve
    # COKLU_ADAY GERCEK sorunlardir ve ayni gunde olusabilirler.
    _arsiv(conn, lig="SP1", tarih="2026-08-24", ev="Valencia", dep="Malaga")
    _canli(conn, lig="SP1", tarih="2026-08-25T19:00:00Z",
           ev="Bilinmeyen Kulup", dep="Baska Kulup")
    conn.commit()
    v = _canli_es(panel.season_results(conn, sezon="2627"),
                  "Bilinmeyen Kulup", "Baska Kulup")
    assert v["ikiz"] == twin.AD_COZULMEDI


def test_UFUK_GUNUNDEKI_eslesmeme_temize_cikmaz(conn):
    # GUARD (b): `>` kullanilir, `>=` DEGIL. Arsiv o gunu KAPSIYORSA
    # eslesmeme gercek bir sorundur ve serh edilmemelidir.
    _arsiv(conn, lig="SP1", tarih="2026-08-25", ev="Valencia", dep="Malaga")
    _arsiv(conn, lig="SP1", tarih="2026-08-25", ev="Betis", dep="Deportivo")
    _canli(conn, lig="SP1", tarih="2026-08-25T19:00:00Z",
           ev="Valencia", dep="Betis")
    conn.commit()
    v = _canli_es(panel.season_results(conn, sezon="2627"), "Valencia", "Betis")
    assert v["ikiz"] == twin.ESLESMEDI


def test_IC_BOSLUK_bilincli_olarak_kapsam_disi(conn):
    """OLCULEN SINIR — kaldirilmasi BILINCLI bir karar olmali.

    Arsivde 21 ve 23 var, 22 yok. Ufuk (23) >= mac gunu (22) oldugu icin
    etiket ESLESMEDI kalir. Gerekce: ufkun OTESI kanitlanabilir ("hicbir
    satir o gune ulasmadi"), ic bosluk kanitlanamaz — o gun yayinlanmamis
    da olabilir, gercekten atlanmis da. Fail-closed taraf ESLESMEDI'dir.
    """
    _arsiv(conn, lig="SP1", tarih="2026-08-21", ev="Valencia", dep="Malaga")
    _arsiv(conn, lig="SP1", tarih="2026-08-23", ev="Betis", dep="Deportivo")
    _canli(conn, lig="SP1", tarih="2026-08-22T19:00:00Z",
           ev="Valencia", dep="Betis")
    conn.commit()
    v = _canli_es(panel.season_results(conn, sezon="2627"), "Valencia", "Betis")
    assert v["ikiz"] == twin.ESLESMEDI


def test_arsiv_satiri_YOKKEN_gerekce_ARSIV_KAPALI_kalir(conn):
    # Kullanici "dosya acilmadi" ile "dosya geride" ayrimini gormeli
    # (twin.py'nin "tek 'veri yok' cumlesine indirgenmez" kurali).
    #
    # SIRA IDDIASI YOK ve olmamali: bu vakada match_twin zaten KAYNAK_YOK
    # doner (aday listesi bos), yeni dal ise YALNIZ ESLESMEDI'yi devralir —
    # yani iki dalin sirasi yapisal olarak onemsizdir. Ilk yazimda testin
    # adi sira kilitledigini ima ediyordu; dallari ters cevirmek paketi
    # kirmiyordu, yani ad OLCULMEYEN bir sey iddia ediyordu.
    _canli(conn, lig="SP1", tarih="2026-08-25T19:00:00Z",
           ev="Valencia", dep="Betis")
    conn.commit()
    v = _canli_es(panel.season_results(conn, sezon="2627"), "Valencia", "Betis")
    assert v["ikiz"] == twin.ARSIV_KAPALI


def test_normalize_cakismasinda_eslesme_REDDEDILIR():
    # MUHAFIZ N: 'city' ve 'united' ikisi de _NOISE_TOKENS'ta, yani
    # 'Man City' ve 'Man United' AYNI normalize anahtarina ('man') iner ve
    # teams.py'nin sozlugunde biri sessizce kaybolur.
    evren = ["Man City", "Man United"]
    assert twin.norm_collisions(evren) == {"man"}
    cozum, gerekce = twin.bridge_names(["Man City FC"], evren)["Man City FC"]
    assert cozum is None and gerekce.startswith("belirsiz")


def test_ad_evreni_TEK_LIG_kodundan_kurulur(conn):
    # Feeder golgesi (Club Brugge / Club Brugge II): feeder ligdeki yakin
    # adli kimlik UST ligin evrenine SIZMAMALI.
    _canli(conn, lig="B1", ev="Club Brugge", dep="Leuven")
    _arsiv(conn, lig="B1", ev="Club Brugge KV", dep="Leuven")
    _arsiv(conn, lig="B1B", ev="Club Brugge II", dep="Leuven")
    conn.commit()
    r = panel.season_results(conn, sezon="2627")          # feeder KAPALI
    assert [v["lig"] for v in r["maclar"]] == ["B1"]


def test_ikiz_reddedilince_canlidaki_korner_KOPYASI_gosterilmez(conn):
    # settle.sync_match_stats korneri canli satira KOPYALAR. Panel ikizi
    # reddettiyse o kopya "dogrulanmis olcum" gibi gosterilemez —
    # `hc_source` diye bir kolon yok. MUTASYON: COALESCE'i canli lehine cevir.
    _canli(conn, ev="Cozulmez Ad", dep="Baska", hc=9, ac=4)
    conn.commit()
    v = panel.season_results(conn, sezon="2627")["maclar"][0]
    assert v["ikiz"] != twin.ESLESTI
    assert v["korner_ev"] is None and v["korner_dep"] is None


def test_celiskili_skor_IKI_DEGERI_de_tasir(conn):
    # H2 kurali: skor geriye donuk DEGISTIRILMEZ, isaretlenir.
    _canli(conn, skor=(2, 1))
    _arsiv(conn, skor=(3, 1))
    conn.commit()
    v = panel.season_results(conn, sezon="2627")["maclar"][0]
    assert v["skor_celiskili"] is True
    assert v["canli_skor"] == (2, 1) and v["arsiv_skor"] == (3, 1)


def test_void_mac_arsiv_skoruyla_KENDI_DURUMUNU_tasir(conn):
    mid = _canli(conn, skor=None, status="void")
    conn.execute("UPDATE matches SET void_reason=? WHERE id=?",
                 ("timeout-72h", mid))
    _arsiv(conn, skor=(1, 0))
    conn.commit()
    v = panel.season_results(conn, sezon="2627")["maclar"][0]
    assert v["durum"] == "void" and v["void_gerekce"] == "timeout-72h"
    assert (v["ev_gol"], v["dep_gol"]) == (1, 0)   # arsivden okunur


def test_kickoffu_gecmis_sonucsuz_mac_BEKLIYOR_olarak_girer(conn):
    _canli(conn, tarih="2026-07-05T18:00:00Z", skor=None, status="scheduled")
    conn.commit()
    v = panel.season_results(conn, sezon="2627")["maclar"][0]
    assert v["durum"] == "bekliyor" and v["ev_gol"] is None


def test_olasi_ikiz_serhi_iki_satiri_da_isaretler(conn):
    # Kopru kirildiginda ayni mac iki satir kalir; kullanici iliskiyi
    # gorebilmeli. OTOMATIK BIRLESTIRME YOK.
    _canli(conn, ev="Galatasaray", dep="Akhisar Belediyespor", lig="T1")
    _arsiv(conn, ev="Galatasaray SK", dep="Corum FK", lig="T1")
    conn.commit()
    r = panel.season_results(conn, sezon="2627")
    assert len(r["maclar"]) == 2
    assert all(v["olasi_ikiz"] for v in r["maclar"])


# ---- tahmin / kupon -------------------------------------------------------

def test_model_etiketi_mac_basina_TEK_secilir_ortalanmaz(conn):
    mid = _canli(conn)
    for outcome, p in (("H", 0.5), ("D", 0.3), ("A", 0.2)):
        db.upsert_prediction(conn, mid, "1x2", outcome, p, "eski-etiket",
                             "2026-08-09T06:00:00Z")
    for outcome, p in (("H", 0.7), ("D", 0.2), ("A", 0.1)):
        db.upsert_prediction(conn, mid, "1x2", outcome, p, "yeni-etiket",
                             "2026-08-10T06:00:00Z")
    conn.commit()
    t = panel.season_results(conn, sezon="2627")["tahminler"][mid]
    assert t["model"] == "yeni-etiket" and t["H"] == 0.7


def test_eksik_dagilim_ve_fallback_tahmini_GOSTERILMEZ(conn):
    eksik = _canli(conn, ev="Eksik", dep="A")
    fb = _canli(conn, ev="Fallback", dep="B")
    db.upsert_prediction(conn, eksik, "1x2", "H", 0.5, "m", "2026-08-10T06:00:00Z")
    for outcome, p in (("H", 0.5), ("D", 0.3), ("A", 0.2)):
        db.upsert_prediction(conn, fb, "1x2", outcome, p, "m",
                             "2026-08-10T06:00:00Z", fallback=1)
    conn.commit()
    assert panel.season_results(conn, sezon="2627")["tahminler"] == {}


def test_detay_tahminleri_ETIKETI_MARKET_BASINA_secer(conn):
    """predict TEK kosumda IKI etiket yazar ve created_at ikisinde de AYNIDIR.

    GERCEK VERIDE KIRILDI (yerel defter, mac 8909): mac basina tek
    (created_at, model) secilince esit damgada max() beraberligi
    LEKSIKOGRAFIK kiriliyor ve '...+xgb-a0.5+htft-c1' DAIMA kazaniyordu —
    detay karti 1X2/Ust-Alt/KG/Korner'i TAMAMEN dusurup yalniz IY/MS'yi
    gosteriyordu. MUTASYON: secimi yeniden mac basina al.
    """
    mid = _canli(conn)
    damga = "2026-08-10T06:00:00Z"
    for outcome, p in (("H", 0.6), ("D", 0.25), ("A", 0.15)):
        db.upsert_prediction(conn, mid, "1x2", outcome, p, "dc+xgb-a0.5", damga)
    # AYNI damga, EK-SON EKLI etiket (leksikografik olarak DAHA BUYUK)
    db.upsert_prediction(conn, mid, "ht_ft", "1/1", 0.3,
                         "dc+xgb-a0.5+htft-c1", damga)
    conn.commit()
    satirlar = panel.match_predictions(conn, mid)
    assert {r[0] for r in satirlar} == {"1x2", "ht_ft"}
    assert sum(1 for r in satirlar if r[0] == "1x2") == 3
    # Market ICINDE hala TEK etiket (Y-01 ihlal edilmiyor)
    assert len({r[3] for r in satirlar if r[0] == "1x2"}) == 1


def test_ayni_arsiv_satirini_IKI_canli_satir_alamaz(conn):
    """TERS YON tekilligi (fail-closed).

    Gercek senaryo: mac ertelenir, saglayici YENI external_id ile yeni satir
    acar, eski satir 'scheduled' olarak defterde kalir. Ikisi de ayni adlari
    tasidigi icin ayni arsiv ikizine eslesirdi ve tek gercek mac sayfada IKI
    kez, IKISI DE "iki kaynak dogruladi" rozetiyle gorunurdu — sayfanin var
    olma sebebi olan cift sayim, tam da "birlestirildi" denen yerde.
    MUTASYON: coklu-sahip dalini kaldir.
    """
    _canli(conn, tarih="2026-08-10T18:30:00Z", skor=None, status="scheduled")
    _canli(conn, tarih="2026-08-11T18:30:00Z")
    _arsiv(conn, tarih="2026-08-11")
    conn.commit()
    r = panel.season_results(conn, sezon="2627")
    assert len(r["maclar"]) == 3                       # ikisi canli + arsiv
    assert all(v["ikiz"] != twin.ESLESTI for v in r["maclar"])
    assert sum(1 for v in r["maclar"]
               if v["ikiz"] == twin.COKLU_SAHIP) == 2
    # Hicbiri istatistigi ALMAZ — belirsizlikte eslesmeme.
    assert all(v["korner_ev"] is None for v in r["maclar"] if v["canli_id"])


def test_bekleyen_mac_ARSIV_SKORUNU_gizlemez(conn):
    """Sezon basinda ~34 saat suren durum: arsiv skoru yazmis ama capraz
    kaynak kapisi yuzunden canli satir hala 'scheduled'.

    Skor BILINIYOR ve gosterilir; bekleyen sey akisin ONAYIDIR. (Arayuz
    tarafinda ayni satirin Model kolonu bu skordan turetilen isabeti
    basiyordu, yani skoru gizlemek ayni ekranda iki cevap uretiyordu.)
    """
    _canli(conn, tarih="2026-08-10T18:30:00Z", skor=None, status="scheduled")
    _arsiv(conn, tarih="2026-08-10", skor=(2, 1))
    conn.commit()
    v = panel.season_results(conn, sezon="2627")["maclar"][0]
    assert v["durum"] == "bekliyor" and v["ikiz"] == twin.ESLESTI
    assert (v["ev_gol"], v["dep_gol"]) == (2, 1) and v["sonuc"] == "H"


def test_olasi_ikiz_kovalama_KAYIPSIZ_ve_olcekli(conn):
    """Kovalama (lig, gun) bazlidir; ayni sonucu naif cift dongusuyle verir.

    O(n^2) dongusu OLCULDU: 600 acik satirda 179.700 cift / 2,14 sn.
    """
    _canli(conn, ev="Galatasaray", dep="Akhisar Belediyespor", lig="T1")
    _arsiv(conn, ev="Galatasaray SK", dep="Corum FK", lig="T1")
    # TUZAK SATIR: BASKA ligde, ama ORTAK TOKEN tasiyan bir arsiv kaydi.
    # Token denetimi bunu tek basina eleyemez — eleyen sey (lig, gun)
    # kovalamasidir. MUTASYON: kovayi duzlestirip tum arsivi tara.
    _arsiv(conn, ev="Galatasaray Istanbul", dep="Baska Takim", lig="E0")
    conn.commit()
    r = panel.season_results(conn, sezon="2627")
    isaretli = {v["ev"] for v in r["maclar"] if v["olasi_ikiz"]}
    assert isaretli == {"Galatasaray", "Galatasaray SK"}


def test_detay_tahminleri_OKUNMA_sirasinda(conn):
    # HAM alfabetik sira 1X2'yi "2 / X / 1" diye dizerdi (A < D < H) —
    # tarayicida goruldu. Alt/ust ayni cizginin iki yakasi yan yana.
    mid = _canli(conn)
    for market, outcome in (("1x2", "A"), ("1x2", "D"), ("1x2", "H"),
                            ("totals", "under2.5"), ("totals", "over2.5"),
                            ("totals", "over9.5")):
        db.upsert_prediction(conn, mid, market, outcome, 0.5, "m",
                             "2026-08-10T06:00:00Z")
    conn.commit()
    assert [(r[0], r[1]) for r in panel.match_predictions(conn, mid)] == [
        ("1x2", "H"), ("1x2", "D"), ("1x2", "A"),
        ("totals", "over2.5"), ("totals", "under2.5"), ("totals", "over9.5")]


def test_kupon_ayak_sayaci_ayri_sorgudan_gelir(conn):
    mid = _canli(conn)
    conn.commit()
    assert panel.coupon_leg_counts(conn, [mid]) == {}


# ---- API ucu --------------------------------------------------------------

def test_bos_defterde_200_ve_bos_liste(api):
    # Kolonsuz cerceve / KeyError sinifi: bos defter 500 vermemeli.
    _, cl = api
    y = cl.get("/api/sonuclar")
    assert y.status_code == 200
    assert y.json()["maclar"] == []
    # Icinde bulunulan sezon defterde HIC gecmese bile secicide olmali.
    assert zaman.sezon_kodu() in y.json()["sezonlar"]


def test_gecersiz_parametreler_SESSIZ_BOS_LISTE_dondurmez(api):
    _, cl = api
    assert cl.get("/api/sonuclar?sezon=abc").status_code == 422    # bicim
    assert cl.get("/api/sonuclar?bas=xx").status_code == 422       # bicim
    assert cl.get("/api/sonuclar?bas=2026-02-31").status_code == 400  # takvim
    assert cl.get(                                                # ters aralik
        "/api/sonuclar?bas=2026-08-10&bit=2026-08-01").status_code == 400
    # BICIMCE gecerli ama defterde OLMAYAN sezon: 200 + bos liste
    # dondurmek "bu sezonda mac yok" diye okunurdu (olculdu: '0000' icin
    # pencere '0-01-01' gibi bozuk bir damga bile uretiliyordu).
    for kod in ("0000", "2100", "1900"):
        assert cl.get(f"/api/sonuclar?sezon={kod}").status_code == 400


def test_sezon_penceresi_takvim_dalinda_SIFIR_DOLGULU():
    # f"{0}-01-01" -> '0-01-01' ISO DEGILDIR; SQLite date() cozemez.
    assert zaman.sezon_penceresi("0007") == ("0007-01-01", "0008-01-01")


def test_kickoff_gecince_ONBELLEK_DONMAZ(api, monkeypatch):
    """Onbellek anahtari (sezon, feeder, rev_matches, rev_predictions) ve
    TTL YOK; dolayisiyla sorgu ZAMANA BAGLI OLAMAZ.

    Ilk yazimda canli sorgu `datetime(match_date) < datetime('now')`
    tasiyordu: 18:30 kickoff'lu mac 18:00'de dolan pakete girmiyor, arada
    matches/predictions'a yazan is olmadigi icin (fetch-closing yalnizca
    kickoff'u GECMEMIS maci hedefler) ertesi sabahki daily'ye kadar listede
    HIC gorunmuyor ve sayac "bekleyen: 0" diyordu.

    MUTASYON: zaman yuklemini sorguya geri koy — HICBIR DB YAZIMI
    OLMADAN saatin gecmesi listeyi buyutmeli.
    """
    from datetime import datetime, timezone

    c, cl = api
    _canli(c, tarih="2026-08-20T18:30:00Z", skor=None, status="scheduled")
    c.commit()

    monkeypatch.setattr(panel_api, "_simdi",
                        lambda: datetime(2026, 8, 20, 18, 0, tzinfo=timezone.utc))
    once = cl.get("/api/sonuclar?sezon=2627").json()
    assert once["maclar"] == []

    # SAAT ILERLER, DEFTERE DOKUNULMAZ (revizyon sayaclari SABIT).
    monkeypatch.setattr(panel_api, "_simdi",
                        lambda: datetime(2026, 8, 20, 19, 0, tzinfo=timezone.utc))
    sonra = cl.get("/api/sonuclar?sezon=2627").json()
    assert len(sonra["maclar"]) == 1
    assert sonra["maclar"][0]["durum"] == "bekliyor"


def test_tarih_only_satir_SAAT_UYDURMAZ(api):
    c, cl = api
    _arsiv(c, tarih="2026-08-10")
    c.commit()
    d = cl.get("/api/sonuclar").json()["maclar"][0]
    assert d["tarih"]["tam"] is False and d["tarih"]["iso"].startswith("2026-08-10")


def test_kullanici_filtresi_BIRLESTIRMEDEN_SONRA_uygulanir(api):
    # KESKIN SENARYO: kullanici 11 Agustos'u suzuyor; macin CANLI ayagi o
    # gunde ama ARSIV ikizi ertesi gune yazilmis (gec kickoff, tarih-only).
    # Suzgec sorguya tasinsaydi arsiv ayagi pencerenin DISINDA kalirdi ve
    # ayni mac ikizsiz gorunurdu — yani istatistigi kullanicinin sectigi
    # tarih araligi belirlerdi. Birlestirme once, suzgec sonra.
    c, cl = api
    _canli(c, tarih="2026-08-11T19:00:00Z")
    _arsiv(c, tarih="2026-08-12")
    c.commit()
    d = cl.get("/api/sonuclar?bas=2026-08-11&bit=2026-08-11").json()
    assert len(d["maclar"]) == 1
    assert d["maclar"][0]["ikiz"] == twin.ESLESTI
    assert d["maclar"][0]["korner_ev"] == 7          # ikiz istatistigi duruyor


def test_eslesme_TARIH_FILTRESINDEN_BAGIMSIZ(api):
    # Ad evreni sezonun TAMAMINDAN kurulur; dar pencerede difflib yakin
    # olmayan bir ada yapisabilirdi. MUTASYON: evreni pencereye daralt.
    c, cl = api
    _canli(c, tarih="2026-08-10T18:30:00Z")
    _arsiv(c, tarih="2026-08-10")
    c.commit()
    genis = cl.get("/api/sonuclar").json()["maclar"][0]
    dar = cl.get("/api/sonuclar?bas=2026-08-10&bit=2026-08-10").json()["maclar"][0]
    assert genis["ikiz"] == dar["ikiz"] == twin.ESLESTI
    assert genis["arsiv_id"] == dar["arsiv_id"]


def test_isabet_SUNUCUDA_hesaplanir_bekleyende_None(api):
    c, cl = api
    biten = _canli(c, ev="Man City", dep="Arsenal", skor=(2, 1))
    bekleyen = _canli(c, ev="Chelsea", dep="Everton", skor=None,
                      status="scheduled", tarih="2026-08-09T18:00:00Z")
    for mid in (biten, bekleyen):
        for outcome, p in (("H", 0.6), ("D", 0.25), ("A", 0.15)):
            db.upsert_prediction(c, mid, "1x2", outcome, p, "m",
                                 "2026-08-08T06:00:00Z")
    c.commit()
    d = {v["ev"]: v for v in cl.get("/api/sonuclar").json()["maclar"]}
    assert d["Man City"]["tahmin"]["mod"] == "H"
    assert d["Man City"]["tahmin"]["isabet"] is True
    # Sonucu olmayan macta isabet False DEGIL None: "model yanildi" denmez.
    assert d["Chelsea"]["tahmin"]["isabet"] is None


def test_yanit_pencerenin_TAMAMINI_dondurur_kirpma_yok(api):
    """Sayfa sayaclarini `maclar` listesinden turetir — liste KIRPILIRSA
    o sayilar SESSIZCE yanlis olur.

    Sunucu bir donem ayrica bir `sayaclar` blogu donduruyordu; SPA onu hic
    okumuyordu ama test onu kilitliyordu. Kimsenin okumadigi ama testli
    sozlesme ileride yanlis baglanmaya davetiyedir (bu depoda "ayni kavram
    iki yuzeyde iki sayi" sinifi tekrar ediyor), o yuzden blok kaldirildi
    ve yerine listenin TAM oldugu kilitlendi."""
    c, cl = api
    for i in range(7):
        _canli(c, ev=f"Ev{i}", dep=f"Dep{i}", tarih=f"2026-08-0{i + 1}T18:00:00Z")
    c.commit()
    y = cl.get("/api/sonuclar").json()
    assert len(y["maclar"]) == 7
    assert "sayaclar" not in y

def test_skor_kunyesi_ALAN_BAZINDA(api):
    c, cl = api
    _canli(c, skor=(2, 1))
    _arsiv(c, skor=(2, 1))
    c.commit()
    assert cl.get("/api/sonuclar").json()["maclar"][0]["skor_kaynak"] == "iki-kaynak"


def test_detay_ucu_ve_bilinmeyen_id(api):
    c, cl = api
    mid = _canli(c)
    _arsiv(c)
    db.upsert_prediction(c, mid, "totals", "over2.5", 0.6, "m",
                         "2026-08-09T06:00:00Z")
    c.commit()
    d = cl.get(f"/api/sonuclar/{mid}").json()
    assert d["korner_ev"] == 7
    assert [t["market"] for t in d["tahminler"]] == ["totals"]
    assert d["kupon_ayaklari"] == [] and d["defter"] == []
    assert cl.get("/api/sonuclar/999999").status_code == 404


def test_mac_ucunun_SCHEDULED_kapisi_gevsemedi(api):
    # O-03: oynanmis mac /api/mac'ten OKUNMAZ; Kupon Oner akisiyla
    # paylasilan koruma bu turda gevsetilmedi.
    c, cl = api
    mid = _canli(c)
    c.commit()
    assert cl.get(f"/api/mac/{mid}").status_code == 404
    assert cl.get(f"/api/sonuclar/{mid}").status_code == 200


def test_sonuclar_ucu_SALT_OKUR(api):
    c, cl = api
    _canli(c)
    c.commit()
    assert cl.get("/api/sonuclar").status_code == 200      # query_only altinda
    for yontem in (cl.post, cl.put, cl.delete, cl.patch):
        assert yontem("/api/sonuclar").status_code == 405


def test_celiskili_skorda_ISABET_None_taraf_secilmez(api):
    """Sayfa skorda BILEREK taraf tutmuyor ("2-1 / 1-2" yazip "geriye donuk
    degistirilmez" diyor) — isabet de tutmamali.

    `sonuc` alani celiskide sessizce CANLI tarafi alir (_varlik), yani
    isabeti oradan turetmek skorda REDDEDILEN secimi isabette yapmak
    olurdu. Ustelik ✓/✕ modelin isabet algisini besleyen tek gorsel kanit.
    MUTASYON: `or v["skor_celiskili"]` kosulunu kaldir.
    """
    c, cl = api
    mid = _canli(c, skor=(2, 1))          # canli: ev kazandi
    _arsiv(c, skor=(1, 2))                # arsiv: deplasman kazandi
    for outcome, p in (("H", 0.6), ("D", 0.25), ("A", 0.15)):
        db.upsert_prediction(c, mid, "1x2", outcome, p, "m", "2026-08-09T06:00:00Z")
    c.commit()
    v = cl.get("/api/sonuclar").json()["maclar"][0]
    assert v["skor_celiskili"] is True
    assert v["tahmin"]["mod"] == "H"
    assert v["tahmin"]["isabet"] is None       # ✓ DE ✕ DE cizilmez


def test_void_mac_skorsuzken_BEKLIYOR_sayilmaz(api):
    """Iptal edilen macin skoru HIC gelmez ve arsiv ikizi de olmaz.

    Arayuzde `ev_gol == null` dali turuncu "Bekliyor" cipi basiyordu, ama
    ayni satir Kaynak kolonunda "Void" diyor ve "Sonuc bekleyen" KPI'si
    void'i SAYMIYOR — tablo ile KPI celisiyordu.
    """
    c, cl = api
    mid = _canli(c, skor=None, status="void")
    c.execute("UPDATE matches SET void_reason=? WHERE id=?", ("timeout-72h", mid))
    c.commit()
    v = cl.get("/api/sonuclar").json()["maclar"][0]
    assert v["durum"] == "void" and v["ev_gol"] is None
    # KPI'nin saydigi durum 'bekliyor'dur; void ondan AYRI bir sinif.
    assert v["durum"] != "bekliyor"


# ---- ucuncu capraz-kaynak: saglayici skoru <-> bizim skorumuz -------------

def test_gec_sonuc_gerekcesi_ROUND_TRIP(conn):
    """Yazar ve okuyucu AYNI formati paylasir.

    `reconcile_status` mesaji elle yazsaydi, metin bir gun yeniden
    yazildiginda `provider_score_conflicts` SESSIZCE ayristiramaz olurdu —
    yani sigorta calisiyormus gibi gorunup hicbir sey olcmezdi.
    MUTASYON: gec_sonuc_gerekce'nin metnini degistir.
    """
    from odds_sim import settle
    assert settle.gec_sonuc_skoru(settle.gec_sonuc_gerekce("FT", 2, 1)) == (2, 1)
    # UZATMALI mac KARSILASTIRILMAZ: saglayicinin `goals`u uzatma dahildir,
    # bizim fthg/ftag 90 dakikadir — karsilastirmak SAHTE celiski uretirdi.
    assert settle.gec_sonuc_skoru(settle.gec_sonuc_gerekce("AET", 3, 2)) is None
    assert settle.gec_sonuc_skoru("alakasiz metin") is None


def test_saglayici_skoru_AYRISINCA_isaretlenir_skor_DEGISMEZ(api):
    """Y-10: otomatik duzeltme YOK, yalniz gorunur kilma."""
    from odds_sim import db as _db, settle
    c, cl = api
    mid = _canli(c, skor=(3, 1))                    # BIZIM yazdigimiz
    _db.log_status(c, mid, "scheduled", "gec-sonuc", "api-football",
                   settle.gec_sonuc_gerekce("FT", 2, 1))   # SAGLAYICI
    c.commit()
    celiski = settle.provider_score_conflicts(c)
    assert len(celiski) == 1
    assert celiski[0][5] == "2-1" and celiski[0][6] == "3-1"
    v = cl.get("/api/sonuclar").json()["maclar"][0]
    assert v["saglayici_celiskisi"] is True
    assert (v["ev_gol"], v["dep_gol"]) == (3, 1)    # skor DEGISMEDI


def test_saglayici_skoru_UYUNCA_isaret_YOK(api):
    from odds_sim import db as _db, settle
    c, cl = api
    mid = _canli(c, skor=(2, 1))
    _db.log_status(c, mid, "scheduled", "gec-sonuc", "api-football",
                   settle.gec_sonuc_gerekce("FT", 2, 1))
    c.commit()
    assert settle.provider_score_conflicts(c) == []
    assert cl.get("/api/sonuclar").json()["maclar"][0]["saglayici_celiskisi"] is False


def test_provider_score_conflicts_SALT_OKUR(api):
    """Panel `query_only` altinda cagirir — gizli yazim ARALIKLI 500 verir."""
    from odds_sim import db as _db, settle
    c, cl = api
    mid = _canli(c, skor=(3, 1))
    _db.log_status(c, mid, "scheduled", "gec-sonuc", "api-football",
                   settle.gec_sonuc_gerekce("FT", 2, 1))
    c.commit()
    once = c.execute("SELECT COUNT(*) FROM status_log").fetchone()[0]
    assert cl.get("/api/sonuclar").status_code == 200
    assert cl.get(f"/api/sonuclar/{mid}").status_code == 200
    assert c.execute("SELECT COUNT(*) FROM status_log").fetchone()[0] == once


# ---- kart (2026-09-06, Hakan "kart bilgilerini ekleyelim") ------------------
# Korner sozlesmesinin ikizi: kart YALNIZ arsiv ikizinden, puan araligi
# settle.kart_puan_araligi'ndan (panelde ikinci kopya yok), eksik kolonda
# fail-closed. Yerel defterde 2627 kart satiri YOK (kolon 2026-08-25'te
# acildi, yerel kopya bayat) — sentetik fikstur, mutasyonla dogrulandi.

def test_kart_istatistigi_YALNIZ_arsiv_ikizinden_gelir(conn):
    # Canli satirda FARKLI degerler (sync_match_stats kopyasi gibi): panel
    # ikizi buldugunda arsivi okur, canliyi degil. MUTASYON: _varlik'te
    # ikiz yerine canli kolonlarini okutunca duser.
    _canli(conn, hy=9, ay=9, hr=3, ar=3)
    _arsiv(conn, kart=(2, 1, 0, 1))
    conn.commit()
    v = panel.season_results(conn, sezon="2627")["maclar"][0]
    assert v["ikiz"] == twin.ESLESTI
    assert (v["sari_ev"], v["sari_dep"], v["kirmizi_ev"], v["kirmizi_dep"]) == (2, 1, 0, 1)


def test_ikiz_reddedilince_canlidaki_kart_KOPYASI_gosterilmez(conn):
    # test_ikiz_reddedilince_canlidaki_korner_KOPYASI_gosterilmez'in ikizi.
    _canli(conn, ev="Cozulmez Ad", dep="Baska", hy=2, ay=1, hr=0, ar=0)
    conn.commit()
    v = panel.season_results(conn, sezon="2627")["maclar"][0]
    assert v["ikiz"] != twin.ESLESTI
    assert v["sari_ev"] is None and v["kirmizi_dep"] is None


def test_kart_puani_SETTLE_ile_ayni_kaynaktan_ingiliz_bandi(api):
    # E0: FD ikinci sarinin ilk sarisini yazmaz -> ust = alt + kirmizi.
    # SP1: alt == ust. Formul panelde YAZILMAZ, settle'dan okunur.
    from odds_sim import settle

    c, cl = api
    _canli(c)                                            # E0 (varsayilan)
    _arsiv(c, kart=(2, 1, 0, 1))
    _canli(c, lig="SP1", ev="Sevilla", dep="Betis")
    _arsiv(c, lig="SP1", ev="Sevilla", dep="Betis", kart=(2, 1, 0, 1))
    c.commit()
    satir = {m["lig"]: m for m in cl.get("/api/sonuclar").json()["maclar"]}
    assert satir["E0"]["kart_puan"] == list(settle.kart_puan_araligi("E0", 2, 1, 0, 1)) == [5, 6]
    assert satir["SP1"]["kart_puan"] == [5, 5]
    # Takim bazli aralik: karsi taraf sifirlanarak AYNI fonksiyondan.
    assert satir["E0"]["kart_puan_ev"] == [2, 2]
    assert satir["E0"]["kart_puan_dep"] == [3, 4]
    assert satir["E0"]["istatistik_var"] is True
    # Detay ucu ayni satir kurucusunu kullanir — alanlar orada da var.
    d = cl.get(f"/api/sonuclar/{satir['E0']['id']}").json()
    assert (d["sari_ev"], d["kirmizi_dep"], d["kart_puan"]) == (2, 1, [5, 6])


def test_kart_kolonu_eksikse_puan_None_FAIL_CLOSED(api):
    c, cl = api
    _canli(c)
    mid = _arsiv(c)
    c.execute("UPDATE matches SET hy=2, ay=1, hr=0 WHERE id=?", (mid,))  # ar NULL
    c.commit()
    m = cl.get("/api/sonuclar").json()["maclar"][0]
    assert m["sari_ev"] == 2 and m["kirmizi_dep"] is None
    assert m["kart_puan"] is None and m["kart_puan_dep"] is None
    assert m["kart_puan_ev"] == [2, 2]      # ev tarafinin dort girdisi tam


def test_yalniz_kart_verisi_olan_ikiz_ISTATISTIKLI_sayilir(api):
    # KPI altyazisi "korner / ilk yari / kart verisi olan" der; sayac da
    # ucunu birden saymali. MUTASYON: istatistik_var'dan kart terimini cikar.
    c, cl = api
    _canli(c)
    mid = _arsiv(c, kart=(1, 1, 0, 0))
    c.execute("UPDATE matches SET hc=NULL, ac=NULL, hthg=NULL, htag=NULL, htr=NULL "
              "WHERE id=?", (mid,))
    c.commit()
    m = cl.get("/api/sonuclar").json()["maclar"][0]
    assert m["korner_ev"] is None and m["iy_ev"] is None
    assert m["istatistik_var"] is True
