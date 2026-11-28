"""Gölge defter analizi — "kapılar ne kaçırdı?" (yol haritası 6).

Girdi: canlı sunucudan salt-okur alınmış `shadow_picks` dökümü + kupon
ayakları. Gölge defter, taramadan geçen TÜM adayları (EV ≥ %2) kaydeder;
`tradeable` bayrağı kabul kapılarının kararıdır. Bu betik kapının
REDDETTİĞİ adayların fırsat maliyetini ölçer.

Kullanım:
    python arastirma/golge_defter_analiz.py <shadow_dump.csv> [coupon_legs.csv]

Dürüstlük şerhi: fiyat, adayın tarama anındaki EN İYİ fiyatıdır — gerçek
oynanabilir fiyat değil. ROI rakamları bu yüzden ÜST sınırdır ve slip
uygulanmaz. Küçük N'de sonuç yorumlanmaz, raporlanır.
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odds_sim import esikler, monitor, value  # noqa: E402
from odds_sim.settle import _leg_won  # noqa: E402


def _int(v):
    return int(v) if v not in ("", None) else None


def load(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


_SINIF_ETIKET = {
    "ev-tavani": f"EV tavanı (>%{value.MAX_EV * 100:.0f})",
    "1x2-fiyat-tavani": f"1X2 fiyat tavanı (>{value.MAX_PRICE_1X2:.2f})",
    "totals-lig-kapisi": "Totals lig kapısı",
    "totals-fiyat-tavani": f"Totals fiyat tavanı (>{value.MAX_PRICE_TOTALS:.2f})",
    "korner-lig-kapisi": "Korner lig kapısı",
    "izleme-ligi": "İzleme ligi (bahis akışına kapalı)",
}


def gate_class(league: str, market: str, price: float, ev: float) -> str:
    """gate_reason'ı kısa sınıf etiketine indirger (rapor tablosu için).

    SINIFLANDIRICI TEK KAYNAKTIR (2026-09-03): `odds_sim.esikler.golge_sinifi`
    — kanıt eşikleri panosu 1X2 tavan sınıfının yeniden-koşum eşiğini AYNI
    fonksiyonla sayar; burada ikinci bir dal sırası yazılsaydı nöbet ile
    rapor aynı defteri farklı bölerdi (ilk elle ölçümün `price>2.00`
    vekiliyle 223 vermesi tam bu sınıftı). Etiket metinleri değişmedi.
    """
    anahtar = esikler.golge_sinifi(league, market, price, ev)
    if anahtar == "market-kupon-disi":
        return f"Market kupon dışı ({market})"
    return _SINIF_ETIKET[anahtar]


def bootstrap_ci(pnl: list[float], keys: list[str], n_boot: int = 5000,
                 seed: int = 20260812) -> tuple[float, float]:
    """Gün-kümeli tohumlu bootstrap — %90 iki yönlü aralık (ROI puanı).

    Küme = MAÇ GÜNÜ (roi.py/backtest.py ile aynı eksen): aynı günün ayakları
    bağımsız değildir. Tohumlama numpy default_rng ile — kod tabanındaki
    yerleşik kalıp budur (roi.py:731, backtest.py:206).
    """
    if not pnl:
        return (float("nan"), float("nan"))
    groups: dict[str, list[float]] = defaultdict(list)
    for p, k in zip(pnl, keys):
        groups[k].append(p)
    blocks = [np.asarray(v, dtype=float) for v in groups.values()]
    rng = np.random.default_rng([seed])
    out = []
    for _ in range(n_boot):
        idx = rng.integers(0, len(blocks), size=len(blocks))
        sample = np.concatenate([blocks[i] for i in idx])
        if sample.size:
            out.append(float(sample.mean()))
    if not out:
        return (float("nan"), float("nan"))
    out.sort()
    return (out[int(0.05 * len(out))], out[int(0.95 * len(out))])


def main() -> int:
    shadow = load(sys.argv[1] if len(sys.argv) > 1 else "shadow_dump.csv")
    legs = load(sys.argv[2]) if len(sys.argv) > 2 else []

    played = {(r["match_id"], r["market"], r["outcome"]) for r in legs}

    settled, pending, unevaluable = [], [], []
    for r in shadow:
        ftr = r["ftr"] or None
        hg, ag = _int(r["fthg"]), _int(r["ftag"])
        # DIKKAT: odds-api satirlari sonuclaninca 'settled' olur, 'finished'
        # DEGIL (settle.py:5 — gecmis veri setindeki ikizle karismasin diye).
        # Yalniz 'finished' aramak TUM defteri "bekliyor" gosterir.
        if r["status"] not in ("finished", "settled") or ftr is None or hg is None:
            pending.append(r)
            continue
        won = _leg_won(r["market"], r["outcome"], hg, ag, ftr,
                       _int(r["hc"]), _int(r["ac"]), r["htr"] or None)
        if won is None:
            unevaluable.append(r)
            continue
        r["_won"] = won
        r["_price"] = float(r["price"])
        r["_ev"] = float(r["ev"])
        r["_pnl"] = (r["_price"] - 1.0) if won else -1.0
        r["_gun"] = str(r["match_date"])[:10]
        r["_oynandi"] = (r["match_id"], r["market"], r["outcome"]) in played
        settled.append(r)

    # İZLEME LİGLERİ (2026-09-05): kupona YAPISAL kapalı ligler
    # (value.IZLEME_LEAGUES, bugün D1) akış kohortuna KARIŞMAZ — kapı
    # sınıfları, fiyat bandı ve A1/A2 okuması akış liglerinin sorusudur.
    # Ayrı okuma: arastirma/d1_golge_okuma.py (ön-kayıt
    # raporlar/d1_golge_okuma_onkayit_2026-09-05.md). Burada yalnız sayılır.
    izleme_sonuc = [r for r in settled if r["league"] not in value.ACTIVE_LEAGUES]
    izleme_bekl = [r for r in pending + unevaluable
                   if r["league"] not in value.ACTIVE_LEAGUES]
    settled = [r for r in settled if r["league"] in value.ACTIVE_LEAGUES]
    pending = [r for r in pending if r["league"] in value.ACTIVE_LEAGUES]
    unevaluable = [r for r in unevaluable if r["league"] in value.ACTIVE_LEAGUES]
    shadow = [r for r in shadow if r["league"] in value.ACTIVE_LEAGUES]

    print("=" * 72)
    print("GÖLGE DEFTER ANALİZİ — kapılar ne kaçırdı?")
    print("=" * 72)
    if izleme_sonuc or izleme_bekl:
        print(f"İzleme ligleri (akış dışı, AYRI okuma): sonuçlanmış "
              f"{len(izleme_sonuc)}, bekleyen {len(izleme_bekl)} — aşağıdaki "
              "hiçbir tabloya GİRMEZ")
    if shadow:
        print(f"Kayıt aralığı : {shadow[0]['recorded_at'][:10]} → "
              f"{shadow[-1]['recorded_at'][:10]}")
    print(f"Toplam aday   : {len(shadow)}")
    print(f"  sonuçlanmış : {len(settled)}")
    print(f"  bekleyen    : {len(pending)}")
    print(f"  ölçülemez   : {len(unevaluable)}  (korner/İY verisi eksik)")

    # Kohortun lig/gün kompozisyonu raporun EN ONEMLI serhidir: sezon basinda
    # yalnizca FD dosyasi acilmis ligler sonuclanir, yani olcum tek lige
    # sikisabilir ve "kapi calisiyor" diye okunamaz.
    if settled:
        kohort: dict[str, int] = defaultdict(int)
        for r in settled:
            kohort[r["league"]] += 1
        print("  sonuçlanan kohortun ligleri: "
              + ", ".join(f"{k} {v}" for k, v in sorted(kohort.items())))
        print("  sonuçlanan kohortun maç günleri: "
              + ", ".join(sorted({r["_gun"] for r in settled})))

    def blok(baslik: str, rows: list[dict]) -> None:
        n = len(rows)
        if not n:
            print(f"\n{baslik}\n  (kayıt yok)")
            return
        hit = sum(1 for r in rows if r["_won"])
        pnl = [r["_pnl"] for r in rows]
        roi = sum(pnl) / n
        ev_ort = sum(r["_ev"] for r in rows) / n
        lo, hi = bootstrap_ci(pnl, [r["_gun"] for r in rows])
        print(f"\n{baslik}")
        print(f"  N={n}  isabet {hit}/{n} (%{100 * hit / n:.1f})  "
              f"düz ROI %{100 * roi:+.1f}")
        print(f"  ort. EV %{100 * ev_ort:+.1f}  |  gün-kümeli %90 aralık "
              f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}]  ({len(set(r['_gun'] for r in rows))} maç günü)")

    blok("[A] KAPIDAN GEÇENLER (tradeable=1)",
         [r for r in settled if r["tradeable"] == "1"])
    blok("[B] KAPININ ELEDİKLERİ (tradeable=0)",
         [r for r in settled if r["tradeable"] != "1"])
    blok("[A1] geçen VE kupona giren",
         [r for r in settled if r["tradeable"] == "1" and r["_oynandi"]])
    blok("[A2] geçen ama kupona GİRMEYEN (havuz/pencere/maruziyet)",
         [r for r in settled if r["tradeable"] == "1" and not r["_oynandi"]])

    print("\n" + "-" * 72)
    print("KAPI SINIFI BAZINDA (yalnız tradeable=0)")
    print("-" * 72)
    siniflar: dict[str, list[dict]] = defaultdict(list)
    for r in settled:
        if r["tradeable"] != "1":
            siniflar[gate_class(r["league"], r["market"], r["_price"],
                                r["_ev"])].append(r)
    bekleyen_sinif: dict[str, int] = defaultdict(int)
    for r in pending + unevaluable:
        if r["tradeable"] != "1":
            bekleyen_sinif[gate_class(r["league"], r["market"],
                                      float(r["price"]), float(r["ev"]))] += 1

    # ARALIK SINIF BAZINDA DA BASILIR (2026-08-24): ilk kosumda (08-12)
    # kohort 19 ayak / 3 mac gunuydu ve aralik anlamsizdi, o yuzden yalnizca
    # nokta tahmini basiliyordu. Esik dolunca (>=100 ayak / >=3 lig / >=10
    # mac gunu) sinif basina belirsizlik KARAR-ILGILI hale geldi: "kapi
    # dogru yerde mi" sorusu nokta tahminiyle YANITLANAMAZ.
    print(f"  {'Kapı sınıfı':30s} {'N':>3s} {'isabet':>7s} {'ROI':>8s} "
          f"{'ort.EV':>7s} {'%90 aralık':>18s} {'gün':>4s} {'bekl.':>6s}")
    for ad in sorted(set(siniflar) | set(bekleyen_sinif)):
        rows = siniflar.get(ad, [])
        if rows:
            n = len(rows)
            hit = sum(1 for r in rows if r["_won"])
            roi = sum(r["_pnl"] for r in rows) / n
            ev_ort = sum(r["_ev"] for r in rows) / n
            lo, hi = bootstrap_ci([r["_pnl"] for r in rows],
                                  [r["_gun"] for r in rows])
            gun = len({r["_gun"] for r in rows})
            aralik = f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}]"
            print(f"  {ad:30s} {n:3d} {hit:3d}/{n:<3d} %{100 * roi:+6.1f} "
                  f"%{100 * ev_ort:+6.1f} {aralik:>18s} {gun:4d} "
                  f"{bekleyen_sinif.get(ad, 0):6d}")
        else:
            print(f"  {ad:30s} {'—':>3s} {'—':>7s} {'—':>8s} {'—':>7s} "
                  f"{'—':>18s} {'—':>4s} {bekleyen_sinif.get(ad, 0):6d}")

    # --- 1X2 FIYAT BANDI: kapinin YERI dogru mu? --------------------------
    # Bu, esigin acilmasiyla ILK KEZ olculebilen esen. Backtest'in iddiasi
    # MONOTON KOTULESMEDIR (2.00 alti +%4 Kelly, 7+ oranlarda -%35,6);
    # burada ayni deseni ILERIYE DONUK kohortta ariyoruz. Kapi sabiti bu
    # tabloyla DEGISTIRILMEZ — degisiklik cift sinav protokolu ister.
    # --- A2 AYRISTIRMASI (2026-08-24) --------------------------------------
    # "Gecen ama oynanmayan daha iyi performans gosterdi" ILK BAKISTA bir
    # secim-kurali kusuru gibi durur. Kontrollu DEGILDIR: A1 ile A2 farkli
    # maclar/gunler/marketler. Asagidaki uc olcum onu ayristirir.
    gecenler = [r for r in settled if r["tradeable"] == "1"]
    a2 = [r for r in gecenler if not r["_oynandi"]]
    oynanan_mac = {r["match_id"] for r in settled if r["_oynandi"]}
    print(chr(10) + "-" * 72)
    print("A2 AYRIŞTIRMASI (geçen ama kupona girmeyen)")
    print("-" * 72)
    for ad, sec in (("havuz kardeşi (aynı maçta başkası oynandı)", True),
                    ("maç hiç kupona girmemiş (ufuk/pencere/pay)", False)):
        rows = [r for r in a2 if (r["match_id"] in oynanan_mac) == sec]
        if not rows:
            print(f"  {ad:44s} —")
            continue
        pnl = sum(r["_pnl"] for r in rows)
        gun = len({r["_gun"] for r in rows})
        print(f"  {ad:44s} N={len(rows):2d} pnl {pnl:+6.2f} "
              f"ROI %{100 * pnl / len(rows):+6.1f} ({gun} gün)")
    if a2:
        gunluk: dict[str, float] = defaultdict(float)
        for r in a2:
            gunluk[r["_gun"]] += r["_pnl"]
        en_iyi = max(gunluk, key=lambda k: gunluk[k])
        kalan = [r for r in a2 if r["_gun"] != en_iyi]
        print(f"  A2 toplam: {len(a2)} ayak / {len(gunluk)} GÜN "
              f"(bootstrap birimi gün kümesidir, gözlem değil)")
        if kalan:
            pk = sum(r["_pnl"] for r in kalan)
            print(f"  en iyi gün ({en_iyi}, {gunluk[en_iyi]:+.2f}) çıkarılırsa: "
                  f"N={len(kalan)} pnl {pk:+.2f} ROI %{100 * pk / len(kalan):+.1f}")

    # --- UFUK DILIMI (2026-08-24 raporu §2.1 ON-KAYDI; 2026-09-05'te eklendi) --
    # Kupon uretim kurali 2026-08-14'te degisti (coupon.MAX_HORIZON_DAYS=3;
    # donum ani monitor.UFUK_DONUM — TEK KAYNAK). A1/A2 ayrimi bu yuzden IKI
    # DONEMLIDIR: ufuktan once kaydedilen aday ufuksuz rutinle kupona girdi
    # ya da girmedi. Golge defterin kendisi etkilenmez (record_shadow tam
    # picks ile, auto_save_daily'den ONCE cagrilir). Dilim KAYIT anina gore.
    print(f"{chr(10)}  UFUK DİLİMİ (kayıt anı vs monitor.UFUK_DONUM = "
          f"{monitor.UFUK_DONUM})")
    for ad, sec in (("ufuk ÖNCESİ kayıt", False), ("ufuk SONRASI kayıt", True)):
        dil = [r for r in gecenler
               if (r["recorded_at"] >= monitor.UFUK_DONUM) == sec]
        if not dil:
            print(f"    {ad:18s} —")
            continue
        for alt, oyn in (("A1 kupona giren", True), ("A2 girmeyen", False)):
            rows = [r for r in dil if r["_oynandi"] == oyn]
            if not rows:
                print(f"    {ad:18s} {alt:16s} —")
                continue
            n = len(rows)
            hit = sum(1 for r in rows if r["_won"])
            roi = sum(r["_pnl"] for r in rows) / n
            lo, hi = bootstrap_ci([r["_pnl"] for r in rows],
                                  [r["_gun"] for r in rows])
            gun = len({r["_gun"] for r in rows})
            print(f"    {ad:18s} {alt:16s} N={n:3d} isabet {hit:3d}/{n:<3d} "
                  f"ROI %{100 * roi:+6.1f} [%{100 * lo:+.1f}, %{100 * hi:+.1f}] "
                  f"({gun} gün)")

    # KONTROLLU KARSILASTIRMA: ayni macta birden fazla kapidan gecen aday
    # varsa, _pool'un kurali (en yuksek EV) DOGRU tarafi mi seciyor?
    coklu: dict[str, list[dict]] = defaultdict(list)
    for r in gecenler:
        coklu[r["match_id"]].append(r)
    ciftli = [v for v in coklu.values() if len(v) > 1]
    print(f"{chr(10)}  KONTROLLÜ: aynı maçta çoklu geçen aday — {len(ciftli)} maç")
    if ciftli:
        en_yuksek = dogru = 0.0
        digerleri = 0.0
        for v in ciftli:
            sirali = sorted(v, key=lambda x: -x["_ev"])
            en_yuksek += sirali[0]["_pnl"]
            digerleri += sum(x["_pnl"] for x in sirali[1:])
            if sirali[0]["_pnl"] >= max(x["_pnl"] for x in sirali[1:]):
                dogru += 1
        print(f"    en yüksek EV'yi seçmek : {en_yuksek:+6.2f} "
              f"(ROI %{100 * en_yuksek / len(ciftli):+.1f})")
        print(f"    seçilmeyen alternatifler: {digerleri:+6.2f}")
        print(f"    en yüksek EV maçın en iyi ayağıydı: {dogru:.0f}/{len(ciftli)}")
        print("    ŞERH: shadow_picks UNIQUE(match,market,outcome) taşır, yani "
              "EV İLK taramanındır;")
        print("    kupon BAŞKA taramada açılmış olabilir — gölge defter "
              "SEÇİM KARARINI denetlemek için")
        print("    doğru araç değildir, fırsat maliyetini ölçmek için doğrudur.")

    # MARKET KIRILIMI (yalniz gecenler): havuz kurali en yuksek EV'yi secer
    # ve marketler arasi EV seviyesi farkliysa kural sistematik olarak bir
    # markete kayar. O market bu kohortta kazaniyor mu?
    print(f"{chr(10)}  KAPIDAN GEÇENLERİN MARKET KIRILIMI")
    for mk in sorted({r["market"] for r in gecenler}):
        rows = [r for r in gecenler if r["market"] == mk]
        n = len(rows)
        hit = sum(1 for r in rows if r["_won"])
        roi = sum(r["_pnl"] for r in rows) / n
        ev_ort = sum(r["_ev"] for r in rows) / n
        lo, hi = bootstrap_ci([r["_pnl"] for r in rows],
                              [r["_gun"] for r in rows])
        print(f"    {mk:8s} N={n:2d} isabet {hit:2d}/{n:<2d} ROI %{100 * roi:+6.1f} "
              f"ort.EV %{100 * ev_ort:+5.1f} "
              f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}]")

    # --- TOTALS x LIG: MODEL-05 kesisimi (2026-08-24) -----------------------
    # Golge defterin market kirilimi ROI olcer; MODEL-05'in KRITERI ise
    # log-loss SKILL'dir ve TUM evrende olculur (roi.league_skill_table,
    # calib defteri). Ikisi AYNI SEY DEGILDIR ve burada karistirilmaz.
    # Buradaki tablo MODEL-05'in KARAR BIRIMINDE (lig) ileriye donuk bir
    # ROI okumasi + MARUZIYET olcumudur; kriterin yerine gecmez.
    tot = [r for r in settled if r["market"] == "totals"]
    if tot:
        print(chr(10) + "-" * 72)
        print("TOTALS × LİG — MODEL-05 kesişimi (kriter DEĞİL, ROI + maruziyet)")
        print("-" * 72)
        print(f"  {'lig':5s} {'lig kapısı':10s} {'N':>3s} {'isabet':>7s} {'ROI':>8s} "
              f"{'ort.EV':>7s} {'%90 aralık':>20s} {'gün':>4s}")
        for lg in sorted({r["league"] for r in tot}):
            rows = [r for r in tot if r["league"] == lg]
            n = len(rows)
            hit = sum(1 for r in rows if r["_won"])
            roi = sum(r["_pnl"] for r in rows) / n
            ev_ort = sum(r["_ev"] for r in rows) / n
            lo, hi = bootstrap_ci([r["_pnl"] for r in rows],
                                  [r["_gun"] for r in rows])
            gun = len({r["_gun"] for r in rows})
            kapi = "KABUL" if lg in value.TOTALS_VALUE_LEAGUES else "RED(lig)"
            uyari = "  <- TEK GÜN, aralık dejenere" if gun < 2 else ""
            print(f"  {lg:5s} {kapi:10s} {n:3d} {hit:3d}/{n:<3d} %{100 * roi:+6.1f} "
                  f"%{100 * ev_ort:+6.1f} "
                  + f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}]".rjust(20)
                  + f" {gun:4d}{uyari}")
        print(f"{chr(10)}  LİG KAPISININ KENDİSİ (diğer kapılardan ÖNCE):")
        for ad, sec in (("KABUL (SP1+I1+B1)", True), ("RED  (E0+F1+T1)", False)):
            rows = [r for r in tot
                    if (r["league"] in value.TOTALS_VALUE_LEAGUES) == sec]
            if not rows:
                continue
            n = len(rows)
            roi = sum(r["_pnl"] for r in rows) / n
            lo, hi = bootstrap_ci([r["_pnl"] for r in rows],
                                  [r["_gun"] for r in rows])
            print(f"    {ad:20s} N={n:3d} ROI %{100 * roi:+6.1f} "
                  f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}] "
                  f"({len({r['_gun'] for r in rows})} gün)")
        gecen_t = [r for r in settled
                   if r["tradeable"] == "1" and r["market"] == "totals"]
        gecen_h = [r for r in settled if r["tradeable"] == "1"]
        if gecen_h:
            print(f"{chr(10)}  MARUZİYET (liste daralırsa akıştan ne gider):")
            for lg in sorted(value.TOTALS_VALUE_LEAGUES):
                n = len([r for r in gecen_t if r["league"] == lg])
                print(f"    {lg} totals {n:2d} ayak = geçen akışın "
                      f"%{100 * n / len(gecen_h):.0f}'i")

    print(chr(10) + "-" * 72)
    print("1X2 FİYAT BANDI (tüm sonuçlanmış 1x2 adayları, kapı kararından bağımsız)")
    print("-" * 72)
    bantlar = [(1.0, 2.0, "≤2.00 (kapı içi)"), (2.0, 3.0, "2.00-3.00"),
               (3.0, 5.0, "3.00-5.00"), (5.0, 99.0, ">5.00")]
    # 'tek-1' kolonu (2026-09-05, rapor §3.2 okuma kurali): bandin EN BUYUK
    # tek kazanci cikarilinca kalan N-1 ayagin ROI'si — isaret tek gozleme
    # bagliysa (08-24: >5.00 bandi Hull-Man Utd @8.40 ile +%14,5, onsuz
    # -%9,7) bant okunmaz. Kapi sabitine dokunmaz, yalniz duyarlilik.
    print(f"  {'Bant':18s} {'N':>3s} {'isabet':>7s} {'ROI':>8s} {'ort.EV':>7s} "
          f"{'%90 aralık':>18s} {'tek-1 ROI':>10s}")
    for lo_p, hi_p, ad in bantlar:
        rows = [r for r in settled if r["market"] == "1x2"
                and lo_p < r["_price"] <= hi_p]
        if not rows:
            print(f"  {ad:18s} {'—':>3s}")
            continue
        n = len(rows)
        hit = sum(1 for r in rows if r["_won"])
        roi = sum(r["_pnl"] for r in rows) / n
        ev_ort = sum(r["_ev"] for r in rows) / n
        lo, hi = bootstrap_ci([r["_pnl"] for r in rows],
                              [r["_gun"] for r in rows])
        pnl_sirali = sorted((r["_pnl"] for r in rows), reverse=True)
        tek = (f"%{100 * sum(pnl_sirali[1:]) / (n - 1):+6.1f}"
               if n > 1 and pnl_sirali[0] > 0 else "—")
        print(f"  {ad:18s} {n:3d} {hit:3d}/{n:<3d} %{100 * roi:+6.1f} "
              f"%{100 * ev_ort:+6.1f} " + f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}]".rjust(18)
              + f" {tek:>10s}")

    print("\n" + "-" * 72)
    print("LİG × MARKET DAĞILIMI (tüm adaylar, kapı kararıyla)")
    print("-" * 72)
    dagilim: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for r in shadow:
        dagilim[(r["league"], r["market"])][0 if r["tradeable"] == "1" else 1] += 1
    print(f"  {'Lig':5s} {'Market':10s} {'geçen':>6s} {'elenen':>7s}")
    for (lg, mk), (gecen, elenen) in sorted(dagilim.items()):
        print(f"  {lg:5s} {mk:10s} {gecen:6d} {elenen:7d}")

    if settled:
        print("\n" + "-" * 72)
        print("EN BÜYÜK KAÇIRILANLAR (elenen + kazanan, kâra göre)")
        print("-" * 72)
        kacan = sorted((r for r in settled
                        if r["tradeable"] != "1" and r["_won"]),
                       key=lambda r: -r["_price"])[:10]
        if not kacan:
            print("  (elenen adaylardan kazanan yok)")
        for r in kacan:
            print(f"  {r['match_date'][:10]} [{r['league']}] "
                  f"{r['home_team']} - {r['away_team']}: "
                  f"{r['market']}/{r['outcome']} @{r['_price']:.2f} "
                  f"EV %{100 * r['_ev']:+.1f} → +{r['_pnl']:.2f}")

    print("\n" + "=" * 72)
    print("ŞERHLER")
    print("=" * 72)
    print("- Fiyat tarama anındaki EN İYİ fiyattır; slip uygulanmadı → ROI ÜST sınır.")
    print("- Gölge defter yalnız EV ≥ %2 adayları taşır; kapının altındaki")
    print("  evren (EV < %2) burada ölçülmez.")
    print("- Kapı sınıfı `value.gate_reason` mantığından YENİDEN türetilir;")
    print("  kapı sabitleri o günden beri değişmediyse geçerlidir.")
    if len(settled) < 30:
        print(f"- N={len(settled)}: SONUÇ ÇIKARILAMAZ. Bu koşum bir taban ölçümüdür,")
        print("  kapı gevşetme gerekçesi DEĞİLDİR (dokunulmaz ilke: kanıtsız gevşetme yok).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
