"""Kupon uretici: deger analizinden gecen secimlerden tek maclik ve kombine
kupon onerileri kurar.

Kombine kurallari:
- Ayni mactan en fazla bir secim (en yuksek EV'li olani).
- Kombine EV = urun(p_est) * urun(oran) - 1; tutma olasiligi = urun(p_est).
- Istenirse asgari toplam oran hedefi (target_odds) uygulanir.
"""

import hashlib
from collections import Counter
from itertools import combinations
from math import prod

import pandas as pd
from . import zaman

MAX_POOL = 12      # kombinatorik aramaya giren en iyi secim sayisi
MIN_PROB = 0.10    # kupon ayagi icin asgari olasilik: uzun oranlardaki "deger"
                   # cogunlukla model gurultusudur (favori-longshot yanliligi)
WINDOW_CAP = 0.07  # ayni saat diliminde (2 saat) toplam onerilen kasa tavani:
                   # es zamanli maclarda anlik risk yigilmasini engeller.
                   # Mutlak ust sinirdir; Kelly/8 paylarinda (tavan %1.25)
                   # once pencere basina adet siniri (3) baglar

# RUTIN UFKU (Hakan karari, 2026-08-14): gunluk otomatik kagit kupon
# YALNIZ bugun dahil MAX_HORIZON_DAYS takvim gunu icindeki maclardan
# acilir. Olculdu (o gunun defteri): acik kuponlarin TAMAMI 3 gunden
# ileriydi, medyan 28 / azami 36 gun.
#
# GEREKCE, kolaylik degil KANIT KALITESI: Turkiye platformlarinin bulten
# ufku ~2-3 gundur, yani 28 gun once "acilan" kagit kupon o gun canlida
# ACILAMAZDI — oysa projenin ilkesi "kagit test yalnizca canlida
# oynanacak akisi olcer". Ustelik CLV kapanisa karsi olculur ve cok erken
# alinan fiyat kapanisi dogal olarak daha cok "yener": ufuksuz defter
# CLV'yi IYIMSER tarafa kaydirir.
#
# ELLE uretim (panel Kupon Oner / CLI `coupon`) bu sinira TABI DEGILDIR —
# panel varsayilan olarak ayni pencereyi acar ama kullanici genisletebilir
# ("panel soyler, engellemez"; maruziyet ve kayit sinirlari elbette surer).
MAX_HORIZON_DAYS = 3


def _pool(picks: pd.DataFrame, min_prob: float = MIN_PROB) -> list[dict]:
    """Mac basina tek (en yuksek EV) secim; EV sirali ilk MAX_POOL.

    Yalnizca ROI kapilarindan gecen (tradeable) secimler kupon havuzuna girer.
    """
    if "tradeable" in picks.columns:
        picks = picks[picks["tradeable"].astype(bool)]
    best = (picks[picks["p_est"] >= min_prob]
            .sort_values("ev", ascending=False)
            .drop_duplicates("match_id")
            .head(MAX_POOL))
    return best.to_dict("records")


def build_singles(picks: pd.DataFrame, top: int = 5,
                  min_prob: float = MIN_PROB) -> list[dict]:
    return _pool(picks, min_prob)[:top]


def within_horizon(picks: pd.DataFrame, days: int = MAX_HORIZON_DAYS,
                   now=None) -> pd.DataFrame:
    """Kickoff'u `days` takvim gunu icinde olan satirlar (bugun DAHIL).

    Gun sinirlari YEREL gundur ve cevrimi zaman.local_day_bounds yapar —
    panelin tarih filtresiyle AYNI kaynak. Boylece panelde "3 gün" ne
    gosteriyorsa rutin de onu oynar; iki taraf kendi gun tanimini uretse
    sessizce ayrisirlardi.

    days <= 0 => sinir YOK (cerceve aynen doner). Tarihi cozulemeyen satir
    DUSER (value.drop_started ile ayni fail-closed yon).
    """
    if days <= 0 or picks.empty or "date" not in picks.columns:
        return picks
    simdi = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="UTC")
    if simdi.tz is None:
        simdi = simdi.tz_localize("UTC")
    bugun = simdi.tz_convert(zaman.LOCAL_TZ)
    _alt, ust = zaman.local_day_bounds(
        None, (bugun + pd.Timedelta(days=days - 1)).strftime("%Y-%m-%d"))
    kickoff = pd.to_datetime(picks["date"], utc=True, errors="coerce")
    return picks[kickoff.notna() & (kickoff < pd.Timestamp(ust))]


def _window_key(leg: dict) -> str:
    """2 saatlik es zamanlilik penceresi: 'YYYY-MM-DD-<saat//2>'."""
    try:
        hour = int(str(leg["date"])[11:13])
        return f"{str(leg['date'])[:10]}-{hour // 2}"
    except (ValueError, IndexError):
        return str(leg["date"])[:10]


