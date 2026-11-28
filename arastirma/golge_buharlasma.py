"""Gölge defter — "fiyat buharlaşması" ölçümü (2026-09-05).

Protokol: raporlar/golge_fiyat_buharlasmasi_protokolu_2026-09-05.md —
tanımlar (§3), ölçüler (§4) ve karar dalları (§5) SONUÇ GÖRÜLMEDEN
donduruldu; bu betik onları uygular, yeniden tanımlamaz.

Soru: kapıdan geçtiği hâlde kupona GİRMEYEN (A2) gölge adaylarının
ilk-tarama fiyatı, rutinin onları oynayabileceği son ana (3 günlük ufuk
içindeki son günlük tarama) kadar ayakta kaldı mı?

Kullanım:
    PYTHONIOENCODING=utf-8 python arastirma/golge_buharlasma.py \
        data/golge_defter_<t>.csv data/golge_kupon_ayaklari_<t>.csv \
        data/golge_odds_<t>.csv [data/golge_buharlasma_<t>.csv]

Girdiler canlı DB'nin salt-okur dökümleridir (mode=ro). Betik hiçbir
şey yazmaz, yalnız isteğe bağlı ayak-başına kanıt CSV'si üretir.
"""
from __future__ import annotations

import csv
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from golge_defter_analiz import bootstrap_ci  # noqa: E402  (aynı dizin)
from odds_sim import monitor, value, zaman  # noqa: E402
from odds_sim.settle import _leg_won  # noqa: E402

# --- Protokol §3 sabitleri ----------------------------------------------------
MIN_EV = 0.02                      # daily `min_ev` (cli.py) — gölge defterin eşiği
PARTI_SAAT = (5 * 60 + 30, 7 * 60 + 30)   # UTC dakika: 05:30–07:30 = günlük tarama
UFUK_GUN = 2                       # coupon.within_horizon(days=3): k - d <= 2
MARUZIYET_TOLERANS = timedelta(hours=2)   # aynı koşumda açılan kupon = havuz kardeşi
KAYIT_PARTI_TOLERANS = timedelta(hours=1)  # Ek 1: kayıttan ≤1 saat önceki çekim = kayıt partisi

try:
    _LOCAL: tzinfo = (zaman.LOCAL_TZ if isinstance(zaman.LOCAL_TZ, tzinfo)
                      else timezone(timedelta(hours=3)))
except AttributeError:  # pragma: no cover — zaman.LOCAL_TZ yoksa Istanbul sabiti
    _LOCAL = timezone(timedelta(hours=3))

_TAVAN = {"1x2": value.MAX_PRICE_1X2, "totals": value.MAX_PRICE_TOTALS,
          "corners": value.MAX_PRICE_CORNERS}


def _dt(s: str) -> datetime:
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def _yerel_gun(d: datetime):
    return d.astimezone(_LOCAL).date()


def _daily_parti(t: datetime) -> bool:
    dk = t.hour * 60 + t.minute
    return PARTI_SAAT[0] <= dk <= PARTI_SAAT[1]


def _ufuk_ici(t: datetime, kickoff: datetime) -> bool:
    return t < kickoff and (_yerel_gun(kickoff) - _yerel_gun(t)).days <= UFUK_GUN


def _int(v):
    return int(v) if v not in ("", None) else None


