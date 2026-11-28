"""Panel v2'nin iki markali gorseli: stadyum hero'su ve marka logosu.

  assets/banner.png -> webui/public/hero.webp   (Ozet hero'su, §8.1/§12)
  assets/logo.png   -> webui/public/logo.png    (kenar cubugu markasi, §5.1)

Ikisi de v1'de HTML'e base64 gomuluyordu; v2 statik dosya sunar.

NEDEN AYRI DOSYA: v1 (Streamlit) banner'i her cizimde base64 ile HTML'e
gomuyordu; 2,9 MB'lik PNG her yeniden calistirmada yeniden yaziliyordu.
v2 statik dosya sunar — tarayici BIR KEZ indirir ve onbellege alir (ayni
karar §12'de lig/takim armalari icin de verilmisti).

NEDEN WEBP: hero fotografiktir. Ayni gorsel kalitede PNG ~8 kat buyuk
cikiyor (olculdu, asagida basiliyor). '.webp' bu is icin
scripts/build_deploy_artifact.py'nin WEBUI_DIST izin listesine eklendi.

NEDEN 1920px: hero DESIGN.md §8.1 geregi tam genislikte bir bant ve
`background-size: cover` ile cizilir. Panel icerik genisligi ~1600px'i
gecmez; 1920 bir ust basamak paylar, 2x retina icin gereken 3200'e
cikmak dosyayi ~3 katina cikarip dekoratif bir katman icin butce
harcardi (§2: "Dekoratif ogeler ... rekabet etmez").

Yeniden uretim:  python arastirma/hero_hazirla.py
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

KOK = Path(__file__).resolve().parents[1]
CIKTI = KOK / "webui" / "public"
KAYNAK = KOK / "assets" / "banner.png"
HEDEF = CIKTI / "hero.webp"
GENISLIK = 1920
KALITE = 78

LOGO_KAYNAK = KOK / "assets" / "logo.png"
LOGO_HEDEF = CIKTI / "logo.png"
# Kenar cubugunda 48px cizilir; 2x retina icin 96px saklanir (§12 "Orijinal
# Odds Simulator logosu korunur" — yeniden cizilmez, yalnizca olceklenir).
LOGO_PX = 96


def _hero() -> None:
    im = Image.open(KAYNAK).convert("RGB")
    en, boy = im.size
    yeni = (GENISLIK, round(boy * GENISLIK / en))
    # LANCZOS: kucultmede en az takma-ad ureten filtre. Alfa yok (RGB),
    # yani armalardaki premultiplied-alfa tuzagi burada gecerli degil.
    kucuk = im.resize(yeni, Image.LANCZOS)
    kucuk.save(HEDEF, "WEBP", quality=KALITE, method=6)

    png_tampon = io.BytesIO()
    kucuk.save(png_tampon, "PNG", optimize=True)
    print(f"{KAYNAK.name} {im.size} -> {HEDEF.name} {yeni}")
    print(f"  webp: {HEDEF.stat().st_size / 1024:,.0f} KB "
          f"(ayni olcude png: {png_tampon.tell() / 1024:,.0f} KB, "
          f"kaynak: {KAYNAK.stat().st_size / 1024:,.0f} KB)")


def _logo() -> None:
    im = Image.open(LOGO_KAYNAK)
    # Alfa varsa premultiplied alfada kucult (RGBa): duz RGBA'da LANCZOS
    # kenar piksellerini saydam komsunun (0,0,0) rengiyle harmanlayip
    # karartir — ayni tuzak arastirma/takim_logo_hazirla.py'de belgelenmis.
    mod = "RGBa" if "A" in im.getbands() else "RGB"
    kucuk = im.convert(mod).resize((LOGO_PX, LOGO_PX), Image.LANCZOS)
    kucuk = kucuk.convert("RGBA" if mod == "RGBa" else "RGB")
    kucuk.save(LOGO_HEDEF, "PNG", optimize=True)
    print(f"{LOGO_KAYNAK.name} {im.size} -> {LOGO_HEDEF.name} "
          f"({LOGO_PX}x{LOGO_PX})")
    print(f"  png: {LOGO_HEDEF.stat().st_size / 1024:,.0f} KB "
          f"(kaynak: {LOGO_KAYNAK.stat().st_size / 1024:,.0f} KB)")


def main() -> int:
    for yol in (KAYNAK, LOGO_KAYNAK):
        if not yol.exists():
            print(f"HATA: kaynak yok: {yol}")
            return 1
    CIKTI.mkdir(parents=True, exist_ok=True)
    _hero()
    _logo()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
