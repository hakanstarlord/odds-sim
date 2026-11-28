"""H2 protokolu Yol B: TUM resmi maclari (lig + kupa + Avrupa) API-Football'dan
ceker ki 'dinlenme suresi' gercek onceki mactan hesaplanabilsin.

Neden gerekli: matches tablosu YALNIZ lig maclarini icerir. Persembe Avrupa
maci oynayan takimin gercek dinlenmesi 3 gundur ama lig araligi 7 gun gorunur.
Bu olcum hatasi takim gucuyle KORELEDIR (Avrupa'ya guclu takimlar gider), yani
duzeltilmezse H2 sahte bir 'uzun dinlenme -> iyi performans' sinyali uretir.

Tasarim:
- Takim BAZINDA cekilir (/fixtures?team=&season=), turnuva bazinda DEGIL:
  turnuva listesi elle sayilirsa Super Kupa / playoff / eleme turlari
  unutulur; takim ucu tanim geregi eksiksizdir.
- Kanonik data/odds_sim.db'ye DOKUNULMAZ. Ayri arastirma dosyasi:
  data/h2_fixtures.db
- Yeniden calistirilabilir: tamamlanan (takim, sezon) ciftleri atlanir.
- Ad eslemesi sessizce dusurulmez; eslenmeyen her ad raporlanir (P0 dersi).

Kullanim:
    PYTHONPATH=. python arastirma/h2_fikstur_cek.py --tahmin   # istek sayisi
    PYTHONPATH=. python arastirma/h2_fikstur_cek.py            # cek
"""

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

from odds_sim import api_football as af
from odds_sim import db, teams
from odds_sim.value import ACTIVE_LEAGUES

# API-Football lig kimlikleri. T1/B1 api_football.LEAGUE_IDS'te zaten var;
# football-data kapsamindaki dortu burada tanimli ve --tahmin adiminda
# /leagues ucundan DOGRULANIR (sabit kimlige korlemesine guvenilmez).
LEAGUE_IDS = {
    "T1": 203,   # Turkiye Super Lig
    "E0": 39,    # Ingiltere Premier League
    "SP1": 140,  # Ispanya La Liga
    "I1": 135,   # Italya Serie A
    "F1": 61,    # Fransa Ligue 1
    "B1": 144,   # Belcika Jupiler Pro League
    # Feeder ligler: backtest.load_league egitim havuzuna bunlari da katiyor.
    # Cekilmezlerse egitim satirlarinin yarisinda kovaryat 0 kalir ve beta
    # yalniz ust lig satirlarindan kestirilir (E0'da kapsam %50.2 olculdu).
    "T1B": 204, "E0B": 40, "SP1B": 141, "I1B": 136, "F1B": 62,
}

OUT_DB = db.DB_PATH.parent / "h2_fixtures.db"


