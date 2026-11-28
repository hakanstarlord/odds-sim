"""football-data indirme/ayristirma dayanikliligi (kod inceleme O-09/O-10)."""

import pathlib

import pandas as pd
import pytest
import requests

from odds_sim import db, football_data_uk as fd, ingest_validation


def test_store_season_karisik_tarih_formati(conn):
    # ISO + gg/aa/yyyy karisik dosya: eskiden gg/aa yalniz TUM seri bozuksa
    # deneniyordu, karisik dosyada satirlar SESSIZCE dusuyordu (O-10)
    df = pd.DataFrame({
        "Date": ["2026-08-08", "09/08/2026"],
        "HomeTeam": ["A", "B"], "AwayTeam": ["X", "Y"],
        "FTHG": [1, 2], "FTAG": [0, 2], "FTR": ["H", "D"],
    })
    n_matches, _ = fd.store_season(conn, "E0", "2627", df)
    assert n_matches == 2
    days = {r[0][:10] for r in conn.execute("SELECT match_date FROM matches")}
    assert days == {"2026-08-08", "2026-08-09"}


def test_store_season_bozuk_tarihi_sessizce_atlamaz(conn):
    df = pd.DataFrame({
        "Date": ["bozuk"], "HomeTeam": ["A"], "AwayTeam": ["B"],
        "FTHG": [1], "FTAG": [0], "FTR": ["H"],
    })
    with pytest.raises(ingest_validation.IngestValidationError, match="tarih"):
        fd.store_season(conn, "E0", "2627", df)
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 0


def _csv(satirlar: list[str]) -> bytes:
    return ("Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR\n"
            + "".join(s + "\n" for s in satirlar)).encode("utf-8")


def _iyi(i: int) -> str:
    return f"2026-08-{10 + i:02d},Ev{i},Dep{i},1,0,H"


def test_download_season_tekil_bozuk_satiri_eler_sezonu_dusurmez(monkeypatch):
    # 2026-08-01 REGRESYON KILIDI: on_bad_lines='error' + dropna'siz kati NaN
    # kapisi tek satir yuzunden TUM lig-sezonu dusuruyordu; gunluk tarihsel
    # tazeleme sessizce sifira iniyordu (tek iz daily.log'da bir satir).
    csv = _csv([_iyi(i) for i in range(10)]
               + ["2026-08-25,Ertelenen,Rakip,,,"]   # oynanmamis mac: skor bos
               + [",,,,,"])                          # dosya sonu bos-virgul satiri
    monkeypatch.setattr(fd.http_client, "get", lambda *a, **kw: _Resp(200, csv))
    df, source = fd.download_season("E0", "2627")
    assert source == "football-data.co.uk"
    assert len(df) == 10                              # 12 satirin ikisi elendi
    assert "Ertelenen" not in set(df["HomeTeam"])


def _div_csv(div: str, n: int = 4) -> bytes:
    """`Div` kolonlu gercek football-data bicimi."""
    bas = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR\n"
    return (bas + "".join(f"{div},2026-08-{10 + i:02d},Ev{i},Dep{i},1,0,H\n"
                          for i in range(n))).encode("utf-8")


def test_download_season_BASKA_LIGIN_dosyasini_reddeder(monkeypatch):
    """2026-08-15 CANLI HASAR: sunucu olmayan dosyada BENZER ADLIYA yonlendirir.

    Olculen gercek yonlendirmeler (sezon basi, dosya henuz acilmamis):
        mmz4281/2627/E0.csv  -> 301 -> EC.csv  (National League)
        mmz4281/2627/SP1.csv -> 301 -> P1.csv  (Portekiz)
    `requests` 301'i takip eder ve donen dosya bicimce KUSURSUZDUR — zorunlu
    kolonlar tam, satirlar gecerli — yani onceki dogrulamalarin HICBIRI
    goremezdi. Veri `league='E0'` diye yazildi ve `backtest.load_league`
    onu Premier Lig egitimine soktu.
    """
    monkeypatch.setattr(fd.http_client, "get",
                        lambda *a, **kw: _Resp(200, _div_csv("EC")))
    with pytest.raises(ingest_validation.IngestValidationError, match="lig uyusmazligi"):
        fd.download_season("E0", "2627")


def test_download_season_DOGRU_ligi_gecirir(monkeypatch):
    monkeypatch.setattr(fd.http_client, "get",
                        lambda *a, **kw: _Resp(200, _div_csv("E0")))
    df, _ = fd.download_season("E0", "2627")
    assert len(df) == 4


def test_download_season_FEEDER_kodu_site_koduyla_karsilastirilir(monkeypatch):
    # E0B sitede E1'dir (FD_CODES); karsilastirma depo koduyla yapilsaydi
    # butun feeder ligleri yanlislikla reddedilirdi.
    monkeypatch.setattr(fd.http_client, "get",
                        lambda *a, **kw: _Resp(200, _div_csv("E1")))
    df, _ = fd.download_season("E0B", "2627")
    assert len(df) == 4


def test_download_season_AYNA_Div_tasimadigi_icin_kontrolu_atlar(monkeypatch):
    # Ayna URL'i lig KLASORUYLE secilir, yani ad-benzerligi yonlendirmesi
    # o yolda yapisal olarak olusamaz; kontrol bilincli atlanir.
    monkeypatch.setattr(fd.http_client, "get",
                        lambda *a, **kw: _Resp(200, _csv([_iyi(i) for i in range(4)])))
    df, _ = fd.download_season("E0", "2627")
    assert len(df) == 4


def test_download_season_toptan_bozulmayi_hala_reddeder(monkeypatch):
    # Kapinin GUVENLIK niyeti korunuyor: esigi asan eleme = dosya toptan bozuk
    csv = _csv([_iyi(0), _iyi(1)] + [",,,,,"] * 3)
    monkeypatch.setattr(fd.http_client, "get", lambda *a, **kw: _Resp(200, csv))
    with pytest.raises(ingest_validation.IngestValidationError, match="dogrulamadan"):
        fd.download_season("E0", "2627")


