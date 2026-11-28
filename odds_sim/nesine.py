"""Nesine bulten cekimi (makas Faz A): acik kupon ayaklarinin Nesine
oranlarini otomatik olcer.

Kaynak: bulten.nesine.com — nesine.com'un kendi bulten servisi (resmi/ilan
edilmis API DEGIL; kimlik dogrulamasiz, herkese acik bulten JSON'u, tek
istekte tum program). Kirilirsa rutin ELLE olcum protokolune sessizce doner
ve panelde uyari gorunur; hicbir veri bozulmaz.

Secim eslemeleri 24.07.2026'da site goruntusuyle birebir dogrulandi
(Corinthians - Clube do Remo: MS 1.33/3.68/5.59, 2.5 Alt 1.62 / Ust 1.70):
- MTID=1  = Mac Sonucu; OCA N: 1=ev(1), 2=beraberlik(X), 3=deplasman(2)
- MTID=12 = Alt/Ust (SOV = cizgi); OCA N: 1=Alt, 2=Ust

Zamanlama ilkesi: cekim, gunluk rutinde kuponlar kesildikten hemen sonra
kosulur — fis fiyati ile Nesine fiyati ayni ana ait olur (makas olcumunun
temizligi buna baglidir). Ayak yalnizca BIR kez fiyatlanir (ilk gorulen
sabah); sonraki gunler ustune yazilmaz.
"""

import re
from datetime import datetime, timedelta

import requests

from . import http_client
from . import ingest_validation

from . import makas, teams

URL = "https://bulten.nesine.com/api/bulten/getprebultenfull"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
MS_N = {"H": 1, "D": 2, "A": 3}
TOTALS_N = {"under": 1, "over": 2}
# Toplam Korner Alt/Ust. N yonu 2026-08-28'de OLCULDU (dort macta tutarli):
# cizgi (SOV) yukseldikce N=1 orani DUSUYOR, N=2 YUKSELIYOR — cizgi
# yukselince Alt olasiligi artar, yani N=1=Alt, N=2=Ust; TOTALS_N
# konvansiyonunun aynisi. Korner marketi Nesine'de MAC GUNU acilir
# (ayni olcum: 31 macin 31'i o gunun maclariydi) ve MBS mac bazinda
# degisir (MBS=2 tekli oynanamaz) — bu yuzden MBS satir bazinda kaydedilir.
KORNER_MTID = 216
# Kart PUANI alt/ust (2026-08-28 duzeltmesi: Hakan'in ekran goruntusuyle parmak
# izinden kesinlesti; iddaa kurali sari 1 / kirmizi 2, MBS=1, yalniz gunun
# buyuk maclarinda ve mac gunu). Kart pin defterinin icra kolonlari (2026-09-06).
KART_MTID = 301
# IY/MS (9 sonuc) + IY 1X2. IYMS_N satir-major varsayimi (1/1..2/2) TEK
# ornekten kurulmadi: her macta MTID=7 (IY 1X2) ile MARJINAL TUTARLILIK
# kontrolu yapilir — N gruplarinin (1-3/4-6/7-9) devig toplami IY 1X2'nin
# devig'iyle uyusmayan mac YAZILMAZ (2026-08-28 olcumu: Monaco-Marsilya'da
# uc grup da ~0.01 icinde uyustu; korner N-yonu dersinin IY/MS karsiligi).
IYMS_MTID = 5
IY1X2_MTID = 7
IYMS_N = {1: "1/1", 2: "1/X", 3: "1/2", 4: "X/1", 5: "X/X", 6: "X/2",
          7: "2/1", 8: "2/X", 9: "2/2"}
IYMS_NESINE_DOSYA = "iyms_nesine.csv"
# Marjinal tutarlilik toleransi: olculen sapma ~0.01, gevsek 0.05 siniri
# gercek uyusmayi gecirir, satir-major disi herhangi bir siralamayi keser.
IYMS_MARJINAL_TOL = 0.05
SOURCE = "nesine"
# Mac bazli zimni olasilik sigortasi (6. hakem turu): MS marji bu bandin
# disindaysa o macin olcumu YAZILMAZ (yanlis kolon okuma / bozuk kayit).
# Band genis secildi: buyuk liglerde marj ~%108-115, kucuk liglerde %27'ye
# cikabiliyor (2026-07-24 bulten taramasi: medyan 1.239, max 1.274).
MARGIN_BAND = (1.01, 1.35)


