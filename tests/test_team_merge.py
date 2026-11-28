"""Bolunmus takim kimligi birlestirme (2026-07-28).

Ayni kulubun iki adla kaydedilmesi model ratingini ikiye boler; feeder ligler
ust ligin egitim havuzuna girdiginden hata ust lige tasinir.
"""

import pytest

from odds_sim import db, team_merge
from odds_sim.teams import canonical_name, map_name


def _mac(conn, lig, tarih, ev, dep, sezon="2425", ftr="H", kaynak="api-football"):
    return db.upsert_match(conn, league=lig, season=sezon, match_date=tarih,
                           home_team=ev, away_team=dep, fthg=2, ftag=1, ftr=ftr,
                           status="finished", source=kaynak)


# ---- migrasyon -------------------------------------------------------------

def test_birlestirme_iki_kimligi_tek_ada_indirger(conn):
    _mac(conn, "I1B", "2023-01-10", "como", "Bari", sezon="2223")
    _mac(conn, "I1B", "2023-01-20", "Parma", "como", sezon="2223")
    _mac(conn, "I1B", "2024-01-10", "Como", "Bari", sezon="2324")
    conn.commit()

    sonuc = team_merge.merge_team_names(
        conn, [("I1B", "como", "Como")], uygula=True)

    assert sonuc[0]["tasinan"] == 2 and sonuc[0]["cakisan"] == 0
    adlar = {t for (t,) in conn.execute(
        "SELECT home_team FROM matches UNION SELECT away_team FROM matches")}
    assert "Como" in adlar and "como" not in adlar
    # ev/deplasman ayrimi korunur
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE home_team='Como'"
                        ).fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE away_team='Como'"
                        ).fetchone()[0] == 1


def test_kuru_kosum_yazmaz_ama_gercek_sayiyi_raporlar(conn):
    _mac(conn, "D1B", "2025-02-01", "Hertha Berlin", "FC Magdeburg")
    conn.commit()

    sonuc = team_merge.merge_team_names(
        conn, [("D1B", "Hertha Berlin", "Hertha BSC")], uygula=False)

    assert sonuc[0]["tasinan"] == 1          # olculdu, tahmin edilmedi
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE "
                        "home_team='Hertha Berlin'").fetchone()[0] == 1


def test_idempotent_ikinci_kosum_hicbir_sey_degistirmez(conn):
    _mac(conn, "I1B", "2023-01-10", "Nuova Cosenza", "Bari", sezon="2223")
    conn.commit()
    esleme = [("I1B", "Nuova Cosenza", "Cosenza")]

    ilk = team_merge.merge_team_names(conn, esleme, uygula=True)
    ikinci = team_merge.merge_team_names(conn, esleme, uygula=True)

    assert ilk[0]["tasinan"] == 1
    assert ikinci[0]["tasinan"] == 0 and ikinci[0]["cakisan"] == 0
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE home_team='Cosenza'"
                        ).fetchone()[0] == 1


def test_cakisan_kayit_katlanir_bagli_veriler_korunur(conn):
    """Ayni mac iki adla kaydedilmisse UPDATE UNIQUE'i ihlal ederdi."""
    eski = _mac(conn, "D1B", "2025-02-01", "1. FC Magdeburg", "Hertha BSC")
    yeni = _mac(conn, "D1B", "2025-02-01", "FC Magdeburg", "Hertha BSC")
    db.insert_odds(conn, eski, "bet365", "1x2", "H", 2.1, "closing")
    conn.commit()
    assert eski != yeni

    sonuc = team_merge.merge_team_names(
        conn, [("D1B", "1. FC Magdeburg", "FC Magdeburg")], uygula=True)

    assert sonuc[0]["cakisan"] == 1 and sonuc[0]["tasinan"] == 0
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    # yetim oran kalmadi, kayit hedefe tasindi
    assert conn.execute("SELECT match_id FROM odds").fetchone()[0] == yeni


def test_sadece_hedef_ligde_calisir(conn):
    # ayni ad baska bir ligde gecerli bir takim olabilir; migrasyon lig
    # kapsamlidir
    _mac(conn, "I1B", "2023-01-10", "como", "Bari", sezon="2223")
    _mac(conn, "I1", "2023-01-10", "como", "Roma", sezon="2223")
    conn.commit()

    team_merge.merge_team_names(conn, [("I1B", "como", "Como")], uygula=True)

    assert conn.execute("SELECT COUNT(*) FROM matches WHERE league='I1' "
                        "AND home_team='como'").fetchone()[0] == 1