def test_store_season_tekil_bozuk_tarihi_atlar(conn, capsys):
    df = pd.DataFrame({
        "Date": [f"2026-08-{10 + i:02d}" for i in range(9)] + ["TBC"],
        "HomeTeam": [f"Ev{i}" for i in range(10)],
        "AwayTeam": [f"Dep{i}" for i in range(10)],
        "FTHG": [1] * 10, "FTAG": [0] * 10, "FTR": ["H"] * 10,
    })
    n_matches, _ = fd.store_season(conn, "E0", "2627", df)
    assert n_matches == 9
    assert "tarihi cozumlenemedi" in capsys.readouterr().out


def test_store_season_aralik_disi_orani_atlar_maci_kaydeder(conn, capsys):
    # Eski kodun `float(price) > 1.0` kosulu tam bu hucre icindi: 1.00/0
    # 'fiyat yok' yer tutucusudur. Sert dogrulama onu sezonu dusuren bir
    # istisnaya cevirmisti.
    df = pd.DataFrame({
        "Date": ["2026-08-08"], "HomeTeam": ["Ev"], "AwayTeam": ["Dep"],
        "FTHG": [1], "FTAG": [0], "FTR": ["H"],
        "B365H": [1.00], "B365D": [3.40], "B365A": [4.20],
    })
    n_matches, n_odds = fd.store_season(conn, "E0", "2627", df)
    assert (n_matches, n_odds) == (1, 2)
    assert "aralik disinda" in capsys.readouterr().out


def test_fetch_history_store_season_hatasini_disari_sizdirmaz(conn, monkeypatch):
    # EN KRITIK KILIT: store_season cagrisi fetch_history'nin try blogunun
    # DISINDAYDI; oradan cikan IngestValidationError hicbir yerde
    # yakalanmadigi icin cmd_daily'i traceback ile olduruyordu.
    def patlayan(*_a, **_kw):
        raise ingest_validation.IngestValidationError("test: toptan bozuk")

    monkeypatch.setattr(fd, "download_season",
                        lambda _lg, _s: (pd.DataFrame(), "test"))
    monkeypatch.setattr(fd, "store_season", patlayan)
    assert fd.fetch_history(conn, ["E0"], 1) == {"E0": 0}


class _Resp:
    def __init__(self, status, content=b""):
        self.status_code = status
        self.content = content

    def raise_for_status(self):
        if self.status_code != 200:
            err = requests.HTTPError(str(self.status_code))
            err.response = self
            raise err


def test_download_season_http_hatasinda_aynaya_duser(monkeypatch):
    # O-09: eskiden yalniz baglanti/timeout hatasi aynaya dusuyordu; 403/429/
    # 5xx cevabi tum ice aktarmayi kesiyordu. Ayna icerigi UTF-8 olabilir —
    # zorla latin-1 cozmek takim adlarini bozuyordu.
    csv = ("Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR\n"
           "2026-08-08,Göztepe,Ev,1,0,H\n").encode("utf-8")
    calls = []

    def fake_get(url, timeout=None, **kw):
        calls.append(url)
        if "football-data.co.uk" in url:
            return _Resp(403)
        return _Resp(200, csv)

    # I-06: resmi mock noktasi http_client.get — saglayicilar requests'i
    # dogrudan degil ortak katmandan cagirir
    monkeypatch.setattr(fd.http_client, "get", fake_get)
    df, source = fd.download_season("E0", "2627")
    # 2026-09-08'den beri ana kaynagin IKI konagi denenir (www -> apex),
    # ayna ancak ikisi de duserse devreye girer: 2 degil 3 cagri.
    assert source == "github-mirror" and len(calls) == 3
    assert df.iloc[0]["HomeTeam"] == "Göztepe"   # UTF-8 dogru cozuldu


# --- ANA KAYNAK SIRASI: www -> apex -> ayna (2026-09-08) ------------------
# Vaka: `www.` vhost'u UC GUN 503 dondu, apex AYNI IP'de 200 verdi. Eski kod
# ilk hatada dogrudan aynaya dusuyordu ve ayna ORAN KOLONLARINI TASIMAZ —
# yani sessiz veri kaybi. Ayrica gunluge basilan "404" aynanin durumuydu,
# sitenin degil; aynasiz liglerde ayni gun 503 basiliyordu ve iki farkli
# ariza gibi okunuyordu.

def _fd_csv(lig="E0"):
    return (f"Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR\n"
            f"{lig},08/08/2026,Arsenal,Chelsea,1,0,H\n").encode("utf-8")


def test_www_503te_APEX_denenir_aynaya_DUSULMEZ(monkeypatch):
    cagrilar = []

    def fake_get(url, timeout=None, **kw):
        cagrilar.append(url)
        if url.startswith("https://www."):
            return _Resp(503)
        return _Resp(200, _fd_csv())

    monkeypatch.setattr(fd.http_client, "get", fake_get)
    df, source = fd.download_season("E0", "2627")
    assert len(cagrilar) == 2
    assert cagrilar[1] == "https://football-data.co.uk/mmz4281/2627/E0.csv"
    assert "raw.githubusercontent" not in "".join(cagrilar)   # aynaya inilmedi
    assert len(df) == 1


def test_APEX_yolu_AYNI_kaynak_etiketini_yazar(monkeypatch):
    """`source` DB'ye yazilir ve xg/twin/arsiv ufku onunla suzer — apex'e
    ayri etiket vermek IKINCI bir kaynak kimligi acar, iki yuzey sessizce
    ayrisirdi."""
    def yalniz_apex(url, timeout=None, **kw):
        if url.startswith("https://www."):
            return _Resp(503)
        return _Resp(200, _fd_csv())

    monkeypatch.setattr(fd.http_client, "get", yalniz_apex)
    _, apex_kaynak = fd.download_season("E0", "2627")

    monkeypatch.setattr(fd.http_client, "get",
                        lambda url, timeout=None, **kw: _Resp(200, _fd_csv()))
    _, www_kaynak = fd.download_season("E0", "2627")

    assert apex_kaynak == www_kaynak == "football-data.co.uk"
    assert "www." not in fd.APEX_URL and fd.APEX_URL != fd.BASE_URL


