"""Panel (Streamlit) veri sorgulari — app.py'den ayrildi ki kullanici
yuzeyinin zaman semantigi TESTLENEBILIR olsun (2. tur karsi-degerlendirme
O-03 sarti: 'bugun baslamis macin listeden dustugu' otomatik regresyon
testiyle kilitlenmeden tam kapanis sayilmaz; app.py test ortaminda import
edilemiyor). Kural: kickoff'u gecen mac hicbir yuzeyde 'yaklasan' degildir
— karar yollari (value_picks, predict) ile ayni datetime karsilastirmasi.
"""

import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import db, zaman
from . import teams as teams_mod

# Tahmin tablosunun kolon duzeni: (market, outcome) -> kullaniciya donuk ad.
# Pivot app.py'de degil burada kurulur ki market -> kolon eslemesi
# testlenebilsin (app.py test ortaminda import edilemiyor).
MARKET_COLUMNS = {
    ("1x2", "H"): "P1", ("1x2", "D"): "PX", ("1x2", "A"): "P2",
    ("totals", "over2.5"): "Üst 2.5", ("totals", "under2.5"): "Alt 2.5",
    ("btts", "yes"): "KG Var", ("corners", "over9.5"): "K9.5 Üst",
    # Kart kolonu (2026-09-06, Hakan "korner icin yaptigimizi kart icin de"):
    # CardModel 2026-08-28'den beri gunluk yaziyor ama yalniz mac detayinda
    # gorunuyordu. Orta cizgi 4.5 (aktif liglerde ort. toplam kart ~4-5,
    # olasilik %50'ye en yakin). PANEL BILGISIDIR — kart orani cekilmez,
    # _tradeable kapali; akisa giris ayri Hakan karari + on-kayit.
    ("cards", "over4.5"): "Kart 4.5 Üst",
}
PROB_COLUMNS = ["P1", "PX", "P2", "Üst 2.5", "Alt 2.5", "KG Var", "K9.5 Üst",
                "Kart 4.5 Üst"]
_WIDE_INDEX = ["id", "Tarih", "Maç", "home_team", "away_team", "fb"]


def collapse_matrix(grid, k: int = 6):
    """Skor matrisini (k+1)x(k+1)'e KATLAR; son satir/sutun 'k+' kuyrugudur.

    model.MAX_GOALS 10 oldugu icin score_matrix 11x11 doner. Panel bunu
    `[:7, :7]` diye KIRPIYORDU ve olasilik kutlesinin bir kismi sessizce
    dusuyordu: dengesiz eslesmede olculen kayip %8,7 (Arsenal-Coventry City,
    2026-07-27). Ekranda gorunen hucrelerin toplami 1 etmiyordu ve renk
    rampasi p_max'a gerildigi icin eksik fark edilmiyordu. Kirpma yerine
    kuyruk katlanir; son etiket '6+' bunu dogru anlatir.
    """
    g = np.asarray(grid, dtype=float)
    if g.ndim != 2 or g.shape[0] != g.shape[1]:
        raise ValueError(f"kare matris bekleniyor: {g.shape}")
    if g.shape[0] <= k:
        return g.copy()
    out = np.zeros((k + 1, k + 1))
    out[:k, :k] = g[:k, :k]
    out[:k, k] = g[:k, k:].sum(axis=1)
    out[k, :k] = g[k:, :k].sum(axis=0)
    out[k, k] = g[k:, k:].sum()
    return out


def odds_data_version(conn) -> tuple:
    """Deger analizi onbellek anahtari: oran/tahmin verisi degistiyse duser.

    O-13 kapanisi (2026-07-31): anahtar artik trigger'li revizyon
    sayaclarindan (db.data_revision). Onceki MAX(fetched_at)+COUNT bilesimi
    YERINDE guncellemeyi gormuyordu — ayni mac+market+model tahmini yeniden
    yazilinca (upsert_prediction) COUNT degismez, bayat olasilik servis
    edilirdi.
    """
    return (db.data_revision(conn, "odds"),
            db.data_revision(conn, "predictions"))


def model_data_version(conn) -> int:
    """Model onbellek anahtari (O-13 kapanisi): EGITIME GIREN matches
    mutasyonlarinda artar — scheduled->finished gecisi, skor duzeltmesi,
    takim adi/tarih duzeltmesi (ftr'li satirlarda), xG geri-doldurmasi ve
    takim-birlestir dahil. Eski COUNT+MAX(id)+skor-toplami anahtari ad/tarih
    duzeltmesini ve xG'yi GORMUYORDU; canli model 2026-07-25'ten beri xG
    harmanli oldugu icin xG korlugu gercek bayat-onbellek riskiydi.

    Genel rev_matches DEGIL daraltilmis rev_matches_trained okunur (inceleme
    bulgusu): daily/fetch-closing scheduled fiksturleri her kosumda ayni
    degerlerle yeniden upsert eder ve UPDATE trigger'i deger degismese de
    ateslenir — genel sayac egitim verisi degismeden gunde birkac kez artar,
    model onbellegi bosa duserdi. Egitim yalniz ftr'li satirlari okur
    (backtest.load_league), daraltma bu yuzden guvenlidir. Sayac lig ayrimi
    yapmaz: bir ligin gercek egitim mutasyonu digerlerinin de anahtarini
    dusurur (0.5-2.1 sn yeniden fit) — kabul edilen maliyet.
    """
    return db.data_revision(conn, "matches_trained")


def upcoming_leagues(conn) -> list[str]:
    """Yaklasan (kickoff'u GELECEKTE) maci olan ligler — lig secici."""
    return [r[0] for r in conn.execute(
        """SELECT DISTINCT league FROM matches
           WHERE status = 'scheduled'
                 AND datetime(match_date) > datetime('now')
           ORDER BY league""")]


def bugunun_maclari(conn, now=None) -> tuple[int, int]:
    """(bugun baslayacak mac sayisi, kac lig) — Ozet KPI alt satiri.

    "Bugun" YEREL gundur (UI-05 karari, 2026-08-10 Hakan; onceden UTC
    gunuydu): panel yerel saatte konusur — "UTC saklanir, YEREL gosterilir"
    ilkesinin sayaca izdusumu. 21:00Z sonrasi kickoff Istanbul'da ertesi
    gunun macidir; eski UTC-gun sayaci onu "bugun"e yazardi. Sinirlar yerel
    gunun [00:00, 24:00) araligindan UTC'ye cevrilir; kickoff'u GECMIS mac
    yine sayilmaz (O-03). now parametresi test enjeksiyonu icindir.
    """
    now = now or datetime.now(timezone.utc)
    yerel = now.astimezone(zaman.LOCAL_TZ)
    bas = yerel.replace(hour=0, minute=0, second=0, microsecond=0)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    aralik = (bas.astimezone(timezone.utc).strftime(fmt),
              (bas + timedelta(days=1)).astimezone(timezone.utc).strftime(fmt))
    row = conn.execute(
        """SELECT COUNT(*), COUNT(DISTINCT league) FROM matches
           WHERE status = 'scheduled'
                 AND datetime(match_date) > datetime('now')
                 AND datetime(match_date) >= datetime(?)
                 AND datetime(match_date) < datetime(?)""",
        aralik).fetchone()
    return int(row[0]), int(row[1])


def upcoming_prediction_count(conn) -> int:
    """Ozet sayaci: tahminli yaklasan mac sayisi."""
    return conn.execute(
        """SELECT COUNT(DISTINCT p.match_id) FROM predictions p
           JOIN matches m ON m.id = p.match_id
           WHERE m.status = 'scheduled'
                 AND datetime(m.match_date) > datetime('now')"""
    ).fetchone()[0]


def upcoming_1x2_overview(conn, model_name, limit: int = 6) -> pd.DataFrame:
    """Ozet sayfasinin 'yaklasan maclar' listesi: ligler arasi, kickoff'a en
    yakin maclar ve 1X2 model olasiliklari.

    model_name: lig kodunu alip o ligin GUNCEL model etiketini donduren
    fonksiyon (odds_sim.model.model_name) — lig bazli xi/harman etiketi tek
    kaynaktan gelsin diye disaridan gecirilir. Etiketi tutmayan (bayat)
    tahmin satirlari listeye girmez; O-03 geregi kickoff'u gecen mac yoktur.
    """
    ligler = upcoming_leagues(conn)
    if not ligler:
        return pd.DataFrame()
    ol = ", ".join("(?, ?)" for _ in ligler)
    params: list[str] = []
    for lg in ligler:
        params += [lg, model_name(lg)]
    df = pd.read_sql_query(
        f"""SELECT m.id AS match_id, m.league, m.match_date,
                   m.home_team, m.away_team, p.outcome, p.prob
            FROM matches m JOIN predictions p ON p.match_id = m.id
            WHERE m.status = 'scheduled'
                  AND datetime(m.match_date) > datetime('now')
                  AND p.market = '1x2'
                  AND (m.league, p.model) IN ({ol})
            ORDER BY m.match_date""", conn, params=params)
    if df.empty:
        return df
    wide = (df.pivot_table(index=["match_id", "league", "match_date",
                                  "home_team", "away_team"],
                           columns="outcome", values="prob")
            .reset_index()
            .rename(columns={"H": "p_home", "D": "p_draw", "A": "p_away"}))
    for c in ("p_home", "p_draw", "p_away"):
        if c not in wide.columns:
            wide[c] = float("nan")
    return wide.sort_values("match_date").head(limit).reset_index(drop=True)


def upcoming_fixture_predictions(conn, league: str, model: str) -> pd.DataFrame:
    """Tahminler tablosunun ham satirlari.

    Tek model etiketi (Y-01: pivot eski surumleri ortalamasin) + yaklasan
    mac semantigi (O-03). Pivot/gorsellestirme app.py'de kalir.
    """
    return pd.read_sql_query(
        """SELECT m.id, m.match_date AS Tarih,
                  m.home_team || ' - ' || m.away_team AS Maç,
                  m.home_team, m.away_team,
                  p.market, p.outcome, p.prob, p.fallback,
                  MAX(p.fallback) OVER (PARTITION BY m.id) AS fb
           FROM matches m JOIN predictions p ON p.match_id = m.id
           WHERE m.league = ? AND m.status = 'scheduled'
                 AND datetime(m.match_date) > datetime('now')
                 AND p.model = ?
           ORDER BY m.match_date""", conn, params=(league, model))


def fixture_fallback_columns(df: pd.DataFrame) -> dict[int, list[str]]:
    """Mac -> fallback=1 satiri olan TABLO kolonlari (PROB_COLUMNS sirasiyla).

    UYARI MARKET BAZINDA (2026-09-06, Hakan): `fb` macin HERHANGI bir tahmin
    satirinin bayragini (gizli marketler dahil) macin tamamina yayiyordu —
    D1'de Paderborn/Elversberg maclari yalniz `corners` satirlarindan
    (korner modeli feeder havuzlamaz, terfi edeni tanimaz) isaretlenip
    "gecmis verisi olmayan takim" diye okunuyordu; oysa 1X2/totals
    satirlari tam veriyle kuruluydu. Isaret artik HUCRENIN yanindadir.
    Tabloda yeri olmayan market (ht_ft, cards) burada da DUSER — gorunmeyen
    kolon icin isaret basilamaz. `fb` sutunu geriye donuk uyum icin kalir.
    """
    if df.empty or "fallback" not in df.columns:
        return {}
    d = df[df["fallback"].fillna(0).astype(int) == 1]
    kume: dict[int, set[str]] = {}
    for mid, m, o in zip(d["id"], d["market"], d["outcome"]):
        k = MARKET_COLUMNS.get((m, o))
        if k is not None:
            kume.setdefault(int(mid), set()).add(k)
    return {mid: [k for k in PROB_COLUMNS if k in ks] for mid, ks in kume.items()}


