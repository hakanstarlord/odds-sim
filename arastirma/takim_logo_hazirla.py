"""Takim armalarini indirir, KOYU tema icin hazirlar ve panel adlarina esler.

Kaynak: github.com/luukhopman/football-logos (Hakan'in isaret ettigi depo;
Transfermarkt kulup armalari). Guncel sezon `logos/`, gecmis sezonlar
`history/<sezon>/` altinda — kume dusen/cikan takimlar icin ikisi de taranir.

ISIM ESLEME EN KRITIK KISIM. Depo Transfermarkt adlarini kullaniyor
("Basaksehir FK", "Brighton & Hove Albion"), panel ise football-data /
api-football evrenini ("Basaksehir", "Brighton"). YANLIS ARMA GOSTERMEK
armasiz birakmaktan KOTUDUR, o yuzden eslesme muhafazakardir:

  1. normalize edilmis ad BIREBIR ayni  -> eslesir
  2. ALIAS sozlugunde elle tanimli      -> eslesir
  3. bulanik oran >= ORAN_ESIK VE ikinciyle arasi >= ORAN_MARJ -> eslesir
  4. digerleri                          -> ESLESMEZ, raporlanir

Alt-kume (tek token icerme) eslesmesi BILINCLI OLARAK YOK: CLAUDE.md'deki
aksanli Atletico->Real vakasi tam olarak bu yuzden olusmustu.

Cikti:
  static/takimlar/<dosya>.png   — koyu tema varyanti armalar
  static/takimlar/eslesme.json  — {lig: {panel takim adi: dosya adi}}

Panel calisma aninda YALNIZ bu JSON'a bakar; bulanik eslesme uretim
kodunda calismaz.

DIKKAT — YEREL VERITABANI BAYATTIR: panel_takimlari() data/odds_sim.db'yi
okur, canli veritabani ise SUNUCUDADIR. Bir ligin fiksturu sunucuya dusup
buraya dusmediyse o ligin ODDS-API adlari (or. "Besiktas JK", "Kasimpasa SK")
tabloya HIC girmez ve panelde harf avatarina duserler — 2026-07-27'de T1'in
16 takimindan 10'u tam olarak boyle armasiz kaldi, dosyalar depoda oldugu
halde. O tur elle eklendi. Yeniden calistirmadan once ya sunucudan taze bir
DB kopyasi al ya da ciktiyi mevcut eslesme.json ile karsilastir: KAYBOLAN
anahtar regresyondur. tests/test_teams.py hedef dosyasi olmayan anahtari
yakalar, EKSIK anahtari yakalayamaz (fikstur bilgisi testte yok).

Yeniden calistirma: python arastirma/takim_logo_hazirla.py
"""
from __future__ import annotations

import difflib
import io
import json
import pathlib
import re
import sqlite3
import sys
import unicodedata
import urllib.parse

import requests
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from logo_isleme import koyu_tema_varyanti  # noqa: E402

KOK = pathlib.Path(__file__).resolve().parent.parent
DB = KOK / "data" / "odds_sim.db"
OUT_DIR = KOK / "static" / "takimlar"
LOGO_PX = 96

REPO = "luukhopman/football-logos"
DAL = "master"
TREE = f"https://api.github.com/repos/{REPO}/git/trees/{DAL}?recursive=1"
RAW = f"https://raw.githubusercontent.com/{REPO}/{DAL}/"
BASLIK = {"User-Agent": "odds-simulator-logo-hazirla"}

# panel lig kodu -> depo klasor adi
LIG_KLASOR = {
    "E0": "England - Premier League",
    "D1": "Germany - Bundesliga",
    "SP1": "Spain - LaLiga",
    "I1": "Italy - Serie A",
    "F1": "France - Ligue 1",
    "T1": "Türkiye - Süper Lig",
    "N1": "Netherlands - Eredivisie",
    "P1": "Portugal - Liga Portugal",
    "B1": "Belgium - Jupiler Pro League",
    "G1": "Greece - Super League 1",
}

# panelde gorunen en eski sezon (bundan oncesi model egitimi, panel degil)
EN_ESKI_TARIH = "2024-01-01"

ORAN_ESIK = 0.92  # bulanik eslesme alt siniri
ORAN_MARJ = 0.06  # en iyi ile ikinci arasindaki asgari fark

