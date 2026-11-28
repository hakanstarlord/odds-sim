"""Buro bazli oran yorungesi — Bet365 ACILIS / KAPANIS (api-football /odds).

(2026-09-06, Hakan: "gercek piyasa acilisini, ozellikle Bet365 icin nasil
buluruz?" → arastirma → "Onerilenleri uygula".)

OLCULEN GERCEK (ayni gun, AF Pro): api-football `/odds?league&season&
bookmaker=8` Bet365'in 1X2 (bet 1) ve alt/ust (bet 5) fiyatlarini kickoff'tan
~14 GUNE kadar listeler (E0'da 4 sayfa / lig, sayfa basina 10 fikstur;
takim adi TASIMAZ, o yuzden ayni lig icin bir de `/fixtures` listesi cekilir).
Kendi odds-api cekimimiz maci ~6 gun once gorur (konsensus yorungesinin
"ilk gorus"u),
football-data cuma/sali fotografi + kapanis verir — hicbiri buronun ILK
fiyati DEGILDIR ve gecmise donuk gercek acilis hicbir mesru kaynakta yok.
Bu modul o bosluga ILERIYE DONUK gunluk fotograf koyar:

  - `cek` (daily): yedi panel ligi icin listeleme — lig basina 1 fikstur
    + 3-4 odds sayfasi, toplam ~35 istek/gun. Bir fiksturu ILK gordugumuz
    fotograf = "Bet365 acilis" (gunluk kadans → acilis en cok 24 saat gec
    gorulur; AF'nin kendi `update` damgasi da yazilir, dogruluk oradan
    okunur). Baslamis mac YAZILMAZ (AF bitmis maci da listeler; o fotograf
    yorunge degil kopya olurdu).
  - `kapanis_cek` (fetch-closing turu): kickoff'a <= KAPANIS_PENCERE_SAAT
    kalan fiksturlere mac basina 1 istek (`/odds?fixture=`), saatte bir
    (KAPANIS_TAZELIK_DK) → kickoff oncesi son fotograf = "Bet365 kapanis".
    FD `b365c` ile karsilastirilabilir; FD ufkunun otesinde tek kaynaktir.
  - `cozumle`: AF fiksturunu ARSIV (football-data) satirina GECIKMELI esler
    (`xg._find_match` — ayni ad koprusu, yalniz gecmis-veri evreni). Canli
    odds-api satiri 14 gun once henuz YOKTUR; anahtar bu yuzden AF fikstur
    kimligidir, `match_id` arsiv dogunca dolar ve havuz (`acilis_havuzu`)
    yalniz cozulmus + bitmis maclari verir.

ARASTIRMA / GOSTERIM akimi: karar akisina yapisal KAPALI — tek tuketici
benzer_oran (Oran Arama, Bet365 modu 'acilis' turu), tablodan yalniz bu
modul okur; tests/test_buro_yorungesi.py kilitler. AF anahtari yoksa / Pro
bitince istek butcesi 0 verilir ve dilim sessizce atlanir (bosluk kalir,
sonradan doldurulamaz — acilis ancak o gun gorulur).
"""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from . import api_football, value, xg, zaman

BURO = "bet365"
AF_BOOKMAKER_ID = 8          # api-football: Bet365
BET_1X2 = 1                  # "Match Winner"
BET_TOTALS = 5               # "Goals Over/Under"
TOTALS_CIZGI = "2.5"
KAYNAK = "api-football"
UFUK_GUN = 16                # fikstur listesi penceresi (AF ~14 gun listeler)
KAPANIS_PENCERE_SAAT = 3.0   # benzer_oran.KAPANIS_PENCERE_SAAT ile ayni tanim
KAPANIS_TAZELIK_DK = 55      # cron */30: ayni fiksture saatte bir kapanis istegi
COZUM_GERI_GUN = 45          # cozumle yalniz bu kadar geriye bakar
LIGLER = tuple(lg for lg in value.PANEL_LEAGUES
               if lg in api_football.PROBE_LEAGUE_IDS)
_1X2 = {"Home": "H", "Draw": "D", "Away": "A"}
TABLO_KOLONLARI = ("id", "fixture_id", "league", "kickoff", "home_team",
                   "away_team", "match_id", "bookmaker", "market", "outcome",
                   "snapshot_at", "guncelleme", "price")