def test_split_identities_tablosu_tutarli():
    # kanonik ad kendisi birlestirilecek ad olarak GECMEMELI (zincir olusur:
    # A->B ve B->C sirasi sonucu degistirirdi)
    eskiler = {(lg, e) for lg, e, _ in team_merge.SPLIT_IDENTITIES}
    yeniler = {(lg, y) for lg, _, y in team_merge.SPLIT_IDENTITIES}
    assert not (eskiler & yeniler)
    assert len(eskiler) == len(team_merge.SPLIT_IDENTITIES)   # tekrar yok


# ---- tarayici --------------------------------------------------------------

def test_tarayici_aksan_farkini_yakalar(conn):
    _mac(conn, "D1B", "2023-01-10", "Fortuna Dusseldorf", "Hertha BSC", sezon="2223")
    _mac(conn, "D1B", "2025-01-10", "Fortuna Düsseldorf", "Hertha BSC", sezon="2425")
    conn.commit()

    bulgular = team_merge.scan_split_candidates(conn, ["D1B"])

    cift = [b for b in bulgular if set(b["adlar"]) ==
            {"Fortuna Dusseldorf", "Fortuna Düsseldorf"}]
    assert len(cift) == 1 and cift[0]["tur"] == "kesin"


def test_tarayici_birbiriyle_oynayanlari_elemeli(conn):
    # Sheffield Utd / Sheffield Wednesday AYRI kuluplerdir — tespit betiginin
    # klasik yanlis pozitifi. Birbiriyle oynamis olmalari KESIN kanittir.
    _mac(conn, "E0B", "2024-01-10", "Sheffield Utd", "Sheffield Wednesday")
    conn.commit()

    bulgular = team_merge.scan_split_candidates(conn, ["E0B"])

    assert bulgular == []


def test_tarayici_ayni_gun_oynayanlari_elemeli(conn):
    # bir kulup ayni gun iki maca cikamaz; yedek takimlarini (Sociedad B) ve
    # tesadufen benzer adlari (Celta/Ceuta) bu test temizler
    _mac(conn, "SP1B", "2025-03-01", "Sociedad B", "Cadiz")
    _mac(conn, "SP1B", "2025-03-01", "Sociedad", "Malaga")
    conn.commit()

    bulgular = team_merge.scan_split_candidates(conn, ["SP1B"])

    assert bulgular == []


def test_tarayici_bilinen_ciftleri_isaretler(conn):
    # karara baglanmis ciftler rapor gurultusu yapmasin
    _mac(conn, "I1B", "2023-01-10", "Reggina", "Bari", sezon="2223")
    _mac(conn, "I1B", "2025-01-10", "Reggiana", "Bari", sezon="2425")
    conn.commit()

    bulgular = team_merge.scan_split_candidates(conn, ["I1B"])

    assert len(bulgular) == 1 and bulgular[0]["bilinen"] is True


def test_mojibake_teshisi():
    assert team_merge.mojibake_onar("PreuÃ\x9fen MÃ¼nster") == "Preußen Münster"
    # saglam adlar dokunulmaz
    assert team_merge.mojibake_onar("Preußen Münster") is None
    assert team_merge.mojibake_onar("Fenerbahçe") is None
    assert team_merge.mojibake_onar("Arsenal") is None


# ---- kanoniklestirme (kok neden) -------------------------------------------

def test_birlestirme_sonrasi_varyantlar_kanonige_cozulur():
    """Kanonik ad SABIT NOKTA olmali: sonraki ingest yeniden bolmemeli."""
    d1b = ["FC Kaiserslautern", "FC Magdeburg", "FC Nurnberg", "Hertha BSC",
           "Fortuna Dusseldorf", "SpVgg Greuther Fürth", "Jahn Regensburg",
           "Preußen Münster", "FC Schalke 04", "Hamburger SV"]
    for kaynak, hedef in [
            ("1. FC Kaiserslautern", "FC Kaiserslautern"),
            ("1. FC Magdeburg", "FC Magdeburg"),
            ("1. FC Nürnberg", "FC Nurnberg"),
            ("Fortuna Düsseldorf", "Fortuna Dusseldorf"),
            ("SpVgg Greuther Furth", "SpVgg Greuther Fürth"),
            ("SSV Jahn Regensburg", "Jahn Regensburg"),
            ("Hertha Berlin", "Hertha BSC"),        # ALIAS gerekiyordu
            ("Preussen Munster", "Preußen Münster")]:
        assert map_name(kaynak, d1b) == hedef, kaynak

    i1b = ["Como", "Cosenza", "Bari", "Parma"]
    assert map_name("como", i1b) == "Como"
    assert map_name("Nuova Cosenza", i1b) == "Cosenza"   # ALIAS gerekiyordu


