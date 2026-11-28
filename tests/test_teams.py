from odds_sim import teams
from odds_sim.teams import map_name

E0_TEAMS = ["Man United", "Man City", "Tottenham", "Newcastle", "Brighton",
            "Wolves", "Nott'm Forest", "West Ham", "Arsenal", "Ipswich", "Leeds"]
T1_TEAMS = ["Başakşehir", "Fenerbahçe", "Beşiktaş", "Kasımpaşa", "Göztepe"]


def test_alias():
    assert map_name("Manchester United", E0_TEAMS) == "Man United"
    assert map_name("Wolverhampton Wanderers", E0_TEAMS) == "Wolves"
    assert map_name("Nottingham Forest", E0_TEAMS) == "Nott'm Forest"


def test_suffix_tokens():
    assert map_name("Tottenham Hotspur", E0_TEAMS) == "Tottenham"
    assert map_name("Newcastle United", E0_TEAMS) == "Newcastle"
    assert map_name("Brighton and Hove Albion", E0_TEAMS) == "Brighton"
    assert map_name("Ipswich Town", E0_TEAMS) == "Ipswich"
    assert map_name("Leeds United", E0_TEAMS) == "Leeds"


def test_exact_match():
    assert map_name("Arsenal", E0_TEAMS) == "Arsenal"


def test_turkish_characters():
    assert map_name("Istanbul Basaksehir", T1_TEAMS) == "Başakşehir"
    assert map_name("Fenerbahce", T1_TEAMS) == "Fenerbahçe"
    assert map_name("Besiktas", T1_TEAMS) == "Beşiktaş"
    assert map_name("Kasimpasa", T1_TEAMS) == "Kasımpaşa"
    assert map_name("Goztepe", T1_TEAMS) == "Göztepe"


def test_unknown_returns_none():
    assert map_name("Coventry City", E0_TEAMS) is None

def test_football_data_to_af_aliases():
    # T1/B1 gecmisi api-football adlariyla kurulu; football-data'nin farkli
    # yazdigi adlar ALIAS'la o evrene cevrilir (daily tazeleme, 2026-07-24)
    known = ["Başakşehir", "OH Leuven", "Standard Liege", "Zulte Waregem"]
    assert map_name("Buyuksehyr", known) == "Başakşehir"
    assert map_name("Boluspor", ["Bodrum FK"]) == "Bodrum FK"
    assert map_name("Oud-Heverlee Leuven", known) == "OH Leuven"
    assert map_name("Standard", known) == "Standard Liege"
    assert map_name("Waregem", known) == "Zulte Waregem"


def test_store_season_adlari_gecmis_evrene_esler(conn):
    # football-data 'Fenerbahce' yazar, gecmis evren 'Fenerbahçe' —
    # store_season ayni takimi TEK kimlikte birlestirmeli; eslesmeyen ad
    # (terfi eden yeni takim) oldugu gibi girer
    import pandas as pd

    from odds_sim import db, football_data_uk

    db.upsert_match(conn, league="T1", season="2425", match_date="2025-05-30",
                    home_team="Fenerbahçe", away_team="Başakşehir",
                    fthg=2, ftag=1, ftr="H", source="api-football",
                    status="finished")
    df = pd.DataFrame([
        {"Date": "08/08/2025", "HomeTeam": "Fenerbahce",
         "AwayTeam": "Buyuksehyr", "FTHG": 1, "FTAG": 0, "FTR": "H",
         "B365H": 1.5, "B365D": 4.0, "B365A": 6.0},
        {"Date": "09/08/2025", "HomeTeam": "Kocaelispor",
         "AwayTeam": "Fenerbahce", "FTHG": 0, "FTAG": 2, "FTR": "A"},
    ])
    n_matches, n_odds = football_data_uk.store_season(conn, "T1", "2526", df)
    assert (n_matches, n_odds) == (2, 3)
    home = {t for (t,) in conn.execute(
        "SELECT DISTINCT home_team FROM matches WHERE league='T1'")}
    away = {t for (t,) in conn.execute(
        "SELECT DISTINCT away_team FROM matches WHERE league='T1'")}
    assert "Fenerbahçe" in home and "Fenerbahce" not in (home | away)
    assert "Başakşehir" in away and "Buyuksehyr" not in away
    assert "Kocaelispor" in home  # yeni takim aynen


