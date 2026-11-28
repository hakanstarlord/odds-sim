"""The Odds API (the-odds-api.com) istemcisi: yaklasan maclar + guncel oranlar.

Plan ayda 20.000 kredi verir (2026-08-24'ten beri "20K" kademesi; oncesi
ucretsiz 500'du). Tavanin TEK KAYNAGI panel.ODDS_API_TAVAN'dir — buradaki
sayi anlatidir, karar ondan okunur. Anahtar .env dosyasindaki
ODDS_API_KEY'den okunur.
"""

import os
from typing import Any
from datetime import datetime, timezone

import requests

from . import http_client
from . import ingest_validation
from . import zaman

BASE_URL = "https://api.the-odds-api.com/v4"

# The Odds API sport_key -> bizim lig kodumuz (football-data.co.uk ile ayni)
SPORT_KEYS = {
    "soccer_epl": "E0",
    "soccer_germany_bundesliga": "D1",
    "soccer_spain_la_liga": "SP1",
    "soccer_italy_serie_a": "I1",
    "soccer_france_ligue_one": "F1",
    "soccer_netherlands_eredivisie": "N1",
    "soccer_portugal_primeira_liga": "P1",
    "soccer_belgium_first_div": "B1",
    "soccer_turkey_super_league": "T1",
    "soccer_greece_super_league": "G1",
}


class OddsApiError(Exception):
    pass


def _api_key() -> str:
    key = os.environ.get("ODDS_API_KEY", "").strip()
    if not key:
        raise OddsApiError(
            "ODDS_API_KEY bulunamadi. https://the-odds-api.com adresinden ucretsiz "
            "anahtar alip proje kokundeki .env dosyasina ODDS_API_KEY=... olarak ekleyin "
            "(.env.example dosyasini kopyalayabilirsiniz)."
        )
    return key


# Donus tipi list|dict: `/sports/{key}/odds` ve `/sports/{key}/events`
# LISTE dondurur, tek-olay ucu (`/events/{id}/odds`) DICT — json_response
# da (list, dict) ikilisini kabul ediyor. Eski `tuple[list, dict]`
# anotasyonu FIILEN YANLISTI (5. bagimsiz inceleme, H4): tek-olay yolunda
# dogru calisan kodu tip denetiminde hatali gosteriyordu ve
# validate_odds_event zaten dict sart kosuyor.
def _get(path: str, **params) -> tuple[list | dict, dict]:
    correlation = ingest_validation.request_id()
    params["apiKey"] = _api_key()
    try:
        resp = http_client.get(
            f"{BASE_URL}{path}", params=params,
            max_response_bytes=ingest_validation.MAX_RESPONSE_BYTES)
    except requests.RequestException:
        raise OddsApiError(
            f"The Odds API ag hatasi (istek kimligi: {correlation})."
        ) from None
    if resp.status_code == 401:
        raise OddsApiError("API anahtari gecersiz (401). .env dosyasindaki ODDS_API_KEY'i kontrol edin.")
    if resp.status_code >= 400:
        raise OddsApiError(
            f"The Odds API HTTP {resp.status_code} dondurdu "
            f"(istek kimligi: {correlation})."
        )
    try:
        data = ingest_validation.json_response(resp, "the-odds-api", (list, dict))
        snapshot_hash = ingest_validation.snapshot_json("the-odds-api", data)
    except (ingest_validation.IngestValidationError, OSError):
        raise OddsApiError(
            f"The Odds API yaniti guvenlik dogrulamasindan gecemedi "
            f"(istek kimligi: {correlation})."
        ) from None
    quota = {k: resp.headers.get(k) for k in ("x-requests-remaining", "x-requests-used")}
    quota["snapshot_sha256"] = snapshot_hash
    quota["provider_date"] = resp.headers.get("date")
    return data, quota


def record_quota(conn, quota: dict) -> bool:
    """Saglayicinin bildirdigi KALAN istek hakkini kalici yazar.

    Bu sayi bugune dek yalnizca ekrana ve gunluge basiliyordu; panelin
    "aylik kota" karti bu yuzden PLAN TAHMINI gostermek zorundaydi ve
    2026-07-26 turunda ilerleme cubugu "olcum degil" gerekcesiyle
    kaldirilmisti. Olcum aslinda VARDI, atiliyordu (odds_api.py:49).

    Basligi gelmeyen/bozuk yanitta HICBIR SEY yazilmaz — eski deger bayat
    gorunmesin diye zaman damgasi da guncellenmez. Doner: yazildi mi.
    """
    from . import db

    try:
        kalan = int(str(quota.get("x-requests-remaining")).strip())
    except (TypeError, ValueError):
        return False
    db.set_meta(conn, "odds_api_remaining", str(kalan))
    try:
        db.set_meta(conn, "odds_api_used",
                    str(int(str(quota.get("x-requests-used")).strip())))
    except (TypeError, ValueError):
        pass
    db.set_meta(conn, "odds_api_quota_at",
                zaman.utc_now_iso())
    if quota.get("snapshot_sha256"):
        db.set_meta(conn, "odds_api_snapshot_sha256", str(quota["snapshot_sha256"]))
    if quota.get("provider_date"):
        db.set_meta(conn, "odds_api_provider_date", str(quota["provider_date"])[:100])
    return True


def _upsert_event(conn, league: str, ev: dict) -> int:
    """API event'ini mac kaydina yazar; fikstur tarih degisikligini once
    mevcut kayda uygular (align) ki kopya mac/hayalet kayit olusmasin."""
    from . import db

    db.align_scheduled_match(
        conn, league=league, match_date=ev["commence_time"],
        home_team=ev["home_team"], away_team=ev["away_team"],
        external_id=ev["id"])
    return db.upsert_match(
        conn, league=league, match_date=ev["commence_time"],
        home_team=ev["home_team"], away_team=ev["away_team"],
        status="scheduled", source="the-odds-api", external_id=ev["id"])


def _fetch_event_market(conn, sport_keys, api_market, db_market, outcome_fn,
                        max_events=None, regions="eu") -> None:
    """Event ucundan mac basina 1 istekle ek market ceker (btts, korner...).

    regions varsayilani eu; korner yolu CORNER_REGIONS gecirir (iki korner
    yolu — fetch_corners ve fetch_corner_events — ayni buro evrenine
    yazmali, yoksa ayni market iki farkli derinlikte gorunur)."""
    from . import db

    fetched_at = zaman.utc_now_iso()
    for sport_key in sport_keys:
        league = SPORT_KEYS.get(sport_key, sport_key)
        events, _ = _get(f"/sports/{sport_key}/events")
        try:
            events, elenen = ingest_validation.valid_odds_events(events)
        except ingest_validation.IngestValidationError as exc:
            print(f"UYARI {league} ({sport_key}): yanit dogrulamadan gecmedi, "
                  f"lig atlandi - {exc}")
            continue
        if elenen:
            print(f"  UYARI {league}: {elenen} olay dogrulamadan gecmedi, atlandi")
        if max_events:
            events = events[:max_events]
        n_odds = n_tekrar = 0
        quota: dict = {}
        for ev in events:
            data, quota = _get(f"/sports/{sport_key}/events/{ev['id']}/odds",
                               regions=regions, markets=api_market,
                               oddsFormat="decimal")
            try:
                suzgec = yuk_suzgeci_sec(api_market)
                if suzgec is not None:
                    data = suzgec(data)
                data = ingest_validation.validate_odds_event(data)
            except ingest_validation.IngestValidationError as exc:
                # Istek zaten harcandi; bozuk olayi atlayip devam etmek
                # kotayi bosa yakmaktan iyidir.
                print(f"  UYARI {league}/{ev['id']}: olay dogrulamadan "
                      f"gecmedi, atlandi - {exc}")
                continue
            match_id = _upsert_event(conn, league, ev)
            for bookmaker in data.get("bookmakers", []):
                fiyatlar, tekrar = tekil_fiyatlar(
                    bookmaker, api_market, lambda o: outcome_fn(o, ev))
                n_tekrar += tekrar
                for name, price in fiyatlar.items():
                    db.insert_odds(conn, match_id, bookmaker["key"], db_market,
                                   name, price, fetched_at)
                    n_odds += 1
        conn.commit()
        record_quota(conn, quota)
        print(f"{league} ({sport_key}): {len(events)} mac icin {n_odds} "
              f"{db_market} orani kaydedildi "
              f"(kalan istek hakki: {quota.get('x-requests-remaining')})")
        if n_tekrar:
            print(f"  SERH: {n_tekrar} tekrarli sonuc tekillestirildi "
                  "(ayni buro ayni secime birden cok fiyat gonderdi; EN DUSUK "
                  "alindi — bkz. odds_api.tekil_fiyatlar)")


