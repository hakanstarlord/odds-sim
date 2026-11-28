"""Logo goruntu hatti: acik zemin icin tasarlanmis logolari KOYU tema
varyantina cevirir. Lig (lig_logo_hazirla) ve takim (takim_logo_hazirla)
betiklerinin ortak temeli.

Panel zemini #0B0E11. Beyaz karo uzerinde gostermek denendi ve gorsel olarak
reddedildi (2026-07-26, Hakan) — logolar dogrudan koyu yuzeye oturuyor, o
yuzden asset'in kendisi koyu temaya hazirlanir:

  1. strip_white_box  — logoya gomulu beyaz zemin kutusunu seffaf yap
  2. symbol_only      — cok genis kilit tasarimda yalniz sembolu al
  3. trim_and_square  — seffaf kenari kirp, kare tuvale ortala, olcekle
  4. lift_dark_ink    — koyu zeminde okunmayan pikselleri ac (tonu koruyarak)

SIRA ONEMLI: lift_dark_ink OLCEKLEMEDEN SONRA calisir, yoksa yeniden
orneklemenin urettigi ara tonlar esigin altinda kalir. Olcekleme de
premultiplied alfada yapilir (bkz. trim_and_square).
"""
from __future__ import annotations

import colorsys

import numpy as np
from PIL import Image
from scipy import ndimage

BG = (0x0B, 0x0E, 0x11)  # panel zemini (DESIGN.md §2)
MIN_CONTRAST = 3.0       # WCAG grafik ogesi esigi
WHITE_MIN = 232          # "beyaz kutu" sayilan alt esik (kanal min'i)
GRAY_SAT = 0.16          # bunun altindaki doygunluk renksiz sayilir
LIFT_L = 0.68            # renkli murekkebin cekilecegi aciklik
LIFT_L_GRAY = 0.93       # renksiz murekkep neredeyse beyaza
WIDE_RATIO = 2.0         # bundan genis logo "kilit tasarim" sayilir
ALPHA_MIN = 40           # bunun altindaki alfa "yok" sayilir


def rel_lum(rgb: np.ndarray) -> np.ndarray:
    """sRGB -> dogrusal luminans (WCAG 2.x)."""
    c = np.asarray(rgb, dtype=np.float64) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722


def strip_white_box(img: Image.Image) -> tuple[Image.Image, float]:
    """Logoya gomulu beyaz kutuyu seffaf yapar; silinen piksel oranini doner.

    Yalnizca GORUNTU KENARINA BAGLI beyaz bolgeler silinir; ic beyazlar
    (Bundesliga'nin kirmizi karesi icindeki kosan figur, kulup armalarinin
    beyaz detaylari) korunur — aksi halde logolar delik desik olurdu."""
    a = np.array(img)
    opak_once = (a[..., 3] > ALPHA_MIN).sum()
    beyaz = (a[..., :3].min(axis=2) >= WHITE_MIN) & (a[..., 3] > ALPHA_MIN)
    seffaf = a[..., 3] <= ALPHA_MIN
    etiket, n = ndimage.label(beyaz | seffaf)
    if n == 0:
        return img, 0.0
    kenar = np.unique(np.concatenate(
        [etiket[0, :], etiket[-1, :], etiket[:, 0], etiket[:, -1]]))
    kenar = kenar[kenar > 0]
    if not kenar.size:
        return img, 0.0
    silinen = np.isin(etiket, kenar) & beyaz
    a[silinen, 3] = 0
    return Image.fromarray(a), silinen.sum() / max(1, opak_once)


