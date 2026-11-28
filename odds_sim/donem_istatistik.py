"""Yari bazli mac istatistikleri — api-football `/fixtures/statistics?half=true`.

(2026-09-06, Hakan: "AF yari verisini de bagla".) Sonuclar sayfasinin mac
detayindaki Mac / 1. Yari / 2. Yari sekmeleri icin SALT GOSTERIM verisi:
karar akisina, modele ve settle'a GIRMEZ (tuketicisi yalniz panel).

OLCULDU (2026-09-06, 4 istek): yanit `statistics` (mac) yaninda
`statistics_1h` ve `statistics_2h` listeleri tasiyor — sut (isabetli / dis /
toplam / blok / ceza sahasi ici-disi), faul, korner, ofsayt, topla oynama,
sari / kirmizi kart, kaleci kurtarisi, pas (toplam / isabetli / %),
expected_goals. FAUL yarida null donuyor. Saglayici: yari verisi 2024
sezonundan itibaren (ILK_SEZON). Yari toplamlari mac toplamina esit
(Villa sut 0+3=3, Newcastle 8+8=16; korner 1+2=3, 3+3=6).

TASARIM KARARLARI:
- Anahtar ARSIV satiridir (source != 'the-odds-api'): korner / kart / xG ile
  AYNI sozlesme — panel ikizi reddettiyse yari verisi de gorunmez.
  Eslestirme xg._find_match ile (ayni ad koprusu, ayni tarih toleransi).
- Mac basina 1 istatistik istegi + lig-sezon basina 1 fikstur listesi.
  SEZON-MAJOR sira: once butun liglerin guncel sezonu (en yeni mac once —
  Sonuclar en cok dunku maci sorar), sonra eski sezonlar; gunluk tavan
  (`api_limit`) backlog'u gunlere yayar. Butce fikstur listesini de sayar
  (xg bulgu 6: istek atilmadan ONCE dusulur).
- Bos yanit (saglayicida istatistik yok) TUM kolonlari NULL satirla
  ISARETLENIR; `cekim` damgasi PROB_YENIDEN_GUN sonra yeniden denemenin
  esigidir (xg_probed_at emsali — damgasiz kalsa her gun istek harcardi).
- xG FILL-ONLY, YALNIZ xg.APIFOOTBALL_LEAGUES'te (T1/B1): yanittaki
  expected_goals yalniz o liglerde, yalniz `matches.xg_h` NULL ise ve
  xg._write_xg kapisindan (H3, MAX_XG) gecerse yazilir — xg dilimi orada
  istek harcamaz. Understat liglerinde (E0/SP1/I1/F1) HIC yazilmaz: xG
  kaynak soyu (Model B'nin kaynak bazli olcegi) bu hattan degismez.
- Elenen deger SESSIZ DUSMEZ (H3): sonlu-olmayan / negatif / araligi asan
  deger None olur ve `elenen` sayacina girer.
"""

from __future__ import annotations

import math
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from . import api_football as af
from . import value, xg

DONEMLER = ("mac", "iy", "2y")
_YANIT_DONEM = {"statistics": "mac", "statistics_1h": "iy", "statistics_2h": "2y"}
KAYNAK = "api-football"
PROB_YENIDEN_GUN = 30
ILK_SEZON = 2024      # saglayici: yari verisi bu sezondan itibaren (olculdu)
_BITMIS = ("FT", "AET", "PEN")

# Lig evreni: panelin gosterdigi ligler (akis + izleme) icinden AF kimligi
# olanlar. PROBE_LEAGUE_IDS'e baglanir, LEAGUE_IDS'e DEGIL — o sozluk
# fetch-history'nin AF-yedek yolunu secer ve E0/SP1/I1/F1'i icermez.
LIGLER = tuple(lg for lg in value.PANEL_LEAGUES if lg in af.PROBE_LEAGUE_IDS)