def test_APEX_te_de_BASKA_LIGIN_dosyasi_reddedilir(monkeypatch):
    """E0->EC sinifi (2026-08-15) yeni konakta da baglar: `_div_dogrula`
    yalniz ayna yolunda atlanir, apex ana kaynaktir."""
    def fake_get(url, timeout=None, **kw):
        if url.startswith("https://www."):
            return _Resp(503)
        return _Resp(200, _fd_csv("EC"))

    monkeypatch.setattr(fd.http_client, "get", fake_get)
    with pytest.raises(ingest_validation.IngestValidationError):
        fd.download_season("E0", "2627")


def test_IKI_konak_da_dusunce_ayna_devreye_girer(monkeypatch):
    cagrilar = []

    def fake_get(url, timeout=None, **kw):
        cagrilar.append(url)
        if "football-data.co.uk" in url:
            return _Resp(503)
        return _Resp(200, _fd_csv())

    monkeypatch.setattr(fd.http_client, "get", fake_get)
    _, source = fd.download_season("E0", "2627")
    assert source == "github-mirror" and len(cagrilar) == 3


def test_AYNASIZ_ligde_SITENIN_kendi_durumu_yukselir(monkeypatch):
    """T1'in aynasi yok: iki konak da duserse SON hata cikar ve gunluge
    sitenin gercek kodu basilir."""
    monkeypatch.setattr(
        fd.http_client, "get",
        lambda url, timeout=None, **kw: _Resp(500 if url.startswith("https://www.")
                                              else 503))
    with pytest.raises(requests.HTTPError) as e:
        fd.download_season("T1", "2627")
    # SON denemenin hatasi cikar (ilkinin degil): gunluk en son ne
    # gorduysek onu bildirmeli
    assert fd._http_durum(e.value) == "503"


def test_SEASON_URLS_YAMA_NOKTASIDIR__arastirma_betiginin_dayanagi(monkeypatch):
    """arastirma/fd_kapanis_dolum.py bu demeti degistirerek arsivden indirir.
    download_season demeti OKUMAZSA yama sessizce delinir ve arsiv isteyen
    betik CANLI dosyayi cekerdi."""
    cagrilar = []

    def fake_get(url, timeout=None, **kw):
        cagrilar.append(url)
        return _Resp(200, _fd_csv())

    monkeypatch.setattr(fd.http_client, "get", fake_get)
    monkeypatch.setattr(fd, "SEASON_URLS", ("https://ornek/{season}/{league}.csv",))
    fd.download_season("E0", "2627")
    assert cagrilar == ["https://ornek/2627/E0.csv"]   # tek kaynak, apex YOK


def test_ayni_URL_iki_kez_verilirse_BIR_kez_denenir(monkeypatch):
    """Betik listeyi tek kaynaga indirdiginde bosa istek atilmasin."""
    cagrilar = []

    def fake_get(url, timeout=None, **kw):
        cagrilar.append(url)
        return _Resp(404)

    monkeypatch.setattr(fd.http_client, "get", fake_get)
    with pytest.raises(requests.HTTPError):
        fd._site_yanit(("https://a/x.csv", "https://a/x.csv"), timeout=5)
    assert cagrilar == ["https://a/x.csv"]


def test_ek_lig_dosyasi_da_APEX_e_duser(monkeypatch):
    """EXTRA_URL de ayni vhost'tadir; olculdu: www 503 / apex 200."""
    cagrilar = []

    def fake_get(url, timeout=None, **kw):
        cagrilar.append(url)
        if url.startswith("https://www."):
            return _Resp(503)
        return _Resp(200,
                     b"Country,League,Season,Date,Home,Away,HG,AG,Res\n"
                     b"Denmark,Superliga,2026,08/08/2026,Brondby,AGF,1,0,H\n")

    monkeypatch.setattr(fd.http_client, "get", fake_get)
    fd.download_extra("DNK")
    assert cagrilar == ["https://www.football-data.co.uk/new/DNK.csv",
                        "https://football-data.co.uk/new/DNK.csv"]


def test_kapanis_dolum_betigi_SEASON_URLS_i_yamalar__BASE_URL_i_DEGIL():
    """Circir: arsivden dolum betigi konak listesinin TAMAMINI degistirmeli.

    Yalniz `BASE_URL`i yamalayan eski bicim, apex eklendikten sonra arsiv
    istegini SESSIZCE delerdi: arsiv damgasi 404 verince sira apex'e gelir
    ve betik CANLI dosyayi indirip 'arsivden dolduruldu' diye yazardi.
    """
    kaynak = (pathlib.Path(__file__).resolve().parents[1]
              / "arastirma" / "fd_kapanis_dolum.py").read_text(encoding="utf-8")
    assert "fd.SEASON_URLS =" in kaynak
    assert "fd.BASE_URL =" not in kaynak
    assert hasattr(fd, "SEASON_URLS")


def test_http_durum_YANITSIZ_hatada_traceback_uretmez():
    """Hata yolunun kendisi patlamamali.

    `HTTPError.response` tipce `Response | None`dir; kod bunu dogrudan
    `e.response.status_code` diye okuyordu ve None gelseydi yakalanan ag
    hatasi, aciklayici mesaj yerine AttributeError traceback'ine donusup
    cmd_daily'i oldururdu.

    BU TEST ORTAMDAN BAGIMSIZDIR — bulguyu CI'daki mypy yakaladi ama
    yerelde yakalayamazdi (kilit requests==2.34.2 py.typed tasir, yerel
    ortamda 2.32.3 vardi ve `requests` Any goruluyordu). Tip denetimine
    ek olarak davranisi da kilitliyoruz.
    """
    assert fd._http_durum(requests.HTTPError("baglanti koptu")) == "yanitsiz"

    yanit = requests.Response()
    yanit.status_code = 503
    assert fd._http_durum(requests.HTTPError(response=yanit)) == "503"