def symbol_only(img: Image.Image) -> tuple[Image.Image, bool]:
    """Cok genis KILIT TASARIMLARDA yalniz sembol kismini alir.

    Jupiler Pro League 139x47 (en/boy 2.96): kalkan + "Jupiler Pro League"
    yazisi. Bu kilidi kareye sigdirmak kutunun ancak %30 yuksekligini
    kullaniyor, 24px'te soluk bir leke kaliyordu. Sembol (soldaki kalkan)
    kare ve tek basina taninir.

    Sembol/yazi siniri, murekkebin kesildigi ilk BELIRGIN dikey bosluktan
    bulunur. Bosluk yoksa (butunlesik genis logo) dokunulmaz."""
    box = img.split()[3].getbbox()
    if not box:
        return img, False
    kirpik = img.crop(box)
    if kirpik.width / kirpik.height <= WIDE_RATIO:
        return img, False

    sutun = (np.array(kirpik)[..., 3] > ALPHA_MIN).sum(axis=0)
    esik = max(3, round(kirpik.width * 0.04))  # bu kadar bos sutun = ayrac
    bos, basladi = 0, False
    for x, adet in enumerate(sutun):
        if adet > 0:
            if basladi and bos >= esik:
                return kirpik.crop((0, 0, x - bos, kirpik.height)), True
            basladi, bos = True, 0
        elif basladi:
            bos += 1
    return img, False


def trim_and_square(img: Image.Image, px: int, pad_ratio: float = 0.05) -> Image.Image:
    """Seffaf kenari kirp, kare tuvale ortala, px'e olcekle.

    Kucultme PREMULTIPLIED alfada ("RGBa") yapilir: duz RGBA'da LANCZOS,
    kenar piksellerini saydam komsularin (0,0,0) rengiyle harmanlayip koyu
    hale getiriyor — ince logolarda piksellerin yarisi boyle kararmisti."""
    box = img.split()[3].getbbox()
    if box:
        img = img.crop(box)

    inner = round(px * (1 - 2 * pad_ratio))
    scale = min(inner / img.width, inner / img.height)
    boyut = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    img = img.convert("RGBa").resize(boyut, Image.LANCZOS).convert("RGBA")

    canvas = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    canvas.paste(img, ((px - img.width) // 2, (px - img.height) // 2), img)
    return canvas


def lift_dark_ink(img: Image.Image) -> tuple[Image.Image, float]:
    """Koyu zeminde okunmayan pikselleri acar; duzeltilen piksel payini doner.

    Renkli murekkep TONUNU KORUR (Premier League moru mor kalir, sadece
    acilir); renksiz murekkep (Ligue 1'in siyahi) beyaza cekilir."""
    a = np.array(img).astype(np.float64)
    alpha, rgb = a[..., 3], a[..., :3]
    kontrast = (rel_lum(rgb) + 0.05) / (rel_lum(np.array(BG)) + 0.05)
    hedef = (alpha > ALPHA_MIN) & (kontrast < MIN_CONTRAST)
    if not hedef.any():
        return img, 0.0

    for y, x in np.argwhere(hedef):
        h, lum, s = colorsys.rgb_to_hls(*(rgb[y, x] / 255))
        if s < GRAY_SAT:
            yeni = colorsys.hls_to_rgb(h, LIFT_L_GRAY, 0.0)
        else:
            # ton korunur, doygunluk hafif artirilir ki acilinca solmasin
            yeni = colorsys.hls_to_rgb(h, max(lum, LIFT_L), min(1.0, s * 1.05))
        rgb[y, x] = [round(v * 255) for v in yeni]

    a[..., :3] = rgb
    return (Image.fromarray(a.astype(np.uint8)),
            hedef.sum() / max(1, (alpha > ALPHA_MIN).sum()))


def koyu_tema_varyanti(img: Image.Image, px: int) -> dict:
    """Tam hat: beyaz kutu -> sembol -> kare/olcek -> acma.

    Doner: {'img', 'beyaz_kutu', 'sembol', 'acilan', 'zayif'} — 'zayif',
    islem sonrasi hala 3:1 esigini gecemeyen piksel oranidir (kalite kapisi)."""
    img = img.convert("RGBA")
    img, beyaz = strip_white_box(img)
    img, sembol = symbol_only(img)
    img, acilan = lift_dark_ink(trim_and_square(img, px))

    a = np.array(img)
    opak = a[..., 3] > ALPHA_MIN
    kontrast = (rel_lum(a[..., :3]) + 0.05) / (rel_lum(np.array(BG)) + 0.05)
    zayif = (opak & (kontrast < MIN_CONTRAST)).sum() / max(1, opak.sum())
    return {"img": img, "beyaz_kutu": beyaz, "sembol": sembol,
            "acilan": acilan, "zayif": zayif}
