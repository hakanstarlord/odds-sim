"""Lig logolarini indirir ve KOYU tema icin hazirlar.

Kaynak: Transfermarkt turnuva logolari (tmssl.akamaized.net) — Hakan'in
isaret ettigi luukhopman/football-logos deposunun kulup logolari icin
kullandigi kaynagin turnuva karsiligi.

Goruntu hatti ortak modulde: arastirma/logo_isleme.py
Cikti: static/ligler/<lig kodu>.png  (Streamlit statik sunumu)

Yeniden calistirma: python arastirma/lig_logo_hazirla.py
"""
from __future__ import annotations

import io
import pathlib
import sys

import requests
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from logo_isleme import koyu_tema_varyanti  # noqa: E402

# lig kodu -> Transfermarkt turnuva kodu
COMPETITIONS = {
    "E0": "gb1",   # Premier League
    "D1": "l1",    # Bundesliga
    "SP1": "es1",  # LaLiga
    "I1": "it1",   # Serie A
    "F1": "fr1",   # Ligue 1
    "T1": "tr1",   # Trendyol Super Lig
    "N1": "nl1",   # Eredivisie
    "P1": "po1",   # Liga Portugal
    "B1": "be1",   # Jupiler Pro League
    "G1": "gr1",   # Super League 1
}

URL = "https://tmssl.akamaized.net/images/logo/header/{}.png"
KOK = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = KOK / "static" / "ligler"
LOGO_PX = 96  # 20-26px gosterimde 4x'e kadar net


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    toplam = 0
    print(f"{'kod':<5}{'kaynak':<8}{'beyaz kutu':>11}{'acilan':>9}"
          f"{'sembol':>8}{'zayif':>8}{'boyut':>9}")
    print("-" * 58)
    for code, comp in COMPETITIONS.items():
        r = requests.get(URL.format(comp), timeout=30)
        r.raise_for_status()

        s = koyu_tema_varyanti(Image.open(io.BytesIO(r.content)), LOGO_PX)
        out = OUT_DIR / f"{code}.png"
        s["img"].save(out, "PNG", optimize=True)
        boyut = out.stat().st_size
        toplam += boyut
        print(f"{code:<5}{comp:<8}{100 * s['beyaz_kutu']:>10.1f}%"
              f"{100 * s['acilan']:>8.1f}%{'evet' if s['sembol'] else '—':>8}"
              f"{100 * s['zayif']:>7.1f}%{boyut:>8} B")
    print(f"\ntoplam {len(COMPETITIONS)} logo, {toplam / 1024:.1f} KB -> {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