def test_ek_lig_indirme_hatasi_MESAJ_basar_patlamaz(capsys, monkeypatch):
    """Uctan uca: yanitsiz HTTPError'da lig ATLANIR ve sebep yazilir."""
    def patla(_kod):
        raise requests.HTTPError("yanitsiz")

    saved = fd.fetch_extra_history(None, ["DK1"], 3, indir=patla)
    assert saved == {"DK1": 0}
    cikti = capsys.readouterr().out
    assert "indirilemedi" in cikti and "yanitsiz" in cikti


# --- ALT/UST KAPANIS ORANLARI (2026-08-24, Hakan karari) ------------------
# Boru hatti OLMUSTU ve kimse fark etmemisti: kanonik totals kaniti xgabora'dan
# gelir (depo OLU, son veri commit'i 2025-06-27) ve ODDS_COLUMNS yalniz 1X2
# okur. Olculdu: 2026-27'de totals kapanis orani SP1 0 / I1 0 / B1 0 — yani
# MODEL-05'in dayanacagi YENI kanit uc ligde de birikmiyordu. Veri ise her gun
# indirdigimiz dosyanin ICINDEYDI.


def _tam_satir(tarih: str) -> dict:
    """1X2 (C eksiz) + totals (C'li) kolonlarini birlikte tasiyan satir."""
    return {
        "Date": tarih, "HomeTeam": "Ev", "AwayTeam": "Dep",
        "FTHG": 2, "FTAG": 1, "FTR": "H",
        "B365H": 1.90, "B365D": 3.40, "B365A": 4.20,
        "PSH": 1.95, "PSD": 3.50, "PSA": 4.30,
        "AvgH": 1.92, "AvgD": 3.45, "AvgA": 4.25,
        "B365C>2.5": 1.80, "B365C<2.5": 2.05,
        "MaxC>2.5": 1.88, "MaxC<2.5": 2.15,
        "AvgC>2.5": 1.83, "AvgC<2.5": 2.08,
        # 1X2 KAPANIS (2026-09-06): C'li set + Pinnacle kapanisi
        "B365CH": 1.85, "B365CD": 3.50, "B365CA": 4.40,
        "MaxCH": 1.96, "MaxCD": 3.62, "MaxCA": 4.60,
        "AvgCH": 1.88, "AvgCD": 3.52, "AvgCA": 4.35,
        "PSCH": 1.90, "PSCD": 3.55, "PSCA": 4.45,
        # C'SIZ (pre-closing) AILE (Adim 0, 2026-09-07): gercek dosyada
        # C'li ailenin YANINDA durur — 2026-27 dosyasinda yedisi de olculdu
        "MaxH": 1.98, "MaxD": 3.60, "MaxA": 4.55,
        "Max>2.5": 1.86, "Max<2.5": 2.12,
        "Avg>2.5": 1.81, "Avg<2.5": 2.06,
        "B365>2.5": 1.78, "B365<2.5": 2.02,
    }


def test_store_season_TOTALS_KAPANIS_oranlarini_yazar(conn):
    fd.store_season(conn, "I1", "2627", pd.DataFrame([_tam_satir("2026-08-22")]))
    rows = conn.execute(
        """SELECT bookmaker, outcome, price FROM odds
           WHERE market = 'totals' AND bookmaker LIKE '%c'
           ORDER BY bookmaker, outcome""").fetchall()
    assert rows == [("avgc", "over2.5", 1.83), ("avgc", "under2.5", 2.08),
                    ("b365c", "over2.5", 1.80), ("b365c", "under2.5", 2.05),
                    ("maxc", "over2.5", 1.88), ("maxc", "under2.5", 2.15)], rows
    # C'SIZ aile AYRI anahtarlarda ve ayni satirdan gelir (Adim 0, 09-07):
    # ikisi yan yana durur, birbirini EZMEZ
    erken = conn.execute(
        """SELECT bookmaker, outcome, price FROM odds
           WHERE market = 'totals' AND bookmaker NOT LIKE '%c'
           ORDER BY bookmaker, outcome""").fetchall()
    assert erken == [("avgfd", "over2.5", 1.81), ("avgfd", "under2.5", 2.06),
                     ("b365fd", "over2.5", 1.78), ("b365fd", "under2.5", 2.02),
                     ("maxfd", "over2.5", 1.86), ("maxfd", "under2.5", 2.12)], erken
    # bolum anahtari degismedi: tarihsel defter 'closing' bolumunde durur
    assert {r[0] for r in conn.execute(
        "SELECT DISTINCT fetched_at FROM odds")} == {"closing"}


