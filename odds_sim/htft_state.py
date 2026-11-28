"""HTFT-State v1: devre skoruna KOSULLU ikinci yari modeli (ARASTIRMA).

BU MODUL BAHIS AKISINDA KULLANILMAZ. Ici bos bir uyari degil, olcum:
`odds` tablosunda `ht_ft` marketi 0 satirdir, yani bu markette EV/ROI/CLV
OLCULEMEZ. Modulun hedefi yalnizca PANELDE gosterilen 9 sinif olasiligini
durustlestirmektir.

BUTCE ARTIK BAGLAYICI KISIT DEGIL — VE HIC BIR ZAMAN ASIL KAPI DEGILDI
(2026-08-25 sinavi). Bu satirlar uzun sure "The Odds API butcesiyle
toplanamaz" diyordu; tavan 2026-08-24'te 20.000'e cikti (tuketim ~44/gun),
yani o cumle bayatladi. AMA cumleyi duzeltirken "o halde fiyat cekelim"
sonucu CIKMAZ: fiili kapi `value._tradeable`'in catch-all dalidir
("btts ve digerleri: ROI kaniti yok") ve ilke `log-loss basarisi ekonomik
kanit DEGILDIR". Nitekim `ht_1x2` 2026-08-08'de, IY 1X2 modeli 10 ligin
10'unda frekans tabanini GECTIGI HALDE TRADEABLE'dan cikarildi.

KORNER EMSALI BU MARKETE ANALOG DEGIL (olculdu): korner 2026-08-18'de
yasagin disina cikarken ZATEN kabul kapisindaydi (lig kumesi + kalibrasyon
kaniti + fiyat tavani); ht_ft'nin bu ucunden yalniz kalibrasyon kaniti var.
Ustelik emsalin SONUCU da aleyhtedir: korner akisi 7 gunde 0 aday uretti ve
bloker `MIN_BOOKMAKERS=3` idi — ht_ft 9 sonucludur ve `_market_consensus`
bir buroyu ancak TUM sonuclari fiyatlamissa sayar, yani sart daha SIKI.

EN SERT ENGEL ARITMETIKTIR: `KELLY_CAP/8 + bankroll.MIN_STAKE_TL + MAX_EV`
ucluesu ORTUK bir fiyat tavani tanimlar (10.000 TL kasada ~4,75), cunku
oynanabilirlik `EV >= 0,04*(fiyat-1)` ister. Olculen ht_ft adil fiyat
medyani 11,6-13,9 ve seciminlerin yalnizca ~%12'si 4,75'in altinda
(kornerin medyani 2,00, yani pencerenin ICINDE). Yani fiyat cekilse BILE
kanit defterine ~0 ayak duser.
FIYATIN COZMEDIGI KOD BLOKORLERI: ht_ft icin cekim yolu yok (`fetch_ht`
ht_1x2 ceker), `value._canonical_outcomes` ht_ft dali TASIMAZ (None ->
fail-closed), `value_picks` model JOIN'i `+htft-*` soy etiketlerini
(c1 de c1e de) gormez,
`_tradeable` False. Kredi harcamadan once yapilacak TEK sey 1 kredilik bir
sondadir (saglayici ht_ft sunuyor mu, 9 sonucun kacini kac buro fiyatliyor);
gecerse bile dogru cerceve akisa baglamak degil, `_tradeable` False
birakilarak GOLGE OLCUMDUR.
Protokol: raporlar/htft_state_f2_protokol_2026-07-29.md (DONDURULDU).

Sorun (olculdu, 2026-07-29, 5.612 test maci): halves.py'nin sabit payli
BAGIMSIZ yarilar varsayimi geri donus siniflarini azimsiyor —
2/1 gercek %2,82 / tahmin %2,21 (-%22), 1/2 gercek %2,67 / tahmin %1,75
(-%34). Ayirt etme VAR (en emin %10'da 2/1 %4,80 gercelesiyor), yani sorun
sinyal yoklugu degil kalibrasyon.

Cozum: ikinci yari orani devre skoruna koşullanir. Takim i'nin devredeki
gol farki d_i (kendi lehine pozitif), devredeki toplam gol s:

    lambda2H_i = (1-rho) * lambda_i * exp(b_lead*d_i + b_open*|d_i| + b_tot*s)

  b_lead < 0 beklenir — onde olan takim geri cekilir
  b_open > 0 beklenir — fark acildikca mac acilir, iki taraf da cok atar
  b_tot        — acik gecen devrenin ikinci yariya tasinmasi

Katsayilar EGITIM penceresinde ayri bir Poisson olabilirligiyle kestirilir;
Dixon-Coles fitine DOKUNULMAZ (A0 aynen korunur, uzerine katman eklenir).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import gammaln

from .halves import HALF_GOALS, IYMS_OUTCOMES, _half_grid, _SIGN

# --- DONDURULMUS spesifikasyonlar (protokol §3) ---
SPECS: dict[str, tuple[str, ...]] = {
    "C1": ("lead",),
    "C2": ("lead", "open"),
    "C3": ("lead", "open", "tot"),
}
PLACEBO_SEED = 2026_07_29
MIN_FIT_MATCHES = 200      # halves.MIN_HT_MATCHES ile ayni ruh

# --- CANLI yapilandirma ---------------------------------------------------
# C1 secildi: F2 sinavinda (2026-07-29) uc aday da gecti, protokolun
# parsimoni kurali en az parametreliyi secti. C2 AYRI bir dissal gecerlilik
# sinavinda denendi ve KALDI — F2'deki -0,0006'lik ustunlugu, sinava hic
# girmemis dort ligde (D1/N1/P1/G1) -0,0001'e dustu.
# Raporlar: raporlar/htft_state_f2_sonuc_2026-07-29.md +
#           raporlar/htft_c1_c2_sonuc_2026-07-29.md
LIVE_SPEC = "C1"

# ht_ft satirlari AYRI model etiketi tasir: uretici degisti (A0 -> C1) ve
# eski tahminlerle karismamali (model.label_for'un harman agirligini etikete
# gomme disiplininin aynisi). ht_1x2 DEGISMEDI — predict_htft'in dondurdugu
# 'ht' sozlugu A0'inkiyle birebir ayni (test_a0_esdegerligi).
def label_for(base_label: str) -> str:
    return f"{base_label}+htft-{LIVE_SPEC.lower()}"


def label_for_egri(base_label: str) -> str:
    """`+htft-c1e` — oran-egrisi karisimli ht_ft etiketi (2026-08-30).

    TEK KAYNAK: predict yazarken, panel okurken (v1 + v2 mac detayi)
    ayni fonksiyonu kullanir. Ilk yazimda '+\"e\"' predict'te satir ici
    kurulmustu ve iki OKUYUCU da c1e'yi bilmiyordu — tarayici dogrulamasi
    yakaladi: ilk c1e predict'inden sonra mac detayinin IY/MS karti
    'tahmin yok' gosterecekti."""
    return label_for(base_label) + "e"


_LIVE_STATE: dict[str, object] = {}


def fit_live_state(conn, spec_kod: str = LIVE_SPEC):
    """Canli 2Y durum modeli: TUM liglerin HAVUZUNDA fit (surec basina bir kez).

    Havuz SART: lig bazli fit yetersizdi — E0'in tek penceresinde
    beta = -0,0240 +/- 0,0174 ve %90 araligi sifiri iceriyordu. Havuzda
    beta = -0,0529 +/- 0,0077. Sinav da havuzlu yapilandirmayi olctu;
    uretimde lig bazli fite dusmek SINANMAMIS bir yapilandirma olurdu.

    Yeterli veri yoksa None doner ve cagiran taraf A0'a duser (graceful
    degradation — xg_model'deki w=0 ile ayni ruh)."""
    from . import backtest, halves
    from .model import DixonColes, get_xi

    if spec_kod in _LIVE_STATE:
        return _LIVE_STATE[spec_kod]

    ligler = [r[0] for r in conn.execute(
        "SELECT DISTINCT league FROM matches WHERE htr IS NOT NULL ORDER BY league")]
    havuz = []
    for lg in ligler:
        ht = halves.load_ht_data(conn, lg)
        if len(ht) < MIN_FIT_MATCHES:
            continue
        goals = backtest.load_league(conn, lg)
        if len(goals) < 200:
            continue
        m = DixonColes(xi=get_xi(lg)).fit(goals)
        rho = halves.half_share(ht)
        att = np.array([m._rating(t)[0] for t in ht["home_team"]])
        deff = np.array([m._rating(t)[1] for t in ht["away_team"]])
        att_a = np.array([m._rating(t)[0] for t in ht["away_team"]])
        def_h = np.array([m._rating(t)[1] for t in ht["home_team"]])
        d = ht.copy()
        d["_bh"] = (1 - rho) * np.exp(m.mu + m.home_adv + att + deff)
        d["_ba"] = (1 - rho) * np.exp(m.mu + att_a + def_h)
        havuz.append(d)

    if not havuz:
        _LIVE_STATE[spec_kod] = None
        return None
    hv = pd.concat(havuz, ignore_index=True)
    if len(hv) < MIN_FIT_MATCHES:
        _LIVE_STATE[spec_kod] = None
        return None
    st = SecondHalfState(SPECS[spec_kod]).fit_base(
        hv, hv["_bh"].to_numpy(), hv["_ba"].to_numpy())
    _LIVE_STATE[spec_kod] = st
    return st