def tekil_fiyatlar(bookmaker: dict, market_key: str, ad_fn,
                   fiyat_fn=float) -> tuple[dict[str, float], int]:
    """Bir BURONUN bir marketindeki sonuclari {ad: fiyat} olarak tekillestirir.

    >>> NEDEN VAR (2026-09-01, olculdu — rapor
        raporlar/korner_bolge_ayristirmasi_2026-09-01.md §6):
    Bes bolgeli korner cekimi `fanduel`'i ilk kez akisa soktu ve fanduel
    TEK market nesnesinde IKI FIYAT MERDIVENI gonderiyor: 49 outcome,
    25 (name, point) anahtarinin 24'u CIFT, iki farkli fiyatla. Outcome'lar
    yalniz name/point/price tasidigi icin iki merdiven AYIRT EDILEMEZ.
    `db.insert_odds` INSERT OR IGNORE oldugundan ve UNIQUE anahtar
    (match_id, bookmaker, market, outcome, fetched_at) oldugundan, o güne
    kadar PAYLOAD SIRASINDAKI ILK fiyat sessizce kazaniyordu.

    SORUN "YANLIS FIYAT" DEGIL, "KEYFI FIYAT": secim payload sirasina
    bagliydi, yeniden uretilebilir degildi ve gerekcelendirilemiyordu.
    Olculen etki konsensuste DEGIL (shin devig marj farkini sonduruyor,
    ort |dp| 0.00055) ama EN IYI FIYATTA gercek: ort |fark| 0.032, maks
    0.12, ve fanduel 21 over hucresinin 9'unda en iyi fiyati veren buro.
    EV = p_est*best-1 oldugu icin p_est~0.5'te bu ort 3.2 / maks 6.0 EV
    puani demek (min_ev kapisi 2.00). Olculen somut vaka: Celta 9.5 over
    A=2.52 (MAX_PRICE_CORNERS ustu, kupon disi) vs B=2.40 (alti, uygun) —
    payload sirasi AYAGIN UYGUNLUGUNU ceviriyordu.

    >>> KURAL: EN DUSUK FIYAT KAZANIR. Gerekce, deponun fiyat duruslugu
    doktrini: alinabilirligi DOGRULANMAMIS bir fiyattan EV uretmek
    `bookmaker='max'` sentetik-maksimum kaygisinin (ve ana metrigin
    DORDUNCU SERHI'nin) TEK BURO ICINDE tekrari olurdu. Iki merdivenden
    hangisinin oynanabilir oldugunu bilmiyoruz; en dusuk fiyat, en
    savunulabilir iddiadir. Secim ARTIK DETERMINISTIK ve payload sirasindan
    BAGIMSIZ — asil duzeltilen kusur budur.

    Tekillestirme buro+market duzeyindedir (ayni anahtarli BIRDEN COK
    market nesnesi gelirse onlar da birlesir); olculen fanduel tek nesne
    gonderiyordu ama kural genis tutuldu.

    ad_fn(outcome) -> sonuc adi ya da None (None atlanir).
    fiyat_fn(ham) -> float (cagiran dogrulayici gecirebilir).
    Doner: ({ad: fiyat}, collapse_edilen_tekrar_sayisi).
    """
    fiyatlar: dict[str, float] = {}
    tekrar = 0
    for market in bookmaker.get("markets", []):
        if market.get("key") != market_key:
            continue
        for outcome in market.get("outcomes", []):
            ad = ad_fn(outcome)
            if ad is None:
                continue
            deger = fiyat_fn(outcome["price"])
            if ad in fiyatlar:
                tekrar += 1
                if deger < fiyatlar[ad]:
                    fiyatlar[ad] = deger
            else:
                fiyatlar[ad] = deger
    return fiyatlar, tekrar


def _alt_totals_outcome(o):
    """'over2.5' bicimli sonuc adi — bulk totals ile AYNI bicim.

    Ad bicimi bilerek AYNI, ama market adi (`alt_totals`) AYRI: boylece iki
    kaynak yan yana ANALIZ EDILEBILIR (ayni ad uzayi) ama defterde ve karar
    akisinda KARISMAZ. point'siz outcome yazilmaz (cizgisiz totals anlamsiz).
    """
    point = o.get("point")
    if point is None:
        return None
    return f"{o['name'].strip().lower()}{point}"


def _corner_outcome(o, _ev):
    """'over9.5' bicimli sonuc adi — fetch_corners ve kapsamli korner
    yolu (fetch_corner_events) AYNI cevirici ile yazar; ayrisirlarsa ayni
    market iki farkli sonuc-ad evreni olusturur ve value konsensusu kurulamaz."""
    point = o.get("point")
    if point is None:
        return None
    return f"{o['name'].strip().lower()}{point}"


# ---- KART marketi (2026-09-06, Hakan "onerilenleri uygula"): korner
# paketinin IKIZI. Uretici odds_sim.kart_model (SP1/F1), protokol
# raporlar/kart_sinav_protokolu_2026-09-06.md. Ayni bolge seti
# (CORNER_REGIONS), ayni kota tabani, ayni hedefleme disiplini; fark yalniz
# market anahtari ve YARIM CIZGI suzgeci.
KART_API_MARKET = "alternate_totals_cards"
KART_DB_MARKET = "cards"


def _card_outcome(o, _ev):
    """'over4.5' bicimli kart sonucu — YALNIZ YARIM cizgi (x.5).

    Pinnacle kart marketinde TAM cizgi (3.0/4.0/5.0) de kote eder ve tam
    cizgi PUSH tasir: settle'in ikili (over/under) sozlesmesiyle cozulemez,
    deger analizi de p(push) olmadan yanlis EV uretir (alternate totals
    cizgi sinifi serhi, 2026-09-01). Tam cizgi fail-closed DUSER."""
    point = o.get("point")
    if point is None:
        return None
    try:
        p = float(point)
    except (TypeError, ValueError):
        return None
    if abs(p - round(p)) < 1e-9:
        return None
    return f"{o['name'].strip().lower()}{point}"


def _yuk_suzgeci_kur(api_market: str, cizgiler):
    """Olay yukunu tek marketin MODEL CIZGILERINE indirgeyen suzgec uretir —
    `validate_odds_event`ten ONCE uygulanir. CANLIDA OLCULDU (2026-09-06):
    alternate merdivenlerinin uc basamaklari (kart 0.5/6.5, korner 6.5/14.5
    gibi) 1,00 gibi sinir-disi fiyat tasiyor ve dogrulama BUTUN olayi
    reddediyordu — istek harcanmis, kullanilan cizgiler (4.5 / 9.5) de
    kaybolmus oluyordu (ilk kart kesfinde 3/9; korner nobeti 05/06-09'da
    Roma-Atalanta, Parma-Monza, Getafe-Celta). Kullanilmayan basamaklari
    atmak bilgi kaybetmez: predictions yalniz LINES'i tasir, value_picks
    tahminle JOIN'ler, pin defteri ve CLV o satirlardan okur. Digger
    marketlere DOKUNMAZ (ayni yukte alt_totals varsa oldugu gibi kalir)."""
    izinli = {float(x) for x in cizgiler}

    def suz(data: dict) -> dict:
        for bookmaker in data.get("bookmakers", []) or []:
            for market in bookmaker.get("markets", []) or []:
                if not isinstance(market, dict) or market.get("key") != api_market:
                    continue
                outcomes = market.get("outcomes")
                if isinstance(outcomes, list):
                    market["outcomes"] = [
                        o for o in outcomes
                        if isinstance(o, dict) and _point_float(o.get("point")) in izinli]
        return data

    return suz


def yuk_suzgeci_sec(api_market: str):
    """Market anahtari -> dogrulama-oncesi yuk suzgeci, yoksa None. Yalniz
    MODEL cizgisi olan marketler: korner (`corners.LINES`; Hakan "korner'e
    de tasi", 2026-09-06) ve kart (`cards.LINES`). `alternate_totals`
    (arastirma akimi) BILEREK yok — merdivenin TAMAMI okunur, cizgi suzgeci
    oranin amacini bozar; ayni sinif orada da olculdu (06-09: 34 olay),
    cozumu ayri karar."""
    from . import cards, corners

    cizgiler = {KORNER_API_MARKET: corners.LINES,
                KART_API_MARKET: cards.LINES}.get(api_market)
    return None if cizgiler is None else _yuk_suzgeci_kur(api_market, cizgiler)


def _kart_yuk_suzgeci(data: dict) -> dict:
    return yuk_suzgeci_sec(KART_API_MARKET)(data)


def _korner_yuk_suzgeci(data: dict) -> dict:
    return yuk_suzgeci_sec(KORNER_API_MARKET)(data)


def _point_float(point) -> float | None:
    try:
        return float(point)
    except (TypeError, ValueError):
        return None


KORNER_API_MARKET = "alternate_totals_corners"
KORNER_DB_MARKET = "corners"


def fetch_corners(conn, sport_keys: list[str], max_events: int | None = None) -> None:
    """Toplam korner alt/ust oranlarini ceker (mac basina 1 istek/bolge)."""
    _fetch_event_market(conn, sport_keys, KORNER_API_MARKET, KORNER_DB_MARKET,
                        _corner_outcome, max_events, regions=CORNER_REGIONS)


def fetch_ht(conn, sport_keys: list[str], max_events: int | None = None) -> None:
    """Ilk yari 1X2 oranlarini ceker (mac basina 1 istek)."""
    def outcome_fn(o, ev):
        return {ev["home_team"]: "H", ev["away_team"]: "A",
                "Draw": "D"}.get(o["name"])
    _fetch_event_market(conn, sport_keys, "h2h_h1", "ht_1x2",
                        outcome_fn, max_events)


def fetch_btts(conn, sport_keys: list[str], max_events: int | None = None) -> None:
    """KG (karsilikli gol) oranlarini ceker (mac basina 1 istek)."""
    def outcome_fn(o, _ev):
        return o["name"].strip().lower()
    _fetch_event_market(conn, sport_keys, "btts", "btts", outcome_fn, max_events)