def test_erken_ve_kapanis_anahtarlari_AYIRT_EDILEBILIR(conn):
    """PROVENANS VERIDE GORUNUR — yalniz prozada degil.

    C EKSIZ kolonlardan gelen satirlar (1X2 erken: pre-closing) soneksiz,
    C'li kolonlardan gelenler (totals kapanisi VE 2026-09-06'dan beri 1X2
    kapanisi) `c` SONEKLI buro anahtari tasir. Ayni market icinde erken ve
    kapanis yan yana durur ve yalniz anahtardan ayirt edilir; markete
    bakmadan 'sonek = C'li kolon' kurali her satirda gecerlidir. Bu kilit
    olmadan bir sonraki tuketici ikisini sessizce ayni sey sanabilir.
    """
    fd.store_season(conn, "I1", "2627", pd.DataFrame([_tam_satir("2026-08-22")]))
    bir = {r[0] for r in conn.execute(
        "SELECT DISTINCT bookmaker FROM odds WHERE market='1x2'")}
    tot = {r[0] for r in conn.execute(
        "SELECT DISTINCT bookmaker FROM odds WHERE market='totals'")}
    erken = {b for b in bir if not b.endswith("c")}
    kapanis = {b for b in bir if b.endswith("c")}
    # 2026-09-07 (Adim 0): erken kume ODDS_COLUMNS'a ESIT DEGIL — C'siz `*fd`
    # ailesi eklendi. Kilit KALDIRILMADI, GENISLETILDI: tasidigi sozlesme
    # ("provenans anahtardan okunur; `c` soneki = kapanis") aynen duruyor,
    # yeni aile ACIKCA sayiliyor. Totals'ta da artik erken anahtar bulunur.
    assert erken == ({b for b, _ in fd.ODDS_COLUMNS.values()}
                     | {b for b, _ in fd.PRECLOSING_1X2_COLUMNS.values()})
    assert kapanis == ({b for b, _ in fd.CLOSING_1X2_COLUMNS.values()}
                       | {b for b, _ in fd.CLOSING_1X2_PINNACLE_COLUMNS.values()})
    assert not (erken & kapanis)
    tot_erken = {b for b in tot if not b.endswith("c")}
    tot_kapanis = {b for b in tot if b.endswith("c")}
    assert tot_kapanis == {b for b, _ in fd.TOTALS_CLOSING_COLUMNS.values()}
    assert tot_erken == {b for b, _ in fd.PRECLOSING_TOTALS_COLUMNS.values()}
    # `c` soneki kurali HER iki markette de gecerli: C'li harita -> sonekli,
    # C'siz harita -> soneksiz. Sonek marketten BAGIMSIZ okunur.
    assert not any(b.endswith("c") for b in tot_erken), tot_erken
    # Erken anahtari HICBIR C'li haritada yok; C'li haritalarin hepsi sonekli
    for harita in (fd.TOTALS_CLOSING_COLUMNS, fd.CLOSING_1X2_COLUMNS,
                   fd.CLOSING_1X2_PINNACLE_COLUMNS):
        assert all(b.endswith("c") for b, _ in harita.values()), harita


def test_store_season_1X2_KAPANIS_oranlarini_yazar(conn):
    fd.store_season(conn, "I1", "2627", pd.DataFrame([_tam_satir("2026-08-22")]))
    rows = conn.execute(
        """SELECT bookmaker, outcome, price FROM odds
           WHERE market = '1x2' AND bookmaker LIKE '%c'
           ORDER BY bookmaker, outcome""").fetchall()
    assert rows == [("avgc", "A", 4.35), ("avgc", "D", 3.52), ("avgc", "H", 1.88),
                    ("b365c", "A", 4.40), ("b365c", "D", 3.50), ("b365c", "H", 1.85),
                    ("maxc", "A", 4.60), ("maxc", "D", 3.62), ("maxc", "H", 1.96),
                    ("pinnaclec", "A", 4.45), ("pinnaclec", "D", 3.55),
                    ("pinnaclec", "H", 1.90)], rows
    # erken satirlar dokunulmadi (ayni macta yan yana)
    assert conn.execute(
        "SELECT price FROM odds WHERE market='1x2' AND bookmaker='avg' AND outcome='H'"
    ).fetchone()[0] == 1.92


def test_1x2_kapanis_kolonlari_C_lidir():
    for kol in (*fd.CLOSING_1X2_COLUMNS, *fd.CLOSING_1X2_PINNACLE_COLUMNS):
        assert kol.endswith(("CH", "CD", "CA")), f"{kol} C'li degil (pre-closing)"
    assert len(fd.CLOSING_1X2_COLUMNS) == 9 and len(fd.CLOSING_1X2_PINNACLE_COLUMNS) == 3


def test_pinnacle_kapanisi_TUMDEN_eksikse_uyari_yok_KISMEN_eksikse_var(conn, capsys):
    """2026-27 dosyalarinda PSCH yok (PSH gibi): ayri grup olmasinin sebebi —
    tumden eksik grup sessiz, kismen eksik grup uyarir (sessiz kaynak
    degisimi kapisi, 2026-08-24)."""
    satir = _tam_satir("2026-08-22")
    for k in ("PSCH", "PSCD", "PSCA"):
        satir.pop(k)
    fd.store_season(conn, "I1", "2627", pd.DataFrame([satir]))
    assert "PSCH" not in capsys.readouterr().out
    satir = _tam_satir("2026-08-23")
    satir.pop("PSCD")
    fd.store_season(conn, "I1", "2627", pd.DataFrame([satir]))
    out = capsys.readouterr().out
    assert "PSCD" in out and "kolon dosyada YOK" in out


def test_totals_kolonlari_GERCEK_KAPANIS_C_lidir():
    """Kaynak kilidi: C EKSIZ totals kolonu bu haritaya giremez.

    C eksiz (`Avg>2.5`) pre-closing'tir ve 1X2'nin bilinen etiket hatasini
    yeni bir eksende TEKRARLARDI. Aciklik icin dosyada ikisi de vardir.
    """
    for kol in fd.TOTALS_CLOSING_COLUMNS:
        assert "C>" in kol or "C<" in kol, f"{kol} C'li degil (pre-closing)"
    assert len(fd.TOTALS_CLOSING_COLUMNS) == 6


def test_totals_kolonu_YOKSA_1X2_yazimi_bozulmaz(conn):
    """Ayna yolu ve eski sezon dosyalari: totals kolonu hic olmayabilir."""
    df = pd.DataFrame([{
        "Date": "2026-08-22", "HomeTeam": "Ev", "AwayTeam": "Dep",
        "FTHG": 2, "FTAG": 1, "FTR": "H",
        "B365H": 1.90, "B365D": 3.40, "B365A": 4.20,
    }])
    n_mac, n_oran = fd.store_season(conn, "I1", "2627", df)
    assert n_mac == 1 and n_oran == 3
    assert conn.execute(
        "SELECT COUNT(*) FROM odds WHERE market='totals'").fetchone()[0] == 0