def fixture_prob_wide(df: pd.DataFrame) -> pd.DataFrame:
    """Uzun tahmin satirlarini tablo satirlarina cevirir (mac basina tek satir).

    Bilinmeyen (market, outcome) ciftleri sessizce DUSER: tabloda yeri olmayan
    bir market eklendiginde tablo kendiliginden bozulmasin. Kolon sirasi
    PROB_COLUMNS'tur; verisi olmayan market kolonu hic acilmaz (bos kolon
    '0' gibi okunurdu).
    """
    if df.empty:
        return pd.DataFrame(columns=_WIDE_INDEX)
    d = df.copy()
    d["kolon"] = [MARKET_COLUMNS.get((m, o))
                  for m, o in zip(d["market"], d["outcome"])]
    d = d[d["kolon"].notna()]
    if d.empty:
        return pd.DataFrame(columns=_WIDE_INDEX)
    wide = (d.pivot_table(index=_WIDE_INDEX, columns="kolon", values="prob")
            .reset_index())
    wide.columns.name = None
    cols = _WIDE_INDEX + [c for c in PROB_COLUMNS if c in wide.columns]
    return wide[cols].sort_values("Tarih").reset_index(drop=True)


# ---- mac detayi sorgulari (ARCH-01 dilim 1, 2026-08-10; ADR-001 0. adim) ---
# Tahminler sayfasinin satir-ici sorgulari buraya alindi ki mac detayi
# davranisi app.py'siz testlenebilsin — ayni fonksiyonlar /v2 API'sinin de
# veri kaynagi olacak.

def htft_radar(conn) -> list[dict]:
    """IY/MS radari (2026-08-28): yaklasan maclarin 9 sinif IY/MS + IY skor
    tahminleri, maclar-arasi siralama/filtre icin TEK toplu sorguyla.

    Etiket secimi match_predictions ile AYNI kural — (mac, market) basina
    EN SON (created_at, model); mac basina tek etiket secmek 8909 sinifi
    hatayi (ek-son-ekli etiketin oteki marketleri elemesi) geri getirirdi.
    fallback'li mac DISLANIR: varsayilan-guc takimli tahmin longshot
    siralamasini carpitir (Tahminler tablosunun dislama ilkesi). Kickoff
    suzgeci sorguda ve bu ucun ONBELLEGI YOK — zaman yuklemli sorguyu
    onbellege alma tuzagi (Sonuclar dersi) burada olusamaz.
    """
    satirlar = conn.execute(
        """SELECT m.id, m.league, m.match_date, m.home_team, m.away_team,
                  p.market, p.outcome, p.prob, p.model, p.created_at,
                  p.fallback
           FROM matches m JOIN predictions p ON p.match_id = m.id
           WHERE m.status = 'scheduled'
                 AND datetime(m.match_date) > datetime('now')
                 AND p.market IN ('ht_ft', 'ht_score')
           ORDER BY m.match_date, m.id""").fetchall()
    if not satirlar:
        return []
    # (mac, market) basina en son etiket
    en_son: dict[tuple[int, str], tuple] = {}
    for r in satirlar:
        anahtar = (int(r[0]), str(r[5]))
        damga = (str(r[9]), str(r[8]))
        if anahtar not in en_son or damga > en_son[anahtar]:
            en_son[anahtar] = damga
    maclar: dict[int, dict] = {}
    dusen_fallback: set[int] = set()
    for r in satirlar:
        mid, market = int(r[0]), str(r[5])
        if (str(r[9]), str(r[8])) != en_son[(mid, market)]:
            continue
        if r[10]:
            dusen_fallback.add(mid)
            continue
        mac = maclar.setdefault(mid, {
            "match_id": mid, "lig": str(r[1]), "kickoff": str(r[2]),
            "ev": str(r[3]), "dep": str(r[4]), "iyms": {}, "iy_skor": {},
        })
        hedef = "iyms" if market == "ht_ft" else "iy_skor"
        mac[hedef][str(r[6])] = float(r[7])
    sonuc = [m for mid, m in maclar.items()
             if mid not in dusen_fallback and m["iyms"]]
    # "Benzer oran profili gecmisi" kolonu (2026-08-30): macin 1X2 piyasa
    # profiline dusen hucrenin IY/MS tarihsel frekanslari — PANEL BILGISI,
    # deger iddiasi degil (158K maclik donuk arsiv; oran_egri docstring'i).
    # Orani olmayan macta None -> kolon bos ("—"), uydurma frekans yok.
    from . import oran_egri
    profil = oran_egri.piyasa_1x2(conn, [m["match_id"] for m in sonuc])
    for m in sonuc:
        pp = profil.get(m["match_id"])
        m["gecmis"] = oran_egri.frekanslar(*pp) if pp else None
    return sonuc


def htft_karne(conn) -> dict:
    """IY/MS radar karnesi (2026-08-28): sonuclanan maclarda sinif bazli
    tahmin-vs-gerceklesme — "radara ne kadar guveneyim" sorusunun verisi.

    Evren: ht_ft tahminli + IY skoru bilinen + sonuclanmis maclar. Tahmin
    kickoff oncesi SON degerdir (predict yalniz scheduled+future'a yazar,
    satir kickoff'ta donar); etiket secimi htft_radar'in kuralinin tek
    marketli hali (mac basina en son (created_at, model)). 90 DAKIKA
    esasi: MS = `ftr`. Eksik tahmin setli (9'dan az sinif) mac atlanir.
    SERH: celiskili-skor maclari ayirt edilmez (canlida 0 olculdu); N
    buyudugunde settle.conflicted_matches suzgeci AYRI karardir.
    """
    satirlar = conn.execute(
        """SELECT m.id, m.hthg, m.htag, m.ftr, p.outcome, p.prob,
                  p.model, p.created_at
           FROM matches m JOIN predictions p ON p.match_id = m.id
           WHERE p.market = 'ht_ft' AND m.ftr IS NOT NULL
                 AND m.hthg IS NOT NULL AND m.htag IS NOT NULL
                 AND m.status IN ('finished', 'settled')""").fetchall()
    if not satirlar:
        return {"n": 0, "siniflar": {}}
    en_son: dict[int, tuple] = {}
    for r in satirlar:
        mid, damga = int(r[0]), (str(r[7]), str(r[6]))
        if mid not in en_son or damga > en_son[mid]:
            en_son[mid] = damga
    maclar: dict[int, dict] = {}
    for r in satirlar:
        mid = int(r[0])
        if (str(r[7]), str(r[6])) != en_son[mid]:
            continue
        mac = maclar.setdefault(mid, {"tahmin": {}, "hthg": int(r[1]),
                                      "htag": int(r[2]), "ftr": str(r[3])})
        mac["tahmin"][str(r[4])] = float(r[5])
    ms_kod = {"H": "1", "D": "X", "A": "2"}
    toplam = 0
    gercek_sayac: dict[str, int] = {}
    tahmin_toplam: dict[str, float] = {}
    tahmin_n: dict[str, int] = {}
    for mac in maclar.values():
        ms = ms_kod.get(mac["ftr"])
        if ms is None or len(mac["tahmin"]) != 9:
            continue
        d = mac["hthg"] - mac["htag"]
        iy = "1" if d > 0 else ("2" if d < 0 else "X")
        gercek = f"{iy}/{ms}"
        toplam += 1
        gercek_sayac[gercek] = gercek_sayac.get(gercek, 0) + 1
        for sinif, p in mac["tahmin"].items():
            tahmin_toplam[sinif] = tahmin_toplam.get(sinif, 0.0) + p
            tahmin_n[sinif] = tahmin_n.get(sinif, 0) + 1
    siniflar = {
        sinif: {"gercek": gercek_sayac.get(sinif, 0),
                "pay": (gercek_sayac.get(sinif, 0) / toplam) if toplam else None,
                "tahmin_ort": tahmin_toplam[sinif] / tahmin_n[sinif]}
        for sinif in sorted(tahmin_n)
    }
    return {"n": toplam, "siniflar": siniflar}


def market_preds(conn, match_id: int, market: str, model: str) -> dict:
    """Tek mac + market icin outcome -> prob sozlugu; model etiketi filtreler.

    Tahminler detayinin ilk-yari ve korner bloklari bu kaliptan okur. Etiket
    tutmayan (eski surum) satirlar donmez — Y-01 ile ayni ilke, pivot yerine
    sozluk olceginde.
    """
    return dict(conn.execute(
        """SELECT outcome, prob FROM predictions
           WHERE match_id = ? AND market = ? AND model = ?""",
        (match_id, market, model)).fetchall())


def htft_preds(conn, match_id: int, labels) -> dict:
    """İY/MS (ht_ft) sozlugu; etiketler ONCELIK sirasiyla denenir.

    Uretici etiket SOYU tasir (2026-08-30'dan beri c1e = C1 + oran-egrisi
    karisimi; oncesi c1, en eskisi A0) ve gecis donemlerinde eski etiketli
    satirlar da bulunabilir. Ilk DOLU etiket kazanir — yeni etiket once
    denenmezse model degistigi gun panel bos kalirdi (c1e gecisinde bu
    birebir yasandi: iki okuyucu listeye c1e'yi koymuyordu, tarayici
    dogrulamasi yakaladi — htft_state.label_for_egri docstring'i).
    """
    for lbl in labels:
        preds = market_preds(conn, match_id, "ht_ft", lbl)
        if preds:
            return preds
    return {}


def form_points(conn, team: str, leagues, limit: int = 10) -> list[int]:
    """Takimin son `limit` sonuclanmis macindan kumulatif puan serisi
    (eski -> yeni).

    Evren ust lig + feeder birlikte sorgulanir (rating havuzuyla ayni
    mantik); ftr'siz mac seriye girmez. Galibiyet tarafi ev/deplasmana gore:
    takim ev sahibiyse 'H', degilse 'A' uc puandir; beraberlik tek puan.
    """
    qs = ", ".join("?" for _ in leagues)
    games = conn.execute(
        f"""SELECT home_team, away_team, ftr FROM matches
            WHERE (home_team = ? OR away_team = ?) AND ftr IS NOT NULL
                  AND league IN ({qs})
            ORDER BY match_date DESC LIMIT ?""",
        (team, team, *leagues, limit)).fetchall()
    seri: list[int] = []
    total = 0
    for h, _a, ftr in reversed(games):
        won_side = "H" if h == team else "A"
        total += 3 if ftr == won_side else (1 if ftr == "D" else 0)
        seri.append(total)
    return seri


def odds_movement(conn, match_id: int, market: str = "1x2") -> pd.DataFrame:
    """Oran hareketi serisi: cekim ani basina sirketler arasi EN IYI fiyat.

    Kapanis satirlari (fetched_at='closing' — geriye donuk xgabora yuklemesi)
    HARIC tutulur: kapanis ayri bir referans eksenidir, canli seyir
    grafigine karistirilmaz.
    """
    return pd.read_sql_query(
        """SELECT fetched_at, outcome, MAX(price) AS oran FROM odds
           WHERE match_id = ? AND market = ? AND fetched_at != 'closing'
           GROUP BY fetched_at, outcome""", conn, params=(match_id, market))


