"""Butce simulasyonu (Faz 2): kasa senaryolari icin ay sonu kar/zarar dagilimi.

Veri kaynagi: 2022-25 TARIHSEL (PRE-CLOSING) oranlarla kosulan ROI
backtestinin URETIM KAPILARINDAN gecirilmis akisi. (Fiyat evreni
2026-08-18'de olculdu: football-data'nin C EKSIZ setidir, kapanis DEGIL —
ext_odds.py docstring'i.) roi_results.csv sunucuya gitmedigi icin (deploy data/'yi
haric tutar) akis kucuk bir CSV olarak pakete damitilir:
odds_sim/backtest_stream.csv (distill() ile uretilir/yenilenir).

Iki durustluk ilkesi:
- Sonuclar model olasiligiyla degil GERCEKLESEN mac sonuclariyla (won)
  simule edilir — modelin kendi iyimserligi devreden cikar.
- Ayak basina %1 slippage (settle.SLIP_RATE) kazanan oranlara uygulanir.

Bilinen sinirlar (raporlarken soyle): aylik ayak sayisi backtest akisinin
UST siniridir — pencere tavani, mac basina tek kupon gibi uretim kisitlari
simule edilmez; korner/IY akisi kapsam disi; ayni gun/lig korelasyonu ihmal
edilir (gercek varyans bir miktar daha yuksektir). P(ay zarar) pozitif
kenarla bile ~%40'tir — kasa buyutmek olasiligi degil kapsami degistirir.
"""

import calendar
from datetime import datetime, timedelta, timezone
from pathlib import Path

from typing import Any

import numpy as np
import pandas as pd

from . import bankroll
from .settle import SLIP_RATE
from .value import ACTIVE_LEAGUES, _tradeable

STREAM_PATH = Path(__file__).resolve().parent / "backtest_stream.csv"
# Kasa merdiveni: 4k ilk bahis esigi, 16k ~%95 kapsam (README, butce Faz 1;
# yuzdeler 1.229 ayakli uretim-esdegeri akisla — aktif lig + mac basina
# tek secim, v1.6.6)
LADDER = (4000, 6000, 8000, 10000, 12000, 16000)
N_SIMS = 10_000


def distill(roi_csv: Path, out_csv: Path = STREAM_PATH) -> int:
    """roi_results.csv'den uretim kapili akisi damitir; ayak sayisini dondurur.

    stake_kelly ceyrek Kelly'dir (tavan %2.5) — uretim Kelly/8'i tam yarisi.
    Ayni donem birden fazla kosulmus olabilir (backtest-roi CSV'ye ekler);
    tekillestirme bu yuzden zorunlu.

    Akis AKTIF liglerle sinirlidir: backtest CSV'sinde aday ligler de var
    (D1/N1/P1/G1) ama uretimde oynanmazlar; simulasyona girmeleri hacmi ve
    riski sisirir (2. bagimsiz degerlendirici bulgusu — 1468 ayagin 129'u
    aday liglerdendi). Kimlik kolonlari (league/market/outcome) audit icin
    korunur; match_id kaynak CSV'de varsa tasinir (eski surumlerde yok).

    Mac basina TEK secim (3. dis inceleme): canli kupon havuzu ayni mactan
    yalnizca EV-max secimi oynar (coupon._pool); simulasyon da ayni kurala
    uyar — match_id kolonu varsa akis tekillestirilir (1339 -> 1229 ayak).
    """
    df = pd.read_csv(roi_csv)
    df = df[df["devig"] == "shin"]
    df = df[df["league"].isin(ACTIVE_LEAGUES)]
    df = df.drop_duplicates(["league", "date", "market", "outcome", "price", "p_est"])
    df = df[df["ev"] <= 0.15 + 1e-12]
    ok = df.apply(lambda r: _tradeable(r["league"], r["market"],
                                       r["price"], r["ev"]), axis=1)
    g = df[ok].copy()
    if "match_id" in g.columns and g["match_id"].notna().all():
        from .roi import single_pick_per_match
        g = single_pick_per_match(g)
    g["kelly8"] = g["stake_kelly"] / 2.0
    g["date"] = g["date"].astype(str).str[:10]
    g["month"] = g["date"].str[:7]
    # tarih kolonu 5. hakem turu icin: mac gunu blok cekilisi (korelasyon)
    cols = ["month", "date", "league", "market", "outcome",
            "kelly8", "price", "won"]
    if "match_id" in g.columns:
        cols.append("match_id")
    out = g[cols].reset_index(drop=True)
    out.to_csv(out_csv, index=False)
    return len(out)