def load(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def oynanabilir(market: str, p_est: float, fiyat: float) -> tuple[bool, float]:
    ev = p_est * fiyat - 1.0
    tavan = _TAVAN.get(market)
    ok = (ev >= MIN_EV and ev <= value.MAX_EV
          and (tavan is None or fiyat <= tavan))
    return ok, ev


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    shadow, legs, odds = load(sys.argv[1]), load(sys.argv[2]), load(sys.argv[3])
    cikti = sys.argv[4] if len(sys.argv) > 4 else None

    played = {(r["match_id"], r["market"], r["outcome"]) for r in legs}
    kupon_fiyat = {(r["match_id"], r["market"], r["outcome"]): float(r["price"]) for r in legs}
    mac_kuponlari: dict[str, list[datetime]] = defaultdict(list)
    for r in legs:
        mac_kuponlari[r["match_id"]].append(_dt(r["coupon_created_at"]))

    # odds -> (mac, market, outcome) -> fetched_at -> {bookmaker: price}
    seri: dict[tuple, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for r in odds:
        seri[(r["match_id"], r["market"], r["outcome"])][r["fetched_at"]][r["bookmaker"]] = float(r["price"])
    dokum_ani = max(_dt(r["fetched_at"]) for r in odds)

    ufuk_donum = _dt(monitor.UFUK_DONUM)
    ayaklar: list[dict] = []
    for r in shadow:
        if r["tradeable"] != "1":
            continue
        kickoff = _dt(r["match_date"])
        if kickoff > dokum_ani:
            continue                      # kickoff geçmemiş: A1/A2 etiketi henüz kesin değil
        key = (r["match_id"], r["market"], r["outcome"])
        kayit = _dt(r["recorded_at"])
        p_est = float(r["p_est"])
        ilk = float(r["price"])
        partiler = []
        kayit_partisi_var = False
        for t_s, burolar in sorted(seri.get(key, {}).items()):
            t = _dt(t_s)
            # Ek 1: ufuk içi TÜM günlük partiler (kayıttan öncekiler dahil) VE
            # kayıt partisi (kayıttan ≤1 saat önce; daily'de fetch_odds
            # record_shadow'dan dakikalar önce koşar). İlk sürümdeki
            # `t < kayit` şartı protokolde YOKTU ve kayıt partisini düşürüyordu.
            kayit_partisi = (kayit - KAYIT_PARTI_TOLERANS) <= t <= kayit
            if not (kayit_partisi or _daily_parti(t)) or not _ufuk_ici(t, kickoff):
                continue
            kayit_partisi_var = kayit_partisi_var or kayit_partisi
            gecerli = len(burolar) >= value.MIN_BOOKMAKERS
            en_iyi = max(burolar.values())
            ok, ev = oynanabilir(r["market"], p_est, en_iyi) if gecerli else (False, float("nan"))
            partiler.append({"t": t, "n_buro": len(burolar), "en_iyi": en_iyi,
                             "gecerli": gecerli, "oynanabilir": ok, "ev": ev})
        gecerliler = [p for p in partiler if p["gecerli"]]
        oyn = [p for p in gecerliler if p["oynanabilir"]]
        if not gecerliler:
            sinif = "VERI_YOK"
        elif oyn:
            sinif = "OYNANABILIR"
        else:
            sinif = "BUHARLASTI"
        son = gecerliler[-1] if gecerliler else None
        # K3 — mekanizma (yalnız OYNANABİLİR A2): her oynanabilir partide aynı
        # maçta ≤ t+2s açılmış kupon varsa maruziyet, yoksa açıklanamadı.
        mekanizma = ""
        if sinif == "OYNANABILIR" and key not in played:
            if r["market"] == "corners":
                # Ek 1 (post-hoc bilgi): korner kayıt kapısı (FD gecikmesi) —
                # deterministik engel, "açıklanamadı" değil.
                mekanizma = "korner-kayit-kapisi"
            else:
                kuponlar = mac_kuponlari.get(r["match_id"], [])
                hepsinde = all(any(k <= p["t"] + MARUZIYET_TOLERANS for k in kuponlar) for p in oyn)
                mekanizma = "maruziyet" if hepsinde else "aciklanamadi"
        # sonuç (K4 için)
        won = None
        if r["status"] in ("finished", "settled") and r["ftr"] and r["fthg"] != "":
            won = _leg_won(r["market"], r["outcome"], int(r["fthg"]), int(r["ftag"]), r["ftr"],
                           _int(r["hc"]), _int(r["ac"]), r["htr"] or None)
        ayaklar.append({
            "match_id": r["match_id"], "league": r["league"], "market": r["market"],
            "outcome": r["outcome"], "mac": f"{r['home_team']}-{r['away_team']}",
            "kickoff": r["match_date"], "recorded_at": r["recorded_at"],
            "grup": "A1" if key in played else "A2",
            "dilim": "ufuk-sonrasi" if kayit >= ufuk_donum else "ufuk-oncesi",
            "p_est": p_est, "ilk_fiyat": ilk, "ilk_ev": float(r["ev"]),
            "parti_sayisi": len(partiler), "gecerli_parti": len(gecerliler),
            "kayit_partisi_var": kayit_partisi_var,
            "oynanabilir_parti": len(oyn), "sinif": sinif,
            "son_fiyat": son["en_iyi"] if son else None,
            "son_ev": son["ev"] if son else None,
            "son_parti": son["t"].strftime("%Y-%m-%dT%H:%M:%SZ") if son else "",
            "kupon_fiyat": kupon_fiyat.get(key), "mekanizma": mekanizma,
            "won": won, "gun": r["match_date"][:10],
        })

    if cikti:
        with open(cikti, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(ayaklar[0].keys()))
            w.writeheader()
            w.writerows(ayaklar)

    def _cdf(rows: list[dict]) -> str:
        n = len(rows)
        say = {s: sum(1 for r in rows if r["sinif"] == s)
               for s in ("OYNANABILIR", "BUHARLASTI", "VERI_YOK")}
        payda = say["OYNANABILIR"] + say["BUHARLASTI"]
        k1 = say["OYNANABILIR"] / payda if payda else float("nan")
        return (f"N={n:3d}  OYNANABİLİR {say['OYNANABILIR']:3d}  BUHARLAŞTI {say['BUHARLASTI']:3d}"
                f"  VERİ YOK {say['VERI_YOK']:3d}  |  K1 = {k1:.2f}"
                f"  (VERİ YOK payı {say['VERI_YOK'] / n if n else float('nan'):.2f})")

    print("=" * 76)
    print("GÖLGE DEFTER — FİYAT BUHARLAŞMASI ÖLÇÜMÜ (protokol 2026-09-05)")
    print("=" * 76)
    print(f"Döküm anı (odds max fetched_at): {dokum_ani.strftime('%Y-%m-%dT%H:%M:%SZ')}"
          f"  ·  ufuk dönümü: {monitor.UFUK_DONUM}")
    print(f"Parti tanımı: UTC {PARTI_SAAT[0] // 60:02d}:{PARTI_SAAT[0] % 60:02d}–"
          f"{PARTI_SAAT[1] // 60:02d}:{PARTI_SAAT[1] % 60:02d}, ≥{value.MIN_BOOKMAKERS} büro; "
          f"ufuk k−d ≤ {UFUK_GUN} yerel gün; EV [{MIN_EV:.2f}, {value.MAX_EV:.2f}], "
          f"tavan 1x2 {value.MAX_PRICE_1X2} / totals {value.MAX_PRICE_TOTALS}")
    print(f"Kapıdan geçen, kickoff'u geçmiş aday: {len(ayaklar)} "
          f"(A1 {sum(1 for a in ayaklar if a['grup'] == 'A1')}, "
          f"A2 {sum(1 for a in ayaklar if a['grup'] == 'A2')})")
    print(f"Kayıt partisi bulunan ayak (Ek 1 teşhisi): "
          f"{sum(1 for a in ayaklar if a['kayit_partisi_var'])}/{len(ayaklar)}")

    for grup in ("A2", "A1"):
        print("\n" + "-" * 76)
        print(f"[{grup}] {'geçen ama kupona GİRMEYEN' if grup == 'A2' else 'geçen VE kupona giren (yöntem sınaması)'}")
        print("-" * 76)
        for dilim in ("ufuk-sonrasi", "ufuk-oncesi"):
            rows = [a for a in ayaklar if a["grup"] == grup and a["dilim"] == dilim]
            print(f"  {dilim:13s} {_cdf(rows)}")

    # --- K1 ana satır + karar dalı (yalnız ufuk-sonrası A2) ------------------
    a2s = [a for a in ayaklar if a["grup"] == "A2" and a["dilim"] == "ufuk-sonrasi"]
    a1s = [a for a in ayaklar if a["grup"] == "A1" and a["dilim"] == "ufuk-sonrasi"]
    oyn_n = sum(1 for a in a2s if a["sinif"] == "OYNANABILIR")
    buh_n = sum(1 for a in a2s if a["sinif"] == "BUHARLASTI")
    yok_n = sum(1 for a in a2s if a["sinif"] == "VERI_YOK")
    k1 = oyn_n / (oyn_n + buh_n) if (oyn_n + buh_n) else float("nan")
    a1_oyn = sum(1 for a in a1s if a["sinif"] == "OYNANABILIR") / len(a1s) if a1s else float("nan")

    print("\n" + "=" * 76)
    print("K1 (birincil, ufuk-sonrası A2) ve karar dalı (protokol §5)")
    print("=" * 76)
    print(f"  K1 = {oyn_n}/{oyn_n + buh_n} = {k1:.2f}   VERİ YOK {yok_n}/{len(a2s)}"
          f"   A1 yöntem sınaması: OYNANABİLİR payı {a1_oyn:.2f} (≥0.90 şart)")
    if a1s and a1_oyn < 0.90 or (a2s and yok_n / len(a2s) > 1 / 3):
        dal = "INCOMPLETE — yöntem sınaması geçmedi ya da VERİ YOK payı > 1/3; dal uygulanmaz"
    elif k1 <= 1 / 3:
        dal = "D1 — BUHARLAŞMA (K1 ≤ 1/3): A2 okuması 'ilk-fiyat artefaktı' şerhiyle; mekanizma sorgusu açılmaz"
    elif k1 >= 2 / 3:
        dal = "D2 — MEKANİZMA (K1 ≥ 2/3): oynanabilir değer masada; K3 dağılımına göre AYRI ön-kayıt"
    else:
        dal = "D3 — AYIRT EDİLEMEZ (1/3 < K1 < 2/3): hüküm yok; N ≥ 32 ya da sonraki gölge koşumunda tekrar"
    onek = "ÖN OKUMA (N<30) — " if len(a2s) < 30 else ""
    print(f"  DAL: {onek}{dal}")
    # Ek 1 (ii): korner-hariç ikincil satır — karar BAĞLAMAZ
    a2k = [a for a in a2s if a["market"] != "corners"]
    o_k = sum(1 for a in a2k if a["sinif"] == "OYNANABILIR")
    b_k = sum(1 for a in a2k if a["sinif"] == "BUHARLASTI")
    print(f"  Ek bilgi (korner hariç, karar bağlamaz): K1 = {o_k}/{o_k + b_k} = "
          f"{o_k / (o_k + b_k) if (o_k + b_k) else float('nan'):.2f}  "
          f"VERİ YOK {sum(1 for a in a2k if a['sinif'] == 'VERI_YOK')}/{len(a2k)}")

    # --- K2 — fiyat sürüklenmesi ---------------------------------------------
    def _drift(rows: list[dict]) -> str:
        d = [a["son_fiyat"] / a["ilk_fiyat"] - 1 for a in rows if a["son_fiyat"]]
        if len(d) < 2:
            return f"n={len(d)} (yetersiz)"
        q = statistics.quantiles(d, n=4)
        return (f"n={len(d)} medyan {100 * statistics.median(d):+.1f}%  "
                f"Q1 {100 * q[0]:+.1f}% Q3 {100 * q[2]:+.1f}%  "
                f"düşen {sum(1 for x in d if x < 0)} / yükselen {sum(1 for x in d if x > 0)}")

    print("\n" + "-" * 76)
    print("K2 — fiyat sürüklenmesi: son ufuk-içi geçerli parti / ilk fiyat − 1")
    print("-" * 76)
    for grup in ("A2", "A1"):
        for dilim in ("ufuk-sonrasi", "ufuk-oncesi"):
            rows = [a for a in ayaklar if a["grup"] == grup and a["dilim"] == dilim]
            print(f"  {grup} {dilim:13s} {_drift(rows)}")
    kd = [a["kupon_fiyat"] / a["ilk_fiyat"] - 1 for a in ayaklar
          if a["grup"] == "A1" and a["kupon_fiyat"]]
    if len(kd) >= 2:
        print(f"  A1 kupon fiyatı / ilk fiyat − 1: n={len(kd)} medyan {100 * statistics.median(kd):+.1f}%"
              f"  (gerçekleşen sürüklenme; kupon = ilk taramada açıldıysa 0)")
    ayni = sum(1 for a in ayaklar if a["grup"] == "A1" and a["kupon_fiyat"]
               and abs(a["kupon_fiyat"] - a["ilk_fiyat"]) < 1e-9)
    print(f"  A1'de kupon fiyatı == ilk gölge fiyatı: {ayni}/{sum(1 for a in ayaklar if a['grup'] == 'A1')}")

    # --- K3 — mekanizma (OYNANABİLİR A2) ---------------------------------------
    print("\n" + "-" * 76)
    print("K3 — mekanizma (yalnız OYNANABİLİR A2)")
    print("-" * 76)
    for dilim in ("ufuk-sonrasi", "ufuk-oncesi"):
        rows = [a for a in ayaklar if a["grup"] == "A2" and a["dilim"] == dilim
                and a["sinif"] == "OYNANABILIR"]
        m = defaultdict(int)
        for a in rows:
            m[a["mekanizma"]] += 1
        print(f"  {dilim:13s} " + (", ".join(f"{k} {v}" for k, v in sorted(m.items())) or "—"))

    # --- K4 — düzeltilmiş fırsat maliyeti (sonuçlanmış A2) --------------------
    print("\n" + "-" * 76)
    print("K4 — sonuçlanmış A2: ROI ilk fiyatla (a) vs son ufuk-içi fiyatla (b; BUHARLAŞTI ayak sayılmaz)")
    print("-" * 76)
    for dilim in ("ufuk-sonrasi", "ufuk-oncesi"):
        rows = [a for a in ayaklar if a["grup"] == "A2" and a["dilim"] == dilim and a["won"] is not None]
        if not rows:
            print(f"  {dilim:13s} —")
            continue
        pnl_a = [(a["ilk_fiyat"] - 1) if a["won"] else -1.0 for a in rows]
        lo, hi = bootstrap_ci(pnl_a, [a["gun"] for a in rows])
        print(f"  {dilim:13s} (a) N={len(rows):2d} ROI %{100 * sum(pnl_a) / len(rows):+6.1f} "
              f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}]")
        oyn = [a for a in rows if a["sinif"] == "OYNANABILIR"]
        if oyn:
            pnl_b = [(a["son_fiyat"] - 1) if a["won"] else -1.0 for a in oyn]
            lo, hi = bootstrap_ci(pnl_b, [a["gun"] for a in oyn])
            print(f"  {'':13s} (b) N={len(oyn):2d} ROI %{100 * sum(pnl_b) / len(oyn):+6.1f} "
                  f"[%{100 * lo:+.1f}, %{100 * hi:+.1f}]  (yalnız OYNANABİLİR, son fiyatla)")
        else:
            print(f"  {'':13s} (b) oynanabilir ayak yok")

    # --- ayak listesi (ufuk-sonrası A2) ----------------------------------------
    print("\n" + "-" * 76)
    print("UFUK-SONRASI A2 — ayak başına")
    print("-" * 76)
    for a in sorted(a2s, key=lambda x: x["kickoff"]):
        son = f"{a['son_fiyat']:.2f} (EV {100 * a['son_ev']:+.1f}%, {a['son_parti'][:10]})" if a["son_fiyat"] else "—"
        print(f"  {a['kickoff'][:10]} {a['league']:3s} {a['market']:7s} {a['outcome']:8s} "
              f"ilk {a['ilk_fiyat']:.2f} (EV {100 * a['ilk_ev']:+.1f}%) → son {son:34s} "
              f"parti {a['oynanabilir_parti']}/{a['gecerli_parti']}/{a['parti_sayisi']} "
              f"{a['sinif']:11s} {a['mekanizma']:13s} "
              f"{'KAZ' if a['won'] else ('kay' if a['won'] is not None else '?'):3s} {a['mac']}")

    print("\n" + "=" * 76)
    print("ŞERHLER (protokol §7-§8)")
    print("=" * 76)
    print("- p_est SABİT (ilk tarama); rutin o günkü olasılıkla karar verir — yaklaşıklık.")
    print("- Parti saat penceresiyle tanımlı; A1 sınaması yöntemi denetler.")
    print("- Fiyat büro maksimumu, slip yok: K4(b) de üst sınırdır.")
    print("- Bu ölçüm seçim kuralını DENETLEMEZ; kapı/kupon kuralı DEĞİŞMEZ.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