# Bulk cekimin DB'ye yazdigi market adlari. API tarafi BULK_MARKETS
# ("h2h,totals,spreads"), DB tarafi bu demettir (h2h -> '1x2'). AYRI durmak
# ZORUNDA cunku iki uzay farkli; ama AYRISMAMALARI da testle kilitli
# (test_closing: fetch_odds'un yazdigi market kumesi == BULK_DB_MARKETS).
# Tuketicisi closing_targets'in tazelik olcusudur: "kapanis cekimi gerekli
# mi" sorusu YALNIZ bulk'un yazdigi marketlerden yanitlanabilir.
BULK_DB_MARKETS = ("1x2", "totals", "spreads")

# Kapanis penceresi: kickoff'a bu kadar kala yapilan cekim "kapanis" sayilir.
# monitor.clv_report gercek-kapanis tanimini da BURADAN alir (Y-05): pencere
# disinda kalan (or. sabah) cekim CLV referansi olamaz — alinan fiyat zaten
# kitaplar-arasi en iyi oldugundan sabah Pinnacle'ina kiyas sahte pozitif uretir.
CLOSING_WINDOW_HOURS = 3.0


def closing_targets(conn, window_hours: float = CLOSING_WINDOW_HOURS,
                    min_gap_minutes: float = 90.0, now=None) -> list[str]:
    """Kapanis cekimi gereken ligler.

    Kriterler: onumuzdeki window_hours icinde baslayacak ve son oran
    cekimi min_gap_minutes'ten eski maclar. CLV beat rate'in referansi
    mactan hemen onceki cekimdir; gunde tek sabah cekimiyle referans bahis
    fiyatinin kendisi olur ve metrik anlamsizlasir.

    KUPON SARTI KALDIRILDI (2026-08-31, Hakan karari "kota degerlendirme
    paketi"): eski hedefleme yalniz ACIK KUPONLU maclari kapsiyordu —
    kuponsuz macin kapanis fiyati deftere hic girmiyor ve her gun sessizce
    buharlasiyordu (fiyat efemerdir, kickoff sonrasi alinamaz). Simdi
    penceredeki TUM maclarin kapanisi cekilir: boylece HER tahmin
    kapanisla kiyaslanabilir (kupon acmadan "sanal CLV" arastirma evreni)
    ve golge defterin "kapanisa karsi olculemez" siniri kalkar. CLV
    KAPISININ formulu/evreni DEGISMEDI — kapi yine yalniz gercek auto
    ayaklardan okur (monitor.clv_report); bu genisletme olcum evrenini
    buyutur, kapiyi degil. Penceresinde mac yoksa istek harcanmaz.
    Maliyet olcumu: pencere 2h + min_gap 90dk ile mac basina en fazla ~2
    bulk cekim; 20K plan altinda tahmini ~500-900 kredi/ay.
    """
    from datetime import timedelta

    now = now or datetime.now(timezone.utc)
    rows = conn.execute(
        """SELECT id, league, match_date FROM matches
           WHERE status = 'scheduled'"""
    ).fetchall()

    def parse(ts):  # 'YYYY-MM-DDTHH:MM(:SS)Z' -> aware datetime
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))

    leagues: list[str] = []
    for mid, league, match_date in rows:
        try:
            kickoff = parse(match_date)
        except ValueError:
            continue
        if not (now < kickoff <= now + timedelta(hours=window_hours)):
            continue
        # >>> MARKET SUZGECI ZORUNLU (2026-09-01, adversaryel turda bulundu ve
        # BIREBIR uretildi). Bu sorgu suzgecsizdi ve "yeterince taze cekim
        # var" olcusunu HERHANGI bir market satirindan okuyordu — oysa
        # kapanis cekimi BULK'tur (fetch_odds: 1x2 + totals + spreads) ve
        # bir korner/alt_totals satiri o soruyu YANITLAMAZ.
        # SOMUT ZARAR: 2026-08-31'de `korner_gunici_kesif` fetch-closing'in
        # ICINE girdi; T aninda yazdigi korner satiri T+30 ve T+60
        # kosumlarinin kapanis cekimini min_gap boyunca BASTIRIYORDU.
        # Kapanis fiyati EFEMERDIR (kickoff sonrasi alinamaz) ve CLV
        # kapisini besler: monitor.clv_report referansi bulamadigi ayagi
        # dropna ile duserir, kapsam on-sarti CLV_MIN_COVERAGE=%80 ve
        # formul v1.6.5'te DONDURULMUS — yani payda bukulemez, cozum
        # kapanisi CEKMEKTIR.
        # Kardes fonksiyonlarin HEPSI zaten market-suzgecliydi
        # (corner_targets, corner_closing_targets, alt_totals_targets,
        # coupon._assert_current_odds); tek istisna burasiydi.
        last = conn.execute(
            f"""SELECT MAX(fetched_at) FROM odds
                WHERE match_id = ? AND fetched_at != 'closing'
                      AND market IN ({','.join('?' * len(BULK_DB_MARKETS))})""",
            (mid, *BULK_DB_MARKETS)).fetchone()[0]
        if last:
            try:
                if parse(last) >= now - timedelta(minutes=min_gap_minutes):
                    continue  # yeterince taze cekim var
            except ValueError:
                pass
        if league not in leagues:
            leagues.append(league)
    return leagues


# ---- Korner akisi (2026-08-18, Hakan karari) --------------------------------
# Korner orani bulk cekime EKLENEMEZ (saglayici ek marketleri yalniz event
# ucundan verir, mac basina 1 istek/bolge). UC KAPSAMLI yol vardir (ucuncusu
# 2026-08-31'de eklendi) ve ucu de hedefi DB'den kurar — /events listelemesi
# bile yapilmaz, cunku hedef maclarin external_id'si zaten fixture satirinda:
#   corner_targets          gunluk KESIF (daily) — 36h pencere + 20h tazelik
#                           + kota tabani. FD durumu RAPOR EDILIR, cekimi
#                           DURDURMAZ (kapi 2026-08-31'de save_coupon'a
#                           tasindi).
#   korner_gunici_kesif     GUN ICI KESIF (fetch-closing icinde) — 2h tur
#                           kadansi + 14h dar pencere + kota tabani; daily'nin
#                           dustugu/atladigi gunler icin IKINCI SANS.
#   corner_closing_targets  KAPANIS — yalniz acik korner ayakli maclar;
#                           kota tabanina BILEREK tabi degil (az istektir ve
#                           acik kuponun CLV butunlugunu korur)
# CLV NEDEN ZORUNLU PARCA: monitor.clv_report kapanis referansini ayagin
# KENDI marketinden arar ve kapanissiz ayagi dusurur (dropna); dusen ayak
# clv_n'e girmez ama N paydasinda kalir -> kapsam on-sarti (clv_n/n >= %80)
# korner payi buyudukce YAPISAL kilitlenirdi. Formul v1.6.5'te donduruldu,
# payda degistirilemez — cozum korner kapanisini CEKMEKTIR, formulu bukmek
# degil.

# Kesif cekimi icin aylik kota tabani. Korner EN DUSUK oncelikli markettir:
# taban, temel oran cekimi + kapanis cekimleri (CLV) + skor cekimlerinin
# kotasiz kalmamasi icindir.
#
# 150 DEGISMEDI ama ARITMETIGI 2026-08-24'te duzeldi: eski yorum "~2 gunluk
# pay (olculen plan ~320/ay, gunluk ~11)" diyordu ve o rakam sezon ONCESI
# (mac yokken) olculmustu. Sezon acikken gercek tuketim 42-44 kredi/gun —
# yani 150 fiilen ~3,4 gunluk rezerv, ORIJINAL NIYETI (~2 gun) hala
# karsiliyor, o yuzden sayi yerinde birakildi.
#
# 20K plani altinda taban PRATIKTE hic baglayici degildir (kalan ~20.000);
# sigorta ileriye donuktur — plan dususu ya da beklenmedik tuketim
# patlamasi halinde korner, temel akistan ONCE kesilir.
# Olcum daily'de fetch_odds'tan hemen sonra okundugu icin dakikalar tazedir.
#
# >>> IKI TUKETICISI VAR (2026-09-01): korner kesfi VE alt_totals merdiveni.
# Ad korner'e ozgu kaldi cunku ucuncu bir kopya acmak (ALT_TOTALS_KOTA_TABANI)
# tek-kaynak ilkesini deler; anlami "en dusuk oncelikli ARASTIRMA akimlari
# ayni rezervi paylasir"dir. Iki akim tabani BAGIMSIZ kontrol eder, yani
# ikisi de tek tek tabanin ustundeyken toplamlari rezervi asabilir — olcum
# bunun BUGUN baglayici olmadigini gosterdi (36h penceresinde gunluk ort.
# ~12 hedef = aylik ~350 kredi, kotanin %1,75) ve korner ONCE kosup
# record_quota ile taze olcum biraktigi icin alt_totals guncel kalani okur.
KORNER_KOTA_TABANI = 150