def load_stream(path: Path = STREAM_PATH) -> pd.DataFrame:
    if not Path(path).exists():
        raise FileNotFoundError(
            f"Akis dosyasi yok: {path} — backtest-roi kosup "
            "'butce-sim --yenile' ile damitin.")
    return pd.read_csv(path)


def stream_summary(stream: pd.DataFrame) -> dict:
    """Simulasyon akisinin KUNYESI — panelin kaynak notunun tek kaynagi.

    v1 bu sayilari caption'a ELLE yaziyordu ("1.229 ayak / 21 ay ... aktif 6
    lig"); akis yenilendiginde (butce-sim --yenile) metin sessizce bayatlardi.
    Simulasyonun neyi ornekledigi bir DURUSTLUK bilgisidir: market bilesimi
    (bu akista agirlik alt/ust'te) ve lig dagilimi, cikan olasiliklarin hangi
    evrene ait oldugunu soyler.

    Tum sayaclar Python int, adlar str (numpy skalarlari JSON'a serilesmez).
    """
    if stream.empty:
        return {"ayak": 0, "ay": 0, "gun": 0, "ligler": [],
                "lig_dagilimi": [], "market_dagilimi": [],
                "pencere_bas": None, "pencere_son": None}
    lig = stream["league"].value_counts()
    mkt = stream["market"].value_counts()
    return {
        "ayak": int(len(stream)),
        "ay": int(stream["month"].nunique()),
        "gun": int(stream["date"].nunique()),
        "ligler": sorted(str(v) for v in stream["league"].unique()),
        "lig_dagilimi": [{"ad": str(k), "n": int(v)} for k, v in lig.items()],
        "market_dagilimi": [{"ad": str(k), "n": int(v)} for k, v in mkt.items()],
        "pencere_bas": str(stream["date"].min()),
        "pencere_son": str(stream["date"].max()),
    }