def test_canonical_name_eslesmeyeni_aynen_birakir():
    known = ["Fenerbahçe", "Galatasaray"]
    assert canonical_name("Fenerbahce", known) == "Fenerbahçe"
    # terfi eden gercekten yeni takim uydurma eslesme almaz
    assert canonical_name("Kocaelispor", known) == "Kocaelispor"
    assert canonical_name("  Galatasaray  ", known) == "Galatasaray"


def test_canonical_name_alias_exact_matchten_once():
    # 'Boluspor' hem gercek T1B takimi hem Bodrum FK'nin football-data adi
    assert canonical_name("Boluspor", ["Bodrum FK"]) == "Bodrum FK"
    assert canonical_name("Boluspor", ["Boluspor", "Sakaryaspor"]) == "Boluspor"


def test_api_football_ingest_adlari_kanoniklestirir(conn, monkeypatch):
    """Kok neden: AF ingest'i adi HAM yaziyordu, kimlik bolunuyordu."""
    from odds_sim import api_football

    _mac(conn, "D1B", "2023-01-10", "FC Kaiserslautern", "Hertha BSC",
         sezon="2223")
    conn.commit()

    def sahte_get(path, **params):
        return {"response": [{
            "fixture": {"id": "99", "date": "2025-02-01T00:00:00+00:00",
                        "status": {"short": "FT"}},
            "teams": {"home": {"name": "1. FC Kaiserslautern"},
                      "away": {"name": "Hertha Berlin"}},
            "goals": {"home": 2, "away": 0},
            "score": {"halftime": {"home": 1, "away": 0}},
        }], "paging": {"current": 1, "total": 1}}

    monkeypatch.setattr(api_football, "_get", sahte_get)
    monkeypatch.setitem(api_football.LEAGUE_IDS, "D1B", 999)
    api_football.fetch_season(conn, "D1B", 2024)

    adlar = {t for (t,) in conn.execute(
        "SELECT home_team FROM matches UNION SELECT away_team FROM matches")}
    assert adlar == {"FC Kaiserslautern", "Hertha BSC"}


def test_football_data_utf8_dosyayi_bozmadan_cozer(monkeypatch):
    """Kosulsuz latin-1 cozumu UTF-8 CSV'de mojibake uretip kimlik aciyordu."""
    from odds_sim import football_data_uk as fd

    govde = ("Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR\n"
             "01/02/2025,Preußen Münster,Hertha BSC,1,0,H\n")

    class Resp:
        def __init__(self, raw):
            self.content = raw

        def raise_for_status(self):
            pass

    for kodlama in ("utf-8", "cp1252"):
        monkeypatch.setattr(fd.http_client, "get",
                            lambda *a, _k=kodlama, **kw: Resp(govde.encode(_k)))
        df, _ = fd.download_season("D1B", "2425")
        assert df["HomeTeam"][0] == "Preußen Münster", kodlama


def test_capraz_lig_tarayicisi_yedek_takimi_elemeli(conn):
    _mac(conn, "SP1", "2025-03-01", "Sociedad", "Real Madrid")
    _mac(conn, "SP1B", "2025-03-01", "Sociedad B", "Cadiz")
    _mac(conn, "SP1", "2025-04-01", "Espanol", "Real Madrid")
    _mac(conn, "SP1B", "2024-04-01", "Espanyol", "Cadiz", sezon="2324")
    conn.commit()

    bulgular = team_merge.scan_cross_league_candidates(conn)

    ciftler = {b["adlar"] for b in bulgular}
    assert ("Espanol", "Espanyol") in ciftler        # ayni kulup
    assert ("Sociedad", "Sociedad B") not in ciftler  # yedek takim elendi