# kulup turu / hukuki bicim eklentileri — eslestirmede atilir.
# DIKKAT: kimligin parcasi olan sozcukler (Real, Inter, Sporting, Athletic,
# Atletico, Union, Standard) BURAYA GIRMEZ.
EKLENTI = {
    "fc", "cf", "sc", "ac", "as", "ss", "ssc", "us", "usl", "sv", "tsv", "tsg",
    "vfl", "vfb", "bsc", "fsv", "sk", "jk", "fk", "afc", "cd", "rc", "rcd",
    "ud", "sd", "ca", "aj", "og", "kv", "kaa", "kvc", "rsc", "bv", "kfc",
    "nec", "psv", "az", "calcio", "club", "cp", "sad", "sl", "sb", "spor",
    "kulubu", "kulubü", "team", "the", "de", "di", "of", "and",
}
# ad icinde gecen kurulus yili / rakam eklentileri
RAKAM = re.compile(r"^(1[6-9]\d\d|0\d|\d{2})$")

# Elle tanimli esleme: {(lig, panel adi): depo dosya adi (uzantisiz)}.
# Panel adlari football-data kisaltmalarindan geliyor ("Wolves", "Ath Madrid",
# "M'gladbach"); depo tam Transfermarkt adini kullaniyor. Bulanik esik bunlari
# BILEREK geciremiyor — 'Ath Madrid' icin en iyi bulanik aday "Real Madrid"
# (0.76) idi, yani otomatik esleme rakibin armasini basardi.
ALIAS: dict[tuple[str, str], str] = {
    # --- Premier League ---
    # 'Coventry' bulanik esikte kaldi (en iyi 0,76 / 'Coventry City') —
    # kisaltilmis ad + tek token fark, tam da ALIAS'in isi. 2026-08-14'te
    # eklendi: kadro tanimi fiksture gecince terfi eden takim haritaya
    # girdi ve armasiz cizildi (Hakan bildirdi).
    ("E0", "Coventry"): "Coventry City",
    ("E0", "Ipswich"): "Ipswich Town",
    ("E0", "Leeds"): "Leeds United",
    ("E0", "Leicester"): "Leicester City",
    ("E0", "Luton"): "Luton Town",
    ("E0", "Man United"): "Manchester United",
    ("E0", "Newcastle"): "Newcastle United",
    ("E0", "Nott'm Forest"): "Nottingham Forest",
    ("E0", "Tottenham"): "Tottenham Hotspur",
    ("E0", "Wolves"): "Wolverhampton Wanderers",
    # --- Bundesliga ---
    ("D1", "Dortmund"): "Borussia Dortmund",
    ("D1", "Ein Frankfurt"): "Eintracht Frankfurt",
    ("D1", "FC Koln"): "1.FC Köln",
    ("D1", "Hamburg"): "Hamburger SV",
    ("D1", "Heidenheim"): "1.FC Heidenheim 1846",
    ("D1", "Leverkusen"): "Bayer 04 Leverkusen",
    ("D1", "M'gladbach"): "Borussia Mönchengladbach",
    ("D1", "Mainz"): "1.FSV Mainz 05",
    # --- LaLiga ---
    ("SP1", "Ath Bilbao"): "Athletic Bilbao",
    ("SP1", "Ath Madrid"): "Atlético de Madrid",
    ("SP1", "Betis"): "Real Betis Balompié",
    ("SP1", "Real Betis"): "Real Betis Balompié",
    ("SP1", "Celta"): "Celta de Vigo",
    ("SP1", "Oviedo"): "Real Oviedo",
    ("SP1", "Real Racing Club de Santander"): "Racing Santander",
    ("SP1", "Sociedad"): "Real Sociedad",
    ("SP1", "Valladolid"): "Real Valladolid CF",
    ("SP1", "Vallecano"): "Rayo Vallecano",
    # --- Serie A ---
    ("I1", "Atalanta"): "Atalanta BC",
    ("I1", "Fiorentina"): "ACF Fiorentina",
    ("I1", "Genoa"): "Genoa CFC",
    ("I1", "Inter"): "Inter Milan",
    ("I1", "Pisa"): "Pisa Sporting Club",
    ("I1", "Verona"): "Hellas Verona",
    # --- Ligue 1 ---
    ("F1", "Angers"): "Angers SCO",
    ("F1", "Brest"): "Stade Brestois 29",
    ("F1", "Clermont"): "Clermont Foot 63",
    ("F1", "Lille"): "LOSC Lille",
    ("F1", "Lyon"): "Olympique Lyon",
    ("F1", "Nice"): "OGC Nice",
    ("F1", "Reims"): "Stade Reims",
    ("F1", "Rennes"): "Stade Rennais",
    ("F1", "St Etienne"): "AS Saint-Étienne",
    ("F1", "Strasbourg"): "RC Strasbourg Alsace",
    ("F1", "Troyes"): "ESTAC Troyes",
    # --- Super Lig ---
    ("T1", "Ankaragücü"): "MKE Ankaragücü",
    ("T1", "Gençlerbirliği S.K."): "Genclerbirligi Ankara",
    ("T1", "Rizespor"): "Caykur Rizespor",
    # --- Eredivisie ---
    ("N1", "Excelsior"): "Excelsior Rotterdam",
    ("N1", "Heracles"): "Heracles Almelo",
    ("N1", "Twente"): "FC Twente Enschede",
    ("N1", "Waalwijk"): "RKC Waalwijk",
    # --- Liga Portugal ---
    ("P1", "AVS"): "Avs Futebol",
    ("P1", "Chaves"): "GD Chaves",
    ("P1", "Estoril"): "Estoril Praia",
    ("P1", "Estrela"): "CF Estrela Amadora",
    ("P1", "Guimaraes"): "Vitória Guimarães SC",
    # --- Jupiler Pro League ---
    ("B1", "AS Eupen"): "KAS Eupen",
    ("B1", "Antwerp"): "Royal Antwerp",
    ("B1", "Cercle Brugge KSV"): "Cercle Brugge",
    ("B1", "Dender"): "FCV Dender EH",
    ("B1", "Genk"): "KRC Genk",
    ("B1", "Leuven"): "OH Leuven",
    ("B1", "Lommel United"): "Lommel SK",
    ("B1", "RWDM"): "RWD Molenbeek",
    ("B1", "Sint Truiden"): "Sint-Truidense VV",
    ("B1", "St. Truiden"): "Sint-Truidense VV",
    ("B1", "Union St. Gilloise"): "Union Saint-Gilloise",
    # --- Super League 1 ---
    ("G1", "Atromitos"): "Atromitos Athens",
    ("G1", "Kallithea"): "Athens Kallithea",
    ("G1", "Kifisia"): "AE Kifisia",
    ("G1", "Lamia"): "PAS Lamia 1964",
    ("G1", "Larisa"): "AE Larisa",
    ("G1", "OFI"): "OFI Crete",
    ("G1", "PAOK"): "PAOK Thessaloniki",
}
# Depoda armasi OLMAYAN panel takimlari (alt lig kadrolari; panelde harf
# avatarina duserler): N1 De Graafschap / Den Bosch / Dordrecht / Roda,
# B1 Patro Eisden. Depo "ulke basina tek lig" tuttugu icin bunlar yok.