# FD arsivinin KABUL EDILEBILIR GECIKME tavani (saat). Korner ayagi hc+ac
# ile YALNIZ football-data ikizinden sonuclanir; arsiv N saat geride ise
# bugun acilan ayak da o kadar gec cozulur.
#
# DEGER TURETILDI, UYDURULMADI: settle.VOID_AFTER_HOURS ile AYNI (72).
# Gerekce, deponun kendi esigi — 72 saat, "sonucu hala gelmemis mac artik
# patolojiktir" siniri olarak zaten orada tanimli. Korner ayaginin cozum
# suresi de ayni olcuye tabi olmali. Ayni kalip MAX_PRICE_CORNERS =
# MAX_PRICE_TOTALS'ta kullanildi: kendi kaniti olmayan yeni eksen,
# ailesinin yerlesik sabitini miras alir.
#
# DOGRUDAN `settle.VOID_AFTER_HOURS` YAZILAMAZ: settle zaten odds_api'yi
# ithal eder, modul duzeyinde ters ithal DONGU olurdu. Bu yuzden deger
# AYNALANIR ve esitlik testle kilitlenir (test_korner_akisi).
KORNER_FD_MAX_GECIKME_SAAT = 72

# Korner event cekimlerinin BOLGE seti (2026-08-31 bolge sondasi; Hakan
# onayi "onerdigin sirayla uygula"). O gune kadar TUM kod yollari
# regions=eu ile kosuyordu ve 2026-08-28'in "buro duvari saglayici geneli"
# sondasi da regions=eu ileydi — yani hukum yalniz EU'nun fotografiydi.
# BES BOLGEYLE OLCULDU (Lecce-AS Roma, kickoff-6h, 15 kredi): korner
# eu'da 1 buro (pinnacle) -> bes bolgede 11 buro (draftkings, fanduel,
# betmgm, betfair_ex_uk, betrivers, espnbet, ...). Duvar saglayici degil
# BOLGE SABITIYDI. Kredi maliyeti mac basina 1 -> 5 (markets x regions);
# karsiliginda value.MIN_BOOKMAKERS=3 konsensus esigi (DEGISMEDI) korner
# icin ILK KEZ saglanabilir hale gelir — 2026-08-18'de acilan kanit
# zincirinin tasarlanmis davranisi. YALNIZ event-bazli korner cekimleri:
# bulk (1x2+totals) eu kalir, orada 26/17 buro zaten var ve bolge
# katsayisi krediyi bosa katlardi. us fiyatlari ICRA fiyati degildir
# (icra Nesine'den olculur, pin defteri); konsensus girdisidir.
CORNER_REGIONS = "eu,us,us2,uk,au"


def korner_kota_uygun(conn) -> tuple[bool, int | None]:
    """(kesif cekimi yapilabilir mi, olculen kalan istek).

    Olcum YOKSA uygun sayilir (fail-open, bilerek): ilk basarili cekim
    olcumu yazar ve bir sonraki kosum gercek sayiyla karar verir; olcumsuz
    fail-closed olsaydi korner akisi hic baslayamazdi. Bozuk meta ayni
    sebeple uygun sayilir.
    """
    from . import db

    raw = db.get_meta(conn, "odds_api_remaining")
    if raw is None:
        return True, None
    try:
        kalan = int(str(raw).strip())
    except (TypeError, ValueError):
        return True, None
    return kalan >= KORNER_KOTA_TABANI, kalan


def corner_targets(conn, leagues, within_hours: float,
                   now=None, db_market: str = "corners",
                   etiket: str = "korner") -> list[tuple[str, str]]:
    """Gunluk korner kesif hedefleri: (sport_key, event_id) ciftleri.

    2026-09-06: `db_market`/`etiket` ile KART kesfi de ayni fonksiyonu
    kullanir (card_targets sarmalayicisi) — hedefleme disiplini tek yerde.

    Uc suzgec, ucu de ISTEK HARCAMADAN (salt DB):
    - kickoff <= within_hours (cagiran value.MAX_ODDS_AGE_H gecirir: daha
      erken cekilen fiyat kupon aninda zaten bayat kapisina takilirdi,
      istek bosa giderdi)
    - ayni macin korner orani son 20 saatte cekilmisse atla (bu fonksiyon
      DAILY'den gunde bir cagrilir; 20 < 24 olmasi kasitli — 24 olsaydi
      dunku 09:00 cekimi bugunku rutinde "taze" sayilir, fiyat 48 saate
      yaslanirdi). NOT: korner cekimi 2026-08-31'den beri gun ICINDE de
      olur (korner_gunici_kesif, fetch-closing icinde, 2h tur kadansi) —
      o yol AYNI 20 saatlik olcuyu paylasir, yani "gunde bir" bu
      fonksiyonun CAGRILMA kadansidir, korner akisinin tamami degil.
    FD ARSIV DURUMU RAPOR EDILIR, CEKIMI DURDURMAZ (2026-08-31: kapi
    coupon.save_coupon'a TASINDI — bkz. coupon.CornerSettlementError).
    Gerekce olculdu: oran EFEMERDIR (kickoff sonrasi ALINAMAZ) ve risk
    cekimde degil AYAK ACMADA dogar; ayrica cekim tarafinda olcu bir
    TAHMINDIR ve tutturamadi (5 mac kapiyi gecerek cekildi, FD sonradan
    durunca cozulemez kaldi), oysa kayit aninda ayni olcu TESPITTIR.
    Cekimi kapatmak ayrica pin olcum defterini de besleyemiyordu; o defter
    anlik sonuclandirma istemez, kupon yolu ister.
    """
    from datetime import timedelta

    from . import football_data_uk

    now = now or datetime.now(timezone.utc)
    sport_by_league = {v: k for k, v in SPORT_KEYS.items()}
    season = football_data_uk.latest_season_code()
    targets: list[tuple[str, str]] = []
    for lg in sorted(leagues):
        sport = sport_by_league.get(lg)
        if sport is None:
            continue
        fd_son = football_data_uk.arsiv_ufku(conn, lg, season)
        gecikme = (None if fd_son is None
                   else football_data_uk.arsiv_gecikmesi(fd_son, now))
        if fd_son is None:
            print(f"  {lg}: FD {season} arsivi henuz akmiyor — {etiket} FIYATI "
                  "yine de cekilir (oran efemerdir, kickoff sonrasi "
                  "ALINAMAZ); ayak acma kapisi coupon.save_coupon'dadir")
        elif gecikme is None or gecikme > KORNER_FD_MAX_GECIKME_SAAT:
            olculdu = "cozulemedi" if gecikme is None else f"{gecikme:.0f} saat"
            print(f"  {lg}: FD {season} arsivi GERIDE (son mac {fd_son}, "
                  f"{olculdu} > tavan {KORNER_FD_MAX_GECIKME_SAAT} saat) — "
                  f"{etiket} FIYATI yine de cekilir; bu arsiv ilerlemeden ayak "
                  "ACILAMAZ (coupon.save_coupon fail-closed reddeder)")
        rows = conn.execute(
            """SELECT id, external_id, match_date FROM matches
               WHERE league = ? AND status = 'scheduled'
                     AND external_id IS NOT NULL""", (lg,)).fetchall()
        for mid, ext, md in rows:
            try:
                kickoff = datetime.fromisoformat(str(md).replace("Z", "+00:00"))
            except ValueError:
                continue
            if not (now < kickoff <= now + timedelta(hours=within_hours)):
                continue
            last = conn.execute(
                """SELECT MAX(fetched_at) FROM odds
                   WHERE match_id = ? AND market = ?
                         AND fetched_at != 'closing'""", (mid, db_market)).fetchone()[0]
            if last:
                try:
                    son = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
                    if son >= now - timedelta(hours=20):
                        continue
                except ValueError:
                    pass
            targets.append((sport, str(ext)))
    return targets


def card_targets(conn, leagues, within_hours: float, now=None) -> list[tuple[str, str]]:
    """Gunluk KART kesif hedefleri — corner_targets'in kart ikizi (ayni
    pencere, ayni 20 saatlik tazelik, ayni FD raporu)."""
    return corner_targets(conn, leagues, within_hours, now=now,
                          db_market=KART_DB_MARKET, etiket="kart")


# Gun ici kesif turu kadansi (2026-08-31): fetch-closing her 30 dk kosar;
# tur damgasi (meta: korner_gunici_son) olmadan ayni maca gunde ~28 istek
# atilabilirdi. 2 saatlik tur araligi bunu mac basina ~2-7'ye sinirlar,
# 14 saatlik dar pencere de hedefi bugunun maclariyla tutar.
#
# >>> GEREKCE DUZELTMESI (2026-09-01, historical sondasi — rapor
# raporlar/historical_odds_sondasi_2026-09-01.md §7): bu blogun ilk hali
# "korner marketi MAC GUNU ACILIR, acilmadan atilan istek bos doner"
# diyordu. OLCUM BUNU DESTEKLEMEDI: Agustos ornekleminin 6 macinin
# 6'sinda da mac gunu 05:55Z'de market ACIKTI ve bes bolgede 8-10 buro
# tasiyordu. 08-31'de 4 macin ELLE cekilmek zorunda kalmasinin sebebi
# marketin kapali olmasi degil, o sabahki daily'nin FD on kosuluna
# takilmasiydi (kapi ayni gun oglen 8a16cce ile tasindi).
# TURUN KALAN MESRU ISLEVI: daily'nin dustugu/atladigi gunler icin IKINCI
# SANS ve 36h penceresine sonradan giren maclar. Kadans ve pencere
# sabitleri DEGISMEDI — degisen yalnizca bu gerekce cumlesidir.
KORNER_GUNICI_ARALIK_SAAT = 2.0
KORNER_GUNICI_PENCERE_SAAT = 14.0


