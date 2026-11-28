"""Turkiye makas olcumu: fis fiyati ile kullanicinin platformundaki oran
arasindaki fark (kagit donem protokolu).

Kanit baglami: SLIP_ROI_KELLY (asagida) — sayilar TEK KAYNAKTAN gelir,
proza icinde ikinci kez yazilmaz. Baabas nokta -%2 ile -%3 OLCUMLERININ
ARASINDADIR, yani -%3 makas akisi ZATEN eksiye cevirir; karar canliya
gecis oncesi, olculmus makasla roi-analiz yeniden kosularak verilir.

Taban oran: bir secimin oynanabilir kaldigi en dusuk fiyat = 1 / p_est
(EV = 0 siniri). Platform orani tabanin altindaysa o ayak matematiksel
olarak aleyhtedir ve atlanir — makas sorununu bahis basina verilebilen
evet/hayir kararina cevirir.
"""


import pandas as pd
from . import zaman

# --- Slippage senaryolari: TEK KAYNAK -----------------------------------
# Kanonik defterden (`cli roi-analiz` -> "Senaryolar" tablosu, CEYREK KELLY
# kolonu) OLCULEN degerler. SON OLCUM 2026-08-16, defter md5
# 2468b9d6ace53882f5540eb86984839f.
#
# NEDEN SABIT: bu dort sayi 2026-08-16'ya kadar BES ayri yerde elle
# yazilmisti (bu docstring, print_report, README iki yer, app.py,
# Kuponlar.tsx) ve iki farkli SET dolasiyordu. Bayat set sistematik olarak
# IYIMSERDI ve -%3 satirinda ISARETI POZITIF gosteriyordu — ustelik
# "makas ~%3'u asarsa oynanmaz" esigi tam o satira dayaniyordu, oysa
# olcum -%3'te akisin ZATEN eksi oldugunu soyluyor. Bayat degerlerin
# kendisi bilerek ALINTILANMAZ: tests/test_docs.py onlari yasakli metin
# olarak arar, yorumda gecerlerse kilit kendi kuyrugunu isirir.
# 6. bagimsiz inceleme (2026-08-16, bulgu 3.3-2) yakaladi.
#
# SINIR: data/ git'te izlenmiyor, yani test bu sayilarin DEFTERLE
# ayrismasini goremez; tests/test_docs.py yalnizca YUZEYLERIN birbiriyle
# ayrismasini engeller. Defter yeniden uretilirse (backtest-roi) burasi
# ELLE guncellenir ve olcum damgasi da guncellenir.
SLIP_ROI_KELLY = {
    "max": 3.7,     # 17 sirket maksimumu (kapisiz ust sinir)
    "slip2": 1.2,   # -%2 fiyat kaybi
    "slip3": -0.6,  # -%3 fiyat kaybi — NEGATIF
    "b365": -0.6,   # PIYASA ORTALAMASI (FD Avg kolonu) — anahtar adi
                    # tarihsel, defterin "price_b365" kolonundan gelir.
                    # 2026-08-18 OLCUMU: o kolon GERCEK Bet365 DEGIL,
                    # ~17 buronun ortalamasidir (ext_odds.py provenans
                    # notu). Yani bu satir "tek buroda ne olurdu" sorusunu
                    # YANITLAMAZ; gercek tek-buro fiyati defterde YOKTUR.
}