def load_env() -> None:
    p = Path(".env")
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def init_out(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS team_fixtures (
        our_team    TEXT NOT NULL,
        league      TEXT NOT NULL,
        season      INTEGER NOT NULL,
        fixture_id  INTEGER NOT NULL,
        match_date  TEXT NOT NULL,
        comp_id     INTEGER,
        comp_name   TEXT,
        comp_type   TEXT,
        opp_name    TEXT,
        status      TEXT,
        PRIMARY KEY (our_team, fixture_id)
    );
    CREATE INDEX IF NOT EXISTS ix_tf_team_date ON team_fixtures(our_team, match_date);
    CREATE TABLE IF NOT EXISTS fetched (
        league TEXT NOT NULL, season INTEGER NOT NULL, api_team_id INTEGER NOT NULL,
        our_team TEXT, n INTEGER, PRIMARY KEY (league, season, api_team_id)
    );
    CREATE TABLE IF NOT EXISTS unmatched (
        league TEXT, season INTEGER, api_team_id INTEGER, api_name TEXT,
        PRIMARY KEY (league, season, api_team_id)
    );
    """)
    conn.commit()


def db_seasons(src: sqlite3.Connection, league: str) -> list[int]:
    """Bizim veride o ligin sezon baslangic yillari."""
    rows = src.execute(
        """SELECT DISTINCT substr(match_date,1,4) AS y, substr(match_date,6,2) AS m
           FROM matches WHERE league = ? AND match_date IS NOT NULL""",
        (league,)).fetchall()
    yil = set()
    for y, m in rows:
        if not y or not m:
            continue
        y, m = int(y), int(m)
        yil.add(y if m >= 7 else y - 1)
    return sorted(y for y in yil if 2000 < y < 2100)


def db_team_names(src: sqlite3.Connection, league: str) -> list[str]:
    """Ligin (ve feeder'inin) bizdeki takim adlari."""
    from odds_sim.backtest import FEEDER_LEAGUE
    lgs = [league] + ([FEEDER_LEAGUE[league]] if league in FEEDER_LEAGUE else [])
    q = f"""SELECT DISTINCT home_team FROM matches WHERE league IN ({','.join('?'*len(lgs))})
            UNION SELECT DISTINCT away_team FROM matches WHERE league IN ({','.join('?'*len(lgs))})"""
    return [r[0] for r in src.execute(q, (*lgs, *lgs)) if r[0]]


def dogrula_ligler() -> None:
    print("=== Lig kimligi dogrulamasi (/leagues) ===")
    for lg, lid in LEAGUE_IDS.items():
        try:
            r = af._get("/leagues", id=lid)
            resp = r.get("response", [])
            if not resp:
                print(f"  {lg:4s} id={lid}: YANIT BOS — KIMLIK SUPHELI")
                continue
            d = resp[0]
            print(f"  {lg:4s} id={lid}: {d['league']['name']} / {d['country']['name']}")
        except af.ApiFootballError as e:
            print(f"  {lg:4s} id={lid}: HATA {e}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tahmin", action="store_true",
                    help="istek sayisini tahmin et, veri cekme")
    ap.add_argument("--uyku", type=float, default=0.25,
                    help="istekler arasi saniye (varsayilan 0.25)")
    args = ap.parse_args()

    load_env()
    if not af.has_key():
        sys.exit("API_FOOTBALL_KEY yok — .env dosyasina ekleyin.")

    src = db.connect()
    out = sqlite3.connect(OUT_DB)
    init_out(out)

    from odds_sim.backtest import FEEDER_LEAGUE
    hedef = list(ACTIVE_LEAGUES)
    hedef += [FEEDER_LEAGUE[lg] for lg in ACTIVE_LEAGUES
              if lg in FEEDER_LEAGUE and FEEDER_LEAGUE[lg] in LEAGUE_IDS]

    plan: list[tuple[str, int]] = []
    for lg in hedef:
        for s in db_seasons(src, lg):
            plan.append((lg, s))

    print(f"Kapsam: {len(hedef)} lig, {len(plan)} lig-sezon")
    for lg in hedef:
        ss = [s for lig, s in plan if lig == lg]
        print(f"  {lg:4s}: {ss}")

    if args.tahmin:
        dogrula_ligler()
        print(f"\nTahmini istek: {len(plan)} (takim listesi) "
              f"+ ~{len(plan)*20} (takim-sezon fikstur) = ~{len(plan)*21}")
        r = af._get("/status")
        q = r["response"]["requests"]
        print(f"Bugunku kota: {q['current']}/{q['limit_day']}")
        return

    istek = 0
    t_bas = time.time()
    for lg, season in plan:
        bilinen = db_team_names(src, lg)
        try:
            r = af._get("/teams", league=LEAGUE_IDS[lg], season=season)
            istek += 1
        except af.ApiFootballError as e:
            print(f"  {lg}/{season}: takim listesi alinamadi — {e}", flush=True)
            continue
        time.sleep(args.uyku)

        takimlar = []
        for t in r.get("response", []):
            api_id = t["team"]["id"]
            api_ad = t["team"]["name"]
            bizim = teams.map_name(api_ad, bilinen)
            if bizim is None:
                out.execute("INSERT OR REPLACE INTO unmatched VALUES (?,?,?,?)",
                            (lg, season, api_id, api_ad))
                continue
            takimlar.append((api_id, api_ad, bizim))
        out.commit()

        var = {r[0] for r in out.execute(
            "SELECT api_team_id FROM fetched WHERE league=? AND season=?", (lg, season))}
        kalan = [t for t in takimlar if t[0] not in var]
        print(f"{lg}/{season}: {len(takimlar)} takim eslesti, {len(kalan)} cekilecek "
              f"(atlanan {len(takimlar)-len(kalan)})", flush=True)

        for api_id, api_ad, bizim in kalan:
            try:
                fr = af._get("/fixtures", team=api_id, season=season)
                istek += 1
            except af.ApiFootballError as e:
                print(f"    {bizim}: fikstur alinamadi — {e}", flush=True)
                continue
            n = 0
            for f in fr.get("response", []):
                fx, lgd, tm = f["fixture"], f["league"], f["teams"]
                st = fx["status"]["short"]
                # oynanmamis/iptal maclar dinlenme hesabina girmez
                if st not in {"FT", "AET", "PEN"}:
                    continue
                rakip = (tm["away"]["name"] if tm["home"]["id"] == api_id
                         else tm["home"]["name"])
                out.execute(
                    "INSERT OR REPLACE INTO team_fixtures VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (bizim, lg, season, fx["id"], fx["date"][:10],
                     lgd.get("id"), lgd.get("name"), lgd.get("type"), rakip, st))
                n += 1
            out.execute("INSERT OR REPLACE INTO fetched VALUES (?,?,?,?,?)",
                        (lg, season, api_id, bizim, n))
            out.commit()
            time.sleep(args.uyku)

        gecen = time.time() - t_bas
        print(f"  ... {istek} istek, {gecen/60:.1f} dk", flush=True)

    n_fx = out.execute("SELECT COUNT(*) FROM team_fixtures").fetchone()[0]
    n_un = out.execute("SELECT COUNT(*) FROM unmatched").fetchone()[0]
    print(f"\nBITTI: {istek} istek | {n_fx:,} fikstur satiri | "
          f"{n_un} eslenmeyen ad -> {OUT_DB}")
    if n_un:
        print("\nESLENMEYEN ADLAR (teams.ALIASES'a bakilmali):")
        for r in out.execute(
                "SELECT league, api_name, COUNT(*) FROM unmatched "
                "GROUP BY league, api_name ORDER BY league, api_name"):
            print(f"  {r[0]:4s} {r[1]}")


if __name__ == "__main__":
    main()