# --- SESSIZ KAYNAK DEGISIMI (2026-08-24) ----------------------------------
# `row.get(col)` bir kolonun DOSYADA HIC OLMAMASI ile "bu macta fiyat yok"
# halini AYIRT EDEMEZ. Olculdu: football-data 2026-27 dosyalarindan Pinnacle
# kolonlarini KALDIRDI (2526'da PSH VAR, 2627'de YOK; yerine notes.txt'te
# belgelenmeyen PPH gelmis) — Pinnacle tarihsel serisi SESSIZCE dusuyordu.


def test_kismen_eksik_oran_kolonu_UYARI_basar(conn, capsys):
    """GERCEK 2627 senaryosu: Pinnacle kolonlari yok, otekiler duruyor."""
    satir = _tam_satir("2026-08-22")
    for kol in ("PSH", "PSD", "PSA"):
        satir.pop(kol)
    fd.store_season(conn, "SP1", "2627", pd.DataFrame([satir]))
    out = capsys.readouterr().out
    assert "PSH" in out and "SESSIZCE" in out, out
    # yazim DURMAZ: kalan burolar yine kaydedilir (tespit-odakli, fail-open).
    # Yalniz ERKEN (C'siz) anahtarlar sayilir: 2026-09-06'dan beri ayni
    # satir 1X2 kapanisini da (`c` sonekli) yazar, o grup bu senaryoda tam.
    # 9 = bet365 3 + avg 3 + maxfd 3 (Adim 0, 2026-09-07); pinnacle DUSTU.
    assert conn.execute(
        "SELECT COUNT(*) FROM odds WHERE market='1x2' AND bookmaker NOT LIKE '%c'"
    ).fetchone()[0] == 9
    # Eksik olan YALNIZ pinnacle: dusen grup adiyla dogrulanir (sayi tek
    # basina "hangi buro dustu" sorusunu yanitlamaz)
    assert {r[0] for r in conn.execute(
        "SELECT DISTINCT bookmaker FROM odds WHERE market='1x2'"
        " AND bookmaker NOT LIKE '%c'")} == {"bet365", "avg", "maxfd"}


def test_TUMDEN_eksik_oran_kolonu_SESSIZ_kalir(conn, capsys):
    """Ayna yolu: oran kolonu HIC yoktur — her cekimde uyarmak gurultudur."""
    df = pd.DataFrame([{
        "Date": "2026-08-22", "HomeTeam": "Ev", "AwayTeam": "Dep",
        "FTHG": 2, "FTAG": 1, "FTR": "H",
    }])
    fd.store_season(conn, "SP1", "2627", df)
    out = capsys.readouterr().out
    assert "SESSIZCE" not in out, out


# --- FD ARSIV UFKU: olcu kaynak etiketi degil VERI parmak izi (2026-08-29) --
# upsert_match `source`'u guncellemez (etiket ILK yazana yapisir). 25 Agu'da
# B1 api-football ile zorlandi; FD ayni maclari ayni gece yayinladi ve
# COALESCE kart/korneri o satirlara yazdi ama etiket AF kaldi. Source-suzgecli
# eski ufuk alti maci goremedi: monitor 318 saatlik HAYALET gecikme basti
# (gercek ~157) ve corner_targets kapisi yanlis girdiyle konustu.


def test_arsiv_ufku_AF_uzerine_yazilan_FD_verisini_gorur(conn):
    """B1 artefaktinin birebir uretimi (2026-08-29).

    MUTASYON: sorguyu `source='football-data.co.uk'` suzgecine geri
    cevir -> bu test kirilir (ufuk None kalirdi).
    """
    # 1) AF zorlamasi ONCE yazar — kart gecmez (fetch_season kart tasimaz)
    db.upsert_match(conn, league="B1", season="2627",
                    match_date="2026-08-23", home_team="Ev", away_team="Dep",
                    source="api-football", fthg=1, ftag=0, ftr="H",
                    hthg=1, htag=0, htr="H", status="finished")
    assert fd.arsiv_ufku(conn, "B1", "2627") is None
    # 2) FD ayni anahtara SONRA yazar: COALESCE kartlari doldurur,
    #    source DEGISMEZ — artefaktin kosulu budur
    db.upsert_match(conn, league="B1", season="2627",
                    match_date="2026-08-23", home_team="Ev", away_team="Dep",
                    source="football-data.co.uk", fthg=1, ftag=0, ftr="H",
                    hc=5, ac=3, hy=2, ay=1, hr=0, ar=0, status="finished")
    src, = conn.execute(
        "SELECT source FROM matches WHERE league='B1'").fetchone()
    assert src == "api-football"      # etiket yapisti (upsert guncellemez)
    assert fd.arsiv_ufku(conn, "B1", "2627") == "2026-08-23"


def test_arsiv_ufku_SIFIR_kart_da_sayilir(conn):
    """0 gecerli bir kart olcumudur ama Python'da falsy — SQL IS NOT NULL
    bu tuzagi tasimaz. MUTASYON: `hy IS NOT NULL` -> `hy` (SQLite
    truthiness) bu testi kirar."""
    db.upsert_match(conn, league="E0", season="2627",
                    match_date="2026-08-20", home_team="Ev", away_team="Dep",
                    source="football-data.co.uk", fthg=0, ftag=0, ftr="D",
                    hy=0, ay=0, hr=0, ar=0, status="finished")
    assert fd.arsiv_ufku(conn, "E0", "2627") == "2026-08-20"


