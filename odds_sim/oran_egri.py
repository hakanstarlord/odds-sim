"""Oran-koşullu İY/MS ampirik eğrisi (2026-08-30).

Hakan'ın "benzer oranlı geçmiş maçlar" fikrinin damıtılmış, sınanmış hâli:
1X2 piyasa olasılık profili (pH desili × pD tercili = 24 hücre) başına
İY/MS 9-sınıf tarihsel frekans tablosu. İki kullanım:

  1) `karistir` — canlı ht_ft tahminine 50/50 karışım (predict.py).
     DIŞ DOĞRULAMA SINAVIYLA GİRDİ (arastirma/oran_egri_dis_sinav.py,
     ön-kayıtlı; D1/N1/P1/G1 n=891): ΔLL(C1→mix) +0,0219, tek yönlü %95
     alt sınır +0,0151 ≥ δ=0,0005, plasebo (global-frekans karışımı)
     NEGATİF −0,0135 → kazanç oran BİLGİSİNDEN, shrinkage'dan değil.
     Ön-koşul ölçümü (oran_egri_onkosul.py) F2 evreninde aynı yönde.
     Mekanizma: C1 İY/MS'yi SALT gol modelinden türetir (piyasa bilgisi
     yok); piyasanın 1X2 keskinliği her sınavda modelden iyi ölçüldü —
     eğri o bilgiyi İY/MS'ye köprüler. C1'in 2/1'i her tercilde ~1,8×
     azımsadığı büyük N ile ölçüldü (radar karnesinin canlı bulgusu).
  2) `frekanslar` — İY/MS Radarı'nın "benzer oran profili geçmişi"
     kolonu (panel bilgisi; değer iddiası taşımaz, tarihsel frekanstır).

TABLO DONUKTUR: havuz Matches_ext < 2023-08-01 (158.369 maç; tüm
ligler havuzlanmış, lig-bağımsız) — dış sınavın doğruladığı artefaktın
ta kendisi. Üretimi arastirma/oran_egri_tablo_uret.py; tam-havuz
tazelemesi AYRI karardır ve yeni sınav ister (sınanan neyse üretime o
girer). h23 hücresi (pH ve pD ikisi de en üst dilim) yapısal olarak
~boştur (n=1, Laplace ~uniform) — o bölgeye gerçek maç düşmez (güçlü
favori + yüksek beraberlik olasılığı bir arada olamaz).

pH/pD girdisi PİYASA olasılığıdır (proportional devig; tablo Avg-fiyat
devig'iyle kuruldu, canlı karşılığı bürolar-ortası ortalama fiyat).
Kupon akışına girişi YOKTUR: ht_ft `_tradeable` False, fiyat akışı yok —
bu modül İY/MS'nin üç duvarını (2 büro / %30 marj / MBS) OYNATMAZ.
"""
from __future__ import annotations

SINIFLAR = ("1/1", "1/X", "1/2", "X/1", "X/X", "X/2", "2/1", "2/X", "2/2")

# Karışım ağırlığı SABİT — LIVE_XG_ALPHA emsali: dış sınav 0.5 ile
# koşuldu, ızgara araması yapılmadı; değiştirmek yeni sınav ister.
KARISIM_W = 0.5

# arastirma/oran_egri_tablo_uret.py çıktısı (2026-08-30; havuz 158.369
# maç < 2023-08-01, Laplace alfa=1). Kenarlar havuz quantile'ları.
PH_KENAR = (0.287671, 0.355758, 0.395062, 0.432252, 0.471398, 0.523162,
            0.597077)