def test_store_season_alias_feeder_exact_matchten_once(conn):
    # 'Boluspor' hem gercek T1B takimi hem Bodrum FK'nin football-data adi:
    # T1 CSV'si islenirken alias kazanmali (exact-match feeder adina
    # yapismamali); T1B'deki gercek Boluspor kaydi etkilenmez
    import pandas as pd

    from odds_sim import db, football_data_uk

    db.upsert_match(conn, league="T1", season="2425", match_date="2025-05-30",
                    home_team="Bodrum FK", away_team="Galatasaray",
                    fthg=0, ftag=2, ftr="A", source="api-football",
                    status="finished")
    db.upsert_match(conn, league="T1B", season="2425", match_date="2025-05-29",
                    home_team="Boluspor", away_team="Sakaryaspor",
                    fthg=1, ftag=1, ftr="D", source="api-football",
                    status="finished")
    df = pd.DataFrame([
        {"Date": "10/05/2025", "HomeTeam": "Boluspor",
         "AwayTeam": "Galatasaray", "FTHG": 0, "FTAG": 1, "FTR": "A"},
    ])
    football_data_uk.store_season(conn, "T1", "2425", df)
    t1 = {t for (t,) in conn.execute(
        "SELECT DISTINCT home_team FROM matches WHERE league='T1'")}
    assert "Bodrum FK" in t1 and "Boluspor" not in t1
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE league='T1B' "
                        "AND home_team='Boluspor'").fetchone()[0] == 1


def test_feeder_fd_kodlari():
    # feeder ligler football-data'da farkli kodla yayimlanir (E0B -> E1);
    # T1B'nin sitede karsiligi yok — desteklenmez, AF'ye de gonderilmez
    from odds_sim import football_data_uk as fd

    assert fd.FD_CODES == {"E0B": "E1", "D1B": "D2", "SP1B": "SP2",
                           "I1B": "I2", "F1B": "F2"}
    assert fd.is_supported("E0B") and fd.is_supported("T1")
    assert not fd.is_supported("T1B")


def test_feeder_ve_aday_lig_aliaslari():
    known = ["Arminia Bielefeld", "Eintracht Braunschweig", "Racing Santander",
             "Sporting Gijon", "Estac Troyes", "Sporting CP", "AEK Athens FC",
             "Olympiakos Piraeus", "Aris Thessalonikis"]
    for kaynak, hedef in [("Bielefeld", "Arminia Bielefeld"),
                          ("Sp Gijon", "Sporting Gijon"),
                          ("Troyes", "Estac Troyes"),
                          ("Sp Lisbon", "Sporting CP"),
                          ("Olympiakos", "Olympiakos Piraeus")]:
        assert map_name(kaynak, known) == hedef


def test_b1_2627_terfi_takim_aliaslari():
    # 2026-07-25 ikiz-fikstur vakasi: odds-api ayni maci iki adla iki ayri
    # event yapti (Waasland-Beveren / SK Beveren) — ikiz kayit maruziyet
    # korumasini delerdi. Kimlik SK Beveren; Lommel ayni sinifin onlenmisi.
    from odds_sim.teams import map_name

    assert map_name("Waasland-Beveren", ["SK Beveren"]) == "SK Beveren"
    assert map_name("Lommel United", ["Lommel SK"]) == "Lommel SK"
    # football-data'nin olasi kisa adlari bulanik eslesmeyle ayni kimlige
    assert map_name("Beveren", ["SK Beveren"]) == "SK Beveren"
    assert map_name("Lommel", ["Lommel SK"]) == "Lommel SK"


def test_club_brugge_feeder_golgesi_alias():
    # 2026-08-09 ad-denetimi vakasi: 8 Agu B1B feeder ingest'i 'Club Brugge
    # II'yi (U23, AYRI takim) evrene ekleyince fikstur adi 'Club Brugge' iki
    # adaya ESIT difflib skoru verdi (0.880/0.880, marj 0.000 < 0.05) ve
    # O-11 kurali mesru eslesmeyi belirsize dusurdu — 15 Agu 'Leuven - Club
    # Brugge' tahminden dislandi. Alias ana takimi AF yazimina sabitler.
    known = ["Club Brugge KV", "Club Brugge II", "Cercle Brugge", "Genk"]
    assert map_name("Club Brugge", known) == "Club Brugge KV"
    # U23 AYRI kuluptur: exact-match alias'tan once kazanir, etkilenmez
    assert map_name("Club Brugge II", known) == "Club Brugge II"
    # geri-bozulma korumasi: FD 2627 dosyasi acilinca ingest ayni adi
    # kanonige cevirmeli — cevrilmezse feeder tazelemesi ikinci kimlik acar
    assert teams.canonical_name("Club Brugge", known) == "Club Brugge KV"
    # alias hedefi evrende yoksa uydurma yok
    assert map_name("Club Brugge", ["Genk"]) is None