def state_features(d: np.ndarray, s: np.ndarray,
                   spec: tuple[str, ...]) -> np.ndarray:
    """Devre durumundan (d: kendi lehine gol farki, s: toplam gol) tasarim
    matrisi. Sutun sirasi spec ile ayni."""
    kolon = []
    for ad in spec:
        if ad == "lead":
            kolon.append(d)
        elif ad == "open":
            kolon.append(np.abs(d))
        elif ad == "tot":
            kolon.append(s)
        else:
            raise ValueError(f"bilinmeyen kovaryat: {ad}")
    return np.column_stack(kolon) if kolon else np.zeros((len(d), 0))


class SecondHalfState:
    """Devre durumuna kosullu 2Y oran carpani (Poisson MLE)."""

    def __init__(self, spec: tuple[str, ...]):
        self.spec = spec
        self.beta: np.ndarray | None = None
        self.n_fit = 0

    def fit(self, df: pd.DataFrame, lam_h: np.ndarray, lam_a: np.ndarray,
            rho: float) -> "SecondHalfState":
        """Tek lig kolayligi: base = (1-rho)*lambda hesaplayip fit_base'e verir."""
        return self.fit_base(df, (1 - rho) * lam_h, (1 - rho) * lam_a)

    def fit_base(self, df: pd.DataFrame, base_h: np.ndarray,
                 base_a: np.ndarray) -> "SecondHalfState":
        """Cekirdek fit. base_h/base_a: satir basina 2Y TABAN beklentisi
        ((1-rho)*lambda). Ayri parametre olmasi HAVUZLU fit icindir: beta alti
        ligin havuzunda ortak kestirilir ama rho ve lambda LIG BAZLI kalir
        (protokol §2 duzeltmesi, 2026-07-29)."""
        hthg = df["hthg"].to_numpy(dtype=float)
        htag = df["htag"].to_numpy(dtype=float)
        # Plaseboda (shuffle_states) devre skoru KARISTIRILMIS ama 2Y golleri
        # macin KENDISINDEN gelir: kovaryat sahte, sonuc gercek. Bu yuzden
        # onceden hesaplanmis g2h/g2a kolonlari varsa onlar kullanilir —
        # aksi halde karistirmadan sonra fthg-hthg negatife duser ve
        # satirlar elenip plasebo yapay olarak bozulurdu.
        if "g2h" in df.columns and "g2a" in df.columns:
            g2h = df["g2h"].to_numpy(dtype=float)
            g2a = df["g2a"].to_numpy(dtype=float)
        else:
            g2h = df["fthg"].to_numpy(dtype=float) - hthg
            g2a = df["ftag"].to_numpy(dtype=float) - htag
        # negatif 2Y golu olamaz; bozuk satir varsa elenir
        ok = (g2h >= 0) & (g2a >= 0) & np.isfinite(base_h) & np.isfinite(base_a) \
            & (base_h > 0) & (base_a > 0)
        hthg, htag, g2h, g2a = hthg[ok], htag[ok], g2h[ok], g2a[ok]
        base_h = np.asarray(base_h, dtype=float)[ok]
        base_a = np.asarray(base_a, dtype=float)[ok]
        self.n_fit = int(ok.sum())

        d = hthg - htag                     # ev sahibinin lehine fark
        s = hthg + htag
        xh = state_features(d, s, self.spec)
        xa = state_features(-d, s, self.spec)
        k = len(self.spec)

        def nll(b):
            lh = base_h * np.exp(xh @ b)
            la = base_a * np.exp(xa @ b)
            # Poisson log-olabilirlik (gammaln sabit, yine de tam yazilir)
            ll = (g2h * np.log(lh) - lh - gammaln(g2h + 1)
                  + g2a * np.log(la) - la - gammaln(g2a + 1))
            return -ll.sum()

        res = minimize(nll, np.zeros(k), method="L-BFGS-B",
                       bounds=[(-1.0, 1.0)] * k,
                       options={"maxfun": 50_000, "ftol": 1e-10})
        # O-05 tutarliligi: ayni denetim katmani — ANCAK require_improvement
        # KAPALI: x0=0 (beta=0) burada MESRU cozumdur ("durum etkisi yok"),
        # esitlik patoloji degildir; sonluluk + mesaj politikasi + gradyan
        # tavani yine uygulanir
        from .model import check_fit
        check_fit(res, nll, np.zeros(k), "2Y durum fiti",
                  weight_total=len(g2h), require_improvement=False,
                  bounds=[(-1.0, 1.0)] * k)
        self.beta = res.x
        return self

    def multiplier(self, d: int, s: int, taraf: str) -> float:
        """Verilen devre durumu icin 2Y oran carpani. taraf: 'ev' | 'dep'."""
        dd = float(d if taraf == "ev" else -d)
        x = state_features(np.array([dd]), np.array([float(s)]), self.spec)
        return float(np.exp(x @ self.beta)[0])


