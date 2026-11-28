"""Gölge defter — A2 "açıklanamadı" kutusunun mekanizma ayrıştırması (2026-09-07).

Ön-kayıt: `raporlar/golge_a2_mekanizma_onkayit_2026-09-07.md` — evren (§2),
etiketler ve ÖNCELİK SIRASI (§3), ölçüler (§4) ve karar dalları (§5) SONUÇ
GÖRÜLMEDEN donduruldu (çıpa `a2e29f75fb`); bu betik onları UYGULAR, yeniden
tanımlamaz.

Soru: buharlaşma ölçümünün "OYNANABİLİRDİ ama kupona girmedi, sebebi
maruziyet de korner kapısı da değil" dediği ayaklarda, rutinin o gün o ayağı
AÇMAMASININ mekanik sebebi neydi?

Yöntem notu (ön-kayıt §3 + §7 L1): karar gününün aday havuzu gölge
defterden yeniden kurulur ve etiketler ÜRETİM KODUNUN KENDİSİNE sorulur —
`coupon._pool` ve `coupon.window_note` doğrudan çağrılır, kuralları burada
yeniden yazmak yasaktır (korner sayacının emsali: sayaç üretimde yaşar).
Parti tanımı ve "oynanabilir" testi `golge_buharlasma`'dan İTHAL edilir,
kopyalanmaz.

Kullanım:
    PYTHONIOENCODING=utf-8 python arastirma/golge_a2_mekanizma.py \
        data/golge_buharlasma_<t>.csv data/golge_defter_<t>.csv \
        data/golge_kupon_ayaklari_<t>.csv data/golge_odds_<t>.csv \
        [data/golge_a2_mekanizma_<t>.csv]

Girdiler 2026-09-07 dökümünün dosyalarıdır; canlı DB'ye DOKUNULMAZ, API
isteği ATILMAZ. Betik hiçbir şey yazmaz, yalnız isteğe bağlı kanıt CSV'si.
"""
from __future__ import annotations

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from golge_buharlasma import (  # noqa: E402  (aynı dizin; dondurulmuş tanımlar)
    KAYIT_PARTI_TOLERANS, _daily_parti, _dt, _ufuk_ici, _yerel_gun, load,
    oynanabilir,
)
from odds_sim import coupon, value  # noqa: E402

# --- Ön-kayıt §3: aynı günün partisini eşleştirme toleransı ------------------
# Parti = damga; daily tek koşumda bütün anahtarları aynı damgayla yazar.
# Aynı YEREL GÜN içindeki geçerli partiler arasından karar anına (t) EN YAKIN
# olanı alınır; bu bir uygulama seçimidir ve L1'in altında raporlanır.
ETIKETLER = ("M1 min_prob", "M2 havuz teklestirmesi", "M3 MAX_POOL",
             "M4 kombine tuketimi", "M5 pencere dagitimi",
             "M6 kayit kapisi", "M7 ARTIK")
YAPISAL = ("M2 havuz teklestirmesi", "M3 MAX_POOL", "M4 kombine tuketimi",
           "M5 pencere dagitimi")


def _kelly8(p_est: float, price: float) -> float:
    """value.value_picks'in kelly8'i — (p_est, price)'ın SAF fonksiyonu."""
    b = price - 1.0
    if b <= 0:
        return 0.0
    k = max(0.0, (p_est * b - (1 - p_est)) / b)
    return min(k, 8 * value.KELLY_CAP) / 8


def _seri(odds: list[dict]) -> dict:
    s: dict = defaultdict(lambda: defaultdict(dict))
    for r in odds:
        s[(r["match_id"], r["market"], r["outcome"])][r["fetched_at"]][r["bookmaker"]] = float(r["price"])
    return s


def _partiler(seri, key, kayit, kickoff):
    """Ayağın ufuk içi partileri (buharlaşma §3 + Ek 1 ile birebir)."""
    cikti = []
    for t_s, burolar in sorted(seri.get(key, {}).items()):
        t = _dt(t_s)
        kayit_partisi = (kayit - KAYIT_PARTI_TOLERANS) <= t <= kayit
        if not (kayit_partisi or _daily_parti(t)) or not _ufuk_ici(t, kickoff):
            continue
        cikti.append({"t": t, "n_buro": len(burolar), "en_iyi": max(burolar.values())})
    return cikti