# ---- Kuponlarim sorgulari (ARCH-01 dilim 2, 2026-08-10) --------------------

# Sayfa sabitleri TEK KAYNAK (I-05 sinifi): v1 app.py'de iki ayri literal
# tutuyordu (_KUPON_LIMIT = 50, KALIB_MIN_N = 10). v2 ucu ucuncu bir kopya
# acarsa panel ile API sessizce ayrisir ve test_docs bunu GORMEZ — bu yuzden
# ikisi de buradan okunur.
KUPON_LIMIT = 50    # kupon listesi kirpmasi; kirpilan miktar kullaniciya SOYLENIR
KALIB_MIN_N = 10    # kalibrasyon grafigi asgari orneklemi (altinda nokta CIZILMEZ)


def settled_profit_series(conn) -> pd.DataFrame:
    """Sonuclanmis kuponlarin birim-bahis K/Z serisi (kumulatif dahil).

    Kagit defter olcegi: kupon basina 1 birim — kazanan total_price-1,
    kaybeden -1. Kolonlar created_at/status/total_price + kar/kumulatif/
    tarih (UTC damgadan tz'li); sira created_at. Bos defterde bos cerceve.
    """
    hist = pd.read_sql_query(
        """SELECT created_at, status, total_price FROM coupons
           WHERE status IN ('won', 'lost') ORDER BY created_at""", conn)
    if hist.empty:
        return hist
    hist["kar"] = np.where(hist["status"] == "won",
                           hist["total_price"] - 1, -1.0)
    hist["kumulatif"] = hist["kar"].cumsum()
    hist["tarih"] = pd.to_datetime(hist["created_at"], utc=True, format="mixed")
    return hist


def _kupon_kosullari(status: str | None, bas: str | None,
                     bit: str | None) -> tuple[str, list]:
    """(WHERE parcasi, parametreler) — kupon defteri suzgecleri.

    `bas`/`bit` UTC DAMGADIR (zaman.local_day_bounds ciktisi, yari acik
    aralik), yerel gun DEGIL: gun -> damga cevrimi tek yerde yapilir.

    Karsilastirma METIN uzerindendir ve bu bilinclidir: coupons.created_at
    TEK yerden yazilir (coupon.save_coupon -> zaman.utc_now_iso), yani
    sabit uzunlukta ve Z sonekli — leksikografik sira kronolojik siradir.
    `datetime(created_at)` ile sarmalamak hem her satiri fonksiyondan
    gecirir hem de bicim varsayimini SQLite'in tarih ayristiricisina
    devrederdi (cozemedigi degeri NULL yapar ve satir SESSIZCE duser).
    """
    kosul, par = [], []
    if status:
        kosul.append("status = ?")
        par.append(status)
    if bas:
        kosul.append("created_at >= ?")
        par.append(bas)
    if bit:
        kosul.append("created_at < ?")
        par.append(bit)
    return (" WHERE " + " AND ".join(kosul) if kosul else ""), par


def coupon_count(conn, status: str | None = None, bas: str | None = None,
                 bit: str | None = None) -> int:
    """Kupon sayisi; status ve kayit-tarihi araligi istege bagli.

    coupon_list ile birlikte kullanilir: liste kirpilirsa toplam buradan
    okunur ve kirpma kullaniciya SOYLENIR (sessiz LIMIT sinifi 2026-07-27'de
    kaldirilmisti). AYNI suzgecleri almasi sart — toplam liste ile farkli
    evreni sayarsa kirpma notu yanlis sayi basar.
    """
    where, par = _kupon_kosullari(status, bas, bit)
    return conn.execute("SELECT COUNT(*) FROM coupons" + where,
                        tuple(par)).fetchone()[0]


def coupon_list(conn, status: str | None = None,
                limit: int = KUPON_LIMIT, bas: str | None = None,
                bit: str | None = None) -> pd.DataFrame:
    """En yeni `limit` kupon (id azalan); status ve tarih araligi opsiyonel.

    Tarih suzgeci SUNUCUDA olmak zorunda: liste LIMIT ile kirpilir, yani
    istemcide suzmek "en yeni 50 kuponun icinden" secerdi ve daha eski bir
    araligi seceni SESSIZCE bos ekranla karsilardi.
    """
    where, par = _kupon_kosullari(status, bas, bit)
    return pd.read_sql_query(
        "SELECT * FROM coupons" + where + " ORDER BY id DESC LIMIT ?", conn,
        params=tuple([*par, limit]))


# celiskili (H2): bu ayagin maci ikinci kaynakca CELISILEN bir skor tasiyor
# (status_log 'score-late-conflict'). Skor geriye donuk degistirilmez —
# ayagin sonucu gecerli sayilir ama kullanici tartismali oldugunu GORUR.
# Kolon _LEG_SELECT'e konuldu ki v1 ve v2 ayni ayagi farkli isaretleyemesin.
_LEG_SELECT = """SELECT l.coupon_id, l.match_id, m.match_date, m.home_team,
                        m.away_team, m.league, l.market, l.outcome, l.price,
                        l.result,
                        EXISTS(SELECT 1 FROM status_log s
                               WHERE s.match_id = l.match_id
                                 AND s.new_status = 'score-late-conflict')
                            AS celiskili
                 FROM coupon_legs l JOIN matches m ON m.id = l.match_id"""


def coupon_legs_all(conn) -> pd.DataFrame:
    """Tum kupon ayaklari mac bilgisiyle, kickoff sirali — kart cizimi
    kupon basina filtreleyerek kullanir."""
    return pd.read_sql_query(_LEG_SELECT + " ORDER BY m.match_date", conn)


def coupon_legs_for(conn, coupon_ids) -> pd.DataFrame:
    """coupon_legs_all'in KIRPILMIS hali: yalniz verilen kuponlarin ayaklari.

    Kolonlar ve sira coupon_legs_all ile AYNIDIR (cagiran ikisini ayirt
    etmek zorunda kalmasin). Neden ayri fonksiyon: coupon_legs_all LIMIT'siz
    ve sezon boyunca buyur; ekranda ise en yeni KUPON_LIMIT kupon var —
    v1'in "hepsini cek, python'da filtrele" kalibi v2'de yanit basina
    gereksiz tam tarama olurdu. Bos listede BOS CERCEVE doner (SQL'e
    "IN ()" yazilmaz).
    """
    ids = [int(i) for i in coupon_ids]
    if not ids:
        return pd.DataFrame(columns=["coupon_id", "match_id", "match_date",
                                     "home_team", "away_team", "league",
                                     "market", "outcome", "price", "result",
                                     "celiskili"])
    qs = ", ".join("?" for _ in ids)
    return pd.read_sql_query(
        f"{_LEG_SELECT} WHERE l.coupon_id IN ({qs}) ORDER BY m.match_date",
        conn, params=tuple(ids))


def exposed_match_ids(conn) -> set[int]:
    """Birden fazla ACIK kuponda gecen mac id'leri (maruziyet ihlali).

    Normalde koruma engeller; fikstur birlestirmesi gibi durumlarda
    olusabilir — panel iki karti da turuncu rozetle isaretler. Sonuclanmis
    kupon sayilmaz: maruziyet yalniz ayni anda ACIK risktir.
    """
    return {mid for (mid,) in conn.execute(
        """SELECT l.match_id FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           WHERE c.status = 'open'
           GROUP BY l.match_id
           HAVING COUNT(DISTINCT c.id) > 1""")}


def platform_quote_totals(conn) -> tuple[dict[int, float], set[int]]:
    """(nesine_totals, mbs_engelli): platform fiyatlarindan kupon ozetleri.

    nesine_totals yalniz TUM ayaklari fiyatlanmis kuponlar icin ayak
    carpimidir — kismi fiyatlama fise yazilmaz, yaniltici olurdu.
    mbs_engelli: ayak sayisi, olculen ayaklarin en yuksek MBS'ini
    karsilamayan kuponlar (fis o haliyle platformda oynanamaz; mbs'i
    olculmemis ayak 1 sayilir).
    """
    fiyatlar: dict[int, list[float]] = {}
    mbs_max: dict[int, int] = {}
    for cid, price, mbs in conn.execute(
            """SELECT l.coupon_id, q.price, q.mbs FROM coupon_legs l
               JOIN platform_quotes q ON q.leg_id = l.id"""):
        fiyatlar.setdefault(cid, []).append(price)
        mbs_max[cid] = max(mbs_max.get(cid, 1), int(mbs or 1))
    n_legs = dict(conn.execute(
        "SELECT coupon_id, COUNT(*) FROM coupon_legs GROUP BY coupon_id"))
    totals = {cid: float(np.prod(p)) for cid, p in fiyatlar.items()
              if len(p) == n_legs.get(cid, -1)}
    engelli = {cid for cid, en_yuksek in mbs_max.items()
               if n_legs.get(cid, 0) < en_yuksek}
    return totals, engelli


def open_coupons_brief(conn) -> list[tuple]:
    """Acik kuponlarin (id, total_price, win_prob) listesi, en yeni once —
    canli islem gunlugu formunun secenek kaynagi."""
    return conn.execute(
        """SELECT id, total_price, win_prob FROM coupons
           WHERE status = 'open' ORDER BY id DESC""").fetchall()


# ---- Takim Gucleri sorgulari (ARCH-01 dilim 3, 2026-08-10) -----------------

def rated_leagues(conn, min_matches: int = 200) -> list[str]:
    """Guc haritasi lig secici: yeterli sonuclanmis maci olan UST ligler.

    Feeder kodlari ('%B') listelenmez — haritanin evreni ust lig kadrosudur,
    feeder maclari o havuzun egitiminde zaten kullanilir.
    """
    return [r[0] for r in conn.execute(
        """SELECT league, COUNT(*) AS n FROM matches
           WHERE ftr IS NOT NULL AND league NOT LIKE '%B'
           GROUP BY league HAVING n >= ? ORDER BY league""", (min_matches,))]


def latest_season(conn, league: str) -> str | None:
    """Ligin sonuclanmis maci olan en yeni sezon kodu (orn. '2526')."""
    return conn.execute(
        "SELECT MAX(season) FROM matches WHERE league = ? AND ftr IS NOT NULL",
        (league,)).fetchone()[0]


def season_teams(conn, league: str, season: str | None) -> set[str]:
    """Sezonda SAHAYA CIKMIS takimlar (ev SAHIBI ya da DEPLASMAN).

    Kume dusen eski takimlari `season` filtresi zaten eler; kadroyu ev
    sahipligiyle daraltmak GEREKMEZ ve SEZON BASINDA YANLIS SONUC VERIR.

    ESKI HALI "tam devirde herkes evinde oynar" varsayimiyla yalniz
    `home_team` okuyordu. Varsayim sezon ORTASINDA dogru (yerel defterde
    olculdu: B1'in tamamlanmis 2223-2526 sezonlarinin dordunde de
    ev-sahibi kumesi ev+deplasman kumesine ESIT), ama ilk haftalarda
    yaridan azini gosteriyor: 26-27 sezonunun 1. haftasinda B1'de 9 mac
    oynanmisti ve harita 18 takim yerine 9 takim ciziyordu — lig lideri
    Union Saint-Gilloise dahil, yalnizca deplasmanda oynamis 9 takim
    HIC GORUNMUYORDU (Hakan bildirdi; yerel defterde sezonun ilk 9 maci
    ile birebir uretildi: ev-sahibi 9, ev+deplasman 16).

    Fikstur (odds-api) satirlarinin `season`'i NULL oldugu icin bu sorgu
    yalnizca GERCEKTEN OYNAMIS takimlari getirir — "kadro" tanimi
    sonuclanmis maca dayali kalir, henuz oynamamis takim uydurulmaz.
    """
    return {t for (t,) in conn.execute(
        """SELECT home_team FROM matches WHERE league = ? AND season = ?
           UNION
           SELECT away_team FROM matches WHERE league = ? AND season = ?""",
        (league, season, league, season))}


