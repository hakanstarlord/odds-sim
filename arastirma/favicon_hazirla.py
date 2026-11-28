"""Favicon üretimi — assets/logo.png (1024×1024) → webui/public ikonları.

2026-09-05 (Hakan: "adres çubuğuna logomuzu ekleyelim" → "diğer logolarla
karşılaştırınca bizimki biraz küçük kalmış"). Kaynak logo tam kare ve OPAK
(şeffaf kenar yok) ama kompozisyon topun etrafında bol koyu zemin taşır: top
ancak kanvasın ~%60'ını kaplar, 16 px'te küçücük kalır. Bu yüzden ikon,
topun (cyan halkasıyla) etrafına sıkı bir KARE KIRPMA ile üretilir; grafik
çizgisinin kuyruğu bilerek kesilir — ikon top'tur, afiş değil.

Ölçüm (PIL): beyaz paneller x 233–805 / y 221–759; renkli (halka dahil)
bbox 198–812 / 187–819 → merkez ≈ (505, 503), kenar 660 → top ikonun ~%92'si.

Kullanım: python arastirma/favicon_hazirla.py   (webui/public'e yazar;
sonra build_webui.py dist'e kopyalar; index.html link'leri sabittir ve
tests/test_deploy_artifact.py link↔dosya eşleşmesini kilitler)
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
KAYNAK = ROOT / "assets" / "logo.png"
PUB = ROOT / "webui" / "public"

MERKEZ = (505, 503)   # topun merkezi (ölçüldü)
KENAR = 660           # kare kırpma kenarı (top ≈ %92)


def main() -> int:
    im = Image.open(KAYNAK).convert("RGBA")
    if im.size != (1024, 1024):
        raise SystemExit(f"beklenmeyen kaynak boyutu: {im.size}")
    cx, cy = MERKEZ
    kirp = im.crop((cx - KENAR // 2, cy - KENAR // 2, cx + KENAR // 2, cy + KENAR // 2))

    def boyut(b: int) -> Image.Image:
        return kirp.resize((b, b), Image.LANCZOS)

    boyut(32).save(PUB / "favicon-32.png", optimize=True)
    boyut(192).save(PUB / "favicon-192.png", optimize=True)
    boyut(180).save(PUB / "apple-touch-icon.png", optimize=True)
    kirp.save(PUB / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])
    for ad in ("favicon-32.png", "favicon-192.png", "apple-touch-icon.png", "favicon.ico"):
        print(f"{ad}: {(PUB / ad).stat().st_size} B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