def karar_ani(seri, r) -> tuple:
    """Ön-kayıt §2: oynanabilir olunan EN ERKEN geçerli parti."""
    key = (r["match_id"], r["market"], r["outcome"])
    kickoff, kayit = _dt(r["kickoff"]), _dt(r["recorded_at"])
    p_est = float(r["p_est"])
    for p in _partiler(seri, key, kayit, kickoff):
        if p["n_buro"] < value.MIN_BOOKMAKERS:
            continue
        ok, _ = oynanabilir(r["market"], p_est, p["en_iyi"])
        if ok:
            return p["t"], p["en_iyi"]
    return None, None


def havuz_kur(seri, shadow, t, hedef_key) -> list[dict] | None:
    """Karar gününün aday havuzunu gölge defterden yeniden kurar (§3, L1)."""
    gun = _yerel_gun(t)
    picks = []
    for r in shadow:
        if r["tradeable"] != "1":
            continue
        key = (r["match_id"], r["market"], r["outcome"])
        kickoff, kayit = _dt(r["match_date"]), _dt(r["recorded_at"])
        if kickoff <= t or not _ufuk_ici(t, kickoff):
            continue
        # aynı YEREL GÜN içindeki geçerli partiler; karar anına en yakını
        adaylar = [p for p in _partiler(seri, key, kayit, kickoff)
                   if _yerel_gun(p["t"]) == gun and p["n_buro"] >= value.MIN_BOOKMAKERS]
        if not adaylar:
            continue
        p = min(adaylar, key=lambda x: abs(x["t"] - t))
        p_est = float(r["p_est"])
        ok, ev = oynanabilir(r["market"], p_est, p["en_iyi"])
        if not ok:
            continue
        picks.append({
            "match_id": int(r["match_id"]), "league": r["league"],
            "date": str(r["match_date"])[:16], "market": r["market"],
            "outcome": r["outcome"], "p_est": p_est, "price": p["en_iyi"],
            "ev": ev, "kelly8": _kelly8(p_est, p["en_iyi"]), "tradeable": True,
        })
    if not any(coupon._note_key(x) == hedef_key for x in picks):
        return None            # hedef ayak havuza hiç kurulamadı → Ö5
    return picks


def etiketle(picks, hedef_key, p_est, t, kickoff, combo_maclari, kendi_kuponu):
    """Ön-kayıt §3: dışlayıcı etiket, DONDURULMUŞ öncelik sırasıyla."""
    if p_est < coupon.MIN_PROB:
        return "M1 min_prob", ""
    df = pd.DataFrame(picks)
    havuz = coupon._pool(df)
    havuzda = [x for x in havuz if coupon._note_key(x) == hedef_key]
    if not havuzda:
        benim = next(x for x in picks if coupon._note_key(x) == hedef_key)
        ayni_mac = [x for x in picks
                    if x["match_id"] == benim["match_id"]
                    and coupon._note_key(x) != hedef_key and x["ev"] > benim["ev"]]
        return ("M2 havuz teklestirmesi" if ayni_mac else "M3 MAX_POOL"), ""
    if hedef_key[0] in combo_maclari and hedef_key not in kendi_kuponu:
        return "M4 kombine tuketimi", ""
    notlar = coupon.window_note(havuz)
    if hedef_key in notlar:
        return "M5 pencere dagitimi", notlar[hedef_key]
    if kickoff <= t:
        return "M6 kayit kapisi", "kickoff"
    return "M7 ARTIK", ""