def predict_htft(model, home: str, away: str, rho: float,
                 state: SecondHalfState | None) -> dict:
    """9 sinifli IY/MS + IY 1X2. state=None ise A0 davranisi (bagimsiz yarilar).

    halves.predict_halves ile AYNI cikti sozlugu — tuketiciler ayirt etmez."""
    att_h, def_h, unk_h = model._rating(home)
    att_a, def_a, unk_a = model._rating(away)
    lh = float(np.exp(model.mu + model.home_adv + att_h + def_a))
    la = float(np.exp(model.mu + att_a + def_h))

    g1 = _half_grid(lh * rho, la * rho)
    ht = {"H": float(np.tril(g1, -1).sum()),
          "D": float(np.trace(g1)),
          "A": float(np.triu(g1, 1).sum())}

    # IY SKOR dagilimi (2026-08-28, IY/MS radari icin): listelenen 9 hucre
    # ham g1'den okunur; 'diger' = 1 - dokuzun toplami. Grid disinda kalan
    # kuyruk BILEREK 'diger'e girer — 3+ gollu yarilar o sinifin ta
    # kendisidir; sum9'a normalize etmek kuyruk kutlesini sessizce yok
    # eder ve 'diger'i azimsatirdi. IY dagilimi state'ten BAGIMSIZDIR
    # (state yalniz 2Y'yi kosullar), yani bu sozluk A0 ile C1'de aynidir.
    ht_skor = {f"{i}-{j}": float(g1[i, j])
               for i in (0, 1, 2) for j in (0, 1, 2)}
    ht_skor["diger"] = max(0.0, 1.0 - sum(ht_skor.values()))

    base_h, base_a = lh * (1 - rho), la * (1 - rho)
    n = HALF_GOALS
    idx = np.arange(n + 1)

    # MS isareti yalniz devre farki d ve IKINCI YARI GOL FARKI m = a2-b2 ile
    # belirlenir: sign(d + m). Yani 2Y'nin TAM izgarasina gerek yok, KOSEGEN
    # (marjin) dagilimi yeter — 49 hucre yerine 13 deger, uzerine kumulatif
    # toplamla hucre basina O(1). Sonuc tam izgara konvolusyonuyla birebir
    # ayni (tests/test_htft_state.py::test_a0_esdegerligi bunu dogrular).
    onbellek: dict[tuple[int, int], np.ndarray] = {}

    def marjin_kum(d: int, s: int) -> np.ndarray:
        """m = a2-b2 dagiliminin kumulatifi; indeks m+n."""
        anahtar = (0, 0) if state is None else (d, s)
        if anahtar not in onbellek:
            if state is None:
                g2 = _half_grid(base_h, base_a)
            else:
                g2 = _half_grid(base_h * state.multiplier(d, s, "ev"),
                                base_a * state.multiplier(d, s, "dep"))
            md = np.zeros(2 * n + 1)
            for i in range(n + 1):
                np.add.at(md, i - idx + n, g2[i, :])
            onbellek[anahtar] = np.cumsum(md)
        return onbellek[anahtar]

    iyms = {o: 0.0 for o in IYMS_OUTCOMES}
    for a1 in idx:
        for b1 in idx:
            p1 = float(g1[a1, b1])
            if p1 < 1e-12:
                continue
            d, s = int(a1 - b1), int(a1 + b1)
            kum = marjin_kum(d, s)
            iy = _SIGN[int(np.sign(d))]
            # MS: 2 <=> d+m<0 <=> m < -d ; X <=> m = -d ; 1 <=> m > -d
            j = -d + n                       # m = -d'nin indeksi
            p_dep = float(kum[j - 1]) if j - 1 >= 0 else 0.0
            if 0 <= j <= 2 * n:
                p_ber = float(kum[j] - (kum[j - 1] if j - 1 >= 0 else 0.0))
            else:
                p_ber = 0.0
            p_ev = float(kum[-1] - (kum[j] if 0 <= j <= 2 * n
                                    else (0.0 if j < 0 else kum[-1])))
            iyms[f"{iy}/1"] += p1 * p_ev
            iyms[f"{iy}/X"] += p1 * p_ber
            iyms[f"{iy}/2"] += p1 * p_dep
    toplam = sum(iyms.values())
    iyms = {k: v / toplam for k, v in iyms.items()}

    return {"ht": ht, "iyms": iyms, "ht_skor": ht_skor,
            "unknown": [t for t, u in ((home, unk_h), (away, unk_a)) if u]}


