"""Ust lig / feeder ARASI kimlik birlestirmesi (2026-07-28).

En kritik ozellik: birlestirme bir sonraki daily aliminda GERI BOZULMAMALI.
api-football feeder'a eski adi yeniden yazdiginda teams.canonical_name onu
kanonik ada cozmezse kimlik yeniden bolunur ve migrasyon bosa gider.
'Arminia Bielefeld' ve 'Estac Troyes' tam bu testte kalmisti; ALIAS eklendi.
"""

import pytest

from odds_sim import db, team_merge, teams
from odds_sim.backtest import FEEDER_LEAGUE
from odds_sim.team_merge import CROSS_LEAGUE_IDENTITIES, SPLIT_IDENTITIES


def test_yon_feeder_den_ust_lige():
    """Her kayit bir FEEDER ligde yeniden adlandirma olmali."""
    feederlar = set(FEEDER_LEAGUE.values())
    for lig, _, _ in CROSS_LEAGUE_IDENTITIES:
        assert lig in feederlar, f"{lig} bir feeder lig degil"


def test_kaynak_ve_hedef_farkli_ve_tekil():
    kaynaklar = [(lg, e) for lg, e, _ in CROSS_LEAGUE_IDENTITIES]
    assert len(kaynaklar) == len(set(kaynaklar)), "ayni kaynak iki kez"
    for lg, eski, yeni in CROSS_LEAGUE_IDENTITIES:
        assert eski != yeni


def test_lig_ici_listesiyle_cakismiyor():
    """Ayni (lig, ad) hem lig ici hem capraz listede olmamali — sira bagimli
    davranis olusur."""
    lig_ici = {(lg, e) for lg, e, _ in SPLIT_IDENTITIES}
    capraz = {(lg, e) for lg, e, _ in CROSS_LEAGUE_IDENTITIES}
    assert not (lig_ici & capraz)


@pytest.mark.parametrize("lig,eski,yeni", CROSS_LEAGUE_IDENTITIES)
def test_geri_bozulmaz(lig, eski, yeni):
    """REGRESYON: birlestirmeden SONRA ingest eski adi yazarsa kanonige coz.

    Cozemezse migrasyon bir sonraki daily kosumunda geri alinir. Evren,
    birlestirme sonrasi feeder ligini temsil eder: eski ad artik yok, kanonik
    ad var."""
    evren = sorted({yeni, "Zzz Baska Takim", "Yyy Diger"})
    assert teams.canonical_name(eski, evren) == yeni, (
        f"{eski!r} -> {teams.canonical_name(eski, evren)!r}, beklenen {yeni!r}; "
        "ALIAS gerekiyor olabilir")


def test_alias_gerektirenler_kayitli():
    """Iki ad yalnizca ALIAS sayesinde cozuluyor — alias silinirse bu test
    duser ve sessiz bozulma engellenir."""
    for ad, hedef in (("Arminia Bielefeld", "Bielefeld"),
                      ("Estac Troyes", "Troyes")):
        assert teams.ALIASES.get(ad) == hedef


def test_hedef_ad_baska_kaynagin_kaynagi_degil():
    """Zincirleme yeniden adlandirma olmamali (A->B ve B->C ayni koda)."""
    hedefler = {y for _, _, y in CROSS_LEAGUE_IDENTITIES}
    kaynaklar = {e for _, e, _ in CROSS_LEAGUE_IDENTITIES}
    assert not (hedefler & kaynaklar)


# --- Tarama korlugu: canli satirlar kimlik kumesine sizmamali -------------
# 2026-08-24 olcumu. _league_index sorgusu `ftr IS NOT NULL` diyordu ve bu,
# docstring'in soz verdigi "yalniz finished" icin YANLIS bir vekildi: canli
# (odds-api) satir sonuclanunca status='settled' + ftr dolu olur. Iki zarar
# da asagida BIREBIR uretiliyor.

def _arsiv(conn, lig, tarih, ev, dep, sezon="2627"):
    return db.upsert_match(conn, league=lig, season=sezon, match_date=tarih,
                           home_team=ev, away_team=dep, source="football-data.co.uk",
                           status="finished", fthg=1, ftag=0, ftr="H")


def _canli_sonuclanmis(conn, lig, tarih, ev, dep):
    """Fikstur yazimini tasiyan, SONUCLANMIS canli satir — maskeleyen sey bu."""
    return db.upsert_match(conn, league=lig, match_date=tarih,
                           home_team=ev, away_team=dep, source="the-odds-api",
                           status="settled", fthg=2, ftag=0, ftr="H",
                           external_id=f"ext-{tarih}-{ev}")