def test_aksanli_ad_yanlis_eslesmez_p0():
    # P0 (bagimsiz teknik inceleme 2026-07-25): 'Atlético Madrid' alias
    # sozlugunu (exact anahtar) kacirip, 'real' gurultu dusmesiyle tek-token
    # subset kuralindan 'Real Madrid'e esleniyordu — canli tahmin sessizce
    # yanlis takimla kosardi (ev olasiligi ~75.7 -> ~83.5).
    from odds_sim.teams import map_name

    known = ["Ath Madrid", "Real Madrid", "Barcelona"]
    assert map_name("Atlético Madrid", known) == "Ath Madrid"  # fold'lu alias
    # alias hedefi evrende yoksa UYDURMA YOK — Real'e dusmek yasak
    assert map_name("Atlético Madrid", ["Real Madrid", "Barcelona"]) is None
    assert map_name("Atletico Madrid", ["Real Madrid", "Barcelona"]) is None
    # mesru yollar acik kaldi:
    assert map_name("Real Madrid CF", known) == "Real Madrid"  # gurultu+exact
    assert map_name("Fenerbahce SK", ["Fenerbahçe", "Galatasaray"]) == "Fenerbahçe"  # difflib
    assert map_name("Cercle Brugge KSV", ["Cercle Brugge", "Club Brugge KV"]) == "Cercle Brugge"  # >=2 token subset


def test_royal_antwerp_alias_p0_yan_etkisi():
    # P0 subset kapatmasinin sunucu taramasinda yakalanan tek yan etkisi
    # (2026-07-26): 'Royal Antwerp' tek-token subset'le 'Antwerp'e esleniyordu,
    # difflib 0.70 esik alti — alias'la kalici kapatildi. Fallback-dislama
    # politikasi bu olayda gorevini yapti (bozuk tahmin bahis akisina giremedi).
    from odds_sim.teams import map_name

    assert map_name("Royal Antwerp", ["Antwerp", "Anderlecht"]) == "Antwerp"


def test_nesine_belcika_bulten_yazimlari_alias():
    # Nesine B1'i kisaltilmis resmi adlarla yazar (2026-08-07 canli bulten
    # olcumu): 'KAA Gent', 'KRC Genk', 'Antwerp'. Makas koprusu
    # (nesine.quote_open_legs) bu adlari odds-api FIKSTUR adlarina esler;
    # ucu de P0 tek-token subset kapatmasinin sinifina dusuyordu ve ayak
    # hic fiyatlanamiyordu (daily.log: '0 ayak fiyatlandi, 21 eslesmedi').
    from odds_sim.teams import map_name

    assert map_name("KAA Gent", ["Gent", "Genk"]) == "Gent"
    assert map_name("KRC Genk", ["Genk", "Gent"]) == "Genk"
    assert map_name("Antwerp", ["Royal Antwerp", "SK Beveren"]) == "Royal Antwerp"
    # ters-yon alias ciftinin dongusu YOK: tarihsel evrende (FD/AF ingest)
    # 'Antwerp' exact-match'le kendine esler, alias hic danisilmaz
    assert map_name("Antwerp", ["Antwerp", "Anderlecht"]) == "Antwerp"
    # alias hedefi evrende yoksa uydurma yok
    assert map_name("KAA Gent", ["Genk", "Anderlecht"]) is None