def korner_gunici_kesif(conn, leagues, now=None, *, meta_key: str = "korner_gunici_son",
                        hedef_fn=None, cek_fn=None, etiket: str = "korner") -> int:
    """Gun ici korner KESIF turu (cmd_fetch_closing icinden; 2026-08-31).

    2026-09-06: `meta_key`/`hedef_fn`/`cek_fn`/`etiket` ile KART turu da
    ayni kadans ve kota disiplinini kullanir (kart_gunici_kesif).

    Gerekcesi: 2026-08-31'de bugunun 4 maci ELLE cekilmek zorunda kaldi —
    kesif YALNIZ 09:00 daily'de kosuyordu ve ayni gun ikinci deneme
    yapisal olarak yoktu.
    >>> IKI GEREKCE CUMLESI 2026-09-01'de OLCUMLE DUZELTILDI (kod ayni):
    (a) "market o saatte acik olmayabiliyor" CURUDU — Agustos ornekleminin
    6/6 macinda mac gunu 05:55Z'de market ACIKTI ve bes bolgede 8-10 buro
    tasiyordu; 09-03 SP1 macinin marketi kickoff'a 55 SAAT kala bile
    acikti. O 4 macin elle cekilmesinin sebebi marketin kapali olmasi
    DEGIL, o sabahki daily'nin FD on kosuluna takilmasiydi (kapi ayni gun
    oglen 8a16cce ile tasindi). NESINE icin "mac gunu acilir" DOGRU kalir
    (MTID=216, 31/31) — iki kaynak karistirilmamali.
    (b) "I1'in HIC korner fiyati cekilmedi sifiri" ARTIK SIFIR DEGIL: ayni
    gun oglen elle cekilen 4 macin 2'si I1'di; I1 bugun 20 evren / 2
    yakalanan / 18 kacan.
    TURUN KALAN MESRU ISLEVI: daily'nin dustugu/atladigi gunler icin
    IKINCI SANS + 36h penceresine sonradan giren maclar. Kaydedilen oran
    sayisini dondurur; tur zamani gelmediyse SESSIZ 0 (her 30 dk cagrilir,
    log supurulmesin).

    Damga fetch'ten ONCE ve `now`'DAN yazilir: istekten-once-artar kalibi
    (cekim kirilsa bile 30 dk'lik tekrar firtinasi olmaz) + "now
    enjeksiyonu YARIM olamaz" dersi (duvar saatinden yazilsaydi 2099
    fiksturlu testler kadansi hic olcemezdi). Hedefsiz tur da damga yazar:
    corner_targets'in FD serh satirlari closing.log'a her 30 dk'da degil
    tur kadansiyla dusmeli.
    """
    from datetime import timedelta

    from . import db

    now = now or datetime.now(timezone.utc)
    hedef_fn = hedef_fn or corner_targets
    cek_fn = cek_fn or fetch_corner_events
    son = db.get_meta(conn, meta_key)
    if son:
        try:
            son_dt = datetime.fromisoformat(str(son).replace("Z", "+00:00"))
            if son_dt > now - timedelta(hours=KORNER_GUNICI_ARALIK_SAAT):
                return 0
        except ValueError:
            pass  # bozuk damga tur engeli olamaz; kota tabani asagida durur
    uygun, kalan = korner_kota_uygun(conn)
    if not uygun:
        print(f"  gun ici {etiket} kesfi atlandi: kalan istek {kalan} < "
              f"taban {KORNER_KOTA_TABANI}")
        return 0
    targets = hedef_fn(conn, leagues,
                       within_hours=KORNER_GUNICI_PENCERE_SAAT, now=now)
    db.set_meta(conn, meta_key, now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    conn.commit()
    if not targets:
        return 0
    print(f"Gun ici {etiket} kesfi: {len(targets)} hedef")
    return cek_fn(conn, targets)


def kart_gunici_kesif(conn, leagues, now=None) -> int:
    """Gun ici KART kesif turu — korner_gunici_kesif'in ikizi (ayri tur
    damgasi `kart_gunici_son`; ayni kadans, pencere ve kota tabani)."""
    return korner_gunici_kesif(conn, leagues, now=now, meta_key="kart_gunici_son",
                               hedef_fn=card_targets, cek_fn=fetch_card_events,
                               etiket="kart")


def corner_closing_targets(conn, window_hours: float = CLOSING_WINDOW_HOURS,
                           min_gap_minutes: float = 90.0,
                           now=None, db_market: str = "corners") -> list[tuple[str, str]]:
    """Kapanis korner hedefleri: ACIK korner ayagi olan yakin maclar.

    closing_targets'in korner karsiligi — ama mac bazinda (bulk cekim
    korner tasimaz, event ucu sart). Taze cekim kontrolu YALNIZ korner
    marketine bakar: bulk kapanis (h2h+totals) ayni maca az once yazmis
    olsa da korner referansi ONDAN olusmaz, genel bir tazelik kontrolu
    korner cekimini yanlislikla atlatirdi.
    """
    from datetime import timedelta

    now = now or datetime.now(timezone.utc)
    sport_by_league = {v: k for k, v in SPORT_KEYS.items()}
    rows = conn.execute(
        """SELECT DISTINCT m.id, m.league, m.match_date, m.external_id
           FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           JOIN matches m ON m.id = l.match_id
           WHERE c.status = 'open' AND l.market = ?
                 AND m.status = 'scheduled' AND m.external_id IS NOT NULL""",
        (db_market,)).fetchall()
    targets: list[tuple[str, str]] = []
    for mid, lg, md, ext in rows:
        sport = sport_by_league.get(lg)
        if sport is None:
            continue
        try:
            kickoff = datetime.fromisoformat(str(md).replace("Z", "+00:00"))
        except ValueError:
            continue
        if not (now < kickoff <= now + timedelta(hours=window_hours)):
            continue
        last = conn.execute(
            """SELECT MAX(fetched_at) FROM odds
               WHERE match_id = ? AND market = ?
                     AND fetched_at != 'closing'""", (mid, db_market)).fetchone()[0]
        if last:
            try:
                son = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
                if son >= now - timedelta(minutes=min_gap_minutes):
                    continue
            except ValueError:
                pass
        targets.append((sport, str(ext)))
    return targets


def card_closing_targets(conn, window_hours: float = CLOSING_WINDOW_HOURS,
                         min_gap_minutes: float = 90.0,
                         now=None) -> list[tuple[str, str]]:
    """Kapanis KART hedefleri: ACIK kart ayagi olan yakin maclar
    (corner_closing_targets ikizi; CLV kapsam on-sarti icin ZORUNLU)."""
    return corner_closing_targets(conn, window_hours=window_hours,
                                  min_gap_minutes=min_gap_minutes, now=now,
                                  db_market=KART_DB_MARKET)


def fetch_corner_events(conn, targets: list[tuple[str, str]], *,
                        api_market: str = KORNER_API_MARKET,
                        db_market: str = KORNER_DB_MARKET, outcome_fn=None,
                        etiket: str = "Korner", yuk_suzgeci=None) -> int:
    """Verilen (sport_key, event_id) ciftlerinin korner oranlarini ceker.

    2026-09-06: `api_market`/`db_market`/`outcome_fn`/`etiket` ile KART
    cekimi de bu yolu kullanir (fetch_card_events) — tek olu olay, kota
    kaydi ve tekillestirme davranisi iki markette AYNI.

    Her hedef 1 istek. Tek olu/ertelenmis olay PARTIYI dusurmez (M8
    kalibi: beklenen saglayici reddi o hedefi atlar, kalanlar denenir —
    istek zaten harcanmis olabilir, kalanlari carcur etmemek icin degil,
    kalanlarin HAKKINI yemmemek icin). Kaydedilen oran sayisini dondurur.
    """
    from . import db

    if not targets:
        return 0
    outcome_fn = outcome_fn or _corner_outcome
    fetched_at = zaman.utc_now_iso()
    n_odds = n_ok = n_tekrar = 0
    quota: dict = {}
    for sport_key, event_id in targets:
        league = SPORT_KEYS.get(sport_key, sport_key)
        try:
            data, quota = _get(f"/sports/{sport_key}/events/{event_id}/odds",
                               regions=CORNER_REGIONS,
                               markets=api_market,
                               oddsFormat="decimal")
            suzgec = yuk_suzgeci if yuk_suzgeci is not None else yuk_suzgeci_sec(api_market)
            if suzgec is not None:
                data = suzgec(data)
            data = ingest_validation.validate_odds_event(data)
        except (OddsApiError, ingest_validation.IngestValidationError) as exc:
            print(f"  UYARI {league}/{event_id}: {etiket.lower()} cekimi atlandi - {exc}")
            continue
        match_id = _upsert_event(conn, league, data)
        for bookmaker in data.get("bookmakers", []):
            fiyatlar, tekrar = tekil_fiyatlar(
                bookmaker, api_market,
                lambda o: outcome_fn(o, data),
                fiyat_fn=lambda ham: ingest_validation.finite_number(
                    ham, name="outcome.price",
                    minimum=ingest_validation.MIN_DECIMAL_ODDS,
                    maximum=ingest_validation.MAX_DECIMAL_ODDS))
            n_tekrar += tekrar
            for name, price in fiyatlar.items():
                db.insert_odds(conn, match_id, bookmaker["key"], db_market,
                               name, price, fetched_at)
                n_odds += 1
        n_ok += 1
    conn.commit()
    record_quota(conn, quota)
    print(f"{etiket}: {n_ok}/{len(targets)} mac icin {n_odds} oran kaydedildi "
          f"(kalan istek hakki: {quota.get('x-requests-remaining')})")
    if n_tekrar:
        print(f"  SERH: {n_tekrar} tekrarli sonuc tekillestirildi (ayni buro "
              "ayni secime birden cok fiyat gonderdi; EN DUSUK alindi — "
              "olculen vaka fanduel, bkz. odds_api.tekil_fiyatlar)")
    return n_odds


def fetch_card_events(conn, targets: list[tuple[str, str]]) -> int:
    """Verilen olaylarin KART (alternate_totals_cards) oranlarini ceker —
    fetch_corner_events ikizi; yarim cizgi suzgeci _card_outcome'da."""
    return fetch_corner_events(conn, targets, api_market=KART_API_MARKET,
                               db_market=KART_DB_MARKET, outcome_fn=_card_outcome,
                               etiket="Kart")


# ---- Alternate totals merdiveni (2026-09-01, Hakan: "alternate totals'i yap")
# ARASTIRMA AKIMI — piyasanin TAM GOL DAGILIMI. Bulk `totals` marketiyle
# TAMAMLAYICIDIR, onun yerine gecmez; ikisi AYRI seyler olcer (olculdu,
# SP1 Real Sociedad-Celta, regions=eu):
#     totals            -> 14 buro, 1 cizgi (2.5)          [derin ama dar]
#     alternate_totals  ->  5 buro, 17 cizgi (0.5 ... 7.5)  [genis ama sig]
# >>> "BOYLE BIR REFERANS YOKTU" IDDIASI OLCULDU VE IKI PARCALI (2026-09-01
# adversaryel turu; ilk yazim tek parcaliydi ve YANLISTI):
#   (a) DERINLIK ZATEN VAR: bulk totals son 7 gunde ALTI cizgide
#       MIN_BOOKMAKERS=3'u geciyor (2.5->17 buro, 3.5->16, 1.5->13, 3.0->7,
#       2.0->6, 2.25->3) — yani "tek cizgi" ifadesi yanlisti ve ORTAK
#       cizgilerde bulk KESIN daha derindir (16-17 vs merdivenin 4-5'i).
#   (b) AMA TEK BURODAN TUTARLI MERDIVEN YOK: canli defterde ayni buronun
#       ayni macta birden cok cizgi verdigi gozlem SIFIR (45.493 grubun
#       0'i). Farkli cizgileri farkli burolardan toplamak DAGILIM vermez —
#       her biri baska bir kitabin gorusudur. Akimin gerekcesi budur:
#       TEK BURODAN TUTARLI EGRI.
#
# >>> CIZGI SINIFI SERHI — MERDIVENIN COGUNLUGU P(toplam>k) DEGILDIR ve
# naif okuma UC SINIFTA DA AYNI YONDE (yukari) yanlidir. Bu serh
# YAZILMADAN defteri acan analiz sistematik yanlis hukum uretir:
#   - YARIM cizgi (X.5): temiz, dogrudan P(toplam > k).
#   - TAM cizgi (2.0, 3.0): PUSH tasir. Olculdu: 3.0'da piyasa devig'i
#     0.4820, kosullu Poisson P(>3 | toplam != 3) 0.4821 (DORT HANE ayni);
#     gercek P(toplam>3) ise 0.3744 — naif okuma +0.1077 puan = %+28.8
#     yanli (n=325).
#   - CEYREK cizgi (2.25, 2.75, 3.25): Asya BOLUNMUS bahsi (yari alt/yari
#     ust cizgi), tek bir esige karsilik gelmez.
# Uc sinif outcome dizesinden AYIRT EDILEBILIR (nokta sonrasi .5 / .0 /
# .25-.75) ve analiz onlari AYRI islemelidir.
#
# NEDEN DEGERLI (cerceve 2026-09-01'de duzeltildi): merdiven, Dixon-Coles
# skor matrisinin PIYASA karsiligidir. AMA "kalibrasyonu teshis eder"
# demek YANLIS CERCEVELEMEYDI: iki bagimsiz Poisson'un toplami yine
# Poisson oldugu icin P(>2.5) sabitlendiginde merdivenin TAMAMI dort haneye
# kadar belirlenir (lambda_ev/lambda_dep orani 1.0->5.0 gezdirildiginde
# P(>3.5)/P(>4.5)/P(>5.5) yayilimi 0.0000-0.0001). Yani kuyrukta kalibre
# edilecek SERBESTLIK YOKTUR; merdivenin yapabilecegi sey POISSON AILESINI
# CURUTMEKTIR (piyasa egrisi Poisson kisitini ihlal ediyorsa model ailesi
# yanlistir). Bu daha zayif degil DAHA KESKIN bir sorudur.
# "MAX_GOALS sinifi" ibaresi de OLCUMLE DUSTU: P(>7.5) MAX_GOALS=10 ile
# 0.008130, =25 ile 0.008131 — devig-yontemi belirsizliginden (uc
# rungler'da 2 puana kadar) UC BUYUKLUK MERTEBESI kucuk.
#
# >>> KARAR AKISINA YAPISAL KAPALI (spreads emsali, olculdu):
#   - DB market adi 'alt_totals' AYRI tutulur; bulk 'totals' satirlariyla
#     KARISTIRILMAZ (ikisi farkli buro derinligi ve farkli cekim ani tasir —
#     ayni ada iki olcum sinifi).
#   - value._canonical_outcomes('alt_totals', ...) -> None, yani konsensus
#     HIC kurulamaz ve deger/kupon yolu bu marketten aday uretemez.
#   - predictions 'alt_totals' YAZMAZ (value_picks JOIN'i bos kume).
#   - settle._leg_won 'alt_totals' TANIMAZ.
#   Ucu de testle kilitli (tests/test_alt_totals.py). Bu kapililik
#   BILINCLIDIR: yeni cizgileri oynanabilir kilmak KANITSIZ MARKET acmak
#   olurdu.
#   >>> DIKKAT — TOTALS CIZGI KAPISI ZATEN ACIK (2026-09-01'de olculdu):
#   `_canonical_outcomes('totals', line)` HER cizgiyi tanir, `settle._leg_won`
#   totals'i her cizgide sonuclandirir ve bulk totals'ta ALTI cizgi
#   MIN_BOOKMAKERS'i geciyor. 3.5'in bugun kupon adayi OLMAMASININ TEK sebebi
#   `predict`'in yalnizca 2.5 yazmasidir — bir kod sabiti degil bir YAN ETKI.
#   alt_totals o yan etkiyi kaldirmaz (ayri market adi) ama fiyati BOLLASTIRIR;
#   bu yuzden predict'in totals cizgi kumesi ayrica testle kilitlendi.
#   `_tradeable`'a cizgi kapisi eklemek KAPI SABITI degisikligidir ve AYRI
#   karardir — bu turda YAPILMADI.
#
# BOLGE: yalniz 'eu' (mac basina 1 kredi). Korner'de bes bolge GEREKLIYDI
# cunku orada konsensus KAPISI vardi (MIN_BOOKMAKERS=3) ve eu tek buro
# veriyordu; burada kapi YOK, olcum var — 5 buro devig'lenmis bir egri icin
# yeterli. Genisletme AYRI KARAR ve ancak arastirma gerektirirse.
ALT_TOTALS_API_MARKET = "alternate_totals"
ALT_TOTALS_DB_MARKET = "alt_totals"
ALT_TOTALS_REGIONS = "eu"


def alt_totals_targets(conn, leagues, within_hours: float,
                       now=None) -> list[tuple[str, str]]:
    """Alternate totals hedefleri: (sport_key, event_id).

    corner_targets ile AYNI iki suzgec (ISTEK HARCAMADAN, salt DB):
    kickoff <= within_hours ve ayni macin merdiveni son 20 saatte
    cekilmemis. FD ON KOSULU YOKTUR ve olmamalidir — o kosul korner
    ayaginin SONUCLANABILIRLIGI icindi (`hc/ac` yalniz FD ikizinden gelir);
    alt_totals oynanmaz, sonuclanma sorusu HIC dogmaz.

    KAC KEZ CEKILIR — nedensellik 2026-09-01'de duzeltildi: sinir
    36h PENCERE / 24h DAILY KADANSI aritmetiginden gelir (bir mac 36
    saatlik yari-acik pencereye en fazla iki daily'de girer), 20h tazelik
    kapisindan DEGIL; o kapi ayni gun ELLE ikinci daily kosumuna karsi
    sigortadir (bu depoda belgeli, tekrarlayan pratik).
    OLCULEN DAGILIM: maclarin ~%58'i IKI anlik goruntu alir, ~%42'si TEK.
    Iki goruntu KAZANCTIR (merdivenin hareketini verir) ama tek-goruntu
    sinifi SISTEMATIKTIR ve ikinci sansi YOKTUR: alt_totals'in
    fetch-closing icinde ikinci turu yoktur (korner_gunici_kesif'in
    karsiligi), yani atlanan/dusen/kota tabanina takilan tek bir daily o
    gunun maclarinin merdivenini KALICI kaybettirir (oran efemerdir).
    Kayip ARASTIRMA verisidir — alt_totals oynanmaz, hicbir on-kayitli
    sinav bu deftere bagli degildir ve para/kanit zinciri etkisi SIFIRDIR
    (korner'deki ayni boslugun aksine, orada pin sinavinin takvimi
    gecikiyordu). Ikinci tur ve pencere genisletmesi AYRI KARAR.

    PENCERE NEDEN 36h: deger taramasinin kostugu AYNI pencere olsun ki
    DC-vs-piyasa kiyasi ayni tarama ani uzerinden kurulsun. NOT:
    corner_targets'in 36h gerekcesi ("daha erken cekilen fiyat kupon
    aninda zaten bayat kapisina takilir") alt_totals icin GECERSIZDIR —
    bu akim kupon uretmez; pencere burada BASKA bir gerekceyle ayni.
    """
    from datetime import timedelta

    now = now or datetime.now(timezone.utc)
    sport_by_league = {v: k for k, v in SPORT_KEYS.items()}
    targets: list[tuple[str, str]] = []
    for lg in sorted(leagues):
        sport = sport_by_league.get(lg)
        if sport is None:
            continue
        rows = conn.execute(
            """SELECT id, external_id, match_date FROM matches
               WHERE league = ? AND status = 'scheduled'
                     AND external_id IS NOT NULL""", (lg,)).fetchall()
        for mid, ext, md in rows:
            try:
                kickoff = datetime.fromisoformat(str(md).replace("Z", "+00:00"))
            except ValueError:
                continue
            if not (now < kickoff <= now + timedelta(hours=within_hours)):
                continue
            last = conn.execute(
                """SELECT MAX(fetched_at) FROM odds
                   WHERE match_id = ? AND market = ? AND fetched_at != 'closing'""",
                (mid, ALT_TOTALS_DB_MARKET)).fetchone()[0]
            if last:
                try:
                    son = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
                    if son >= now - timedelta(hours=20):
                        continue
                except ValueError:
                    pass
            targets.append((sport, str(ext)))
    return targets


ALT_TOTALS_YER_TUTUCU_ONKAYIT = "raporlar/alt_totals_yer_tutucu_onkayit_2026-09-06.md"


def _yer_tutucu_suz(data, api_market: str) -> tuple[Any, list]:
    """Tek marketin merdiveninden SAGLAYICI YER TUTUCUSU basamaklarini
    (fiyat < MIN_DECIMAL_ODDS, canlida 1,00) dogrulama ONCESI atar; atilan
    basamaklarin cizgi (point) listesini dondurur — SERH satiri dagilimi
    basar ki on-kayit beklentisi ("1,00 daima uc cizgide") daily.log'dan
    okunabilsin. ON-KAYIT: ALT_TOTALS_YER_TUTUCU_ONKAYIT
    (Hakan "uygula", 2026-09-06).

    OLCULDU (2026-09-06, 2 kredi): onexbet `alternate_totals` Under 7.5
    @1,00 — 26 basamakli merdivenin TEK basamagi — validate_odds_event'in
    fail-closed kuralinda BUTUN olayi dusuruyordu; daily.log'da 52 satir /
    34 farkli olay, son uc daily'de 8/23, 19/40, 11/25 olay kaydedildi
    (kredi harcanmis, ~%50 kayip). Korner/kart yolundaki CIZGI suzgeci
    burada uygulanamaz: alt_totals protokolu (raporlar/alt_totals_sinav_
    protokolu_2026-09-03.md par.3) merdivenin TAMAMINI okur. Bu yuzden
    suzgec BASAMAK bazindadir ve YALNIZ 1,00 sinifini atar: > MAX, NaN,
    negatif, sayi-disi fiyat yine dogrulamaya gider ve olayi dusurur
    (fail-closed kural o siniflar icin korunur). Atilan basamagin karsi
    tarafi (orn. Over 7.5 @50) gercek bir kotasyondur ve KALIR; sinav
    P2'nin tam-kume sarti o cizgide o buroyu zaten dusurur."""
    atilan: list = []
    if not isinstance(data, dict):
        return data, atilan     # dict-disi yuk dogrulamada duser (fail-closed)
    for bookmaker in data.get("bookmakers", []) or []:
        for market in bookmaker.get("markets", []) or []:
            if not isinstance(market, dict) or market.get("key") != api_market:
                continue
            outcomes = market.get("outcomes")
            if not isinstance(outcomes, list):
                continue
            kalan = []
            for o in outcomes:
                fiyat = o.get("price") if isinstance(o, dict) else None
                if isinstance(fiyat, (int, float)) and not isinstance(fiyat, bool) \
                        and fiyat == fiyat and fiyat < ingest_validation.MIN_DECIMAL_ODDS:
                    atilan.append(_point_float(o.get("point")))
                    continue
                kalan.append(o)
            market["outcomes"] = kalan
    return data, atilan


def fetch_alt_totals(conn, targets: list[tuple[str, str]]) -> int:
    """Verilen hedeflerin alternate totals merdivenini ceker (hedef basina
    1 istek, regions='eu' oldugu icin 1 kredi).

    fetch_corner_events'in kardesidir: tek olu/ertelenmis olay PARTIYI
    dusurmez (M8 kalibi) ve tekrarli fiyat gonderen buro tekil_fiyatlar ile
    DETERMINISTIK tekillestirilir (fanduel dersi, 2026-09-01).
    """
    from . import db

    if not targets:
        return 0
    fetched_at = zaman.utc_now_iso()
    n_odds = n_ok = n_tekrar = n_yt_olay = 0
    yer_tutucu: list = []
    quota: dict = {}
    for sport_key, event_id in targets:
        league = SPORT_KEYS.get(sport_key, sport_key)
        try:
            data, quota = _get(f"/sports/{sport_key}/events/{event_id}/odds",
                               regions=ALT_TOTALS_REGIONS,
                               markets=ALT_TOTALS_API_MARKET,
                               oddsFormat="decimal")
            data, atilan = _yer_tutucu_suz(data, ALT_TOTALS_API_MARKET)
            data = ingest_validation.validate_odds_event(data)
        except (OddsApiError, ingest_validation.IngestValidationError) as exc:
            print(f"  UYARI {league}/{event_id}: alt-totals cekimi atlandi - {exc}")
            continue
        if atilan:
            yer_tutucu.extend(atilan)
            n_yt_olay += 1
        match_id = _upsert_event(conn, league, data)
        for bookmaker in data.get("bookmakers", []):
            fiyatlar, tekrar = tekil_fiyatlar(
                bookmaker, ALT_TOTALS_API_MARKET, _alt_totals_outcome,
                fiyat_fn=lambda ham: ingest_validation.finite_number(
                    ham, name="outcome.price",
                    minimum=ingest_validation.MIN_DECIMAL_ODDS,
                    maximum=ingest_validation.MAX_DECIMAL_ODDS))
            n_tekrar += tekrar
            for name, price in fiyatlar.items():
                db.insert_odds(conn, match_id, bookmaker["key"],
                               ALT_TOTALS_DB_MARKET, name, price, fetched_at)
                n_odds += 1
        n_ok += 1
    conn.commit()
    record_quota(conn, quota)
    print(f"Alt-totals: {n_ok}/{len(targets)} mac icin {n_odds} oran kaydedildi "
          f"(kalan istek hakki: {quota.get('x-requests-remaining')})")
    if n_tekrar:
        print(f"  SERH: {n_tekrar} tekrarli sonuc tekillestirildi (EN DUSUK "
              "alindi — bkz. odds_api.tekil_fiyatlar)")
    if yer_tutucu:
        from collections import Counter

        dagilim = ", ".join(f"{k}x{v}" for k, v in sorted(
            Counter(yer_tutucu).items(), key=lambda kv: (kv[0] is None, kv[0] or 0)))
        print(f"  SERH: {len(yer_tutucu)} yer-tutucu basamak (fiyat < "
              f"{ingest_validation.MIN_DECIMAL_ODDS}) {n_yt_olay} olayda dogrulama "
              f"ONCESI atildi [cizgi: {dagilim}] — on-kayit {ALT_TOTALS_YER_TUTUCU_ONKAYIT}")
    return n_odds


def list_soccer_sports() -> list[dict]:
    """API'nin su an sundugu futbol liglerini listeler (1 istek harcar)."""
    data, _ = _get("/sports", all="true")
    return [s for s in data if s["group"] == "Soccer"]


# Bulk cekimin market seti. SPREADS (Asya handikapi) 2026-08-31'de eklendi
# (Hakan karari "kota degerlendirme paketi"): piyasanin GOL-FARKI dagilimi —
# oran-egrisi sinifi arastirmalarin (piyasa bilgisini OYNANMAYAN ciktilara
# kopruleme; dis sinavi gecen tek mekanizma) hammaddesi ve skor matrisinin
# marj-ekseni teshis verisi. Fiyat efemerdir: bugun cekilmeyen cizgi yarin
# yoktur; birikim ucuz (+1 market = lig basina +1 kredi), calisma her
# zaman AYRI on-kayitli sinavdir. KARAR AKISINA YAPISAL KAPALI: predictions
# spreads yazmaz (value JOIN'i bos kume), value._canonical_outcomes
# tanimaz (konsensus None), settle._leg_won tanimaz — kupon yolu acilamaz.
BULK_MARKETS = "h2h,totals,spreads"

# --- ORAN YORUNGESI (2026-09-04, Hakan karari) ---------------------------
# 20K planin kotasi sakin gunlerde ~%15 kullaniliyordu; yorunge o payi
# OLCUME cevirir: 24 saat icinde maci olan aktif ligler icin 2 saat kadansla
# bulk cekim (lig basina 3 kredi), YALNIZ konsensus yazilir (oran_yorungesi;
# ham buro satiri yok). daily ve closing cekimleri de ayni tabloya BEDAVA
# fotograf birakir (fetch_odds icinden). Kadans damgasi korner_gunici_kesif
# kalibi: istekten ONCE ve `now`dan yazilir; kota tabani ortak
# (KORNER_KOTA_TABANI). Beklenen maliyet hafta ici ~20, hafta sonu ~100
# kredi/gun. Karar akisina KAPALI: tabloyu okuyan tek sey arastirma olur.
YORUNGE_KADANS_SAAT = 2.0
YORUNGE_UFUK_SAAT = 24.0


def _konsensus_yaz(conn, match_id: int, toplama: dict, snapshot_at: str,
                   kaynak: str) -> int:
    """Bir macin bir cekimdeki konsensus fotografi: (market, sonuc) basina
    buro sayisi, ortalama fiyat, pinnacle. INSERT OR IGNORE: ayni an ikinci
    kez yazilamaz (UNIQUE). Yazilan satir sayisini dondurur."""
    n = 0
    for (market, outcome), fiyatlar in toplama.items():
        if not fiyatlar:
            continue
        ort = sum(fiyatlar.values()) / len(fiyatlar)
        cur = conn.execute(
            """INSERT OR IGNORE INTO oran_yorungesi
               (match_id, market, outcome, snapshot_at, kaynak, n_buro,
                ort_fiyat, pin_fiyat)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (match_id, market, outcome, snapshot_at, kaynak, len(fiyatlar),
             round(ort, 4), fiyatlar.get("pinnacle")))
        n += int(cur.rowcount or 0)
    return n


def yorunge_turu(conn, leagues, now=None) -> int:
    """Oran yorungesi turu (cmd_fetch_closing icinden; her 30 dk cagrilir,
    YORUNGE_KADANS_SAAT dolmadan SESSIZ 0).

    Hedef: `leagues` icinde (now, now + YORUNGE_UFUK_SAAT] araliginda
    `scheduled` maci olan ligler; bulk cekim ham satir YAZMADAN (ham_yaz=False)
    yalniz konsensusu oran_yorungesi'ne birakir. Damga istekten ONCE ve
    `now`dan (korner_gunici_kesif dersi); kota tabani ortak. Yazilan fotograf
    satiri sayisini dondurur."""
    from datetime import timedelta

    from . import db

    now = now or datetime.now(timezone.utc)
    son = db.get_meta(conn, "yorunge_son")
    if son:
        try:
            son_dt = datetime.fromisoformat(str(son).replace("Z", "+00:00"))
            if son_dt > now - timedelta(hours=YORUNGE_KADANS_SAAT):
                return 0
        except ValueError:
            pass
    uygun, kalan = korner_kota_uygun(conn)
    if not uygun:
        print(f"  oran yorungesi turu atlandi: kalan istek {kalan} < "
              f"taban {KORNER_KOTA_TABANI}")
        return 0
    simdi = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    ust = (now + timedelta(hours=YORUNGE_UFUK_SAAT)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ligler = list(leagues)
    yer = ",".join("?" * len(ligler))
    hedef = [r[0] for r in conn.execute(
        f"""SELECT DISTINCT league FROM matches
            WHERE status = 'scheduled' AND league IN ({yer})
                  AND match_date > ? AND match_date <= ?
            ORDER BY league""", (*ligler, simdi, ust)).fetchall()]
    db.set_meta(conn, "yorunge_son", simdi)
    conn.commit()
    if not hedef:
        return 0
    lig_sport = {v: k for k, v in SPORT_KEYS.items()}
    sport_keys = [lig_sport[lg] for lg in hedef if lg in lig_sport]
    print(f"Oran yorungesi: {len(sport_keys)} lig ({', '.join(hedef)}), "
          f"{YORUNGE_UFUK_SAAT:.0f}h penceresi, yalniz konsensus")
    return fetch_odds(conn, sport_keys, ham_yaz=False, kaynak="yorunge")


def fetch_odds(conn, sport_keys: list[str], ham_yaz: bool = True,
               kaynak: str = "bulk") -> int:
    """Verilen liglerin yaklasan maclarini ve 1X2 + alt/ust + handikap
    oranlarini ceker (lig basina 1 istek; kredi = market sayisi).

    Her cekim ayrica oran_yorungesi'ne KONSENSUS fotografi birakir (2026-09-04);
    `ham_yaz=False` ham buro satirlarini odds'a YAZMAZ (yorunge turu). Yazilan
    fotograf satiri sayisini dondurur."""
    from . import db

    fetched_at = zaman.utc_now_iso()
    n_snap_toplam = 0
    for sport_key in sport_keys:
        league = SPORT_KEYS.get(sport_key, sport_key)
        events, quota = _get(f"/sports/{sport_key}/odds",
                             regions="eu", markets=BULK_MARKETS,
                             oddsFormat="decimal")
        try:
            # Olay bazli eleme: tek bozuk fiyat/ad TUM cekimi (ve cmd_daily'i)
            # dusuruyordu. Kabuk ve toptan bozulma hala fail-closed.
            events, elenen = ingest_validation.valid_odds_events(events)
        except ingest_validation.IngestValidationError as exc:
            print(f"UYARI {league} ({sport_key}): yanit dogrulamadan gecmedi, "
                  f"lig atlandi - {exc}")
            record_quota(conn, quota)  # istek harcandi: kota olcumu kaybolmasin
            continue
        if elenen:
            print(f"  UYARI {league}: {elenen} olay dogrulamadan gecmedi, atlandi")
        n_matches = n_odds = n_tekrar = n_snap = 0
        for event in events:
            match_id = _upsert_event(conn, league, event)
            n_matches += 1
            toplama: dict[tuple[str, str], dict[str, float]] = {}
            for bookmaker in event.get("bookmakers", []):
                # Tekillestirme event ucundaki ile AYNI kuralla (en dusuk
                # fiyat kazanir) — bkz. tekil_fiyatlar docstring'i. Bulk
                # yolda tekrar OLCULMEDI (fanduel regions='eu'de donmuyor),
                # ama iki yolu farkli birakmak gelecekte tuzaktir ve
                # 'spreads' akimi 2026-08-31'de eklendi, bu sinifa karsi
                # hic sinanmadi. Tekrar olursa SERH satiri basilir.
                secim: dict[tuple[str, str], float] = {}
                for market in bookmaker.get("markets", []):
                    for outcome in market["outcomes"]:
                        if market["key"] == "h2h":
                            name = {event["home_team"]: "H", event["away_team"]: "A",
                                    "Draw": "D"}.get(outcome["name"])
                            market_name = "1x2"
                        elif market["key"] == "totals":
                            name = f"{outcome['name'].lower()}{outcome.get('point', '')}"
                            market_name = "totals"
                        elif market["key"] == "spreads":
                            # Sonuc adi totals kalibi: cizgi ada gomulur
                            # ('home-1.25' / 'away1.25'); point'siz ya da
                            # taraf cozulemeyen outcome yazilmaz.
                            point = outcome.get("point")
                            side = {event["home_team"]: "home",
                                    event["away_team"]: "away"}.get(outcome["name"])
                            name = (None if point is None or side is None
                                    else f"{side}{point}")
                            market_name = "spreads"
                        else:
                            continue
                        if name is None:
                            continue
                        price = ingest_validation.finite_number(
                            outcome["price"], name="outcome.price",
                            minimum=ingest_validation.MIN_DECIMAL_ODDS,
                            maximum=ingest_validation.MAX_DECIMAL_ODDS)
                        anahtar = (market_name, name)
                        if anahtar in secim:
                            n_tekrar += 1
                            price = min(price, secim[anahtar])
                        secim[anahtar] = price
                for (market_name, name), price in secim.items():
                    toplama.setdefault((market_name, name), {})[bookmaker["key"]] = price
                    if ham_yaz:
                        db.insert_odds(conn, match_id, bookmaker["key"], market_name,
                                       name, price, fetched_at)
                    n_odds += 1
            n_snap += _konsensus_yaz(conn, match_id, toplama, fetched_at, kaynak)
        n_snap_toplam += n_snap
        conn.commit()
        record_quota(conn, quota)
        durum = "kaydedildi" if ham_yaz else "islendi (ham yazilmadi)"
        print(f"{league} ({sport_key}): {n_matches} mac, {n_odds} oran {durum}, "
              f"{n_snap} konsensus fotografi "
              f"(kalan istek hakki: {quota.get('x-requests-remaining')})")
        if n_tekrar:
            print(f"  SERH: {n_tekrar} tekrarli sonuc tekillestirildi (ayni buro "
                  "ayni secime birden cok fiyat gonderdi; EN DUSUK alindi). "
                  "BULK yolda tekrar BEKLENMIYORDU — sinif genisledi, incele.")
    return n_snap_toplam