def test_capraz_tarama_CANLI_SATIRLA_MASKELENMEZ(conn):
    """RAAL vakasi: fikstur yazimi cipaya girip gercek bolunmeyi gizliyordu.

    B1 arsivi aksansiz ('RAAL La Louviere'), B1B arsivi aksanli
    ('RAAL La Louvière') ve fikstur de aksanli. Canli satir sayilirsa
    aksanli yazim B1'in kumesine de girer, `ortak` (cipa) kumesine duser ve
    `set(s_ust) - ortak` / `set(s_alt) - ortak` cifti HIC kurulamaz —
    tarama 21 Agustos'ta gordugu bolunmeyi 24 Agustos'ta goremiyordu.
    """
    _arsiv(conn, "B1", "2026-08-21", "Standard", "RAAL La Louviere")
    _arsiv(conn, "B1", "2026-08-14", "RAAL La Louviere", "Genk")
    _arsiv(conn, "B1B", "2025-03-02", "RAAL La Louvière", "Lommel", sezon="2425")
    _arsiv(conn, "B1B", "2025-03-09", "Beveren", "RAAL La Louvière", sezon="2425")
    # MASKELEYICI: ayni maci canli akis aksanli yazimla ve B1 liginde tasir
    _canli_sonuclanmis(conn, "B1", "2026-08-21T16:00:00Z",
                       "Standard Liege", "RAAL La Louvière")
    conn.commit()

    bulgular = team_merge.scan_cross_league_candidates(conn)
    ciftler = {tuple(b["adlar"]) for b in bulgular}
    assert ("RAAL La Louviere", "RAAL La Louvière") in ciftler, (
        "capraz tarama gercek bolunmeyi goremedi — canli satir cipaya "
        f"sizmis olabilir; bulunan: {sorted(ciftler)}")


def test_capraz_tarama_FIKSTUR_YAZIMINI_aday_saymaz(conn):
    """Coventry vakasi: terfi eden takimin fikstur yazimi kimlik DEGILDIR.

    'Coventry City' E0 ARSIVINDE hic satir tasimaz (olculdu) — yalnizca
    fikstur/canli yazimidir ve koprusu zaten calisir (`ad-denetimi` temiz).
    Onu E0B'nin 'Coventry'siyle eslestirmek insan dikkatini bos yere
    harcar; kimlik-bolunmesi araci arsiv evrenine bakar, kopru meselesinin
    araci ad-denetimidir.
    """
    _arsiv(conn, "E0B", "2026-08-15", "Coventry", "Watford")
    _arsiv(conn, "E0B", "2026-08-22", "Millwall", "Coventry")
    _arsiv(conn, "E0", "2026-08-16", "Arsenal", "Chelsea")
    _canli_sonuclanmis(conn, "E0", "2026-08-23T14:00:00Z",
                       "Coventry City", "Arsenal")
    conn.commit()

    ciftler = {tuple(b["adlar"])
               for b in team_merge.scan_cross_league_candidates(conn)}
    assert ("Coventry City", "Coventry") not in ciftler, (
        "fikstur yazimi capraz-lig adayi olarak listelendi — kimlik "
        f"kumesine canli satir sizmis; bulunan: {sorted(ciftler)}")


def test_lig_ici_tarama_da_ARSIV_evrenine_bakar(conn):
    """Ayni suzgec lig-ici taramada da gecerli (tek _league_index)."""
    _arsiv(conn, "T1B", "2026-08-15", "Bandirmaspor", "Manisa FK")
    _canli_sonuclanmis(conn, "T1B", "2026-08-23T15:00:00Z",
                       "Bandirma Spor", "Manisa FK")
    conn.commit()
    adlar = {ad for b in team_merge.scan_split_candidates(conn, ["T1B"])
             for ad in b["adlar"]}
    assert "Bandirma Spor" not in adlar, (
        f"canli yazim lig-ici tarama evrenine sizdi: {sorted(adlar)}")



# ---- B1/B1B RAAL: tablonun KENDISI kilitli (2026-08-25) --------------------
#
# Amedspor turunda olculen bosluk burada da vardi: testlerin cogu eslemeyi
# ELLE geciyor ya da tabloyu PARAMETRE KAYNAGI olarak kullaniyor, yani hatali
# /eksik girdi testi KIRMAZ, testi ORTADAN KALDIRIR. Mutasyonla dogrulandi:
# RAAL girdisini silmek tam pakette SIFIR kirilma uretiyordu. CLI
# 'takim-birlestir --capraz --uygula' VARSAYILAN tabloyla kosar (cli.py:874),
# dolayisiyla kilit tablonun kendisine bakmali.