def fetch_bulletin(timeout: int = 30) -> dict | None:
    """Bulteni ceker; ag/format hatasinda None (rutin durmaz, uyari basar)."""
    try:
        resp = http_client.get(
            URL, headers=HEADERS, timeout=timeout,
            max_response_bytes=ingest_validation.MAX_RESPONSE_BYTES)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as e:
        print(f"Nesine bulteni cekilemedi: {e}")
        return None


def _football_events(bulletin: dict) -> list[dict]:
    try:
        events = bulletin["sg"]["EA"]
    except (KeyError, TypeError):
        return []
    return [e for e in events if e.get("TYPE") == 1 and e.get("GT") == 1]


def sanity_ok(events: list[dict]) -> bool:
    """Format kaymasina karsi akil sagligi: yeterli mac + makul MS marjlari.

    Kontrol tutmazsa HICBIR SEY yazilmaz — sessizce yanlis olcum, olcum
    olmamasindan kotudur.
    """
    if len(events) < 20:
        return False
    marjlar = []
    for e in events[:50]:
        for m in e.get("MA", []):
            if m.get("MTID") == 1 and len(m.get("OCA", [])) == 3:
                try:
                    marjlar.append(sum(1 / o["O"] for o in m["OCA"]))
                except (KeyError, TypeError, ZeroDivisionError):
                    return False
                break
    if len(marjlar) < 10:
        return False
    ort = sum(marjlar) / len(marjlar)
    return 1.00 <= ort <= 1.40  # tipik bahis marji bandi


def _event_dates(e: dict) -> str:
    """Nesine tarihi 'GG.AA.YYYY' -> 'YYYY-MM-DD'."""
    try:
        return datetime.strptime(e["D"], "%d.%m.%Y").strftime("%Y-%m-%d")
    except (KeyError, ValueError):
        return ""


def _leg_quote(event: dict, market: str, outcome: str) -> tuple[float, int] | None:
    """Ayagin Nesine (oran, MBS) ciftini bulur; market/secim yoksa None.

    MBS = iddaa minimum bahis sayisi (6. tur): MBS=1 tekli oynanir;
    MBS=2/3 icin kupon en az o kadar ayakli olmali — tekli fis o haliyle
    Nesine'de OYNANAMAZ.
    """
    def _pick(m, n):
        for o in m.get("OCA", []):
            if o.get("N") == n:
                return float(o["O"]), int(m.get("MBS") or 1)
        return None

    if market == "1x2":
        n = MS_N.get(outcome)
        if n is None:
            return None
        for m in event.get("MA", []):
            if m.get("MTID") == 1:
                return _pick(m, n)
        return None
    if market == "totals":
        m_out = re.fullmatch(r"(over|under)([0-9.]+)", outcome)
        if not m_out:
            return None
        n = TOTALS_N[m_out.group(1)]
        line = float(m_out.group(2))
        for m in event.get("MA", []):
            if m.get("MTID") == 12 and m.get("SOV") == line:
                return _pick(m, n)
        return None
    return None  # korner, IY vb: Nesine esleme kapsami disi (Faz A)


def _aday_olay(by_date: dict, match_date, home: str, away: str):
    """Defter maci icin bulten adayini bulur; (olay | None, durum) doner.

    quote_open_legs'in ozgun kurali TEK KAYNAK olarak buraya alindi
    (2026-08-28, korner pin olcumu ayni ilkeyle eslessin diye): tarih
    +-1 gun (UTC/TR gun kaymasi) + iki takim adi da teams.map_name ile
    eslesmeli; birden fazla aday = 'belirsiz' (O-11: ILK adayi kabul
    etmek yanlis maca oran yazabilir — belirsizlikte ESLESMEME).
    """
    day = datetime.strptime(str(match_date)[:10], "%Y-%m-%d")
    cands = []
    for dd in (-1, 0, 1):
        cands.extend(by_date.get((day + timedelta(days=dd))
                                 .strftime("%Y-%m-%d"), []))
    uyanlar = [e for e in cands
               if teams.map_name(e.get("HN", ""), [home])
               and teams.map_name(e.get("AN", ""), [away])]
    if len(uyanlar) > 1:
        return None, "belirsiz"
    if not uyanlar:
        return None, "yok"
    return uyanlar[0], "ok"