def karar_baglami(ascii_only: bool = False) -> str:
    """Makas karar baglami cumlesi — SLIP_ROI_KELLY'den uretilir.

    ascii_only: CLI ciktisi icin (print_report). Panel yuzeyleri Turkce
    tipografiyi kullanir (eksi isareti ve ondalik virgul).
    """
    s = SLIP_ROI_KELLY
    if ascii_only:
        return (f"Karar baglami: makas -%2 -> Kelly ROI {s['slip2']:+.1f}%; "
                f"-%3 -> {s['slip3']:+.1f}% (ZATEN eksi); piyasa ort. "
                f"{s['b365']:+.1f}%. Kapisiz ust sinir {s['max']:+.1f}%. "
                "Basabas nokta -%2 ile -%3 arasindadir. Orneklem dolunca "
                "ayni senaryo olculen makasla yeniden kosulur.")
    def _tr(v: float) -> str:
        return f"{v:+.1f}".replace("-", "−").replace(".", ",") + "%"
    # Sonda NOKTA YOK: app.py bant/market kirilimini bu cumleye " · ..."
    # diye EKLIYOR; nokta koyulursa arada "verilir. · ust: ..." cikar.
    return (f"Karar bağlamı: makas −2% → Kelly ROI {_tr(s['slip2'])}; "
            f"−3% → {_tr(s['slip3'])} (zaten eksi); piyasa ort. "
            f"{_tr(s['b365'])}. Kapısız üst sınır {_tr(s['max'])}. "
            "Başabaş nokta −2% ile −3% arasındadır; karar toptan "
            "değil bant bazlı verilir")


def floor_price(prob: float) -> float:
    """Oynanabilirlik tabani: EV >= 0 icin asgari oran (1/p_est)."""
    return 1.0 / prob if prob and prob > 0 else float("inf")


def _ref_price(conn, leg_id: int) -> float | None:
    """Olcum anindaki uluslararasi en iyi oran (son cekimdeki max fiyat).

    Fis, mactan gunler once kesilmis olabilir; Nesine maci ancak 2-3 gun
    kala listeler. Makas fis fiyatina degil AYNI SABAHKI uluslararasi
    fiyata karsi olculmeli — yoksa araya giren oran hareketi makasa
    karisir. Rutin oranlari her sabah cektigi icin bu referans bedava.
    """
    row = conn.execute(
        """SELECT MAX(o.price) FROM odds o
           JOIN coupon_legs l ON l.match_id = o.match_id
               AND l.market = o.market AND l.outcome = o.outcome
           WHERE l.id = ? AND o.fetched_at != 'closing'
             AND o.fetched_at = (
                 SELECT MAX(o2.fetched_at) FROM odds o2
                 WHERE o2.match_id = l.match_id AND o2.market = l.market
                   AND o2.outcome = l.outcome AND o2.fetched_at != 'closing')""",
        (leg_id,)).fetchone()
    return float(row[0]) if row and row[0] else None


def add_quote(conn, leg_id: int, price: float, source: str = "manuel",
              mbs: int | None = None) -> None:
    """Ayak icin platform oranini kaydeder; ayni ayaga yeniden giris ezer.

    Ayni-sabah referansi (ref_price) otomatik aranir; bulunamazsa NULL
    kalir ve makas fis fiyatina karsi hesaplanir. mbs = iddaa minimum
    bahis sayisi (Nesine otomatik olcumu doldurur; elle giriste bos).
    """
    if price <= 1.0:
        raise ValueError("Platform orani 1.00'in ustunde olmali")
    now = zaman.utc_now_iso()
    ref = _ref_price(conn, leg_id)
    conn.execute(
        """INSERT INTO platform_quotes (leg_id, price, recorded_at, source,
                                        ref_price, mbs)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(leg_id) DO UPDATE SET
               price = excluded.price, recorded_at = excluded.recorded_at,
               source = excluded.source, ref_price = excluded.ref_price,
               mbs = excluded.mbs""",
        (leg_id, price, now, source, ref, mbs))
    conn.commit()