PD_KENAR = (0.263736, 0.284493)
TABLO = (
    (0.08984, 0.04231, 0.03458, 0.06694, 0.12384, 0.19890, 0.01546, 0.04753, 0.38060),  # h0 n=10343
    (0.12959, 0.05148, 0.03266, 0.09373, 0.16332, 0.16954, 0.01598, 0.05219, 0.29150),  # h1 n=5624
    (0.13409, 0.05111, 0.03082, 0.09220, 0.18651, 0.17334, 0.01475, 0.05427, 0.26291),  # h2 n=3787
    (0.18635, 0.04551, 0.03506, 0.10640, 0.13469, 0.13223, 0.02829, 0.05351, 0.27798),  # h3 n=1617
    (0.17580, 0.05409, 0.03015, 0.12241, 0.16580, 0.14340, 0.02381, 0.05254, 0.23200),  # h4 n=7090
    (0.17158, 0.05869, 0.02472, 0.13068, 0.19450, 0.13743, 0.01968, 0.05339, 0.20933),  # h5 n=11117
    (0.23679, 0.05488, 0.02236, 0.13415, 0.12297, 0.13313, 0.03252, 0.04370, 0.21951),  # h6 n=975
    (0.21764, 0.05192, 0.02311, 0.13237, 0.16835, 0.12915, 0.02516, 0.06260, 0.18970),  # h7 n=6828
    (0.21205, 0.05801, 0.02084, 0.14537, 0.19988, 0.11620, 0.02059, 0.05576, 0.17129),  # h8 n=11988
    (0.25412, 0.05117, 0.03036, 0.14310, 0.14571, 0.11622, 0.02515, 0.05811, 0.17606),  # h9 n=1144
    (0.24412, 0.05942, 0.02016, 0.14021, 0.16844, 0.11292, 0.02850, 0.05498, 0.17126),  # h10 n=7430
    (0.23556, 0.05982, 0.01680, 0.15591, 0.20000, 0.10702, 0.02276, 0.05778, 0.14436),  # h11 n=11241
    (0.26756, 0.05619, 0.02363, 0.16922, 0.15326, 0.09004, 0.02554, 0.05172, 0.16284),  # h12 n=1557
    (0.26372, 0.05561, 0.02021, 0.16373, 0.16961, 0.10448, 0.02577, 0.05326, 0.14362),  # h13 n=9342
    (0.26394, 0.05655, 0.01656, 0.16571, 0.20547, 0.09778, 0.02321, 0.05103, 0.11975),  # h14 n=8868
    (0.30068, 0.06066, 0.01770, 0.16545, 0.15695, 0.08685, 0.02785, 0.04933, 0.13453),  # h15 n=4228
    (0.29621, 0.05386, 0.01926, 0.18065, 0.16653, 0.08733, 0.03048, 0.04937, 0.11632),  # h16 n=10686
    (0.29994, 0.05009, 0.01181, 0.17797, 0.20546, 0.07860, 0.02667, 0.05335, 0.09611),  # h17 n=4902
    (0.35679, 0.05008, 0.01512, 0.19166, 0.14682, 0.06558, 0.03078, 0.04689, 0.09628),  # h18 n=13150
    (0.33649, 0.05134, 0.01163, 0.19696, 0.16601, 0.07066, 0.03131, 0.04687, 0.08873),  # h19 n=5581
    (0.30540, 0.05954, 0.01323, 0.21499, 0.17641, 0.07607, 0.02646, 0.03969, 0.08820),  # h20 n=898
    (0.47931, 0.03834, 0.00718, 0.21343, 0.10444, 0.04071, 0.03232, 0.03348, 0.05078),  # h21 n=19763
    (0.36239, 0.05046, 0.01376, 0.22936, 0.13303, 0.05046, 0.04128, 0.05046, 0.06881),  # h22 n=209
    (0.20000, 0.10000, 0.10000, 0.10000, 0.10000, 0.10000, 0.10000, 0.10000, 0.10000),  # h23 n=1
)


def hucre(ph: float, pd: float) -> int:
    """pH desili × pD tercili -> 0..23 hücre indeksi (kenarlar gömülü)."""
    hi = sum(1 for k in PH_KENAR if ph > k)
    di = sum(1 for k in PD_KENAR if pd > k)
    return hi * 3 + di


def frekanslar(ph: float, pd: float) -> dict[str, float]:
    """Oran profilinin İY/MS 9-sınıf tarihsel frekansları."""
    satir = TABLO[hucre(ph, pd)]
    return dict(zip(SINIFLAR, satir))