def normalize(ad: str) -> str:
    """Eslestirme icin sadelestirilmis ad."""
    s = ad.replace("ı", "i").replace("İ", "i").replace("ø", "o").replace("Ø", "o")
    s = s.replace("ß", "ss").replace("æ", "ae").replace("œ", "oe").replace("ð", "d")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^0-9a-zA-Z]+", " ", s).lower().strip()
    parcalar = [p for p in s.split()
                if p not in EKLENTI and not RAKAM.match(p)]
    return " ".join(parcalar) or s


def panel_takimlari() -> dict[str, list[str]]:
    """Panelde gorunebilecek takim adlari (lig bazinda)."""
    con = sqlite3.connect(DB)
    sonuc = {}
    for lg in LIG_KLASOR:
        q = """SELECT DISTINCT takim FROM (
                 SELECT home_team AS takim, match_date FROM matches WHERE league = ?
                 UNION SELECT away_team, match_date FROM matches WHERE league = ?)
               WHERE match_date >= ? ORDER BY takim"""
        sonuc[lg] = [r[0] for r in con.execute(q, (lg, lg, EN_ESKI_TARIH))]
    con.close()
    return sonuc


def depo_havuzu() -> dict[str, dict[str, str]]:
    """{lig kodu: {depo takim adi: repo yolu}} — guncel sezon oncelikli,
    eksikler gecmis sezonlardan (yeniden eskiye) tamamlanir."""
    tree = requests.get(TREE, headers=BASLIK, timeout=60).json()
    if tree.get("truncated"):
        raise SystemExit("depo agaci kesildi — sayfali cekim gerekir")
    yollar = [n["path"] for n in tree["tree"] if n["type"] == "blob"
              and n["path"].endswith(".png")]

    sezonlar = sorted({p.split("/")[1] for p in yollar
                       if p.startswith("history/")}, reverse=True)
    onek = ["logos"] + [f"history/{s}" for s in sezonlar]

    havuz: dict[str, dict[str, str]] = {lg: {} for lg in LIG_KLASOR}
    for lg, klasor in LIG_KLASOR.items():
        for o in onek:
            for p in yollar:
                if p.startswith(f"{o}/{klasor}/"):
                    ad = p.rsplit("/", 1)[1][:-4]
                    havuz[lg].setdefault(ad, p)  # ilk goren kazanir
    return havuz