def test_arsiv_ufku_kart_verisiz_satir_ufku_ILERLETMEZ(conn):
    """Fail-closed yon: FD ETIKETLI ama kart verisiz satir SAYILMAZ.

    Olcu artik veri parmak izidir; etiketli-ama-verisiz satir (hipotetik
    bicim degisikligi: FD kart kolonlarini dusurur) ufku ilerletseydi
    corner_targets kapisi hc+ac gelmeyecek maca acilabilirdi. Gecikmeyi
    BUYUK gostermek kucuk gostermekten iyidir (arsiv_gecikmesi'nin
    belgeli yonu). Bu davranis BILINCLIDIR — kaldirmak bilinçli bir
    karar olmak zorunda.
    """
    db.upsert_match(conn, league="E0", season="2627",
                    match_date="2026-08-10", home_team="Ev", away_team="Dep",
                    source="football-data.co.uk", fthg=1, ftag=0, ftr="H",
                    hy=1, ay=0, hr=0, ar=0, status="finished")
    db.upsert_match(conn, league="E0", season="2627",
                    match_date="2026-08-21", home_team="Ev2",
                    away_team="Dep2", source="football-data.co.uk",
                    fthg=1, ftag=0, ftr="H", status="finished")  # kart bos
    assert fd.arsiv_ufku(conn, "E0", "2627") == "2026-08-10"


def test_AF_yollari_kart_yazmaz__hy_parmak_izinin_varsayimi():
    """arsiv_ufku'nun hy parmak izi "karti YALNIZ FD yazar" varsayimina
    yaslanir. AF kart ekseni ACIK KARARDIR (api-football /statistics
    yanitinda Yellow/Red Cards VAR ama alinmiyor); o eksen acildigi gun
    bu test kirilir ve arsiv_ufku olcusunun yeniden ele alinmasini
    hatirlatir — sessizce comertlesmis bir parmak izi, gostergeyi tam da
    olctugu arizada yaniltirdi.

    TRIPWIRE'DIR, ISPAT DEGIL: bosluksuz kwarg (`hy=1`) ve depo stilini
    yakalar; `hy = 1` yazimi kacar (E251 ruff kapsaminda degil). Sol
    sinir sozcuk-disi: `yil, ay = ...` demeti (xg.py'de var) ve
    `delay=` gibi adlar eslesmez.
    """
    import inspect
    import re

    from odds_sim import api_football, xg

    for mod in (api_football, xg):
        kaynak = inspect.getsource(mod)
        vurus = re.search(r"(?<!\w)(hy|ay|hr|ar)=(?!=)", kaynak)
        assert vurus is None, (
            f"{mod.__name__} kart kolonu yaziyor gorunuyor ({vurus.group(0)!r})"
            " — arsiv_ufku'nun hy parmak izi varsayimi dustu; olcuyu"
            " yeniden ele alin (football_data_uk.arsiv_ufku docstring'i)")

# --- FD FEEDER xG'SI (Adim A, 2026-08-29) ----------------------------------
# raporlar/fd_hxg_kesif_2026-08-29.md TEK KAYNAK. FD 2627 dosyalarina
# HxG/AxG geldi; kapsam BILEREK dar (yalniz FD feeder'lari — ana ligleri
# Understat kapsar ve FD xG'si baska modeldir; T1/B1 = Adim B, ayri karar).


def _feeder_df(rows):
    """(Date, Home, Away, HxG, AxG) -> FD bicimli DataFrame."""
    return pd.DataFrame([
        {"Date": d, "HomeTeam": h, "AwayTeam": a,
         "FTHG": 1, "FTAG": 0, "FTR": "H", "HxG": xh, "AxG": xa}
        for d, h, a, xh, xa in rows])


def test_feeder_xg_fetch_history_icinde_akar(conn, monkeypatch):
    """Mutlu yol: E0B satirlari xG'siyle yazilir, kaynak 'football-data'.

    Iki tuzak birlikte kilitli: (a) sifir xG GECERLIDIR ve yazilir
    (0.0 falsy — pd.isna suzer, truthiness degil); (b) karisik tarih
    bicimi (ISO + gg/aa) store_season'la AYNI seriden cozulur.
    MUTASYON: kaynak etiketini 'understat' yap -> kirilir (source_scales
    kaynak basina olcek turetir, etiket model girdisidir).
    """
    df = _feeder_df([
        ("2026-08-10", "Leeds", "Hull", 1.42, 0.0),
        ("11/08/2026", "Coventry", "Preston", 2.3, 1.1),
    ])
    monkeypatch.setattr(fd, "download_season",
                        lambda _lg, _s: (df, "football-data.co.uk"))
    fd.fetch_history(conn, ["E0B"], 1)
    r = conn.execute("""SELECT match_date, xg_h, xg_a, xg_source
                        FROM matches ORDER BY match_date""").fetchall()
    assert r == [("2026-08-10", 1.42, 0.0, "football-data"),
                 ("2026-08-11", 2.3, 1.1, "football-data")]


def test_feeder_xg_dolu_hucreyi_EZMEZ(conn, monkeypatch):
    """fill-NULL-only sozlesmesi: mevcut xG (Understat/AF) ASLA ezilmez.

    apply_rows'un overwrite=False varsayilanina yaslanir; MUTASYON:
    cagriya overwrite=True eklenince kirilir.
    """
    df = _feeder_df([("2026-08-10", "Ev", "Dep", 3.0, 2.0)])
    monkeypatch.setattr(fd, "download_season", lambda _lg, _s: (df, "x"))
    fd.fetch_history(conn, ["SP1B"], 1)          # ilk gecis doldurur
    conn.execute("UPDATE matches SET xg_h=9.9, xg_a=9.8, xg_source='sahte'")
    conn.commit()
    fd.fetch_history(conn, ["SP1B"], 1)          # ikinci gecis EZMEMELI
    assert conn.execute(
        "SELECT xg_h, xg_source FROM matches").fetchone() == (9.9, "sahte")