# (AF `type`, kolon govdesi, tur). Tablo kolonlari ev_<govde> / dep_<govde>;
# db.SCHEMA'daki liste bununla BIREBIR (tests/test_donem_istatistik.py kilidi).
ISTATISTIKLER: tuple[tuple[str, str, str], ...] = (
    ("Shots on Goal", "sut_isabet", "int"),
    ("Shots off Goal", "sut_dis", "int"),
    ("Total Shots", "sut", "int"),
    ("Blocked Shots", "sut_blok", "int"),
    ("Shots insidebox", "sut_ceza", "int"),
    ("Shots outsidebox", "sut_uzak", "int"),
    ("Fouls", "faul", "int"),
    ("Corner Kicks", "korner", "int"),
    ("Offsides", "ofsayt", "int"),
    ("Ball Possession", "topla", "yuzde"),
    ("Yellow Cards", "sari", "int"),
    ("Red Cards", "kirmizi", "int"),
    ("Goalkeeper Saves", "kurtaris", "int"),
    ("Total passes", "pas", "int"),
    ("Passes accurate", "pas_isabet", "int"),
    ("Passes %", "pas_yuzde", "yuzde"),
    ("expected_goals", "xg", "float"),
)
KOLONLAR: tuple[str, ...] = tuple(g for _, g, _ in ISTATISTIKLER)
_TUR = {g: t for _, g, t in ISTATISTIKLER}
_AF_TIP = {tip.strip().lower(): g for tip, g, _ in ISTATISTIKLER}
TABLO_KOLONLARI: tuple[str, ...] = tuple(
    f"{taraf}_{g}" for g in KOLONLAR for taraf in ("ev", "dep"))
_MAX_SAYI = 1000     # tek macta 1000'i asan sayim yok (pas dahil ~450 olculdu)


def _deger(tur: str, ham: Any) -> tuple[int | float | None, bool]:
    """(deger, elendi_mi). None girdi ELEME degil — saglayici 'yok' diyor."""
    if ham is None:
        return None, False
    try:
        if tur == "yuzde":
            v: float = float(str(ham).strip().rstrip("%"))
        else:
            v = float(ham)
    except (TypeError, ValueError):
        return None, True
    if not math.isfinite(v) or v < 0:
        return None, True
    if tur == "yuzde":
        return (int(round(v)), False) if v <= 100 else (None, True)
    if tur == "float":
        return (v, False) if v <= xg.MAX_XG else (None, True)
    return (int(round(v)), False) if v <= _MAX_SAYI else (None, True)


def _taraf_satiri(liste: Any) -> tuple[dict[str, int | float | None], int]:
    out: dict[str, int | float | None] = {g: None for g in KOLONLAR}
    elenen = 0
    for s in liste or []:
        if not isinstance(s, dict):
            continue
        g = _AF_TIP.get(str(s.get("type", "")).strip().lower())
        if g is None:
            continue                      # goals_prevented gibi izin disi alan
        v, elendi = _deger(_TUR[g], s.get("value"))
        out[g] = v
        elenen += int(elendi)
    return out, elenen


def yanit_satirlari(yanit: Any, ev_id: int, dep_id: int,
                    ) -> tuple[dict[str, dict[str, int | float | None]], int]:
    """/fixtures/statistics yaniti -> {donem: {ev_<g>/dep_<g>: deger}}, elenen.

    Takim kimligi FIKSTUR yanitindan gelir (ev_id / dep_id); istatistik
    yanitinin sirasi guvenilmez. Bir donemde iki taraf da yoksa o donem
    YAZILMAZ (yarim satir yok). Yari listeleri yoksa yalniz 'mac' doner
    (saglayici o sezonda yari verisi tutmuyorsa)."""
    taraflar: dict[int, dict[str, Any]] = {}
    for t in yanit or []:
        if not isinstance(t, dict):
            continue
        try:
            tid = int(t["team"]["id"])
        except (KeyError, TypeError, ValueError):
            continue
        taraflar[tid] = t
    ev, dep = taraflar.get(ev_id), taraflar.get(dep_id)
    if ev is None or dep is None:
        return {}, 0
    out: dict[str, dict[str, int | float | None]] = {}
    elenen = 0
    for anahtar, donem in _YANIT_DONEM.items():
        if anahtar not in ev or anahtar not in dep:
            continue
        e, n1 = _taraf_satiri(ev.get(anahtar))
        d, n2 = _taraf_satiri(dep.get(anahtar))
        elenen += n1 + n2
        satir: dict[str, int | float | None] = {}
        for g in KOLONLAR:
            satir[f"ev_{g}"] = e[g]
            satir[f"dep_{g}"] = d[g]
        out[donem] = satir
    return out, elenen


