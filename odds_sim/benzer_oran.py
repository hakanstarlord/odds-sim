"""Benzer oranlı geçmiş maçlar (2026-08-30, Hakan isteği: "fikir versin").

PANEL BİLGİSİDİR, değer iddiası taşımaz ve TAŞIYAMAZ: bu yöntemin bahis
stratejisi olarak 74.070 maçlık walk-forward simülasyonu 5/5 varyantta
NEGATİF ölçtü (arastirma/oran_kopya_simulasyon.py; rapor
raporlar/oran_komsulugu_arastirmasi_2026-08-30.md §6 — MS-kopyala
−%0,38, upset-kopyala −%1,96, gol-kopyala −%1,21). Hakan bunu BİLEREK
istedi: "çoğunlukla tutacak diye bir şey yok, maksat fikir versin".
Kupon akışına giriş yolu YOKTUR ve SPA dipnotu simülasyon sonucunu söyler.

Veri: data/Matches_ext.csv — 230K maç, 2000-2025, DONUK arşiv (xgabora
ÖLÜ; oran_egri ile aynı kaynak). Süreç-ömürlü memo (backtest_stream
emsali: donuk dosya, mtime izlenmez); dosya yoksa/bozuksa BOŞ döner —
maç detayı DÜŞMEZ, bölüm çizilmez (iyms_nesine dayanıklılık ilkesi).

CANLI DEFTER UZANTISI (2026-09-04, Hakan: "verilerimiz sürekli
güncellensin"): arşiv 2025-06-01'de biter; kesitten SONRAKİ bitmiş maçlar
kendi veritabanımızdan eklenir — football-data günlük tazelemesinin yazdığı
`avg` (piyasa ortalaması; C'siz = pre-closing, arşivin OddHome kolonuyla
aynı sınıf) 1X2 satırları + FD'nin İY skoru. Kesit ARŞİVDEN ÖLÇÜLÜR
(MatchDate max), elle yazılmaz — çift sayım yapısal olarak imkânsız.
`benzer_maclar(conn=...)` verilirse uzantı havuza katılır; odds-api fikstür
satırları `avg` taşımadığı için FD ikizi iki kez sayılmaz. Memo anahtarı
(DB dosyası, kesit, rev_matches, rev_odds): FD tazelemesi satır yazınca
kendiliğinden tazelenir. Bet365 havuzu (bet365_maclar) zaten canlıydı.

İKİZ UZANTISI (2026-09-04, Hakan: "1'i uygula, ikizi ekle"): FD günler
geride kalabilir (T1 en çok). Bitmiş odds-api fikstürleri (settle skoru
yazınca `settled`) FD ikizi HENÜZ yoksa havuza girer — fiyatı
`oran_egri.piyasa_1x2_fiyat` (son çekimin bürolar-ortası ortalaması; canlı
profillerle AYNI büyüklük), İY skoru BİLEREK boş (ALAN→KAYNAK sözleşmesi:
İY yalnız FD ikizinden). İkiz kararı panelin `twin` köprüsüyle
(fail-closed): FD satırı ±GUN_TOLERANSI gün içinde TEKİL eşleşiyorsa
odds-api satırı ALINMAZ (FD sürümü havuzda); köprü belirsizse
(çoklu aday / ad çözülmedi ama aday var) da alınmaz — çift sayım yerine
eksik. FD gelince ikiz ESLESTI olur, odds-api satırı kendiliğinden düşer,
FD satırı (İY'li) devralır. Bet365 modu değişmez: odds-api'de bet365
satırı yoktur (yapısal).

Benzerlik: proportional devig (pH, pD) uzayında L1 mesafe — "oranların
aynısı ya da çok yakını"nın sürekli hâli (oran_egri'nin 24 hücresinden
daha ince; buradaki iş GÖSTERİM olduğu için en yakınlar sıralı gelir).

Özet frekanslar 2026-08-30 akşamı genişledi (Hakan "önerilen sırada
uygula"): İY/MS 9-sınıf dağılımı (sınıf adları oran_egri.SINIFLAR TEK
kaynağından — radar/karneyle aynı dil), en sık skorlar, komşu YAKINLIK
özeti (uç bir profil girildiğinde "200 komşu" aslında uzaktır ve bunu
söylememek özeti yanıltıcı kılar — dürüstlük ilkesi) ve lig süzgeci.
Hepsi BETİMSELDİR; hesap iki havuzun ortak gövdesinde (_govde) — aynı
frekans iki yerde ayrı yazılırsa sessizce ayrışır (BenzerOzet dersi).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import db, fmt
from .oran_egri import SINIFLAR

DOSYA_ADI = "Matches_ext.csv"
OZET_K = 200      # özet frekanslar en yakın 200 komşudan (frekans anlamlı)
ORNEK_N = 8       # varsayılan örnek maç sayısı (API tavanı panel_api'de)
SKOR_N = 6        # listelenen en sık skor sayısı (kalanı "diğer" payı)
_KOLONLAR = ["Division", "MatchDate", "HomeTeam", "AwayTeam",
             "FTHome", "FTAway", "HTHome", "HTAway",
             "OddHome", "OddDraw", "OddAway"]

_MEMO: dict = {"yol": None, "veri": None}


def _yukle() -> pd.DataFrame | None:
    """Arşivi bir kez yükler (donuk dosya — mtime izlenmez); yoksa None."""
    yol = db.DB_PATH.parent / DOSYA_ADI
    if _MEMO["yol"] == str(yol) and _MEMO["veri"] is not None:
        return _MEMO["veri"]
    try:
        df = pd.read_csv(yol, usecols=_KOLONLAR)
    except (OSError, ValueError):
        return None
    df = df.dropna(subset=["OddHome", "OddDraw", "OddAway",
                           "FTHome", "FTAway"])
    df = df[(df.OddHome > 1.0) & (df.OddDraw > 1.0) & (df.OddAway > 1.0)]
    inv = 1.0 / df[["OddHome", "OddDraw", "OddAway"]].to_numpy()
    p = inv / inv.sum(axis=1)[:, None]
    df = df.reset_index(drop=True)
    df["pH"], df["pD"] = p[:, 0], p[:, 1]
    _MEMO["yol"], _MEMO["veri"] = str(yol), df
    return df


CANLI_EK_BURO = "avg"   # FD AvgH/D/A → piyasa ortalaması (arşivle aynı sınıf)

# ORAN TURU (2026-09-06, Hakan: "açılış ve kapanış oranlarını kaydedip arşiv
# oluşturalım, oran aramada filtreleyelim"). Üç havuz, ÜÇ AYRI SINIF:
#   erken   — football-data'nın C'siz fotoğrafı (cuma/salı öğleden sonra;
#             ne açılış ne kapanış) — 2000-2025 arşivi + canlı uzantı (bugünkü
#             havuz, değişmedi);
#   kapanis — football-data'nın C'li KAPANIŞ ortalaması (`avgc`, 2019-20'den
#             beri altı ana lig; CLOSING_1X2_COLUMNS) + kendi yörüngemizin
#             kickoff öncesi son fotoğrafı (oran_yorungesi, ≤3 sa; FD ufkunun
#             ÖTESİNDEKİ maçlar — çift sayım yok);
#   ilk     — kendi yörüngemizin İLK fotoğrafı (maçın bültene girdiği an;
#             2026-09-04'ten beri, kickoff'tan ort. ~6 gün önce — gerçek piyasa
#             açılışı DEĞİL, dürüst adı 'ilk görüş').
# HAREKET = p1(kapanış) − p1(erken/ilk) olasılık puanı (proportional devig):
# pozitif = para eve gitmiş. Yalnız çifti olan satırda; 'ev'/'dep' süzgeci
# HAREKET_ESIK'i aşanları bırakır. Gerçek piyasa AÇILIŞI hiçbir kaynakta yok.
TURLER = ("erken", "kapanis", "ilk")
# Bet365 havuzunun turleri: 'ilk' yok (kendi ilk gorusumuz konsensus),
# yerine 'acilis' var — buronun KENDI ilk fiyati (buro_yorungesi, 2026-09-06).
B365_TURLER = ("erken", "kapanis", "acilis")
KAPANIS_BURO = "avgc"
HAREKET_ESIK = 0.01           # 1 olasılık puanı
KAPANIS_PENCERE_SAAT = 3.0    # monitor'un CLV kapanış penceresiyle aynı
_TUR_MEMO: dict = {"anahtar": None, "kapanis": None, "ilk": None}
_EK_MEMO: dict = {"anahtar": None, "veri": None, "birlesik": None, "ikiz_n": 0}


def _db_dosyasi(conn) -> str:
    """Bağlantının dosya yolu — memo anahtarı; id(conn) istek başına
    değişir (panel_api her istekte yeni bağlantı), yol değişmez."""
    row = conn.execute("PRAGMA database_list").fetchone()
    return str(row[2]) if row else ""


def _ikiz_ek(conn, kesit: str, fd: pd.DataFrame) -> pd.DataFrame:
    """FD ikizi HENÜZ OLMAYAN bitmiş odds-api fikstürleri (modül docstring'i).

    `fd` = _fd_ek çıktısı (havuzdaki FD satırları): ikiz adayları ve lig
    başına ad evreni ondan kurulur — ek sorgu YOK, havuzda OLMAYAN bir FD
    satırı ikiz sayılmaz (çift sayım ancak havuzdaki satırla olur).
    """
    import datetime as _dt

    from . import oran_egri, twin

    rows = conn.execute(
        """SELECT id, league, substr(match_date, 1, 10), home_team, away_team,
                  fthg, ftag
           FROM matches
           WHERE source = 'the-odds-api' AND status = 'settled'
                 AND ftr IS NOT NULL AND fthg IS NOT NULL AND ftag IS NOT NULL
                 AND substr(match_date, 1, 10) > ?
           ORDER BY match_date, id""", (kesit,)).fetchall()
    if not rows:
        return pd.DataFrame(columns=_KOLONLAR)
    fiyat = oran_egri.piyasa_1x2_fiyat(conn, [int(r[0]) for r in rows])
    # lig basina FD ad evreni + gun indeksi (havuzdaki FD satirlari)
    evren: dict[str, set] = {}
    gun_ix: dict[tuple, list[tuple]] = {}
    if not fd.empty:
        for lg, gun, ev, dep in zip(fd.Division, fd.MatchDate, fd.HomeTeam, fd.AwayTeam):
            evren.setdefault(str(lg), set()).update((str(ev), str(dep)))
            gun_ix.setdefault((str(lg), str(gun)[:10]), []).append((str(ev), str(dep)))
    kopruler = {
        lg: twin.bridge_names({r[3] for r in rows if r[1] == lg}
                              | {r[4] for r in rows if r[1] == lg}, ev)
        for lg, ev in evren.items()}

    def _kaydir(g: str, d: int) -> str:
        try:
            return (_dt.date.fromisoformat(g) + _dt.timedelta(days=d)).isoformat()
        except ValueError:
            return g

    cikti = []
    for mid, lg, gun, ev, dep, fthg, ftag in rows:
        f = fiyat.get(int(mid))
        if f is None:
            continue
        kopru = kopruler.get(lg, {})
        ev_c = kopru.get(ev, (None, ""))[0]
        dep_c = kopru.get(dep, (None, ""))[0]
        adaylar = [a for d in range(-twin.GUN_TOLERANSI, twin.GUN_TOLERANSI + 1)
                   for a in gun_ix.get((lg, _kaydir(gun, d)), [])]
        idx, gerekce = twin.match_twin(ev_c, dep_c, adaylar)
        # Yalniz POZITIF 'ikiz yok' hallerinde al: aday hic yok ya da adaylar
        # koprulu adla tutmadi. ESLESTI (FD havuzda) / COKLU_ADAY / AD_COZULMEDI
        # (aday var, ad kopruden gecmedi) -> alinmaz (fail-closed: cift sayim
        # yerine eksik).
        if idx is not None or gerekce not in (twin.KAYNAK_YOK, twin.ESLESMEDI):
            continue
        cikti.append((lg, gun, ev, dep, fthg, ftag, None, None, f[0], f[1], f[2]))
    return pd.DataFrame(cikti, columns=_KOLONLAR)


def _canli_ek(conn, kesit: str) -> pd.DataFrame:
    """Arşiv kesitinden SONRAKİ bitmiş maçlar, arşivle AYNI kolonlarda.

    Havuz: `odds(bookmaker='avg', market='1x2', fetched_at='closing')` —
    FD tazelemesinin piyasa-ortalaması satırları — + `matches`in skor/İY
    kolonları. Kesit günü dahil DEĞİL (o gün arşivde). Memo DB revizyonuna
    bağlıdır: yeni FD satırı yazılınca yeniden okunur; dosya yolu anahtarda
    (testlerin ayrı DB'leri birbirine karışmaz).
    """
    anahtar = (_db_dosyasi(conn), kesit,
               db.get_meta(conn, "rev_matches"), db.get_meta(conn, "rev_odds"))
    if _EK_MEMO["anahtar"] == anahtar and _EK_MEMO["veri"] is not None:
        return _EK_MEMO["veri"]
    fd = _fd_ek(conn, kesit)
    ikiz = _ikiz_ek(conn, kesit, fd)
    df = pd.concat([fd, ikiz], ignore_index=True) if not ikiz.empty else fd
    for k in ("FTHome", "FTAway", "HTHome", "HTAway",
              "OddHome", "OddDraw", "OddAway"):
        df[k] = pd.to_numeric(df[k], errors="coerce")
    if df.empty:
        df["pH"], df["pD"] = pd.Series(dtype=float), pd.Series(dtype=float)
    else:
        inv = 1.0 / df[["OddHome", "OddDraw", "OddAway"]].to_numpy(dtype=float)
        p = inv / inv.sum(axis=1)[:, None]
        df["pH"], df["pD"] = p[:, 0], p[:, 1]
    _EK_MEMO.update({"anahtar": anahtar, "veri": df, "birlesik": None,
                     "ikiz_n": int(len(ikiz))})
    return df


def _fd_ek(conn, kesit: str) -> pd.DataFrame:
    """FD tazelemesinin `avg` kapanış satırlı bitmiş maçları (kesitten sonra)."""
    rows = conn.execute(
        """SELECT m.league, substr(m.match_date, 1, 10), m.home_team,
                  m.away_team, m.fthg, m.ftag, m.hthg, m.htag,
                  MAX(CASE WHEN o.outcome='H' THEN o.price END) h,
                  MAX(CASE WHEN o.outcome='D' THEN o.price END) x,
                  MAX(CASE WHEN o.outcome='A' THEN o.price END) a
           FROM matches m JOIN odds o ON o.match_id = m.id
           WHERE m.ftr IS NOT NULL AND m.fthg IS NOT NULL
                 AND m.ftag IS NOT NULL
                 AND substr(m.match_date, 1, 10) > ?
                 AND o.bookmaker = ? AND o.market = '1x2'
                 AND o.fetched_at = 'closing'
           GROUP BY m.id
           HAVING h > 1.0 AND x > 1.0 AND a > 1.0""",
        (kesit, CANLI_EK_BURO)).fetchall()
    return pd.DataFrame(rows, columns=_KOLONLAR)


def _p1(h, x, a) -> float:
    inv = (1.0 / float(h), 1.0 / float(x), 1.0 / float(a))
    return inv[0] / sum(inv)


def _fd_kapanis(conn) -> pd.DataFrame:
    """FD 1X2 KAPANIŞ (`avgc`) satırlı bitmiş maçlar; erken (`avg`) çifti
    varsa hareket = p1(kapanış) − p1(erken). Tüm sezonlar (kesit yok:
    arşiv CSV'sinde kapanış kolonu hiç yok, çift sayım imkânsız)."""
    rows = conn.execute(
        """SELECT m.league, substr(m.match_date, 1, 10), m.home_team,
                  m.away_team, m.fthg, m.ftag, m.hthg, m.htag,
                  MAX(CASE WHEN o.bookmaker=? AND o.outcome='H' THEN o.price END) h,
                  MAX(CASE WHEN o.bookmaker=? AND o.outcome='D' THEN o.price END) x,
                  MAX(CASE WHEN o.bookmaker=? AND o.outcome='A' THEN o.price END) a,
                  MAX(CASE WHEN o.bookmaker=? AND o.outcome='H' THEN o.price END) eh,
                  MAX(CASE WHEN o.bookmaker=? AND o.outcome='D' THEN o.price END) ex,
                  MAX(CASE WHEN o.bookmaker=? AND o.outcome='A' THEN o.price END) ea
           FROM matches m JOIN odds o ON o.match_id = m.id
           WHERE m.ftr IS NOT NULL AND m.fthg IS NOT NULL AND m.ftag IS NOT NULL
                 AND o.market = '1x2' AND o.fetched_at = 'closing'
                 AND o.bookmaker IN (?, ?)
           GROUP BY m.id
           HAVING h > 1.0 AND x > 1.0 AND a > 1.0""",
        (KAPANIS_BURO, KAPANIS_BURO, KAPANIS_BURO,
         CANLI_EK_BURO, CANLI_EK_BURO, CANLI_EK_BURO,
         KAPANIS_BURO, CANLI_EK_BURO)).fetchall()
    cikti = []
    for lg, gun, ev, dep, fthg, ftag, hthg, htag, h, x, a, eh, ex, ea in rows:
        cift = eh is not None and ex is not None and ea is not None \
            and eh > 1.0 and ex > 1.0 and ea > 1.0
        cikti.append((lg, gun, ev, dep, fthg, ftag, hthg, htag, h, x, a,
                      eh if cift else None, ex if cift else None,
                      ea if cift else None,
                      (_p1(h, x, a) - _p1(eh, ex, ea)) if cift else None,
                      False))
    return pd.DataFrame(cikti, columns=_TUR_KOLONLAR)


_TUR_KOLONLAR = [*_KOLONLAR, "Odd2Home", "Odd2Draw", "Odd2Away",
                 "hareket", "canli"]


def _fd_kapanis_ufku(df: pd.DataFrame) -> dict[str, str]:
    """Lig başına FD kapanış satırının ulaştığı son gün — yörünge satırları
    yalnız bu ufkun ÖTESİNDE havuza girer (FD ikizi gelince FD devralır)."""
    if df.empty:
        return {}
    return {str(k): str(v)[:10] for k, v in
            df.groupby("Division").MatchDate.max().items()}


def _yorunge_havuz(conn, tur: str, ufuk: dict[str, str]) -> pd.DataFrame:
    """Kendi yörüngemizden (oran_yorungesi, 1x2 konsensüs) bitmiş maçlar.

    tur='ilk': maçın İLK fotoğrafı (bültene girdiği an); tur='kapanis':
    kickoff öncesi SON fotoğraf, yalnız KAPANIS_PENCERE_SAAT içindeyse
    (dışındaysa maç alınmaz — 'kapanış' iddiası taşımaz). Diğer sınıf çift
    olarak taşınır: hareket = p1(son) − p1(ilk). İY BİLEREK boş (odds-api
    satırı; ALAN→KAYNAK sözleşmesi: İY yalnız FD ikizinden). `ufuk` FD
    kapanış ufkudur: tur='kapanis'te ufkun gerisindeki maç FD'den zaten
    havuzdadır, alınmaz."""
    rows = conn.execute(
        """SELECT o.match_id, o.snapshot_at, o.outcome, o.ort_fiyat,
                  m.league, m.match_date, m.home_team, m.away_team,
                  m.fthg, m.ftag
           FROM oran_yorungesi o JOIN matches m ON m.id = o.match_id
           WHERE o.market = '1x2' AND m.ftr IS NOT NULL
                 AND m.fthg IS NOT NULL AND m.ftag IS NOT NULL
                 AND o.snapshot_at < m.match_date
           ORDER BY o.match_id, o.snapshot_at""").fetchall()
    if not rows:
        return pd.DataFrame(columns=_TUR_KOLONLAR)
    maclar: dict[int, dict] = {}
    for mid, snap, out, fiyat, lg, kickoff, ev, dep, fthg, ftag in rows:
        m = maclar.setdefault(int(mid), {"lig": lg, "kickoff": kickoff, "ev": ev,
                                          "dep": dep, "fthg": fthg, "ftag": ftag,
                                          "foto": {}})
        m["foto"].setdefault(str(snap), {})[str(out)] = float(fiyat)
    cikti = []
    for mid, m in maclar.items():
        tam = [(s, f) for s, f in sorted(m["foto"].items())
               if {"H", "D", "A"} <= set(f) and min(f.values()) > 1.0]
        if not tam:
            continue
        ilk_s, ilk = tam[0]
        son_s, son = tam[-1]
        kickoff = str(m["kickoff"])
        try:
            kalan_sa = (pd.Timestamp(kickoff) - pd.Timestamp(son_s)).total_seconds() / 3600
        except (ValueError, TypeError):
            continue
        gun = kickoff[:10]
        if tur == "kapanis":
            if kalan_sa > KAPANIS_PENCERE_SAAT or gun <= ufuk.get(str(m["lig"]), ""):
                continue
            ana, cift = son, ilk
        else:
            ana, cift = ilk, son
        hareket = _p1(son["H"], son["D"], son["A"]) - _p1(ilk["H"], ilk["D"], ilk["A"])
        cikti.append((m["lig"], gun, m["ev"], m["dep"], m["fthg"], m["ftag"],
                      None, None, ana["H"], ana["D"], ana["A"],
                      cift["H"], cift["D"], cift["A"],
                      hareket if ilk_s != son_s else None, True))
    return pd.DataFrame(cikti, columns=_TUR_KOLONLAR)


def _tur_havuzu(conn, tur: str) -> pd.DataFrame | None:
    """'kapanis' / 'ilk' havuzu (memo: DB dosyası + revizyonlar + yörünge
    son id). pH/pD ANA fiyattan; `canli` = kendi çekimimiz."""
    son_yorunge = conn.execute("SELECT MAX(id) FROM oran_yorungesi").fetchone()[0]
    anahtar = (_db_dosyasi(conn), db.get_meta(conn, "rev_matches"),
               db.get_meta(conn, "rev_odds"), son_yorunge)
    if _TUR_MEMO["anahtar"] != anahtar:
        fd = _fd_kapanis(conn)
        kapanis = pd.concat([fd, _yorunge_havuz(conn, "kapanis", _fd_kapanis_ufku(fd))],
                            ignore_index=True)
        ilk = _yorunge_havuz(conn, "ilk", {})
        for df in (kapanis, ilk):
            for k in ("FTHome", "FTAway", "HTHome", "HTAway", "OddHome",
                      "OddDraw", "OddAway", "Odd2Home", "Odd2Draw", "Odd2Away",
                      "hareket"):
                df[k] = pd.to_numeric(df[k], errors="coerce")
            if df.empty:
                df["pH"], df["pD"] = pd.Series(dtype=float), pd.Series(dtype=float)
            else:
                inv = 1.0 / df[["OddHome", "OddDraw", "OddAway"]].to_numpy(dtype=float)
                p = inv / inv.sum(axis=1)[:, None]
                df["pH"], df["pD"] = p[:, 0], p[:, 1]
        _TUR_MEMO.update({"anahtar": anahtar, "kapanis": kapanis, "ilk": ilk})
    df = _TUR_MEMO[tur]
    return None if df is None or df.empty else df


def _arsiv_kesiti() -> str | None:
    """Arşivin son günü (YYYY-MM-DD) — 'canlı defter / yakın tarihli' eşiği;
    İKİ MOD aynı kesiti kullanır (genel: uzantı, b365: yakın tarihli liste).
    Arşiv yoksa None: özellik zarifçe susar, sayfa düşmez."""
    arsiv = _yukle()
    if arsiv is None or arsiv.empty:
        return None
    return str(arsiv.MatchDate.max())[:10]


def _havuz(conn) -> tuple[pd.DataFrame | None, int, str | None]:
    """Arşiv (+ conn verildiyse canlı uzantı) → (havuz, ek_n, ek_son)."""
    arsiv = _yukle()
    if arsiv is None or arsiv.empty:
        return None, 0, None
    if conn is None:
        return arsiv, 0, None
    kesit = _arsiv_kesiti() or str(arsiv.MatchDate.max())[:10]
    ek = _canli_ek(conn, kesit)
    if ek.empty:
        return arsiv, 0, None
    birlesik = _EK_MEMO.get("birlesik")
    if birlesik is None or birlesik[0] is not arsiv:
        # `canli` bayragi: 'canli defterden en yakinlar' listesi bununla
        # suzulur (arsiv kopyasi yalniz memo yenilenince kurulur).
        birlesik = (arsiv, pd.concat([arsiv.assign(canli=False),
                                      ek.assign(canli=True)],
                                     ignore_index=True))
        _EK_MEMO["birlesik"] = birlesik
    return birlesik[1], int(len(ek)), str(ek.MatchDate.max())[:10]


def _govde(ev: np.ndarray, dep: np.ndarray, fav_ev: np.ndarray,
           ih: np.ndarray, ia: np.ndarray,
           mesafeler: np.ndarray) -> dict:
    """İki havuzun ORTAK özet gövdesi — komşu dizilerinden frekanslar.

    ih/ia float dizidir, NaN = İY bilinmiyor (payda ayrı). i21/i12,
    iyms'nin 2/1 ve 1/2 hücrelerinden TÜRETİLİR — aynı frekans iki kez
    hesaplanmaz (ayrışamaz).
    """
    ms1 = float((ev > dep).mean())
    ms2 = float((dep > ev).mean())

    bilinen = ~(np.isnan(ih) | np.isnan(ia))
    n_iy = int(bilinen.sum())
    iyms: dict[str, float] | None = None
    if n_iy:
        def _yon(a: np.ndarray, b: np.ndarray) -> np.ndarray:
            return np.where(a > b, "1", np.where(b > a, "2", "X"))
        sinif = np.char.add(
            np.char.add(_yon(ih[bilinen], ia[bilinen]), "/"),
            _yon(ev[bilinen], dep[bilinen]))
        iyms = {s: round(float((sinif == s).mean()), 4) for s in SINIFLAR}

    # En sık skorlar — MS her komşuda bilinir (dropna'lı evren), payda k.
    k = len(ev)
    sayim = pd.Series([f"{int(h)}-{int(a)}" for h, a in zip(ev, dep)]) \
        .value_counts()
    skorlar = [{"skor": str(s), "n": int(n), "pay": round(float(n) / k, 4)}
               for s, n in sayim.head(SKOR_N).items()]
    skor_diger = (round(float(sayim.iloc[SKOR_N:].sum()) / k, 4)
                  if len(sayim) > SKOR_N else 0.0)

    return {
        "ozet": {
            "ms1": round(ms1, 4), "msx": round(1 - ms1 - ms2, 4),
            "ms2": round(ms2, 4),
            "o25": round(float((ev + dep >= 3).mean()), 4),
            "surpriz": round(float(
                np.where(fav_ev, dep > ev, ev > dep).mean()), 4),
            "i21": iyms["2/1"] if iyms else None,
            "i12": iyms["1/2"] if iyms else None,
            "ort_gol": round(float((ev + dep).mean()), 2),
        },
        "iyms": iyms,
        "n_iy": n_iy,
        "skorlar": skorlar,
        "skor_diger": skor_diger,
        # Yakınlık: medyan/en uzak L1 — birim havuza göre (genel: olasılık
        # profili, b365: ham oran); SPA etiketi modu birebir'den ayırt eder.
        "mesafe": {"medyan": round(float(np.median(mesafeler)), 4),
                   "maks": round(float(np.max(mesafeler)), 4)},
    }


YENI_N = 5        # canlı defterden en yakın örnek sayısı (ayrı, küçük liste)


def _ornek_satir(r) -> dict:
    """Örnek satırının JSON şekli — iki liste (en yakınlar / canlı
    defterden en yakınlar) TEK yerden serileşir."""
    return {
        "tarih": str(r.MatchDate)[:10],
        "lig": str(r.Division),
        # bilinmeyen kod OLDUĞU GİBİ döner (fmt.league_short) — 230K
        # arşivde 38 Division kodu var, uydurma ad yok
        "lig_ad": fmt.league_short(str(r.Division)),
        "ev": str(r.HomeTeam), "dep": str(r.AwayTeam),
        "skor": f"{int(r.FTHome)}-{int(r.FTAway)}",
        "iy": (f"{int(r.HTHome)}-{int(r.HTAway)}"
               if pd.notna(r.HTHome) and pd.notna(r.HTAway) else None),
        "oranlar": [round(float(r.OddHome), 2), round(float(r.OddDraw), 2),
                    round(float(r.OddAway), 2)],
        # Çift sınıf (erken/kapanış ya da ilk/son) ve hareket — yalnız
        # kapanis/ilk havuzlarında dolu; erken havuz satırında alan yok.
        **({"oranlar2": [round(float(r.Odd2Home), 2), round(float(r.Odd2Draw), 2),
                         round(float(r.Odd2Away), 2)],
            "hareket": round(float(r.hareket), 4)}
           if getattr(r, "hareket", None) is not None and pd.notna(r.hareket)
           else {}),
    }


def benzer_maclar(ph: float, pd_: float, ornek_n: int = ORNEK_N,
                  ligler: list[str] | None = None,
                  conn=None, tur: str = "erken",
                  hareket: str | None = None) -> dict | None:
    """Oran profiline en yakın geçmiş maçların özeti + örnek listesi.

    Döner: {n, n_iy, pencere, ozet, iyms, skorlar, skor_diger, mesafe,
    ornekler}; arşiv yoksa (ya da lig süzgeci havuzu boşaltıyorsa) None.
    İY frekansları (iyms/i21/i12) yalnız İY skoru bilinen komşulardan —
    payda ayrıdır ve `n_iy` söyler. `ligler` Division kodlarıyla süzer
    (None = tüm arşiv). `conn` verilirse havuz canlı defter uzantısıyla
    büyür (`ek_n` / `ek_son` söyler; verilmezse 0 / None).
    `tur` (TURLER): 'erken' bugünkü havuz; 'kapanis' / 'ilk' kendi
    defterimizden (conn ŞART, yoksa None). `hareket` 'ev' / 'dep': yalnız
    çifti olan ve HAREKET_ESIK'i o yönde aşan satırlar (en-yakın seçiminden
    ÖNCE süzülür).
    """
    if tur not in TURLER:
        raise ValueError(f"bilinmeyen oran turu: {tur}")
    if tur == "erken":
        df, ek_n, ek_son = _havuz(conn)
    else:
        if conn is None:
            return None
        df = _tur_havuzu(conn, tur)
        ek_n, ek_son = 0, None
        if df is not None and not df.empty:
            yeni = df[df["canli"]]
            ek_n = int(len(yeni))
            ek_son = str(yeni.MatchDate.max())[:10] if ek_n else None
    if df is None or df.empty:
        return None
    if ligler:
        df = df[df.Division.isin(ligler)]
        if df.empty:
            return None
    if hareket:
        if "hareket" not in df.columns:
            return None                      # erken havuzda çift yok
        h = pd.to_numeric(df["hareket"], errors="coerce")
        df = df[(h >= HAREKET_ESIK) if hareket == "ev" else (h <= -HAREKET_ESIK)]
        if df.empty:
            return None
    mesafe = (df.pH - ph).abs() + (df.pD - pd_).abs()
    k = min(OZET_K, len(df))
    idx = np.argpartition(mesafe.to_numpy(), k - 1)[:k]
    komsu = df.iloc[idx].assign(mesafe=mesafe.iloc[idx]) \
        .sort_values("mesafe")

    govde = _govde(
        komsu.FTHome.to_numpy(dtype=float),
        komsu.FTAway.to_numpy(dtype=float),
        komsu.OddHome.to_numpy() <= komsu.OddAway.to_numpy(),
        komsu.HTHome.to_numpy(dtype=float),
        komsu.HTAway.to_numpy(dtype=float),
        komsu.mesafe.to_numpy(dtype=float))

    ornekler = [_ornek_satir(r) for r in komsu.head(ornek_n).itertuples()]
    # Canlı defterden en yakınlar: 230K arşiv içinde uzantı ~%2 olduğu için
    # en-yakın-200 listesinde nadiren görünür; "dünkü yakın oranlı maç"
    # sorusu ayrı ve küçük bir listeyle yanıtlanır (aynı mesafe, yalnız uzantı).
    ornekler_yeni: list[dict] = []
    if ek_n and "canli" in df.columns:
        yeni = df[df["canli"]]
        if not yeni.empty:
            m_y = (yeni.pH - ph).abs() + (yeni.pD - pd_).abs()
            yk = yeni.assign(mesafe=m_y).nsmallest(min(YENI_N, len(yeni)), "mesafe")
            ornekler_yeni = [_ornek_satir(r) for r in yk.itertuples()]

    # Komşularda hareket özeti (yalnız çifti olanlar): ortalama puan + sayı.
    hareket_n, hareket_ort = 0, None
    if "hareket" in komsu.columns:
        hh = pd.to_numeric(komsu["hareket"], errors="coerce").dropna()
        hareket_n = int(len(hh))
        hareket_ort = round(float(hh.mean()), 4) if hareket_n else None
    return {
        "n": int(k),
        "tur": tur,
        "pencere": f"{str(komsu.MatchDate.min())[:4]}-"
                   f"{str(komsu.MatchDate.max())[:4]}",
        "ek_n": ek_n, "ek_son": ek_son,
        # ikiz uzantisi payi: FD ikizi henuz olmayan odds-api maclari
        "ek_ikiz_n": (int(_EK_MEMO.get("ikiz_n") or 0)
                      if (ek_n and tur == "erken") else 0),
        "hareket_n": hareket_n, "hareket_ort": hareket_ort,
        **govde,
        "ornekler": ornekler,
        "ornekler_yeni": ornekler_yeni,
    }


# --- Bet365 birebir arama (2026-08-30, Hakan netlestirdi) ----------------
# "Bet365 oranlarini girip, onceden Bet365'te AYNI/asiri yakin oranlarla
# fiyatlanmis maclarin sonucuna bakmak" — profil DEGIL, HAM ORAN uzayinda
# L1 mesafe. Havuz KENDI defterimiz: odds(bookmaker='bet365', 1x2,
# fetched_at='closing') — FD gunluk tazelemesinin GERCEK B365 kolonlari
# (PRE-CLOSING fiyat; 230K'lik arsivde B365 kolonu yok, olculdu).
# Kucuk havuz (~14K mac, 2022+) — SPA az-orneklem notunu tasir.
# Sorgu her cagrida tam havuzu tarar ve MEMO'SUZDUR: olculdu (2026-08-30,
# 13.754 satir) — isinmis sayfa onbelleginde 53 ms; onbellek karmasikligi
# hak etmiyor.
B365_K = 200
B365_BIREBIR_TOL = 0.01   # uc oran da +-0.01 icindeyse "birebir"


def _b365_satir(r) -> dict:
    """Bet365 havuzunun örnek satırı — ana liste ve yakın tarihli liste
    TEK yerden serileşir (`birebir` bayrağı sayaçla aynı tanımdan).
    `oranlar2`/`hareket` yalnız çifti olan satırda (kapanis: erken çifti;
    acilis: kendi kapanış fotoğrafımız) — genel havuzla aynı sözleşme."""
    out = {
        "tarih": str(r.tarih)[:10], "lig": str(r.lig),
        "lig_ad": fmt.league_short(str(r.lig)),
        "ev": str(r.ev), "dep": str(r.dep),
        "skor": f"{int(r.fthg)}-{int(r.ftag)}",
        "iy": (f"{int(r.hthg)}-{int(r.htag)}"
               if pd.notna(r.hthg) and pd.notna(r.htag) else None),
        "oranlar": [round(float(r.h), 2), round(float(r.x), 2),
                    round(float(r.a), 2)],
        "birebir": bool(r.birebir),
    }
    if hasattr(r, "hareket") and pd.notna(r.hareket):
        out["oranlar2"] = [round(float(r.h2), 2), round(float(r.x2), 2),
                           round(float(r.a2), 2)]
        out["hareket"] = round(float(r.hareket), 4)
    return out


def _b365_havuz(conn, tur: str) -> pd.DataFrame:
    """Bet365 havuzunun ham satırları. 'erken' = FD `bet365` (cuma/salı
    fotoğrafı, çiftsiz); 'kapanis' = FD `b365c` + çift olarak erken (hareket =
    p1(kapanış) − p1(erken)); 'acilis' = buro_yorungesi ilk fotoğrafı + çift
    olarak kendi ≤3 sa kapanış fotoğrafımız (hareket = p1(kapanış) −
    p1(açılış)). Kolonlar: mid,h,x,a,lig,tarih,ev,dep,fthg,ftag,hthg,htag
    (+ h2,x2,a2,hareket çiftli türlerde)."""
    kolonlar = ["mid", "h", "x", "a", "lig", "tarih", "ev", "dep",
                "fthg", "ftag", "hthg", "htag"]
    if tur == "acilis":
        from . import buro_yorungesi
        rows = buro_yorungesi.acilis_havuzu(conn)
        df = pd.DataFrame(rows, columns=kolonlar + ["h2", "x2", "a2"])
    else:
        sorgu = """SELECT o.match_id,
                          MAX(CASE WHEN o.outcome='H' THEN o.price END) h,
                          MAX(CASE WHEN o.outcome='D' THEN o.price END) x,
                          MAX(CASE WHEN o.outcome='A' THEN o.price END) a,
                          m.league, m.match_date, m.home_team, m.away_team,
                          m.fthg, m.ftag, m.hthg, m.htag
                   FROM odds o JOIN matches m ON m.id = o.match_id
                   WHERE o.bookmaker=? AND o.market='1x2'
                         AND o.fetched_at='closing' AND m.ftr IS NOT NULL
                   GROUP BY o.match_id
                   HAVING h IS NOT NULL AND x IS NOT NULL AND a IS NOT NULL"""
        buro = "b365c" if tur == "kapanis" else "bet365"
        df = pd.DataFrame(conn.execute(sorgu, (buro,)).fetchall(), columns=kolonlar)
        if tur == "kapanis" and not df.empty:
            erken = pd.DataFrame(conn.execute(sorgu, ("bet365",)).fetchall(),
                                 columns=kolonlar)[["mid", "h", "x", "a"]]
            erken.columns = ["mid", "h2", "x2", "a2"]
            df = df.merge(erken, on="mid", how="left")
    if "h2" in df.columns and not df.empty:
        cift = df.h2.notna() & df.x2.notna() & df.a2.notna()
        df["hareket"] = np.nan
        if cift.any():
            # p1 farkı: kapanis türünde ana=kapanış, çift=erken → p1(ana)−p1(çift);
            # acilis türünde ana=açılış, çift=kapanış → p1(çift)−p1(ana). İki
            # durumda da "açılıştan/erkenden kapanışa" yönü (genel havuzla aynı).
            pa = df.loc[cift].apply(lambda r: _p1(r.h, r.x, r.a), axis=1)
            pb = df.loc[cift].apply(lambda r: _p1(r.h2, r.x2, r.a2), axis=1)
            df.loc[cift, "hareket"] = (pa - pb) if tur == "kapanis" else (pb - pa)
    return df


def bet365_maclar(conn, h: float, x: float, a: float,
                  ornek_n: int = ORNEK_N,
                  ligler: list[str] | None = None,
                  tur: str = "erken",
                  hareket: str | None = None) -> dict | None:
    """Bet365'in ayni/yakin fiyatladigi gecmis maclar (ham-oran mesafesi).

    Donen sekil `benzer_maclar` ile AYNI + `birebir` (uc oran da
    +-0.01 icinde olan mac sayisi; ornek satirlari da tekil `birebir`
    bayragi tasir — SPA rozeti sayacla ayni tanimdan turesin). Havuz
    (suzgecten sonra) bossa None. `tur` (B365_TURLER): 'kapanis' Bet365
    KAPANIS satirlari (`b365c`, 2026-09-06; cift = erken), 'acilis' buronun
    KENDI ilk fiyati (buro_yorungesi, api-football gunluk fotografi; cift =
    kendi <=3 sa kapanis fotografimiz); 'ilk' bu havuzda yoktur (ValueError).
    `hareket` 'ev'/'dep' yalniz ciftli turlerde (kapanis/acilis).
    """
    if tur not in B365_TURLER:
        raise ValueError(f"bet365 havuzunda oran turu yok: {tur}")
    df = _b365_havuz(conn, tur)
    if df.empty:
        return None
    if ligler:
        df = df[df.lig.isin(ligler)]
        if df.empty:
            return None
    if hareket:
        if "hareket" not in df.columns:
            raise ValueError("hareket suzgeci yalniz kapanis/acilis turuyle")
        hh = pd.to_numeric(df["hareket"], errors="coerce")
        df = df[(hh >= HAREKET_ESIK) if hareket == "ev" else (hh <= -HAREKET_ESIK)]
        if df.empty:
            return None
    df["mesafe"] = ((df.h - h).abs() + (df.x - x).abs() + (df.a - a).abs())
    # +1e-9: float temsili sinir degerini kacirmasin (|2.11-2.10| >
    # 0.01 cikiyor) — niyet "+-0.01 DAHIL", testle kilitli
    tol = B365_BIREBIR_TOL + 1e-9
    df["birebir"] = ((df.h - h).abs().le(tol)
                     & (df.x - x).abs().le(tol)
                     & (df.a - a).abs().le(tol))
    birebir = int(df.birebir.sum())
    komsu = df.nsmallest(min(B365_K, len(df)), "mesafe")

    govde = _govde(
        komsu.fthg.to_numpy(dtype=float),
        komsu.ftag.to_numpy(dtype=float),
        komsu.h.to_numpy() <= komsu.a.to_numpy(),
        pd.to_numeric(komsu.hthg, errors="coerce").to_numpy(dtype=float),
        pd.to_numeric(komsu.htag, errors="coerce").to_numpy(dtype=float),
        komsu.mesafe.to_numpy(dtype=float))

    ornekler = [_b365_satir(r) for r in komsu.head(ornek_n).itertuples()]
    hareket_n, hareket_ort = 0, None
    if "hareket" in komsu.columns:
        hh = pd.to_numeric(komsu["hareket"], errors="coerce").dropna()
        hareket_n = int(len(hh))
        hareket_ort = round(float(hh.mean()), 4) if hareket_n else None
    # Yakın tarihli en yakınlar (Hakan 2026-09-04: "Bet365 modunda da"):
    # havuzun tamamı kendi defterimiz olsa da ~14K satır içinde son sezon
    # küçük paydır ve dünkü maç en-yakın-200'de nadiren görünür. "Yeni"
    # tanımı genel modla AYNI kesittir (arşivin son günü) — iki mod aynı
    # dili konuşur; arşiv yoksa liste boş, sayaçlar 0/None.
    ornekler_yeni: list[dict] = []
    ek_n, ek_son = 0, None
    kesit = _arsiv_kesiti()
    if kesit is not None:
        yeni = df[df.tarih.astype(str).str.slice(0, 10) > kesit]
        if not yeni.empty:
            ek_n, ek_son = int(len(yeni)), str(yeni.tarih.max())[:10]
            yk = yeni.nsmallest(min(YENI_N, len(yeni)), "mesafe")
            ornekler_yeni = [_b365_satir(r) for r in yk.itertuples()]
    return {
        "n": int(len(komsu)), "birebir": birebir, "tur": tur,
        "pencere": f"{str(komsu.tarih.min())[:4]}-{str(komsu.tarih.max())[:4]}",
        "ek_n": ek_n, "ek_son": ek_son,
        **govde,
        "hareket_n": hareket_n, "hareket_ort": hareket_ort,
        "ornekler": ornekler,
        "ornekler_yeni": ornekler_yeni,
    }