# Fikstur kadrosunun ALT SINIRI. Bir ligin kadrosu bundan az olamaz; sinir
# iki seyi birden korur: (1) yalnizca birkac mac cekilmisken kadro tanimi
# fiksture kaymasin, (2) SAGLAYICI AD HATASI tanimi cevirmesin — 2026-07-29
# vakasinda odds-api bir maca 'Akhisar Belediyespor' yazmisti (gercek rakip
# Corum FK) ve o ad bizim evrende YOK; tek basina "yeni takim" gorunur.
FIKSTUR_KADRO_TABANI = 10


def fixture_teams(conn, league: str, known=None) -> set[str]:
    """Kickoff'u GELECEKTE olan fiksturdeki takimlar.

    `known` verilirse adlar O EVRENE cevrilir (teams.map_name) ve
    cevrilemeyen ad DUSER.

    ÇEVİRİ ZORUNLU, opsiyonel bir sadelestirme degil: fikstur adlari
    ODDS-API evrenindendir, model ise TARIHSEL evrende egitilir ve ikisi
    ayni yazimi kullanmaz. Yerel defterde olculdu — B1'in 18 fikstur
    adindan 12'si, SP1'in 20'sinden 13'u, E0'in 20'sinden 10'u tarihsel
    evrende BIREBIR YOK ("Manchester City" vs "Man City", "Atlético
    Madrid" vs "Ath Madrid"). Ceviri yapilmazsa iki sey birden bozulur:
    (1) `strength_table` model.teams ile birebir kesistigi icin o takimlar
    haritadan DUSER — canlida Super Lig 18 yerine 7 takim cizdi;
    (2) `current_squad`in "fikstur, sonuc kadrosunun alt kumesi mi"
    sorusu HER ZAMAN 'hayir' cikar ve kural SEZON ICINDE de atesler.
    Koprunun kendisi uretimde zaten var (predict_league / audit_names ayni
    `map_name` cagrisini kullanir).
    """
    ham = {t for (t,) in conn.execute(
        """SELECT home_team FROM matches
           WHERE league = ? AND status = 'scheduled'
                 AND datetime(match_date) > datetime('now')
           UNION
           SELECT away_team FROM matches
           WHERE league = ? AND status = 'scheduled'
                 AND datetime(match_date) > datetime('now')""",
        (league, league))}
    if known is None:
        return ham
    bilinen = list(known)
    esli = {teams_mod.map_name(ad, bilinen) for ad in ham}
    return {ad for ad in esli if ad}


def current_squad(conn, league: str, known=None) -> tuple[set[str], str | None, str]:
    """(kadro, sezon, kaynak) — kaynak 'sonuc' ya da 'fikstur'.

    `known`: modelin takim evreni. Fikstur adlari BU EVRENE cevrilir
    (bkz. fixture_teams); verilmezse ham saglayici adlari kullanilir ve
    kural gercekci calismaz — cagiranlar HER ZAMAN verir.

    SEZON SINIRI PROBLEMI (Hakan bildirdi, 2026-08-13): kadro yalnizca
    SONUCLANMIS maclardan cikarilinca, yeni sezon henuz baslamamisken harita
    GECEN SEZONUN ligini cizer — Super Lig'de kume dusen uc takim (Kayserispor,
    Antalyaspor, Fatih Karagumruk) haritadaydi, terfi eden uc takim (Amed,
    Corum, Erzurumspor) yoktu. Etiket "25-26 sezonu" dedigi icin YALAN
    degildi ama sorulan soru "su an kim guclu"dur.

    KARAR (Hakan, fikstur secenegi): yeni sezonun sonucu yokken kadro
    FIKSTURDEN alinir. Ratingler yine gecmis veriden gelir — degisen sey
    yalnizca KIMIN cizilecegi.

    ANAHTAR: fikstur, sonuc kadrosunun ALT KUMESI degilse lig bilesimi
    degismis demektir. Sezon ortasinda fikstur takimlari zaten oynamistir
    (alt kume) ve sonuc kadrosu kalir — yani bu kural sezon ICINDE
    fiksture DUSMEZ, ki bu onemli: fikstur yalniz yaklasan mac haftasini
    kapsar ve kadro tanimi olarak kullanilirsa lig kirpilirdi.
    """
    sezon = latest_season(conn, league)
    sonuc = season_teams(conn, league, sezon)
    # Taban CEVRILMIS kume uzerinde olculur: cizilecek olan odur. Ceviri
    # cok ad dusuruyorsa fikstur kadrosu GUVENILMEZ demektir ve sonuc
    # kadrosuna donmek kirpilmis harita cizmekten iyidir.
    fikstur = fixture_teams(conn, league, known)
    if len(fikstur) >= FIKSTUR_KADRO_TABANI and not fikstur <= sonuc:
        return fikstur, sezon, "fikstur"
    return sonuc, sezon, "sonuc"


def league_goal_stats(conn, league: str) -> tuple[float | None, int]:
    """(mac basina toplam gol ortalamasi, sonuclanmis/egitim maci sayisi)."""
    row = conn.execute(
        """SELECT AVG(fthg + ftag), COUNT(*) FROM matches
           WHERE league = ? AND ftr IS NOT NULL""", (league,)).fetchone()
    return row[0], int(row[1])


def team_xg_summary(conn, team: str, league: str,
                    season: str | None) -> tuple:
    """(xG ort., xGA ort., mac sayisi): takimin sezon ici xG'li maclari.

    Ev/deplasman ayrimi CASE ile — takim evdeyse lehine xg_h, aleyhine
    xg_a; deplasmandaysa tersi.
    """
    return conn.execute(
        """SELECT AVG(CASE WHEN home_team = ? THEN xg_h ELSE xg_a END),
                  AVG(CASE WHEN home_team = ? THEN xg_a ELSE xg_h END),
                  COUNT(*)
           FROM matches
           WHERE league = ? AND season = ? AND xg_h IS NOT NULL
                 AND (home_team = ? OR away_team = ?)""",
        (team, team, league, season, team, team)).fetchone()


def league_xg_mean(conn, league: str, season: str | None) -> float | None:
    """Lig-sezon ortalama takim-basi xG (mac toplam xG'sinin yarisi) —
    guc profilinin '0 = lig ortalamasi' ekseni."""
    return conn.execute(
        """SELECT AVG((xg_h + xg_a) / 2.0) FROM matches
           WHERE league = ? AND season = ? AND xg_h IS NOT NULL""",
        (league, season)).fetchone()[0]


def recent_results(conn, team: str, league: str, limit: int = 5) -> list[str]:
    """Takimin son maclarinin sonucu, eski -> yeni: 'w'/'d'/'l'.

    Taraf tespiti form_points ile ayni kural (takim evdeyse 'H', degilse
    'A' kazandirir); rozet gorseli cagirana kalir. Evren TEK lig: form
    serisinden farkli olarak feeder katilmaz — guc haritasi secili ligin
    kadrosuyla calisir.
    """
    games = conn.execute(
        """SELECT home_team, ftr FROM matches
           WHERE league = ? AND ftr IS NOT NULL
                 AND (home_team = ? OR away_team = ?)
           ORDER BY match_date DESC LIMIT ?""",
        (league, team, team, limit)).fetchall()
    out = []
    for h, ftr in reversed(games):
        yan = "H" if h == team else "A"
        out.append("w" if ftr == yan else ("d" if ftr == "D" else "l"))
    return out


# ---- Veri Yonetimi sorgulari (ARCH-01 dilim 4, 2026-08-10) -----------------

# Tazelik gostergelerinin evreni: YALNIZ KARAR MARKETLERI. Arastirma
# akimlari (korner kesfi, spreads, alt_totals) `odds` tablosuna kendi
# damgalarini yazar ve suzgecsiz bir MAX(fetched_at) onlari "oranlar taze"
# diye okur.
# >>> BU FAIL-OPEN 2026-09-01 adversaryel turunda olculdu: `cmd_daily`
# fetch_odds'u yakalayip "Oranlar bu kosumda TAZELENMEDI ... panelin
# tazelik cipi de bunu gosterir" diye YAZILI SOZ veriyor; fetch_odds
# dustugu halde alt_totals/korner basarili olursa o soz YALAN olur ve cip
# YESIL yanar. Bu, UI-03'un ligler-arasi fail-open'inin (2026-08-08,
# "TEK taze lig tum sistemi yesil gosterirdi") MARKETLER-ARASI eksende
# tekrari. Kapi DEGIL gorunurluk katmanidir (secim akisi mac+market
# bazinda value.MAX_ODDS_AGE_H ile korunur) ama gosterge YALAN SOYLEYEMEZ.
# Karar marketleri = bulk cekimin yazdiklari; tek kaynak odds_api.
def _karar_marketleri() -> tuple[str, ...]:
    from .odds_api import BULK_DB_MARKETS
    return BULK_DB_MARKETS


def last_odds_fetch(conn) -> str | None:
    """Son (closing-disi) KARAR MARKETI cekim damgasi — kenar cubugu + cip."""
    mk = _karar_marketleri()
    return conn.execute(
        f"""SELECT MAX(fetched_at) FROM odds WHERE fetched_at != 'closing'
            AND market IN ({','.join('?' * len(mk))})""", mk).fetchone()[0]


def last_result_date(conn, league: str) -> str | None:
    """Ligin son SONUCLANMIS mac tarihi — guc haritasinin 'model tarihi'.

    Ratingler egitim verisinden gelir; dolayisiyla haritanin yasini oran
    cekimi degil sonuc akisi belirler (DESIGN.md §8.7 "Baslik + model
    tarihi"). Feeder ligi de sayilir: backtest.load_league ust ligi ve
    feeder'ini TEK egitim cercevesine havuzlar, yani feeder'dan gelen
    sonuc da ratingi tazeler.
    """
    from . import backtest
    ligler = [league]
    feeder = backtest.FEEDER_LEAGUE.get(league)
    if feeder:
        ligler.append(feeder)
    isaret = ",".join("?" for _ in ligler)
    return conn.execute(
        f"""SELECT MAX(match_date) FROM matches
            WHERE league IN ({isaret}) AND fthg IS NOT NULL""",
        ligler).fetchone()[0]


def record_counts(conn) -> tuple[int, int]:
    """(oran kaydi, tahmin kaydi) toplamlari."""
    row = conn.execute(
        "SELECT (SELECT COUNT(*) FROM odds), (SELECT COUNT(*) FROM predictions)"
    ).fetchone()
    return int(row[0]), int(row[1])