def test_t1_sponsorlu_fikstur_adlari_p0_yan_etkisi():
    # Ayni P0 yan etkisinin T1 ayagi (2026-07-27, T1 fiksturunun odds-api'den
    # ilk dustugu gun): sponsorlu/uzun fikstur adi tarihsel ada eslesemiyordu,
    # iki takim lig sonu VARSAYILAN gucuyle derecelendi.
    from odds_sim.teams import map_name

    known = ["Rizespor", "Gaziantep FK", "Konyaspor", "Alanyaspor"]
    assert map_name("Çaykur Rizespor", known) == "Rizespor"
    assert map_name("Gazişehir Gaziantep", known) == "Gaziantep FK"
    # kil payi gecen ucuncu ad (difflib 0.750) alias'siz calismaya devam eder
    assert map_name("Torku Konyaspor", known) == "Konyaspor"
    # UYDURMA YOK: alias hedefi evrende yoksa None doner
    assert map_name("Çaykur Rizespor", ["Konyaspor", "Alanyaspor"]) is None
    # gercekten yeni takim varsayilan guce dusmeye DEVAM etmeli
    assert map_name("Akhisar Belediyespor", known) is None


def test_t1_2026_27_terfi_aliaslari():
    # 2026-08-08 ad-denetimi uyarisi: odds-api T1 fiksturu terfileri
    # 'Amed SK' ve 'Erzurum BB' yazar; T1B gecmisi 'Amed' ve 'Erzurumspor FK'
    # tasir. Alias'siz ikisi de eslesmiyordu (difflib 0.727 / 0.667 esik alti,
    # P0 subset kapali) ve T1B'de gercek maclari OLDUGU halde lig sonu
    # varsayilanina dusuyorlardi.
    from odds_sim.teams import map_name

    known = ["Amed", "Erzurumspor FK", "Galatasaray", "Rizespor"]
    assert map_name("Amed SK", known) == "Amed"
    assert map_name("Erzurum BB", known) == "Erzurumspor FK"
    # geri-bozulma korumasi: alias hedefleri T1B ingest evreninde exact-match
    # ile kendilerine cozulmeye devam eder (daily tazelemesi kimligi bolmez)
    assert map_name("Amed", known) == "Amed"
    assert map_name("Erzurumspor FK", known) == "Erzurumspor FK"
    # alias hedefi evrende yoksa uydurma yok (baska ligin evreninde zararsiz)
    assert map_name("Amed SK", ["Galatasaray", "Rizespor"]) is None


def test_arma_tablosu_dosyalari_var():
    # eslesme.json elle de duzenleniyor (2026-07-27: T1 fikstur adlari);
    # hedef dosyasi olmayan anahtar panelde SESSIZCE harf avatarina duser —
    # yazim hatasi fark edilmez. Testi bu yuzden dosya varligina bagliyoruz.
    #
    # Armalar .gitignore geregi depoda TUTULMAZ (3,2 MB ikili; logo_hazirla.py
    # ile uretiliyor, sunucuya deploy_server.bat'in tar'iyla gidiyor). Temiz
    # klonda — yani CI'da — dizin bos olur ve denetlenecek bir sey yoktur;
    # 2026-07-28'e kadar bu durum testi kalici olarak kirmizi tutuyordu.
    # Guvence, eslesme.json'i duzenleyen makinede (armalar orada var) aynen
    # gecerli: asagidaki atlama YALNIZCA hic PNG yokken devreye girer, eksik
    # TEK dosya hala hatadir.
    import json
    from pathlib import Path

    import pytest

    kok = Path(__file__).resolve().parent.parent / "static" / "takimlar"
    if not any(kok.glob("*.png")):
        pytest.skip("armalar depoda yok (.gitignore); yerelde uretilince denetlenir")
    tablo = json.loads((kok / "eslesme.json").read_text(encoding="utf-8"))
    eksik = [f"{lg}/{ad} -> {dosya}.png"
             for lg, esl in tablo.items() for ad, dosya in esl.items()
             if not (kok / f"{dosya}.png").exists()]
    assert not eksik, f"arma dosyasi yok: {eksik}"


# ---- grafik kisa etiketi (2026-07-27) --------------------------------------

def test_short_labels_cakisma_yok():
    adlar = ["Club Brugge KV", "Cercle Brugge", "Genk", "Gent", "Anderlecht",
             "KV Mechelen", "KVC Westerlo", "Union St. Gilloise",
             "St. Truiden", "Zulte Waregem", "Charleroi", "Antwerp"]
    lab = teams.short_labels(adlar)
    assert len(set(lab.values())) == len(adlar)      # hepsi benzersiz
    assert set(lab) == set(adlar)
    assert all(2 <= len(v) <= 6 for v in lab.values())