def quotes_df(conn) -> pd.DataFrame:
    """Kayitli olcumler: ayak bilgisi + makas + taban karsilastirmasi."""
    df = pd.read_sql_query(
        """SELECT q.leg_id, q.price AS platform, q.recorded_at, q.source,
                  q.ref_price, q.mbs, l.price AS fis, l.prob, l.market,
                  l.outcome, l.coupon_id, c.kind, m.home_team, m.away_team
           FROM platform_quotes q
           JOIN coupon_legs l ON l.id = q.leg_id
           JOIN coupons c ON c.id = l.coupon_id
           JOIN matches m ON m.id = l.match_id""", conn)
    if df.empty:
        return df
    # makas ayni-sabah referansina karsi; referans yoksa fis fiyatina duser
    df["referans"] = df["ref_price"].fillna(df["fis"])
    df["makas"] = df["platform"] / df["referans"] - 1
    df["taban"] = 1.0 / df["prob"]
    df["oynanabilir"] = df["platform"] >= df["taban"]
    # oran bandi kirilimi (6. tur: makas bantlara homojen dagilmaz)
    df["band"] = pd.cut(df["referans"], bins=[1.0, 1.5, 2.0, 99.0],
                        labels=["≤1.50", "1.50-2.00", ">2.00"])
    return df


def report(conn) -> dict:
    """Makas ozeti: ortalama/medyan makas, taban alti payi, market kirilimi."""
    df = quotes_df(conn)
    # SOZLUK SEKLI BOS DEFTERDE DE TAM OLMALI: 'tekli_huni' eskiden yalnizca
    # asagida (satir ~128) aciliyordu ve bos raporda anahtar HIC YOKTU —
    # v1 kazara mr.get(...) yazdigi icin patlamiyordu, ama sozlugu dogrudan
    # okuyan her yeni tuketici (v2 API) sezon basinda KeyError alirdi.
    # Paydalar (tekli_mbs_n / tekli_n) oran alanlarinin yaninda tasinir:
    # "%12 MBS engeli" tek basina hangi kumede olculdugunu soylemez.
    out = {"n": len(df), "ort_makas": None, "medyan_makas": None,
           "taban_alti": None, "by_market": {}, "by_source": {},
           "by_band": {}, "mbs_dagilimi": {}, "tekli_mbs_engel": None,
           "tekli_mbs_n": 0, "tekli_huni": None, "tekli_n": 0}
    if df.empty:
        return out
    out["ort_makas"] = float(df["makas"].mean())
    out["medyan_makas"] = float(df["makas"].median())
    out["taban_alti"] = float((~df["oynanabilir"]).mean())
    for market, g in df.groupby("market"):
        out["by_market"][market] = {
            "n": len(g), "ort_makas": float(g["makas"].mean()),
            "taban_alti": float((~g["oynanabilir"]).mean())}
    for source, g in df.groupby("source"):
        out["by_source"][source] = {
            "n": len(g), "ort_makas": float(g["makas"].mean())}
    for band, g in df.groupby("band", observed=True):
        if len(g):
            out["by_band"][str(band)] = {
                "n": len(g), "ort_makas": float(g["makas"].mean()),
                "taban_alti": float((~g["oynanabilir"]).mean())}
    # MBS (6. tur): tekli akista MBS>1 fis Nesine'de o haliyle oynanamaz
    mbs_dolu = df[df["mbs"].notna()]
    if len(mbs_dolu):
        out["mbs_dagilimi"] = {int(k): int(v) for k, v in
                               mbs_dolu["mbs"].value_counts().items()}
        tekli = mbs_dolu[mbs_dolu["kind"] == "single"]
        if len(tekli):
            out["tekli_mbs_engel"] = float((tekli["mbs"] > 1).mean())
            out["tekli_mbs_n"] = len(tekli)   # payda: MBS'i OLCULEN tekli ayak
    # Birlesik huni (7. tur, hacim acligi olcumu): tekli akisin yuzde kaci
    # UC kapiyi birden geciyor — taban (EV>0) + MBS=1 + Nesine oraniyla
    # YENIDEN kalibre edilen Kelly/8 payinin min tutari karsilamasi.
    # Kasa tanimsizsa pay kapisi atlanir (iki kapili huni).
    tekli_all = df[df["kind"] == "single"]
    out["tekli_n"] = len(tekli_all)       # payda: TUM olculen tekli ayaklar
    if len(tekli_all):
        from . import bankroll as br

        bank = br.get_bankroll(conn)
        p_min, p_max = br.platform_limits(conn)

        def _gecer(r):
            if not r["oynanabilir"]:
                return False
            if pd.notna(r["mbs"]) and r["mbs"] > 1:
                return False
            if bank > 0:
                k8 = br.combo_share(r["prob"], r["platform"])
                if br.stake_tl(k8, bank, p_min, p_max) <= 0:
                    return False
            return True

        out["tekli_huni"] = float(tekli_all.apply(_gecer, axis=1).mean())
    return out