def main_league_count(conn) -> int:
    """Feeder'lar haric lig sayisi ('aktif lig' karti)."""
    return conn.execute(
        "SELECT COUNT(DISTINCT league) FROM matches WHERE league NOT LIKE '%B'"
    ).fetchone()[0]


def league_coverage(conn) -> list[tuple]:
    """Lig basina (lig, bitmis, planli, ilk kayit, son kayit) — feeder haric."""
    return conn.execute(
        """SELECT m.league,
                  SUM(CASE WHEN m.ftr IS NOT NULL THEN 1 ELSE 0 END),
                  SUM(CASE WHEN m.status = 'scheduled' THEN 1 ELSE 0 END),
                  MIN(m.match_date), MAX(m.match_date)
           FROM matches m WHERE m.league NOT LIKE '%B'
           GROUP BY m.league ORDER BY m.league""").fetchall()


def upcoming_coverage(conn) -> tuple[dict, dict, dict]:
    """(bekleyen, oranli, tahminli): lig -> YAKLASAN mac sayaclari.

    Uc sayac da ayni evrende sayar — scheduled VE kickoff gelecekte (O-03:
    baslamis mac hicbir yuzeyde 'yaklasan' degildir). oranli yalniz
    closing-disi cekimi gorur; oranli/tahminli mac basina tekildir
    (DISTINCT). Oran kapsam orani oranli/bekleyen ciftinden hesaplanir.
    """
    bekleyen = dict(conn.execute(
        """SELECT league, COUNT(*) FROM matches
           WHERE status = 'scheduled' AND datetime(match_date) > datetime('now')
           GROUP BY league"""))
    oranli = dict(conn.execute(
        """SELECT m.league, COUNT(DISTINCT m.id) FROM matches m
           JOIN odds o ON o.match_id = m.id AND o.fetched_at != 'closing'
           WHERE m.status = 'scheduled'
                 AND datetime(m.match_date) > datetime('now')
           GROUP BY m.league"""))
    tahminli = dict(conn.execute(
        """SELECT m.league, COUNT(DISTINCT p.match_id) FROM matches m
           JOIN predictions p ON p.match_id = m.id
           WHERE m.status = 'scheduled'
                 AND datetime(m.match_date) > datetime('now')
           GROUP BY m.league"""))
    return bekleyen, oranli, tahminli


def overdue_scheduled_count(conn) -> int:
    """Kickoff'u gectigi halde hala 'scheduled' duran mac sayisi — sonuc
    bekleyen settlement girdisi. Sezon basinda FD dosya gecikmesiyle dolu
    gorunmesi BEKLENEN goruntudur, ariza degil (CLAUDE.md ortam notu)."""
    return conn.execute(
        """SELECT COUNT(*) FROM matches
           WHERE status = 'scheduled' AND datetime(match_date) <= datetime('now')"""
    ).fetchone()[0]


def league_fetch_ages(conn, leagues) -> dict[str, float | None]:
    """UI-03: aktif liglerin YAKLASAN maclarindaki son (closing-disi)
    cekim yasi, saat cinsinden.

    Yaklasan (scheduled + gelecek kickoff) maci olmayan lig sozlukte hic
    YOKTUR — tazelik yukumlulugu yok (ara donemdeki lig sonsuza dek bayat
    gorunmesin). Yaklasan maci olup HIC cekimi olmayan lig None doner
    (hic cekilmemis; bayattan da kotu).

    Olcu YALNIZ KARAR MARKETLERINDEN okunur (bkz. _karar_marketleri):
    arastirma akimlarinin damgasi tazelik iddiasina giremez.
    """
    if not leagues:
        return {}
    qs = ", ".join("?" for _ in leagues)
    mk = _karar_marketleri()
    ms = ",".join("?" * len(mk))
    rows = conn.execute(
        f"""SELECT m.league, MAX(o.fetched_at)
            FROM matches m
            LEFT JOIN odds o ON o.match_id = m.id AND o.fetched_at != 'closing'
                 AND o.market IN ({ms})
            WHERE m.status = 'scheduled'
                  AND datetime(m.match_date) > datetime('now')
                  AND m.league IN ({qs})
            GROUP BY m.league""", (*mk, *leagues)).fetchall()
    now = pd.Timestamp.now(tz="UTC")
    ages: dict[str, float | None] = {}
    for lg, son in rows:
        if son is None:
            ages[lg] = None
        else:
            ages[lg] = (now - pd.Timestamp(son)).total_seconds() / 3600.0
    return ages


def freshness_status(ages: dict[str, float | None], max_age_h: float,
                     fresh_label: str) -> tuple[str, str]:
    """UI-03: lig bazli tazelik cipi karari — (metin, cip turu).

    Eski data_status global MAX(fetched_at)'e bakiyordu: TEK taze lig tum
    sistemi yesil gosterirdi (Codex UI-03). Artik yesil yalniz TUM aktif
    ligler taze ise; degilse 'X/Y lig taze' uyarisi en eskinin yasiyla.
    Secim akisi zaten mac-bazli 36 saat kapisiyla korunur (I-07) — bu cip
    guven/gorunurluk katmanidir, karar katmani degil.
    """
    if not ages:
        return ("Fikstür yok", "muted")
    bayat = {lg: a for lg, a in ages.items() if a is None or a > max_age_h}
    if not bayat:
        return (fresh_label, "ok")
    taze_n = len(ages) - len(bayat)
    olculen = [a for a in bayat.values() if a is not None]
    if not olculen:
        ek = " — hiç çekilmemiş lig var"
    else:
        en = max(olculen)
        ek = (f" — en eskisi {en / 24:.0f} gün" if en > 48
              else f" — en eskisi {en:.0f} sa")
    return (f"Oranlar kısmen taze: {taze_n}/{len(ages)} lig{ek}", "warn")


# freshness_status'un TAM metni dar yuzeylere sigmaz: "Oranlar kısmen taze:
# 0/4 lig — en eskisi 20 gün" 240px'lik kenar cubugunda dort satira sarar.
# Kisaltma UYDURULMAZ ve AYRI BIR OLCU DEGILDIR — cip TURUNDEN turer, yani
# renk neyse sozcuk odur ve ikisi yapisal olarak ayrisamaz (DESIGN.md §3.2
# "renk tek basina anlam tasimaz": bu sozcuk o rengin metin karsiligi).
# 'bad' bugun freshness_status tarafindan URETILMIYOR ama sozlukte DURUR:
# ileride bir bayat-esigi eklenirse kisaltma hazir olsun, sessizce
# "bilinmiyor" gostermesin (tests/test_panel_sorgu.py kapsami kilitler).
FRESHNESS_SHORT = {
    "ok": "Taze",
    "warn": "Kısmen taze",
    "bad": "Bayat",
    "muted": "Fikstür yok",
}


def freshness_short(cip: str) -> str:
    """freshness_status cipinin kisa metin karsiligi (dar yuzeyler icin)."""
    return FRESHNESS_SHORT.get(cip, "bilinmiyor")


def last_prediction_at(conn) -> str | None:
    """Son tahmin uretim damgasi ('Tahmin uret' isinin son izi)."""
    return conn.execute(
        "SELECT MAX(created_at) FROM predictions").fetchone()[0]


def last_settled_kickoff(conn) -> str | None:
    """Sonucu islenmis en yeni macin kickoff'u (settlement girdisi izi)."""
    return conn.execute(
        "SELECT MAX(match_date) FROM matches WHERE ftr IS NOT NULL"
    ).fetchone()[0]


# ---- Takim Gucleri (v2 okuma sayfalari, 2026-08-11) ------------------------
# app.py'deki satir-ici mantigin test edilebilir karsiliklari. Iki SAF
# fonksiyon (strength_table, label_offsets) ve iki TOPLU sorgu; v1 tek takim
# icin sorguluyordu, v2 sayfa acilisinda tum kadroyu tek seferde ister.

def strength_table(model, current_teams) -> list[dict]:
    """[{takim, hucum, savunma, sira}] — hucuma gore azalan, sira 1-tabanli.

    SAVUNMA ISARETI TERSTIR: model.defense'te YUKSEK deger KOTU savunma
    demektir; harita "sag-yukari = iyi" okunacagi icin -defense alinir
    (app.py ayni donusumu yapiyor). Ratingler Ensemble'in A bileseninden
    gelir — gol modelinin ratingi, harman ratingi DEGIL.
    """
    satirlar = [{"takim": t, "hucum": float(model.attack[i]),
                 "savunma": float(-model.defense[i])}
                for t, i in model.teams.items() if t in current_teams]
    satirlar.sort(key=lambda r: -r["hucum"])
    for sira, r in enumerate(satirlar, start=1):
        r["sira"] = sira
    return satirlar


def label_offsets(rows) -> dict[str, bool]:
    """Grafik etiketi ALTA mi alinsin: {takim: alta_mi}.

    app.py'deki dy alternatiflemesinin portu. Yakin noktalarda etiketler
    birbirine biniyordu; deterministik cozum: (hucum, savunma) sirasinda
    gidilir, bir onceki etiket USTTEYSE ve nokta yakinsa bu etiket ALTA
    alinir.

    'or 1' KORUMASI SART: tek takimli ya da ozdes-ratingli ligde aralik 0
    olur, esikler 0'a duser ve alternatifleme HIC calismaz — tam da
    korunmak istenen (ust uste binme) vakada.
    """
    if not rows:
        return {}
    hucumlar = [r["hucum"] for r in rows]
    savunmalar = [r["savunma"] for r in rows]
    yakin_x = ((max(hucumlar) - min(hucumlar)) or 1) * 0.06
    yakin_y = ((max(savunmalar) - min(savunmalar)) or 1) * 0.10
    sirali = sorted(rows, key=lambda r: (r["hucum"], r["savunma"]))
    out: dict[str, bool] = {}
    onceki = None
    onceki_altta = False
    for r in sirali:
        altta = bool(onceki is not None and not onceki_altta
                     and abs(r["hucum"] - onceki[0]) < yakin_x
                     and abs(r["savunma"] - onceki[1]) < yakin_y)
        out[r["takim"]] = altta
        onceki = (r["hucum"], r["savunma"])
        onceki_altta = altta
    return out


def season_xg_table(conn, league: str,
                    season: str | None) -> dict[str, tuple]:
    """team_xg_summary'nin TOPLU hali: {takim: (xg_ort, xga_ort, mac)}.

    Yuklem team_xg_summary ile AYNI (lig + sezon + xg_h NOT NULL); tek
    fark her takim icin ayri sorgu yerine UNION ALL ile tek gecis.
    """
    rows = conn.execute(
        """SELECT takim, AVG(lehte), AVG(aleyhte), COUNT(*) FROM (
               SELECT home_team AS takim, xg_h AS lehte, xg_a AS aleyhte
               FROM matches
               WHERE league = ? AND season = ? AND xg_h IS NOT NULL
               UNION ALL
               SELECT away_team, xg_a, xg_h FROM matches
               WHERE league = ? AND season = ? AND xg_h IS NOT NULL)
           GROUP BY takim""",
        (league, season, league, season)).fetchall()
    return {t: (xg, xga, int(n)) for t, xg, xga, n in rows}


