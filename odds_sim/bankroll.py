"""Kasa katmani: Kelly/8 kasa paylarini TL bahis tutarina cevirir.

Oynanacak platformun bahis minimumu 50 TL'dir (platform sabiti, kullanici
ayari degil). Kelly/8 payi minimumu karsilamayan secim TL akisinda OYNANMAZ;
tutar yukari yuvarlanmaz — yuvarlamak fiilen Kelly/4+ boyutlandirma olur ve
3. hakem turu kaniti (MDD -%40 -> -%22) Kelly/8'i secmistir. Bu yuzden
bahis basina %1.25 tavaniyla ilk bahsin acilabilmesi icin kasa en az
MIN_STAKE_TL / KELLY_CAP = 4.000 TL olmalidir; kucuk kasada minimum filtre
akisi dogal olarak en yuksek Kelly payli secimlere daraltir.

Kasa buyuklugu meta['bankroll_tl'] anahtarinda tutulur; 0/tanimsiz ise TL
katmani kapalidir (kagit kupon akisi paydan bagimsiz aynen surer — kagit
donemin amaci kanit biriktirmektir, TL katmani yalnizca "canlida bu kupon
oynanir miydi, kaca oynanirdi" bilgisini ekler).
"""

from .value import KELLY_CAP

# I-08 karar kaydi (2026-07-31): para = float + KAYNAKTA kuantalama —
# stake asagi ROUND_TL katina kirpilir, min alti 0, meta yazimlari %.2f.
# Decimal GEREKSIZ: tutarlar 5 TL katina kuantalandigi icin float hatasi
# kuanta sinirini pratikte asamaz ve kalici biriken float defteri yok
# (rapor toplamlari her seferinde satirlardan yeniden kurulur). Sinir
# davranislari tests/test_i08_hassasiyet.py'de kilitli.
MIN_STAKE_TL = 50.0   # platform minimum VARSAYILANI; meta 'platform_min_tl' ezer
ROUND_TL = 5.0        # bahis tutari asagi dogru 5 TL'ye yuvarlanir
META_KEY = "bankroll_tl"
META_MIN = "platform_min_tl"
META_MAX = "platform_max_tl"


def get_bankroll(conn) -> float:
    from . import db
    try:
        return float(db.get_meta(conn, META_KEY, 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def set_bankroll(conn, tl: float) -> None:
    from . import db
    db.set_meta(conn, META_KEY, f"{max(0.0, float(tl)):.2f}")


def platform_limits(conn) -> tuple[float, float | None]:
    """(min, max) bahis limitleri TL; max None = limitsiz.

    5. hakem turu: limitler kod sabiti degil config — platform kisitlama
    (gubbing: max dusurme) veya minimum yukseltme durumunda CLI'dan
    guncellenir (kasa --min/--max). Panel ayari BILEREK degildir.
    """
    from . import db
    try:
        mn = float(db.get_meta(conn, META_MIN) or MIN_STAKE_TL)
    except (TypeError, ValueError):
        mn = MIN_STAKE_TL
    try:
        mx = float(db.get_meta(conn, META_MAX) or 0.0)
    except (TypeError, ValueError):
        mx = 0.0
    return max(0.0, mn), (mx if mx > 0 else None)


def set_platform_limits(conn, min_tl: float | None = None,
                        max_tl: float | None = None) -> None:
    """None = dokunma; max_tl=0 = maksimum limiti kaldir."""
    from . import db
    if min_tl is not None:
        db.set_meta(conn, META_MIN, f"{max(0.0, float(min_tl)):.2f}")
    if max_tl is not None:
        db.set_meta(conn, META_MAX, f"{max(0.0, float(max_tl)):.2f}")


def min_viable_bankroll(min_stake: float = MIN_STAKE_TL) -> float:
    """Ilk bahsin (tavan paydaki secimin) minimuma ulastigi kasa.

    Varsayilan minimumla 50 / %1.25 = 4.000 TL.
    """
    return min_stake / KELLY_CAP


def stake_tl(share: float, bankroll: float,
             min_stake: float = MIN_STAKE_TL,
             max_stake: float | None = None) -> float:
    """Kelly/8 payinin TL karsiligi; minimum alti ise 0 (oynanmaz).

    Asagi yuvarlama ve max limitine asagi kirpma bilincli: Kelly'nin
    altinda kalmak serbest, ustune cikmak yasak.
    """
    if not share or not bankroll or share <= 0 or bankroll <= 0:
        return 0.0
    raw = share * bankroll
    if raw < min_stake:
        return 0.0
    if max_stake is not None and max_stake > 0:
        raw = min(raw, max_stake)
    val = (raw // ROUND_TL) * ROUND_TL
    return val if val >= min_stake else 0.0  # celiskili max<min konfig korumasi


def combo_share(win_prob: float, total_price: float) -> float:
    """Kombine kuponun Kelly/8 kasa payi (tek bahisle ayni disiplin/tavan)."""
    b = total_price - 1
    if b <= 0:
        return 0.0
    kelly = max(0.0, (win_prob * b - (1 - win_prob)) / b)
    return min(kelly / 8, KELLY_CAP)


def coverage(shares, bankroll: float, min_stake: float = MIN_STAKE_TL,
             max_stake: float | None = None) -> float:
    """Akisin oynanabilir orani: payi minimuma yeten secimlerin payi."""
    shares = [s for s in shares if s and s > 0]
    if not shares or bankroll <= 0:
        return 0.0
    return (sum(1 for s in shares if stake_tl(s, bankroll, min_stake, max_stake) > 0)
            / len(shares))
