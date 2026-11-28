"""Canli model izleme: kaydedilmis tahminler sonuclanan maclarla karsilastirilir.

Backtest'in canli devami — "model sahada da calisiyor mu?" sorusunun kaydi.
Ek olarak CLV (kapanis oran degeri) hesaplanir: kupon ayaginin orani, macin
baslamadan onceki son (kapanis) oranindan yuksekse pozitiftir. Uzun vadede
pozitif CLV, piyasayi yenmenin en guvenilir gostergesidir.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import backtest


def load_settled_predictions(conn, model: str | None = None) -> pd.DataFrame:
    """Sonucu belli olmus maclarin 1X2 tahminleri (mac basina bir satir: pH,pD,pA,ftr).

    model verilmezse her satir kendi liginin ayarli xi etiketiyle filtrelenir
    (lig bazli xi farkli model adlari uretir; sabit ad eski tahminleri okurdu).
    """
    from .model import model_name

    df = pd.read_sql_query(
        """SELECT p.match_id, p.outcome, p.prob, p.model, m.ftr, m.match_date, m.league
           FROM predictions p JOIN matches m ON m.id = p.match_id
           WHERE p.market = '1x2' AND p.fallback = 0
                 AND m.ftr IS NOT NULL AND m.status IN ('settled', 'finished')""",
        conn,
    )
    if df.empty:
        return df
    wanted = df["model"] == df["league"].map(model_name) if model is None \
        else df["model"] == model
    df = df[wanted]
    if df.empty:
        return df
    pivot = df.pivot_table(index=["match_id", "ftr", "match_date", "league"],
                           columns="outcome", values="prob").reset_index()
    pivot = pivot.rename(columns={"H": "pH", "D": "pD", "A": "pA"})
    return pivot.dropna(subset=["pH", "pD", "pA"])


# Kanit defteri IKI DONEMLIDIR (CLAUDE.md 2026-08-14 kaydi; RELEASE 0988094):
# bu andan ONCE acilan auto kuponlar UFUKSUZ akistan geldi (maca medyan 28 /
# azami 36 gun kala) ve CLV'leri YAPISAL olarak iyimser taraftadir — cok
# erken alinan fiyat kapanisi dogal olarak daha cok "yener". Sonrasi
# coupon.MAX_HORIZON_DAYS=3 ufkuyla acilir. Deger, o kayittaki "yeni ufuk
# ilk 09:00 daily kosumunda yururluge girer" aninin UTC karsiligidir.
# KAPI FORMULU DEGISMEZ — bu, 2026-08-14 okuma serhinin ve 8. dis belge
# holdout maddesi ara-yolunun (degerlendirme §3a secenek iii) MEKANIGIDIR;
# yeni-holdout/yeniden-etiketleme karari (secenek i/ii) Hakan'da durur ve
# bu gosterge her secenekle uyumludur (20810/n_distinct emsali).
UFUK_DONUM = "2026-08-14T06:00:00Z"


def clv_report(conn) -> pd.DataFrame:
    """Sonuclanan kupon ayaklari icin CLV: alinan oran / kapanis orani - 1.

    Kapanis referansi: kapanis PENCERESI icindeki (kickoff'a <= 3 saat kala;
    odds_api.CLOSING_WINDOW_HOURS) son cekimde oncelikle PINNACLE fiyati (uzun
    vadeli karliligin asil hakemi keskin burolardir); Pinnacle yoksa o cekimdeki
    en iyi fiyat kullanilir ve satir 'pinnacle' bayragiyla ayirt edilir.

    Pencere disi cekim kapanis SAYILMAZ (kod inceleme Y-05): kapanis cekimi
    aksarsa referans ayagin alindigi sabah cekimine duserdi; alinan fiyat
    kitaplar-arasi EN IYI oldugundan ayni anin Pinnacle'ina kiyas sistematik
    sahte pozitif CLV uretir. Boyle ayaklar rapora girmez — kapsam orani
    readiness'ta ayrica denetlenir.
    """
    from .odds_api import CLOSING_WINDOW_HOURS

    pencere = f"-{CLOSING_WINDOW_HOURS} hours"
    return pd.read_sql_query(
        """SELECT l.id AS leg_id, l.price AS alinan, l.prob, l.result, c.source,
                  c.created_at AS acilis,
                  date(m.match_date) AS mac_gunu,
                  COALESCE(
                    (SELECT o.price FROM odds o
                     WHERE o.match_id = l.match_id AND o.market = l.market
                           AND o.outcome = l.outcome AND o.bookmaker = 'pinnacle'
                           AND o.fetched_at != 'closing'
                           AND datetime(o.fetched_at) >= datetime(m.match_date, :pencere)
                           AND datetime(o.fetched_at) <= datetime(m.match_date)
                     ORDER BY o.fetched_at DESC LIMIT 1),
                    (SELECT MAX(o.price) FROM odds o
                     WHERE o.match_id = l.match_id AND o.market = l.market
                           AND o.outcome = l.outcome AND o.fetched_at != 'closing'
                           AND datetime(o.fetched_at) >= datetime(m.match_date, :pencere)
                           AND datetime(o.fetched_at) <= datetime(m.match_date)
                           AND o.fetched_at = (SELECT MAX(o2.fetched_at) FROM odds o2
                                               WHERE o2.match_id = l.match_id
                                                     AND o2.market = l.market
                                                     AND o2.outcome = l.outcome
                                                     AND o2.fetched_at != 'closing'
                                                     AND datetime(o2.fetched_at) >= datetime(m.match_date, :pencere)
                                                     AND datetime(o2.fetched_at) <= datetime(m.match_date)))
                  ) AS kapanis,
                  EXISTS(SELECT 1 FROM odds o WHERE o.match_id = l.match_id
                         AND o.market = l.market AND o.outcome = l.outcome
                         AND o.bookmaker = 'pinnacle'
                         AND o.fetched_at != 'closing'
                         AND datetime(o.fetched_at) >= datetime(m.match_date, :pencere)
                         AND datetime(o.fetched_at) <= datetime(m.match_date)) AS pinnacle
           FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
                JOIN matches m ON m.id = l.match_id
           WHERE l.result IN ('won', 'lost')""",
        conn, params={"pencere": pencere},
    ).dropna(subset=["kapanis"])


# Canliya gecis esikleri (4. hakem turu): sureye degil ornekleme bagli;
# kisa vadeli ROI bilerek karar girdisi DEGILDIR.
# CLV karar kapisi v1.6.5'te (2026-07-24, 2. bagimsiz degerlendirici +
# kullanici karari) beat rate'ten ORT. LOG CLV ALT GUVEN SINIRINA cevrildi:
# beat rate buyuklugu atar — cok kucuk arti + az buyuk eksi profilini
# (or. %60 ayakta +%1, %40'ta -%2.5 -> beat %60 ama ort. CLV -%0.4)
# gecirirdi. Karar kagit defter BOSKEN verildi ve donduruldu; beat rate
# panelde/raporda BILGI metrigi olarak kalir (CLV_BEAT_INFO cizgisi).
N_TARGET = 300          # sonuclanmis kupon ayagi
CLV_BEAT_INFO = 0.60    # beat rate bilgi cizgisi (karar kapisi DEGIL)
CLV_CONF = 0.95         # log CLV guven duzeyi (mac-gunu kumeli alt sinir > 0)
# CLV yeterlilik on-sartlari (kod inceleme Y-05; 2026-07-24, defter BOSKEN
# eklendi — v1.6.5 formulu AYNEN durur, bunlar olcumun gecerlilik tabanidir
# ve yalnizca SIKILASTIRIR):
CLV_MIN_DAYS = 10       # asgari mac-gunu kumesi: df>=9 ile t-araligi oturur;
                        # 2-4 gunluk seri "sansli hafta"yla kapi acamaz
CLV_MIN_COVERAGE = 0.8  # gercek-kapanisli ayak / sonuclanmis auto ayak;
                        # dusuk kapsam = kapanis cekimi aksamis demektir,
                        # kalan orneklem temsili sayilmaz
LOGLOSS_BAND = (0.97, 1.01)  # rolling backtest 1X2 model log-loss araligi
MIN_LOGLOSS_N = 30      # daha azinda log-loss gurultudur (monitor notu)


def clv_gate(clv: pd.DataFrame, conf: float = CLV_CONF) -> dict:
    """Mac-gunu kumeli ortalama log CLV ve alt guven siniri (karar kapisi).

    log CLV = ln(alinan / kapanis); ayni gunun ayaklari korele sayilir
    (ayni lig haftasi / haber soku) — kume-sagliklastirilmis (CR1) standart
    hata gunler uzerinden kurulur. Kapi: alt sinir > 0. Tek mac gunuyle
    aralik kurulamaz; kapi kapali kalir (muhafazakar taraf).
    """
    from scipy.stats import t as t_dist

    # Karisik degerli rapor sozlugu (float | bool | int | None): acik
    # anotasyon olmadan mypy ilk atamalardan `int | bool | None` cikarir
    # ve asagidaki float atamalarini hata sayardi. Ayni kalip settle.report
    # ve roi.variants'ta da uygulanmisti (5. bagimsiz inceleme, H4).
    out: dict[str, Any] = {
        "clv_mean": None, "clv_lo": None, "clv_ok": False, "clv_days": 0}
    if not len(clv):
        return out
    x = np.log(clv["alinan"].to_numpy(float) / clv["kapanis"].to_numpy(float))
    out["clv_mean"] = float(x.mean())
    days = clv["mac_gunu"].to_numpy()
    n_days = len(set(days))
    out["clv_days"] = int(n_days)
    if n_days < 2:
        return out
    n = len(x)
    resid = pd.Series(x - x.mean()).groupby(pd.Series(days)).sum()
    var = float((resid ** 2).sum()) * n_days / (n_days - 1) / n ** 2
    if var <= 0:
        # dejenere sacilim (kume toplamlari ozdes): SE=0 "sonsuz guven"
        # uretir — aralik kurulamamis sayilir, kapi kapali (Y-05)
        return out
    lo = out["clv_mean"] - t_dist.ppf((1 + conf) / 2, n_days - 1) * var ** 0.5
    out["clv_lo"] = float(lo)
    out["clv_ok"] = bool(lo > 0)
    return out


def clv_pinnacle_bilgi(clv: pd.DataFrame) -> dict | None:
    """Pinnacle-referansli alt kumenin AYRI okumasi (BILGI — kapi degil).

    clv_report'un kapanis referansi KARISIMDIR (Pinnacle -> yoksa son
    cekimin en-iyi fiyati) ve clv_gate karisimdan okur; 'pinnacle' bayragi
    kapida suzgec degildir. 8. dis belge (2026-08-20, M1): karisim
    same-book zamanlama etkisi ile line-shopping payini ayirt ettirmez.
    Formul v1.6.5'te DONDURULDU — bu fonksiyon kapiyi DEGISTIRMEZ, ayni
    clv_gate'i yalniz pinnacle==1 alt kumesine uygular ki iki okuma yan
    yana gorunsun (ayrisma line-shopping payinin isaretidir). Yalniz CLI
    monitor'de basilir; panel BILEREK tek olcum gosterir (2026-08-11
    teklestirme karari — ikinci sayi o karari geri acardi).
    """
    if "pinnacle" not in clv.columns or not len(clv):
        return None
    pin = clv[clv["pinnacle"] == 1]
    if not len(pin):
        return None
    bilgi: dict[str, Any] = clv_gate(pin)
    bilgi["n"] = int(len(pin))
    return bilgi


def clv_donem_bilgi(clv: pd.DataFrame) -> dict | None:
    """Iki-donem serhinin CLV yonu (BILGI — kapi degil).

    UFUK_DONUM oncesi acilan kuponlarin CLV'si yapisal olarak iyimserdir;
    bu fonksiyon iki dilimin ortalama log CLV'sini yan yana koyar ki yon
    VARSAYIM degil OLCUM olsun. Iki dilim de doluysa doner; defter tek
    dilime dustugunde (ufuksuz kuyruk eriyince) None doner ve satir
    kendiliginden susar — xg_tazelik'in "fikstur durunca sus" ilkesi.
    """
    if "acilis" not in clv.columns or not len(clv):
        return None
    eski = clv[clv["acilis"] < UFUK_DONUM]
    yeni = clv[clv["acilis"] >= UFUK_DONUM]
    if not len(eski) or not len(yeni):
        return None
    return {
        "eski_n": int(len(eski)),
        "eski_log": float(np.log(eski["alinan"] / eski["kapanis"]).mean()),
        "yeni_n": int(len(yeni)),
        "yeni_log": float(np.log(yeni["alinan"] / yeni["kapanis"]).mean()),
    }


def xg_tazelik(conn) -> list[dict]:
    """Model B girdisinin (xG) lig bazli tazeligi (BILGI — kapi degil).

    8. dis belge (2026-08-20, M3): xg_model.effective_alpha'da TAZELIK
    ekseni yok — xG kaynagi yayini durdurdugunda (sezon basi Understat
    gecikmesi sinifi) Model B eski fitiyle LIVE_XG_ALPHA agirlikla
    konusmaya devam eder. Olcut YAS DEGIL GECIKMEDIR (apifootball_status
    dersi: yas alarmi sessiz donemde yanlis pozitif uretir): ligin son
    xG'sinden SONRA bitmis xG'siz maci varsa sayilir; fikstur durmussa
    (sezon arasi) gosterge kendiliginden susar.

    KOR NOKTASI (2026-08-28'de olculdu, TELAFI EDILDI): bu gostergenin
    evreni ARSIV satirlaridir, yani FD yayini DURDUGUNDA yeni arsiv satiri
    dogmaz, 'eksik' 0 doner ve gosterge YESIL yanar — kesinti sinifinda
    FAIL-OPEN'dir. O ekseni `fd_tazelik` olcer (canli taraftan sayar).
    Bu docstring'i okuyan biri "xG serhi sessiz, demek ki sorun yok"
    cikarimini YAPMAMALI.

    Evren xg.py ile ayni kaynak suzgeci (source != 'the-odds-api' — canli
    fikstur satirinda xG kalici NULL'dur, sayilirsa her mac 'gecikme'
    gorunurdu). Gun kiyasi date() ile: match_date karisik bicimlidir
    (arsiv tarih-only, AF satirlari tam ISO) ve ham string kiyasi ayni
    gunun ISO'lu macini tarih-only son xG'den 'sonra' sayardi.
    """
    from .value import ACTIVE_LEAGUES

    out = []
    for lig in ACTIVE_LEAGUES:
        son_xg, = conn.execute(
            """SELECT MAX(date(match_date)) FROM matches
               WHERE league = ? AND source != 'the-odds-api'
                     AND xg_h IS NOT NULL""", (lig,)).fetchone()
        if son_xg is None:
            eksik, = conn.execute(
                """SELECT COUNT(*) FROM matches
                   WHERE league = ? AND source != 'the-odds-api'
                         AND fthg IS NOT NULL""", (lig,)).fetchone()
        else:
            eksik, = conn.execute(
                """SELECT COUNT(*) FROM matches
                   WHERE league = ? AND source != 'the-odds-api'
                         AND fthg IS NOT NULL AND xg_h IS NULL
                         AND date(match_date) > ?""",
                (lig, son_xg)).fetchone()
        out.append({"lig": lig, "son_xg": son_xg, "eksik": int(eksik or 0)})
    return out


def fd_tazelik(conn, now=None, sezon: str | None = None) -> list[dict]:
    """football-data arsivinin lig bazli GECIKMESI (BILGI — kapi DEGIL).

    NEDEN VAR: FD sezon dosyalari duzenli olarak durur (saglayici haftalik
    parti yayinlar, yeni sezon dosyalarini gec acar) ve durdugunda SESSIZ
    kalir. 2026-08-24 kesintisinin BASLADIGINI Hakan'in ekran goruntusu,
    2026-08-26'da BITTIGINI rutin bir olcum haber verdi — ikisi de gosterge
    degildi. Bedeli olculdu ve GERI ALINAMAZ: 21-26 Agustos arasi I1/SP1
    korner fiyati hic gozlenmeden mac oynandi (oran EFEMERDIR, kickoff
    sonrasi alinamaz).

    SERH (2026-09-03): yukaridaki gerekce TARIHSELDIR ve o gunku dunyaya
    aittir — FD gecikmesi 2026-08-31'e (8a16cce) kadar CEKIMI durduruyordu.
    Kapi AYAK ACMAYA tasindiktan sonra gecikme artik fiyat kaybi DEGIL,
    korner AYAGININ acilamamasi demektir (fiyat cekilir, deftere girer,
    pin defterini besler). Gostergenin degeri ayni sebeple surer, yalniz
    uyardigi zarar sinifi degisti; basilan cumle 2026-09-03'te buna gore
    duzeltildi (print_monitor icindeki nota bkz.).

    OLCUT YAS DEGIL GECIKMEDIR (apifootball_status dersi: yas alarmi sessiz
    donemde yanlis pozitif uretir) — ama sayac xg_tazelik'ten AYRI bir
    evrenden okunur ve bu KASITLIDIR. xg_tazelik'in evreni ARSIV
    satirlaridir (source != 'the-odds-api'); FD yayini durdugunda yeni
    arsiv satiri DOGMAZ, dolayisiyla onun 'eksik' sayaci 0 doner ve
    gosterge YESIL yanar — yani tam da olcmesi gereken arizada FAIL-OPEN.
    Burada 'bekleyen' CANLI taraftan sayilir (odds-api satirlari kesinti
    boyunca akmaya devam eder), yani kesinti uzadikca sayac BUYUR.

    'bekleyen' = arsivin kapsamadigi, OYNANMIS mac sayisi. Fikstur durursa
    (sezon arasi/milli ara) yeni sonuclanmis mac dogmaz ve gosterge
    kendiliginden susar — xg_tazelik'in "fikstur durunca sus" ilkesi burada
    da gecerlidir.
    """
    from . import football_data_uk, zaman
    from .value import ACTIVE_LEAGUES

    now = now or datetime.now(timezone.utc)
    # SEZON KODU `now`DAN TURER — DUVAR SAATINDEN DEGIL. Ilk yazimda
    # `latest_season_code()` cagriliyordu ve `now` enjeksiyonu YARIMDI:
    # gecikme enjekte edilen andan, pencere duvar saatinden geliyordu.
    # Sonucu belgeli "test zaman bombasi" sinifiydi (2026-08-16 dersi) —
    # sabit fiksturlu testler 2027-08-01'de kendiliginden kirilacakti.
    #
    # KONVANSIYON `zaman.sezon_kodu`DUR, football_data_uk'nunki DEGIL:
    # ikisi TEMMUZ'da ayrisir (fd AGUSTOS'tan, zaman TEMMUZ'dan sayar) ve
    # pencere zaten `zaman`dan geliyor. Karisik kullanim gostergeyi TEMMUZ
    # BOYUNCA KOR ediyordu: kod '2526' -> pencere 2025-07..2026-07 -> o ay
    # oynanan maclar yapisal olarak sayilmiyordu; yani gosterge tam da
    # elestirdigi fail-open kusurunu tasiyordu. Ayrica panel.season_results
    # de `zaman.sezon_kodu` kullanir — iki yuzey ayni sezonu konusur.
    #
    # TEMMUZ'da `arsiv_ufku(lig, '2728')` None doner ve bu DOGRUDUR: FD
    # satirlarini store_season kendi kodlamasiyla damgalar, yani yeni sezon
    # dosyasi agustosa kadar '2728' damgasi almaz — "dosya HIC acilmadi"
    # dali tam olarak dogru cevaptir. Agustos-Haziran arasi iki kodlama
    # AYNIDIR, yani davranis 11 ay boyunca degismez.
    kod = sezon or zaman.sezon_kodu(now.astimezone(zaman.LOCAL_TZ).date())
    alt, ust = zaman.sezon_penceresi(kod)

    out = []
    for lig in ACTIVE_LEAGUES:
        fd_son = football_data_uk.arsiv_ufku(conn, lig, kod)
        if fd_son is None:
            # FD verisi bu sezon HIC ulasmadi (dosya acilmadi — ya da
            # acildi ama kart parmak izi bos; arsiv_ufku 2026-08-29'dan
            # beri etiketi degil VERIYI olcer): kapsanmayan mac = sezonun
            # oynanmis TUM maclari (canli satirin `season`'i NULL'dur —
            # settle sezon yazmaz — o yuzden pencere TARIHTEN kurulur).
            bekleyen, = conn.execute(
                """SELECT COUNT(*) FROM matches
                   WHERE league = ? AND source = 'the-odds-api'
                         AND ftr IS NOT NULL
                         AND date(match_date) >= ? AND date(match_date) < ?""",
                (lig, alt, ust)).fetchone()
        else:
            bekleyen, = conn.execute(
                """SELECT COUNT(*) FROM matches
                   WHERE league = ? AND source = 'the-odds-api'
                         AND ftr IS NOT NULL
                         AND date(match_date) > date(?)
                         AND date(match_date) < ?""",
                (lig, fd_son, ust)).fetchone()
        out.append({"lig": lig, "fd_son": fd_son,
                    "gecikme_saat": football_data_uk.arsiv_gecikmesi(fd_son, now),
                    "bekleyen": int(bekleyen or 0)})
    return out


# --- DAILY TAMAMLANMA DAMGASI (P-09, 7. bagimsiz inceleme 2026-08-18; kapandi
# 2026-09-03). Raporun "Telegram de calismaz" yarisi yanlisti ama kesin hali
# gecerliydi: cli.py'nin ORTASINDA patlayan bir kosumda oranlar da tahminler
# de TAZE kalir ve panelin tazelik cipi YESIL yanar — settlement/kupon/
# monitor adimlarinin kosmadigini hicbir gosterge soylemezdi. Damga rutinin
# SON ifadesidir (cmd_daily; AST kilidi tests/test_daily_tamam.py): ondan
# once patlayan her kosum damgayi ilerletmez. Esik 26 saat: daily gunde bir,
# sabit saatte kosar; 24 saat + 2 saat pay. Kapi degil, gosterge.
DAILY_TAMAM_META = "daily_tamamlandi"
DAILY_TAMAM_STALE_HOURS = 26


def daily_tamamlandi_yaz(conn, now=None) -> str:
    """cmd_daily'nin son adimi: tamamlanma damgasini meta'ya yazar (commit
    set_meta icinde). Dondurdugu deger yazilan ISO damgadir."""
    from . import db, zaman

    damga = (zaman.utc_now_iso() if now is None
             else now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    db.set_meta(conn, DAILY_TAMAM_META, damga)
    return damga


def daily_tamamlanma(conn, now=None) -> dict:
    """{'damga', 'yas_saat', 'gecikti'} — damga yoksa hepsi None/False."""
    from . import db

    damga = db.get_meta(conn, DAILY_TAMAM_META)
    if not damga:
        return {"damga": None, "yas_saat": None, "gecikti": False}
    try:
        t = datetime.fromisoformat(str(damga).replace("Z", "+00:00"))
    except ValueError:
        return {"damga": str(damga), "yas_saat": None, "gecikti": True}
    now = now or datetime.now(timezone.utc)
    yas = (now - t).total_seconds() / 3600.0
    return {"damga": str(damga), "yas_saat": float(yas),
            "gecikti": bool(yas > DAILY_TAMAM_STALE_HOURS)}


def readiness(conn) -> dict:
    """Canliya gecis sayaci: uc kapinin guncel durumu.

    N ve CLV kapilari YALNIZCA otomatik (source='auto') ayaklari sayar:
    kanit defteri modelin kilitli akisidir; elle acilan kuponlar (yangin
    merdiveni) karar sayacina karismaz — insan secimi cohort'u kirletir
    (2. bagimsiz degerlendirici bulgusu, 2026-07-24). Manuel ayak sayisi
    bilgi olarak n_manual alaninda dondurulur.

    CLV kapisi: mac-gunu kumeli ort. log CLV %95 alt siniri > 0 (clv_gate;
    v1.6.5 karari). clv_beat alani BILGIDIR, karara girmez. Yeterlilik
    on-sartlari (Y-05, sezon oncesi eklendi): istatistik pozitif olsa da
    kapsam (clv_n / n) >= CLV_MIN_COVERAGE ve mac-gunu >= CLV_MIN_DAYS
    dolmadan kapi acilmaz — 300 ayagin kucuk bir alt kumesi kapi acamaz.

    log-loss kapisi ust sinira bakar (<= 1.01): amac bozulmayi yakalamak;
    kucuk orneklemde bandin altina sarkmak sans olabilir, engel degildir.
    """
    n_settled, n_manual = conn.execute(
        """SELECT SUM(c.source = 'auto'), SUM(c.source != 'auto')
           FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
           WHERE l.result IN ('won','lost')""").fetchone()
    n_settled, n_manual = int(n_settled or 0), int(n_manual or 0)
    # 8. dis belge (2026-08-20, M4) — 20810 okuma serhinin MEKANIGI: ayni
    # maca birden fazla sonuclanmis auto ayak dusmusse (cift-maruziyet
    # kacagi; canli emsal mac 20810 -> kupon #25 + #33) N sisiktir ve ayni
    # olay CLV gun kumesinde asiri agirlikli olur. Karar esigi okunurken
    # AYRIK MAC esas alinir. ready HESABI DEGISMEDI — gosterge, kapi degil.
    n_distinct = int(conn.execute(
        """SELECT COUNT(DISTINCT l.match_id)
           FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
           WHERE l.result IN ('won','lost') AND c.source = 'auto'"""
    ).fetchone()[0] or 0)
    # Iki-donem serhinin sayaci (UFUK_DONUM yorumu): N'in kaci ufuksuz
    # donemin kuponlarindan geliyor — N>=300 okunurken dilimler ayri
    # degerlendirilir. ready HESABI DEGISMEDI.
    n_ufuksuz = int(conn.execute(
        """SELECT COUNT(*)
           FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
           WHERE l.result IN ('won','lost') AND c.source = 'auto'
                 AND c.created_at < ?""", (UFUK_DONUM,)).fetchone()[0] or 0)
    # market bilesimi (bilgi; 3. dis inceleme): log-loss kapisi 1X2
    # vekilidir — akis agirlikla alt/ust ise karar aninda market kirilimi
    # kontrol edilir (lig bilesimi kuralinin market karsiligi)
    markets = {m: int(k) for m, k in conn.execute(
        """SELECT l.market, COUNT(*) FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           WHERE l.result IN ('won','lost') AND c.source = 'auto'
           GROUP BY l.market""").fetchall()}
    # MARKET BAZLI PERFORMANS (7. inceleme acik kalemi; 2026-09-03): log-loss
    # kapisi 1X2 VEKILIDIR ve vekil ters yonlu olabilir (olculdu: I1'de
    # totals LL bozulurken 1X2 LL iyilesiyordu); korner icin vekil tumden
    # ilgisiz. `markets` sozlugunun TIPI DEGISTIRILMEZ (panel_api int(v)
    # okur — tip degisikligi canli paneli dusururdu); AYRI anahtar. Duz
    # (birim pay) ROI ayak fiyatindan: won -> price-1, lost -> -1. BILGI —
    # 'ready' hesabina girmez.
    market_perf = {}
    for m, n, won, pnl in conn.execute(
            """SELECT l.market, COUNT(*), SUM(l.result = 'won'),
                      SUM(CASE WHEN l.result = 'won' THEN l.price - 1
                               ELSE -1.0 END)
               FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
               WHERE l.result IN ('won','lost') AND c.source = 'auto'
               GROUP BY l.market""").fetchall():
        market_perf[str(m)] = {"n": int(n), "won": int(won or 0),
                               "roi_flat": float(pnl or 0.0) / int(n)}
    # Karisik degerli kapi sozlugu (int | float | bool | dict | tuple | None):
    # acik anotasyon olmadan mypy `object` cikarir ve asagidaki bolme/
    # karsilastirmalari (clv_cov, clv_days, logloss) hata sayardi.
    out: dict[str, Any] = {
           "n": n_settled, "n_target": N_TARGET, "n_ok": n_settled >= N_TARGET,
           "n_manual": n_manual, "n_distinct": n_distinct,
           "n_ufuksuz": n_ufuksuz, "markets": markets,
           "market_perf": market_perf,
           "clv_beat": None, "clv_n": 0, "clv_beat_info": CLV_BEAT_INFO,
           "clv_mean": None, "clv_lo": None, "clv_ok": False,
           "clv_days": 0, "clv_cov": None,
           "clv_days_min": CLV_MIN_DAYS, "clv_cov_min": CLV_MIN_COVERAGE,
           "logloss": None, "logloss_n": 0, "band": LOGLOSS_BAND,
           "logloss_ok": False}
    clv = clv_report(conn)
    clv = clv[clv["source"] == "auto"]
    if len(clv):
        pct = clv["alinan"] / clv["kapanis"] - 1
        out["clv_beat"] = float((pct > 0).mean())
        out["clv_n"] = int(len(clv))
        out.update(clv_gate(clv))
    out["clv_cov"] = out["clv_n"] / n_settled if n_settled else None
    # Yeterlilik on-sartlari (Y-05): alt sinir pozitif olsa bile kapsam ve
    # gun tabani dolmadan kapi acilmaz — pencere filtresi (clv_report) sahte
    # pozitif sabah-referansini zaten dislar, buradaki sart kalan orneklemin
    # kanit defterini temsil ettigini garanti eder.
    if out["clv_ok"]:
        out["clv_ok"] = (out["clv_days"] >= CLV_MIN_DAYS
                         and (out["clv_cov"] or 0.0) >= CLV_MIN_COVERAGE)
    live = load_settled_predictions(conn)
    out["logloss_n"] = int(len(live))
    if len(live) >= MIN_LOGLOSS_N:
        m = backtest.evaluate(live)
        out["logloss"] = float(m["log_loss"])
        out["logloss_ok"] = out["logloss"] <= LOGLOSS_BAND[1]
    # H2 (5. bagimsiz inceleme): N sayaci "sonuclanan otomatik ayak"tir ve
    # sonuc SKORDAN turer — skoru ikinci kaynakca CELISILEN ayaklar da
    # sessizce bu sayiya giriyordu. Skor geriye donuk duzeltilmez (belgeli
    # karar), ama kapi okunurken celiskili ayak sayisi GORUNMEK zorunda:
    # N>=300'un icinde kac tartismali sonuc var, karar aninda bilinmelidir.
    # ready HESABI DEGISMEDI — bu bir serhtir, dorduncu kapi degil.
    from . import settle as _settle
    out["n_conflict"] = int(conn.execute(
        """SELECT COUNT(*) FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
           WHERE l.result IN ('won','lost') AND c.source = 'auto'
                 AND l.match_id IN (SELECT match_id FROM status_log
                                    WHERE new_status = 'score-late-conflict')"""
    ).fetchone()[0] or 0)
    out["conflict_matches"] = len(_settle.conflicted_matches(conn))
    out["ready"] = out["n_ok"] and out["clv_ok"] and out["logloss_ok"]
    return out


BACKUP_STALE_HOURS = 48  # off-host yedek damgasi bundan eskiyse UYARI (OPS-01)

# Haftalik `odds-backup prune` her kosumda `restic check` yapar ve sonucu
# data/backup_check.json'a damgalar. Cron kadansi HAFTALIK (Pazar 10:10),
# yani 10 gun = bir kacirilmis kosuma tolerans + gecikme payi. Damga
# BACKUP_STALE_HOURS'un kardesi ama AYRI eksen: o "yedek ALINIYOR mu",
# bu "alinan yedek OKUNABILIR mi" sorusudur ve ikisi bagimsiz bozulur.
BACKUP_CHECK_STALE_DAYS = 10

# ileri_donem_sinav_protokolu'nun (2026-07-25, DONDURULMUS) zorunlu
# gerceklesen-fiyat bacaginin esiginin AYNASIDIR:
# arastirma/ileri_donem_sinavi.GERCEKLESEN_MIN_KAPSAM. Iki deger
# tests/test_monitor_gostergeler.py ile kilitli — protokol dondurulmustur,
# yani ayrisirlarsa YANLIS OLAN BURASIDIR.
KAPSAM_MIN = 0.80


def icra_kapsami(conn) -> dict:
    """Sonuclanmis otomatik ayaklarin kacinda icra (Nesine) fiyati olculdu.

    NEDEN VAR: dondurulmus ileri donem sinavinin gerceklesen-fiyat bacagi
    ZORUNLUDUR ve kapsam esigin altindaysa betik `aday_sinavi`'ye HIC
    girmeden "SONUC: incomplete" basip doner. O olcum yalniz SINAV ANINDA
    yapiliyordu; kapsam ise SUREKLI birikir ve GERIYE DOLDURULAMAZ — bir
    ayak yalniz kuponu 'open' iken fiyatlanabilir (nesine.quote_open_legs
    sorgusu: c.status='open' AND l.result IS NULL AND q.id IS NULL), yani
    olculmeden sonuclanan ayagin o gunku Nesine fiyati EFEMERDIR.

    >>> BU BIR VEKILDIR, SINAVIN OLCTUGU BUYUKLUK DEGILDIR. Sinavin evreni
    `roi.apply_gates(kayit)` ile suzulmus BACKTEST akisidir (holdout
    dilimi, ACTIVE_LEAGUES) ve eslesme (match_id, market, outcome)
    uzerinden yapilir; buradaki evren CANLI kupon ayaklaridir. Iki
    populasyon AYRIDIR ve ozdes cikmalari beklenmez. Ad da bilerek farkli
    ("icra kapsami" vs "gerceklesen fiyat kapsami") — bu depoda ayni ada
    iki olcum vermek yerlesik bir hatadir (2026-08-11 CLV tekleştirmesi).
    Vekil yine de is gorur: toplayici tumden bozulursa BURADA gorunur.

    Void ayaklar disarida: bahis iade edilir, icra fiyatinin karsiligi yok.
    """
    n, olculen = conn.execute(
        """SELECT COUNT(*),
                  COALESCE(SUM(CASE WHEN EXISTS(
                      SELECT 1 FROM platform_quotes q WHERE q.leg_id = l.id)
                  THEN 1 ELSE 0 END), 0)
           FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
           WHERE c.source = 'auto' AND l.result IS NOT NULL
                 AND l.result != 'void'"""
    ).fetchone()
    n, olculen = int(n or 0), int(olculen or 0)
    kapsam = (olculen / n) if n else None
    return {"n": n, "olculen": olculen, "kapsam": kapsam,
            "esik": KAPSAM_MIN,
            "yeterli": (kapsam >= KAPSAM_MIN) if kapsam is not None else None}


def backup_check_status(path) -> dict:
    """restic depo butunluk kontrolunun damgasi.

    backup_status'un kardesi ve AYNI fail-safe kalibi: dosya yoksa
    kurulum-bekliyor (gurultu yok), bozuk damga SONSUZ yas sayilir.
    Ayrildiklari yer sorulari: gunluk `restic backup` YAZMA yolunu sinar,
    haftalik `restic check` OKUMA yolunu — prune'un repack'i sirasinda
    olusan pack/indeks hasarini yazma yolu GORMEZ ve gunluk yedek yesil
    gorunmeye devam eder. Bu gosterge tam o sessiz dali kapatir.
    """
    p = Path(path)
    if not p.is_file():
        return {"var": False, "yas_gun": None, "damga": None, "durum": None}
    try:
        durum = json.loads(p.read_text(encoding="utf-8"))
        damga = str(durum["last_run_utc"])
        dt = (datetime.strptime(damga, "%Y-%m-%dT%H:%M:%SZ")
              .replace(tzinfo=timezone.utc))
    except Exception:
        return {"var": True, "yas_gun": float("inf"), "damga": "BOZUK",
                "durum": None}
    yas = (datetime.now(timezone.utc) - dt).total_seconds() / 86400
    return {"var": True, "yas_gun": yas, "damga": damga,
            "durum": str(durum.get("durum")) if durum.get("durum") else None}


def apifootball_status(conn, now=None) -> dict:
    """API-Football saglik ozeti (Codex bulgu 5).

    'hata_taze': son HATA damgasi son BASARI damgasindan yeni mi — alarmin
    tek olcutu budur. Damga yasi bilgi amaclidir: backlog bosken AF'ye hic
    istek gitmez, yaslanma mesrudur ve yas uzerinden alarm yanlis pozitif
    uretir (odds-api'nin kota sayacindan farki: orada her gun istek var)."""
    from . import db as db_mod
    from . import xg as xg_mod

    ok = db_mod.get_meta(conn, xg_mod.AF_OK_META)
    hata = db_mod.get_meta(conn, xg_mod.AF_HATA_META)
    bayraklar = conn.execute(
        "SELECT key, value FROM meta WHERE key LIKE 'xg_af_yok_%' ORDER BY key"
    ).fetchall()
    yas = None
    if ok:
        try:
            t = datetime.strptime(ok, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc)
            yas = ((now or datetime.now(timezone.utc)) - t).total_seconds() / 3600
        except ValueError:
            yas = None
    # hata damgasi "<ISO> <mesaj>" bicimindedir; karsilastirma ISO onekiyle.
    # ESITLIKTE HATA KAZANIR (>=): damgalar saniye cozunurluklu, ayni saniyede
    # hem basari hem hata yazilabilir (Y-10 ligleri pes pese sorar; xg yolu
    # /fixtures basarisindan hemen sonra istatistikte patlayabilir) ve o halde
    # hangisinin SON oldugu bilinemez. Projenin "sessiz basarisizlik
    # BAGIRMALI" ilkesi geregi belirsizlikte alarm tarafina duseriz —
    # ters kural (basari kazanir) gercek arizayi yutardi.
    hata_taze = bool(hata) and (not ok or hata.split(" ", 1)[0] >= ok)
    return {"ok": ok, "hata": hata, "hata_taze": hata_taze,
            "yas_saat": yas, "bayraklar": bayraklar}


def backup_status(path) -> dict:
    """Off-host yedek damgasinin durumu (OPS-01).

    deploy/bin/odds-backup her BASARILI kosumda data/backup_state.json'a UTC
    damga yazar; sessiz basarisizligin panzehiri damganin yasini BAGIMSIZ bir
    gozun okumasidir. Dosya yoksa kurulum-bekliyor durumu doner (uyari degil,
    OPS-01 kurulana kadar gurultu yok); bozuk/parse edilemeyen damga sonsuz
    yas sayilir — bozuk damga bayat damgadan daha az suphe cekmemeli.

    ESCROW: HMAC anahtarinin sunucu DISI escrow durumu (2026-08-18). Damga
    'escrow' alanini tasir: tamam / yok / uyusmuyor / anahtar-okunamadi.
    Denetim zinciri yedeklenip anahtar escrow edilmemisse zincir geri
    yuklenebilir ama DOGRULANAMAZ — eski damgalarda alan hic yoktur, o
    durumda None doner (bilinmiyor; uyari uretmez).
    """
    p = Path(path)
    if not p.is_file():
        return {"var": False, "yas_saat": None, "damga": None, "escrow": None}
    try:
        durum = json.loads(p.read_text(encoding="utf-8"))
        damga = str(durum["last_ok_utc"])
        dt = (datetime.strptime(damga, "%Y-%m-%dT%H:%M:%SZ")
              .replace(tzinfo=timezone.utc))
    except Exception:
        return {"var": True, "yas_saat": float("inf"), "damga": "BOZUK",
                "escrow": None}
    yas = (datetime.now(timezone.utc) - dt).total_seconds() / 3600
    escrow = durum.get("escrow")
    return {"var": True, "yas_saat": yas, "damga": damga,
            "escrow": str(escrow) if escrow is not None else None}


def print_monitor(conn) -> None:
    results = load_settled_predictions(conn)
    print("\n=== Canli model izleme ===")
    if len(results) < 10:
        print(f"  Henuz yeterli sonuclanmis tahmin yok ({len(results)} mac; "
              f"anlamli rapor icin ~30+ gerekir).")
    else:
        m = backtest.evaluate(results)
        print(f"  {m['n']} sonuclanmis mac uzerinde:")
        print(f"  log-loss : model {m['log_loss']:.4f}  |  frekans bazi "
              f"(ex-post) {m['baseline_log_loss']:.4f}  (backtest ~0.97-1.01 idi)")
        print(f"  isabet   : {m['accuracy']:.1%}")
        print("  Kalibrasyon:")
        for r in backtest.calibration_table(results).itertuples():
            print(f"    {r.aralik:>9s}  tahmin {r.tahmin_ort:.3f}  "
                  f"gerceklesen {r.gerceklesen:.3f}  (n={r.adet})")

    # Canliya gecis esigi: sureye degil orneklem buyuklugune baglidir
    # (4. hakem turu; CLV formulasyonu v1.6.5): N >= 300 otomatik ayak VE
    # ort. log CLV alt siniri > 0 VE log-loss bandinda. Kisa vadeli ROI
    # karar girdisi DEGILDIR.
    hz = readiness(conn)
    print(f"\n  Sonuclanan otomatik ayak: {hz['n']}/{hz['n_target']}"
          + (f" ({hz['n_manual']} manuel haric)" if hz["n_manual"] else "")
          + " — canliya gecis esigi: N>=300 VE ort. log CLV alt siniri > 0 "
            "VE log-loss bandinda")
    if hz["n"] != hz["n_distinct"]:
        print(f"  SERH — cift maruziyet: {hz['n']} ayak {hz['n_distinct']} "
              "AYRIK maca dagiliyor; N okunurken ayrik mac esastir (20810 "
              "kaydi, 2026-08-15) ve ayni olay CLV gun kumesinde asiri "
              "agirliklidir")
    if hz["n_ufuksuz"] and hz["n"]:
        print(f"  SERH — kanit defteri IKI DONEMLI: {hz['n']} ayagin "
              f"{hz['n_ufuksuz']}'i (%{100 * hz['n_ufuksuz'] / hz['n']:.0f}) "
              "2026-08-14 oncesi UFUKSUZ akistan (maca medyan 28 gun kala "
              "acilan kuponlar; CLV'leri yapisal olarak iyimser tarafta) — "
              "N>=300 okunurken dilimler ayri degerlendirilir")
    if hz["clv_mean"] is not None:
        lo = (f"{hz['clv_lo']:+.2%}" if hz["clv_lo"] is not None
              else "aralik kurulamadi (gun sayisi/sacilim yetersiz)")
        print(f"  Karar kapisi CLV (auto): ortalama log {hz['clv_mean']:+.2%} "
              f"| %95 alt sinir {lo} | kapi "
              f"{'ACIK' if hz['clv_ok'] else 'kapali'}")
        print(f"  CLV yeterlilik (Y-05): kapanis kapsami "
              f"%{100 * (hz['clv_cov'] or 0):.0f} (esik "
              f"%{100 * hz['clv_cov_min']:.0f}) | {hz['clv_days']} mac gunu "
              f"(esik {hz['clv_days_min']}) — gercek kapanis, kickoff'a <=3 "
              "saat penceresindeki son cekimdir")
        # 8. dis belge M1: kapinin okudugu karisik referansin yaninda
        # Pinnacle-only alt kume de gorunur (bilgi; formul degismedi).
        _clv_auto = clv_report(conn)
        pin = clv_pinnacle_bilgi(_clv_auto[_clv_auto["source"] == "auto"])
        if pin is not None:
            lo_p = (f"{pin['clv_lo']:+.2%}" if pin["clv_lo"] is not None
                    else "aralik kurulamadi")
            print(f"  (bilgi) Pinnacle-only CLV: {pin['n']} ayak | ortalama "
                  f"log {pin['clv_mean']:+.2%} | %95 alt sinir {lo_p} — kapi "
                  "KARISIK referanstan okur (Pinnacle yoksa son cekim "
                  "en-iyisi; formul v1.6.5'te donduruldu), ayrisma "
                  "line-shopping payini gosterir")
        don = clv_donem_bilgi(_clv_auto[_clv_auto["source"] == "auto"])
        if don is not None:
            print(f"  (bilgi) CLV donem kirilimi (ufuk serhi 2026-08-14): "
                  f"ufuksuz {don['eski_n']} ayak ort log "
                  f"{don['eski_log']:+.2%} | ufuklu {don['yeni_n']} ayak "
                  f"{don['yeni_log']:+.2%} — eski dilim yapisal iyimser, "
                  "kapi karisik okumaya devam eder (formul donmus)")
    if hz["markets"]:
        kir = " · ".join(f"{m} {k}" for m, k in sorted(hz["markets"].items()))
        print(f"  Kanit bilesimi (market): {kir} — log-loss kapisi 1X2 "
              "vekilidir; karar aninda market kirilimi kontrol edilir")
    if hz.get("market_perf"):
        perf = " · ".join(
            f"{m} n={v['n']} isabet {v['won']}/{v['n']} duz ROI {v['roi_flat']:+.1%}"
            for m, v in sorted(hz["market_perf"].items()))
        print(f"  Market performansi (bilgi; ayak fiyatindan duz ROI): {perf}")
    # KANIT ESIKLERI PANOSU (2026-09-03): bekleyen on-kayitli esiklerin
    # tamami tek listede — N, CLV on-sartlari, log-loss, golge defter tavan
    # sinifi, korner protokolu, LOO ve alternate totals defterleri. KAPI
    # DEGIL, sayac (esikler.py modul ilkeleri). Pano rutini kesmez ama
    # susmaz (denetim defteri raporuyla ayni kalip).
    from . import esikler
    try:
        print(esikler.metin_tablosu(esikler.kanit_esikleri(conn, hz=hz)))
    except Exception as e:  # pano cmd_daily icinde kosar; patlarsa rutin dusmesin
        print(f"\n  (kanit esikleri panosu alinamadi: {e})")
    # Icra fiyati kapsami: sinavin ZORUNLU bacaginin ileriye donuk VEKILI.
    # Geriye doldurulamaz (ayak yalniz kupon 'open' iken fiyatlanabilir),
    # o yuzden sinav gunu degil BUGUN gorunmeli.
    ik = icra_kapsami(conn)
    if ik["n"]:
        print(f"  Icra fiyati kapsami (VEKIL): {ik['olculen']}/{ik['n']} "
              f"sonuclanmis auto ayakta Nesine olcumu var "
              f"(%{100 * (ik['kapsam'] or 0):.0f}"
              f"{'' if ik['yeterli'] else ' — ESIK ALTI'}, sinav esigi "
              f"%{100 * ik['esik']:.0f})")
        if not ik["yeterli"]:
            print("    UYARI: dondurulmus ileri donem sinavinin gerceklesen-"
                  "fiyat bacagi ZORUNLUDUR; kapsam esigin altinda kalirsa "
                  "sinav 'incomplete' doner ve gercek para karari URETILEMEZ. "
                  "Olculmeden sonuclanan ayagin fiyati EFEMERDIR, geri "
                  "doldurulamaz.")
        print("    (VEKIL: sinavin evreni gated BACKTEST akisidir, buradaki "
              "evren CANLI kupon ayaklari — ozdes cikmalari beklenmez)")
    # 8. dis belge M3: xG kaynagi geciktiginde Model B eski fitiyle sabit
    # agirlikla konusur — gecikme burada gorunur (kapi degil, serh).
    # FD arsiv gecikmesi ONCE basilir: korner/kart YALNIZ arsiv ikizinden
    # gelir, yani FD durdugunda asagidaki xG serhi SUSAR (evreni arsiv
    # satirlaridir ve yeni satir dogmaz). Yukari akis once.
    #
    # TETIK IKI EKSENLIDIR ve ikincisi ONLEYICIDIR:
    #   (1) bekleyen > 0      — arsivin kapsamadigi OYNANMIS mac var
    #   (2) korner kapisi SU AN kapali — gecikme tavani asti
    # Yalniz (1) yazilsaydi gosterge, reklamini yaptigi kaybi ONLEYEMEZDI:
    # turlar arasi/milli arada arsiv guncel (bekleyen=0) ama son ARSIVLENEN
    # mactan bu yana 72 saat gecmis olur. [SERH 2026-09-01: bu blok
    # yazildiginda corner_targets o ligi DUSURUYOR ve korner fiyati hic
    # cekilmiyordu; 2026-08-31'de (8a16cce) kapi AYAK ACMAYA tasindi, yani
    # cekim ARTIK YAPILIR ve gostergenin uyardigi kayip FIYAT kaybi degil
    # SONUCLANDIRILAMAZ AYAK riskidir. Gostergenin degeri ayni sebeple
    # surer: kapi hala 72 saate bakar, yalnizca yeri degisti.] O an gosterge sessizdi;
    # ancak mac oynanip bekleyen 1 olunca — yani oran KAYBOLDUKTAN SONRA —
    # konusuyordu. Olculdu (sentetik SP1 milli ara fiksturu): gecikme 273
    # saat, bekleyen 0, corner_targets ligi atliyor, gosterge SESSIZ.
    from .odds_api import KORNER_FD_MAX_GECIKME_SAAT
    from .value import CORNER_VALUE_LEAGUES

    def _kapi_kapali(t) -> bool:
        return (t["lig"] in CORNER_VALUE_LEAGUES
                and t["gecikme_saat"] is not None
                and t["gecikme_saat"] > KORNER_FD_MAX_GECIKME_SAAT)

    fd_geciken = [t for t in fd_tazelik(conn)
                  if t["bekleyen"] or _kapi_kapali(t)]
    if fd_geciken:
        def _gec(t):
            g = t["gecikme_saat"]
            return "cozulemedi" if g is None else f"{g:.0f} saat"

        ozet = " · ".join(
            f"{t['lig']} son FD {t['fd_son'] or 'YOK'} "
            f"({_gec(t)}, +{t['bekleyen']} FD arsivinde olmayan mac)"
            for t in fd_geciken)
        print(f"  SERH — FD arsiv gecikmesi: {ozet}")
        # KOLON BAZINDA DARALTILDI: korner ve kart YALNIZ FD'den gelir;
        # ilk yari ve xG api-football arsiv satirindan da gelebilir, yani
        # "hepsi yalniz burada" demek olculmus davranisla celisirdi.
        print("    (korner ve kart YALNIZ bu arsivden gelir; ilk yari ve xG "
              "api-football satirindan da gelebilir. Dosya ilerleyince "
              "geriye donuk dolar)")
        # Korner cumlesi YALNIZ kesfin gercekten kostugu liglerde basilir —
        # aksi halde E0/F1/B1/T1 gecikmesinde gerceklesemeyecek bir kayip
        # iddia edilir ve operator yanlis yere bakar.
        kapali = [t["lig"] for t in fd_geciken if _kapi_kapali(t)]
        if kapali:
            # METIN 2026-09-03'te DUZELTILDI. Eski hali "korner KESFI SU AN
            # kapali ... korner fiyati cekilmiyor ve kickoff sonrasi
            # ALINAMAZ" diyordu; bu 2026-08-31'de (8a16cce) BAYATLADI ve
            # 2026-09-03 daily'sinde OLCULDU: uyari SP1 icin basildi, ama
            # AYNI kosumda SP1'in korneri CEKILDI (1 mac / 102 oran / 9
            # buro). Yani gosterge operatore var olmayan bir FIYAT kaybi
            # bildiriyordu. Kapali olan sey AYAK ACMADIR; cumle artik
            # corner_targets'in RAPOR satiriyla ayni seyi soyler.
            print(f"    UYARI — korner AYAK ACMA kapisi SU AN kapali: "
                  f"{', '.join(kapali)} "
                  f"(gecikme > {KORNER_FD_MAX_GECIKME_SAAT} saat tavani). "
                  "Korner FIYATI cekilmeye devam eder ve deftere girer; "
                  "kapali olan KUPON AYAGIDIR — ayak hc+ac gelene kadar "
                  "cozulemeyecegi icin save_coupon fail-closed reddeder. "
                  "Arsiv ilerleyince kendiliginden acilir")

    geciken = [t for t in xg_tazelik(conn) if t["eksik"]]
    if geciken:
        from .model import LIVE_XG_ALPHA
        ozet = " · ".join(
            f"{t['lig']} son xG {t['son_xg'] or 'YOK'} (+{t['eksik']} "
            "xG'siz bitmis mac)" for t in geciken)
        print(f"  SERH — xG gecikmesi (Model B girdisi): {ozet}")
        print(f"    (harman agirliginda tazelik ekseni YOK — Model B bu "
              f"maclari gormeden {LIVE_XG_ALPHA} agirlikla konusur; kaynak "
              "yayinlayinca kendiliginden dolar)")
    if hz.get("n_conflict"):
        print(f"  UYARI — celiskili skor (H2): N'in icindeki {hz['n_conflict']} "
              f"otomatik ayak, ikinci kaynakca CELISILEN {hz['conflict_matches']} "
              "macin skorundan turedi. Skor geriye donuk degistirilmez; "
              "duyarlilik icin `report` ciktisindaki 'celiskisiz' satirina bakin")

    # olcum kaybi denetimi (Y-10 karsi-degerlendirme): void ama ikizde
    # sonuclu mac = skor kacirilmis — kupon geri ACILMAZ, yalniz raporlanir
    from .settle import void_played_audit
    kayip = void_played_audit(conn)
    if kayip:
        print(f"\n  UYARI: {len(kayip)} void mac gecmis-veri ikizinde "
              "SONUCLU gorunuyor (olcum kaybi; kupon geri acilmaz):")
        for lg, day, h, a, ftr in kayip[:5]:
            print(f"    {lg} {day}  {h} - {a}  (ikiz sonucu: {ftr})")

    # UCUNCU CAPRAZ-KAYNAK (2026-08-15): `reconcile_status` FT gordugunde
    # skoru yazmaz (Y-10) ama saglayicinin skorunu deftere yazar. O skor
    # sonradan BIZIM yazdigimizla karsilastirilmiyordu — saglayici 2-1
    # deyip biz 3-1 yazsak hicbir sey fark etmezdi. Karsilastirma BEDAVA
    # (veri zaten defterde) ve otomatik DUZELTME YOK: Y-10 geregi skor
    # geriye donuk degistirilmez, yalniz gorunur kilinir.
    from .settle import provider_score_conflicts
    saglayici_celiski = provider_score_conflicts(conn)
    if saglayici_celiski:
        print(f"\n  UYARI: {len(saglayici_celiski)} macta SAGLAYICI SKORU ile "
              "yazdigimiz skor AYRISIYOR (skor degistirilmedi):")
        for _mid, lg, gun, h, a, saglayici, bizim in saglayici_celiski[:5]:
            print(f"    {lg} {gun}  {h} - {a}  saglayici={saglayici} "
                  f"bizim={bizim}")

    # Denetim defteri sagligi. chain_state capa YOKLUGUNU bilincli hosgoruyor
    # (kaza sistemi kilitlemesin) ama sessiz kalmasi kisaltma korumasinin
    # kapandigini gizliyordu — burada GORUNUR olur (2026-08-01 denetimi).
    from . import audit as audit_mod
    try:
        saglik = audit_mod.health()
        if saglik["gunluk_var"]:
            if not saglik["capa_var"]:
                print("\n  UYARI: denetim defteri capasi YOK — kuyruk budama "
                      "korumasi kapali (ilk mutasyonda yeniden kurulur).")
            if str(saglik["zincir"]).startswith("HATA"):
                print(f"\n  UYARI: denetim zinciri: {saglik['zincir']}")
            bozuk = [a for a in saglik["arsivler"] if a["durum"] != "tamam"]
            if bozuk:
                print(f"\n  UYARI: {len(bozuk)} rotasyon arsivi dogrulanamadi: "
                      + ", ".join(f"{a['archive']} ({a['durum']})" for a in bozuk))
    except Exception as e:   # denetim raporu asla monitor'u kesmez — ama susmaz
        print(f"\n  (denetim defteri saglik raporu alinamadi: {e})")

    # Atlanan kosumlar: cron kilit yuzunden atladiginda exit 0 doner ve tek iz
    # stdout olurdu — "bugun daily kosmadi" hicbir yerde gorunmuyordu.
    from . import joblock
    atlanan = joblock.son_atlamalar()
    if atlanan:
        print(f"\n  UYARI: son 7 gunde {len(atlanan)} kosum is kilidi "
              "yuzunden ATLANDI:")
        for damga, ad in atlanan[-5:]:
            print(f"    {damga[:16]}  {ad}")

    # API-Football saglik satiri (Codex bulgu 5): AF, "sessiz basarisizlik
    # BAGIRMALI" kalibinin tek istisnasiydi — plana/kotaya bagli bir arizanin
    # hicbir gostergesi yoktu. Yas tek basina alarm DEGIL (backlog bosken
    # istek gitmez, damga mesru eskir); alarm son DENEMENIN basarisiz
    # olmasindan gelir.
    af = apifootball_status(conn)
    if af["hata_taze"]:
        print(f"\n  UYARI: API-Football son denemesi BASARISIZ: {af['hata']}")
        if af["ok"]:
            print(f"    son basarili istek: {af['ok']}")
    elif af["ok"]:
        print(f"\n  API-Football: son basarili istek {af['ok']}"
              + (f" ({af['yas_saat']:.0f} saat once)"
                 if af["yas_saat"] is not None else ""))
    else:
        print("\n  API-Football: henuz basarili istek damgasi yok.")
    if af["bayraklar"]:
        print(f"    {len(af['bayraklar'])} kalici 'xG yok' sezon bayragi aktif: "
              + ", ".join(k for k, _ in af["bayraklar"][:4])
              + "  (geri alma: fetch-xg --bayragi-sil LIG SEZON)")

    # P-09: rutinin SONUNA kadar kostugunun tek dogrudan kaniti (yukaridaki
    # sabit blogu). cmd_daily bu fonksiyonu damgadan ONCE cagirir, yani daily
    # icinde okunan damga bir onceki kosumundur (~24 saat) — esik 26.
    dt = daily_tamamlanma(conn)
    if dt["damga"] is None:
        print("\n  Daily tamamlanma damgasi: henuz yok (ilk TAM kosumun sonunda "
              "yazilir).")
    elif dt["gecikti"]:
        yas = (f"{dt['yas_saat']:.0f} saat once" if dt["yas_saat"] is not None
               else "cozulemeyen damga")
        print(f"\n  UYARI: son TAMAMLANAN daily {dt['damga']} ({yas}, esik "
              f"{DAILY_TAMAM_STALE_HOURS} saat) — bugunku rutin sonuna kadar "
              "kosmadi ya da atlandi. Tazelik cipi yesil olsa bile settlement/"
              "kupon/monitor adimlari kosmamis olabilir: data/daily.log'a bakin.")
    else:
        print(f"\n  Son tamamlanan daily: {dt['damga']} "
              f"({dt['yas_saat']:.0f} saat once)")

    # Off-host yedek damgasi (OPS-01): sessiz basarisizlik en klasik yedek
    # gunahidir — damga bayatsa yedek ALINMIYOR demektir, burada bagirir.
    yedek = backup_status(Path("data") / "backup_state.json")
    if not yedek["var"]:
        print("\n  Off-host yedek: damga yok (OPS-01 kurulumu bekliyor).")
    elif yedek["yas_saat"] > BACKUP_STALE_HOURS:
        print(f"\n  UYARI: off-host yedek damgasi {yedek['yas_saat']:.0f} "
              f"saatlik (esik {BACKUP_STALE_HOURS}) — son basarili yedek: "
              f"{yedek['damga']}. Sunucuda elle kosum: "
              "sudo -u odds-panel /usr/local/bin/odds-backup; gunluk: "
              "data/backup.log")
    else:
        print(f"\n  Off-host yedek: OK ({yedek['damga']}, "
              f"{yedek['yas_saat']:.0f} saatlik)")
    # HMAC escrow (2026-08-18): denetim zinciri yedege GIRIYOR ama muhur
    # anahtari .env'de ve BILEREK yedeklenmiyor. Anahtar sunucu disinda
    # (parola yoneticisi) degilse host kaybinda zincir geri yuklenir ama
    # DOGRULANAMAZ — yani kanit degerini kaybeder. Sessiz kalmasi, tam da
    # bu maddenin bir kez "yorum duzeltmesi" sanilmasina yol acan sinif.
    # Depo BUTUNLUGU (2026-09-01): gunluk `restic backup` YAZMA yolunu
    # sinar, `restic check` OKUMA yolunu. Ikisi bagimsiz bozulur — haftalik
    # prune'un repack'i pack/indeks hasari uretirse gunluk yedek YESIL
    # gorunmeye devam eder ve hasar bir sonraki ELLE tatbikata kadar sessiz
    # kalir. Bu damgayi `odds-backup prune` yazar.
    kontrol = backup_check_status(Path("data") / "backup_check.json")
    if not kontrol["var"]:
        print("  Yedek butunluk kontrolu: damga yok (ilk `odds-backup prune` "
              "kosumunu bekliyor).")
    elif kontrol["durum"] and kontrol["durum"] != "ok":
        print(f"  UYARI: restic depo butunluk kontrolu BASARISIZ "
              f"({kontrol['durum']}, {kontrol['damga']}) — depo okunamiyor "
              "olabilir ve prune BILEREK atlandi. Sunucuda: "
              "sudo -u odds-panel /usr/local/bin/odds-backup prune")
    elif kontrol["yas_gun"] > BACKUP_CHECK_STALE_DAYS:
        print(f"  UYARI: yedek butunluk kontrolu {kontrol['yas_gun']:.0f} "
              f"gunluk (esik {BACKUP_CHECK_STALE_DAYS}) — haftalik prune "
              f"kosumu atlaniyor olabilir; son kontrol: {kontrol['damga']}")
    else:
        print(f"  Yedek butunluk kontrolu: OK ({kontrol['damga']}, "
              f"{kontrol['yas_gun']:.0f} gunluk)")
    if yedek.get("escrow") and yedek["escrow"] != "tamam":
        print(f"  UYARI: AUDIT_LOG_HMAC_KEY escrow durumu "
              f"'{yedek['escrow']}' — denetim zinciri yedekte ama anahtar "
              "sunucu disinda degil; geri yuklenen zincir DOGRULANAMAZ. "
              "Anahtari parola yoneticisine al ve parmak izini "
              "/etc/odds-backup.escrow'a yaz (odds-backup ciktisi komutu "
              "birebir basar).")

    # Tek-kaynak provenance sayaci: kanit defterine giren ama IKINCI KAYNAKLA
    # dogrulanmamis ayaklar. Kapiyi degistirmez — kararin GIRDISI olarak
    # gorunur (deftere gomulu kalmasi 'durust kapi' ilkesiyle celisiyordu).
    from .settle import single_source_summary
    tek = single_source_summary(conn)
    if any(tek.values()):
        print(f"\n  Capraz-kaynak provenance (son 7 gun): "
              f"{tek['score-single-source']} mac tek kaynakla sonuclandi, "
              f"{tek['score-late-confirmed']} sonradan dogrulandi")
        if tek["score-late-conflict"]:
            print(f"    UYARI: {tek['score-late-conflict']} macta ikinci kaynak "
                  "SONRADAN celisti (skor geriye donuk degistirilmedi)")

    # Y-10 kalici uzlastirma defteri: son 7 gunun durum-gecis kayitlari
    # (zaman-asimi void, saglayici iptal/erteleme, gec-sonuc) — alarm izi
    # artik ucucu stdout degil, tablodan okunur
    defter = conn.execute(
        """SELECT s.detected_at, m.league, m.home_team, m.away_team,
                  s.new_status, s.source, s.reason
           FROM status_log s JOIN matches m ON m.id = s.match_id
           WHERE datetime(s.detected_at) > datetime('now', '-7 days')
           ORDER BY s.detected_at DESC LIMIT 10""").fetchall()
    if defter:
        print(f"\n  Durum uzlastirma defteri (son 7 gun, {len(defter)} kayit):")
        for ts, lg, h, a, yeni, kaynak, neden in defter:
            print(f"    {ts[:10]} [{lg}] {h} - {a}: {yeni} ({kaynak}) — "
                  f"{neden}")

    # M1 (5. bagimsiz inceleme): ayni maca birden fazla ACIK kupon —
    # projenin TEK gerceklesmis kanit kirlenmesi. Alarm defter kaydina
    # DEGIL bugunun durumuna bakar: merge bu kontrol yazilmadan once
    # olduysa 'cift-maruziyet' satiri yoktur ama kirlenme durur (canli
    # vaka 2026-08-15: mac 20810 -> kupon 25 + 33). Panelin turuncu
    # rozetiyle AYNI sorgu — alarm ile ekran ayrisamaz.
    from .panel import exposed_match_ids
    cift = exposed_match_ids(conn)
    if cift:
        print(f"\n  UYARI — CIFT MARUZIYET (M1): {len(cift)} macta birden "
              "fazla ACIK kupon var. Sonuclandiklarinda ayni olay N'e ve "
              "AYNI CLV gun kumesine birden fazla kez girer; kupon otomatik "
              "kapatilmaz (Y-10 tespit-odakli), karar elle verilir.")
        isaret = ",".join("?" * len(cift))
        for mid, lg, mdate, h, a, kuponlar in conn.execute(
                f"""SELECT m.id, m.league, m.match_date, m.home_team,
                           m.away_team, GROUP_CONCAT(DISTINCT c.id)
                    FROM matches m
                    JOIN coupon_legs l ON l.match_id = m.id
                    JOIN coupons c ON c.id = l.coupon_id AND c.status = 'open'
                    WHERE m.id IN ({isaret})
                    GROUP BY m.id ORDER BY m.match_date""",
                tuple(sorted(cift))):
            print(f"    [{lg}] {mdate[:16]} {h} - {a}: kupon #{kuponlar}")

    clv = clv_report(conn)
    if not clv.empty:
        clv_pct = (clv["alinan"] / clv["kapanis"] - 1)
        beat = (clv_pct > 0).mean()
        print(f"\n  CLV (kapanis oranina karsi, {len(clv)} ayak): "
              f"ortalama {clv_pct.mean():+.1%} | beat rate {beat:.0%}")
        # makine-insan ayrimi: otomatik rutin ile manuel secimlerin CLV'si
        # ayri izlenir — insan mudahalesi deger katiyor mu sorusunun verisi
        for source, g in clv.groupby("source"):
            g_pct = (g["alinan"] / g["kapanis"] - 1)
            label = "otomatik" if source == "auto" else "manuel"
            print(f"    {label:8s}: {len(g):4d} ayak | ortalama "
                  f"{g_pct.mean():+.1%} | beat rate {(g_pct > 0).mean():.0%}")
        print("  (beat rate = kapanistan iyi oran yakalanan ayak payi; "
              "BILGI metrigidir — %60 cizgisi sezgisel takip icin. Karar "
              "kapisi ort. log CLV alt siniridir: beat rate buyuklugu atar, "
              "kucuk-arti/buyuk-eksi profilini gecirirdi — v1.6.5)")

        # Keskin piyasa sinavi: ayni bahisler Pinnacle kapanisindan
        # oynansaydi da +EV/karli mi? Olceklenebilir (limitlenmeyen)
        # basarinin gostergesi soft burolar degil bu satirdir.
        sharp = clv[(clv["pinnacle"] == 1)
                    & clv["result"].isin(["won", "lost"])].copy()
        if len(sharp):
            ev_pin = sharp["prob"] * sharp["kapanis"] - 1
            pnl_pin = np.where(sharp["result"] == "won",
                               sharp["kapanis"] - 1, -1.0)
            print(f"  Pinnacle sinavi ({len(sharp)} ayak): kapanistan "
                  f"oynansaydi ROI {pnl_pin.mean():+.1%} | "
                  f"+EV payi {(ev_pin > 0).mean():.0%}")
            print("  (soft burolarda limitlenme sonrasi asil olceklenebilir "
                  "kar bu fiyatlardadir)")