def _yaz(conn: sqlite3.Connection, mid: int, fixture_id: int | None,
         satirlar: dict[str, dict[str, int | float | None]],
         now: datetime) -> None:
    """Uc donemi de yazar; eksik donem TUM kolonlari NULL (isaret satiri)."""
    cekim = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    kolon = ", ".join(TABLO_KOLONLARI)
    yer = ", ".join("?" for _ in TABLO_KOLONLARI)
    guncelle = ", ".join(f"{k} = excluded.{k}" for k in
                         ("fixture_id", "kaynak", "cekim", *TABLO_KOLONLARI))
    for donem in DONEMLER:
        d = satirlar.get(donem) or {}
        conn.execute(
            f"""INSERT INTO donem_istatistik
                    (match_id, donem, fixture_id, kaynak, cekim, {kolon})
                VALUES (?, ?, ?, ?, ?, {yer})
                ON CONFLICT(match_id, donem) DO UPDATE SET {guncelle}""",
            (mid, donem, fixture_id, KAYNAK, cekim,
             *[d.get(k) for k in TABLO_KOLONLARI]))


def _yeniden_esigi(now: datetime) -> str:
    return (now - timedelta(days=PROB_YENIDEN_GUN)).strftime("%Y-%m-%dT%H:%M:%SZ")


def bekleyen_maclar(conn: sqlite3.Connection, lig: str, sezon: int,
                    now: datetime) -> list[tuple[int, str]]:
    """Sezonun istatistigi HENUZ olmayan (ya da bos isaretli ve yeniden
    deneme esigini asmis) sonuclanmis ARSIV maclari — yeni tarih once."""
    return [(int(r[0]), str(r[1])) for r in conn.execute(
        """SELECT m.id, date(m.match_date)
           FROM matches m
           LEFT JOIN donem_istatistik d ON d.match_id = m.id AND d.donem = 'mac'
           WHERE m.league = ? AND m.source != 'the-odds-api' AND m.ftr IS NOT NULL
                 AND m.match_date >= ? AND m.match_date < ?
                 AND (d.id IS NULL
                      OR (d.ev_sut IS NULL AND d.ev_korner IS NULL
                          AND d.ev_xg IS NULL AND d.cekim < ?))
           ORDER BY m.match_date DESC, m.id DESC""",
        (lig, f"{sezon}-07-01", f"{sezon + 1}-07-01", _yeniden_esigi(now)))]


def sezonlar(now: datetime | None = None) -> list[int]:
    """Icinde bulunulan AF sezonundan ILK_SEZON'a, YENIDEN ESKIYE."""
    now = now or datetime.now(timezone.utc)
    guncel = now.year if now.month >= 7 else now.year - 1
    return list(range(guncel, ILK_SEZON - 1, -1))


def _fikstur_haritasi(conn: sqlite3.Connection, lig: str, fiksturler: list,
                      ) -> tuple[dict[int, tuple[int, int, int]], list[tuple[str, str]]]:
    """AF fiksturu -> arsiv mac id: {mid: (fixture_id, ev_id, dep_id)}, eslesmeyen adlar."""
    harita: dict[int, tuple[int, int, int]] = {}
    eslesmeyen: list[tuple[str, str]] = []
    for f in fiksturler:
        try:
            if f["fixture"]["status"]["short"] not in _BITMIS:
                continue
            gun = str(f["fixture"]["date"])[:10]
            ev, dep = f["teams"]["home"]["name"], f["teams"]["away"]["name"]
            fid = int(f["fixture"]["id"])
            ev_id, dep_id = int(f["teams"]["home"]["id"]), int(f["teams"]["away"]["id"])
        except (KeyError, TypeError, ValueError):
            continue
        mid = xg._find_match(conn, lig, gun, ev, dep)
        if mid is None:
            eslesmeyen.append((ev, dep))
            continue
        harita[int(mid)] = (fid, ev_id, dep_id)
    return harita, eslesmeyen