def test_raal_girdisi_TABLODA_kayitli():
    assert ("B1B", "RAAL La Louvière", "RAAL La Louviere") in CROSS_LEAGUE_IDENTITIES


def _raal_defteri(conn):
    """Canli defterin (2026-08-24 olcumu) kucultulmus kopyasi.

    B1 = ust lig, football-data yazimi AKSANSIZ ve 'finished';
    B1B = feeder, api-football yazimi AKSANLI ve 'finished';
    ayrica B1'de canli (the-odds-api) AKSANLI fikstur satiri — o
    egitim evrenine GIRMEZ (B1 FOOTBALL_DATA_COVERED'da, load_league
    yalniz 'finished' alir) ve birlestirme ona DOKUNMAZ.
    """
    for gun, rakip in (("2026-02-01", "Genk"), ("2026-02-08", "Anderlecht")):
        db.upsert_match(conn, league="B1", season="2526", match_date=gun,
                        home_team="RAAL La Louviere", away_team=rakip,
                        fthg=1, ftag=1, ftr="D", status="finished",
                        source="football-data.co.uk")
    for gun, rakip in (("2025-02-01", "Lommel United"), ("2025-02-08", "Beveren")):
        db.upsert_match(conn, league="B1B", season="2425", match_date=gun,
                        home_team="RAAL La Louvière", away_team=rakip,
                        fthg=2, ftag=0, ftr="H", status="finished",
                        source="api-football")
    canli = db.upsert_match(conn, league="B1", match_date="2026-08-29T17:00:00Z",
                            home_team="RAAL La Louvière", away_team="KV Mechelen",
                            status="scheduled", source="the-odds-api")
    conn.commit()
    return canli


def test_VARSAYILAN_capraz_tablo_RAAL_kimligini_birlestirir(conn):
    """Tablo <-> mekanizma bagi: esleme ELLE gecilmeden de calismali.

    CLI'in --capraz dalinin kurdugu listeyi birebir kullanir (cli.py:874).
    """
    _raal_defteri(conn)

    sonuc = team_merge.merge_team_names(
        conn, SPLIT_IDENTITIES + CROSS_LEAGUE_IDENTITIES, uygula=True)

    raal = [r for r in sonuc if r["eski"] == "RAAL La Louvière"]
    assert len(raal) == 1, "varsayilan capraz tabloda RAAL girdisi yok"
    assert raal[0]["lig"] == "B1B" and raal[0]["tasinan"] == 2
    assert conn.execute(
        "SELECT COUNT(*) FROM matches WHERE league='B1B' AND home_team=?",
        ("RAAL La Louviere",)).fetchone()[0] == 2
    # canli fikstur satiri DOKUNULMADAN kalir (aksanli)
    assert conn.execute(
        "SELECT home_team FROM matches WHERE source='the-odds-api'"
    ).fetchone()[0] == "RAAL La Louvière"


def test_RAAL_birlesince_canli_fikstur_UST_LIG_kimligine_coozer(conn):
    """Bulgunun ta kendisi: birlestirme ONCESI aksanli fikstur adi feeder
    kimligine 'exact' ile dusuyordu (29 maclik ikinci lig formu); SONRA
    'normalize' daliyla ust ligin kimligine cozmeli (37 maclik havuz).

    Bu test YONU de kilitler: girdi ters cevrilirse (hedef aksanli birakilirsa)
    evrende aksanli ad kalir ve iddia kirilir.
    """
    from odds_sim import backtest

    _raal_defteri(conn)
    evren_once = sorted(set(backtest.load_league(conn, "B1")["home_team"])
                        | set(backtest.load_league(conn, "B1")["away_team"]))
    assert teams.map_name("RAAL La Louvière", evren_once) == "RAAL La Louvière", (
        "on kosul: birlestirmeden ONCE feeder kimligine dusmeli")

    team_merge.merge_team_names(
        conn, SPLIT_IDENTITIES + CROSS_LEAGUE_IDENTITIES, uygula=True)

    hist = backtest.load_league(conn, "B1")
    evren_sonra = sorted(set(hist["home_team"]) | set(hist["away_team"]))
    assert "RAAL La Louvière" not in evren_sonra, (
        "aksanli ad egitim evreninde kalmamali (canli satir 'settled' degil "
        "'scheduled' ve B1 FOOTBALL_DATA_COVERED'da — o satir zaten girmez)")
    assert teams.map_name("RAAL La Louvière", evren_sonra) == "RAAL La Louviere"
    # ve havuz gercekten UST LIGIN maclarini tasiyor
    assert len(hist[(hist["home_team"] == "RAAL La Louviere")
                    | (hist["away_team"] == "RAAL La Louviere")]) == 4