def _playable_pool(stream: pd.DataFrame, bank: float,
                   min_stake: float = bankroll.MIN_STAKE_TL,
                   max_stake: float | None = None):
    """Kasada oynanabilir (payi minimuma yeten) ayak havuzu.

    Donus: (bahis tutarlari, ayak basina K/Z, ayak/ay, kapsam, satir indisleri).
    K/Z gercek `won` sonucuyla, kazanan getiri slippage'li oran uzerinden;
    max limiti varsa tutar asagi kirpilir (Kelly alti serbest, ustu yasak).
    """
    k8 = stream["kelly8"].to_numpy(dtype=float)
    price = stream["price"].to_numpy(dtype=float)
    won = stream["won"].astype(bool).to_numpy()
    slip = np.maximum(1.01, price * (1 - SLIP_RATE))
    n_months = max(1, stream["month"].nunique())
    raw = k8 * bank
    ok = raw >= min_stake
    stakes = raw[ok]
    if max_stake is not None and max_stake > 0:
        stakes = np.minimum(stakes, max_stake)
    stakes = (stakes // bankroll.ROUND_TL) * bankroll.ROUND_TL
    keep = stakes >= min_stake  # celiskili max<min konfig korumasi
    idx = np.flatnonzero(ok)[keep]
    stakes = stakes[keep]
    pnl = np.where(won[idx], stakes * (slip[idx] - 1), -stakes)
    return stakes, pnl, len(idx) / n_months, len(idx) / len(k8), idx


def simulate(stream: pd.DataFrame, bankrolls, n_sims: int = N_SIMS,
             seed: int = 7, min_stake: float = bankroll.MIN_STAKE_TL,
             max_stake: float | None = None) -> tuple[pd.DataFrame, dict]:
    """Her kasa icin ay sonu K/Z dagilimini simule eder (IID cekilis).

    Donus: (senaryo tablosu, {kasa: ay sonu K/Z ornekleri}). Ay = akistan
    ayda-ortalama-ayak kadar geri koymali cekilis; sonuc gercek `won`,
    getiri slippage'li oran uzerinden. Ayni gun korelasyonu icin
    simulate_matchdays ile karsilastir.
    """
    rng = np.random.default_rng(seed)
    rows, sims_by_bank = [], {}
    for bank in bankrolls:
        stakes, pnl, per_month, coverage, _ = _playable_pool(
            stream, bank, min_stake, max_stake)
        row = {"kasa": float(bank), "kapsam": coverage, "ayak_ay": per_month}
        if len(pnl) < 5:  # akis yok denecek kadar az — dagilim anlamsiz
            rows.append(row | {"ort_bahis": np.nan, "p_zarar": np.nan,
                               "p5": np.nan, "medyan": np.nan, "p95": np.nan})
            continue
        n_bet = max(1, int(round(per_month)))
        idx = rng.integers(0, len(pnl), size=(n_sims, n_bet))
        sims = pnl[idx].sum(axis=1)
        sims_by_bank[float(bank)] = sims
        rows.append(row | {
            "ort_bahis": float(stakes.mean()),
            "p_zarar": float((sims < 0).mean()),
            "p5": float(np.percentile(sims, 5)),
            "medyan": float(np.percentile(sims, 50)),
            "p95": float(np.percentile(sims, 95)),
        })
    return pd.DataFrame(rows), sims_by_bank


HORIZON_MONTHS = 12   # MDD / su alti yolunun uzunlugu; panel BASLIKTA yazar
                      # ("MDD (12 ay, blok)") ve sayiyi buradan okur — su alti
                      # P95'i bu pencereye DAYANIR (olculdu: 11,3-12,1 ay),
                      # yani ufuk gorunmezse metrik oldugundan kucuk sanilir.


def simulate_matchdays(stream: pd.DataFrame, bankrolls, n_sims: int = N_SIMS,
                       seed: int = 7, min_stake: float = bankroll.MIN_STAKE_TL,
                       max_stake: float | None = None,
                       horizon_months: int = HORIZON_MONTHS) -> pd.DataFrame:
    """Mac gunu BLOK cekilisi (5. hakem turu): ayni gunun ayaklari birlikte
    cekilir — ayni gun/lig korelasyonu dogal yoldan simulasyona girer.
    IID'ye gore P5 daha derin cikar; gercekci kuyruk olcusu budur.

    Ek metrik (12 aylik yol): maksimum dusus (MDD) ve "su alti suresi" —
    kasa zirvesinin altinda gecirilen en uzun sure (ay cinsinden).
    """
    rng = np.random.default_rng(seed)
    rows = []
    n_months = max(1, stream["month"].nunique())
    dates_all = stream["date"].to_numpy()
    for bank in bankrolls:
        _, pnl, per_month, coverage, idx = _playable_pool(
            stream, bank, min_stake, max_stake)
        row = {"kasa": float(bank), "kapsam": coverage, "ayak_ay": per_month}
        if len(pnl) < 5:
            rows.append(row | {"p_zarar": np.nan, "p5": np.nan, "medyan": np.nan,
                               "p95": np.nan, "mdd_medyan": np.nan,
                               "sualti_medyan_ay": np.nan, "sualti_p95_ay": np.nan})
            continue
        day_pnl = (pd.DataFrame({"d": dates_all[idx], "pnl": pnl})
                   .groupby("d")["pnl"].sum().to_numpy())
        days_per_month = max(1.0, len(day_pnl) / n_months)
        n_day = max(1, int(round(days_per_month)))
        di = rng.integers(0, len(day_pnl), size=(n_sims, n_day))
        sims = day_pnl[di].sum(axis=1)
        # 12 aylik ardisik yol: MDD ve su alti suresi
        D = n_day * horizon_months
        path = day_pnl[rng.integers(0, len(day_pnl), size=(n_sims, D))]
        eq = np.cumsum(path, axis=1)
        # tepe, baslangic sermayesini (0 noktasi) da icerir: ilk gun(ler)in
        # kaybi da drawdown'dur (3. dis inceleme duzeltmesi; bu akista etki
        # ihmal edilebilir olculdu ama formul hatasiydi)
        peak = np.maximum(np.maximum.accumulate(eq, axis=1), 0.0)
        dd = eq - peak
        under = (dd < -1e-9)
        best = np.zeros(n_sims)
        cur = np.zeros(n_sims)
        for j in range(D):  # satir-vektorel ardisik kosu sayaci
            cur = (cur + 1) * under[:, j]
            best = np.maximum(best, cur)
        rows.append(row | {
            "p_zarar": float((sims < 0).mean()),
            "p5": float(np.percentile(sims, 5)),
            "medyan": float(np.percentile(sims, 50)),
            "p95": float(np.percentile(sims, 95)),
            "mdd_medyan": float(np.median(dd.min(axis=1))),
            "sualti_medyan_ay": float(np.median(best) / days_per_month),
            "sualti_p95_ay": float(np.percentile(best, 95) / days_per_month),
        })
    return pd.DataFrame(rows)


def month_status(conn, now: datetime | None = None, bank: float = 0.0,
                 tz=None) -> dict:
    """Icinde bulunulan (YEREL) ayin TL defteri — yalnizca kasa katmanli
    kuponlar (stake_tl NULL olmayan; 0 = min alti "atlanirdi" ayri sayilir).

    Kupon, olusturuldugu aya yazilir (kagit defter gorunumu). Zaman
    damgalari UTC saklanir, ay siniri yerel saatle cizilir (app ilkesi).
    skipped_pnl (5. hakem turu, firsat maliyeti): min filtresine takilan
    SONUCLANMIS kuponlarin sanal K/Z'si — "limit olmasaydi" tutari
    pay x mevcut kasa yaklasiklamasiyla, slippage'li getiriler uzerinden.

    ACIK MARUZIYET (open_n/open_n_all/open_risk) AY COHORT'UNDAN BAGIMSIZDIR
    (Codex RISK-02, 2026-08-08): onceki ayda acilan kupon ay dondugunde
    gorunmez oluyordu — 13 acik kupon / 435 TL riskli defterde Butce sayfasi
    0 gosterebiliyordu. Acik risk gecmis defter degil SU ANKI durumdur;
    ay defteri (won/lost/pnl/skipped) created_at cohort'unda kalir.
    open_n yalniz TL'li (stake_tl > 0) kuponlari sayar (projeksiyon bunlari
    cekilise katar); open_n_all kasa-katmansizlar dahil TUM acik kuponlardir
    (Kuponlarim sayfasiyla ayni sayi).
    """
    now = now or datetime.now(timezone.utc)
    # tz=None: surecin yerel dilimi (sunucuda Istanbul). Acik parametre
    # I-04 icin eklendi: ay siniri testlerde makine dilimine bagli kalmasin
    local = now.astimezone(tz)
    start_local = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    start_utc = start_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # yarim-acik aralik [ay basi, sonraki ay basi): ust sinir olmadan gecmis
    # ay sorgusu sonraki aylarin kuponlarini da sayiyordu (O-07); cari ay
    # kullaniminda davranis ayni (gelecek kupon olamaz), sozlesme netlesti
    end_utc = ((start_local + timedelta(days=32)).replace(day=1)
               .astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    rows = conn.execute(
        """SELECT id, status, total_price, stake_tl, stake_share FROM coupons
           WHERE created_at >= ? AND created_at < ? AND stake_tl IS NOT NULL""",
        (start_utc, end_utc)).fetchall()
    # void ayak oran 1.00 sayilir (settle.report ile ayni kural): kazanan
    # kuponun odemesi void-haric etkin carpimdan okunur
    slip_totals: dict[int, float] = {}
    eff_totals: dict[int, float] = {}
    for cid, price, res in conn.execute(
            """SELECT l.coupon_id, l.price, l.result FROM coupon_legs l
               JOIN coupons c ON c.id = l.coupon_id
               WHERE c.created_at >= ? AND c.created_at < ?
                     AND c.stake_tl IS NOT NULL""",
            (start_utc, end_utc)):
        if res == "void":
            continue
        slipped = max(1.01, price * (1 - SLIP_RATE))
        slip_totals[cid] = slip_totals.get(cid, 1.0) * slipped
        eff_totals[cid] = eff_totals.get(cid, 1.0) * price
    # skipped_settled: 'skipped' ACIK min-alti kuponlari da sayar (satir
    # ~269), oysa skipped_pnl YALNIZ sonuclanmislardan birikir — panel
    # "5 kupon · sanal K/Z +120 TL" derken iki farkli populasyonu tek cumlede
    # birlestiriyordu. Sanal K/Z'nin paydasi artik ayri raporlanir.
    # Karisik degerli rapor sozlugu (str | int | float): acik anotasyon
    # olmadan mypy `object` cikarir ve += satirlarini hata sayar (H4 kalibi).
    out: dict[str, Any] = {"month": local.strftime("%Y-%m"), "won": 0, "lost": 0, "void": 0,
           "open_n": 0, "open_n_all": 0, "open_risk": 0.0, "skipped": 0,
           "skipped_settled": 0,
           "staked": 0.0, "pnl": 0.0, "pnl_slip": 0.0, "skipped_pnl": 0.0}
    # acik maruziyet: cohort filtresi YOK (docstring'deki RISK-02 karari)
    for (stake,) in conn.execute(
            "SELECT stake_tl FROM coupons WHERE status = 'open'"):
        out["open_n_all"] += 1
        if stake is not None and stake > 0:
            out["open_n"] += 1
            out["open_risk"] += stake
    for cid, status, total_price, stake_tl, stake_share in rows:
        if status == "open":
            if stake_tl <= 0:   # min alti sayimi eski davranisla ayni kalir
                out["skipped"] += 1
            continue  # acik maruziyet yukarida cohort'suz sayildi
        if stake_tl <= 0:
            out["skipped"] += 1
            if status in ("won", "lost"):
                out["skipped_settled"] += 1
            if bank > 0 and stake_share and status in ("won", "lost"):
                sanal = stake_share * bank
                out["skipped_pnl"] += (
                    sanal * (slip_totals.get(cid, total_price) - 1)
                    if status == "won" else -sanal)
            continue
        if status == "void":
            out["void"] += 1          # pay iade — K/Z'ye girmez
        elif status in ("won", "lost"):
            out[status] += 1
            out["staked"] += stake_tl
            if status == "won":
                pay = eff_totals.get(cid, total_price)
                out["pnl"] += stake_tl * (pay - 1)
                out["pnl_slip"] += stake_tl * (slip_totals.get(cid, pay) - 1)
            else:
                out["pnl"] -= stake_tl
                out["pnl_slip"] -= stake_tl
    days = calendar.monthrange(local.year, local.month)[1]
    out["remaining_frac"] = max(0.0, (days - local.day) / days)
    return out


def simulate_month_close(stream: pd.DataFrame, bank: float, status: dict,
                         n_sims: int = N_SIMS, seed: int = 7,
                         min_stake: float = bankroll.MIN_STAKE_TL,
                         max_stake: float | None = None) -> dict:
    """Su andan ay sonuna: P(ayi ekside bitirme) ve ay sonu K/Z banti.

    Sonuclanan K/Z sabittir; acik kuponlar + kalan gunlerin akisi tarihsel
    havuzdan cekilir. Acik kuponlarin yalnizca SAYISI kullanilir (kimligi
    degil) — model olasiligi devreye girmez, durustluk ilkesi korunur.
    """
    rng = np.random.default_rng(seed)
    _, pnl, per_month, _, _ = _playable_pool(stream, bank, min_stake, max_stake)
    n_rem = int(round(status["open_n"] + per_month * status["remaining_frac"]))
    base = float(status["pnl"])
    if len(pnl) < 5 or n_rem <= 0:
        # havuz yok (akis kapali) ya da ay bitti: kalan cekilis yapilamaz
        sims = np.full(n_sims, base)
        n_rem = 0
    else:
        idx = rng.integers(0, len(pnl), size=(n_sims, n_rem))
        sims = base + pnl[idx].sum(axis=1)
    return {"p_zarar": float((sims < 0).mean()),
            "p5": float(np.percentile(sims, 5)),
            "medyan": float(np.percentile(sims, 50)),
            "p95": float(np.percentile(sims, 95)),
            "n_kalan": n_rem}


def scenario_slice(table: pd.DataFrame, sims_by_bank: dict, view_bank):
    """Senaryo gorunumunun TEK anahtar sozlesmesi (Codex UI-02).

    Histogram verisi gercek kasadan, P5/medyan/P95 cizgileri senaryo
    kasasindan geliyordu — tek grafikte iki farkli dagilim birlesiyordu.
    Satir ve simulasyon orneklemi BURADAN, ayni anahtarla secilir; biri
    eksikse ikisi de None doner (yarim gorunum cizilmez).
    """
    try:
        key = float(view_bank)
    except (TypeError, ValueError):
        return None, None
    if key <= 0:
        return None, None
    cur = table[table["kasa"] == key]
    sims = sims_by_bank.get(key)
    if cur.empty or sims is None:
        return None, None
    return cur.iloc[0], sims


# "Akis kapsami" KPI'sinin bugun kullandigi cizgi (app.py: kapsam >= 0.9 ->
# sb-ok). Senaryo tablosundaki durum etiketi AYNI cizgiyi okur; panelde
# kopyalanmaz ki ikisi ayrisamasin.
FLOW_COVERAGE_LINE = 0.90


def flow_status(kasa: float, kapsam, esik: float) -> tuple[str, str]:
    """Senaryo satirinin durum etiketi: (metin, cip turu).

    YENI BIR YARGI URETMEZ — olculen kapsami YAZILI esiklerle karsilastirir.
    Referanstaki "Konforlu" / "Güçlü" etiketleri ALINMADI: guvenlik ima
    ederler, sistemin olctugu hicbir seye dayanmazlar ve kasa buyudukce
    zarar olasiligi dusse de sifirlanmaz (DESIGN.md §13 — garanti dili yok).
    """
    if float(kasa) < float(esik):
        return ("Akış kapalı", "bad")
    if kapsam is None or kapsam != kapsam:      # NaN
        return ("", "muted")
    if float(kapsam) < FLOW_COVERAGE_LINE:
        return ("Dar akış", "warn")
    return ("Geniş akış", "muted")


def scenario_banks(current: float = 0.0) -> list[float]:
    """Merdiven + (varsa) mevcut kasa, sirali ve tekil."""
    # set(LADDER) set[int] cikar ve float eklemek mypy'de hata; davranis
    # AYNI (merdiven int, mevcut kasa float — sorted karisik listeyi verir).
    banks: set[float | int] = set()
    banks.update(LADDER)
    if current and current > 0:
        banks.add(float(current))
    return sorted(banks)


def print_table(table: pd.DataFrame, current: float = 0.0) -> None:
    print("\n=== Butce simulasyonu — kasa senaryolari ===")
    print("(2022-25 kapili backtest akisi, gerceklesen sonuclar, "
          f"slippage -%{SLIP_RATE * 100:.0f}/ayak dahil; ayak/ay ust sinirdir)")
    print(f"  {'kasa':>7s} {'kapsam':>7s} {'ayak/ay':>8s} {'ort.bahis':>9s} "
          f"{'P(ay zarar)':>11s} {'P5':>9s} {'medyan':>8s} {'P95':>9s}")
    for r in table.itertuples():
        tag = "  <- mevcut kasa" if current and r.kasa == current else ""
        if pd.isna(r.p_zarar):
            print(f"  {r.kasa:7,.0f} {r.kapsam:7.0%} {r.ayak_ay:8.1f}  "
                  f"akis yok denecek kadar az (50 TL alti){tag}")
            continue
        print(f"  {r.kasa:7,.0f} {r.kapsam:7.0%} {r.ayak_ay:8.1f} "
              f"{r.ort_bahis:8.0f}TL {r.p_zarar:11.0%} {r.p5:8.0f}TL "
              f"{r.medyan:7.0f}TL {r.p95:8.0f}TL{tag}")
    print("  Not: P(ay zarar) pozitif kenarla bile ~%40'tir; kasa buyutmek "
          "olasiligi degil kapsami/banti degistirir.")


def print_matchday_table(table: pd.DataFrame, current: float = 0.0) -> None:
    print("\n=== Blok cekilis (mac gunu) — korelasyon dahil, 12 aylik yol ===")
    print("(ayni gunun ayaklari birlikte cekilir; IID'ye gore kuyruk daha "
          "derindir — gercekci P5 budur)")
    print(f"  {'kasa':>7s} {'P(ay zarar)':>11s} {'P5':>9s} {'medyan':>8s} "
          f"{'P95':>9s} {'MDD med':>9s} {'sualti med':>10s} {'sualti P95':>10s}")
    for r in table.itertuples():
        tag = "  <- mevcut kasa" if current and r.kasa == current else ""
        if pd.isna(r.p_zarar):
            print(f"  {r.kasa:7,.0f}  akis yok denecek kadar az{tag}")
            continue
        print(f"  {r.kasa:7,.0f} {r.p_zarar:11.0%} {r.p5:8.0f}TL "
              f"{r.medyan:7.0f}TL {r.p95:8.0f}TL {r.mdd_medyan:8.0f}TL "
              f"{r.sualti_medyan_ay:9.1f}ay {r.sualti_p95_ay:9.1f}ay{tag}")