def league_recent_results(conn, league: str,
                          limit: int = 5) -> dict[str, list[str]]:
    """recent_results'in TOPLU hali: {takim: ['w','d','l', ...]} (eski->yeni).

    SEZON FILTRESI YOKTUR — recent_results de koymuyordu. Ad'a bakip
    season=? eklemek sezon basinda TUM formlari bos dondururdu (yeni sezonun
    ilk haftasinda hicbir takimin o sezonda sonuclanmis maci yok).
    Evren TEK lig: guc haritasi secili ligin kadrosuyla calisir, feeder
    katilmaz (form_points'ten bilincli fark).
    """
    # NUMARALANDIRMA UNION'DAN SONRA OLMALI. Ilk yazimda ROW_NUMBER iki
    # kolda AYRI AYRI hesaplaniyordu (ev partition'i + deplasman
    # partition'i), yani limit=5 isteyen cagiran takim basina 10 sonuc
    # aliyordu — canli veride olculdu (AS Eupen 10 mac). Tek-tarafli
    # fikstur kullanan ilk test bunu GORMEDI; testi de iki tarafli yaptim.
    rows = conn.execute(
        """SELECT takim, ftr, taraf FROM (
               SELECT takim, ftr, taraf, match_date,
                      ROW_NUMBER() OVER (PARTITION BY takim
                                         ORDER BY match_date DESC) AS sira
               FROM (
                   SELECT home_team AS takim, ftr, 'H' AS taraf, match_date
                   FROM matches WHERE league = ? AND ftr IS NOT NULL
                   UNION ALL
                   SELECT away_team, ftr, 'A', match_date
                   FROM matches WHERE league = ? AND ftr IS NOT NULL))
           WHERE sira <= ?
           ORDER BY takim, match_date""",
        (league, league, int(limit))).fetchall()
    out: dict[str, list[str]] = {}
    for takim, ftr, taraf in rows:
        out.setdefault(takim, []).append(
            "w" if ftr == taraf else ("d" if ftr == "D" else "l"))
    return out


# ---- Veri Yonetimi (v2 okuma sayfalari, 2026-08-11) ------------------------

# Aylik kredi tavani ve plan tahmini TEK YERDE. v1'de ikisi de app.py'de
# sabit yaziliydi ('~320 / 500' metni ve _tavan=500.0); SPA'ya kopyalanirsa
# I-05 sinifi ayrisma dogar. Bu tur ARTIK test_docs ile de kilitli
# (test_odds_api_tavani_TEK_KAYNAKLA_ayni): asagidaki sayi degisince onu
# ANLATAN cumleler de degismek ZORUNDA — 2026-08-24'te tam bu sinif
# yasandi, plan 500'den 20.000'e cikti ve dokuz yuzey bayat kaldi.
#
# 2026-08-24: ucretsiz 500 -> "20K" kademesi ($30/ay). Gecis gerekcesi
# olculdu: gunluk tuketim 42-44 kredi (22 ve 23 Agustos), yani aylik
# ~1.290 ihtiyac vs 500 plan = ~2,6x yapisal acik; kalan 71 kredi
# 25 Agustos aksami bitecekti ve o an SKOR cekimi de duracagi icin acik
# kuponlu maclar 72 saatte void olup kanit defterinden kalici duserdi.
ODDS_API_TAVAN = 20000
# Olcum YOKKEN gosterilen tahmin. Eski deger 320'ydi ve o, sezon ONCESI
# (mac yokken) olculmus tuketimdi; sezon acilinca gercek 42-44/gun cikti.
# Yeni deger OLCUMDEN gelir: ~43 x 30 ~= 1.290 -> 1.300.
ODDS_API_PLAN_TAHMINI = 1300
KOTA_BAYAT_SAAT = 24.0


# ---- Sonuclar sayfasi (oynanmis maclar + istatistikleri, 2026-08-15) ------
#
# EVREN: bir sezonun TUM oynanmis maclari. Ayni gercek mac veritabaninda
# IKI satir olabilir (canli akis + arsiv ikizi); birlestirme kurali saf
# `twin` modulundedir, gerekcesi orada yazili.
#
# SORGU SAYISI MAC SAYISINDAN BAGIMSIZ OLMALI. Mac-basina aday sorgusu
# olculdu ve REDDEDILDI: bir sezonluk kesitte 283 ms / 4.126 map_name
# cagrisi, toplu yolda 20 ms / 112 cagri. Bu dosyada mac-basina DB sorgusu
# ya da mac-basina map_name cagrisi ACMAK YASAKTIR.

# Kickoff'u gecmis ama sonucu gelmemis canli satir da listeye girer:
# "sistem bunu unuttu mu?" sorusunun cevabi skor YAZMADAN verilebilsin
# (Y-10 tespit-odakli doktrin — panel gosterir, duzeltmez).
SONUC_DURUMLARI = ("settled", "void")


def sonuc_ligleri(feeder: bool = False) -> list[str]:
    """Sonuclar sayfasinin lig kumesi — TEK KAYNAK value.PANEL_LEAGUES
    (akis + izleme ligleri; 2026-09-05'e kadar ACTIVE_LEAGUES idi).

    Literal liste YAZILMAZ (I-05 sinifi ayrisma): akis ligleri degisirse
    panel sessizce eski kumeyi gostermeye devam ederdi.

    Feeder VARSAYILAN KAPALI. Gerekce: (a) uc panel yuzeyi zaten
    `league NOT LIKE '%B'` suzuyor, (b) feeder satirlarinda tahmin ve kupon
    %100 bostur, (c) T1B/B1B `daily`de tazelenmez, yani bu sezona ait mac
    hic gostermeyebilirler. Acildiginda arayuz bunu ACIKCA yazar.
    """
    from . import backtest, value

    ligler = list(value.PANEL_LEAGUES)
    if feeder:
        for ust in value.PANEL_LEAGUES:
            alt = backtest.FEEDER_LEAGUE.get(ust)
            if alt:
                ligler.append(alt)
    return sorted(set(ligler))


def _gun(damga) -> str:
    """Damganin gun parcasi: '2026-08-09' ve '2026-08-09T18:30:00Z' -> ayni."""
    return str(damga)[:10]


def _kaydir(gun: str, n: int) -> str:
    return (datetime.strptime(gun, "%Y-%m-%d")
            + timedelta(days=n)).strftime("%Y-%m-%d")