def esle(panel_ad: str, lg: str, havuz: dict[str, str],
         norm_havuz: dict[str, str]) -> tuple[str | None, str]:
    """(depo adi, yontem) doner; eslesmezse (None, sebep)."""
    if (lg, panel_ad) in ALIAS:
        hedef = ALIAS[(lg, panel_ad)]
        return (hedef, "alias") if hedef in havuz else (None, "alias-bozuk")

    n = normalize(panel_ad)
    if n in norm_havuz:
        return norm_havuz[n], "birebir"

    skorlar = sorted(
        ((difflib.SequenceMatcher(None, n, k).ratio(), k)
         for k in norm_havuz), reverse=True)
    if not skorlar:
        return None, "havuz-bos"
    en_iyi, ad = skorlar[0]
    ikinci = skorlar[1][0] if len(skorlar) > 1 else 0.0
    if en_iyi >= ORAN_ESIK and (en_iyi - ikinci) >= ORAN_MARJ:
        return norm_havuz[ad], f"bulanik {en_iyi:.2f}"
    return None, f"en iyi {en_iyi:.2f} ({ad})"


def dosya_adi(lg: str, depo_ad: str) -> str:
    s = unicodedata.normalize("NFKD", depo_ad.replace("ı", "i").replace("İ", "i"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^0-9a-zA-Z]+", "-", s).strip("-").lower()
    return f"{lg.lower()}-{s}"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    panel = panel_takimlari()
    havuzlar = depo_havuzu()

    eslesme: dict[str, dict[str, str]] = {}
    eksik: list[tuple[str, str, str]] = []
    indirilen: dict[str, str] = {}   # repo yolu -> dosya adi
    zayif_uyari: list[str] = []
    toplam_bayt = 0

    for lg, adlar in panel.items():
        havuz = havuzlar[lg]
        norm_havuz: dict[str, str] = {}
        for depo_ad in havuz:
            norm_havuz.setdefault(normalize(depo_ad), depo_ad)

        eslesme[lg] = {}
        for ad in adlar:
            depo_ad, yontem = esle(ad, lg, havuz, norm_havuz)
            if depo_ad is None:
                eksik.append((lg, ad, yontem))
                continue

            yol = havuz[depo_ad]
            if yol not in indirilen:
                url = RAW + urllib.parse.quote(yol)
                r = requests.get(url, timeout=60)
                r.raise_for_status()
                s = koyu_tema_varyanti(Image.open(io.BytesIO(r.content)), LOGO_PX)
                dosya = dosya_adi(lg, depo_ad)
                out = OUT_DIR / f"{dosya}.png"
                s["img"].save(out, "PNG", optimize=True)
                indirilen[yol] = dosya
                toplam_bayt += out.stat().st_size
                if s["zayif"] > 0.05:
                    zayif_uyari.append(f"{lg} {depo_ad}: %{100 * s['zayif']:.0f}")
            eslesme[lg][ad] = indirilen[yol]

    (OUT_DIR / "eslesme.json").write_text(
        json.dumps(eslesme, ensure_ascii=False, indent=1, sort_keys=True),
        encoding="utf-8")

    print(f"{'lig':<5}{'panel':>7}{'eslesen':>9}{'kapsam':>9}")
    print("-" * 30)
    for lg, adlar in panel.items():
        n, t = len(eslesme[lg]), len(adlar)
        print(f"{lg:<5}{t:>7}{n:>9}{100 * n / max(1, t):>8.0f}%")
    tp = sum(len(v) for v in panel.values())
    te = sum(len(v) for v in eslesme.values())
    print("-" * 30)
    print(f"{'TOPLAM':<5}{tp:>7}{te:>9}{100 * te / max(1, tp):>8.0f}%")
    print(f"\n{len(indirilen)} dosya, {toplam_bayt / 1024:.0f} KB -> {OUT_DIR}")

    if zayif_uyari:
        print(f"\nkontrast kapisini gecemeyen ({len(zayif_uyari)}):")
        for u in zayif_uyari:
            print("  ", u)
    if eksik:
        print(f"\nESLESMEYEN ({len(eksik)}) — ALIAS'a eklenebilir:")
        for lg, ad, sebep in eksik:
            print(f"  ('{lg}', {ad!r}): '',   # {sebep}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