def topla(conn: sqlite3.Connection, api_limit: int = 85, sleep_s: float = 1.0,
          now: datetime | None = None, ligler: tuple[str, ...] | None = None,
          sezon_listesi: list[int] | None = None, kuru: bool = False) -> dict[str, Any]:
    """Gunluk dilim: bekleyen arsiv maclari icin yari bazli istatistik ceker.

    `kuru=True`: yalniz fikstur listesi + ad koprusu olcumu (istatistik
    istegi YOK) — yeni lig / sezon acilisinda ad-denetimi gibi kullanilir.
    Donus: sayaclar (requests dahil) + lig-sezon basina ozet.
    """
    now = now or datetime.now(timezone.utc)
    ozet: dict[str, Any] = {"requests": 0, "islendi": 0, "bos": 0, "elenen": 0,
                            "eslesmedi": 0, "xg_yazildi": 0, "bekleyen": 0,
                            "ligler": {}}
    if api_limit <= 0 and not kuru:
        print("  yari istatistik dilimi atlandi: istek butcesi 0 (API anahtari yok?)")
        return ozet
    butce = api_limit
    # SEZON-MAJOR sira (canlida olculdu, ilk kosum 2026-09-06): lig-major
    # sirada T1'in 2025 backlog'u gunluk butceyi yutuyor (T1/2026 27 +
    # T1/2025 56 = 85) ve E0/SP1/I1/F1/B1/D1'nin DUNKU maclari gunlerce
    # sira bekleyecekti. Once BUTUN liglerin guncel sezonu (dunku maclar,
    # az istek), sonra eski sezonlar.
    for sezon in (sezon_listesi if sezon_listesi is not None else sezonlar(now)):
        if not kuru and butce <= 1:
            break
        for lig in (ligler or LIGLER):
            if not kuru and butce <= 1:
                break
            bekleyen = bekleyen_maclar(conn, lig, sezon, now)
            if not bekleyen:
                continue
            etiket = f"{lig}/{sezon}"
            ozet["requests"] += 1
            butce -= 1
            try:
                r = af._get("/fixtures", league=af.PROBE_LEAGUE_IDS[lig], season=sezon)
                r = af.dogrula_fikstur(r, f"{etiket} donem")
            except af.ApiFootballError as e:
                print(f"  {etiket} (donem): fikstur listesi alinamadi — {e}")
                xg.af_saglik_kaydet(conn, False, f"{etiket} donem fixtures: {e}")
                continue
            xg.af_saglik_kaydet(conn, True)
            harita, eslesmeyen = _fikstur_haritasi(conn, lig, r.get("response", []))
            hedef = [(mid, gun) for mid, gun in bekleyen if mid in harita]
            ozet["eslesmedi"] += len(eslesmeyen)
            lig_ozet: dict[str, Any] = {"bekleyen": len(bekleyen), "hedef": len(hedef),
                                        "eslesmeyen": eslesmeyen, "islendi": 0,
                                        "bos": 0, "istek": 1}
            ozet["ligler"][etiket] = lig_ozet
            if kuru:
                print(f"  {etiket} (donem, kuru): {len(bekleyen)} bekleyen, "
                      f"{len(hedef)} fiksture bagli, {len(eslesmeyen)} ad eslesmedi")
                for ev, dep in eslesmeyen[:12]:
                    print(f"      eslesmeyen: {ev} - {dep}")
                continue
            for mid, _gun in hedef:
                if butce <= 0:
                    break
                if sleep_s > 0:
                    time.sleep(sleep_s)
                ozet["requests"] += 1
                lig_ozet["istek"] += 1
                butce -= 1
                fid, ev_id, dep_id = harita[mid]
                try:
                    ist = af._get("/fixtures/statistics", fixture=fid, half="true")
                    ist = af.dogrula_yanit(ist, f"{etiket} donem istatistik")
                except af.ApiFootballError as e:
                    print(f"  {etiket} (donem): istatistik hatasi — {e}")
                    xg.af_saglik_kaydet(conn, False, f"{etiket} donem istatistik: {e}")
                    break
                xg.af_saglik_kaydet(conn, True)
                satirlar, elenen = yanit_satirlari(ist.get("response", []), ev_id, dep_id)
                _yaz(conn, mid, fid, satirlar, now)
                ozet["elenen"] += elenen
                mac = satirlar.get("mac")
                if mac is None:
                    ozet["bos"] += 1
                    lig_ozet["bos"] += 1
                else:
                    ozet["islendi"] += 1
                    lig_ozet["islendi"] += 1
                    ev_xg, dep_xg = mac.get("ev_xg"), mac.get("dep_xg")
                    if (lig in xg.APIFOOTBALL_LEAGUES
                            and ev_xg is not None and dep_xg is not None):
                        row = conn.execute("SELECT xg_h FROM matches WHERE id = ?",
                                           (mid,)).fetchone()
                        if row and row[0] is None and xg._write_xg(
                                conn, mid, float(ev_xg), float(dep_xg), KAYNAK):
                            ozet["xg_yazildi"] += 1
                if (lig_ozet["islendi"] + lig_ozet["bos"]) % 20 == 0:
                    conn.commit()      # uzun dilim yarida kalirsa ilerleme kalsin
            conn.commit()
            kalan = len(hedef) - lig_ozet["islendi"] - lig_ozet["bos"]
            ozet["bekleyen"] += kalan
            ek = f", {ozet['elenen']} deger ELENDI" if ozet["elenen"] else ""
            print(f"  {etiket} (donem): {lig_ozet['islendi']} islendi, "
                  f"{lig_ozet['bos']} bos, {len(eslesmeyen)} ad eslesmedi, "
                  f"{kalan} bekliyor ({lig_ozet['istek']} istek){ek}")
    return ozet