@pytest.mark.parametrize("lig,eski,yeni", team_merge.SPLIT_IDENTITIES)
def test_her_eslesme_tekil_uygulanabilir(conn, lig, eski, yeni):
    """Tabloda tanimli her cift tek basina da calismali (sira bagimsizligi)."""
    _mac(conn, lig, "2025-02-01", eski, "Kontrol FC")
    conn.commit()

    team_merge.merge_team_names(conn, [(lig, eski, yeni)], uygula=True)

    assert conn.execute("SELECT home_team FROM matches").fetchone()[0] == yeni


# ---- T1 Amedspor: CAPRAZ KAYNAK bolunmesi (2026-08-24) ---------------------
#
# Ustteki vakalardan farkli sinif: iki satir AYNI MACIN iki kaynaktaki
# kaydidir (FD 'Amedspor' / AF 'Amed'), yani "hic ayni gun sahaya cikmamis"
# olcutu burada karsi kanit DEGIL kimlik kanitidir. Bkz. SPLIT_IDENTITIES
# yorumu.

def _amed_cifti(conn):
    """Canli defterdeki (2026-08-24) durumun birebir kopyasi.

    AF satiri xG tasir korneri YOK; FD satiri korner tasir xG'si YOK —
    iki satir birbirini TAMAMLAR. Katlama bunu korumali.
    """
    af = db.upsert_match(conn, league="T1", season="2627",
                         match_date="2026-08-16", home_team="Amed",
                         away_team="Erzurumspor FK", fthg=3, ftag=0, ftr="H",
                         status="finished", source="api-football")
    # xG upsert_match'in yuzeyinde degil (xg._write_xg yazar) — dogrudan kur
    conn.execute("UPDATE matches SET xg_h=?, xg_a=?, xg_source=? WHERE id=?",
                 (1.15, 0.42, "api-football", af))
    fd = db.upsert_match(conn, league="T1", season="2627",
                         match_date="2026-08-16", home_team="Amedspor",
                         away_team="Erzurumspor FK", fthg=3, ftag=0, ftr="H",
                         hc=4, ac=2,
                         status="finished", source="football-data.co.uk")
    conn.commit()
    return af, fd


def test_amedspor_cift_satiri_teke_iner(conn):
    af, fd = _amed_cifti(conn)
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 2

    sonuc = team_merge.merge_team_names(
        conn, [("T1", "Amedspor", "Amed")], uygula=True)

    assert sonuc[0]["cakisan"] == 1 and sonuc[0]["tasinan"] == 0
    kalan = conn.execute(
        "SELECT id, home_team FROM matches").fetchall()
    assert kalan == [(af, "Amed")], "FD satiri kanonik satira katlanmali"


def test_amedspor_katlamasi_KORNERI_KAYBETMEZ(conn):
    """REGRESYON: eski kod bagli kayitlari tasiyip satiri SILIYORDU, yani
    yalnizca FD satirinda bulunan hc/ac sessizce yok oluyordu."""
    af, _ = _amed_cifti(conn)

    team_merge.merge_team_names(
        conn, [("T1", "Amedspor", "Amed")], uygula=True)

    hc, ac, xg_h, xg_a, xgs = conn.execute(
        "SELECT hc, ac, xg_h, xg_a, xg_source FROM matches WHERE id=?",
        (af,)).fetchone()
    assert (hc, ac) == (4, 2), "silinen FD satirinin korneri tasinmali"
    assert (xg_h, xg_a, xgs) == (1.15, 0.42, "api-football"), "hedefin xG'si korunmali"


def test_merge_hedefteki_degeri_EZMEZ(conn):
    """Politika: hedef kazanir, kaynak yalnizca NULL'lari doldurur."""
    hedef = db.upsert_match(conn, league="T1", season="2627",
                            match_date="2026-08-16", home_team="Amed",
                            away_team="Erzurumspor FK", fthg=3, ftag=0, ftr="H",
                            hc=9, ac=9, status="finished", source="api-football")
    db.upsert_match(conn, league="T1", season="2627", match_date="2026-08-16",
                    home_team="Amedspor", away_team="Erzurumspor FK",
                    fthg=3, ftag=0, ftr="H", hc=4, ac=2,
                    status="finished", source="football-data.co.uk")
    conn.commit()

    team_merge.merge_team_names(conn, [("T1", "Amedspor", "Amed")], uygula=True)

    assert conn.execute("SELECT hc, ac FROM matches WHERE id=?",
                        (hedef,)).fetchone() == (9, 9)