def season_results(conn, sezon: str | None = None,
                   feeder: bool = False) -> dict:
    """Bir sezonun oynanmis maclari — canli/arsiv ikizleri BIRLESTIRILMIS.

    Kullanicinin tarih filtresi BURADA UYGULANMAZ; cagiran uc birlesmis
    liste uzerinde suzer. Sira onemli: filtre sorguya tasinsaydi ikizin bir
    ayagi pencere disinda kalip ayni mac hem birlesmis hem birlesmemis
    gorunebilirdi (ve ad evreni de pencereye baglanirdi — bkz. twin).
    """
    from . import twin

    kod = sezon or zaman.sezon_kodu()
    alt, ust = zaman.sezon_penceresi(kod)
    ligler = sonuc_ligleri(feeder)
    isaret = ",".join("?" for _ in ligler)

    # (1) CANLI satirlar. `date()` ZORUNLU: ham dize karsilastirmasi sinir
    # gunundeki tarih-only arsiv satirini sessizce dusurur
    # ('2026-07-01' >= '2026-07-01T00:00:00Z' -> 0).
    # ZAMANA BAGLI YUKLEM YOK — bilincli. Kickoff'u gecmis 'scheduled'
    # satirlar da CEKILIR ve "baslamis mi" suzgeci cagirana birakilir
    # (value.drop_started emsali: onbellek SONRASI her cizimde kosar).
    # Ilk yazimda sorgu `datetime(match_date) < datetime('now')` tasiyordu
    # ve sonuc TTL'siz onbellege giriyordu: 18:30 kickoff'lu bir mac
    # 18:00'de dolan pakete GIRMEZ, arada matches/predictions'a yazan is
    # olmadigi icin (fetch-closing yalnizca kickoff'u GECMEMIS maci hedefler)
    # ertesi sabah 09:00 daily'ye kadar ~15 saat listede HIC gorunmezdi ve
    # sayac "bekleyen: 0" diye OLUMLU bir yalan soylerdi — ustelik Veri
    # Yonetimi'nin ayni adli (onbelleksiz) sayaci 1 derken.
    canli = conn.execute(
        f"""SELECT id, league, match_date, home_team, away_team,
                   fthg, ftag, ftr, status, void_reason
            FROM matches
            WHERE source = 'the-odds-api'
              AND status IN ({','.join('?' * (len(SONUC_DURUMLARI) + 1))})
              AND date(match_date) >= ? AND date(match_date) < ?
              AND league IN ({isaret})
            ORDER BY league, match_date, id""",
        (*SONUC_DURUMLARI, "scheduled", alt, ust, *ligler)).fetchall()

    # (2) ARSIV satirlari. Pencere +-1 gun GENIS cekilir ki sinir gunundeki
    # ikiz aday olabilsin; pencere DISINDAKI arsiv satiri kendi basina bir
    # varlik olarak listeye GIRMEZ (asagida `_icerde`).
    arsiv = conn.execute(
        f"""SELECT id, league, match_date, home_team, away_team, season,
                   fthg, ftag, ftr, hthg, htag, htr, hc, ac,
                   xg_h, xg_a, xg_source, hy, ay, hr, ar
            FROM matches
            WHERE source <> 'the-odds-api' AND status = 'finished'
              AND ftr IS NOT NULL
              AND date(match_date) >= date(?, ?) AND date(match_date) < date(?, ?)
              AND league IN ({isaret})
            ORDER BY league, match_date, id""",
        (alt, f"-{twin.GUN_TOLERANSI} day", ust, f"+{twin.GUN_TOLERANSI} day",
         *ligler)).fetchall()

    # (3) AD KOPRUSU — lig basina, SEZONUN TAMAMINDAN, TEK lig kodundan.
    # Ayni donguden IKI sey turer: ad evreni ve ARSIV UFKU (ligin elimizdeki
    # EN YENI arsiv gunu). Ufuk EK SORGU ACMAZ — satirlar zaten cekildi.
    # Kavramin tanimi football_data_uk.arsiv_ufku docstring'indedir; burada
    # sorgu yerine bellekteki satirlardan turetilir cunku panelin arsiv
    # evreni DAHA GENISTIR (source <> 'the-odds-api', yani api-football
    # satirlari da dahil) ve sezon penceresiyle sinirlidir.
    evrenler: dict[str, set] = {}
    ufuk: dict[str, str] = {}
    for r in arsiv:
        evrenler.setdefault(r[1], set()).update((r[3], r[4]))
        g_arsiv = _gun(r[2])
        if g_arsiv and g_arsiv > ufuk.get(r[1], ""):
            ufuk[r[1]] = g_arsiv
    kopruler = {
        lg: twin.bridge_names(
            {r[3] for r in canli if r[1] == lg} | {r[4] for r in canli if r[1] == lg},
            evren)
        for lg, evren in evrenler.items()
    }

    # (4) Gun indeksi: (lig, gun) -> arsiv satir indisleri (sirali).
    gun_ix: dict[tuple, list[int]] = {}
    for i, r in enumerate(arsiv):
        gun_ix.setdefault((r[1], _gun(r[2])), []).append(i)

    # 1. GECIS — her canli satir icin aday cozumu (henuz sahiplenme YOK).
    talep: list[tuple] = []
    for r in canli:
        lg, mdate, ev, dep = r[1], r[2], r[3], r[4]
        kopru = kopruler.get(lg, {})
        ev_c, ev_g = kopru.get(ev, (None, "eslesme yok"))
        dep_c, dep_g = kopru.get(dep, (None, "eslesme yok"))
        g = _gun(mdate)
        aday_ix = [i for d in range(-twin.GUN_TOLERANSI, twin.GUN_TOLERANSI + 1)
                   for i in gun_ix.get((lg, _kaydir(g, d)), [])]
        aday_ix.sort()                      # determinizm (tekillik zaten var)
        idx, gerekce = twin.match_twin(
            ev_c, dep_c, [(arsiv[i][3], arsiv[i][4]) for i in aday_ix])
        if idx is None and lg not in evrenler:
            # Ligin bu sezonda HIC arsiv satiri yok: sebep ad ya da gun
            # degil, KAYNAGIN KENDISI. football-data yeni sezon dosyalarini
            # gec acar — bu beklenen durumdur, ariza degil.
            gerekce = twin.ARSIV_KAPALI
        elif gerekce == twin.ESLESMEDI and g > ufuk.get(lg, g):
            # Arsiv AKIYOR ama bu tarihe gelmedi. Aday listesi BOS DEGIL
            # (+-1 gun toleransi komsu gunun satirlarini iceri aliyor), o
            # yuzden match_twin KAYNAK_YOK dalina hic girmez ve "eslesmedi"
            # der — operatoru var olmayan bir ad sorununu aramaya gonderir.
            # Gercek vaka: 25.08 SP1 Valencia-Real Betis, FD'nin SP1 2627
            # dosyasi 24.08'de bitiyordu (Hakan bildirdi, 2026-08-26).
            #
            # IKI GUARD DA ZORUNLU:
            #  - `gerekce == ESLESMEDI`: AD_COZULMEDI ve COKLU_ADAY GERCEK
            #    sorunlardir ve ayni gunde olusabilirler; yutulmamalilar.
            #  - `>` (`>=` DEGIL): ufuk gunundeki gercek bir eslesmeme
            #    "arsiv geride" diye temize cikmamali.
            #  - varsayilan `g` (BOS DIZE DEGIL): bu dala ulasildiginda
            #    `lg in evrenler` garantidir, ama ligin TUM arsiv gunleri
            #    cozulemezse `ufuk` anahtari yine de olusmaz; "" varsayilani
            #    `g > ""` ile HER seyi yutardi. `g > g` False -> ufuk
            #    bilinmiyorsa etiket ESLESMEDI kalir (fail-closed).
            #
            # OLCULEN SINIR — IC BOSLUK KAPSAM DISI: arsivde 21 ve 23 varsa
            # ama 22 yoksa, 22'deki mac icin ufuk (23) >= g (22) oldugu icin
            # etiket ESLESMEDI kalir. Bilincli: ufkun OTESI kanitlanabilir
            # ("hicbir satir o gune ulasmadi"), ic bosluk kanitlanamaz —
            # o gun yayinlanmamis da olabilir, gercekten atlanmis da.
            # Fail-closed taraf ESLESMEDI'dir (daha fazla inceleme ister).
            #
            # KENDINI DUZELTIR: dosya ilerleyince ufuk buyur, etiket yeniden
            # hesaplanir ve ad sorunu GERCEKTEN varsa o zaman gorunur.
            gerekce = twin.ARSIV_GERIDE
        talep.append((r, None if idx is None else aday_ix[idx], gerekce,
                      (ev_g, dep_g)))

    # 2. GECIS — TERS YON TEKILLIGI (fail-closed). twin.match_twin yalnizca
    # "bir canli satira kac arsiv adayi uyuyor"u olcer; ayni ARSIV satirini
    # iki canli satirin talep etmesini goremez. Gercek senaryo: mac ertelenir
    # ve saglayici YENI external_id ile yeni satir acar — db._align_renamed'in
    # R1 (ayni external_id) ve R2 (TAM AYNI kickoff ani) kurallarinin ikisi de
    # tutmaz, eski satir 'scheduled' olarak defterde kalir. Iki satir da ayni
    # adlari tasidigi icin ayni arsiv ikizine eslesir ve tek gercek mac
    # sayfada IKI kez, ikisi de "iki kaynak dogruladi" rozetiyle gorunurdu —
    # yani sayfanin var olma sebebi olan Y-02 cift sayimi tam da
    # "birlestirildi" denen yerde geri gelirdi.
    sahip_sayisi: dict[int, int] = {}
    for _, ix, _, _ in talep:
        if ix is not None:
            sahip_sayisi[ix] = sahip_sayisi.get(ix, 0) + 1

    kullanilan: set[int] = set()
    varliklar = []
    sapma = 0
    for r, ix, gerekce, ad_g in talep:
        if ix is not None and sahip_sayisi[ix] > 1:
            ix, gerekce = None, twin.COKLU_SAHIP     # coklukta kimse almaz
        ikiz = None
        if ix is not None:
            ikiz = arsiv[ix]
            kullanilan.add(ix)
            if ikiz[5] and str(ikiz[5]) != kod:
                sapma += 1
        varliklar.append(_varlik(r, ikiz, gerekce, ad_g))

    for i, r in enumerate(arsiv):
        if i in kullanilan or not (alt <= _gun(r[2]) < ust):
            continue
        varliklar.append(_varlik(None, r, "yalniz-arsiv", None))
        if r[5] and str(r[5]) != kod:
            sapma += 1

    _olasi_ikiz_isaretle(varliklar)
    varliklar.sort(key=lambda v: (v["tarih"] or "", v["lig"], v["ev"] or ""),
                   reverse=True)
    return {
        "sezon": kod, "pencere": {"bas": alt, "bit": ust},
        "ligler": ligler, "maclar": varliklar,
        "tahminler": _sonuc_tahminleri(conn, [v["canli_id"] for v in varliklar
                                              if v["canli_id"]]),
        "sezon_kolon_sapmasi": sapma,
    }


def _varlik(canli, ikiz, gerekce: str, ad_gerekce) -> dict:
    """Tek gercek mac. ALAN -> KAYNAK secimi burada, gerekcesi her satirda.

    Kural (kirmizi takim turunda ozellikle tartisildi): korner, kart ve
    ilk yari YALNIZ arsiv ikizinden okunur. Canli satirdaki ayni kolonlar
    settle.sync_match_stats'in GEVSEK ikiz kararinin bir KOPYASIDIR ve
    `hc_source` diye bir kolon YOKTUR — panel ikizi reddetmisken o kopyayi
    gostermek "dogrulanmis olcum" izlenimi satar. Eksik olcum yanlis
    olcumden iyidir.
    """
    c_skor = (canli[5], canli[6]) if canli and canli[5] is not None else None
    a_skor = (ikiz[6], ikiz[7]) if ikiz and ikiz[6] is not None else None
    celiskili = bool(c_skor and a_skor and c_skor != a_skor)
    skor = c_skor or a_skor
    durum = (canli[8] if canli else "finished")
    if canli and durum == "scheduled":
        durum = "bekliyor"
    return {
        "canli_id": canli[0] if canli else None,
        "arsiv_id": ikiz[0] if ikiz else None,
        "lig": (canli or ikiz)[1],
        # Saat YALNIZ canlidan gelebilir: arsiv satirlari TARIH-ONLY'dir.
        "tarih": canli[2] if canli else ikiz[2],
        # Takim adi arsiv (model) evreninden — tum tarihsel sayfalar onu
        # kullanir ve arma eslesmesi de o evrende kurulu.
        "ev": ikiz[3] if ikiz else canli[3],
        "dep": ikiz[4] if ikiz else canli[4],
        "ev_gol": skor[0] if skor else None,
        "dep_gol": skor[1] if skor else None,
        "sonuc": (canli[7] if canli and canli[7] else (ikiz[8] if ikiz else None)),
        "skor_celiskili": celiskili,
        "canli_skor": c_skor, "arsiv_skor": a_skor,
        "iy_ev": ikiz[9] if ikiz else None,
        "iy_dep": ikiz[10] if ikiz else None,
        "iy_sonuc": ikiz[11] if ikiz else None,
        "korner_ev": ikiz[12] if ikiz else None,
        "korner_dep": ikiz[13] if ikiz else None,
        "xg_ev": ikiz[14] if ikiz else None,
        "xg_dep": ikiz[15] if ikiz else None,
        "xg_kaynak": ikiz[16] if ikiz else None,
        # KART (2026-09-06, Hakan "kart bilgilerini ekleyelim"): korner ile
        # AYNI sozlesme — yalniz arsiv ikizinden. Canli satirdaki hy/ay/hr/ar
        # settle.sync_match_stats'in kopyasidir (_KOL demeti) ve ikiz
        # reddedilmisken o kopya "dogrulanmis olcum" gibi gosterilmez.
        # Puan araligi (sari 1 / kirmizi 2, Ingiliz ikinci-sari bandi)
        # BURADA HESAPLANMAZ: settle.kart_puan_araligi tek kaynak, panel_api
        # onu cagirir (ikinci kopya acilmaz).
        "sari_ev": ikiz[17] if ikiz else None,
        "sari_dep": ikiz[18] if ikiz else None,
        "kirmizi_ev": ikiz[19] if ikiz else None,
        "kirmizi_dep": ikiz[20] if ikiz else None,
        "sezon": ikiz[5] if ikiz else None,
        "durum": durum,
        "void_gerekce": canli[9] if canli else None,
        "ikiz": gerekce,
        "ad_gerekce": ad_gerekce,
        "olasi_ikiz": False,
    }


def _olasi_ikiz_isaretle(varliklar) -> None:
    """Eslesmemis satirlar arasinda ad-token kesisimi olanlari SERHLER.

    Otomatik birlestirme YOK, sayac degismez (twin.olasi_ikiz docstring'i).
    Amac: kopru kirildiginda (terfi eden takim, saglayici ad hatasi) ayni
    mac iki satir olarak kalir ve kullanici iliskiyi goremez.
    """
    from . import twin

    # (lig, gun) KOVALARINA ayrilir. Naif cift dongusu O(n^2)'dir ve
    # OLCULDU: kopruyu tumden kiran sentetik bir ligde 600 acik satir
    # 179.700 cift / 2,14 sn uretiyordu — kullanicinin bekledigi sure
    # birlestirmenin KALITESINDEN degil, eslesmemenin MIKTARINDAN
    # buyuyordu. Karsilastirma zaten yalnizca ayni lig + ±1 gun icinde
    # anlamli oldugu icin kovalama kayipsizdir.
    canli_kova: dict[tuple, list] = {}
    arsiv_kova: dict[tuple, list] = {}
    for v in varliklar:
        if v["ikiz"] == twin.ESLESTI:
            continue
        hedef = canli_kova if v["canli_id"] else arsiv_kova
        hedef.setdefault((v["lig"], _gun(v["tarih"])), []).append(v)

    for (lg, gun), canlilar in canli_kova.items():
        for d in (-1, 0, 1):                 # twin.GUN_TOLERANSI penceresi
            for b in arsiv_kova.get((lg, _kaydir(gun, d)), ()):
                for a in canlilar:
                    if twin.olasi_ikiz(a["ev"], a["dep"], b["ev"], b["dep"]):
                        a["olasi_ikiz"] = b["olasi_ikiz"] = True


