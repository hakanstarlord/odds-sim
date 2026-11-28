"""Ikiz eslestirme — ayni gercek macin IKI satirini tek varliga indirir.

NEDEN VAR: bu depoda bir mac iki ayri satir olabilir.

  CANLI satir   source='the-odds-api',  status='settled'|'void'|'scheduled'
                Skoru settle.fetch_scores yazar. `predictions` ve
                `coupon_legs` BU satirin id'sine baglidir. `season` ve
                `xg_h/xg_a` KALICI NULL'dur (xg.py source suzgeci).
  ARSIV satir   source='football-data.co.uk' | 'api-football', status='finished'
                Korner / ilk yari / xG / season BURADA dolu. Tahmin ve
                kupon baglantisi YOK. `match_date` TARIH-ONLY'dir.

Panel "bu sezonun butun maclari"ni gosterdiginde iki satir da ayni evrene
duser; birlestirilmezse kullanici ayni maci iki kez gorur (Y-02 cift sayim
sinifi — bu depo o sinifi defalarca yasadi).

MODUL SAFTIR: `conn` ALMAZ, DB'ye dokunmaz, I/O yapmaz. Gerekce yalniz
test kolayligi degil: panel v2 uclari `PRAGMA query_only=ON` altinda kosar
ve gizli bir yazim ARALIKLI 500 uretir (settle.void_played_audit vakasi —
tohumlanmis test yesil gecer, hata yalniz ilk tespit aninda patlar).

--------------------------------------------------------------------------
SETTLE ILE BILINCLI ASIMETRI — OKUMADAN "DUZELTMEYIN"
--------------------------------------------------------------------------
settle.sync_match_stats de ikiz arar ama kurali GEVSEKTIR: ev sahibi adini
tum adaylara karsi cozer, deplasmani yalnizca KENDISIYLE karsilastirir
(`map_name(away, [ca]) == ca`) ve EDEN ILK ADAYI SECER. Yani coklu adayda
sessizce bir secim yapar.

Buradaki kural KATIDIR (fail-closed): iki ad da cozulecek, eslesme TEKIL
olacak; coklu aday = belirsizlik = eslesme YOK.

Asimetri bu turda BILEREK korundu. settle'i bu module tasimak CANLI
settlement davranisini degistirir ve o ancak karakterizasyon kosumuyla
yapilir (canli DB kopyasinda eski/yeni `(mid -> hc,ac,hthg,htag,htr)`
haritasi ve donen `n` birebir ayni cikmali). Panel tarafinda katilik
BEDAVADIR: gosterilmeyen istatistik yanlis gosterilenden iyidir; settle
tarafinda ayni katilik BILGI KAYBIDIR (korner hic yazilmaz).

--------------------------------------------------------------------------
AD KOPRUSU
--------------------------------------------------------------------------
Yon HER ZAMAN canli -> arsiv: fikstur adlari odds-api evreninden gelir,
model ve tarihsel sayfalar arsiv evrenini kullanir. Kopru teams.map_name'dir
— predict_league / audit_names / panel.fixture_teams ile AYNI cagri.
Koprusuz kullanim bu depoda TEKRAR EDEN hata sinifidir.

Ad evreni cagiran tarafindan LIG BASINA ve SEZONUN TAMAMINDAN kurulur;
kullanicinin tarih filtresine BAGLI DEGILDIR. Gerekce olculdu: dar
pencerede evren kucuk kalir ve difflib yakin olmayan bir ada yapisir
(orn. 'Club Brugge' -> 'Cercle Brugge'). Evren ayrica TEK lig kodundan
kurulur — ust lig + feeder havuzlanirsa Club Brugge / Club Brugge II
feeder golgesi geri doner.
"""

from collections import defaultdict

from . import teams