def korner_fiyatla(bulletin: dict, satirlar: list[dict]) -> dict:
    """Korner pin olcum satirlarina Nesine korner oranini/MBS'sini isler
    (2026-09-06: _stat_fiyatla'nin korner sarmalayicisi)."""
    return _stat_fiyatla(bulletin, satirlar, "corners", KORNER_MTID)


def kart_fiyatla(bulletin: dict, satirlar: list[dict]) -> dict:
    """Kart pin olcum satirlarina Nesine KART PUANI (MTID 301) oranini/MBS'sini
    isler — korner_fiyatla ikizi; olcu her iki tarafta puan (sari 1 / kirmizi 2)."""
    return _stat_fiyatla(bulletin, satirlar, "cards", KART_MTID)


def _stat_fiyatla(bulletin: dict, satirlar: list[dict], market: str, mtid: int) -> dict:
    """Pin olcum satirlarina Nesine alt/ust oranini/MBS'sini isler (market + MTID).

    value.value_picks(pin_topla=...) sozluklerini YERINDE gunceller
    (nesine_oran, nesine_mbs, nesine_durum) — DB'ye ve platform_quotes'a
    YAZMAZ, salt olcum zenginlestirmesi. Eslestirme _aday_olay ile
    quote_open_legs'in AYNI kurali; MS marj sigortasi (MARGIN_BAND)
    burada da gecerli. Cizgi (SOV) BIREBIR eslesmeli: 8.5 ile 9.5 ayri
    pazarlardir, bulanik yakinlastirma yanlis pazara fiyat yazar.
    """
    stats = {"fiyatlanan": 0, "eslesmeyen": 0, "belirsiz": 0,
             "marj_disi": 0, "market_yok": 0, "cizgi_yok": 0}
    events = _football_events(bulletin)
    if not sanity_ok(events):
        stats["sanity"] = False
        return stats
    stats["sanity"] = True
    by_date: dict[str, list[dict]] = {}
    for e in events:
        d = _event_dates(e)
        if d:
            by_date.setdefault(d, []).append(e)
    for satir in satirlar:
        if satir.get("market") != market:
            continue
        event, durum = _aday_olay(by_date, satir.get("kickoff", ""),
                                  str(satir.get("home", "")),
                                  str(satir.get("away", "")))
        if event is None:
            stats["belirsiz" if durum == "belirsiz" else "eslesmeyen"] += 1
            satir["nesine_durum"] = ("belirsiz" if durum == "belirsiz"
                                     else "eslesmedi")
            continue
        marj = _ms_margin(event)
        if marj is None or not (MARGIN_BAND[0] <= marj <= MARGIN_BAND[1]):
            stats["marj_disi"] += 1
            satir["nesine_durum"] = "marj-disi"
            continue
        m_out = re.fullmatch(r"(over|under)([0-9.]+)",
                             str(satir.get("outcome", "")))
        if not m_out:
            stats["cizgi_yok"] += 1
            satir["nesine_durum"] = "outcome-bicimi"
            continue
        n = TOTALS_N[m_out.group(1)]
        line = float(m_out.group(2))
        marketler = [m for m in event.get("MA", [])
                     if m.get("MTID") == mtid]
        if not marketler:
            stats["market_yok"] += 1
            satir["nesine_durum"] = "market-yok"
            continue
        hedef = next((m for m in marketler if m.get("SOV") == line), None)
        if hedef is None:
            stats["cizgi_yok"] += 1
            satir["nesine_durum"] = "cizgi-yok"
            continue
        oran = next((o.get("O") for o in hedef.get("OCA", [])
                     if o.get("N") == n), None)
        if not oran or float(oran) <= 1.0:
            stats["cizgi_yok"] += 1
            satir["nesine_durum"] = "secim-yok"
            continue
        satir["nesine_oran"] = float(oran)
        satir["nesine_mbs"] = int(hedef.get("MBS") or 1)
        satir["nesine_durum"] = "ok"
        stats["fiyatlanan"] += 1
    return stats