def test_feeder_xg_ANA_LIGE_yazilmaz(conn, monkeypatch):
    """Adim A kapsami: Understat ligine FD xG'si KARISTIRILMAZ.

    E0'i Understat %100 kapsar ve FD xG'si baska modeldir (olculdu:
    r 0.91-0.97, ort |fark| ~0.2) — dosya HxG tasisa da yazilmaz.
    MUTASYON: izin listesi kosulunu kaldir (ya da E0 ekle) -> kirilir.
    """
    df = _feeder_df([("2026-08-10", "Ev", "Dep", 1.5, 0.5)])
    monkeypatch.setattr(fd, "download_season", lambda _lg, _s: (df, "x"))
    fd.fetch_history(conn, ["E0"], 1)
    assert conn.execute("SELECT xg_h FROM matches").fetchone() == (None,)


def test_fd_xg_lig_kumesi_KILITLI():
    """Izin listesi konfigurasyondur ve degismesi BILINCLI olmali.

    Adim A (2026-08-29 sabahi): dort FD feeder'i. Adim B (ayni gun
    aksami, Hakan karari): T1/B1 PRO YEDEGI olarak eklendi — FD orada
    api-football ile birebir olcek (r 0.994/0.998), AF akarken fill-only
    yarisini AF kazanir, Pro sonerse akis haftalik gecikmeyle surer.
    ANA DORTLU (E0/SP1/I1/F1) ancak Hakan karariyla girer (Understat
    karisimina bilincli kapali); B1B/T1B FD'de yoktur, girmesi sessiz
    no-op olurdu (SPLIT_IDENTITIES kilidi sinifi).
    """
    assert fd.FD_XG_LEAGUES == {"E0B", "SP1B", "I1B", "F1B", "T1", "B1"}


def test_feeder_xg_kolonsuz_dosyada_sessiz_gecer(conn, monkeypatch, capsys):
    """2526 ve oncesi + ayna dosyalari HxG tasimaz — beklenen durumdur:
    xG yazilmaz, feeder-xG satiri basilmaz (uyari gurultusu yasak)."""
    df = pd.DataFrame([{"Date": "2026-08-10", "HomeTeam": "Ev",
                        "AwayTeam": "Dep", "FTHG": 1, "FTAG": 0, "FTR": "H"}])
    monkeypatch.setattr(fd, "download_season", lambda _lg, _s: (df, "x"))
    fd.fetch_history(conn, ["E0B"], 1)
    assert conn.execute("SELECT xg_h FROM matches").fetchone() == (None,)
    assert "FD xG" not in capsys.readouterr().out


def test_feeder_xg_H3_kapisindan_gecer(conn, monkeypatch, capsys):
    """Yol xg._write_xg boğazından geçer: MAX_XG ustu deger ELENIR ve
    eleme GORUNUR (bozuk kaynak 'islendi' diye raporlanamaz)."""
    df = _feeder_df([("2026-08-10", "Ev", "Dep", 25.0, 1.0)])
    monkeypatch.setattr(fd, "download_season", lambda _lg, _s: (df, "x"))
    fd.fetch_history(conn, ["F1B"], 1)
    assert conn.execute("SELECT xg_h FROM matches").fetchone() == (None,)
    assert "ELENDI" in capsys.readouterr().out

# --- Adim B: T1/B1 PRO YEDEGI (2026-08-29 aksami, Hakan karari) ------------
# FD'nin T1/B1 xG'si api-football ile birebir olcek (olculdu: r 0.994/0.998,
# ort |fark| 0.044/0.020 — ayni saglayici ailesi). Yedek AYRI MOD DEGIL,
# fill-only yarisidir: AF gunluk doldurur ve fiilen kazanir; Pro sonerse
# ayni kanca kod degisikligi olmadan haftalik gecikmeyle akisi surdurur.


def test_fd_xg_T1_pro_yedegi_yazar(conn, monkeypatch):
    """T1 izin listesinde: AF'nin DOLDURMADIGI mac FD'den xG alir.

    Pro sondugunde (ya da AF'nin `xg_af_yok` damgaladigi macta) akisi
    ayakta tutan yol budur. MUTASYON: T1'i FD_XG_LEAGUES'ten cikar ->
    kirilir.
    """
    df = _feeder_df([("2026-08-10", "Ev", "Dep", 1.31, 0.62)])
    monkeypatch.setattr(fd, "download_season", lambda _lg, _s: (df, "x"))
    fd.fetch_history(conn, ["T1"], 1)
    assert conn.execute(
        "SELECT xg_h, xg_a, xg_source FROM matches").fetchone() == \
        (1.31, 0.62, "football-data")


def test_fd_xg_AF_doluysa_DOKUNMAZ(conn, monkeypatch):
    """Yedek semantiginin kalbi: AF akarken HICBIR SEY degismez.

    api-football'un doldurdugu mac FD partisinde 'skipped' sayilir —
    deger de kaynak etiketi de aynen kalir (fill-only; kaynak etiketi
    source_scales'in girdisidir, sessizce degismesi olcek carpanini
    kaydirirdi). MUTASYON: apply_rows cagrisina overwrite=True ->
    kirilir.
    """
    df = _feeder_df([("2026-08-10", "Ev", "Dep", 9.0, 9.0)])
    monkeypatch.setattr(fd, "download_season", lambda _lg, _s: (df, "x"))
    fd.fetch_history(conn, ["B1"], 1)                # satiri yazar, FD doldurur
    conn.execute("""UPDATE matches SET xg_h=1.86, xg_a=1.12,
                    xg_source='api-football'""")     # AF'nin dolu hali
    conn.commit()
    fd.fetch_history(conn, ["B1"], 1)                # FD partisi tekrar gelir
    assert conn.execute(
        "SELECT xg_h, xg_a, xg_source FROM matches").fetchone() == \
        (1.86, 1.12, "api-football")