# Eslestirme gerekceleri. SPA rozet sozcugunu BUNLARDAN turetir (elle
# yazmaz) — "renk/sozcuk tek basina anlam tasimaz" ilkesinin somut hali.
ESLESTI = "eslesti"
ARSIV_KAPALI = "arsiv-kapali"      # ligin bu sezonda HIC arsiv satiri yok
KAYNAK_YOK = "kaynak-yok"          # arsiv acik ama o gun +-1 aday yok
ARSIV_GERIDE = "arsiv-geride"      # arsiv AKIYOR ama bu tarihe gelmedi
ESLESMEDI = "eslesmedi"            # aday var, bu mac tutmadi
COKLU_ADAY = "coklu-aday"          # birden fazla tam eslesme -> belirsiz
COKLU_SAHIP = "coklu-sahip"        # ayni arsiv satirini birden fazla canli
                                   # satir talep etti -> belirsiz (TERS YON)
AD_COZULMEDI = "ad-cozulmedi"      # kopru None dondu (gerekce ayrica tasinir)

# Bu gerekcelerin BIRLESTIRILMEMESI sarttir. Sezon basinda football-data
# yeni sezon dosyalarini GEC acar (belgeli, tekrar eden durum) ve o sirada
# gerekce ARSIV_KAPALI'dir — "ad cozulmedi" demek kullaniciyi var olmayan
# bir ad sorununu aramaya gonderirdi. Bos hucrenin sebebi tek bir "veri yok"
# cumlesine indirgenmez.
#
# ARSIV_GERIDE ayni ailenin UCUNCU uyesidir ve 2026-08-26'da Hakan'in panel
# bildirimiyle acildi (25.08 SP1 Valencia-Real Betis "Eslesmedi" diyordu).
# ARSIV_KAPALI "lig bu sezon hic akmadi", KAYNAK_YOK "o gun +-1 hic aday
# yok", ARSIV_GERIDE ise "arsiv AKIYOR ama bu tarihe HENUZ gelmedi" der.
# Ucu de BEKLEYISTIR (turuncu degil muted) — ESLESMEDI ise gercek bir ad
# sorunudur ve operatoru KOPRUYU incelemeye gonderir. Ayrimi match_twin
# TEK BASINA yapamaz: gerekli olan sey aday listesinde degil, LIGIN ARSIV
# UFKUNDADIR ve o bilgi cagirandadir (bkz. panel.season_results;
# ARSIV_KAPALI de ayni sebeple orada verilir).

# Gun toleransi: arsiv TARIH-ONLY yazar, canli tam ISO (UTC) yazar. 22:00Z
# kickoff'lu bir mac arsivde ertesi gune, 00:30Z'lik bir mac onceki gune
# dusebilir. settle da ayni +-1 gun toleransini kullanir.
GUN_TOLERANSI = 1


def norm_collisions(evren) -> set[str]:
    """Ayni normalize anahtarina inen arsiv adlarinin anahtar kumesi.

    MUHAFIZ N. teams.map_name_explain'in 'normalize' dali sozluk kurar
    (`{normalize(t): t}`), yani cakisan iki ad varsa biri sessizce kaybolur
    ve o dal difflib'den ONCE dondugu icin O-11 marj kurali devreye HIC
    giremez. Gercek vaka (E0): 'Man City' ve 'Man United' -> 'man'.

    Cagiran, gerekce 'normalize' iken anahtari bu kumede olan cevirileri
    REDDEDER. teams.py DEGISTIRILMEDI (bkz. teams.normalize_key docstring).
    """
    gruplar: dict[str, int] = defaultdict(int)
    for ad in evren:
        gruplar[teams.normalize_key(ad)] += 1
    return {n for n, adet in gruplar.items() if adet > 1}