def _damga(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(zaman.UTC_FMT)


def _coz(damga: str) -> datetime:
    return datetime.strptime(damga, zaman.UTC_FMT).replace(tzinfo=timezone.utc)


def _sezon(now: datetime) -> int:
    """AF sezon kimligi = baslangic yili (temmuz-aralik: bu yil)."""
    return now.year if now.month >= 7 else now.year - 1


def _kickoff_utc(iso: str) -> str | None:
    """AF 'date' (ofsetli ISO) -> UTC_FMT; bozuksa None."""
    try:
        dt = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return _damga(dt)


def yanit_satirlari(yanit: list) -> list[dict[str, Any]]:
    """AF /odds yanitini {fixture_id, kickoff, guncelleme, fiyatlar} satirlarina
    indirger. Yalniz AF_BOOKMAKER_ID; 1X2 (H/D/A) + alt/ust TOTALS_CIZGI.
    Bozuk/eksik oge sessizce atlanir (tek oge sayfayi dusurmesin)."""
    out: list[dict[str, Any]] = []
    for oge in yanit or []:
        try:
            fid = int(oge["fixture"]["id"])
            kickoff = _kickoff_utc(oge["fixture"]["date"])
            burolar = oge.get("bookmakers") or []
        except (KeyError, TypeError, ValueError):
            continue
        if kickoff is None:
            continue
        fiyatlar: dict[tuple[str, str], float] = {}
        for b in burolar:
            if int(b.get("id") or 0) != AF_BOOKMAKER_ID:
                continue
            for bet in b.get("bets") or []:
                bid = int(bet.get("id") or 0)
                for v in bet.get("values") or []:
                    try:
                        etiket, fiyat = str(v["value"]), float(v["odd"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if fiyat < 1.0:
                        continue
                    if bid == BET_1X2 and etiket in _1X2:
                        fiyatlar[("1x2", _1X2[etiket])] = fiyat
                    elif bid == BET_TOTALS and etiket in (f"Over {TOTALS_CIZGI}",
                                                          f"Under {TOTALS_CIZGI}"):
                        yon = "over" if etiket.startswith("Over") else "under"
                        fiyatlar[("totals", f"{yon}{TOTALS_CIZGI}")] = fiyat
        if not fiyatlar:
            continue
        out.append({"fixture_id": fid, "kickoff": kickoff,
                    "guncelleme": oge.get("update"), "fiyatlar": fiyatlar})
    return out


def _pencere(now: datetime) -> tuple[str, str]:
    """`/fixtures` listesinin GUN penceresi (from, to) — TEK kaynak.

    `cek`, `/odds`'ta gorunup bu listede BULUNMAYAN fiksturu siniflandirirken
    AYNI sinirlari okur. Iki yerde ayri yazilsaydi pencere degistiginde
    siniflandirma sessizce kayardi (`zaman.SEZON_BASLANGIC_AYI` dersinin ayni
    sinifi: "ay ikinci kez yazilmaz"); tests/test_buro_yorungesi.py kuplaji
    kilitler."""
    return (now.strftime("%Y-%m-%d"),
            (now + timedelta(days=UFUK_GUN)).strftime("%Y-%m-%d"))


def adsiz_sinifi(kickoff: str, pencere: tuple[str, str]) -> str:
    """`/odds` listeledi ama `/fixtures` penceresi kapsamadi — NEDEN?

    (2026-09-08, Hakan "adsizi uce bol": tek `adsiz` sayaci UC ayri olayi
    ayni kovaya atiyordu ve ucuncusu — gercek ariza — digerlerinin icinde
    GORUNMEZ kaliyordu. 08 Eyl olcumu: 70 adsizin hepsi `pencere_oncesi`,
    yedi ligin son 7 gununde oynanmis 73 macla birebir.)

      pencere_oncesi — kickoff bugunden ONCE. AF `/odds` kabaca +-1 haftalik
        yuvarlanan pencere tutar, `/fixtures` ise YALNIZ ileri bakar
        (from=bugun) → gecmis yarinin TAMAMI buraya duser. BEKLENEN; milli
        arada oran yukselir (ileri taraf incelir, geri taraf dolu kalir).
      ufuk_otesi   — kickoff pencerenin SONUNDAN ileri. Bugun 0 olmali:
        AF ~14 gun listeler, UFUK_GUN 16 bilerek genis. Surekli > 0 ise
        UFUK_GUN dar kalmis demektir ve o fiksturlerin ACILISI GEC yazilir.
      eslesmedi    — kickoff pencerenin ICINDE ama `/fixtures` yanitinda YOK.
        Tek gercek ariza sinifi (fikstur listesi eksik/sayfali dondu);
        `cek_ozeti` bunu AYRI satirda basar ki 70'in icinde kaybolmasin.
    """
    gun = kickoff[:10]
    if gun < pencere[0]:
        return "pencere_oncesi"
    if gun > pencere[1]:
        return "ufuk_otesi"
    return "eslesmedi"


def _fiksturler(lig: str, lig_id: int, sezon: int, now: datetime,
                ) -> dict[int, dict[str, str]]:
    """/fixtures (lig, sezon, bugun..+UFUK_GUN): fixture_id -> kickoff/ev/dep."""
    bas, son = _pencere(now)
    data = api_football._get(
        "/fixtures", league=lig_id, season=sezon,
        **{"from": bas, "to": son})
    data = api_football.dogrula_fikstur(data, f"{lig}/{sezon} bet365 fikstur")
    out: dict[int, dict[str, str]] = {}
    for f in data.get("response") or []:
        try:
            fid = int(f["fixture"]["id"])
            kickoff = _kickoff_utc(f["fixture"]["date"])
            ev, dep = str(f["teams"]["home"]["name"]), str(f["teams"]["away"]["name"])
        except (KeyError, TypeError, ValueError):
            continue
        if kickoff is None or not ev or not dep:
            continue
        out[fid] = {"kickoff": kickoff, "ev": ev, "dep": dep}
    return out


def _yaz(conn: sqlite3.Connection, lig: str, satir: dict[str, Any],
         fikstur: dict[str, str], snapshot: str) -> int:
    """Bir fiksturun bir fotografini yazar; INSERT OR IGNORE (ayni damga
    iki kez yazilmaz). Donus: yeni satir sayisi."""
    n = 0
    for (market, outcome), fiyat in sorted(satir["fiyatlar"].items()):
        cur = conn.execute(
            """INSERT OR IGNORE INTO buro_yorungesi
               (fixture_id, league, kickoff, home_team, away_team, bookmaker,
                market, outcome, snapshot_at, guncelleme, price)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (satir["fixture_id"], lig, fikstur["kickoff"], fikstur["ev"],
             fikstur["dep"], BURO, market, outcome, snapshot,
             satir.get("guncelleme"), fiyat))
        n += cur.rowcount if cur.rowcount > 0 else 0
    return n


def cek(conn: sqlite3.Connection, api_limit: int = 60, sleep_s: float = 0.5,
        now: datetime | None = None, ligler: tuple[str, ...] | None = None,
        ) -> dict[str, Any]:
    """Gunluk listeleme fotografi (daily). Butce fikstur listesi DAHIL tum
    istekleri sayar; dolunca kalan ligler atlanir (`kesildi`). Sonunda
    `cozumle` kosar (dunku maclar arsiv satirina esleniyor)."""
    now = now or datetime.now(timezone.utc)
    snapshot = _damga(now)
    ozet: dict[str, Any] = {"istek": 0, "fikstur": 0, "yeni_fikstur": 0,
                            "satir": 0, "gecmis": 0,
                            "pencere_oncesi": 0, "ufuk_otesi": 0,
                            "eslesmedi": 0,
                            "kesildi": None, "ligler": {}, "cozum": {}}
    if api_limit <= 0:
        print("  bet365 yorunge dilimi atlandi: istek butcesi 0 (API anahtari yok?)")
        return ozet
    sezon = _sezon(now)
    pencere = _pencere(now)
    bilinen = {r[0] for r in conn.execute(
        "SELECT DISTINCT fixture_id FROM buro_yorungesi WHERE bookmaker=?",
        (BURO,)).fetchall()}
    for lig in ligler or LIGLER:
        if ozet["istek"] >= api_limit:
            ozet["kesildi"] = lig
            break
        lig_id = api_football.PROBE_LEAGUE_IDS[lig]
        try:
            fiks = _fiksturler(lig, lig_id, sezon, now)
        except api_football.ApiFootballError as e:
            ozet["istek"] += 1
            ozet["ligler"][lig] = {"hata": str(e)[:80]}
            continue
        ozet["istek"] += 1
        lig_ozet: dict[str, Any] = {"fikstur": 0, "satir": 0, "sayfa": 0}
        sayfa = 1
        while ozet["istek"] < api_limit:
            try:
                data = api_football._get("/odds", league=lig_id, season=sezon,
                                         bookmaker=AF_BOOKMAKER_ID, page=sayfa)
            except api_football.ApiFootballError as e:
                ozet["istek"] += 1
                lig_ozet["hata"] = str(e)[:80]
                break
            ozet["istek"] += 1
            lig_ozet["sayfa"] += 1
            for satir in yanit_satirlari(data.get("response") or []):
                f = fiks.get(satir["fixture_id"])
                if f is None:
                    ozet[adsiz_sinifi(satir["kickoff"], pencere)] += 1
                    continue
                if f["kickoff"] <= snapshot:
                    ozet["gecmis"] += 1
                    continue
                n = _yaz(conn, lig, satir, f, snapshot)
                lig_ozet["fikstur"] += 1
                lig_ozet["satir"] += n
                if satir["fixture_id"] not in bilinen:
                    bilinen.add(satir["fixture_id"])
                    ozet["yeni_fikstur"] += 1
            paging = data.get("paging") or {}
            try:
                toplam = int(paging.get("total") or 1)
            except (TypeError, ValueError):
                toplam = 1
            if sayfa >= toplam:
                break
            sayfa += 1
            if sleep_s:
                time.sleep(sleep_s)
        else:
            ozet["kesildi"] = lig
        conn.commit()
        ozet["fikstur"] += lig_ozet["fikstur"]
        ozet["satir"] += lig_ozet["satir"]
        ozet["ligler"][lig] = lig_ozet
        if ozet["kesildi"]:
            break
    ozet["cozum"] = cozumle(conn, now=now)
    return ozet


def cek_ozeti(b: dict[str, Any]) -> list[str]:
    """`cek` sonucunun gunluk satirlari — daily.log ve fetch-bet365 AYNI metni
    basar (nobet tek deseni okur). Ilk satir toplam; lig basina HATA satiri
    (fikstur listesi / odds sayfasi dusen lig — toplamdan gorunmez, 2026-09-06
    gece Hakan "rutinlere eklenmesi gereken" turu); ESLESMEDI varsa AYRI satir
    (2026-09-08: tek `adsiz` sayacinda gercek ariza gecmis maclarin icinde
    gorunmez kaliyordu — `adsiz_sinifi`); butce kesildiyse son satir."""
    satirlar = [
        f"  Bet365 yorungesi: {b['istek']} istek, {b['fikstur']} fikstur fotografi "
        f"({b['yeni_fikstur']} yeni), {b['satir']} satir, gecmis atlanan "
        f"{b.get('gecmis', 0)}, pencere oncesi {b.get('pencere_oncesi', 0)}, "
        f"ufuk otesi {b.get('ufuk_otesi', 0)}; cozum "
        f"{b['cozum'].get('cozuldu', 0)} / bekleyen {b['cozum'].get('bekleyen', 0)}"]
    if b.get("eslesmedi"):
        satirlar.append(
            f"  Bet365 yorungesi ESLESMEDI: {b['eslesmedi']} fikstur /odds'ta var "
            "ama /fixtures penceresinde YOK (fikstur listesi eksik dondu; "
            "ad koprusu DEGIL — bu kayit fikstur kimligiyle tutulur)")
    for lg, lo in (b.get("ligler") or {}).items():
        if lo.get("hata"):
            satirlar.append(f"  Bet365 yorungesi {lg} HATA: {lo['hata']}"
                            + (f" ({lo.get('fikstur', 0)} fikstur yazildi)"
                               if lo.get("fikstur") else ""))
    if b.get("kesildi"):
        satirlar.append(f"  Bet365 yorungesi BUTCE KESTI: {b['kesildi']} ve sonrasi atlandi")
    return satirlar


def kapanis_hedefleri(conn: sqlite3.Connection, now: datetime,
                      pencere_saat: float = KAPANIS_PENCERE_SAAT,
                      tazelik_dk: int = KAPANIS_TAZELIK_DK) -> list[tuple[int, str]]:
    """Kickoff'a (0, pencere] saat kalan ve son `tazelik_dk` dakikada fotografi
    olmayan fiksturler: [(fixture_id, league)]."""
    alt, ust = _damga(now), _damga(now + timedelta(hours=pencere_saat))
    esik = _damga(now - timedelta(minutes=tazelik_dk))
    rows = conn.execute(
        """SELECT fixture_id, league, MAX(snapshot_at)
           FROM buro_yorungesi
           WHERE bookmaker=? AND kickoff > ? AND kickoff <= ?
           GROUP BY fixture_id, league""", (BURO, alt, ust)).fetchall()
    return [(int(fid), str(lig)) for fid, lig, son in rows if str(son) < esik]


def kapanis_cek(conn: sqlite3.Connection, api_limit: int = 30,
                sleep_s: float = 0.3, now: datetime | None = None,
                ) -> dict[str, Any]:
    """Kapanis turu (fetch-closing): pencere icindeki fiksturlere 1 istek."""
    now = now or datetime.now(timezone.utc)
    snapshot = _damga(now)
    ozet: dict[str, Any] = {"istek": 0, "hedef": 0, "yazilan": 0, "satir": 0}
    if api_limit <= 0:
        return ozet
    hedefler = kapanis_hedefleri(conn, now)
    ozet["hedef"] = len(hedefler)
    for fid, lig in hedefler:
        if ozet["istek"] >= api_limit:
            break
        f = conn.execute(
            "SELECT kickoff, home_team, away_team FROM buro_yorungesi "
            "WHERE fixture_id=? AND bookmaker=? LIMIT 1", (fid, BURO)).fetchone()
        if f is None:
            continue
        try:
            data = api_football._get("/odds", fixture=fid, bookmaker=AF_BOOKMAKER_ID)
        except api_football.ApiFootballError as e:
            ozet["istek"] += 1
            ozet.setdefault("hatalar", []).append(f"{fid}: {str(e)[:60]}")
            continue
        ozet["istek"] += 1
        fikstur = {"kickoff": str(f[0]), "ev": str(f[1]), "dep": str(f[2])}
        for satir in yanit_satirlari(data.get("response") or []):
            if satir["fixture_id"] != fid:
                continue
            n = _yaz(conn, lig, satir, fikstur, snapshot)
            ozet["yazilan"] += 1
            ozet["satir"] += n
        if sleep_s:
            time.sleep(sleep_s)
    conn.commit()
    return ozet


def cozumle(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, int]:
    """Baslamis, henuz eslenmemis fiksturleri ARSIV macina esler (gecikmeli:
    FD dosyasi mac gununden sonra dolar). Eslesmeyen bekler."""
    now = now or datetime.now(timezone.utc)
    ust = _damga(now - timedelta(hours=2))
    alt = _damga(now - timedelta(days=COZUM_GERI_GUN))
    rows = conn.execute(
        """SELECT DISTINCT fixture_id, league, kickoff, home_team, away_team
           FROM buro_yorungesi
           WHERE bookmaker=? AND match_id IS NULL AND kickoff < ? AND kickoff >= ?""",
        (BURO, ust, alt)).fetchall()
    cozuldu = 0
    for fid, lig, kickoff, ev, dep in rows:
        mid = xg._find_match(conn, str(lig), str(kickoff)[:10], str(ev), str(dep))
        if mid is None:
            continue
        conn.execute("UPDATE buro_yorungesi SET match_id=? WHERE fixture_id=? AND bookmaker=?",
                     (int(mid), fid, BURO))
        cozuldu += 1
    conn.commit()
    return {"cozuldu": cozuldu, "bekleyen": len(rows) - cozuldu}


def acilis_havuzu(conn: sqlite3.Connection) -> list[tuple]:
    """Oran Arama Bet365 'acilis' havuzu (TEK tuketici: benzer_oran).

    Cozulmus + bitmis maclar; her fikstur icin ILK fotograf (acilis, uc oran
    da varsa) ve kickoff'a <= KAPANIS_PENCERE_SAAT kala SON fotograf (kapanis;
    yoksa None). Satir: (match_id, h, x, a, league, match_date, home, away,
    fthg, ftag, hthg, htag, kh, kx, ka)."""
    rows = conn.execute(
        """SELECT b.fixture_id, b.match_id, b.kickoff, b.snapshot_at, b.outcome,
                  b.price, m.league, m.match_date, m.home_team, m.away_team,
                  m.fthg, m.ftag, m.hthg, m.htag
           FROM buro_yorungesi b JOIN matches m ON m.id = b.match_id
           WHERE b.bookmaker=? AND b.market='1x2' AND m.ftr IS NOT NULL
           ORDER BY b.fixture_id, b.snapshot_at""", (BURO,)).fetchall()
    gruplar: dict[int, dict[str, Any]] = {}
    for fid, mid, kickoff, snap, out, price, *mac in rows:
        g = gruplar.setdefault(int(fid), {"mid": int(mid), "kickoff": str(kickoff),
                                          "mac": mac, "fotolar": {}})
        g["fotolar"].setdefault(str(snap), {})[str(out)] = float(price)
    havuz: list[tuple] = []
    for g in gruplar.values():
        damgalar = sorted(g["fotolar"])
        ilk = g["fotolar"][damgalar[0]]
        if not all(k in ilk for k in ("H", "D", "A")):
            continue
        ko = _coz(g["kickoff"])
        kapanis = None
        for d in reversed(damgalar):
            dt = _coz(d)
            if dt < ko and (ko - dt) <= timedelta(hours=KAPANIS_PENCERE_SAAT):
                f = g["fotolar"][d]
                if all(k in f for k in ("H", "D", "A")):
                    kapanis = f
                break
        havuz.append((g["mid"], ilk["H"], ilk["D"], ilk["A"], *g["mac"],
                      *(tuple(kapanis[k] for k in ("H", "D", "A"))
                        if kapanis else (None, None, None))))
    return havuz


def kapsam(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    simdi = _damga(now)
    fikstur = conn.execute(
        "SELECT COUNT(DISTINCT fixture_id) FROM buro_yorungesi WHERE bookmaker=?",
        (BURO,)).fetchone()[0]
    cozulmus = conn.execute(
        "SELECT COUNT(DISTINCT fixture_id) FROM buro_yorungesi "
        "WHERE bookmaker=? AND match_id IS NOT NULL", (BURO,)).fetchone()[0]
    bekleyen = conn.execute(
        "SELECT COUNT(DISTINCT fixture_id) FROM buro_yorungesi "
        "WHERE bookmaker=? AND match_id IS NULL AND kickoff < ?",
        (BURO, simdi)).fetchone()[0]
    satir, son = conn.execute(
        "SELECT COUNT(*), MAX(snapshot_at) FROM buro_yorungesi WHERE bookmaker=?",
        (BURO,)).fetchone()
    # ilk gorus ile kickoff arasi (saat): acilisin ne kadar erken yakalandigi
    onde = conn.execute(
        """SELECT AVG((julianday(kickoff) - julianday(s)) * 24)
           FROM (SELECT fixture_id, kickoff, MIN(snapshot_at) s FROM buro_yorungesi
                 WHERE bookmaker=? GROUP BY fixture_id)""", (BURO,)).fetchone()[0]
    kapanisli = sum(1 for r in acilis_havuzu(conn) if r[-1] is not None)
    ligler = dict(conn.execute(
        "SELECT league, COUNT(DISTINCT fixture_id) FROM buro_yorungesi "
        "WHERE bookmaker=? GROUP BY league", (BURO,)).fetchall())
    return {"fikstur": int(fikstur), "cozulmus": int(cozulmus),
            "bekleyen": int(bekleyen), "satir": int(satir),
            "son_fotograf": son, "onde_saat": (round(float(onde), 1) if onde else None),
            "havuz": len(acilis_havuzu(conn)), "havuz_kapanisli": kapanisli,
            "ligler": ligler}


def print_kapsam(conn: sqlite3.Connection) -> None:
    k = kapsam(conn)
    print(f"  Bet365 yorungesi: {k['fikstur']} fikstur ({k['satir']} satir), "
          f"cozulmus {k['cozulmus']}, arsiv bekleyen {k['bekleyen']}, "
          f"son fotograf {k['son_fotograf'] or '-'}, ilk gorus ort. "
          f"{k['onde_saat'] if k['onde_saat'] is not None else '-'} sa once; "
          f"havuz {k['havuz']} mac ({k['havuz_kapanisli']} kapanisli)")
    if k["ligler"]:
        print("  lig: " + ", ".join(f"{lg} {n}" for lg, n in sorted(k["ligler"].items())))