def _stake_of(leg: dict) -> float:
    try:
        return float(leg.get("kelly8") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _ev_per_var(leg: dict) -> float:
    """Birim kasa payinin beklenen getiri / varyans orani.

    Tek bahis kar/zarari: +b (olasilik p) / -1 (olasilik 1-p);
    varyans = p*(1-p)*oran^2. Es zamanli adaylar arasinda butceyi
    once bu orani yuksek olana vermek ortalama-varyans acisindan optimaldir.
    """
    p, price = float(leg["p_est"]), float(leg["price"])
    var = p * (1 - p) * price * price
    return float(leg["ev"]) / var if var > 0 else 0.0


MAX_PER_GROUP = 2  # pencere basina ayni (lig, market) tavani: es zamanli ayni
                   # pazardaki bahisler (ornegin ayni ligde 3 mac "alt")
                   # bagimsiz degildir — gizli korelasyon riski sinirlanir

MAX_PER_WINDOW = 3  # pencere basina bahis adedi tavani. RISK-03 kayit siniri
                    # da AYNI sabiti okur — rutin/panel/kayit ayrisamaz


# Dagitima girmeyen adayin gerekcesi: (kisa etiket, aciklama). Panel bu
# tabloyu okur — kullaniciya donuk metin app.py'de UYDURULMAZ, kural nerede
# uygulaniyorsa aciklamasi da orada durur.
WINDOW_NOTES = {
    "cap": ("PENCERE TAVANI",
            "Bu 2 saatlik dilimde önerilen kasa payı %7 tavanına ulaştı; "
            "günlük rutin bu adayı bu pencerede açmazdı."),
    "count": ("PENCERE DOLU",
              "Aynı 2 saatlik dilimde en fazla 3 bahis açılır — eş zamanlı "
              "maçlarda anlık risk yığılmasını sınırlar."),
    "group": ("KORELE",
              "Aynı ligde aynı marketten pencere başına en fazla 2 bahis; "
              "bu bahisler bağımsız değildir."),
    "stake": ("PAY YOK", "Kelly/8 payı sıfır — dağıtıma girmez."),
}


def _note_key(leg: dict) -> tuple:
    return (int(leg["match_id"]), str(leg["market"]), str(leg["outcome"]))


def _allocate(pool: list[dict], cap: float, max_per_window: int,
              max_per_group: int,
              seed: dict[str, dict] | None = None) -> tuple[list[dict], dict]:
    """Pencere dagitiminin TEK gecisi: (secilenler, {anahtar: gerekce kodu}).

    allocate_singles ve window_note bu gecisi paylasir; boylece panelin
    gosterdigi gerekce ile rutinin uyguladigi kural AYRISAMAZ (tutarlilik
    testi tests/test_coupon.py'de kilitli). seed (RISK-03): acik kuponlarin
    pencere kullanimi — open_window_usage ciktisi; sayaclar 0'dan degil
    DB'deki acik risktin ustunden baslar.
    """
    by_window: dict[str, list[dict]] = {}
    for leg in pool:
        by_window.setdefault(_window_key(leg), []).append(leg)

    chosen: list[dict] = []
    notes: dict[tuple, str] = {}
    for window, legs in by_window.items():
        s = (seed or {}).get(window)
        used = float(s["used"]) if s else 0.0
        count = int(s["count"]) if s else 0
        group_count: dict[tuple, int] = dict(s["groups"]) if s else {}
        for leg in sorted(legs, key=_ev_per_var, reverse=True):
            stake = _stake_of(leg)
            group = (leg.get("league"), leg.get("market"))
            # sira DEGISMEDI: pay/adet -> grup -> tavan
            if stake <= 0:
                notes[_note_key(leg)] = "stake"
                continue
            if count >= max_per_window:
                notes[_note_key(leg)] = "count"
                continue
            if group_count.get(group, 0) >= max_per_group:
                notes[_note_key(leg)] = "group"
                continue
            if used + stake > cap + 1e-12:
                notes[_note_key(leg)] = "cap"
                continue
            used += stake
            count += 1
            group_count[group] = group_count.get(group, 0) + 1
            chosen.append(leg)
    chosen.sort(key=lambda leg: str(leg["date"]))
    return chosen, notes


def allocate_singles(pool: list[dict], cap: float = WINDOW_CAP,
                     max_per_window: int = MAX_PER_WINDOW,
                     max_per_group: int = MAX_PER_GROUP,
                     seed: dict[str, dict] | None = None) -> list[dict]:
    """Pencere butcesini adaylara dagitir (acgozlu sirt cantasi).

    Ilk-gelen-alir yerine ayni penceredeki TUM adaylar EV/varyans sirasina
    dizilir; tavana sigmayan aday atlanir ama sonrakiler denenmeye devam
    eder — kucuk paylı iyi adaylar bosa dusen butceyi doldurur. Ayni
    (lig, market) grubundan pencereye en fazla max_per_group aday girer
    (cesitlendirme kisiti: korele bahis yigilmasi onlenir). seed: acik
    kuponlarin kullanimi (RISK-03) — cagiran open_window_usage(conn) verir.
    """
    return _allocate(pool, cap, max_per_window, max_per_group, seed)[0]


def window_note(pool: list[dict], cap: float = WINDOW_CAP,
                max_per_window: int = MAX_PER_WINDOW,
                max_per_group: int = MAX_PER_GROUP,
                seed: dict[str, dict] | None = None) -> dict:
    """Dagitima GIRMEYEN adaylarin gerekce kodlari: {(id, market, outcome): kod}.

    Panelin tekli aday kartlari icin: canli rutin (auto_save_daily ->
    allocate_singles) bu adayi bu pencerede acmazdi. Etiket kaydetmeyi
    ENGELLEMEZ — elle kupon kullanicinin karari — ama sessiz de kalmaz.
    Giren adayin anahtari sozlukte YOKTUR. seed ayni tohumdur (RISK-03):
    panel de rutinle AYNI acik-kupon kullanimini gormeli.
    """
    return _allocate(pool, cap, max_per_window, max_per_group, seed)[1]


def build_combos(picks: pd.DataFrame, legs: int = 3,
                 target_odds: float | None = None, top: int = 5,
                 min_prob: float = MIN_PROB) -> list[dict]:
    pool = _pool(picks, min_prob)
    if len(pool) < legs:
        return []
    combos = []
    for combo in combinations(pool, legs):
        total_price = prod(leg["price"] for leg in combo)
        if target_odds and total_price < target_odds:
            continue
        win_prob = prod(leg["p_est"] for leg in combo)
        combos.append({
            "legs": list(combo),
            "total_price": total_price,
            "win_prob": win_prob,
            "ev": win_prob * total_price - 1,
        })
    combos.sort(key=lambda c: c["ev"], reverse=True)
    return combos[:top]


def combo_reach(picks: pd.DataFrame, legs: int, target_odds: float | None,
                max_legs: int = 5, min_prob: float = MIN_PROB) -> dict:
    """build_combos bos donduyse NEDEN bos oldugunu soyler.

    Panelde ulasilamayan bir 'asgari toplam oran' girilince kombine bolumu
    SESSIZCE kayboluyordu (app.py'de `if combos:`); kullanici arizadan mi
    ayardan mi oldugunu anlayamiyordu. Bu fonksiyon farki olcer.

    Toplam oran carpimsal ve tum fiyatlar pozitif oldugundan n ayakli EN
    YUKSEK toplam, havuzun en buyuk n fiyatinin carpimidir — kombinasyon
    taramaya gerek yok.

    Donen: {havuz, maks, prob, gereken_ayak, gereken_maks, gereken_prob}
    gereken_* yalnizca hedef daha COK ayakla ulasilabiliyorsa dolar.
    """
    pool = sorted(_pool(picks, min_prob), key=lambda r: r["price"], reverse=True)
    out: dict = {"havuz": len(pool), "maks": None, "prob": None,
                 "gereken_ayak": None, "gereken_maks": None, "gereken_prob": None}
    if not pool:
        return out

    def en_iyi(n: int):
        if len(pool) < n:
            return None
        ilk = pool[:n]
        return prod(r["price"] for r in ilk), prod(r["p_est"] for r in ilk)

    su_an = en_iyi(legs)
    if su_an:
        out["maks"], out["prob"] = su_an
    if target_odds:
        for n in range(legs + 1, max_legs + 1):
            d = en_iyi(n)
            if d and d[0] >= target_odds:
                out["gereken_ayak"], out["gereken_maks"], out["gereken_prob"] = n, d[0], d[1]
                break
    return out


class ExposureError(RuntimeError):
    """Acik kuponu olan maca ikinci kupon acma girisimi (maruziyet korumasi)."""


class KickoffError(RuntimeError):
    """Baslamis/planli-olmayan maca kupon kaydi girisimi (Codex RISK-01)."""


class StaleOddsError(RuntimeError):
    """Ayagin fiyati son cekimde yok ya da cekim bayat (Codex RISK-01/2.tur)."""


class CornerSettlementError(RuntimeError):
    """Korner ayagi acilamaz: ligin FD arsivi tavandan geride (2026-08-31).

    KAPI TASINDI, KALDIRILMADI. 2026-08-18'de ayni kontrol
    odds_api.corner_targets'ta CEKIMI kapatiyordu. 2026-08-31 olcumu
    yerinin yanlis oldugunu gosterdi (CLAUDE.md korner blogu):
    - Cekim GERI ALINAMAZ: oran efemerdir, kickoff sonrasi ALINAMAZ. Risk
      ise cekimde degil AYAK ACMADA dogar; kapi riskin dogdugu yerde olmali.
    - Cekim tarafinda kapi TAHMIN aracidir ve tutturamadi: 5 mac kapiyi
      GECEREK cekildi (gecikme 48 saat) ve FD sonradan durunca cozulemez
      kaldi. Gecmis yayin fotografi gelecekteki yayini ongoremez; burada
      ise olcu KARAR ANINDA okunur, yani tahmin degil TESPITTIR.
    - Cekimi kapatmak, korner bahsinin acilip acilamayacagina karar
      verecek olan pin olcum defterini de besleyemez hale getiriyordu;
      oysa o defter ANLIK sonuclandirma istemez (hc/ac sonradan dolar),
      kupon yolu ISTER. Iki tuketici ayrildi.
    Esik DEGISMEDI: odds_api.KORNER_FD_MAX_GECIKME_SAAT (72), o da
    settle.VOID_AFTER_HOURS aynasidir ve testle kilitlidir."""


MAX_COMBO_LEGS = 8  # kayit siniri ayak tavani: urun yuzeyi 2-5 (panel) / 3
                    # (auto); tavan gelecege pay birakir ama carpim tasmasi
                    # sinifini (2. tur inf deneyi) yapisal olarak kapatir


def any_started(legs, now=None) -> bool:
    """Ayaklardan herhangi birinin kickoff'u gecti mi? (panel kart suzgeci)

    Kupon Oner kartlari oturum durumundan cizilir ve tarama suzgecinden
    (value.drop_started) GECMEZ — 2. tur bulgusu: "kart bir sonraki
    rerun'da kaybolur" iddiasi kartlar icin dogru degildi. Bu yardimci her
    cizimde uygulanir; tarih cozulmeyen ayak karti DUSURMEZ (gosterim
    fail-open olabilir, asil savunma kayit sinirinda _assert_playable)."""
    now = now or pd.Timestamp.now(tz="UTC")
    for leg in legs:
        t = pd.to_datetime(str(leg.get("date", "")), utc=True, errors="coerce")
        if not pd.isna(t) and t <= now:
            return True
    return False


def _assert_playable(conn, legs: list[dict]) -> None:
    """Kayit siniri kickoff/durumu DB'den YENIDEN dogrular (Codex RISK-01).

    value_picks'in SQL kurali (O-03: status='scheduled' + kickoff gelecekte)
    tarama ANINDA gecerlidir; sonuc ~1 saat onbellekte, panel oturum
    durumunda ise suresiz yasayabilir. Asil savunma kayit transaction'inin
    icindedir — bayat aday hicbir yoldan deftere giremez."""
    for leg in legs:
        row = conn.execute(
            """SELECT status, match_date,
                      datetime(match_date) > datetime('now')
               FROM matches WHERE id = ?""",
            (int(leg["match_id"]),)).fetchone()
        if row is None:
            raise KickoffError(
                f"match_id {leg['match_id']} veritabaninda yok — kupon ayagi "
                "fikstursuz kaydedilemez")
        status, match_date, gelecekte = row
        if status != "scheduled" or not gelecekte:
            raise KickoffError(
                f"match_id {leg['match_id']} kupona uygun degil "
                f"(durum '{status}', kickoff {match_date}) — baslamis ya da "
                "planli olmayan maca kupon acilamaz")


def _assert_current_odds(conn, legs: list[dict]) -> None:
    """Kayit anindaki fiyat sozlesmesi (Codex RISK-01 kalani, 2. tur).

    Ayagin fiyati o mac+market'in EN SON (closing-disi) cekiminde birebir
    bulunmali VE o cekim value.MAX_ODDS_AGE_H'den taze olmali. Tarama
    onbellegi ya da oturum karti yaslanmis, fetch-closing fiyati yenilemis
    olabilir — kagit defter yalniz kayit aninda GERCEKTEN gorulen fiyati
    tasir; eski revizyonun fiyati deftere giremez. Deger analiziyle ayni
    tazelik esigi kullanilir (I-07), sinir yalnizca SIKILASTIRIR.

    OLCULMUS ASIMETRI — BILINCLI OLARAK GEVSETILMEDI (2026-08-14). Buradaki
    referans cekim TUM (mac, market) satirlarindan gelir; value_picks ise
    `odds ⋈ predictions` cercevesinden hesaplar ve predict yalniz 2.5
    cizgisini uretir. Teoride: en yeni cekimde over3.5 varken over2.5 yoksa
    value mesru bir aday uretir, burasi StaleOddsError verir. 5. inceleme
    bunu "asimetri" diye isaretledi ve referansin (market, outcome)'a
    daraltilmasini onerdi; CANLI DEFTERDE OLCULDU: 65 planli mac+market
    ciftinin 65'inde iki 'son cekim' AYNI (ayrisma 0). Sebep yapisal —
    fetch_odds tek kosumda TEK fetched_at yazar ve over2.5 baskin cizgidir
    (31.602 satir vs over3.5 1.783). Daraltma, olculmemis bir senaryo icin
    fail-closed bir siniri gevsetmek olurdu; bunun yerine M8 ile red
    ZARIFCE atlanir (rutin dusmez, gerekce basilir, panel "karti yeniden
    uretin" der). Ayrisma canlida gorulurse karar yeniden acilir."""
    from .value import MAX_ODDS_AGE_H
    for leg in legs:
        latest = conn.execute(
            """SELECT MAX(fetched_at) FROM odds
               WHERE match_id = ? AND market = ? AND fetched_at != 'closing'""",
            (int(leg["match_id"]), str(leg["market"]))).fetchone()[0]
        if latest is None:
            raise StaleOddsError(
                f"match_id {leg['match_id']} {leg['market']}: veritabaninda "
                "oran cekimi yok — fiyat dogrulanamadan kupon kaydedilemez")
        yas_h = conn.execute(
            "SELECT (julianday('now') - julianday(?)) * 24.0",
            (latest,)).fetchone()[0]
        if yas_h is None or yas_h > MAX_ODDS_AGE_H:
            raise StaleOddsError(
                f"match_id {leg['match_id']} {leg['market']}: son cekim "
                f"{latest} bayat (>{MAX_ODDS_AGE_H:.0f} saat) — taze fiyat "
                "olmadan kupon kaydedilemez")
        var = conn.execute(
            """SELECT 1 FROM odds
               WHERE match_id = ? AND market = ? AND outcome = ?
                     AND price = ? AND fetched_at = ?""",
            (int(leg["match_id"]), str(leg["market"]), str(leg["outcome"]),
             float(leg["price"]), latest)).fetchone()
        if var is None:
            raise StaleOddsError(
                f"match_id {leg['match_id']} {leg['market']}/{leg['outcome']} "
                f"@ {leg['price']}: fiyat son cekimde yok (oran guncellendi) "
                "— karti yeniden uretin")


def _assert_corner_settleable(conn, legs: list[dict], now=None) -> None:
    """Korner ayagi SONUCLANABILIR mi? (fail-closed, 2026-08-31)

    Korner ayagi `hc+ac` ile YALNIZ football-data arsiv ikizinden
    sonuclanir (settle._leg_won korner dali hc/ac yokken None birakir).
    Ligin arsivi akmiyorsa ya da tavandan geride ise, simdi acilan ayak
    cozulemez ve maci maruziyette kilitler — o yuzden ayak ACILMAZ.

    Korner-DISI ayaklar bu kontrolden HIC etkilenmez (olcuyu yalniz korner
    tuketir); lig basina TEK olcum yapilir.

    2026-09-06: KART ayagi da ayni kapidan gecer — kart puani da YALNIZ FD
    ikizinden (hy/ay/hr/ar) sonuclanir (settle._leg_won kart dali)."""
    korner = [lg for lg in legs if str(lg.get("market")) in ("corners", "cards")]
    if not korner:
        return
    from datetime import datetime, timezone

    from . import football_data_uk
    from .odds_api import KORNER_FD_MAX_GECIKME_SAAT

    now = now or datetime.now(timezone.utc)
    season = football_data_uk.latest_season_code()
    olculen: dict[str, tuple[str | None, float | None]] = {}
    for leg in korner:
        row = conn.execute("SELECT league FROM matches WHERE id = ?",
                           (int(leg["match_id"]),)).fetchone()
        if row is None:      # olmayan mac _assert_playable'da zaten kesilir
            continue
        lig = str(row[0])
        if lig not in olculen:
            ufuk = football_data_uk.arsiv_ufku(conn, lig, season)
            gecikme = (None if ufuk is None
                       else football_data_uk.arsiv_gecikmesi(ufuk, now))
            olculen[lig] = (ufuk, gecikme)
        ufuk, gecikme = olculen[lig]
        etiket = "kart" if str(leg.get("market")) == "cards" else "korner"
        olcu = "hy/ay/hr/ar" if etiket == "kart" else "hc+ac"
        if ufuk is None:
            raise CornerSettlementError(
                f"{lig} {etiket} ayagi acilamaz: FD {season} arsivi henuz "
                f"akmiyor — {etiket} yalniz {olcu} ile sonuclanir, ayak "
                "cozulemez ve maci maruziyette kilitler")
        if gecikme is None or gecikme > KORNER_FD_MAX_GECIKME_SAAT:
            olculdu = "cozulemedi" if gecikme is None else f"{gecikme:.0f} saat"
            raise CornerSettlementError(
                f"{lig} {etiket} ayagi acilamaz: FD {season} arsivi GERIDE "
                f"(son mac {ufuk}, {olculdu} > tavan "
                f"{KORNER_FD_MAX_GECIKME_SAAT} saat) — ayak {olcu} gelene "
                "kadar cozulemez. Arsiv ilerleyince kendiliginden acilir")


def _canon_uyusmazlik(verilen, canon: float) -> bool:
    """Cagiran ozeti kanonik hesaptan >%1 sapiyorsa yanlis ayak listesi/
    cagiran hatasidir; sessiz duzeltilmez, reddedilir (Codex RISK-04).

    Tolerans GORELIDIR (2. tur duzeltmesi): eski max(1, |canon|) carpani
    kucuk olasiliklarda fiilen 0.01 MUTLAK tolerans veriyordu — canon 0.100
    icin 0.109 kabul ediliyordu (~%9 goreli sapma)."""
    return abs(float(verilen) - canon) > 0.01 * max(abs(canon), 1e-12)


def _validate_coupon(kind: str, legs: list[dict], total_price: float,
                     win_prob: float) -> None:
    """Kayit oncesi alan dogrulamasi (kod inceleme Y-12): bos/yarim kupon,
    sonsuz ya da aralik disi fiyat/olasilik hicbir yoldan deftere giremez."""
    from math import isfinite

    if kind not in ("single", "combo"):
        raise ValueError(f"Gecersiz kupon turu: {kind!r}")
    if not legs:
        raise ValueError("Bos bacak listesi — kupon en az bir ayak icerir")
    if kind == "single" and len(legs) != 1:
        raise ValueError("Tekli kupon tam bir ayak icerir")
    if kind == "combo" and len(legs) < 2:
        raise ValueError("Kombine en az iki ayak icerir")
    if len(legs) > MAX_COMBO_LEGS:
        raise ValueError(
            f"Ayak tavani asildi: {len(legs)} > {MAX_COMBO_LEGS} — urun "
            "yuzeyi en fazla 5 ayak kurar (2. tur sinir sertlestirmesi)")
    match_ids = [leg.get("match_id") for leg in legs]
    if len(set(match_ids)) != len(match_ids):
        # build_combos mac basina tek secim kurar; sinir da ayni sozlesmeyi
        # zorlar — ayni macin iki ayagi bagimsiz degildir, maruziyet kurali
        # kuponlar ARASI oldugu icin kupon ICI tekrari goremiyordu (2. tur)
        raise ValueError("Ayni maca birden fazla ayak iceren kupon kurulamaz")
    for leg in legs:
        if not leg.get("match_id"):
            raise ValueError("Ayakta match_id yok")
        if not leg.get("market") or not leg.get("outcome"):
            raise ValueError("Ayakta market/outcome eksik")
        try:
            price, p = float(leg["price"]), float(leg["p_est"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Ayakta fiyat/olasilik eksik ya da sayisal degil")
        if not (isfinite(price) and price > 1.0):
            raise ValueError(f"Ayak orani gecersiz: {leg['price']!r}")
        if not (isfinite(p) and 0.0 < p <= 1.0):
            raise ValueError(f"Ayak olasiligi gecersiz: {leg['p_est']!r}")
    if not (isfinite(float(total_price)) and float(total_price) >= 1.0):
        raise ValueError(f"Toplam oran gecersiz: {total_price!r}")
    if not (isfinite(float(win_prob)) and 0.0 < float(win_prob) <= 1.0):
        raise ValueError(f"Tutma olasiligi gecersiz: {win_prob!r}")


def save_coupon(conn, kind: str, legs: list[dict], total_price: float,
                win_prob: float, ev: float, source: str = "manual") -> int:
    from . import bankroll

    _validate_coupon(kind, legs, total_price, win_prob)
    # Ozet alanlar DOGRULANMIS ayaklardan yeniden kurulur (Codex RISK-04):
    # deftere cagiranin gonderdigi degil KANONIK deger yazilir — hatali ya
    # da manipule edilmis ic cagri toplam orani/olasiligi/pay tavanini
    # sisiremez. Cagiranin ozeti kanonikten belirgin sapiyorsa (yanlis ayak
    # listesi gecirilmis demektir) kayit reddedilir; kucuk yuvarlama farki
    # (elle 0.096 yazimi gibi) kabul edilir.
    canon_price = prod(float(leg["price"]) for leg in legs)
    canon_prob = prod(float(leg["p_est"]) for leg in legs)
    # Carpim SONRASI sonluluk/aralik (2. tur inf deneyi): ayaklar tek tek
    # sonluyken carpim tasabilir/sifira inebilir; inf ile karsilastirma
    # (inf > inf = False) uyusmazlik testinden de sessizce gecerdi
    from math import isfinite
    if not (isfinite(canon_price) and canon_price >= 1.0):
        raise ValueError(f"Kanonik toplam oran gecersiz: {canon_price!r}")
    if not (isfinite(canon_prob) and 0.0 < canon_prob <= 1.0):
        raise ValueError(f"Kanonik tutma olasiligi gecersiz: {canon_prob!r}")
    if _canon_uyusmazlik(total_price, canon_price):
        raise ValueError(
            f"Toplam oran ayaklarla uyusmuyor: verilen {total_price!r}, "
            f"ayak carpimi {canon_price:.6g}")
    if _canon_uyusmazlik(win_prob, canon_prob):
        raise ValueError(
            f"Tutma olasiligi ayaklarla uyusmuyor: verilen {win_prob!r}, "
            f"ayak carpimi {canon_prob:.6g}")
    canon_ev = canon_prob * canon_price - 1
    # Maruziyet kurali TUM giris noktalari icin BURADA uygulanir (kod
    # inceleme Y-03): UI/rutin on-kontrolleri kullanici deneyimi icindir,
    # kural kayit sinirindadir — acik kuponlu maca ikinci kupon acilamaz.
    # Kontrol + insert TEK yazma kilidi altinda kosar (karsi-degerlendirme:
    # iki baglantinin ayni anda kontrolu gecip cift kayit yazma yarisi):
    # BEGIN IMMEDIATE kilidi bastan alir; es zamanli ikinci yazici busy
    # timeout'a duser. Cagiran zaten transaction actiysa (test kurgulari)
    # kilit onun baslattigi kapsamda kalir — uretim yollari kayit oncesi
    # commit'lidir.
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        # kickoff/durum + fiyat-revizyonu dogrulamasi KILIT ALTINDA:
        # es zamanli durum/oran guncellemesiyle yarisamaz (Codex RISK-01).
        # Sira: oynanabilirlik -> maruziyet -> fiyat tazeligi (en temel
        # kural once; kullaniciya soylenen gerekce de bu oncelikle)
        _assert_playable(conn, legs)
        clash = sorted({leg["match_id"] for leg in legs} & open_match_ids(conn))
        if clash:
            raise ExposureError(
                "maçında zaten açık kupon var (maruziyet koruması): "
                f"match_id {clash}")
        _assert_current_odds(conn, legs)
        # korner ayagi SONUCLANABILIR mi (2026-08-31: kapi cekimden
        # buraya TASINDI; en dar kural en sonda, once soylenen
        # gerekce daha temel olanlardan gelsin)
        _assert_corner_settleable(conn, legs)

        created_at = zaman.utc_now_iso()
        # Kasa payi kayit aninda KANONIK degerlerden dondurulur: tekli de
        # kombine de ayni Kelly/8 + tavan disiplininden gecer (tek ayak =
        # tek ayakli kombine; ayni formul). Ayagin tasidigi kelly8 alani
        # kayit sinirinda OKUNMAZ — cagiran stake'i sisiremez (RISK-04).
        # TL tutar o anki kasayla sabitlenir (kasa sonradan degisse de
        # defterdeki tutar degismez).
        share = bankroll.combo_share(canon_prob, canon_price)
        # RISK-03 kayit siniri: OTOMATIK kupon pencere butcesini asamaz —
        # kilit altinda, acik kuponlarin TAZE kullanimina karsi son kontrol
        # (kombineler dahil). Elle kupon bilincli kapsam disi: panel yalniz
        # soyler (belgeli urun durusu); Y-03 mac-basi koruma yukarida her
        # kaynak icin gecerli.
        if source == "auto":
            _assert_window_budget(conn, legs, share)
        bank = bankroll.get_bankroll(conn)
        p_min, p_max = bankroll.platform_limits(conn)
        tl = bankroll.stake_tl(share, bank, p_min, p_max) if bank > 0 else None
        cur = conn.execute(
            """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                    source, stake_share, stake_tl)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (created_at, kind, canon_price, canon_prob, canon_ev, source,
             share, tl),
        )
        coupon_id = cur.lastrowid
        for leg in legs:
            conn.execute(
                """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome, price, prob, bookmaker)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (coupon_id, leg["match_id"], leg["market"], leg["outcome"],
                 leg["price"], leg["p_est"], leg.get("bookmaker")),
            )
        conn.commit()
    except Exception:
        # yetim kupon kalmasin: bacak inserti ya da maruziyet cakismasi
        # kilidi birakip hicbir iz birakmadan cikar
        conn.rollback()
        raise
    return coupon_id


def delete_manual_coupon(conn, coupon_id: int) -> None:
    """Manuel kaydedilmis ve HALA ACIK kuponu siler (kullanici istegi).

    Iki kati kural, kanit defterinin durustlugu icin:
    - source='auto' silinemez: otomatik akis kagit testin kanit defteridir;
      begenilmeyeni silmek deftere secim yanliligi sokar.
    - sonuclanmis (won/lost) hicbir kupon silinemez: kanit geriye donuk
      degistirilemez (18 Temmuz defter temizligi bile tam yedekle yapildi).
    Ayaklar/olcumler FK CASCADE ile birlikte gider; kuponun maci yeniden
    maruziyete acilir (rutin ertesi sabah o maca yeni kupon acabilir).
    """
    row = conn.execute("SELECT source, status FROM coupons WHERE id = ?",
                       (coupon_id,)).fetchone()
    if row is None:
        raise ValueError(f"Kupon #{coupon_id} bulunamadi")
    source, status = row
    if source != "manual":
        raise ValueError("Yalnizca MANUEL kuponlar silinebilir — otomatik "
                         "akis kanit defteridir")
    if status != "open":
        raise ValueError("Sonuclanmis kupon silinemez — kanit geriye donuk "
                         "degistirilemez")
    conn.execute("DELETE FROM coupons WHERE id = ?", (coupon_id,))
    conn.commit()


def delete_all_manual_open(conn) -> int:
    """Tum ACIK MANUEL kuponlari siler; silinen sayisini dondurur.

    Ayni kanit kurallari: oto akisa ve sonuclanmislara dokunmaz.
    """
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM coupons WHERE source = 'manual' AND status = 'open'")]
    for cid in ids:
        delete_manual_coupon(conn, cid)
    return len(ids)


def _leg_signature(legs) -> tuple:
    """Kupon ayaklarinin kimligi: ayni secim kumesi = ayni kupon."""
    return tuple(sorted((leg["match_id"], leg["market"], leg["outcome"])
                        for leg in legs))


def bookmark_key(kind: str, legs) -> str:
    """Panel yer imi (bookmark) durum anahtari — ICERIKTEN uretilir.

    Sira numarali anahtar (bm_combo_1) yeni uretimde BASKA kupona isaret
    ediyordu: eski isaret yeni birinci kuponu secilmis gosterip yanlis
    kaydettirebilirdi (Codex UI-01). Fiyat anahtara DAHILDIR — ayni secim
    kumesinin farkli fiyatli yeni uretimi yeni anahtardir, eski isaret
    tasinmaz."""
    parts = tuple(sorted(
        (int(leg["match_id"]), str(leg["market"]), str(leg["outcome"]),
         f"{float(leg['price']):.4f}") for leg in legs))
    digest = hashlib.sha256(repr((kind, parts)).encode("utf-8")).hexdigest()
    return f"bm_{kind}_{digest[:12]}"


def open_legs_by_match(conn) -> dict[int, list[dict]]:
    """Acik kuponlarin ayaklari MAC bazinda: {match_id: [{kupon_id, market, outcome}]}.

    Maruziyet rozetinin GEREKCESI (2026-09-05, Hakan): rozet mac bazlidir,
    secim bazli degil — "AÇIK KUPON" yazisi korner satirinda "bu secim
    oynandi" diye okunuyordu (Rayo–Racing: acik kupon Alt 2,5 iken Korner
    10,5 Ust satiri rozetliydi). Panel artik acik kuponun kendi secimini de
    gosterir. `open_match_ids` bu kumeden TURER: "acik" kurali tek yerde.
    """
    out: dict[int, list[dict]] = {}
    for kid, mid, market, outcome in conn.execute(
            """SELECT c.id, l.match_id, l.market, l.outcome
               FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
               WHERE c.status = 'open' ORDER BY c.id, l.id"""):
        out.setdefault(int(mid), []).append(
            {"kupon_id": int(kid), "market": market, "outcome": outcome})
    return out


def open_match_ids(conn) -> set[int]:
    """Acik kuponlarda ayagi olan maclarin kumesi (maruziyet korumasi).

    Ayni maca birden fazla ACIK kupondan girmek, maca toplam kasa
    maruziyetini Kelly sinirinin ustune tasir — otomatik rutin + manuel
    secim ayni maca binmesin diye kayit oncesi bu kumeye bakilir.
    open_legs_by_match'ten turer (2026-09-05): iki sorgu ayrisamaz.
    """
    return set(open_legs_by_match(conn))


def open_signatures(conn) -> set[tuple]:
    """Acik kuponlarin ayak-imza kumesi (ayni secim kumesi = ayni kupon).

    Imza bicimi _leg_signature ile AYNIDIR ve bilerek ayni modulde durur —
    iki uretici ayrisirsa 'zaten kayitli' kontrolu sessizce delinirdi.
    Panel, ayni fisi ikinci kez kaydetmemek icin bu kumeye bakar
    (ARCH-01 dilim 5'te app.py'den tasindi).
    """
    sigs = set()
    for (cid,) in conn.execute("SELECT id FROM coupons WHERE status = 'open'"):
        rows = conn.execute(
            """SELECT match_id, market, outcome
               FROM coupon_legs WHERE coupon_id = ?""", (cid,)).fetchall()
        sigs.add(tuple(sorted(rows)))
    return sigs


def open_window_usage(conn) -> dict[str, dict]:
    """RISK-03 tohumu: ACIK kuponlarin 2 saatlik pencere kullanimi.

    _allocate her kosumda used=0'dan basliyordu — DB'deki acik ayaklar
    (onceki rutin + gun ici elle kayit) pencere/adet/grup sayacina hic
    girmiyordu; ayni penceredeki FARKLI maclara tavan asimi mumkundu
    (ayni maca binme Y-03'te zaten kesili). Yalniz kickoff'u GELECEKTE
    olan ayaklar sayilir: gecmis pencere yeni adayla catisamaz. Kombine
    dokundugu HER pencereye TAM payiyla ve TEK bahis olarak yazilir
    (o penceredeki es zamanli riskin tamami odur); grup sayaci ayak
    basinadir. Donen: {pencere: {"used": pay, "count": adet,
    "groups": {(lig, market): adet}}}.
    """
    rows = conn.execute(
        """SELECT c.id, COALESCE(c.stake_share, 0.0), l.market,
                  m.match_date, m.league
           FROM coupons c
           JOIN coupon_legs l ON l.coupon_id = c.id
           JOIN matches m ON m.id = l.match_id
           WHERE c.status = 'open'
                 AND datetime(m.match_date) > datetime('now')""").fetchall()
    seed: dict[str, dict] = {}
    sayildi: set[tuple] = set()   # (kupon, pencere): kupon pencereye 1 kez
    for cid, share, market, mdate, league in rows:
        w = _window_key({"date": mdate})
        s = seed.setdefault(w, {"used": 0.0, "count": 0, "groups": {}})
        if (cid, w) not in sayildi:
            sayildi.add((cid, w))
            s["used"] += float(share)
            s["count"] += 1
        g = (league, market)
        s["groups"][g] = s["groups"].get(g, 0) + 1
    return seed


class WindowBudgetError(ValueError):
    """RISK-03 kayit siniri: OTOMATIK kupon pencere butcesini asamaz."""


def _assert_window_budget(conn, legs: list[dict], share: float) -> None:
    """RISK-03: pencere tavanlari kayit sinirinda, kilit ALTINDA son kez.

    Yalniz source='auto' icin cagrilir: elle kupon kullanicinin karari
    (panel yalniz soyler — belgeli urun durusu), rutin ise disiplinin
    kendisidir. Acik kullanim DB'den TAZE okunur; ardisik auto kayitlarda
    her kayit bir oncekini gorur (kombineler dahil — kombinelerin pencere
    kurali da budur, 3. tur eki). Pencereler leg sozlugune degil matches'a
    gore turetilir (kanonik kaynak kayit sinirinda DB'dir — RISK-04 ilkesi).
    """
    seed = open_window_usage(conn)
    pencereler: dict[str, list[tuple]] = {}
    for leg in legs:
        row = conn.execute(
            "SELECT match_date, league FROM matches WHERE id = ?",
            (int(leg["match_id"]),)).fetchone()
        if row is None:   # olmayan mac _assert_playable'da zaten kesilir
            continue
        w = _window_key({"date": row[0]})
        pencereler.setdefault(w, []).append((row[1], str(leg["market"])))
    for w, gruplar in pencereler.items():
        s = seed.get(w, {"used": 0.0, "count": 0, "groups": {}})
        if s["count"] + 1 > MAX_PER_WINDOW:
            raise WindowBudgetError(
                f"pencere {w} dolu: acik {s['count']} bahis, tavan "
                f"{MAX_PER_WINDOW}")
        if s["used"] + share > WINDOW_CAP + 1e-12:
            raise WindowBudgetError(
                f"pencere {w} pay tavani asiliyor: acik {s['used']:.4f} + "
                f"yeni {share:.4f} > {WINDOW_CAP}")
        yerel: dict[tuple, int] = {}
        for g in gruplar:
            if s["groups"].get(g, 0) + yerel.get(g, 0) + 1 > MAX_PER_GROUP:
                raise WindowBudgetError(
                    f"pencere {w} korele grup {g}: tavan {MAX_PER_GROUP}")
            yerel[g] = yerel.get(g, 0) + 1


# M8 (5. bagimsiz kod incelemesi, 2026-08-14): kayit sinirinin BEKLENEN
# redleri rutini dusurmez. Eskiden yalniz WindowBudgetError yakalaniyordu;
# bir aday KickoffError / StaleOddsError / ExposureError alirsa istisna
# cli.cmd_daily'e kadar sizip PARTININ KALANINI *ve* gunun geri kalan
# islerini (settle.report, monitor, xG dilimi, makas olcumu) da
# dusuruyordu — yani celisik/aksak gunlerde defter tam da onemli oldugu
# sabah sessizce eksik kalirdi. Olculdu: 3 gecerli adayin ilkine hata
# enjekte edilince save_coupon 3 yerine 1 kez cagriliyordu.
#
# SINIR BIR KAPIDIR, KUSUR DEGIL: bu dortlu "aday kabul edilmedi" der,
# atlanir ve rutin devam eder. Beklenmeyen hatalar (ozellikle
# _validate_coupon'un cikplak ValueError'lari ve _canon_uyusmazlik)
# AKISI DURDURMAYA DEVAM EDER — onlar cagiran/uretim hatasidir ve
# sessizce yutulursa bozuk aday uretimi gorunmez olurdu.
GATE_ERRORS = (WindowBudgetError, ExposureError, KickoffError,
               StaleOddsError, CornerSettlementError)


def gate_reason(e: Exception) -> str:
    """Kapi reddinin kisa gerekcesi — atlama SESSIZ olmasin diye basilir."""
    return {
        WindowBudgetError: "pencere butcesi",
        ExposureError: "acik maruziyet",
        KickoffError: "kickoff/durum",
        StaleOddsError: "bayat fiyat",
    }.get(type(e), "kayit kapisi")


def auto_save_daily(conn, picks: pd.DataFrame, legs: int = 3, top_combos: int = 3,
                    top_singles: int = 3, min_prob: float = MIN_PROB,
                    horizon_days: int = MAX_HORIZON_DAYS) -> list[int]:
    """Gunluk rutinin kagit kuponlari: en iyi kombineleri ve tek maclari
    'auto' kaynagiyla kaydeder. Acik kuponlarla ayni secim kumesine sahip
    olanlar atlanir (rutin gunde birkac kez calisssa da mukerrer olusmaz).

    UFUK: yalniz `horizon_days` takvim gunu icindeki maclar (MAX_HORIZON_DAYS
    notuna bakin). Kirpma SESSIZ DEGILDIR — kac aday dustugu basilir, cunku
    "bugun kupon cikmadi" ile "adaylar ufkun disindaydi" farkli seylerdir.

    KAPI REDLERI de ayni ilkeye tabidir (M8): beklenen redler (GATE_ERRORS)
    adayi atlar, gerekcesini basar ve rutin DEVAM eder — parti de gunun
    kalan isleri de dusmez. Beklenmeyen hata akisi durdurur.
    """
    toplam_aday = len(picks)
    picks = within_horizon(picks, horizon_days)
    dusen = toplam_aday - len(picks)
    if dusen:
        print(f"  ({dusen} aday rutin ufkunun disinda — yalniz {horizon_days} "
              f"gun icindeki maclar otomatik kupona girer)")
    existing = set()
    for (cid,) in conn.execute("SELECT id FROM coupons WHERE status = 'open'"):
        rows = conn.execute(
            "SELECT match_id, market, outcome FROM coupon_legs WHERE coupon_id = ?",
            (cid,)).fetchall()
        existing.add(tuple(sorted(rows)))

    saved = []
    elenen: list[str] = []
    exposed = open_match_ids(conn)  # maruziyet: acik kuponlu maclara binme
    for c in build_combos(picks, legs=legs, top=top_combos, min_prob=min_prob):
        sig = _leg_signature(c["legs"])
        if sig in existing:
            continue
        if any(leg["match_id"] in exposed for leg in c["legs"]):
            continue
        try:
            saved.append(save_coupon(conn, "combo", c["legs"], c["total_price"],
                                     c["win_prob"], c["ev"], source="auto"))
        except GATE_ERRORS as e:
            elenen.append(gate_reason(e))
            print(f"  (kombine atlandi — {gate_reason(e)}: {e})")
            continue
        existing.add(sig)
        exposed.update(leg["match_id"] for leg in c["legs"])
    # Tekliler: EV-sirali ilk-gelen-alir yerine havuzun tamami pencere bazinda
    # dagitilir — %7 tavan ayni, ama butce EV/varyans orani en iyi adaylara
    # gider (top_singles pencere basina adet siniri olarak korunur).
    # RISK-03 tohumu: acik kuponlarin (az once kaydedilen kombineler dahil)
    # pencere kullanimi sayaclara islenir — dagitim 0'dan baslamaz.
    pool = [leg for leg in _pool(picks, min_prob)
            if _leg_signature([leg]) not in existing
            and leg["match_id"] not in exposed]
    for leg in allocate_singles(pool, max_per_window=top_singles,
                                seed=open_window_usage(conn)):
        try:
            saved.append(save_coupon(conn, "single", [leg], leg["price"],
                                     leg["p_est"], leg["ev"], source="auto"))
        except GATE_ERRORS as e:
            elenen.append(gate_reason(e))
            print(f"  (tekli atlandi — {gate_reason(e)}: {e})")
            continue
        existing.add(_leg_signature([leg]))
        exposed.add(leg["match_id"])
    if elenen:
        # "Yeni kupon yok" ile "adaylar kapida elendi" ayni sey degildir.
        ozet = ", ".join(f"{n}x {r}" for r, n in
                         sorted(Counter(elenen).items()))
        print(f"  ({len(elenen)} aday kayit kapisinda elendi: {ozet})")
    return saved


def print_singles(singles: list[dict]) -> None:
    if not singles:
        print("Tek mac onerisi yok.")
        return
    print("\n--- Tek mac onerileri ---")
    for i, leg in enumerate(singles, 1):
        print(f"  {i}. {leg['date']}  {leg['match']}  [{leg['market']}/{leg['outcome']}]  "
              f"oran {leg['price']:.2f}  olasilik {leg['p_est']:.1%}  EV {leg['ev']:+.1%}")


def print_combos(combos: list[dict], saved_ids: list[int] | None = None,
                 notes: list[str | None] | None = None) -> None:
    if not combos:
        print("Kriterlere uyan kombine bulunamadi.")
        return
    print("\n--- Kombine onerileri ---")
    for i, c in enumerate(combos, 1):
        tag = ""
        if saved_ids:
            if saved_ids[i - 1]:
                tag = f" [kupon #{saved_ids[i-1]}]"
            else:
                # M8: atlama gerekcesi artik TEK sebebe sabit degil. Eskiden
                # her red "macinda acik kupon var" diye etiketleniyordu,
                # cunku yalniz ExposureError yakalaniyordu; kickoff/bayat
                # fiyat redleri artik ayni yola dustugu icin etiket de
                # gercek gerekceyi tasimali (yoksa kullaniciya yanlis
                # sebep gosterilir).
                neden = notes[i - 1] if notes else None
                tag = f" [atlandi: {neden or 'kayit kapisi'}]"
        print(f"\n  Kombine {i}: toplam oran {c['total_price']:.2f}, "
              f"tutma olasiligi {c['win_prob']:.1%}, EV {c['ev']:+.1%}{tag}")
        for leg in c["legs"]:
            print(f"    - {leg['date']}  {leg['match']}  [{leg['market']}/{leg['outcome']}]  "
                  f"oran {leg['price']:.2f}  olasilik {leg['p_est']:.1%}")
