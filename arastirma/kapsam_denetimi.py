"""API-Football Pro coverage audit — 2026-07-25.

13 lig x 3 sezon (2023/2024/2025) icin xG, korner, sut, lineup, injury
doluluk ornekleme denetimi. Rapor onerisi (veri platformlari raporu, 7. bolum):
her lig x sezon x veri turu hucresi GERCEK API yanitiyla dogrulanir,
pazarlama sayfasina guvenilmez.

Ornekleme: sezonun bitmis maclari tarih sirasinda %10/%30/%50/%70/%90
konumlarindan 5 mac; her birine /fixtures/statistics. Lineup icin 1 mac,
injuries lig-sezon basina 1 istek. Maliyet: lig-sezon basina 8 istek.

Cikti: stdout ozet + JSON (ham kanit) scratchpad'e.
"""

import json
import sys
import time

import requests

ENV_PATH = ".env"  # repo kokunden calistirin
OUT_JSON = "data/kapsam_denetimi_ham.json"
BASE = "https://v3.football.api-sports.io"
SLEEP = 0.35  # Pro dakika limiti icin guvenli tempo

# Proje fit evreni (10) + Iskandinav kesif (3). Adlar yanittan dogrulanir.
LEAGUES = {
    "E0": 39, "D1": 78, "SP1": 140, "I1": 135, "F1": 61,
    "T1": 203, "B1": 144, "N1": 88, "P1": 94, "G1": 197,
    "DK": 119,  # Danimarka Superliga
    "SE": 113,  # Isvec Allsvenskan (takvim yili sezonu)
    "NO": 103,  # Norvec Eliteserien (takvim yili sezonu)
}
SEASONS = (2023, 2024, 2025)

_key = ""
with open(ENV_PATH, encoding="utf-8") as f:
    for line in f:
        if line.strip().startswith("API_FOOTBALL_KEY="):
            _key = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
if not _key:
    sys.exit("anahtar yok")

_n_requests = 0


def get(path, **params):
    global _n_requests
    time.sleep(SLEEP)
    r = requests.get(BASE + path, params=params,
                     headers={"x-apisports-key": _key}, timeout=30)
    if r.status_code == 429:
        time.sleep(61)
        r = requests.get(BASE + path, params=params,
                         headers={"x-apisports-key": _key}, timeout=30)
    r.raise_for_status()
    _n_requests += 1
    data = r.json()
    if data.get("errors"):
        raise RuntimeError(str(data["errors"]))
    return data


def stat_keys(resp):
    """Istatistik yanitindaki anahtar kumesi + xG/korner/sut degerleri."""
    out = {"xg": 0, "corners": 0, "shots": 0, "teams": 0}
    for taraf in resp.get("response", []):
        out["teams"] += 1
        for s in taraf.get("statistics", []):
            key = str(s.get("type", "")).strip().lower().replace(" ", "_")
            if key in ("expected_goals", "xg") and s.get("value") is not None:
                out["xg"] += 1
            if key == "corner_kicks" and s.get("value") is not None:
                out["corners"] += 1
            if key == "total_shots" and s.get("value") is not None:
                out["shots"] += 1
    return out


sonuc = {}
for kod, lid in LEAGUES.items():
    for season in SEASONS:
        hucre = {"lig_adi": None, "ft": 0, "ornek": 0, "xg_tam": 0,
                 "korner_tam": 0, "sut_tam": 0, "lineup": None,
                 "injury_n": None, "hata": None}
        try:
            fx = get("/fixtures", league=lid, season=season)
            resp = fx.get("response", [])
            if resp:
                hucre["lig_adi"] = resp[0]["league"]["name"]
            ft = sorted((f for f in resp
                         if f["fixture"]["status"]["short"] in ("FT", "AET", "PEN")),
                        key=lambda f: f["fixture"]["date"])
            hucre["ft"] = len(ft)
            if ft:
                n = len(ft)
                idx = sorted({int(n * p) for p in (0.1, 0.3, 0.5, 0.7, 0.9)})
                ornekler = [ft[min(i, n - 1)] for i in idx]
                hucre["ornek"] = len(ornekler)
                for f in ornekler:
                    st = stat_keys(get("/fixtures/statistics",
                                       fixture=f["fixture"]["id"]))
                    if st["xg"] >= 2:
                        hucre["xg_tam"] += 1
                    if st["corners"] >= 2:
                        hucre["korner_tam"] += 1
                    if st["shots"] >= 2:
                        hucre["sut_tam"] += 1
                lu = get("/fixtures/lineups",
                         fixture=ornekler[len(ornekler) // 2]["fixture"]["id"])
                hucre["lineup"] = len(lu.get("response", [])) >= 2
            inj = get("/injuries", league=lid, season=season)
            hucre["injury_n"] = len(inj.get("response", []))
        except Exception as e:  # hucre bagimsiz: tek hata denetimi durdurmasin
            hucre["hata"] = str(e)[:200]
        sonuc[f"{kod}/{season}"] = hucre
        print(f"{kod}/{season}: ad={hucre['lig_adi']} ft={hucre['ft']} "
              f"xg={hucre['xg_tam']}/{hucre['ornek']} "
              f"korner={hucre['korner_tam']}/{hucre['ornek']} "
              f"sut={hucre['sut_tam']}/{hucre['ornek']} "
              f"lineup={hucre['lineup']} injury={hucre['injury_n']} "
              f"hata={hucre['hata']}", flush=True)

# T1B (TFF 1. Lig) 2025-26 fikstur varligi — feeder tarihi Pro ile acilir mi
try:
    fx = get("/fixtures", league=204, season=2025)
    ft = [f for f in fx.get("response", [])
          if f["fixture"]["status"]["short"] in ("FT", "AET", "PEN")]
    sonuc["T1B/2025"] = {"ft": len(ft)}
    print(f"T1B/2025: ft={len(ft)}", flush=True)
except Exception as e:
    sonuc["T1B/2025"] = {"hata": str(e)[:200]}
    print(f"T1B/2025: hata={e}", flush=True)

with open(OUT_JSON, "w", encoding="utf-8") as f:
    json.dump(sonuc, f, ensure_ascii=False, indent=1)
print(f"\nTOPLAM ISTEK: {_n_requests}")
print(f"JSON: {OUT_JSON}")