def _iyms_oranlari(event: dict) -> dict[str, tuple[float, int]] | None:
    """Olayin IY/MS oranlari {sinif: (oran, mbs)}; dogrulanamazsa None.

    IYMS_N esleme varsayimi HER MACTA sinanir: uc N-grubunun (IY 1/X/2)
    devig toplami, ayni macin IY 1X2 marketiyle (IY1X2_MTID) uyusmali.
    IY 1X2 marketi yoksa dogrulama YAPILAMAZ ve olay yazilmaz (fail-closed
    — belirsiz eslemeyle yanlis sinifa oran yazmak, oran yazmamaktan
    kotudur; korner N-yonu ilkesinin ayni).
    """
    iyms = next((m for m in event.get("MA", [])
                 if m.get("MTID") == IYMS_MTID), None)
    iy1x2 = next((m for m in event.get("MA", [])
                  if m.get("MTID") == IY1X2_MTID), None)
    if iyms is None or iy1x2 is None:
        return None
    oca = {o.get("N"): o.get("O") for o in iyms.get("OCA", [])}
    if set(oca) != set(IYMS_N) or not all(oca.values()):
        return None
    ref = [o.get("O") for o in iy1x2.get("OCA", [])]
    if len(ref) != 3 or not all(ref):
        return None
    imp = {n: 1.0 / oca[n] for n in oca}
    toplam = sum(imp.values())
    ref_imp = [1.0 / r for r in ref]
    ref_toplam = sum(ref_imp)
    for grup, ref_i in ((range(1, 4), 0), (range(4, 7), 1), (range(7, 10), 2)):
        pay = sum(imp[n] for n in grup) / toplam
        if abs(pay - ref_imp[ref_i] / ref_toplam) > IYMS_MARJINAL_TOL:
            return None
    mbs = int(iyms.get("MBS") or 1)
    return {IYMS_N[n]: (float(oca[n]), mbs) for n in oca}


def iyms_olcum_yaz(conn, bulletin: dict, yol=None) -> dict:
    """Radar evreninin (ht_ft tahminli yaklasan maclar) Nesine IY/MS
    oranlarini data/iyms_nesine.csv'ye yazar — HER KOSUMDA TAM YENIDEN
    (append degil: radar GUNCEL anlik goruntuyu okur, tarihce tutulmaz;
    bayatlik dosyadaki recorded_at damgasiyla gorunur).

    DB'ye YAZMAZ (salt okuma + CSV). Eslestirme _aday_olay, MS marj
    sigortasi ve IYMS_N marjinal dogrulamasi — uce birden gecemeyen mac
    dosyaya girmez, sayaclarla raporlanir. 0 EK ISTEK: bulletin daily'nin
    zaten cektigi nesnedir.
    """
    from pathlib import Path

    from . import db, zaman

    stats = {"yazilan_mac": 0, "eslesmeyen": 0, "belirsiz": 0,
             "marj_disi": 0, "market_yok": 0}
    events = _football_events(bulletin)
    if not sanity_ok(events):
        stats["sanity"] = False
        return stats
    stats["sanity"] = True
    by_date: dict[str, list[dict]] = {}
    for e in events:
        d = _event_dates(e)
        if d:
            by_date.setdefault(d, []).append(e)
    maclar = conn.execute(
        """SELECT DISTINCT m.id, m.match_date, m.home_team, m.away_team
           FROM matches m JOIN predictions p ON p.match_id = m.id
           WHERE p.market = 'ht_ft' AND m.status = 'scheduled'
                 AND datetime(m.match_date) > datetime('now')""").fetchall()
    satirlar = []
    damga = zaman.utc_now_iso()
    for mid, match_date, home, away in maclar:
        event, durum = _aday_olay(by_date, match_date, str(home), str(away))
        if event is None:
            stats["belirsiz" if durum == "belirsiz" else "eslesmeyen"] += 1
            continue
        marj = _ms_margin(event)
        if marj is None or not (MARGIN_BAND[0] <= marj <= MARGIN_BAND[1]):
            stats["marj_disi"] += 1
            continue
        oranlar = _iyms_oranlari(event)
        if oranlar is None:
            stats["market_yok"] += 1
            continue
        for sinif, (oran, mbs) in oranlar.items():
            satirlar.append({"recorded_at": damga, "match_id": int(mid),
                             "sinif": sinif, "oran": oran, "mbs": mbs})
        stats["yazilan_mac"] += 1
    hedef = Path(yol) if yol else db.DB_PATH.parent / IYMS_NESINE_DOSYA
    hedef.parent.mkdir(parents=True, exist_ok=True)
    import csv

    with open(hedef, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["recorded_at", "match_id",
                                          "sinif", "oran", "mbs"])
        w.writeheader()
        w.writerows(satirlar)
    return stats