# Yedek elle giris listesinin tavani. SABIT OLARAK DISARI ACIK: liste
# doygunsa (tam tavan kadar satir) panel "40+" demeli — sessiz kirpma bu
# projede yasak ve v1 40'inci satirdan sonrasini hic soylemiyordu.
NEAR_LEG_LIMIT = 40


def unquoted_near_legs(conn, days: int = 2,
                       limit: int = NEAR_LEG_LIMIT) -> list[tuple]:
    """Nesine bulten ufkuna girmis (maca <= days gun) ama hala OLCUMSUZ
    acik ayaklar. Normal isleyiste BOS doner (sabah rutini fiyatlar);
    doluysa ya eslesme boslugu vardir ya da Nesine cekimi kiriktir —
    paneldeki yedek elle giris formu yalnizca bu durumda gorunur
    (yangin merdiveni ilkesi)."""
    return conn.execute(
        """SELECT l.id, c.id, m.home_team, m.away_team, l.market,
                  l.outcome, l.price
           FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           JOIN matches m ON m.id = l.match_id
           LEFT JOIN platform_quotes q ON q.leg_id = l.id
           WHERE q.id IS NULL AND c.status = 'open' AND l.result IS NULL
                 AND date(m.match_date) <= date('now', ?)
           ORDER BY m.match_date LIMIT ?""",
        (f"+{days} day", int(limit))).fetchall()


def log_execution(conn, coupon_id: int, action: str, seen_price: float) -> None:
    """Canli islem gunlugu (8. tur): platforma giris aninda gorulen ANLIK
    toplam oran + karar. Son saniye kurali: gorulen oran fisin tabaninin
    altindaysa kupon DERHAL iptal edilir — iptal kaydi kayip degil ALTIN
    veridir (sabah degeri piyasaca ne hizla fiyatlaniyor).

    Gercek/olcum ayrimi (2026-08-10 Hakan karari): 'oynandi' = olcum
    provasi (para konmadi), 'oynandi-gercek' = platformda GERCEK bahis
    oynandi. Kagit donemde ara sira kucuk gercek bahis OLDUGU beyan
    edildi — defter bunu artik ayrimsiz degil acikca tasir; gecmis
    kayitlar ayrimsiz 'oynandi' kalir (belirsiz — geriye donuk uydurma
    yok). Kanit sayaclari (N/CLV) source='auto' ayaklardan sayilir, bu
    ayrimdan etkilenmez."""
    if action not in ("oynandi", "oynandi-gercek", "iptal"):
        raise ValueError(
            "action 'oynandi', 'oynandi-gercek' ya da 'iptal' olmali")
    if seen_price <= 1.0:
        raise ValueError("Gorulen oran 1.00'in ustunde olmali")
    now = zaman.utc_now_iso()
    conn.execute(
        """INSERT INTO execution_log (coupon_id, action, seen_price, recorded_at)
           VALUES (?, ?, ?, ?)""", (coupon_id, action, seen_price, now))
    conn.commit()