def main() -> int:
    if len(sys.argv) < 5:
        print(__doc__)
        return 2
    kanit, shadow, legs, odds = (load(sys.argv[1]), load(sys.argv[2]),
                                 load(sys.argv[3]), load(sys.argv[4]))
    cikti = sys.argv[5] if len(sys.argv) > 5 else None
    seri = _seri(odds)

    # kombine ayakları: (yerel gün) -> maç kümesi; ve kupona giren anahtarlar
    combo_gun: dict = defaultdict(set)
    kupon_anahtar: dict = defaultdict(set)
    for r in legs:
        g = _yerel_gun(_dt(r["coupon_created_at"]))
        anahtar = (int(r["match_id"]), r["market"], r["outcome"])
        kupon_anahtar[g].add(anahtar)
        if r["coupon_kind"] == "combo":
            combo_gun[g].add(int(r["match_id"]))

    K = [r for r in kanit if r["grup"] == "A2" and r["dilim"] == "ufuk-sonrasi"
         and r["sinif"] == "OYNANABILIR" and r["mekanizma"] == "aciklanamadi"]
    S = [r for r in kanit if r["grup"] == "A1" and r["dilim"] == "ufuk-sonrasi"
         and r["sinif"] == "OYNANABILIR"]

    def kos(kohort: list[dict], ad: str) -> list[dict]:
        sonuc = []
        for r in kohort:
            hedef = (int(r["match_id"]), r["market"], r["outcome"])
            t, fiyat = karar_ani(seri, r)
            if t is None:
                sonuc.append({**r, "kohort": ad, "karar_ani": "", "etiket":
                              "KURULAMADI", "alt_kod": "", "havuz_n": 0})
                continue
            picks = havuz_kur(seri, shadow, t, hedef)
            if picks is None:
                sonuc.append({**r, "kohort": ad,
                              "karar_ani": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                              "etiket": "KURULAMADI", "alt_kod": "", "havuz_n": 0})
                continue
            g = _yerel_gun(t)
            etiket, alt = etiketle(picks, hedef, float(r["p_est"]), t,
                                   _dt(r["kickoff"]), combo_gun.get(g, set()),
                                   kupon_anahtar.get(g, set()))
            sonuc.append({**r, "kohort": ad,
                          "karar_ani": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "karar_fiyati": fiyat, "etiket": etiket,
                          "alt_kod": alt, "havuz_n": len(picks)})
        return sonuc

    k_sonuc, s_sonuc = kos(K, "K"), kos(S, "S")
    hepsi = k_sonuc + s_sonuc
    if cikti:
        alanlar = sorted({k for r in hepsi for k in r})
        with open(cikti, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=alanlar)
            w.writeheader()
            w.writerows(hepsi)

    print("=" * 78)
    print("A2 'AÇIKLANAMADI' MEKANİZMA AYRIŞTIRMASI (ön-kayıt 2026-09-07)")
    print("=" * 78)
    print(f"Sabitler: MAX_POOL {coupon.MAX_POOL} · MIN_PROB {coupon.MIN_PROB} · "
          f"WINDOW_CAP {coupon.WINDOW_CAP} · MAX_PER_WINDOW {coupon.MAX_PER_WINDOW} "
          f"· MAX_PER_GROUP {coupon.MAX_PER_GROUP} · UFUK {coupon.MAX_HORIZON_DAYS}")
    print(f"Kohort K (A2/ufuk-sonrası/OYNANABİLİR/açıklanamadı): {len(K)} ayak")
    print(f"Kohort S (A1/ufuk-sonrası/OYNANABİLİR, yöntem sınaması): {len(S)} ayak")

    def dagilim(rows, baslik):
        print("\n" + "-" * 78)
        print(baslik)
        print("-" * 78)
        say = Counter(r["etiket"] for r in rows)
        for e in ETIKETLER + ("KURULAMADI",):
            if say.get(e):
                alt = Counter(r["alt_kod"] for r in rows
                              if r["etiket"] == e and r["alt_kod"])
                ek = ("  [" + ", ".join(f"{k} {v}" for k, v in sorted(alt.items())) + "]"
                      if alt else "")
                print(f"  {e:24s} {say[e]:3d}  (%{100 * say[e] / len(rows):.0f}){ek}")
        return say

    k_say = dagilim(k_sonuc, "Ö1 — K kohortu etiket dağılımı (dışlayıcı, M1→M7 sırası)")
    s_say = dagilim(s_sonuc, "Ö4 — S kohortu (yöntem sınaması): M7 payı ≥ 0,90 olmalı")

    kurulamadi = k_say.get("KURULAMADI", 0)
    gecerli = len(k_sonuc) - kurulamadi
    yapisal = sum(k_say.get(e, 0) for e in YAPISAL)
    artik = k_say.get("M7 ARTIK", 0)
    s_m7 = s_say.get("M7 ARTIK", 0) / len(s_sonuc) if s_sonuc else float("nan")

    print("\n" + "=" * 78)
    print("Ö3 / Ö4 / Ö5 ve karar dalı (ön-kayıt §5)")
    print("=" * 78)
    print(f"  Ö3 yapısal pay = {yapisal}/{len(k_sonuc)} = "
          f"{yapisal / len(k_sonuc):.2f}   artık pay = {artik}/{len(k_sonuc)} = "
          f"{artik / len(k_sonuc):.2f}")
    print(f"  Ö4 yöntem sınaması (S'de M7 payı) = {s_m7:.2f}  (şart ≥ 0,90)")
    print(f"  Ö5 yeniden kurulamayan = {kurulamadi}/{len(k_sonuc)}  "
          f"(INCOMPLETE şartı > {len(k_sonuc) / 3:.1f})")
    if s_sonuc and s_m7 < 0.90:
        dal = "INCOMPLETE — yöntem sınaması geçmedi; hiçbir dal uygulanmaz"
    elif kurulamadi > len(k_sonuc) / 3:
        dal = "INCOMPLETE — yeniden kurulamayan pay > 1/3; hiçbir dal uygulanmaz"
    elif yapisal / len(k_sonuc) >= 2 / 3:
        dal = ("E1 — YAPISAL: masada kalan değer rutinin BİLİNÇLİ havuz/bütçe "
               "kurallarının fiyatı; A2 hücresine şerh + ayrı yeni ön-kayıt hakkı")
    elif artik / len(k_sonuc) >= 0.5:
        dal = ("E2 — ARTIK: açıklama bu veriyle ölçülemiyor; VERİ HATTI kararı "
               "(günlük p_est fotoğrafı) ÖNERİLİR — kod yazılmaz, karar Hakan'ın")
    else:
        dal = "E3 — KARIŞIK: hüküm yok; tekrar bir sonraki buharlaşma koşumuyla"
    print(f"\n  DAL: {dal}")
    print(f"  (geçerli kurulan {gecerli}/{len(k_sonuc)}; N={len(k_sonuc)} — "
          f"ön-kayıt §5: hiçbir dal 'kanıtlandı' demez)")

    print("\n" + "-" * 78)
    print("K kohortu — ayak başına")
    print("-" * 78)
    for r in sorted(k_sonuc, key=lambda x: x["kickoff"]):
        print(f"  {r['kickoff'][:10]} {r['league']:3s} {r['market']:7s} "
              f"{r['outcome']:9s} ilk {float(r['ilk_fiyat']):.2f} "
              f"p {float(r['p_est']):.3f}  karar {r['karar_ani'][:10]} "
              f"havuz {r['havuz_n']:3d}  {r['etiket']:24s} {r['alt_kod']:6s} {r['mac']}")

    print("\n" + "=" * 78)
    print("ŞERHLER (ön-kayıt §7-§8)")
    print("=" * 78)
    print("- L1: havuz gölge defterden kurulur ve GERÇEĞİNDEN KÜÇÜKTÜR (defter")
    print("  anahtar başına yalnız İLK taramayı tutar) → yapısal pay OLDUĞUNDAN AZ,")
    print("  artık OLDUĞUNDAN ÇOK görünme eğilimindedir. E2 çıkarsa bu yanlılık")
    print("  ölçümün kendi lehinedir ve sonuç raporunda AÇIKÇA yazılmalıdır.")
    print("- L3: pencere tohumu (open_window_usage) geriye dönük kurulamadı;")
    print("  window_note seed'siz çağrıldı → M5'in cap/count alt kodları ±1 ayak.")
    print("- L4: kohort soruyu doğuran veriyle AYNI; bu bir doğrulama değil")
    print("  AYRIŞTIRMADIR. L5: N küçük. L6: defter yalnız EV ≥ %2 adayları taşır.")
    print("- Hiçbir kapı sabiti / kupon kuralı bu ölçümle DEĞİŞMEZ (§8).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