def _ms_margin(event: dict) -> float | None:
    """Macin MS marketi zimni olasilik toplami (1/o1 + 1/oX + 1/o2)."""
    for m in event.get("MA", []):
        if m.get("MTID") == 1 and len(m.get("OCA", [])) == 3:
            try:
                return sum(1 / o["O"] for o in m["OCA"])
            except (KeyError, TypeError, ZeroDivisionError):
                return None
    return None


def quote_open_legs(conn, bulletin: dict) -> dict:
    """Acik kuponlarin fiyatlanmamis ayaklarina Nesine oranini yazar.

    Eslestirme: tarih (+-1 gun; UTC/TR gun kaymasi) + iki takim adinin
    teams.map_name ile birden eslesmesi. Eslesmeyen ayak SESSIZCE
    uydurulmaz, 'eslesmedi' sayilir (elle form yedek yol olarak durur).
    """
    stats = {"quoted": 0, "unmatched": 0, "out_of_scope": 0, "marj_disi": 0,
             "belirsiz": 0}
    events = _football_events(bulletin)
    if not sanity_ok(events):
        stats["sanity"] = False
        return stats
    stats["sanity"] = True
    by_date: dict[str, list[dict]] = {}
    for e in events:
        d = _event_dates(e)
        if d:
            by_date.setdefault(d, []).append(e)

    legs = conn.execute(
        """SELECT l.id, l.market, l.outcome, m.match_date, m.home_team, m.away_team
           FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           JOIN matches m ON m.id = l.match_id
           LEFT JOIN platform_quotes q ON q.leg_id = l.id
           WHERE c.status = 'open' AND l.result IS NULL AND q.id IS NULL"""
    ).fetchall()
    for leg_id, market, outcome, match_date, home, away in legs:
        if market not in ("1x2", "totals"):
            stats["out_of_scope"] += 1
            continue
        # benzersizlik sarti (O-11) _aday_olay'da: belirsizlikte ESLESMEME —
        # ayak fiyatsiz kalir, yangin merdiveni formu devreye girer.
        event, durum = _aday_olay(by_date, match_date, home, away)
        if durum == "belirsiz":
            stats["belirsiz"] += 1
            continue
        if event is not None:
            marj = _ms_margin(event)
            if marj is None or not (MARGIN_BAND[0] <= marj <= MARGIN_BAND[1]):
                # zimni olasilik sigortasi: bozuk/yanlis okunan mac yazilmaz
                stats["marj_disi"] += 1
                continue
        quote = _leg_quote(event, market, outcome) if event else None
        if quote and quote[0] > 1.0:
            makas.add_quote(conn, leg_id, quote[0], source=SOURCE, mbs=quote[1])
            stats["quoted"] += 1
        else:
            stats["unmatched"] += 1
    return stats


def run(conn, bulletin: dict | None = None) -> dict:
    """Cek + esle + yaz; ozet istatistik dondurur (daily ve CLI ortak yolu).

    bulletin verilirse yeniden CEKILMEZ — daily ayni bulteni korner pin
    olcumune de verir (tek istek ilkesi; zamanlama ilkesi bozulmaz, iki
    olcum ayni anin fiyatini okur).
    """
    if bulletin is None:
        bulletin = fetch_bulletin()
    if bulletin is None:
        return {"ok": False}
    stats = quote_open_legs(conn, bulletin)
    if not stats.get("sanity", False):
        print("Nesine bulteni format kontrolunu GECEMEDI — hicbir olcum "
              "yazilmadi (elle protokol gecerli).")
        return {"ok": False}
    print(f"Nesine olcumu: {stats['quoted']} ayak fiyatlandi, "
          f"{stats['unmatched']} eslesmedi, "
          f"{stats['out_of_scope']} kapsam disi (korner/IY), "
          f"{stats['marj_disi']} marj sigortasina takildi"
          + (f", {stats['belirsiz']} belirsiz eslesme (yazilmadi)."
             if stats["belirsiz"] else "."))
    return {"ok": True} | stats
