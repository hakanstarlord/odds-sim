"""I-05 dokuman tutarlilik kilidi (2026-07-31).

YASAYAN dokumanlarin (README/CLAUDE.md/DESIGN.md) kolay bayatlayan
iddialari kod sabitlerine baglanir — son haftada uc bayat-kayit duzeltme
commit'i gerekmisti (test sayisi, sunucu konumu, migration notu) ve
bayatligi ancak insan fark ediyordu. raporlar/ BILEREK kapsam disi:
raporlar anin kanitidir, geriye donuk "duzeltilmez".
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from odds_sim import bankroll, model, settle, value

KOK = Path(__file__).resolve().parent.parent


def _oku(ad: str) -> str:
    yol = KOK / ad
    if not yol.is_file():
        pytest.skip(f"{ad} acik kopyada yok (ozel calisma defteri)")
    return yol.read_text(encoding="utf-8")


def test_claude_kapi_sabitleri_kodla_ayni():
    c = _oku("CLAUDE.md")
    assert f"MAX_PRICE_1X2={value.MAX_PRICE_1X2:g}" in c
    assert f"MAX_PRICE_TOTALS={value.MAX_PRICE_TOTALS:g}" in c
    assert f"MAX_EV={value.MAX_EV:g}" in c
    assert f"MAX_ODDS_AGE_H={value.MAX_ODDS_AGE_H:g}" in c


def test_claude_lig_kapilari_kodla_ayni():
    c = _oku("CLAUDE.md")
    assert "/".join(sorted(value.TOTALS_VALUE_LEAGUES)) in c  # "B1/I1/SP1"
    for lg in value.CORNER_VALUE_LEAGUES:
        assert lg in c


def test_claude_model_etiketi_kodla_ayni():
    c = _oku("CLAUDE.md")
    # canli etiket kalibi ve harman agirligi dokumanla ayni olmali
    assert f"xgb-a{model.LIVE_XG_ALPHA:g}" in c
    assert model.label_for(0.002) == \
        f"dixon-coles-xi0.002+xgb-a{model.LIVE_XG_ALPHA:g}"


def test_claude_operasyon_sabitleri():
    c = _oku("CLAUDE.md")
    assert f"{settle.VOID_AFTER_HOURS} saat" in c
    assert f"minimumu {bankroll.MIN_STAKE_TL:.0f} TL" in c
    assert "4.000 TL" in c and bankroll.min_viable_bankroll() == 4000.0


def test_cron_ve_panel_adresleri_tutarli():
    # cron gercegi koddan gorunmez (sunucuda) — iki dokuman birbiriyle ve
    # bilinen kurulumla tutarli olsun: saatler + panel adresi
    c, r = _oku("CLAUDE.md"), _oku("README.md")
    for metin in ("09:00", "12-23", "127.0.0.1:8502",
                  "https://<ODDS_PANEL_HOST>"):
        assert metin in c, metin
        assert metin in r, metin


def test_design_paleti_css_ile_ayni():
    d = _oku("DESIGN.md").lower()
    # v1 assets/panel.css 2026-09-02'de silindi; palet artik v2 CSS'inde
    css = _oku("webui/src/styles.css").lower()
    for renk in ("#0b0e11", "#00f0ff", "#00e676", "#ffb000", "#ff3d00"):
        assert renk in d, renk
        assert renk in css, renk


def test_claude_test_sayisi_guncel():
    """CLAUDE.md'deki test sayisi GERCEK toplanan sayiyla esit olmali —
    d948270 tam bu satirin bayatligini duzeltiyordu (245->247); artik
    bayatlarsa CI kirmizi olur ve mesaj nasil guncellenecegini soyler."""
    c = _oku("CLAUDE.md")
    m = re.search(r"\((\d+) test; ağ gerektirmez", c)
    assert m, "CLAUDE.md'de '(N test; ağ gerektirmez' kalibi bulunamadi"
    iddia = int(m.group(1))
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "--collect-only", "-q",
         "-p", "no:cacheprovider"],
        capture_output=True, text=True, cwd=KOK).stdout
    m2 = re.search(r"(\d+) tests collected", out)
    assert m2, f"pytest toplama ciktisi cozulmedi: {out[-200:]}"
    gercek = int(m2.group(1))
    assert iddia == gercek, (
        f"CLAUDE.md {iddia} test diyor, paket {gercek} topluyor — "
        "CLAUDE.md Komutlar bolumundeki sayiyi guncelleyin")



def test_twin_gerekceleri_SPA_sozlugunde_KARSILIKSIZ_kalmaz():
    """twin.pydeki HER gerekce sabitinin Sonuclar.tsxte bir metni olmali.

    Zincirde beyaz liste YOKTUR: panel_api gerekceyi HAM gecirir
    (panel_api.py:1565) ve Sonuclar.tsx bilinmeyen kodu
    `IKIZ_METIN[kod] ?? { kisa: kod, tam: kod }` ile duser — yani eksik
    anahtar CRASH ETMEZ, kullaniciya HAM SLUG basar ("arsiv-geride").
    Sessiz bozulma bu deponun tekrar eden sinifidir; bu tur tam da yeni
    bir gerekce sabiti ekledigi icin kilit simdi kuruldu.

    YON TEK TARAFLIDIR: twin.py -> SPA. Panelin KENDI urettigi kodlar
    (orn. "yalniz-arsiv", panel.py) sozlukte bulunur ama twin.pyde
    tanimli degildir — onlari aramak yanlis alarm olurdu.
    """
    from odds_sim import twin

    tsx = _oku("webui/src/sayfalar/Sonuclar.tsx")
    bas = tsx.index("const IKIZ_METIN")
    govde = tsx[bas:tsx.index("};", bas)]

    kodlar = sorted({v for ad, v in vars(twin).items()
                     if ad.isupper() and isinstance(v, str)})
    assert len(kodlar) >= 8, f"twin gerekce sabitleri okunamadi: {kodlar}"
    eksik = [k for k in kodlar
             if (chr(34) + k + chr(34)) not in govde
             and ("  " + k + ":") not in govde]
    assert not eksik, (
        f"twin.py gerekce sabiti SPA sozlugunde YOK: {eksik} — kullaniciya "
        "ham slug basilir (Sonuclar.tsx ikizBilgi fallbacki). IKIZ_METINe "
        "girdi ekleyin; bekleyis sinifi ise tur muted olmali")

def test_niyet_dosyasi_KILIT_tarafindan_KARSILANIR():
    """requirements.txt (NIYET) ile requirements.lock (HASH KILIDI) celismez.

    2026-08-28de olculdu: dependabot YALNIZ requirements.txte dokunur,
    kilidi HIC gormez (.github/dependabot.yml pip/"/" -> bes commitin besi
    de yalniz niyet dosyasini degistirdi). pandas PRi taban >=3.0.5
    isterken kilit 3.0.3 tasiyordu ve iki dosya CELISIYORDU; bunu
    yakalayan test YOKTU.

    URETIM ETKISI SIFIRDIR — CI (tests.yml) ve deploy_uzak.sh kurulumu
    --require-hashes ile KILITTEN yapar, niyet dosyasi hicbir kurulum
    yolunda degildir. Tehlike sessiz celiskinin YASAMASI: bir gun "kilit
    niyeti karsiliyor" varsayimiyla karar verilir.

    SIRA KURALININ SOMUT HALI: ONCE kilidi tasi
    (scripts/generate_hash_lock.py, Linux/py3.12 hedefli), SONRA tabani
    yukselt. Ters sira bu testi KIRAR — kirmasi da AMACTIR.
    """
    kilit, sorun = _niyet_kilit_sorunlari("requirements.txt", "requirements.lock")
    assert len(kilit) > 30, f"kilit okunamadi: {len(kilit)} pin"  # 38 pin (2026-09-02)
    assert not sorun, (
        "requirements.txt ile requirements.lock CELISIYOR: " + str(sorun) +
        " — once `python scripts/generate_hash_lock.py <girdi> "
        "requirements.lock` ile kilidi tasiyin, SONRA tabani yukseltin")


def test_ci_niyet_dosyasi_KILIT_tarafindan_KARSILANIR():
    """AYNI cırcır CI araclari icin: requirements-ci.in (NIYET) ile
    requirements-ci.lock (HASH KILIDI).

    2026-08-28'de olculdu: dependabot'un ruff PR'i (#10) YALNIZ `.in`'i
    degistiriyordu, CI `.lock`'tan kurar — yani PR yesil gorunurken yeni
    surum HIC sinanmamisti ("SAHTE yesil"). Runtime kilidinin cırcırı
    (yukaridaki test) bu dosya ciftini gormuyordu; 2026-09-03'te eklendi.
    """
    kilit, sorun = _niyet_kilit_sorunlari("requirements-ci.in", "requirements-ci.lock")
    assert len(kilit) > 5, f"CI kilidi okunamadi: {len(kilit)} pin"
    assert not sorun, (
        "requirements-ci.in ile requirements-ci.lock CELISIYOR: " + str(sorun) +
        " — once `python scripts/generate_hash_lock.py requirements-ci.in "
        "requirements-ci.lock`, SONRA .in'i yukseltin")


def _niyet_kilit_sorunlari(niyet_yolu: str, kilit_yolu: str):
    """(kilit_pinleri, sorun_listesi): niyet dosyasindaki her satirin
    kilitte KARSILANIP karsilanmadigi (paket yok / surum kisiti tutmuyor)."""
    from packaging.requirements import Requirement
    from packaging.version import Version

    def _ad(x):
        return x.lower().replace("_", "-")

    kilit = {}
    for satir in _oku(kilit_yolu).splitlines():
        t = satir.strip()
        if not t or t.startswith("#") or t.startswith("--") or "==" not in t:
            continue
        ad, kalan = t.split("==", 1)
        kilit[_ad(ad)] = kalan.split()[0].strip()

    sorun = []
    for satir in _oku(niyet_yolu).splitlines():
        t = satir.strip()
        if not t or t.startswith("#"):
            continue
        req = Requirement(t)
        ad = _ad(req.name)
        if ad not in kilit:
            sorun.append(f"{t} -> KILITTE YOK (kurulmaz)")
        elif not req.specifier.contains(Version(kilit[ad]),
                                        prereleases=True):
            sorun.append(f"{t} -> kilit {ad}=={kilit[ad]} KARSILAMIYOR")
    return kilit, sorun

_FD_KILIT_PENCERE = 8


def test_fd_arsiv_ufku_TEK_KAYNAK_ucuncu_kopya_acilmaz():
    """FD arsiv ufku sorgusu ("FD verisi nereye ulasti") TEK yerde durmali.

    Bu buyukluk UC yerde karar besler — korner RAPORU
    (odds_api.corner_targets; 2026-08-31'e kadar KAPIYDI, sonra kapi
    coupon.save_coupon'a tasindi), monitor SERHI (fd_tazelik) ve panel
    ETIKETI (twin.ARSIV_GERIDE). 2026-08-28de birlestirilmeden once
    odds_api kendi satir-ici sorgusunu tasiyordu; monitor gostergesi
    yazilirken IKINCI, panel etiketi yazilirken UCUNCU kopya olusacakti
    ve uc yuzey SESSIZCE ayrisirdi (kaynak suzgeci ya da sezon
    kodlamasi birinde degisip otekilerde kalirdi). 2026-08-29'da olcu
    kaynak etiketinden `hy IS NOT NULL` parmak izine cevrildi (B1
    hayalet gecikmesi — arsiv_ufku docstring'i); ISARETLEYICI de onunla
    birlikte degisti — kopyayi ele veren sey artik o parmak izidir.

    YASAK BAGLAMINA DARALTILDI (makas kilidinin dersi): ham
    MAX(match_date) bu depoda UC mesru yerde daha geciyor (cli durum
    raporu, panelin iki ayri sorgusu) ve tam dosya taramasi yanlis alarm
    verirdi. Aranan sey IKISININ BIR ARADA olmasidir.

    NOT: panel.season_results ufku sorgu ACMADAN, elindeki arsiv
    satirlarindan turetir (evreni daha genistir: api-football satirlari
    dahil) — o yuzden bu tarama ondan etkilenmez ve etkilenmemeli.
    """
    kok = KOK / "odds_sim"
    suclu = []
    for yol in sorted(kok.glob("*.py")):
        satirlar = yol.read_text(encoding="utf-8").splitlines()
        for i, sat in enumerate(satirlar):
            if "MAX(match_date)" not in sat:
                continue
            # SQL sonraki satirda; birlestirici ONEMSIZ (alt-dize aranir).
            # PENCERE 8: dogal bicimlenmis bir kopyada (her WHERE kosulu ayri
            # satirda) kaynak suzgeci 4 satirdan asagi duser ve kilit KACIRIR
            # — adversaryel inceleme bunu somut ornekle gosterdi. 8 satirlik
            # pencerede olculen yanlis alarm 0 (2026-08-29, yeni isaretleyiciyle
            # yeniden olculdu): cli durum raporu ve panelin iki MAX sorgusu
            # mesru ve hicbirinin penceresi 'hy IS NOT NULL' tasimiyor;
            # cards.py'nin 'hy IS NOT NULL' satiri ise MAX(match_date)
            # tasimadigi icin hic taranmaz. Deger buyutulurken olcum
            # tekrarlanmali.
            pencere = " ".join(satirlar[i:i + _FD_KILIT_PENCERE])
            if "hy IS NOT NULL" in pencere:
                suclu.append(f"{yol.name}:{i + 1}")
    dosyalar = sorted({x.split(":")[0] for x in suclu})
    assert dosyalar == ["football_data_uk.py"], (
        "FD arsiv ufku sorgusu football_data_uk.arsiv_ufku DISINDA da var: "
        f"{suclu} — kavram tek yerde durmali (bkz. o fonksiyonun ustundeki "
        "blok yorumu); yeni tuketici sorguyu KOPYALAMAZ, cagirir")

# --------------------------------------------------------------------------
# YAZIM YOLU IDDIALARI (gecis 2a, 2026-08-12)
#
# NEDEN VAR: bes ayri oturumda AYNI hata tekrarlandi — canliyi degistiren bir
# is yapiliyor, sonra ELLE YAZILMIS cumleler bayat kaliyor ve kullaniciya
# yanlis yer soyluyor. Somut vakalar: "v2 SALT OKURDUR" (yazim yolu acildi),
# "kasa yalniz v1 panelin kenar cubugundan guncellenir" (kasa v2'ye gecti),
# "Caddy 8501'e vekalet eder" (kok v2'ye cevrildi).
#
# Yukaridaki testler KOD SABITLERINE bagli iddialari tutuyor; bu blok
# YER IDDIALARINI tutar: mutasyon kunyesi (panel_api.MUTASYON_KUNYE) tek
# kaynaktir ve hicbir elle yazilmis cumle onunla CELISEMEZ.

SPA_KOK = KOK / "webui" / "src"

# kunye anahtari -> arayuz metninde o mutasyonu ele veren anahtar kelimeler
_YER_ANAHTARLARI = {
    "bankroll_set": ("kasa",),
    "coupon_delete": ("kupon sil", "kupon kaydı/silme"),
    "quote_add": ("makas",),
    "execution_log": ("işlem günlüğü",),
    "coupon_save": ("kupon kaydı", "kupon kaydet"),
    "fetch_odds": ("oran çek", "oranları çek"),
    "predict": ("tahmin üret",),
    "settle": ("sonuçları işle",),
}


def _spa_satirlari():
    for yol in sorted(SPA_KOK.rglob("*.tsx")):
        for i, satir in enumerate(yol.read_text(encoding="utf-8").splitlines(), 1):
            yield yol.relative_to(KOK), i, satir


# JSX metni SATIRA SIGMAZ: bir cumle 3-5 satira boluner ve iddia ile
# mutasyon adi farkli satirlara duser. Olculdu — satir bazli tarama IKI
# gercek bayatligi kacirdi ("Asagidaki uc is ... v1 panelde kalir" ve kenar
# cubugundaki "kupon kaydi, kasa, makas" alt etiketi). Pencere buyuklugu 4:
# tam ayristirma yapmadan cok satirli cumleyi yakalar.
_PENCERE = 4


def _yorum_mu(satir: str) -> bool:
    return satir.lstrip().startswith(("//", "*", "/*", "{/*"))


def _yorumsuz(satirlar):
    """Yorumlari DUSURULMUS satirlari uretir (bos dize = tamamen yorum).

    NEDEN SATIR BASI KONTROLU YETMIYOR (2026-08-12'de olculdu): `_yorum_mu`
    yalnizca satirin BASINA bakiyordu, oysa cok satirli bir JSX yorumunun
    (`{/* ... */}`) ARA satirlari hicbir yorum isaretiyle baslamaz. Kilit
    boyle bir yorumun ortasindaki "v1'de de ayni olcum yapilmisti" cumlesini
    KULLANICIYA GORUNEN metin sanip yanlis alarm verdi (App.tsx'teki
    kenar-cubugu rail gerekcesi). Kuralin kendisi zaten "kilit KULLANICIYA
    GORUNEN metni hedefler" diyor; eksik olan tespitti.

    Bu bir GEVSETME DEGIL: yorum blogu disindaki her sey aynen taranir ve
    ayni turda mutasyonla dogrulandi (gorunur bir "kasa ... v1 panelde"
    cumlesi hala yakalaniyor).
    """
    icinde = False
    for satir in satirlar:
        s = satir
        if icinde:
            if "*/" in s:
                s, icinde = s.split("*/", 1)[1], False
            else:
                yield ""
                continue
        s = re.sub(r"\{?/\*.*?\*/\}?", " ", s)   # tek satirlik blok yorum
        if "/*" in s:                            # blok burada acildi, kapanmadi
            s, icinde = s.split("/*", 1)[0], True
        if s.lstrip().startswith("//"):
            s = ""
        yield s


# Kilit METIN tarar; VERI dosyalari kapsam disi kalmali. Ikon.tsx SVG yol
# verisi tasiyor ve orada "v1" bir PATH KOMUTUDUR (`v11` = dikey cizgi 11),
# proza degil; ustelik ikon anahtarlari mutasyon adlariyla cakisiyor
# ("kasa", "fis"). Olculdu: tarama Ikon.tsx'i yanlis isaretledi. Kullaniciya
# gorunen metin bu dosyada YOKTUR.
_VERI_DOSYALARI = {"bilesenler/Ikon.tsx"}


def _spa_pencereleri():
    """(yol, ilk_satir_no, birlestirilmis_metin) — kayan pencere.

    YORUM SATIRLARI PENCEREDEN CIKARILIR. Aksi halde pencere bir kod
    yorumunu komsu JSX'e karistirir ve yanlis alarm uretir (olculdu:
    App.tsx'teki v1-baglantisi yorumu ucu birden isaretledi). Kural
    zaten "kilit KULLANICIYA GORUNEN metni hedefler" idi; pencere onu
    satir bazinda uygulamak zorunda. Cok satirli bloklar icin bkz.
    `_yorumsuz` — satir basi kontrolu tek basina yetmiyordu.
    """
    for yol in sorted(SPA_KOK.rglob("*.tsx")):
        if yol.relative_to(SPA_KOK).as_posix() in _VERI_DOSYALARI:
            continue
        satirlar = list(_yorumsuz(
            yol.read_text(encoding="utf-8").splitlines()))
        for i in range(len(satirlar)):
            blok = [x for x in satirlar[i:i + _PENCERE] if x.strip()]
            if blok:
                yield yol.relative_to(KOK), i + 1, " ".join(blok)


def test_yer_anahtarlari_kunyenin_TAMAMINI_kapsar():
    """Kunyeye yeni mutasyon eklenirse anahtar kelime haritasi da buyumeli.

    Yoksa yeni mutasyon icin yer iddiasi kilidi SESSIZCE calismaz — kilidin
    kendisinde sessiz bosluk, kilitsizlikten kotudur (yanlis guven verir).
    """
    from odds_sim import panel_api

    eksik = set(panel_api.MUTASYON_KUNYE) - set(_YER_ANAHTARLARI)
    assert not eksik, (
        f"_YER_ANAHTARLARI'na eklenmemis mutasyon(lar): {sorted(eksik)}")


def test_arayuz_metinleri_mutasyon_kunyesiyle_celismez():
    """v2'ye tasinmis bir mutasyonu 'v1'de' diye anlatan cumle olamaz.

    Olculen kalip: ayni SATIRDA hem mutasyonun adi hem 'v1' geciyorsa o
    cumle yer iddiasi tasiyor demektir. Gecis 2a'da tam olarak boyle DORT
    bayat cumle kalmisti (Ozet bir, Butce uc) ve kilit kurulur kurulmaz
    besinciyi buldu (Butce KPI'si).

    TARAMA PENCERELIDIR (4 satir) — TARIHCESI ONEMLI:
      * Once SATIR bazliydi ve cok satira yayilan iddiayi kaciriyordu.
        Olculdu: JSX metni 3-5 satira bolununce "kupon kaydi" bir satirda,
        "v1 panelde" digerinde kaliyor. Faz 2c'de bu YEDI bayat cumleyi
        birden gecirdi (bes sayfada "kupon kaydi v1 panelde").
      * Pencereli tarama bir kez denenmis ve GERI ALINMISTI: o sirada
        coupon_save HALA v1'deydi ve "X ve Y bu sayfada; Z v1'de" bicimli
        DOGRU cumleler yanlis alarm veriyordu.
      * Faz 2c'den sonra HICBIR mutasyon v1'de degil, dolayisiyla o
        mesru karisim bicimi ORTADAN KALKTI: artik bir SPA metninin bir
        mutasyonu "v1'de" diye anlatmasi her durumda hatadir. Pencere
        guvenle acildi.
    Yeniden v1'e dusen bir mutasyon olursa (olmamali) bu test yanlis alarm
    verir; o zaman cozum pencereyi kapatmak DEGIL, o mutasyonu kunyede
    "v1" isaretlemek ve metni ona gore yazmaktir.
    """
    from odds_sim import panel_api

    v2 = {k for k, v in panel_api.MUTASYON_KUNYE.items() if v[1] == "v2"}
    kusurlu = []
    gorulen = set()
    for yol, i, satir in _spa_pencereleri():
        alt = satir.lower()
        if "v1" not in alt:
            continue
        # Nav rozeti ("henuz v1'de" isareti) yer iddiasi DEGIL, sayfa durumu.
        if "nav-rozet" in satir:
            continue
        # DIKKAT — href muafiyeti KALDIRILDI (2026-08-12): once
        # 'href="/v1/"' iceren satirlar muaf tutuluyordu ("bu bir gezinme
        # baglantisi") ama bir CUMLE hem baglanti hem yer iddiasi olabilir.
        # Muafiyet IKI gercek bayatligi gizlemisti: Veri sayfasindaki
        # "uc is ... v1 panelde kalir" (uc is v2'ye gecmisti) ve kenar
        # cubugundaki "kupon kaydi, kasa, makas — yazan islemler" alt
        # etiketi (kasa ve makas v2'ye gecmisti). Kilitteki delik,
        # kilitsizlikten kotudur: yanlis guven verir.
        # KOD YORUMLARI kapsam disi: kilit KULLANICIYA GORUNEN metni hedefler.
        # Yorumlar cogu zaman davranis EMSALINDEN bahseder ("v1'deki yangin
        # merdiveni kuralini korur") ve bu bir yer iddiasi degildir; ayrica
        # yorumlar kodla birlikte incelenir.
        kirpik = satir.lstrip()
        if kirpik.startswith(("//", "*", "/*", "{/*")):
            continue
        for anahtar in v2:
            if any(kelime in alt for kelime in _YER_ANAHTARLARI[anahtar]):
                # Kayan pencere ayni cumleyi birkac kez gorur; dosya+mutasyon
                # basina TEK kayit yeter (rapor okunabilir kalsin).
                if (yol, anahtar) in gorulen:
                    continue
                gorulen.add((yol, anahtar))
                kusurlu.append(f"{yol}:~{i} [{anahtar}]: {satir.strip()[:100]}")
    assert not kusurlu, (
        "v2'ye tasinan mutasyonu 'v1'de' diye anlatan satir(lar):\n  "
        + "\n  ".join(kusurlu))


def test_arayuz_TUM_PANELI_salt_okur_ilan_etmez():
    """'Bu panel salt okurdur' artik YANLIS — v2'de yazim yolu var.

    Sayfa bazli ifade ('Bu sayfa salt okurdur') dogru ve serbesttir; yasak
    olan TUM PANELI kapsayan iddiadir.
    """
    kusurlu = [
        f"{yol}:{i}: {satir.strip()[:90]}"
        for yol, i, satir in _spa_satirlari()
        if "panel" in satir.lower() and "salt okur" in satir.lower()
    ]
    assert not kusurlu, (
        "v2 artik salt okur DEGIL; 'Bu sayfa ...' biciminde daraltin:\n  "
        + "\n  ".join(kusurlu))



_TR_ASCII = str.maketrans("ıİşŞğĞüÜöÖçÇâÂîÎ", "iisSgGuUoOcCaAiI")


def _sadelestir(metin: str) -> str:
    """Turkce harfleri ASCII'ye katlar + kucuk harfe cevirir.

    GEREKCE OLCULDU (2026-08-15): deploy dosyalari ASCII yazilir
    ("Kupon KAYDI"), kunye ise Turkce ("Kupon kaydet" / "kupon kaydı").
    Katlamasiz karsilastirma systemd birimindeki GERCEK bayat cumleyi
    kaciriyordu — mutasyon testi bunu yakaladi.
    """
    return metin.translate(_TR_ASCII).lower()

def _blok_pencereleri(metin: str, n: int):
    """Kayan n-satirlik pencereler — cok satirli yorum bloklarindaki iddia
    tek satira sigmaz (SPA kilidinde olculen ayni sinif)."""
    satirlar = metin.splitlines()
    for i in range(len(satirlar)):
        yield " ".join(satirlar[i:i + n])

def test_odds_api_birimi_salt_okur_iddiasi_tasimaz():
    """systemd birimi ReadWritePaths'i 'yalniz WAL icin' diye gerekcelendiriyordu.

    Yazim yolu acildiktan sonra bu yorum, birimi okuyan kisiye 'buradan
    yazilamaz' dedirtiyordu — ops belgesi olarak yaniltici.
    """
    from odds_sim import panel_api

    birim = _oku("deploy/systemd/odds-api.service")
    v2_var = any(v[1] == "v2" for v in panel_api.MUTASYON_KUNYE.values())
    if v2_var:
        assert "v2 API SALT OKURDUR" not in birim
        assert "ReadWritePaths=/opt/odds_simulator/data" in birim
    # EK-8 (2026-08-15): birim KENDI ICINDE celisiyordu — 66-75. satirlarda
    # "v1'in TUM mutasyonlari v2'dedir ... ve KUPON KAYDI" yaziyor, sekiz
    # satir asagida "Kupon KAYDI (save_coupon) hala acilmadi" diyordu.
    # "Henuz acilmadi" iddiasi kunyede v2 isaretli bir mutasyon icin YASAK;
    # cumle tarihsel olarak anilacaksa gecmis zamanda ve acikca kurulmali
    # (birimdeki mevcut parantezli not gibi).
    yasak = re.compile(r"(hala|halâ|henuz)\s+acilmad")
    for anahtar, (ad, yer, _a) in panel_api.MUTASYON_KUNYE.items():
        if yer != "v2":
            continue
        kelimeler = [_sadelestir(k) for k in _YER_ANAHTARLARI[anahtar]]
        for pencere in _blok_pencereleri(birim, 3):
            duz = _sadelestir(pencere)
            if not any(k in duz for k in kelimeler):
                continue
            assert not yasak.search(duz), (
                f"birim '{ad}' icin 'henuz acilmadi' diyor ama kunye v2 "
                f"diyor: {pencere.strip()[:160]}")


def test_ci_bagimsiz_kapilari_birbirini_GIZLEMEZ():
    """H4/EK-9 (5. bagimsiz inceleme, 2026-08-14): mypy 222914f'te kirildi
    ve o gunden beri "Static checks" adimi dustugu icin secret_scan + UC OSV
    taramasi + webui build + pytest HIC KOSMADI.

    Yani bir tip gurultusu, tedarik zinciri ve sizinti kapilarini sessizce
    kapatiyordu; job kirmiziydi ama kirmiziligin sebebi tek satirdi.
    Kapilar birbirinden bagimsiz kosmali.

    PyYAML KULLANILMAZ: CI hash-kilitli kurulumdan kosar ve pyyaml
    kilitlerde yok — test orada ImportError verirdi (yani tam da bu testin
    onlemeye calistigi sinif: kapinin kendisi bozulur).
    """
    metin = (KOK / ".github" / "workflows" / "tests.yml").read_text(
        encoding="utf-8")
    # Adimlar "      - name: X" ile baslar; her blogu adiyla birlikte al
    bloklar = {}
    ad = None
    for satir in metin.splitlines():
        if satir.strip().startswith("- name:"):
            ad = satir.split("- name:", 1)[1].strip()
            bloklar[ad] = []
        elif ad:
            bloklar[ad].append(satir)
    # Kurulum adimlari KOSULSUZ kalir: bagimliliklar yoksa kapilarin
    # kosmasi anlamsizdir ve gurultulu hata uretir.
    for adim in ("Secret gate", "Dependency advisory gate",
                 "Webui build gate", "Tests"):
        assert adim in bloklar, f"CI adimi kayboldu: {adim}"
        govde = chr(10).join(bloklar[adim])
        assert "cancelled()" in govde, (
            f"'{adim}' adimi onceki adim dustugunde ATLANIYOR — bagimsiz "
            "kapilar birbirini gizlememeli (H4)")
    # Kapilarin kendisi de yerinde mi (adim adi degisse bile icerik kalmali)
    for komut in ("scripts/secret_scan.py",
                  "scripts/osv_scan.py requirements.lock",
                  "scripts/osv_scan.py requirements-ci.lock",
                  "scripts/osv_scan_npm.py", "pytest tests -q", "mypy"):
        assert komut in metin, f"CI kapisi kayboldu: {komut}"


# mypy kapsami CIRCIRDIR: buyur, sessizce kuculmez. Liste 2026-08-17'de
# P1-N5 ile 4 -> 14 moduldur. Bir modulu cikarmak MESRU olabilir (silinmis,
# bolunmus, ya da olculmus bir gerekcesi vardir) ama BILINCLI olmali —
# testin kirilmasi o karari gorunur kilar, engellemez.
MYPY_KAPSAM = (
    # cekirdek (I-02, 2026-07-31)
    "odds_sim/fmt.py", "odds_sim/zaman.py", "odds_sim/joblock.py",
    "odds_sim/panel.py",
    # para/karar yolu (P1-N5, 2026-08-17)
    "odds_sim/coupon.py", "odds_sim/monitor.py", "odds_sim/operations.py",
    # yetkilendirme (P1-N5, 2026-08-17)
    "odds_sim/security.py", "odds_sim/panel_auth.py",
    # olculen maliyeti 0 olan digerleri (P1-N5, 2026-08-17)
    "odds_sim/notify.py", "odds_sim/oplog.py", "odds_sim/ext_odds.py",
    "odds_sim/halves.py", "odds_sim/htft_state.py",
    # kanit esikleri panosu (2026-09-03): monitor'un icinden kosar
    "odds_sim/esikler.py",
    # "ucuz dort" (2026-08-17'de olculmus maliyet 1/5/5/8 hata; 2026-09-03'te
    # 15 hata duzeltilerek alindi — hepsi anotasyon, davranis degismedi)
    "odds_sim/team_merge.py", "odds_sim/predict.py", "odds_sim/corners.py",
    "odds_sim/butce.py",
)
# Bunlarin dusmesi ayrica ADIYLA raporlanir: hepsi para, karar ya da yetki
# yolu ve "sessizce dustu" denemeyecek kadar kritik.
MYPY_KRITIK = {
    "odds_sim/coupon.py": "kupon KAYIT SINIRI (_assert_playable / "
                          "_assert_current_odds / maruziyet)",
    "odds_sim/monitor.py": "canliya gecis KAPILARI (N / CLV / log-loss)",
    "odds_sim/operations.py": "MUTASYON orkestrasyonu (audit zinciri + "
                              "joblock + cooldown + idempotency)",
    "odds_sim/security.py": "rol/izin listesi karari",
    "odds_sim/panel_auth.py": "OIDC oturumu ve imzali cerez",
}


def test_mypy_kapsami_PARA_VE_KARAR_yollarini_birakmaz():
    """P1-N5 (6. bagimsiz inceleme, 2026-08-17): kupon kayit siniri, canliya
    gecis kapilari, mutasyon orkestrasyonu ve yetkilendirme tip denetiminin
    disindaydi. Kapsam 4 -> 14 modul oldu (enjeksiyon deneyiyle olculen
    GERCEK kapsam 21/40 -> 32/40; fark import takibindendir).

    Kapsam GECISLIDIR (mypy import takibi yapar), yani `files` listesi
    kapsamin TAMAMI degildir — bu test yalnizca listenin kuculmedigini ve
    H4'un "daraltma yapilmaz" kararinin durdugunu olcer. Gercek kapsam
    olcumu enjeksiyon deneyidir (yontem ve sayilar mypy.ini yorumunda).
    """
    import configparser

    cfg = configparser.ConfigParser()
    cfg.read(KOK / "mypy.ini", encoding="utf-8")
    files = cfg["mypy"]["files"]
    for modul, rol in MYPY_KRITIK.items():
        assert modul in files, (
            f"{modul} mypy kapsamindan dustu — {rol} tip denetimsiz "
            "kaliyor (P1-N5)")
    eksik = [m for m in MYPY_KAPSAM if m not in files]
    assert not eksik, (
        f"mypy kapsami kuculdu: {', '.join(eksik)}. Kapsam circirdir; "
        "cikarma bilincli bir karar ise bu listeyi gerekcesiyle guncelle.")
    # H4 (5. bagimsiz inceleme): raporun iki onerisi de mekanizmayi
    # kapatiyordu; db.py'deki ilk gercek tip bulgusunu tam da import
    # takibi yakalamisti. Daraltma bilincli bir karar olmali, sessiz degil.
    ham = (KOK / "mypy.ini").read_text(encoding="utf-8")
    kod = "\n".join(s for s in ham.splitlines() if not s.lstrip().startswith("#"))
    for daraltma in ("follow_imports", "ignore_errors"):
        assert daraltma not in kod, (
            f"mypy.ini'ye '{daraltma}' girdi — import takibini kapatmak "
            "kapsami sessizce daraltir (H4). Bilincli karar ise bu testi "
            "gerekcesiyle birlikte guncelle.")




# ---------------------------------------------------------------------------
# Yer-iddiasi kilidinin DOKUMAN ekseni (5. bagimsiz inceleme EK-8, §4 madde 6)
# ---------------------------------------------------------------------------
# SPA kilidi yalnizca webui/src/*.tsx tariyordu; ayni bayatlik sinifi README,
# CLAUDE.md, Caddyfile ve systemd biriminde SERBESTCE yasiyordu. 2026-08-15'te
# olculdu, DORT gercek bayat cumle vardi:
#   README:22           "v1 ... yalniz yazan islemler icin gereklidir"
#   CLAUDE.md Komutlar  "v1 paneli ... YALNIZ mutasyonlar icin gereklidir"
#   Caddyfile:96-98     "mutasyonlar (... kasa, makas ...) orada"   [= v1]
#   odds-api.service    "Kupon KAYDI (save_coupon) hala acilmadi"
# Sonuncusu KENDI blogunun sekiz satir yukarisiyla celisiyordu ve AYRI bir
# iddia sinifi oldugu icin systemd testinde kilitlendi.
_DOK_HEDEFLERI = ("README.md", "deploy/caddy/Caddyfile",
                  "deploy/systemd/odds-api.service")

# "v1" SURUM DIZELERIYLE CAKISIR: README'de "v1.6.5"/"v1.7" gecer ve naif
# arama UC yanlis alarm uretti (olculdu). Marker surum noktasindan once biter.
_V1_ISARETI = re.compile(r"\bv1\b(?![.\d])", re.I)

# Dokumanlar somut mutasyon adi yerine SEMSIYE terim de kullanir; SPA'nin
# anahtar listesi tek basina dort bayat cumlenin ikisini kaciriyordu.
_SEMSIYE = ("mutasyon", "yazan işlem", "yazan islem", "yazma işlem",
            "yazma islem")

# UCUNCU SART — YANLIS ALARMIN PANZEHIRI. Yalniz "v1 + mutasyon adi" aramak
# UC yanlis alarm verdi (olculdu): "yalniz" Turkcede cok yaygin ve 4 satirlik
# pencerede baska cumleden geliyor; ustelik "v1'in TUM mutasyonlari v2'dedir"
# gibi DOGRU cumleler de ayni kelimeleri tasiyor. Yasak olan sey v1'i
# mutasyonlarin YERI/SARTI ilan etmektir, ondan bahsetmek degil. Olumsuz
# bicim ("gerekli DEGILDIR") bilerek muaf — duzeltilmis cumleler oyle kurulu.
_YER_SARTI = re.compile(
    r"gereklidir|gerekli(?!\s*(değil|degil))|zorunludur|orada\.", re.I)


def _dok_metinleri():
    """(ad, metin) — CLAUDE.md'den YALNIZ '## Komutlar' bolumu.

    CLAUDE.md bilincli olarak TARIHSEL bir defterdir ve "o gun v1'de
    kalmisti -> faz 2a ile geldi" gibi DOGRU cumlelerle doludur; tamamini
    taramak yanlis alarm uretir. '## Komutlar' ise "bugun nasil kosuluyor"
    bolumudur, yani guncel-durum iddiasi tasir — bayat cumle tam oradaydi.
    """
    for yol in _DOK_HEDEFLERI:
        p = KOK / yol
        if p.is_file():
            yield yol, p.read_text(encoding="utf-8")
    claude = KOK / "CLAUDE.md"
    m = (re.search(r"^## Komutlar$(.*?)^## ",
                   claude.read_text(encoding="utf-8"), re.M | re.S)
         if claude.is_file() else None)
    if m:
        yield "CLAUDE.md (## Komutlar)", m.group(1)


def test_dokuman_metinleri_mutasyon_kunyesiyle_celismez():
    """Bir dokuman v2'ye tasinmis mutasyonu 'v1 gerekli' diye anlatamaz.

    UC SART BIRDEN: (1) surum-guvenli v1 isareti, (2) somut mutasyon adi ya
    da semsiye terim, (3) YER SARTI ifadesi. Ucu birden arandigi icin
    "v1'in TUM mutasyonlari v2'dedir" (systemd biriminde birebir var ve
    DOGRU) serbest kalir.

    MUTASYONLA DOGRULANDI: kural HEAD~ surumlerine karsi kosuldu, uc gercek
    yerin ucunu de yakaladi; duzeltilmis agacta 0 dondu.
    """
    from odds_sim import panel_api

    v2 = {k for k, v in panel_api.MUTASYON_KUNYE.items() if v[1] == "v2"}
    kusurlu, gorulen = [], set()
    for ad, metin in _dok_metinleri():
        satirlar = metin.splitlines()
        for i in range(len(satirlar)):
            pencere = " ".join(satirlar[i:i + _PENCERE])
            if not (_V1_ISARETI.search(pencere) and _YER_SARTI.search(pencere)):
                continue
            alt = pencere.lower()
            bulgu = next(
                (a for a in sorted(v2)
                 if any(k in alt for k in _YER_ANAHTARLARI[a])), None)
            if bulgu is None and any(s in alt for s in _SEMSIYE):
                bulgu = "semsiye"
            if bulgu is None or (ad, bulgu) in gorulen:
                continue
            gorulen.add((ad, bulgu))
            kusurlu.append(f"{ad}:~{i + 1} [{bulgu}]: {satirlar[i].strip()[:100]}")
    assert not kusurlu, (
        "v1'i mutasyonlarin yeri/sarti ilan eden dokuman satir(lar):\n  "
        + "\n  ".join(kusurlu))


# --- Makas slippage sayilarinin TEK KAYNAKLA ayrismasi (6. inceleme 3.3-2) ---
# 2026-08-16'ya kadar bu dort sayi BES ayri yerde elle yaziliydi ve IKI farkli
# set dolasiyordu; bayat set sistematik olarak iyimserdi ve -%3 satirinda
# ISARET ters idi (+%0.5 yaziyordu, olculen -0.6%). Ikisi de KULLANICIYA
# GORUNEN yuzeydi (v1 Kuponlarim caption'i + v2 Kuponlar.tsx notu) ve
# makas.py'nin "~%3'u asarsa oynanmaz" esigi tam o yanlis satira dayaniyordu.
#
# NEDEN METIN KILIDI: kanonik defter (data/roi_results.csv) git'te izlenmiyor,
# yani sayiyi DEFTERE karsi dogrulayan bir test CI'da kosamaz. Bu kilit
# yalnizca YUZEYLERIN BIRBIRIYLE ayrismasini engeller — sabitin defterle
# ayrismasi hala insan isidir (makas.py'deki olcum damgasi bunun icin var).
_MAKAS_YUZEYLERI = (
    "webui/src/sayfalar/Kuponlar.tsx",  # v2 Kuponlar notu
    "README.md",                        # makas bolumu
)


def _yuzde_tr(v: float) -> str:
    """makas.karar_baglami()'nin Turkce bicimi: -0.6 -> '−0,6%'."""
    return f"{v:+.1f}".replace("-", "−").replace(".", ",") + "%"


def test_makas_slippage_sayilari_TEK_KAYNAKLA_ayni():
    from odds_sim import makas

    eksik = []
    for ad in _MAKAS_YUZEYLERI:
        metin = _oku(ad)
        # SPA "Karar bağlamı" der, README "Kanıt bağlamı" — ikisi de gecerli
        # capadir; capa hic yoksa yuzey tasinmis demektir ve kilit KORLESIR,
        # o yuzden sessizce gecmek yerine acikca duser.
        if not ("Karar bağlamı" in metin or "Kanıt bağlamı" in metin):
            eksik.append(f"{ad}: makas bağlamı bloğu bulunamadı")
            continue
        for anahtar in ("slip2", "slip3", "b365"):
            beklenen = _yuzde_tr(makas.SLIP_ROI_KELLY[anahtar])
            if beklenen not in metin:
                eksik.append(f"{ad}: {anahtar} = {beklenen} geçmiyor")
    assert not eksik, (
        "makas slippage sayilari SLIP_ROI_KELLY ile ayrismis:\n  "
        + "\n  ".join(eksik))


def test_1x2_kuyruk_sayisi_defterle_ayni_ve_bayat_deger_geri_gelmez():
    """1X2 fiyat tavaninin gerekcesi: "7+ oranlarda -%X".

    2026-08-16'ya kadar "-%40" yaziliydi ve kanonik defterden yeniden
    URETILEMIYORDU (olculen, Kelly agirlikli/Shin: -%35,6). Sayi UC yerde
    duruyordu ve ikisi kullaniciya gorunuyor (gate_reason + README).

    Bu kilit CSV'ye BAKAMAZ (data/ git'te izlenmiyor) — yalnizca uc
    yuzeyin BIRBIRIYLE tutarli oldugunu ve bayat degerin geri gelmedigini
    olcer. Sayinin defterle ayrismasi hala insan isidir; olcum damgasi
    value.py'deki yorumda.
    """
    kaynak = _oku("odds_sim/value.py")
    okunur = _oku("README.md")
    guncel = "−%35,6"
    ascii_guncel = "-%35,6"
    # gate_reason (kullaniciya gorunur) guncel degeri tasimali
    assert guncel in kaynak, "value.py gate_reason'da guncel 1X2 kuyruk sayisi yok"
    assert ascii_guncel in kaynak, "value.py yorumunda ASCII olcum kaydi yok"
    assert guncel in okunur, "README 1X2 maddesi guncel kuyruk sayisini tasimiyor"
    # bayat deger, YALNIZ 1X2 kuyruk baglaminda yasak — "MDD -%40 -> -%22"
    # ve "P(ay zarar) ~%40" AYRI iddialardir ve serbesttir.
    for ad, metin in (("odds_sim/value.py", kaynak), ("README.md", okunur)):
        for i, satir in enumerate(metin.splitlines()):
            if "7+ oran" not in satir:
                continue
            assert "%40" not in satir, (
                f"{ad}:~{i + 1}: 1X2 kuyrugunda bayat '-%40' geri gelmis")


def test_makas_bayat_iyimser_set_geri_gelmez():
    """Isareti ters olan eski set hicbir yuzeye geri konamaz.

    Ozellikle '+%0,5' / '+0,5%' (-%3 satirinin bayat degeri): o sayi
    "makas %3'u ASARSA oynanmaz" cumlesini dogru gosteriyordu, oysa olcum
    -%3'te akisin ZATEN eksi (-0,6%) oldugunu soyluyor.
    """
    from odds_sim import makas

    assert makas.SLIP_ROI_KELLY["slip3"] < 0, (
        "-%3 slippage NEGATIF olmali; pozitife donduyse defter yeniden "
        "olculmus demektir ve tum proza cumleleri gozden gecirilmeli")
    bayat = ("+%1.9", "+%1,9", "+1,9%", "+%0.5", "+%0,5", "+0,5%", "-%0.3")
    kusurlu = []
    for ad in _MAKAS_YUZEYLERI + ("odds_sim/makas.py",):
        # PENCERELI TARAMA: tum dosyayi taramak YANLIS ALARM uretir —
        # README:499 makasla ILGISIZ bir olcumde ("tavan alti 1.125 ayak")
        # +%1.9 tasiyor ve ilk yazimda kilit onu yakaladi. Yasakli set
        # yalnizca makas baglaminin cevresinde aranir.
        satirlar = _oku(ad).splitlines()
        capalar = [i for i, s in enumerate(satirlar)
                   if "Karar bağlamı" in s or "Kanıt bağlamı" in s
                   or "SLIP_ROI_KELLY" in s]
        for i in capalar:
            pencere = "\n".join(satirlar[max(0, i - 2):i + 8])
            for b in bayat:
                if b in pencere:
                    kusurlu.append(f"{ad}:~{i + 1}: bayat makas degeri {b!r}")
    assert not kusurlu, "\n  ".join(sorted(set(kusurlu)))


# --- 7. bagimsiz inceleme (2026-08-18): fiyat provenansi + ana metrik ----
#
# Iki kilit de AYNI dersin uygulamasidir: "kapi sikildiginda o kapiyi
# GEREKCELENDIREN sayilar da bayatlar" (makas emsali). Burada bayatlayan sey
# sayi degil NITELEME idi — defter yillarca "kapanis" ve "tek buro" diye
# etiketlendi, olculdugunde ikisi de yanlis cikti.

_PROVENANS_YASAKLI = (
    # (yasakli kalip, hangi dosyalarda, neden)
    ("gerçek kapanış oranlar", ("README.md",),
     "defter PRE-CLOSING'tir (FD'nin C EKSIZ kolonlari), kapanis degil"),
    ("gercek kapanis oranlar", ("odds_sim/roi.py", "odds_sim/ext_odds.py"),
     "ayni iddianin ASCII bicimi — kaynak dosyalarda da yasak"),
    ("2022-25 kapanis oranlari", ("odds_sim/butce.py",),
     "butce akisi ayni defterden damitilir; o defter PRE-CLOSING'tir"),
    ("Bet365 kapanis oranlarindan", ("odds_sim/roi.py",),
     "p_market piyasa ORTALAMASININ devig'idir, tek buronun degil"),
    ("yalnızca Bet365", ("README.md",),
     "price_b365 kolonu gercek Bet365 degil, ~17 buro ORTALAMASI (Avg)"),
    ("yalnizca Bet365", ("odds_sim/roi.py",),
     "senaryo etiketi 'piyasa ort. (Avg)' olmali"),
    ("Kapanis arastirma senaryosu", ("odds_sim/roi.py",),
     "blok basligi 'Pre-closing arastirma senaryosu' olmali"),
)


def test_fiyat_provenansi_KAPANIS_VE_TEK_BURO_diye_etiketlenmez():
    """ROI defterinin fiyat evreni 2026-08-18'de OLCULDU (7. inceleme).

    Iki bulgu: (1) oranlar football-data'nin C EKSIZ = PRE-CLOSING setidir
    (C'li kolonlar gercek kapanistir); (2) 'bet365' etiketli kolon gercek
    Bet365 DEGIL, ~17 buronun ORTALAMASIDIR — yani defterde tek bir buronun
    gercek fiyati YOKTUR ve "tek buroda -%0,6" bir ICRA EDILEBILIRLIK savi
    olarak KURULAMAZ.

    DB'deki 'closing' dizesi ve 'bet365' bookmaker adi BILEREK degismedi
    (bolum anahtari + donmus defter); kilit yalnizca PROZANIN geri
    bayatlamasini engeller. Olcumun kendisi ext_odds.py docstring'inde.
    """
    eksik = []
    for kalip, dosyalar, neden in _PROVENANS_YASAKLI:
        for ad in dosyalar:
            for i, satir in enumerate(_oku(ad).splitlines()):
                # duzeltmeyi ANLATAN satirlar muaf: kilit kendi kuyrugunu
                # isirmasin (makas kilidinde ogrenilen ders).
                if kalip in satir and "diye etiketliydi" not in satir:
                    eksik.append(f"{ad}:{i + 1}: bayat niteleme "
                                 f"'{kalip}' — {neden}")
    assert not eksik, "fiyat provenansi nitelemesi bayatlamis:\n  " + \
        "\n  ".join(eksik)
    # olcum kaydinin KENDISI durmali; silinirse kilit gerekcesiz kalir
    ext = _oku("odds_sim/ext_odds.py")
    assert "PROVENANS OLCULDU" in ext, \
        "ext_odds.py provenans olcum kaydi kaybolmus"
    assert "PRE-CLOSING" in ext and "Avg" in ext


def test_ana_metrik_NOKTA_TAHMINI_ARALIKSIZ_yayimlanmaz():
    """Manset ROI'nin yaninda belirsizlik olcusu ZORUNLU (7. inceleme).

    "+%2,60 uretim esdegeri" yillarca nokta tahmini olarak yayimlandi;
    gun-kumeli %95 araligi SIFIRI ICERIYOR. Ayni disiplin lig bazinda
    (Y-09) zaten uygulaniyordu — eksik olan havuzlanmis mansete
    tasinmasiydi.

    Kilit UC seyi birden arar: (a) README ana metrik blogu araligi ve
    "sifiri icerir" hukmunu tasir, (b) aralik KODDAN uretilir
    (print_analysis -> headline_metric_table), (c) "sifiri icerir" uyarisi
    kodda da vardir. (b) olmadan sayi elle yazilmis olur ve defter yeniden
    uretildiginde SESSIZCE bayatlar.
    """
    okunur = _oku("README.md")
    assert "+%2,60 düz / +%2,72 Kelly" in okunur, \
        "README ana metrik satiri bulunamadi (kilit korlesmis olabilir)"
    assert "sıfırı içerir" in okunur, \
        "README ana metrigi araliksiz yayimliyor — bootstrap araligi sart"
    assert "[−%2,65, +%7,86]" in okunur, \
        "README'deki duz ROI araligi kodun urettigiyle ayrismis olabilir"

    kaynak = _oku("odds_sim/roi.py")
    assert "def headline_metric_table" in kaynak
    assert "headline_metric_table(gated, SLIP_RATE)" in kaynak, \
        "print_analysis araligi TEK KAYNAKTAN uretmiyor"
    assert "aralik SIFIRI ICERIYOR" in kaynak, \
        "roi-analiz ciktisi sifiri iceren araligi UYARMIYOR"
    # ucuncu satir (EV kapisinin slipli fiyattan uygulanmasi) da kalici
    assert "EV slipli fiyattan" in kaynak,         "ucuncu satir (alinabilir fiyattan EV) roi.py'den kaybolmus"
    assert "alınamayan fiyattan" in okunur,         "README EV kapisinin alinamayan fiyattan uygulandigini soylemiyor"
    assert "+%2,02 düz / +%2,37" in okunur,         "README'deki duzeltilmis siralama sayilari ayrismis olabilir"


# --- The Odds API aylik kredi tavani: TEK KAYNAK -------------------------
# 2026-08-24: plan ucretsiz 500'den "20K" kademesine ($30/ay) gecti ve
# sayi DOKUZ yerde sabit yaziliydi — panel.ODDS_API_TAVAN, plan tahmini,
# v2 kunye metni, v1 plan karti, uc yorum/docstring, iki README satiri.
# Hicbiri kilitli degildi, yani gecis onlari SESSIZCE bayat birakti
# (panel "kalan 19.998 / tavan 500" gosterecekti). Bu, deponun bes kez
# yasadigi "kapi sabiti degisti, onu ANLATAN cumleler bayat kaldi"
# sinifidir; asagidaki iki kilit onu circira cevirir.

_KOTA_YUZEYLERI = ("README.md", "odds_sim/panel_api.py",
                   "odds_sim/panel.py", "odds_sim/odds_api.py",
                   "odds_sim/htft_state.py", "odds_sim/cli.py")

# Bayat kaliplar. YASAK YALNIZ KOTA BAGLAMINDA gecerlidir: '500' bu depoda
# HTTP 500 olarak onlarca mesru yerde gecer (yalniz panel_api'de 14 kez),
# tam dosya taramasi yanlis alarm ureticir — makas kilidinde olculen ders.
_KOTA_BAYAT = ("ayda 500", "aylık 500", "500 istek", "~320 / 500", "320/500")


def _kota_pencereleri(ad: str):
    """Yalniz The Odds API'den soz eden metin pencereleri.

    Capa kucuk harfe katlanir: README 'the-odds-api.com' yazar, kod
    'The Odds API' — tek bicime bakmak README satirini KACIRIRDI.

    BIRIM DOSYA TURUNE GORE DEGISIR ve bu OLCULDU: markdown'da iddia bir
    PARAGRAFA yayilir; sabit 3 satirlik pencere 4 satirlik bir paragrafi
    ikiye bolup "tavan gecmiyor" diye YANLIS ALARM verdi (README:101).
    Kodda ise paragraf yoktur — orada 3 satirlik kayan pencere kalir,
    cunku bos satira kadar buyuyen bir blok kilidi GEVSETIRDI (tavan
    uzak bir satirda gecince bayat kalip serbest kalirdi).
    """
    if ad.endswith(".md"):
        for paragraf in _oku(ad).split("\n\n"):
            d = paragraf.lower()
            if "odds api" in d or "odds-api" in d:
                yield paragraf
        return
    for p in _blok_pencereleri(_oku(ad), 3):
        d = p.lower()
        if "odds api" in d or "odds-api" in d:
            yield p


def test_odds_api_tavani_TEK_KAYNAKLA_ayni():
    """Kullaniciya gorunen kota metinleri panel.ODDS_API_TAVAN'dan turer.

    BILINEN SINIR (durustce): kilit "tavan metni prozada geciyor mu" diye
    bakar, yani tavan TAM OLARAK eski ucretsiz degere (500) geri
    cevrilirse README'nin TARIHSEL cumlesi ('ucretsiz katman ayda 500
    kredi verir') sarti kazara karsilar ve kilit o TEK mutasyonu kacirir.
    Diger her deger icin calisir (100000 ile mutasyon dogrulandi) ve
    kunye ayagi zaten metin degil CALISMA ZAMANI DEGERI okur.
    """
    from odds_sim import fmt, panel, panel_api

    tavan = fmt.num(panel.ODDS_API_TAVAN)

    # (a) v2 kunyesi: METIN TARAMASI DEGIL, calisma zamani DEGERI. Metin
    #     elle yazilirsa (eski hali oyleydi) bu satir kirilir.
    kunye = panel_api.MUTASYON_KUNYE["fetch_odds"][2]
    assert tavan in kunye, (
        f"v2 'Oran cek' kunyesi tavani ({tavan}) tasimiyor: {kunye!r} — "
        "metin panel.ODDS_API_TAVAN'dan turemeli")

    # (b) README'nin AYLIK kota cumleleri guncel tavani tasimali
    pencereler = [p for p in _kota_pencereleri("README.md") if "ayda" in p]
    assert pencereler, (
        "README'de aylik kota cumlesi bulunamadi — yuzey tasinmis olabilir "
        "ve kilit KORLESIR")
    eksik = [" ".join(p.split())[:90] for p in pencereler if tavan not in p]
    assert not eksik, (
        f"README'de tavani ({tavan}) tasimayan kota cumlesi var: "
        + " | ".join(eksik))


def test_odds_api_BAYAT_500_tavani_geri_gelmez():
    """Eski ucretsiz-katman sayisi kota baglamina geri sizamaz.

    Pencerede GUNCEL tavan da geciyorsa bayat kalip SERBESTTIR: "ucretsiz
    katman ayda 500 kredi verir; bu kurulum 20.000'lik kademede kosar"
    gibi TARIHSEL cumleler mesrudur ve yasaklanmalari dokumani
    yoksullastirirdi. Yakalanan sey, tavanin YERINE gecen bayat sayidir.
    """
    from odds_sim import fmt, panel

    tavan = fmt.num(panel.ODDS_API_TAVAN)
    bulunan = []
    for ad in _KOTA_YUZEYLERI:
        for p in _kota_pencereleri(ad):
            if tavan in p:
                continue
            for kalip in _KOTA_BAYAT:
                if kalip in p:
                    bulunan.append(f"{ad}: {kalip!r} -> "
                                   + " ".join(p.split())[:80])
    assert not bulunan, (
        "kota baglaminda bayat tavan sayisi var (guncel tavan pencerede "
        f"gecmiyor, {tavan} beklenirdi): " + " | ".join(bulunan))


def test_kota_TAVANI_KODDA_SABIT_YAZILMAZ():
    """>>> KOR NOKTA KAPATILDI (2026-09-01, bayat iddia taramasi).

    Yukaridaki yasak YALNIZ "odds api" gecen 3 satirlik pencereleri tarar
    (bkz. _kota_pencereleri) — cunku "500" bu depoda HTTP 500 olarak
    onlarca mesru yerde gecer. Ama app.py'nin kota kartinin OLCUM DALI
    saglayiciyi ADIYLA ANMIYORDU, dolayisiyla pencere hic kurulmuyor ve
    yasak o satira UYGULANMIYORDU. Sonuc: `_tavan = 500.0` sabiti orada
    2026-08-24'ten (RELEASE 60aed8d, "hepsi tek kaynaga baglandi, circir
    oldu") 2026-09-01'e kadar SESSIZCE yasadi ve v1 paneli kotayi
    "19.970 / 500" diye gosterip ilerleme cubugunu %100'e kilitledi.

    Bu test metne DEGIL KODA bakar: kota tavani panel.ODDS_API_TAVAN'dan
    OKUNMALI, sayi olarak yazilmamali. Boylece kilit, saglayicinin adinin
    o satirda gecip gecmedigine BAGLI OLMAKTAN cikar.
    """
    import re

    from odds_sim import panel

    tavan = str(panel.ODDS_API_TAVAN)
    ihlal = []
    for ad in ("odds_sim/panel_api.py", "odds_sim/panel.py"):
        p = KOK / ad
        if not p.exists():
            continue
        for i, satir in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if satir.lstrip().startswith("#"):
                continue          # yorumda tarihsel deger anmak SERBEST
            if "ODDS_API_TAVAN" in satir:
                continue          # sabitin KENDI tanimi / dogru kullanimi
            # Yalniz `tavan` / `_tavan` ADININ KENDISINE yapilan sayisal
            # atama. Kapsam BILEREK dar: "tavan" iceren baska adlar
            # (BENZER_ORNEK_TAVAN = 24 gibi) BASKA buyuklukler olcer ve
            # yanlis alarm uretirdi — olculdu.
            # DIKKAT: `\btavan` YAZILMAZ — alt cizgi bir KELIME karakteri
            # oldugu icin `_tavan` icinde sinir YOKTUR ve desen tam da
            # yakalamasi gereken satiri KACIRIR (ilk yazimda oldu ve
            # mutasyon turu gosterdi).
            m = re.search(r"(?:^|[^\w])_?tavan\s*=\s*([0-9][0-9_.]*)",
                          satir, re.I)
            if m and m.group(1).rstrip(".0").replace("_", "") != tavan:
                ihlal.append(f"{ad}:{i}: {satir.strip()[:80]}")
    assert not ihlal, (
        "kota tavani KODDA SABIT yazilmis (panel.ODDS_API_TAVAN'dan "
        "okunmali; metin kilidi saglayici adi gecmeyen satirlari GOREMEZ): "
        + " | ".join(ihlal))



def test_claude_izleme_ligleri_kodla_ayni():
    # izleme ligi katmani (2026-09-05): CLAUDE.md'deki kume kodla ayni olmali
    c = _oku("CLAUDE.md")
    assert "IZLEME_LEAGUES=" + "/".join(sorted(value.IZLEME_LEAGUES)) in c