def test_merge_TAM_ZAMAN_skoruna_dokunmaz_ama_ILK_YARIYI_tasir(conn):
    """Sinir TAM ZAMAN skorundadir, "skor" kelimesinde degil.

    fthg/ftag/ftr'yi settle.fetch_scores capraz-kaynak kapisi altinda yazar
    (34h tek-kaynak / 72h void) ve kupon sonuclanmasini surerler — merge o
    kapiyi yan yoldan acmamalidir. Ilk yari ise bu depoda bir OLCUMDUR:
    settle.sync_match_stats onu hc/ac ile AYNI sorguda ve AYNI tetikleyiciyle
    (tetik settle._KOL'dan turetilir) arsiv ikizinden kopyalar. Ilk yazimda ikisi
    tek demete konmustu; inceleme turunda olculup ayrildi.
    """
    hedef = db.upsert_match(conn, league="T1", season="2627",
                            match_date="2026-08-16", home_team="Amed",
                            away_team="Erzurumspor FK",
                            status="scheduled", source="api-football")
    db.upsert_match(conn, league="T1", season="2627", match_date="2026-08-16",
                    home_team="Amedspor", away_team="Erzurumspor FK",
                    fthg=3, ftag=0, ftr="H", hthg=1, htag=0, htr="H", hc=4, ac=2,
                    status="finished", source="football-data.co.uk")
    conn.commit()

    team_merge.merge_team_names(conn, [("T1", "Amedspor", "Amed")], uygula=True)

    fthg, ftag, ftr, hthg, htag, htr, hc, ac = conn.execute(
        "SELECT fthg, ftag, ftr, hthg, htag, htr, hc, ac FROM matches WHERE id=?",
        (hedef,)).fetchone()
    assert (fthg, ftag, ftr) == (None, None, None), (
        "TAM ZAMAN skoru merge ile YAZILMAZ (capraz-kaynak kapisi atlanamaz)")
    assert (hthg, htag, htr) == (1, 0, "H"), "ilk yari OLCUMDUR, tasinmali"
    assert (hc, ac) == (4, 2)


def test_merge_xG_olcumunu_tasir_ama_PROB_BAYRAGINI_tasimaz(conn):
    """xg_probed_at bir OLCUM degil NEGATIF ONBELLEKTIR.

    xg.af_pending_count ve backfill onu '(xg_probed_at IS NULL OR ... < ?)'
    ile ISTEK ATMAMA kosulu olarak okur; dolayisiyla tasimak bilgi eklemez,
    gelecekteki bir olcum FIRSATINI XG_PROBE_RETRY_DAYS boyunca kaldirir.
    Ustelik capraz-kaynak vakasinda damga OLGUSAL OLARAK YANLISTIR: FD
    satirina "AF bu maci bilmiyor" diye basilir, oysa AF maci bilir ve
    yalnizca ikize eslemistir — merge o belirsizligi zaten cozer.
    """
    hedef = db.upsert_match(conn, league="T1", season="2627",
                            match_date="2026-08-16", home_team="Amed",
                            away_team="Erzurumspor FK", fthg=3, ftag=0, ftr="H",
                            status="finished", source="api-football")
    kaynak = db.upsert_match(conn, league="T1", season="2627",
                             match_date="2026-08-16", home_team="Amedspor",
                             away_team="Erzurumspor FK", fthg=3, ftag=0, ftr="H",
                             status="finished", source="football-data.co.uk")
    conn.execute("UPDATE matches SET xg_h=?, xg_a=?, xg_source=?, xg_probed_at=? "
                 "WHERE id=?", (1.15, 0.42, "understat", "2026-08-20", kaynak))
    conn.commit()

    team_merge.merge_team_names(conn, [("T1", "Amedspor", "Amed")], uygula=True)

    xg_h, xg_a, xgs, damga = conn.execute(
        "SELECT xg_h, xg_a, xg_source, xg_probed_at FROM matches WHERE id=?",
        (hedef,)).fetchone()
    assert (xg_h, xg_a, xgs) == (1.15, 0.42, "understat"), "xG olcumu tasinmali"
    assert damga is None, (
        "xg_probed_at TASINMAMALI — tasinirsa hedef xG istek evreninden duser")


# ---- ileriye donuk kapi ----------------------------------------------------