def bridge_names(adlar, evren) -> dict[str, tuple[str | None, str]]:
    """{canli ad: (arsiv adi | None, gerekce)} — ad basina TEK cozum.

    MAC BASINA DEGIL AD BASINA cagrilir. Fark olculdu: bir sezonluk
    kesitte mac-basina cozum 4.126 map_name cagrisi yapiyor, ad-basina
    112 (difflib pahalidir). Ayni hamle O-11 marj kuralini da fiilen
    aktiflestirir: tek maclik aday listesinde `len(close) == 2` yapisal
    olarak ateslenemez, lig capinda evrende ateslenir.

    `evren` LIG BASINA ve SEZONUN TAMAMINDAN gelmeli (modul docstring'i).
    """
    bilinen = sorted(set(evren))            # determinizm: difflib giris sirasi
    cakisan = norm_collisions(bilinen)
    out: dict[str, tuple[str | None, str]] = {}
    for ad in sorted(set(adlar)):
        cozum, gerekce = teams.map_name_explain(ad, bilinen)
        if cozum is not None and gerekce == "normalize" and \
                teams.normalize_key(ad) in cakisan:
            # MUHAFIZ N: cakisan anahtarda hangi adin secildigi sozlugun
            # insa sirasina baglidir — yani KEYFI. Belirsizlikte eslesmeme.
            cozum, gerekce = None, "belirsiz: normalize-cakismasi"
        out[ad] = (cozum, gerekce)
    return out


def match_twin(ev, dep, adaylar) -> tuple[int | None, str]:
    """Adaylar icinde TEKIL tam eslesmeyi bulur (fail-closed).

    `ev`/`dep` KOPRUDEN GECMIS (arsiv evrenindeki) adlardir; `adaylar`
    `(ev, dep)` ikilileri listesidir ve cagiran tarafindan deterministik
    siralanmis olmalidir. Donen indis `adaylar` icine isaret eder.

    Sonuc aday SIRASINA DUYARSIZDIR: tekillik sarti var, "ilk eslesen
    kazanir" YOK. Bu, deterministik siralamanin tek basina yetmedigi
    yerdir — siralama hatayi stabilize eder, tekillik onu ortadan kaldirir.

    DIKKAT: burasi tekilligi YALNIZ "bir canli satira kac arsiv adayi
    uyuyor" yonunde olcer. TERS yon (ayni arsiv satirini birden fazla
    canli satirin talep etmesi) bu fonksiyonun goremeyecegi bir seydir —
    onu cagiran toplu olarak denetler (COKLU_SAHIP).
    """
    # SIRA ONEMLI: aday YOKSA ad cozumunun sonucu ALAKASIZDIR. Ilk yazimda
    # ad kontrolu ondeydi ve sezon basinda (arsiv dosyasi henuz acilmamis,
    # yani evren BOS oldugu icin kopru zaten None doner) tum satirlar
    # "ad-cozulmedi" gerekcesi aliyordu — yerel defterde birebir gorundu.
    if not adaylar:
        return None, KAYNAK_YOK
    if ev is None or dep is None:
        return None, AD_COZULMEDI
    vurus = [i for i, (a_ev, a_dep) in enumerate(adaylar)
             if a_ev == ev and a_dep == dep]
    if len(vurus) == 1:
        return vurus[0], ESLESTI
    if not vurus:
        return None, ESLESMEDI
    return None, COKLU_ADAY


def olasi_ikiz(ev_a: str, dep_a: str, ev_b: str, dep_b: str) -> bool:
    """Eslesmemis iki satir AYNI mac OLABILIR mi? — YALNIZ IPUCU.

    Kullanim: kopru kirildiginda (terfi eden takim, saglayici ad hatasi)
    ayni mac iki satir olarak listede kalir ve kullanici aralarindaki
    iliskiyi goremez. Bu fonksiyon "olasi ikiz" SERHI icindir.

    OTOMATIK BIRLESTIRME YAPMAZ, SAYAC DEGISTIRMEZ. Sinyal ad-token
    kesisimidir; SKOR ESITLIGI BILEREK KULLANILMAZ — olculdu: bir sezonda
    2.063 macin 766'si (%37,1) bir baskasiyla ayni skoru tasiyor ('1-1'
    tek basina 730 kez), yani skor ayirt edici degil, gurultudur.

    SINIR: token kesisiminin yanlis pozitif orani OLCULMEDI. Maliyeti
    kabul edilebilir cunku cikti yalnizca bir serh rozetidir; hicbir sayi
    bu fonksiyondan turemez.
    """
    def _tok(s: str) -> set[str]:
        return {t for t in teams.normalize_key(s).split() if len(t) > 2}

    return bool(_tok(ev_a) & _tok(ev_b)) or bool(_tok(dep_a) & _tok(dep_b))