def _sonuc_tahminleri(conn, canli_idler) -> dict[int, dict]:
    """{mac_id: {'model':..., 'H':p,'D':p,'A':p}} — mac basina TEK etiket.

    Y-01: farkli model etiketleri ORTALANMAZ. Mac basina, `fallback=0` olan
    1x2 satirlari arasindan EN SON yazilan (created_at, model) cifti secilir
    ve o etiketin UC sonucu birlikte alinir; ucu tam degilse tahmin
    gosterilmez (eksik olasilik dagilimi cizilmez).

    `fallback=1` satirlari BILEREK disarida: takim varsayilan gucle
    derecelendirilmis demektir ve o tahmin bir isabet kaniti sayilamaz.
    """
    if not canli_idler:
        return {}
    out: dict[int, dict] = {}
    ham: dict[int, dict] = {}
    for i in range(0, len(canli_idler), 400):      # SQLite degisken siniri
        parca = canli_idler[i:i + 400]
        isaret = ",".join("?" for _ in parca)
        for mid, outcome, prob, model, olusma in conn.execute(
                f"""SELECT match_id, outcome, prob, model, created_at
                    FROM predictions
                    WHERE market = '1x2' AND fallback = 0
                      AND match_id IN ({isaret})""", parca):
            anahtar = (str(olusma), str(model))
            kayit = ham.setdefault(mid, {})
            kayit.setdefault(anahtar, {})[outcome] = prob
    for mid, etiketler in ham.items():
        anahtar = max(etiketler)                   # (created_at, model) — en son
        p = etiketler[anahtar]
        if set(p) == {"H", "D", "A"}:
            out[mid] = {"model": anahtar[1], **p}
    return out


def sonuc_sezonlari(conn, feeder: bool = False) -> list[str]:
    """Secilebilir sezon kodlari (yeniden eskiye), ICINDE BULUNULAN dahil.

    Icinde bulunulan sezon defterde `season` kolonuyla temsil edilmeyebilir
    (canli satirlarda o kolon NULL, arsiv dosyasi da sezon basinda henuz
    acilmamis olabilir) — bu yuzden turetilen kod kumeye HER ZAMAN eklenir.
    Aksi halde sezonun ilk haftalarinda secici bos ya da 'gecen sezon'da
    acilirdi.
    """
    ligler = sonuc_ligleri(feeder)
    isaret = ",".join("?" for _ in ligler)
    kodlar = {r[0] for r in conn.execute(
        f"""SELECT DISTINCT season FROM matches
            WHERE season IS NOT NULL AND league IN ({isaret})""", ligler)
        if r[0]}
    kodlar.add(zaman.sezon_kodu())
    return sorted(kodlar, reverse=True)


def donem_istatistikleri(conn, arsiv_id: int) -> dict | None:
    """Macin yari bazli istatistigi (api-football) — YALNIZ ARSIV ikizinden.

    None: hic cekilmedi. `bos=True`: cekildi, saglayicida yok (isaret
    satiri). Donem degeri None: o donem saglayicida yok (yari listesi
    olmayan sezon). Kolon listesi donem_istatistik.KOLONLAR — ikinci
    kopya yazilmaz. Detay ucu icindir; liste yukune BILEREK girmez.
    """
    from .donem_istatistik import DONEMLER, KOLONLAR, TABLO_KOLONLARI

    try:
        rows = conn.execute(
            f"""SELECT donem, fixture_id, kaynak, cekim, {', '.join(TABLO_KOLONLARI)}
                FROM donem_istatistik WHERE match_id = ?""", (arsiv_id,)).fetchall()
    except sqlite3.OperationalError as e:
        # TABLO HENUZ YOK: init_db yalniz YAZAN sureclerde kosar (daily),
        # panel API salt-okurdur — dagitimdan ilk daily'ye kadar tablo
        # olmayabilir. None = 'hic cekilmedi' hali (kullanici bunu okur),
        # 500 degil. Baska OperationalError YUTULMAZ.
        if "no such table" not in str(e):
            raise
        return None
    if not rows:
        return None
    donemler: dict[str, dict | None] = {d: None for d in DONEMLER}
    kunye: dict = {}
    for r in rows:
        donem = str(r[0])
        kunye = {"fixture_id": r[1], "kaynak": r[2], "cekim": r[3]}
        degerler = dict(zip(TABLO_KOLONLARI, r[4:]))
        if all(v is None for v in degerler.values()):
            continue
        donemler[donem] = {"ev": {g: degerler[f"ev_{g}"] for g in KOLONLAR},
                           "dep": {g: degerler[f"dep_{g}"] for g in KOLONLAR}}
    return {**kunye, "bos": donemler.get("mac") is None, "donemler": donemler}


def match_ledger(conn, match_id: int) -> list[tuple]:
    """Macin status_log satirlari (yeniden eskiye) — Y-10 defteri.

    Skor geriye donuk DEGISTIRILMEZ; defter yalniz NE OLDUGUNU anlatir
    (gec-sonuc, score-unverified, score-single-source, cift-maruziyet...).
    """
    return conn.execute(
        """SELECT new_status, source, reason, detected_at FROM status_log
           WHERE match_id = ? ORDER BY detected_at DESC, id DESC""",
        (int(match_id),)).fetchall()


def match_predictions(conn, match_id: int) -> list[tuple]:
    """Macin TUM market tahminleri (detay karti) — en son etiketten.

    Liste gorunumu yalniz 1x2 tasir (_sonuc_tahminleri); detayda market
    ayrimi anlamlidir. Etiket secimi ayni kuralla yapilir: mac basina EN
    SON yazilan (created_at, model), farkli etiketler ORTALANMAZ.
    """
    satirlar = conn.execute(
        """SELECT market, outcome, prob, model, created_at, fallback, w_eff
           FROM predictions WHERE match_id = ?""", (int(match_id),)).fetchall()
    if not satirlar:
        return []
    # ETIKET MARKET BASINA SECILIR — mac basina DEGIL. Ilk yazim mac basina
    # tek (created_at, model) secip filtreliyordu ve GERCEK VERIDE kirildi
    # (mac 8909, yerel defter): predict_league TEK kosumda IKI etiket yazar
    # ve created_at IKISINDE DE AYNIDIR — 1x2/totals/btts/corners/ht_1x2
    # `model_name` ile, ht_ft ise kendi soy etiketiyle
    # ('...+xgb-a0.5' vs '...+xgb-a0.5+htft-c1e'). Esit damgada max() beraberligi
    # LEKSIKOGRAFIK kirar ve ek-son ekli etiket DAIMA buyuktur, yani detay
    # karti 1X2/Ust-Alt/KG/Korner'i TAMAMEN dusurup yalnizca IY/MS'yi
    # gosteriyordu — ustelik liste satiri (market='1x2' suzen
    # _sonuc_tahminleri) DOGRU etiketi gosterdigi icin ayni ekranda iki
    # farkli cevap cikiyordu.
    #
    # Y-01 ("eski surumleri ortalamasin") IHLAL EDILMEZ: market ICINDE
    # yine TEK etiket kalir; degisen sey, birbirini TAMAMLAYAN iki modelin
    # birbirini elememesidir.
    en_son: dict[str, tuple] = {}
    for r in satirlar:
        market, anahtar = str(r[0]), (str(r[4]), str(r[3]))
        if market not in en_son or anahtar > en_son[market]:
            en_son[market] = anahtar
    return sorted((r for r in satirlar
                   if (str(r[4]), str(r[3])) == en_son[str(r[0])]),
                  key=lambda r: (str(r[0]), _outcome_sirasi(str(r[1]))))


# Sonuc kodlarinin HAM alfabetik sirasi ekranda 1X2'yi "2 / X / 1" diye
# dizer (A < D < H) — tarayicida goruldu. Bilinen sonuclar OKUNMA sirasina
# alinir; bilinmeyen kod sona duser ve kendi icinde alfabetik kalir.
_OUTCOME_SIRA = {"H": 0, "D": 1, "A": 2, "yes": 0, "no": 1}


def _outcome_sirasi(outcome: str) -> tuple:
    if outcome in _OUTCOME_SIRA:
        return (_OUTCOME_SIRA[outcome], outcome)
    if outcome.startswith(("over", "under")):
        # Once cizgi (2.5 < 9.5), sonra ust/alt: ayni cizginin iki yakasi
        # yan yana okunur.
        cizgi = outcome[4:] if outcome.startswith("over") else outcome[5:]
        try:
            return (3, float(cizgi), 0 if outcome.startswith("over") else 1)
        except ValueError:
            return (9, outcome)
    return (9, outcome)


def coupon_leg_counts(conn, canli_idler) -> dict[int, int]:
    """{mac_id: kupon ayak sayisi} — ONBELLEGE ALINMAZ.

    `coupons`/`coupon_legs` icin revizyon sayaci YOKTUR (O-13 trigger'lari
    yalnizca matches/odds/predictions'ta), yani bu sayilari sonuc
    onbellegine koymak onlari kalici olarak bayatlatirdi. Kuponlarim v2 de
    ayni sebeple onbelleksizdir — emsale uyulur.
    """
    if not canli_idler:
        return {}
    out: dict[int, int] = {}
    for i in range(0, len(canli_idler), 400):
        parca = canli_idler[i:i + 400]
        isaret = ",".join("?" for _ in parca)
        for mid, n in conn.execute(
                f"""SELECT match_id, COUNT(*) FROM coupon_legs
                    WHERE match_id IN ({isaret}) GROUP BY match_id""", parca):
            out[int(mid)] = int(n)
    return out


def quota_status(conn, tavan: int = ODDS_API_TAVAN,
                 plan_tahmini: int = ODDS_API_PLAN_TAHMINI,
                 bayat_esik_h: float = KOTA_BAYAT_SAAT, now=None) -> dict:
    """The Odds API aylik kota durumu — app.py'deki UI-ici mantigin tasinmisi.

    Kota bir OLCUMDUR: odds_api.record_quota her cekimde saglayicinin
    x-requests-remaining basligini meta'ya yazar. Olcum yoksa (henuz cekim
    yapilmamis) 'plan' moduna duser ve YALNIZ tahmin gosterilir — uydurma
    bir kalan sayisi basilmaz.

    int-parse hatalari YUTULUR (v1 aynen boyle): bozuk meta degeri paneli
    dusurmemeli, olcumsuz duruma dusurmeli.
    """
    from . import db

    ham_kalan = db.get_meta(conn, "odds_api_remaining")
    ham_kul = db.get_meta(conn, "odds_api_used")
    zaman = db.get_meta(conn, "odds_api_quota_at")

    def _int(v):
        try:
            return int(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    kalan, kullanilan = _int(ham_kalan), _int(ham_kul)
    bayat = False
    if kalan is not None and zaman:
        simdi = now or pd.Timestamp.now(tz="UTC")
        try:
            yas = (simdi - pd.Timestamp(zaman)).total_seconds() / 3600.0
            bayat = yas > bayat_esik_h
        except (ValueError, TypeError):
            bayat = True          # cozulemeyen damga bayat sayilir
    return {
        "mod": "olcum" if kalan is not None else "plan",
        "kalan": kalan, "tavan": tavan, "kullanilan": kullanilan,
        "olcum_zamani": zaman, "bayat": bayat,
        "bayat_esik_saat": bayat_esik_h, "plan_tahmini": plan_tahmini,
    }