def test_short_labels_ayni_bas_harf_uzatilir():
    # ilk-3-harf yaklasiminin CAKISTIGI klasik vaka
    lab = teams.short_labels(["Manchester City", "Manchester United"])
    assert lab["Manchester City"] != lab["Manchester United"]
    # tek kelimeli ve ayni baslayan iki ad da ayrisir
    lab2 = teams.short_labels(["Genk", "Gent"])
    assert lab2["Genk"] != lab2["Gent"]
    assert lab2["Genk"].startswith("GEN")


def test_short_labels_deterministik_ve_sirasiz():
    a = ["Gent", "Genk", "Charleroi"]
    assert teams.short_labels(a) == teams.short_labels(a)
    ters = teams.short_labels(list(reversed(a)))
    assert teams.short_labels(a) == ters      # sira etiketi degistirmemeli


def test_short_labels_kenar_durumlar():
    assert teams.short_labels([]) == {}
    tek = teams.short_labels(["Genk"])
    assert tek["Genk"] == "GE"
    # tamamen ayni ad iki kez verilse tekil kume olarak doner
    assert len(teams.short_labels(["Gent", "Gent"])) == 1


def test_short_labels_turkce_ad():
    lab = teams.short_labels(["Fenerbahçe", "Feriköy", "Beşiktaş"])
    assert len(set(lab.values())) == 3
    assert all(v.strip() for v in lab.values())


# ---- O-11 skor-marj (2026-07-31) -------------------------------------------

def test_marj_yakin_iki_aday_belirsiz_none():
    # Iki bilinen ad hedefe ESIT uzaklikta: en iyisini secmek yazi-tura olurdu
    # ve yanlis kulubun ratingi sessizce kupon akisina girerdi. Marj kurali
    # None dondurur; neden 'belirsiz' ile baslar (karantina gorunurlugu —
    # duz 'eslesme yok'tan ayri, alias is akisini bu tetikler).
    # ('AC' gibi _NOISE_TOKENS uyesi ekler bilerek kullanilmadi — normalize
    # onlari dusurup marji kaydirir)
    known = ["Takimspor AB", "Takimspor AD"]
    sonuc, neden = teams.map_name_explain("Takimspor AE", known)
    assert sonuc is None
    assert neden.startswith("belirsiz")
    assert "Takimspor AB" in neden and "Takimspor AD" in neden
    assert teams.map_name("Takimspor AE", known) is None  # ince sarici ayni


def test_marj_belirgin_tek_aday_eslesir():
    # Ikinci aday difflib esiginin altindaysa marj kurali devreye girmez
    sonuc, neden = teams.map_name_explain("Regiana", ["Reggiana", "Espanyol"])
    assert sonuc == "Reggiana"
    assert neden == "difflib"


def test_marj_buyukse_birinci_aday_kazanir():
    # Iki aday da esik ustunde (0.933 / 0.857) ama marj 0.076 >= FUZZY_MARGIN
    # — eslesme surer. Alias'siz adlar BILEREK secildi: 'AC Milan' gibi
    # ALIASES anahtarlari alias kisa devresinden doner ve bu dali hic
    # yurutmez (inceleme bulgusu: mutasyon FUZZY_MARGIN=1.0 tum takimda
    # yesil kaliyordu — marj-GECER dali yalniz bu test kilitler).
    sonuc, neden = teams.map_name_explain("Regiana", ["Reggiana", "Reggina"])
    assert (sonuc, neden) == ("Reggiana", "difflib")


def test_map_name_explain_nedenleri():
    known = ["Fenerbahçe", "Hertha BSC"]
    assert teams.map_name_explain("Fenerbahçe", known) == ("Fenerbahçe", "exact")
    assert teams.map_name_explain("Hertha Berlin", known)[1] == "alias"
    assert teams.map_name_explain("Hic Yok FC", known)[1] == "eslesme yok"


def test_canonical_name_belirsizde_uyari_basar(capsys):
    # O-11 ingest ayagi: belirsiz ad YENI kimlik olarak girer (bilincli yon:
    # yanlis birlesme geri alinamaz, bolunme onarilabilir) ama SESSIZ degil —
    # ad evrene girince sonraki denetimler 'exact' der, iz kaybolurdu.
    known = ["Takimspor AB", "Takimspor AD"]
    assert teams.canonical_name("Takimspor AE", known) == "Takimspor AE"
    out = capsys.readouterr().out
    assert "karantina" in out and "Takimspor AE" in out