def shuffle_states(df: pd.DataFrame, seed: int = PLACEBO_SEED) -> pd.DataFrame:
    """P0 plasebosu: devre skorlarini TAKVIM HAFTASI icinde permute eder.

    Dagilim ve mevsimsellik korunur, maca ozgu bilgi yok edilir. P0'in
    gecmesi duzenegin bozuk oldugunu gosterir (protokol §5.4).

    KOVARYAT sahte, SONUC gercek: 2Y golleri karistirmadan ONCE hesaplanip
    g2h/g2a kolonlarina yazilir, boylece macin kendi sonucuyla eslesir.
    Aksi halde fthg-hthg negatife duser, o satirlar elenir ve plasebo
    gercek adaylardan farkli bir evrende olculurdu."""
    rng = np.random.default_rng(seed)
    out = df.copy()
    out["g2h"] = out["fthg"].astype(float) - out["hthg"].astype(float)
    out["g2a"] = out["ftag"].astype(float) - out["htag"].astype(float)
    ts = pd.to_datetime(out["match_date"])
    kova = (ts.dt.isocalendar().year.astype(str) + "-"
            + ts.dt.isocalendar().week.astype(str))
    hth = out["hthg"].to_numpy(dtype=float).copy()
    hta = out["htag"].to_numpy(dtype=float).copy()
    for _, idx in out.groupby(kova).groups.items():
        pos = out.index.get_indexer(idx)
        perm = rng.permutation(len(pos))
        hth[pos] = hth[pos][perm]
        hta[pos] = hta[pos][perm]   # cift birlikte tasinir
    out["hthg"], out["htag"] = hth, hta
    return out