# Kaynagin ARTIK URETEMEYECEGI yazimlar: 'geri bozulmaz' sarti bunlar icin
# ulasilamaz oldugu icin muaf. Mojibake (UTF-8 baytlari latin-1 okunmus)
# 2026-07-28'de download_season'da UTF-8 oncelikli cozumle KAPATILDI, yani
# ingest o dizeyi bir daha yazamaz.
_GERI_BOZULMAZ_MUAF = {("D1B", "PreuÃ\x9fen MÃ¼nster")}


@pytest.mark.parametrize("lig,eski,yeni", team_merge.SPLIT_IDENTITIES)
def test_split_geri_bozulmaz(lig, eski, yeni):
    """Birlestirmeden SONRA ingest eski adi yazarsa kanonige cozmeli.

    Cozemezse migrasyon bir sonraki daily kosumunda GERI BOZULUR: FD
    tazelemesi eski adi yeniden yazar ve kimlik tekrar bolunur. Capraz-lig
    tablosunda bu kilit zaten vardi (test_team_merge_capraz.py), lig ICI
    tabloda YOKTU — Amedspor vakasinda ihtiyac olculdu (alias olmadan
    'Amedspor' -> 'Amedspor', difflib r=0,67 katlamiyor).
    """
    if (lig, eski) in _GERI_BOZULMAZ_MUAF:
        pytest.skip("kaynak bu yazimi artik uretemez (kodlama hatasi kapatildi)")
    evren = sorted({yeni, "Zzz Baska Takim", "Yyy Diger"})
    assert canonical_name(eski, evren) == yeni, (
        f"{eski!r} -> {canonical_name(eski, evren)!r}, beklenen {yeni!r}; "
        "ALIAS gerekiyor olabilir")


def test_amed_canli_fikstur_adi_da_ayni_kimlige_coozer():
    """odds-api fikstur adi 'Amed SK'; alias eklendikten sonra da model
    evrenindeki 'Amed'e cozulmeye devam etmeli (ucuncu kimlik acilmasin)."""
    assert map_name("Amed SK", ["Amed", "Erzurumspor FK", "Çorum FK"]) == "Amed"
    assert map_name("Amedspor", ["Amed", "Erzurumspor FK"]) == "Amed"


# ---- migrasyon TABLOSUNUN kendisi (cirçir) --------------------------------
#
# Ustteki uc test eslemeyi ELLE geciyor, yani MEKANIZMAYI olcuyor;
# KONFIGURASYONU olcmuyorlardi. Inceleme turunda mutasyonla gosterildi:
# SPLIT_IDENTITIES girdisini silmek ya da lig kodunu T1->T1B yapmak TAM
# PAKETTE sifir kirilma uretiyordu — ve canlida sonucu SESSIZ NO-OP olurdu
# ('tasinan=0 cakisan=0'), operator bunu "zaten birlesmis, idempotent" diye
# okur. CLI 'takim-birlestir --uygula' mappings=None ile, yani VARSAYILAN
# TABLOYLA kosar; kilit o yuzden tablonun kendisine bakmali.
# Kardes kalip: tests/test_team_merge_capraz.py::test_alias_gerektirenler_kayitli

def test_amedspor_girdisi_TABLODA_kayitli():
    assert ("T1", "Amedspor", "Amed") in team_merge.SPLIT_IDENTITIES


def test_VARSAYILAN_tablo_amed_ciftini_katlar(conn):
    """Tablo <-> mekanizma bagi: esleme ELLE gecilmeden de calismali."""
    af, _ = _amed_cifti(conn)

    sonuc = team_merge.merge_team_names(conn, uygula=True)   # mappings=None

    amed = [r for r in sonuc if r["eski"] == "Amedspor"]
    assert len(amed) == 1, "varsayilan tabloda Amedspor girdisi yok"
    assert amed[0]["lig"] == "T1" and amed[0]["cakisan"] == 1
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    assert conn.execute("SELECT home_team FROM matches").fetchone()[0] == "Amed"


def test_katlamada_dolan_kolonlar_RAPORLANIR(conn):
    """Katlama sessiz olmamali: hedefe hangi olcumun tasindigi ciktida gorunur
    (kuru kosum bu ekseni hic raporlamiyordu)."""
    _amed_cifti(conn)

    sonuc = team_merge.merge_team_names(
        conn, [("T1", "Amedspor", "Amed")], uygula=True)

    assert sorted(sonuc[0]["dolan_kolon"]) == ["ac", "hc"]