def execution_report(conn) -> dict:
    """Islem gunlugu ozeti: iptal orani + gorulen oranin sabah olcumune
    (yoksa fis oranina) karsi kaymasi."""
    df = pd.read_sql_query(
        """SELECT e.coupon_id, e.action, e.seen_price, e.recorded_at,
                  c.total_price, c.win_prob
           FROM execution_log e JOIN coupons c ON c.id = e.coupon_id""", conn)
    out = {"n": len(df), "iptal_orani": None, "ort_kayma": None,
           "iptal_ort_kayma": None,
           "gercek_n": int((df["action"] == "oynandi-gercek").sum())
           if len(df) else 0}
    if df.empty:
        return out
    # sabah Nesine toplami (tum ayaklari olculen kuponlar icin referans)
    sabah = {}
    for cid, price in conn.execute(
            """SELECT l.coupon_id, q.price FROM coupon_legs l
               JOIN platform_quotes q ON q.leg_id = l.id"""):
        sabah.setdefault(cid, []).append(price)
    n_legs = dict(conn.execute(
        "SELECT coupon_id, COUNT(*) FROM coupon_legs GROUP BY coupon_id"))
    ref = {cid: float(pd.Series(p).prod()) for cid, p in sabah.items()
           if len(p) == n_legs.get(cid, -1)}
    df["referans"] = df["coupon_id"].map(ref).fillna(df["total_price"])
    df["kayma"] = df["seen_price"] / df["referans"] - 1
    out["iptal_orani"] = float((df["action"] == "iptal").mean())
    out["ort_kayma"] = float(df["kayma"].mean())
    iptaller = df[df["action"] == "iptal"]
    if len(iptaller):
        out["iptal_ort_kayma"] = float(iptaller["kayma"].mean())
    return out


def print_report(conn) -> None:
    r = report(conn)
    print("\n=== Turkiye makas olcumu ===")
    if not r["n"]:
        print("  Henuz olcum yok — panelde Kuponlarim > Makas olcumu bolumunden"
              "\n  ya da 'makas --ekle AYAK_ID ORAN' ile platform orani girin.")
        return
    print(f"  orneklem        : {r['n']} ayak (anlamli karar icin 30-50 hedefle)")
    print(f"  ortalama makas  : {r['ort_makas']:+.1%}  (medyan {r['medyan_makas']:+.1%})")
    print(f"  taban alti payi : {r['taban_alti']:.0%}  (platform orani < 1/p_est"
          " — bu ayaklar canlida atlanirdi)")
    for market, g in r["by_market"].items():
        print(f"    {market:8s}: {g['n']:3d} ayak | makas {g['ort_makas']:+.1%} "
              f"| taban alti {g['taban_alti']:.0%}")
    for source, g in r["by_source"].items():
        print(f"    kaynak {source:7s}: {g['n']:3d} ayak | makas "
              f"{g['ort_makas']:+.1%}")
    if r["by_band"]:
        print("  oran bandi kirilimi (karar bant bazli verilir, toptan degil):")
        for band, g in r["by_band"].items():
            print(f"    {band:10s}: {g['n']:3d} ayak | makas {g['ort_makas']:+.1%} "
                  f"| taban alti {g['taban_alti']:.0%}")
    if r["mbs_dagilimi"]:
        print(f"  MBS dagilimi: {r['mbs_dagilimi']}"
              + (f" | tekli akista MBS engeli: {r['tekli_mbs_engel']:.0%}"
                 if r["tekli_mbs_engel"] is not None else ""))
    if r.get("tekli_huni") is not None:
        print(f"  BIRLESIK HUNI (tekli): olculen akisin %{r['tekli_huni'] * 100:.0f}'i "
              "Nesine'de oynanabilir (taban + MBS + yeniden kalibre pay)")
    ex = execution_report(conn)
    if ex["n"]:
        print(f"\n  Canli islem gunlugu: {ex['n']} kayit | iptal orani "
              f"{ex['iptal_orani']:.0%} | ort. kayma {ex['ort_kayma']:+.1%}"
              + (f" | iptallerde {ex['iptal_ort_kayma']:+.1%}"
                 if ex["iptal_ort_kayma"] is not None else ""))
    print("  " + karar_baglami(ascii_only=True))