def karistir(model_iyms: dict[str, float], ph: float | None,
             pd: float | None) -> tuple[dict[str, float], float,
                                        dict[str, float] | None]:
    """ht_ft tahminine eğri karışımı: (karisik, w_eff, egri | None).

    ph/pd yoksa saf model döner ve w_eff=0 — xG harmanının graceful
    degradation kalıbı (etiket sabit kalır, satır-düzeyi soy w_eff'te).
    """
    if ph is None or pd is None:
        return dict(model_iyms), 0.0, None
    egri = frekanslar(ph, pd)
    karisik = {s: (1 - KARISIM_W) * model_iyms[s] + KARISIM_W * egri[s]
               for s in model_iyms}
    return karisik, KARISIM_W, egri


def devig_prop(h: float, x: float, a: float) -> tuple[float, float, float]:
    """Proportional devig: ham 1X2 fiyatı -> (pH, pD, pA).

    TEK kaynak (2026-08-30): aynı üç satır piyasa_1x2'de, panel_api'nin
    /api/benzer ucunda ve maç-detay benzer bloğunda ayrı ayrı yazılıydı —
    formül sessizce ayrışamaz.
    """
    inv = (1.0 / h, 1.0 / x, 1.0 / a)
    top = sum(inv)
    return inv[0] / top, inv[1] / top, inv[2] / top


def piyasa_1x2_fiyat(conn, match_ids: list[int],
                     ) -> dict[int, tuple[float, float, float]]:
    """Maç başına HAM (H, D, A) fiyatı: SON çekimin (closing hariç)
    bürolar-ortası ortalaması. TEK toplu sorgu — maç-başına sorgu yasağı
    (Sonuçlar sayfası performans dersi).

    Üç sonucu da bulunmayan maç sözlükte YER ALMAZ (fail-closed; çağıran
    saf modele düşer). `piyasa_1x2` bunun devig'idir; ham hâli maç-detay
    "Oran arama'da aç" köprüsü kullanır (SQL tek yerde kalsın diye ayrı
    fonksiyon, kopya sorgu değil).
    """
    if not match_ids:
        return {}
    yer = ",".join("?" * len(match_ids))
    satirlar = conn.execute(
        f"""SELECT o.match_id, o.outcome, AVG(o.price)
            FROM odds o
            JOIN (SELECT match_id, MAX(fetched_at) son
                  FROM odds
                  WHERE market='1x2' AND fetched_at != 'closing'
                        AND match_id IN ({yer})
                  GROUP BY match_id) s
              ON s.match_id = o.match_id AND s.son = o.fetched_at
            WHERE o.market = '1x2' AND o.fetched_at != 'closing'
            GROUP BY o.match_id, o.outcome""", match_ids).fetchall()
    fiyat: dict[int, dict[str, float]] = {}
    for mid, outcome, price in satirlar:
        if price and price > 1.0:
            fiyat.setdefault(int(mid), {})[str(outcome)] = float(price)
    return {mid: (f["H"], f["D"], f["A"]) for mid, f in fiyat.items()
            if {"H", "D", "A"} <= set(f)}


def piyasa_1x2(conn, match_ids: list[int]) -> dict[int, tuple[float, float]]:
    """Maç başına (pH, pD): piyasa_1x2_fiyat'ın proportional devig'i.
    Konsensüs kurulumu değil GÖSTERGE girdisidir:
    value._market_consensus'un shin+MIN_BOOKMAKERS zinciri bilerek
    kullanılmıyor — eğri proportional Avg-devig ile kuruldu, girdisi de
    aynı büyüklükten olmalı.
    """
    out: dict[int, tuple[float, float]] = {}
    for mid, (fh, fd, fa) in piyasa_1x2_fiyat(conn, match_ids).items():
        ph, pdd, _ = devig_prop(fh, fd, fa)
        out[mid] = (ph, pdd)
    return out