def kapsam(conn: sqlite3.Connection) -> list[tuple[str, int, int, int]]:
    """Lig bazinda (sonuclanmis arsiv maci, mac istatistigi dolu, yari dolu) — 2024-07'den beri."""
    return [(str(r[0]), int(r[1]), int(r[2]), int(r[3])) for r in conn.execute(
        f"""SELECT m.league, COUNT(*),
                   SUM(CASE WHEN d.ev_sut IS NOT NULL OR d.ev_korner IS NOT NULL THEN 1 ELSE 0 END),
                   SUM(CASE WHEN y.ev_sut IS NOT NULL OR y.ev_korner IS NOT NULL THEN 1 ELSE 0 END)
            FROM matches m
            LEFT JOIN donem_istatistik d ON d.match_id = m.id AND d.donem = 'mac'
            LEFT JOIN donem_istatistik y ON y.match_id = m.id AND y.donem = 'iy'
            WHERE m.ftr IS NOT NULL AND m.source != 'the-odds-api'
                  AND m.match_date >= '{ILK_SEZON}-07-01'
                  AND m.league IN ({",".join("?" for _ in LIGLER)})
            GROUP BY m.league ORDER BY m.league""", LIGLER)]


def print_kapsam(conn: sqlite3.Connection) -> None:
    print(f"\n  Yari istatistik kapsami ({ILK_SEZON}-07'den beri bitmis arsiv maclari):")
    for lig, n, mac, yari in kapsam(conn):
        print(f"    {lig:4s}: mac {mac:5d}/{n:5d}  yari {yari:5d}/{n:5d}")