def test_canonical_name_eslesme_yokta_sessiz(capsys):
    # duz 'eslesme yok' (terfi eden takim) normaldir — uyari gurultusu olmaz
    assert teams.canonical_name("Yeni Terfi FK",
                                ["Reggiana"]) == "Yeni Terfi FK"
    assert capsys.readouterr().out == ""


def test_alias_understat_parma_calcio_1913():
    # 2026-09-04 olcumu: Understat 2026-27'de 'Parma Calcio 1913' -> map_name
    # None (I1 Parma-Cagliari ve Juventus-Parma xG'siz kaldi). Ayni kulubun
    # farkli yazimi -> ALIAS; yeni takim DEGIL (Parma evrende var).
    known = ["Parma", "Cagliari", "Pisa", "Cremonese", "Juventus"]
    assert map_name("Parma Calcio 1913", known) == "Parma"
    assert teams.map_name_explain("Parma Calcio 1913", known) == ("Parma", "alias")
    # xg._find_match tek elemanli evrenle cagirir — o yol da cozmeli
    assert map_name("Parma Calcio 1913", ["Parma"]) == "Parma"
    # 'Parma' exact kalir; alias baska kulube sapmaz
    assert map_name("Parma", known) == "Parma"
    assert map_name("Parma Calcio 1913", ["Cagliari", "Pisa"]) is None


def test_understat_d1_adlari_fd_evrenine_esler():
    # 2026-09-05 D1 xG cift sinavi: Understat Bundesliga adlari (2025-26'nin
    # 18'i olculdu) football-data D1 evrenine koprulenmeli; olcumde uc ad
    # alias istedi (RasenBallsport Leipzig eslesmiyordu, Hertha Berlin ve
    # Greuther Fuerth difflib'e kaliyordu). Evren, FD 2122-2526 D1 adlari.
    from odds_sim.teams import map_name

    fd = ['Augsburg', 'Bayern Munich', 'Bielefeld', 'Bochum', 'Darmstadt', 'Dortmund', 'Ein Frankfurt', 'FC Koln', 'Freiburg', 'Greuther Furth', 'Hamburg', 'Heidenheim', 'Hertha', 'Hoffenheim', 'Holstein Kiel', 'Leverkusen', "M'gladbach", 'Mainz', 'RB Leipzig', 'Schalke 04', 'St Pauli', 'Stuttgart', 'Union Berlin', 'Werder Bremen', 'Wolfsburg']
    for ad in ['Augsburg', 'Bayer Leverkusen', 'Bayern Munich', 'Borussia Dortmund', 'Borussia M.Gladbach', 'Eintracht Frankfurt', 'FC Cologne', 'FC Heidenheim', 'Freiburg', 'Hamburger SV', 'Hoffenheim', 'Mainz 05', 'RasenBallsport Leipzig', 'St. Pauli', 'Union Berlin', 'VfB Stuttgart', 'Werder Bremen', 'Wolfsburg']:
        assert map_name(ad, fd) is not None, ad
    assert map_name("RasenBallsport Leipzig", fd) == "RB Leipzig"
    assert map_name("Hertha Berlin", fd) == "Hertha"
    assert map_name("Greuther Fuerth", fd) == "Greuther Furth"


def test_alias_hedefi_evrende_yoksa_normalize_karsiligi():
    # 2026-09-05: 'Hertha Berlin' AF/D1B evreninde 'Hertha BSC', FD/Understat
    # evreninde 'Hertha' (capraz birlestirme sabit noktasi). Tek alias hedefi
    # ('Hertha') FD evreninde exact, AF evreninde normalize ile tutmali —
    # split-identity onarimi geri bozulmaz, Understat koprusu de acik kalir.
    from odds_sim.teams import map_name, map_name_explain

    assert map_name_explain("Hertha Berlin", ["Hertha", "Union Berlin"]) == ("Hertha", "alias")
    assert map_name_explain("Hertha Berlin", ["Hertha BSC", "Union Berlin"]) == (
        "Hertha BSC", "alias")
    # hedefin normalize karsiligi yoksa dal susar, eski davranis (None) korunur
    assert map_name("Hertha Berlin", ["Union Berlin"]) is None
