"""Komut satiri arayuzu.

Kullanim (proje kokunden):
    python -m odds_sim.cli init-db
    python -m odds_sim.cli fetch-history --leagues T1 E0 --seasons 5
    python -m odds_sim.cli fetch-odds --leagues T1 E0
    python -m odds_sim.cli list-sports
    python -m odds_sim.cli status
"""

import argparse
from collections import Counter

from dotenv import load_dotenv

from . import db, football_data_uk, joblock, odds_api, value, zaman


@joblock.guard("init-db", mutex="mutation")
def cmd_init_db(_args):
    conn = db.connect()
    db.init_db(conn)
    print(f"Veritabani hazir: {db.DB_PATH}")


@joblock.guard("fetch-history", mutex="mutation")
def cmd_fetch_history(args):
    from . import api_football

    conn = db.connect()
    db.init_db(conn)
    fd_leagues = [lg for lg in args.leagues if football_data_uk.is_supported(lg)]
    af_only = [lg for lg in args.leagues
               if not football_data_uk.is_supported(lg)
               and lg in api_football.LEAGUE_IDS]
    for lg in args.leagues:
        if not football_data_uk.is_supported(lg) and lg not in api_football.LEAGUE_IDS:
            print(f"UYARI: bilinmeyen lig kodu '{lg}', atlaniyor.")

    saved = football_data_uk.fetch_history(conn, fd_leagues, args.seasons)

    # football-data kaynaklarindan alinamayanlar + API-Football'a ozel ligler
    seasons = football_data_uk.season_codes(args.seasons)
    need_af = [lg for lg, n in saved.items()
               if n == 0 and lg in api_football.LEAGUE_IDS] + af_only
    for league in need_af:
        if not api_football.has_key():
            print(f"{league}: API-Football ile indirilebilir ama API_FOOTBALL_KEY tanimli "
                  f"degil. https://www.api-football.com adresinden ucretsiz anahtar alip "
                  f".env dosyasina ekleyin ve komutu tekrar calistirin.")
            continue
        print(f"{league}: API-Football'dan indiriliyor "
              f"(ucretsiz plan: dakikada 10 istek, sezonlar plana gore kisitli olabilir)...")
        api_football.fetch_history(conn, league, seasons)


@joblock.guard("fetch-odds", mutex="mutation")
def cmd_fetch_odds(args):
    conn = db.connect()
    db.init_db(conn)
    league_to_sport = {v: k for k, v in odds_api.SPORT_KEYS.items()}
    sport_keys = []
    for league in args.leagues:
        if league not in league_to_sport:
            print(f"UYARI: '{league}' icin sport_key tanimli degil, atlaniyor. "
                  f"Gecerli kodlar: {', '.join(league_to_sport)}")
            continue
        sport_keys.append(league_to_sport[league])
    if sport_keys:
        odds_api.fetch_odds(conn, sport_keys, kaynak="fetch-odds")


# Y-11 is kilidi: */30 cron'u onceki cekim asili kaldiysa uzerine binmesin;
# daily kosarken de atlanir — daily zaten oran ceker, binmek yalniz kota yakar
@joblock.guard("fetch-closing", skip_if_active=("daily",), mutex="mutation",
               mutex_wait_seconds=300)  # */30 cron: 5 dk beklemek sonrakine binmez
def cmd_fetch_closing(args):
    from . import value

    conn = db.connect()
    db.init_db(conn)
    leagues = odds_api.closing_targets(conn, window_hours=args.window_hours,
                                       min_gap_minutes=args.min_gap)
    # Korner kapanisi AYRI hedeflenir: bulk cekim korner tasimaz, acik
    # korner ayagi kapanis referansini ancak event ucundan alir. Bu
    # olmadan korner ayagi CLV'den duser (monitor.clv_report dropna) ve
    # kapsam on-sarti (clv_n/n >= %80) korner payi buyudukce YAPISAL
    # kilitlenirdi. Kota tabanina bilerek tabi degil: az istektir ve ACIK
    # kuponun kanit butunlugunu korur — kesif ertelenebilir, kapanis
    # ertelenemez (kacan kapanis geri gelmez).
    k_hedef = odds_api.corner_closing_targets(
        conn, window_hours=args.window_hours, min_gap_minutes=args.min_gap)
    # Kart kapanisi (2026-09-06): korner kapanisinin ikizi — acik kart ayagi
    # kapanis referansini yalniz event ucundan alir (CLV kapsam on-sarti).
    kt_hedef = odds_api.card_closing_targets(
        conn, window_hours=args.window_hours, min_gap_minutes=args.min_gap)
    if not leagues and not k_hedef and not kt_hedef:
        print("Kapanis cekimi gereken mac yok (yakin baslangicli ve taze "
              "cekimsiz mac bulunamadi) — kapanis istegi harcanmadi.")
    if leagues:
        print(f"Kapanis cekimi: {', '.join(leagues)}")
        odds_api.fetch_odds(conn, _sport_keys_for(leagues), kaynak="closing")
    if k_hedef:
        # Opsiyonel katman kalibi: korner kapanisindaki bir kirilma bulk
        # kapanis cekimini (ve cron kosumunu) oldurmemeli.
        try:
            print(f"Korner kapanisi: {len(k_hedef)} mac")
            odds_api.fetch_corner_events(conn, k_hedef)
        except Exception as e:
            conn.rollback()
            print(f"  korner kapanisi atlandi: {e}")
    if kt_hedef:
        try:
            print(f"Kart kapanisi: {len(kt_hedef)} mac")
            odds_api.fetch_card_events(conn, kt_hedef)
        except Exception as e:
            conn.rollback()
            print(f"  kart kapanisi atlandi: {e}")
    # Gun ici korner KESIF turu (2026-08-31, Hakan karari). Kadans ve dar
    # pencere odds_api.korner_gunici_kesif icinde (tur damgasi + kota
    # tabani); kirilma kapanis cekimini ve cron kosumunu dusurmez.
    # >>> GEREKCE DUZELTMESI (2026-09-01, olcumle): ilk yazim "korner
    # marketi MAC GUNU acilir, yalniz-daily kesif acilmamis marketi
    # goremiyordu" diyordu. BU CURUDU — odds-api tarafinda market cok daha
    # erken aciliyor (09-03 SP1 macinin korner marketi kickoff'a 55 SAAT
    # kala ZATEN acikti; Agustos ornekleminin 6/6 macinda mac gunu
    # 05:55Z'de acikti ve bes bolgede 8-10 buro tasiyordu). 08-31'de 4
    # macin elle cekilmesinin sebebi marketin kapali olmasi DEGIL, o
    # sabahki daily'nin FD on kosuluna takilmasiydi (kapi ayni gun oglen
    # 8a16cce ile tasindi). AYRIM: NESINE korner marketini gercekten mac
    # gunu acar (MTID=216, olculdu 31/31) — o iddia DOGRU kalir; bayatlayan
    # yalnizca ODDS-API hakkindaki ayni cumleydi.
    # TURUN KALAN MESRU ISLEVI: daily'nin dustugu/atladigi gunler icin
    # IKINCI SANS + 36h penceresine sonradan giren maclar.
    try:
        odds_api.korner_gunici_kesif(conn, value.CORNER_VALUE_LEAGUES)
    except Exception as e:
        conn.rollback()
        print(f"  gun ici korner kesfi atlandi: {e}")
    # Gun ici KART kesif turu (2026-09-06): korner turunun ikizi, ayri damga
    # (kart_gunici_son), lig ekseni value.KART_VALUE_LEAGUES (tek kaynak).
    try:
        odds_api.kart_gunici_kesif(conn, value.KART_VALUE_LEAGUES)
    except Exception as e:
        conn.rollback()
        print(f"  gun ici kart kesfi atlandi: {e}")
    # Oran yorungesi turu (2026-09-04, Hakan karari): 24h icinde maci olan
    # aktif liglerin konsensus fiyatini 2 saat kadansla oran_yorungesi'ne
    # yazar, ham buro satiri YAZMAZ (kadans/ufuk/kota odds_api.yorunge_turu
    # icinde). Arastirma akimi; kirilma kapanis cekimini ve cron kosumunu
    # dusurmez.
    try:
        odds_api.yorunge_turu(conn, list(value.ACTIVE_LEAGUES))
    except Exception as e:
        conn.rollback()
        print(f"  oran yorungesi turu atlandi: {e}")
    # Bet365 KAPANIS fotografi (2026-09-06): kickoff'a <=3 sa kalan ve daily
    # listelemesinde gorulmus fiksturlere api-football'dan mac basina 1 istek,
    # saatte bir (buro_yorungesi.KAPANIS_TAZELIK_DK). Odds-api kredisi
    # harcamaz; AF anahtari yoksa butce 0.
    try:
        from . import api_football, buro_yorungesi
        kb = buro_yorungesi.kapanis_cek(
            conn, api_limit=40 if api_football.has_key() else 0)
        if kb["hedef"]:
            print(f"  Bet365 kapanisi: {kb['yazilan']}/{kb['hedef']} fikstur "
                  f"({kb['istek']} istek)")
        for h in kb.get("hatalar") or []:
            print(f"  Bet365 kapanisi HATA: {h}")
    except Exception as e:
        conn.rollback()
        print(f"  bet365 kapanis fotografi atlandi: {e}")


def cmd_backtest(args):
    from . import backtest

    conn = db.connect()
    db.init_db(conn)
    for league in args.leagues:
        df = backtest.load_league(conn, league)
        if df.empty:
            print(f"{league}: veri yok, atlaniyor")
            continue
        print(f"{league}: {len(df)} mac uzerinde backtest calisiyor "
              f"(yeniden egitim araligi {args.retrain_days} gun"
              + (f", harman a={args.harman}" if args.harman is not None else "")
              + ")...")
        results = backtest.run_backtest(df, retrain_days=args.retrain_days, xi=args.xi,
                                        test_league=league, blend_alpha=args.harman)
        backtest.print_report(league, results)
        if args.harman is not None and "w" in results:
            harmanli = results["w"] > 0
            print(f"  harman   : maclarin %{100 * harmanli.mean():.0f}'inde aktif "
                  f"(n={int(harmanli.sum())}/{len(results)}); "
                  f"aktif maclarda w={args.harman}")


@joblock.guard("predict", mutex="mutation")
def cmd_predict(args):
    from . import predict

    conn = db.connect()
    db.init_db(conn)
    for league in args.leagues:
        results = predict.predict_league(conn, league, xi=args.xi)
        predict.print_predictions(league, results)


def cmd_value(args):
    from . import value

    conn = db.connect()
    db.init_db(conn)
    for league in args.leagues:
        picks = value.value_picks(conn, league, blend=args.blend, min_ev=args.min_ev)
        value.print_picks(league, picks)


@joblock.guard("coupon", mutex="mutation")
def cmd_coupon(args):
    from . import coupon, value

    conn = db.connect()
    db.init_db(conn)
    all_picks = []
    for league in args.leagues:
        picks = value.value_picks(conn, league, blend=args.blend, min_ev=args.min_ev)
        if not picks.empty:
            all_picks.append(picks)
    if not all_picks:
        print("Pozitif degerli secim bulunamadi. Ipuclari: once fetch-odds ve predict "
              "calistirin; --min-ev esigini dusurmeyi deneyin.")
        return
    import pandas as pd
    picks = pd.concat(all_picks, ignore_index=True).sort_values("ev", ascending=False)

    singles = coupon.build_singles(picks, top=args.top, min_prob=args.min_prob)
    coupon.print_singles(singles)

    combos = coupon.build_combos(picks, legs=args.legs, target_odds=args.target_odds,
                                 top=args.top, min_prob=args.min_prob)
    # Maruziyet kurali kayit sinirinda (coupon.save_coupon, Y-03): acik
    # kuponlu maca ikinci kupon acilamaz — ayni koşudaki kombineler arasi
    # ortak maclar ve kombine+tekli cakismasi da boylece tek tek elenir.
    # M8: kayit sinirinin BEKLENEN redleri (maruziyet, kickoff/durum, bayat
    # fiyat, pencere butcesi) adayi atlar ve parti DEVAM eder — eskiden
    # yalniz ExposureError yakalaniyordu, digerleri kalan adaylari da
    # dusuruyordu. Gerekce adaya yazilir: tek sebebe sabit etiket artik
    # yanlis bilgi olurdu.
    saved_ids = None
    notes: list[str | None] = []
    n_combo = n_single = 0
    elenen: list[str] = []
    if args.save and combos:
        saved_ids = []
        for c in combos:
            try:
                saved_ids.append(coupon.save_coupon(
                    conn, "combo", c["legs"], c["total_price"],
                    c["win_prob"], c["ev"]))
                notes.append(None)
                n_combo += 1
            except coupon.GATE_ERRORS as e:
                neden = coupon.gate_reason(e)
                saved_ids.append(None)
                notes.append(neden)
                elenen.append(neden)
    coupon.print_combos(combos, saved_ids, notes or None)
    if args.save and singles:
        for leg in singles:
            try:
                coupon.save_coupon(conn, "single", [leg], leg["price"],
                                   leg["p_est"], leg["ev"])
                n_single += 1
            except coupon.GATE_ERRORS as e:
                neden = coupon.gate_reason(e)
                elenen.append(neden)
                print(f"  (tekli atlandi — {neden}: {e})")
    if args.save:
        ozet = ", ".join(f"{n}x {r}" for r, n in sorted(Counter(elenen).items()))
        print(f"\n{n_single} tek mac + {n_combo} kombine kupon kaydedildi"
              + (f"; {len(elenen)} aday kayit kapisinda elendi ({ozet})."
                 if elenen else "."))


def _sport_keys_for(leagues):
    league_to_sport = {v: k for k, v in odds_api.SPORT_KEYS.items()}
    return [league_to_sport[lg] for lg in leagues if lg in league_to_sport]


@joblock.guard("settle", mutex="mutation")
def cmd_settle(args):
    from . import settle

    conn = db.connect()
    db.init_db(conn)
    updated = settle.fetch_scores(conn, _sport_keys_for(args.leagues), days_from=args.days)
    s = settle.run_settlement(conn)
    print(f"{updated} mac sonucu islendi; {s['stats']} maca istatistik ikizi, "
          f"{s['voided']} mac iptal (void), {s['legs']} ayak cozuldu, "
          f"{s['coupons']} kupon kapandi.")
    settle.print_report(settle.report(conn))


def cmd_report(_args):
    from . import settle

    conn = db.connect()
    db.init_db(conn)
    settle.print_report(settle.report(conn))


def cmd_butce_sim(args):
    from pathlib import Path

    from . import bankroll, butce

    conn = db.connect()
    db.init_db(conn)
    if args.yenile:
        src = Path(args.yenile)
        n = butce.distill(src)
        print(f"Akis yenilendi: {n} kapili ayak -> {butce.STREAM_PATH.name}")
    stream = butce.load_stream()
    current = bankroll.get_bankroll(conn)
    p_min, p_max = bankroll.platform_limits(conn)
    banks = [args.kasa] if args.kasa else butce.scenario_banks(current)
    table, _ = butce.simulate(stream, banks, min_stake=p_min, max_stake=p_max)
    butce.print_table(table, current=current)
    blok = butce.simulate_matchdays(stream, banks, min_stake=p_min, max_stake=p_max)
    butce.print_matchday_table(blok, current=current)
    if current > 0:
        st = butce.month_status(conn, bank=current)
        close = butce.simulate_month_close(stream, current, st,
                                           min_stake=p_min, max_stake=p_max)
        print(f"\n=== Ay ici durum ({st['month']}, kasa {current:,.0f} TL) ===")
        print(f"  sonuclanan      : {st['won'] + st['lost']} kupon "
              f"(kazanan {st['won']}), min alti atlanan {st['skipped']}")
        print(f"  ay K/Z          : {st['pnl']:+,.0f} TL "
              f"(slip -%1/ayak: {st['pnl_slip']:+,.0f} TL)")
        # acik risk cohort'suzdur (Codex RISK-02): onceki ayin acigi da
        # sayilir — "Ay ici durum" basligi altinda etiketsiz basilinca
        # panelin duzeltilen yaniltmasi burada tekrarlaniyordu
        print(f"  acik risk       : {st['open_risk']:,.0f} TL "
              f"({st['open_n']} kasa katmanli kupon, TUM aylar)")
        print(f"  firsat maliyeti : atlanan kuponlarin sanal K/Z'si "
              f"{st['skipped_pnl']:+,.0f} TL (limit olmasaydi)")
        print(f"  kalan cekilis   : ~{close['n_kalan']} ayak "
              f"(acik kuponlar + kalan gunler, tarihsel havuzdan)")
        print(f"  AYI EKSIDE BITIRME: %{close['p_zarar'] * 100:.0f}  "
              f"(ay sonu banti {close['p5']:+,.0f} … {close['medyan']:+,.0f} "
              f"… {close['p95']:+,.0f} TL)")


@joblock.guard("fetch-xg", mutex="mutation")
def cmd_fetch_xg(args):
    from . import xg

    conn = db.connect()
    db.init_db(conn)
    if args.bayragi_sil:
        # Codex bulgu 3: xg_af_yok_* KALICI ve tek yonluydu — saglayici
        # sezonu sonradan yayinlarsa bayrak elle temizlenemiyordu.
        lig, sezon = args.bayragi_sil[0], args.bayragi_sil[1]
        anahtar = f"xg_af_yok_{lig}_{sezon}"
        if db.delete_meta(conn, anahtar):
            print(f"Bayrak silindi: {anahtar} — sonraki fetch-xg o sezonu "
                  "yeniden deneyecek.")
        else:
            print(f"Bayrak yok: {anahtar} (silinecek bir sey bulunamadi)")
        return
    if args.durum:
        xg.print_coverage(conn)
        xg.print_probe_status(conn)
        return
    xg.backfill(conn, api_limit=args.api_limit, sleep_s=args.bekleme)


@joblock.guard("fetch-donem", mutex="mutation")
def cmd_fetch_donem(args):
    from . import donem_istatistik

    conn = db.connect()
    db.init_db(conn)
    if args.durum:
        donem_istatistik.print_kapsam(conn)
        return
    ligler = tuple(args.ligler) if args.ligler else None
    sezonlar = [int(s) for s in args.sezonlar] if args.sezonlar else None
    donem_istatistik.topla(conn, api_limit=args.api_limit, sleep_s=args.bekleme,
                           ligler=ligler, sezon_listesi=sezonlar, kuru=args.kuru)
    if not args.kuru:
        donem_istatistik.print_kapsam(conn)


@joblock.guard("fetch-bet365", mutex="mutation")
def cmd_fetch_bet365(args):
    from . import buro_yorungesi

    conn = db.connect()
    db.init_db(conn)
    if args.durum:
        buro_yorungesi.print_kapsam(conn)
        return
    if args.kapanis:
        kb = buro_yorungesi.kapanis_cek(conn, api_limit=args.api_limit)
        print(f"Bet365 kapanisi: {kb['yazilan']}/{kb['hedef']} fikstur, "
              f"{kb['istek']} istek, {kb['satir']} satir")
    else:
        ligler = tuple(args.ligler) if args.ligler else None
        b = buro_yorungesi.cek(conn, api_limit=args.api_limit, sleep_s=args.bekleme,
                               ligler=ligler)
        for satir in buro_yorungesi.cek_ozeti(b):
            print(satir)
        for lg, lo in b["ligler"].items():
            print(f"  {lg}: {lo}")
    buro_yorungesi.print_kapsam(conn)


@joblock.guard("fetch-nesine", mutex="mutation")
def cmd_fetch_nesine(args):
    from . import makas, nesine

    conn = db.connect()
    db.init_db(conn)
    nesine.run(conn)
    makas.print_report(conn)


@joblock.guard("makas", mutex="mutation")
def cmd_makas(args):
    from . import makas

    conn = db.connect()
    db.init_db(conn)
    if args.ekle:
        leg_id, price = int(args.ekle[0]), float(args.ekle[1])
        makas.add_quote(conn, leg_id, price)
        print(f"Kaydedildi: ayak {leg_id} -> platform orani {price:.2f}")
    makas.print_report(conn)


@joblock.guard("kasa", mutex="mutation")
def cmd_kasa(args):
    from . import bankroll

    conn = db.connect()
    db.init_db(conn)
    if args.set is not None:
        bankroll.set_bankroll(conn, args.set)
    if args.min is not None or args.max is not None:
        bankroll.set_platform_limits(conn, min_tl=args.min, max_tl=args.max)
    bank = bankroll.get_bankroll(conn)
    p_min, p_max = bankroll.platform_limits(conn)
    esik = bankroll.min_viable_bankroll(p_min)
    mx = f", maksimumu {p_max:,.0f} TL" if p_max else ""
    print(f"Kasa: {bank:,.0f} TL  (platform minimumu {p_min:,.0f} TL{mx})")
    if bank <= 0:
        print("TL katmani kapali — kagit kuponlara TL tutar yazilmiyor. "
              f"Acmak icin: kasa --set <tutar> (ilk bahis esigi {esik:,.0f} TL).")
    elif bank < esik:
        print(f"UYARI: kasa ilk bahis esiginin ({esik:,.0f} TL) altinda — "
              f"hicbir secim %1.25 tavanla {p_min:,.0f} TL'ye ulasamaz, akis kapali.")
    else:
        print(f"Bahis tutari = Kelly/8 payi x kasa (5 TL'ye asagi yuvarli); "
              f"{p_min:,.0f} TL alti secim atlanir"
              + (f", {p_max:,.0f} TL ustu kirpilir." if p_max else "."))


# panel/CLI/cron tek mutasyon siniri. mutex_wait_seconds ZORUNLU: beklemesiz
# halde 09:00'a denk gelen KISA bir panel islemi gunun TUM rutinini
# atlatiyordu (2026-08-01 bulgusu) — gunluk kanit defteri bir gun kaybederdi.
# Tavan 1800: OLCULEN en kotu mesru panel mutasyonu ~945 sn (settle 10 lig x
# http_client'in 30 sn timeout + 2 retry ustu) — 900 onun ALTINDAYDI.
@joblock.guard("daily", mutex="mutation", mutex_wait_seconds=1800)
def cmd_daily(args):
    """Gunluk rutin: oran cek -> sonuc isle -> tahmin -> kagit kupon -> rapor."""
    import pandas as pd

    from . import coupon, monitor, notify, predict, settle, value

    conn = db.connect()
    db.init_db(conn)
    print(">> Oranlar cekiliyor...")
    # SAVUNMA DERINLIGI — BIRINCIL KATMAN (2026-08-24). Bu cagri, alti
    # kardesinin (korner, tarihsel tazeleme, skor, uzlastirma, nesine, xG)
    # aksine CIPLAKTI ve kirilinca cmd_daily ILK ADIMDA oluyordu: ardindan
    # gelen HER SEY — skor cekimi, run_settlement, tahmin, kagit kupon,
    # monitor — hic kosmuyordu.
    #
    # Onemi teorik degil, olculdu: birincil kirilma sebebi The Odds API
    # kota bitisidir (odds_api._get 401/429'da OddsApiError firlatir ve
    # http_client 4xx'i BILEREK yeniden denemez). Kota bittigi gun skor
    # cekiminin kosmamasi, acik kuponlu macin 72 saatte VOID olmasi
    # demektir (settle.VOID_AFTER_HOURS) — void ayak monitor.readiness'in
    # N>=300 sayacina GIRMEZ, yani kanit defterinden KALICI duser. Ciplak
    # birakmanin bedeli "bugun oran gelmedi" degil, "o gunun kanitini
    # kaybettik"ti; oysa skor cekimi DB'den beslenen settlement zincirinin
    # tek dis girdisidir ve oranlardan BAGIMSIZ degerlidir.
    #
    # DAL HICBIR KAPIYI GEVSETMEZ: oranlar bayat kalir ve I-07'nin tazelik
    # kapisi (value.MAX_ODDS_AGE_H) ile coupon._assert_current_odds
    # yerinde durur — esigi asan mac+market ne deger analizine ne kupona
    # girebilir, yani "bayat fiyattan kagit kupon" yolu ACILMAZ. Panelin
    # tazelik cipi de ayni olcuden beslendigi icin ariza GORUNUR kalir.
    # Ikinci bir ad-hoc kapi EKLENMEDI (tek kaynak ilkesi).
    try:
        odds_api.fetch_odds(conn, _sport_keys_for(args.leagues), kaynak="daily")
    except Exception as e:
        # Rollback ZORUNLU: fetch_odds lig basina commit eder ama olay
        # dongusunun ICINDE de yazar (gecersiz fiyat -> IngestValidationError),
        # yani geride yarim bir lig kalabilir ve o yarim yazim ~40 satir
        # asagidaki run_settlement'in commit'ine takilip KALICILASIR.
        # KABUL EDILEN KAYIP: son basarili ligin record_quota olcumu de
        # duser (fetch_odds commit'i record_quota'dan ONCE gelir) — alti
        # kardes dalda ayni ozellik zaten var; kota sozlesmesini burada
        # tek tarafli degistirmek kapsam disi.
        conn.rollback()
        print(f"  UYARI — oran cekimi atlandi: {e}")
        print("  Rutinin KALANI kosmaya devam ediyor (skor -> settlement -> "
              "tahmin -> kagit kupon -> monitor); kritik olan skor cekimidir, "
              "cunku sonucu yazilmayan acik kuponlu mac "
              f"{settle.VOID_AFTER_HOURS} saatte void olur ve kanit "
              "defterinden kalici duser.")
        print(f"  Oranlar bu kosumda TAZELENMEDI: {value.MAX_ODDS_AGE_H} "
              "saati asan mac+market deger analizinden ve kupon akisindan "
              "kendiliginden duser (I-07) — panelin tazelik cipi de bunu "
              "gosterir.")
    # Korner KESIF cekimi (2026-08-18, Hakan karari): kalibrasyon kapisini
    # gecmis liglerle sinirli (value.CORNER_VALUE_LEAGUES), pencere
    # value.MAX_ODDS_AGE_H'den gelir (daha erken cekilen fiyat kupon aninda
    # zaten bayat kapisina takilir — istek bosa gider).
    # [DUZELTME 2026-09-01: burada "FD-arsivi-akiyor on kosulu
    # corner_targets icinde" yaziyordu; kapi 2026-08-31'de (8a16cce)
    # CEKIMDEN AYAK ACMAYA tasindi. corner_targets FD durumunu artik
    # yalniz RAPOR EDER; ayak acmayi coupon._assert_corner_settleable
    # kapatir.] Kota tabani: fetch_odds az once
    # kostu, olcum dakikalar taze — SERH (2026-08-24): fetch_odds artik
    # yakalaniyor, yani DUSTUGU kosumda buradaki olcum son BASARILI
    # cekimden kalmadir. Zararsiz: kotanin bittigi hal zaten tabanin
    # (KORNER_KOTA_TABANI) altinda okunur ve kesif atlanir; taze olmayan
    # olcum kesifi yanlislikla ACAMAZ, yalnizca gec kapatabilir.
    # Opsiyonel katman — kirilma rutini kesmez.
    print(">> Korner oranlari (kesif; kalibrasyon kapisini gecen ligler)...")
    try:
        uygun, kalan = odds_api.korner_kota_uygun(conn)
        if not uygun:
            print(f"  atlandi: kalan istek {kalan} < taban "
                  f"{odds_api.KORNER_KOTA_TABANI} — temel cekim + CLV "
                  "kapanisi oncelikli, kesif ertelenebilir")
        else:
            k_hedef = odds_api.corner_targets(
                conn, value.CORNER_VALUE_LEAGUES,
                within_hours=value.MAX_ODDS_AGE_H)
            if k_hedef:
                odds_api.fetch_corner_events(conn, k_hedef)
            else:
                print("  cekilecek korner hedefi yok — istek harcanmadi.")
    except Exception as e:
        conn.rollback()
        print(f"  korner cekimi atlandi: {e}")
    # KART KESIF cekimi (2026-09-06, Hakan "onerilenleri uygula"): korner
    # kesfinin IKIZI — lig ekseni value.KART_VALUE_LEAGUES (M ureticisinin
    # sinavi gectigi ve uretimde var olan ligler), pencere value.MAX_ODDS_AGE_H,
    # ayni kota tabani, mac basina market x bolge = 5 kredi. FD durumu
    # RAPOR edilir; ayak acma kapisi coupon._assert_corner_settleable (kart
    # ayagi da ayni kapidan gecer). Opsiyonel katman — kirilma rutini kesmez.
    print(">> Kart oranlari (kesif; model sinavini gecen ligler)...")
    try:
        uygun, kalan = odds_api.korner_kota_uygun(conn)
        if not uygun:
            print(f"  atlandi: kalan istek {kalan} < taban "
                  f"{odds_api.KORNER_KOTA_TABANI} — temel cekim + CLV "
                  "kapanisi oncelikli, kesif ertelenebilir")
        else:
            kt_hedef = odds_api.card_targets(
                conn, value.KART_VALUE_LEAGUES,
                within_hours=value.MAX_ODDS_AGE_H)
            if kt_hedef:
                odds_api.fetch_card_events(conn, kt_hedef)
            else:
                print("  cekilecek kart hedefi yok — istek harcanmadi.")
    except Exception as e:
        conn.rollback()
        print(f"  kart cekimi atlandi: {e}")
    # Alternate totals merdiveni (2026-09-01, Hakan karari): piyasanin TAM
    # gol dagilimi — Dixon-Coles skor matrisinin PIYASA REFERANSI. Korner
    # kesfiyle AYNI savunma kalibi (opsiyonel katman, kirilma rutini
    # kesmez) ve AYNI hedefleme disiplini (36h pencere + 20h tazelik +
    # kota tabani). Korner'den FARKI: FD on kosulu YOKTUR (alt_totals
    # oynanmaz, sonuclanma sorusu dogmaz) ve pencere TUM aktif ligleri
    # kapsar (predict o alti ligde kosar, teshis de orada anlamli).
    # KARAR AKISINA YAPISAL KAPALI — bkz. odds_api.ALT_TOTALS_DB_MARKET
    # blogu; konsensus kurulamaz, tahmin yazilmaz, settle tanimaz.
    print(">> Alternate totals merdiveni (arastirma; karar akisina kapali)...")
    try:
        uygun, kalan = odds_api.korner_kota_uygun(conn)
        if not uygun:
            print(f"  atlandi: kalan istek {kalan} < taban "
                  f"{odds_api.KORNER_KOTA_TABANI} — temel cekim oncelikli")
        else:
            # Yalniz AKIS ligleri (Hakan karari 2026-09-01 "alti aktif lig");
            # izleme ligleri (value.IZLEME_LEAGUES) bu arastirma cekimine girmez.
            at_hedef = odds_api.alt_totals_targets(
                conn, [lg for lg in args.leagues if lg in value.ACTIVE_LEAGUES],
                within_hours=value.MAX_ODDS_AGE_H)
            if at_hedef:
                odds_api.fetch_alt_totals(conn, at_hedef)
            else:
                print("  cekilecek alt-totals hedefi yok — istek harcanmadi.")
    except Exception as e:
        conn.rollback()
        print(f"  alt-totals cekimi atlandi: {e}")
    print(">> Gecmis sonuclar tazeleniyor (football-data.co.uk)...")
    # Takip edilen TUM ligler tazelenir — sunucu (Finlandiya) ana siteye erisir,
    # oranlar da gelir. Eski kapsam yalniz ayna ligleriydi (E0/D1/SP1/I1/F1);
    # T1/B1 bu yuzden 25-26 sezonunu hic almamisti (3. kontrol, 2026-07-24).
    # TR'den kosulursa ana site engellidir: ayna T1/B1 icermez, fetch_history
    # o ligleri zarifce atlar.
    fd_leagues = [lg for lg in args.leagues if lg in football_data_uk.LEAGUES]
    # feeder ligler de tazelenir (terfi edenlerin guncel formu modele girsin;
    # yalniz football-data karsiligi olanlar — T1B'nin kaynagi yok)
    from .backtest import FEEDER_LEAGUE
    fd_leagues += [f for f in (FEEDER_LEAGUE.get(lg) for lg in args.leagues)
                   if f and f in football_data_uk.FD_CODES]
    if fd_leagues:
        # Savunma derinligi: tarihsel tazeleme OPSIYONEL bir katmandir —
        # buradaki beklenmedik bir kirilma oran/skor/settlement/tahmin/kupon
        # zincirini oldurmemeli (reconcile_status ve nesine ile ayni kalip).
        try:
            football_data_uk.fetch_history(conn, fd_leagues, 1)
        except Exception as e:
            conn.rollback()   # yarim sezon sonraki commit'e takilip kaliciya yazilmasin
            print(f"  tarihsel tazeleme atlandi: {e}")
    print(">> Sonuclar isleniyor...")
    # istek tasarrufu: yalnizca sonucu bekleyen (baslamis ama sonuclanmamis)
    # maci olan liglerin skorlari sorgulanir (Y-07: datetime karsilastirmasi
    # settle.pending_score_leagues icinde)
    started = settle.pending_score_leagues(conn)
    pending = [lg for lg in args.leagues if lg in started]
    if pending:
        # Skor cekimi de opsiyonel katman gibi sarilir: buradaki bir kirilma
        # settlement/tahmin/kupon/monitor adimlarini oldurmemeli.
        try:
            settle.fetch_scores(conn, _sport_keys_for(pending))
        except Exception as e:
            conn.rollback()
            print(f"  skor cekimi atlandi: {e}")
    else:
        print("Sonucu bekleyen mac yok, skor istegi atlandi.")
    # Y-10 saglayici durum uzlastirmasi: 72 saatlik zaman-asimi cikarimi
    # yerine gercek saglayici durumu (sorunlu mac yoksa istek harcamaz;
    # hata rutini kesmez — prob opsiyonel katmandir)
    print(">> Saglayici durum uzlastirmasi (Y-10)...")
    try:
        rec = settle.reconcile_status(conn, args.leagues)
        if rec.get("atlandi"):
            print(f"  atlandi: {rec['atlandi']}")
        elif rec["sorunlu"] == 0:
            print("  kickoff'u gecmis sonucsuz mac yok — istek harcanmadi.")
        else:
            bos = rec.get("bos_yanit", 0)
            print(f"  {rec['sorunlu']} sorunlu mac, {rec['istek']} istek: "
                  f"erteleme {rec['erteleme']}, iptal-void {rec['iptal_void']}, "
                  f"iptal-suphesi {rec['iptal_suphesi']}, "
                  f"gec-sonuc {rec['gec_sonuc']}"
                  + (f", BOS YANIT {bos}" if bos else ""))
    except Exception as e:  # beklenmedik kirilma rutini kesmesin
        # ROLLBACK ZORUNLU (7. bagimsiz inceleme, 2026-08-18 — P-08'in GERCEK
        # kusuru buydu; rapor "ara commit"i suclamisti ama 2x2 nedensellik
        # testi onu ZARARSIZ gosterdi, yirtik durumu URETEN sey tam da bu
        # eksik rollback'ti). reconcile_status lig grubu basina yazar ve
        # mac dongusunun ortasinda kirilirsa geride COMMIT EDILMEMIS yarim
        # bir grup birakir; bu satir olmadan o yarim durum, ~5 satir
        # asagidaki run_settlement'in commit'ine takilip KALICILASIR.
        # Uc kardes dalda (korner, fetch_history, fetch_scores) zaten var.
        conn.rollback()
        print(f"  durum uzlastirmasi atlandi: {e}")
    # Y-11 sinirli retry: panel kullanicisinin es zamanli yazmasi 30 sn
    # busy timeout'u asarsa rutin yarim kalmasin — yalniz iki buyuk yazma
    # noktasi sarilir (oran upsert'leri kisa parti commit'lidir, timeout yeter)
    s = joblock.retry_locked(lambda: settle.run_settlement(conn))
    if s["stats"]:
        # 2026-08-25: sync_match_stats artik korner + ilk yari + KART kopyalar
        # ve donen sayi "eslesen" degil DEGISEN mac sayisidir (no-op yazim
        # yapilmaz — model/Sonuclar onbelleklerini bosuna dusurmemek icin).
        print(f"{s['stats']} maca arsiv ikizinden olcum islendi "
              "(korner + ilk yari + kart).")
    if s["voided"]:
        print(f"{s['voided']} mac {settle.VOID_AFTER_HOURS} saati asan "
              "belirsizlik nedeniyle iptal (void) sayildi.")
    # Ad denetimi TAHMINDEN ONCE: eslesmeyen ad sessizce lig sonu varsayilan
    # gucune duser ve bu KENDILIGINDEN gorunur olmaz (kapi kupondan uzak
    # tutar, panel gostermeye devam eder). Uyari, etkiledigi tahminlerin
    # ustunde ciksin. Ag istegi yok — DB'deki fiksturden calisir.
    print(">> Ad denetimi (fikstur -> tarihsel evren)...")
    predict.print_name_audit(predict.audit_names(conn, args.leagues))

    print(">> Tahminler guncelleniyor...")
    # ALT-TOTALS MODEL DEFTERI (2026-09-03; alt totals sinav protokolunun
    # on-sarti P1): merdiveni cekilmis maclarin canli toplam-gol marjinali
    # data/alt_totals_model.csv'ye yazilir. LOO/pin defterleriyle ayni ilke —
    # karar akisina SIFIR etki, yalniz CSV. Yazim opsiyonel katmandir:
    # kirilma tahmin/kupon zincirini kesmez.
    alt_model_satirlar: list[dict] = []
    for league in args.leagues:
        results = predict.predict_league(conn, league,
                                         alt_totals_topla=alt_model_satirlar)
        predict.print_predictions(league, results)
    try:
        n_alt = value.alt_totals_model_yaz(alt_model_satirlar)
        if n_alt:
            print(f"  Alt-totals model defteri: {n_alt} satir deftere eklendi "
                  f"(data/{value.ALT_TOTALS_MODEL_DOSYA})")
    except Exception as e:  # olcum defteri rutini durduramaz
        conn.rollback()
        print(f"Alt-totals model defteri atlandi: {e}")

    print(">> Gunluk kagit kuponlar kaydediliyor...")
    # LOO paralel olcum defteri (2026-08-21 Hakan karari): iki konsensus
    # yan yana kaydedilir, karar akisi DEGISMEZ (value.py LOO blogu).
    # Korner pin defteri de ayni ilkeyle toplanir (2026-08-28 Hakan karari;
    # value.py KORNER PIN blogu) — CSV yazimi Nesine adimindan SONRA, ayni
    # bultenin icra fiyati satirlara islensin diye.
    loo_satirlar: list[dict] = []
    pin_satirlar: list[dict] = []
    frames = [value.value_picks(conn, lg, blend=value.LIVE_BLEND, min_ev=0.02,
                                loo_topla=loo_satirlar,
                                pin_topla=pin_satirlar)
              for lg in args.leagues]
    n_loo = value.loo_yaz(loo_satirlar)
    if n_loo:
        print(f"  LOO paralel olcum: {n_loo} satir deftere eklendi "
              f"(data/{value.LOO_OLCUM_DOSYA})")
    frames = [f for f in frames if not f.empty]
    ids = []
    if frames:
        picks = pd.concat(frames, ignore_index=True)
        n_shadow = value.record_shadow(conn, picks)
        if n_shadow:
            print(f"Golge deftere {n_shadow} yeni aday kaydedildi "
                  "(kupon disi firsat maliyeti analizi icin).")
        # Tekrarli fotograf (2026-09-07): golge defterin ILK-goruntu sinirini
        # ileriye donuk kapatir. Sayi SESSIZ gecmez — "fotograf alinmadi" ile
        # "aday yoktu" ayni sey degildir (ufuk kirpmasinin emsali).
        n_foto = value.record_pick_snapshot(conn, picks)
        print(f"  Tekrarli fotograf: {n_foto} satir (pick_snapshots; "
              "salt arastirma, karar akisina kapali).")
        ids = joblock.retry_locked(lambda: coupon.auto_save_daily(conn, picks))
        print(f"{len(ids)} yeni kagit kupon kaydedildi."
              if ids else "Yeni kupon yok (deger yok veya mevcutlarla ayni).")
    else:
        print("Degerli secim yok, kupon kaydedilmedi.")

    # Nesine makas olcumu: kuponlar kesildikten HEMEN sonra — fis fiyati
    # ile Nesine fiyati ayni ana ait olsun (olcum temizligi). Hata rutini
    # durdurmaz; elle olcum formu yedek yol olarak durur.
    print(">> Nesine oranlari olculuyor...")
    bulletin = None
    try:
        from . import nesine
        bulletin = nesine.fetch_bulletin()
        nesine.run(conn, bulletin=bulletin)
    except Exception as e:  # beklenmedik kirilma rutini kesmesin
        # nesine.run KENDI ICINDE HIC COMMIT ETMEZ (olculdu: 0 commit) —
        # yarim kalan platform_quotes yazimi burada dusurulmezse ~15 satir
        # asagidaki monitor.print_monitor'un commit'ine takilir
        # (void_played_audit -> db.log_status yazar ve COMMIT EDER; ampirik
        # olarak olculdu 2026-08-18). Kismi makas olcumu deftere girmemeli.
        conn.rollback()
        print(f"Nesine olcumu atlandi: {e}")

    # Korner tek-buro paralel olcumu (2026-08-28 Hakan karari): bulten
    # geldiyse ayni anin Nesine icra fiyati (oran + MBS) satirlara islenir;
    # bulten yoksa/nesine dustuyse kolonlar None kalir — OLCUM KAYBOLMAZ,
    # CSV yine yazilir. DB'ye dokunulmaz (yalniz data/*.csv).
    try:
        if bulletin is not None and pin_satirlar:
            from . import nesine
            nesine.korner_fiyatla(bulletin, pin_satirlar)
            # Kart satirlari AYNI listede (market='cards'); Nesine KART PUANI
            # (MTID 301) icra fiyati islenir, defter ayri dosyaya yazilir.
            nesine.kart_fiyatla(bulletin, pin_satirlar)
        n_pin = value.korner_pin_yaz(pin_satirlar)
        if n_pin:
            print(f"  Korner pin olcumu: {n_pin} satir deftere eklendi "
                  f"(data/{value.KORNER_PIN_DOSYA})")
        n_kpin = value.kart_pin_yaz(pin_satirlar)
        if n_kpin:
            print(f"  Kart pin olcumu: {n_kpin} satir deftere eklendi "
                  f"(data/{value.KART_PIN_DOSYA})")
    except Exception as e:  # olcum defteri rutini durduramaz
        conn.rollback()
        print(f"Korner/kart pin olcumu atlandi: {e}")

    # IY/MS radari Nesine olcumu (2026-08-28): AYNI bultenden radar
    # evreninin IY/MS oranlari data/iyms_nesine.csv'ye yazilir (0 ek istek).
    # Radar sayfasi bilgi kolonu olarak gosterir — deger iddiasi degildir;
    # IYMS_N eslemesi her macta IY 1X2 marjinal kontrolunden gecer.
    try:
        if bulletin is not None:
            from . import nesine
            s = nesine.iyms_olcum_yaz(conn, bulletin)
            if s.get("yazilan_mac"):
                print(f"  IY/MS Nesine olcumu: {s['yazilan_mac']} mac "
                      f"(data/{nesine.IYMS_NESINE_DOSYA})")
    except Exception as e:  # olcum rutini durduramaz
        conn.rollback()
        print(f"IY/MS Nesine olcumu atlandi: {e}")

    # xG tarihsel toplama dilimi (yol haritasi #2): backlog varken her sabah
    # API-Football kotasindan bir dilim harcar (~3 haftada tamamlanir);
    # backlog bitince istek atmaz. Model validasyonu SEZON ARASI isidir —
    # bu adim yalnizca veri biriktirir, canli akisa dokunmaz.
    try:
        from . import api_football, xg
        print(">> xG tarihsel dilimi...")
        xg.backfill(conn, api_limit=85 if api_football.has_key() else 0)
    except Exception as e:
        # xg.backfill parti basina commit eder (3 nokta), yani TAMAMLANMIS
        # partiler zaten kalicidir ve rollback onlara dokunmaz; dusen sey
        # yalniz kirilma anindaki YARIM partidir. Rollback olmadan o yarim
        # parti monitor.print_monitor'un commit'ine takilip xG defterine
        # girer — model girdisi oldugu icin en pahali dal burasi.
        conn.rollback()
        print(f"xG dilimi atlandi: {e}")

    # Yari bazli istatistik dilimi (2026-09-06, Hakan "AF yari verisini de
    # bagla"): sonuclanmis ARSIV maci basina 1 api-football istegi
    # (+ lig-sezon basina 1 fikstur listesi), sezon-major (once butun
    # liglerin guncel sezonu), gunluk tavan 250 / bekleme 0,6 sn (~2,5 dk;
    # Pro dususe tavan 0'a cekilir — AF ucretsiz plan gunde 100).
    # SALT GOSTERIM (Sonuclar detayi) — karar akisina girmez.
    # xG diliminden SONRA: T1/B1'de xg dilimi zaten kosmus olur; buradaki
    # fill-only xG yalniz hala NULL olan maclari doldurur.
    try:
        from . import donem_istatistik
        print(">> Yari bazli istatistik dilimi (api-football)...")
        donem_istatistik.topla(conn, api_limit=250 if api_football.has_key() else 0,
                               sleep_s=0.6)
    except Exception as e:
        conn.rollback()
        print(f"Yari istatistik dilimi atlandi: {e}")

    # Bet365 yorungesi (2026-09-06, Hakan "Onerilenleri uygula"): yedi panel
    # ligi icin api-football /odds listeleme fotografi (lig basina 1 fikstur
    # + 3-4 sayfa, ~35 istek/gun); ilk fotograf = Bet365 ACILISI (~14 gun
    # once). Arastirma/gosterim akimi (Oran Arama Bet365 'acilis' turu),
    # karar akisina kapali; Pro dususe butce 0 → sessiz atlama, bosluk
    # sonradan DOLDURULAMAZ (acilis ancak o gun gorulur).
    try:
        from . import buro_yorungesi
        print(">> Bet365 yorungesi (api-football /odds)...")
        b = buro_yorungesi.cek(conn, api_limit=80 if api_football.has_key() else 0,
                               sleep_s=0.5)
        # lig basina HATA satiri dahil (toplamdan gorunmez): buro_yorungesi.cek_ozeti
        for satir in buro_yorungesi.cek_ozeti(b):
            print(satir)
    except Exception as e:
        conn.rollback()
        print(f"Bet365 yorungesi atlandi: {e}")

    r = settle.report(conn)
    settle.print_report(r)
    monitor.print_monitor(conn)

    if notify.enabled():
        try:
            notify.send(notify.format_daily(conn, ids, r))
            print("Telegram ozeti gonderildi.")
        except Exception as e:  # bildirim hatasi rutini durdurmasin
            print(f"Telegram bildirimi gonderilemedi: {e}")

    # P-09 (2026-09-03): TAMAMLANMA DAMGASI — cmd_daily'nin SON ifadesi olmak
    # zorunda (tests/test_daily_tamam.py AST kilidi): yukaridaki herhangi bir
    # adimda patlayan kosum damgayi ilerletmez, monitor ve Veri Yonetimi
    # bunu gosterir. Oran/tahmin taze kalirken settlement/kupon adimlarinin
    # kosmadigi hali ancak bu damga gorunur kilar.
    monitor.daily_tamamlandi_yaz(conn)


def cmd_backtest_corners(args):
    from . import corners

    conn = db.connect()
    db.init_db(conn)
    for league in args.leagues:
        df = corners.load_corner_data(conn, league)
        if len(df) < corners.MIN_MATCHES:
            print(f"{league}: kornerli mac sayisi yetersiz ({len(df)})")
            continue
        print(f"{league}: {len(df)} kornerli mac uzerinde backtest calisiyor...")
        results = corners.run_backtest(df, retrain_days=args.retrain_days)
        corners.print_report(league, results)


def cmd_backtest_roi(args):
    from . import backtest, roi

    # Y-04 kod kilidi: surec kurali ("kararli anahtar gelmeden yeni ROI
    # kosusu yok") artik insan disiplinine emanet degil
    if not roi.STABLE_KEY_READY and not args.anahtar_kilidini_gec:
        print("KILIT (Y-04): kararli olay anahtari henuz uygulanmadi — yeni "
              "kosu roi_results.csv'yi karisik-run'la sisirebilir "
              "(birlestirme anahtari price/p_est iceriyor). Bu anahtar xG "
              "Model B hazirlik paketinin ilk adimidir. Bilincli kosmak "
              "icin: --anahtar-kilidini-gec")
        return

    conn = db.connect()
    db.init_db(conn)
    import pandas as pd
    all_results = []
    all_calib = []
    for league in args.leagues:
        goals_df = backtest.load_league(conn, league)
        if goals_df.empty:
            print(f"{league}: veri yok")
            continue
        etiket = "" if args.harman is None else f" (harman a={args.harman})"
        print(f"{league}: ROI backtesti calisiyor...{etiket}")
        results, calib = roi.run_roi_backtest(conn, goals_df, league,
                                              retrain_days=args.retrain_days,
                                              blend=args.blend,
                                              blend_alpha=args.harman)
        roi.print_report(league, results)
        if not results.empty:
            all_results.append(results)
        if not calib.empty:
            all_calib.append(calib)
    # varsayilan blend ana kayit dosyasina yazar; farkli blend denemeleri
    # ayri dosyaya gider (roi-analiz --file ile incelenir). Harman kosulari
    # SINAV dosyasina gider — kanonik A defteri (roi_results.csv) degismez,
    # variant kolonu alfalari ayirir (Y-04 kararli anahtar).
    suffix = "" if args.blend == 0.5 else f"_b{int(args.blend * 100):02d}"
    if args.harman is not None:
        suffix = "_harman"
    # Ekleme "oku-birlestir-yaz" + ICERIK tekillestirme ile yapilir: sema
    # genisleyince mode='a' kolon kaydirirdi (v1.6.5); ayni donem yeniden
    # kosulunca da satirlar COGALMAZ (3. dis inceleme P0 — sessiz sisme).
    # run_id kolonu her kosuyu etiketler (tekillestirme anahtarinda degildir).

    run_id = zaman.utc_now_iso()
    if not roi.STABLE_KEY_READY and getattr(args, "anahtar_kilidini_gec", False):
        # asim denetlenebilir olsun (2. tur karsi-degerlendirmesi): kalici
        # append-only kayit, run_id ile kanit dosyasina baglanir
        roi.kilit_asim_kaydi(run_id)
        print("Y-04 asimi kalici kayda yazildi: data/roi_kilit_asim.log "
              f"(run_id={run_id})")
    if all_results:
        combined = pd.concat(all_results, ignore_index=True)
        if len(all_results) > 1:
            roi.print_report("TUM LIGLER", combined)
        combined["run_id"] = run_id
        out = db.DB_PATH.parent / f"roi_results{suffix}.csv"
        old = pd.read_csv(out) if out.exists() else None
        combined = roi.stable_merge(old, combined, roi.STABLE_RESULT_KEYS)
        combined.to_csv(out, index=False)
        print(f"Sonuc kayitlari yazildi ({len(combined)} satir): {out}")
    # kalibrasyon market-blend'den bagimsizdir ama MODEL varyantina baglidir:
    # A kosulari kanonik dosyaya, harman kosulari sinav dosyasina yazar
    if all_calib and args.blend == 0.5:
        calib_ad = "roi_calib_harman.csv" if args.harman is not None else "roi_calib.csv"
        out = db.DB_PATH.parent / calib_ad
        combined = pd.concat(all_calib, ignore_index=True)
        combined["run_id"] = run_id
        old = pd.read_csv(out) if out.exists() else None
        combined = roi.stable_merge(old, combined, roi.STABLE_CALIB_KEYS)
        combined.to_csv(out, index=False)
        print(f"Kalibrasyon kayitlari yazildi ({len(combined)} satir): {out}")


def cmd_roi_analiz(args):
    from pathlib import Path

    import pandas as pd

    from . import roi

    path = Path(args.file)
    if not path.exists():
        print(f"Kayit dosyasi yok: {path} — once backtest-roi kosun.")
        return
    calib_path = path.parent / "roi_calib.csv"
    calib = pd.read_csv(calib_path) if calib_path.exists() else None
    if calib is None:
        print("(roi_calib.csv yok — lig kapisi kalibrasyon tablosu icin "
              "backtest-roi'yi bu surumle yeniden kosun)")
    roi.print_analysis(pd.read_csv(path), calib)


def cmd_backtest_ht(args):
    from . import backtest, halves

    conn = db.connect()
    db.init_db(conn)
    for league in args.leagues:
        ht_df = halves.load_ht_data(conn, league)
        if len(ht_df) < halves.MIN_HT_MATCHES:
            print(f"{league}: ilk yari verili mac sayisi yetersiz ({len(ht_df)})")
            continue
        goals_df = backtest.load_league(conn, league)
        print(f"{league}: {len(ht_df)} ilk yarili mac uzerinde backtest calisiyor...")
        results = halves.run_backtest(goals_df, ht_df, league,
                                      retrain_days=args.retrain_days)
        halves.print_report(league, results)


def cmd_tune_xi(args):
    """xi izgarasini backtest ile tarar; aday, YERLESIK ξ'ye karsi O-05
    kalite kapisindan (secim/dogrulama dilimi + δ + gun-kumeli bootstrap)
    gecmeden onerilmez — kapisiz `min()` gurultuye uyum secebiliyordu."""
    from . import backtest
    from .model import get_xi

    conn = db.connect()
    db.init_db(conn)
    best = {}
    for league in args.leagues:
        df = backtest.load_league(conn, league)
        if df.empty:
            print(f"{league}: veri yok, atlaniyor")
            continue
        yerlesik = get_xi(league)
        grid = sorted(set(args.grid) | {yerlesik})  # kapi yerlesikle kiyas ister
        results_by_xi = {}
        for xi in grid:
            results = backtest.run_backtest(df, retrain_days=args.retrain_days,
                                            xi=xi, test_league=league)
            results_by_xi[xi] = results
            print(f"  {league} xi={xi:g}: log-loss "
                  f"{backtest.evaluate(results)['log_loss']:.4f}"
                  + (" (yerlesik)" if xi == yerlesik else ""))
        karar = backtest.xi_gate(results_by_xi, yerlesik)
        best[league] = karar["secilen"]
        if karar.get("dogrulama"):
            d = karar["dogrulama"]
            print(f"{league}: aday xi={karar['aday']:g} vs yerlesik "
                  f"{yerlesik:g} — dogrulama diliminde iyilesme "
                  f"{d['iyilesme']:+.4f} (alt sinir {d['alt']:+.4f}, "
                  f"p={d['p']:.3f}, n={d['n']}) -> {karar['karar']}")
        else:
            print(f"{league}: {karar['karar']} (xi={karar['secilen']:g})")
    if best:
        print("\nmodel.py icine islenecek sozluk (yalniz KAPIDAN GECEN "
              "degisiklikler yerlesikten farklidir):")
        print("LEAGUE_XI = {" + ", ".join(f'"{lg}": {xi:g}' for lg, xi in best.items()) + "}")


def cmd_monitor(_args):
    from . import monitor

    conn = db.connect()
    db.init_db(conn)
    monitor.print_monitor(conn)


@joblock.guard("fetch-btts", mutex="mutation")
def cmd_fetch_btts(args):
    conn = db.connect()
    db.init_db(conn)
    odds_api.fetch_btts(conn, _sport_keys_for(args.leagues), max_events=args.max_events)


@joblock.guard("fetch-corners", mutex="mutation")
def cmd_fetch_corners(args):
    conn = db.connect()
    db.init_db(conn)
    odds_api.fetch_corners(conn, _sport_keys_for(args.leagues), max_events=args.max_events)


@joblock.guard("fetch-ht", mutex="mutation")
def cmd_fetch_ht(args):
    conn = db.connect()
    db.init_db(conn)
    odds_api.fetch_ht(conn, _sport_keys_for(args.leagues), max_events=args.max_events)


def cmd_list_sports(_args):
    for sport in odds_api.list_soccer_sports():
        active = "aktif" if sport["active"] else "pasif"
        print(f"{sport['key']:45s} {sport['title']:35s} {active}")


def cmd_status(_args):
    conn = db.connect()
    db.init_db(conn)
    print("Veritabani ozeti:\n")
    rows = conn.execute(
        """SELECT league, status, COUNT(*), MIN(match_date), MAX(match_date)
           FROM matches GROUP BY league, status ORDER BY league, status"""
    ).fetchall()
    if not rows:
        print("  (henuz veri yok — once fetch-history calistirin)")
        return
    print(f"  {'Lig':6s} {'Durum':10s} {'Mac':>6s}  Tarih araligi")
    for league, status, count, dmin, dmax in rows:
        print(f"  {league:6s} {status:10s} {count:>6d}  {dmin[:10]} .. {dmax[:10]}")
    n_odds = conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0]
    print(f"\n  Toplam oran kaydi: {n_odds}")


def cmd_ad_denetimi(args):
    from . import predict

    conn = db.connect()
    db.init_db(conn)
    bulgular = predict.audit_names(conn, args.leagues)
    predict.print_name_audit(bulgular)
    if bulgular:
        print("\n  Not: ad GERCEKTEN yeni bir takimsa (terfi, ilk kez ligde) "
              "alias EKLENMEZ —\n  model birkac mac sonra kendi verisiyle "
              "derecelendirir. Alias yalnizca AYNI\n  takimin farkli yazimi "
              "icin dogru cozumdur.")


@joblock.guard("takim-birlestir", mutex="mutation")
def cmd_takim_birlestir(args):
    from . import team_merge

    conn = db.connect()
    db.init_db(conn)

    if args.tara:
        bulgular = team_merge.scan_split_candidates(conn)
        yeni = [b for b in bulgular if not b["bilinen"]]
        print(f"Lig ICI tarama: {len(bulgular)} cift "
              f"({len(yeni)} tanesi karara baglanmamis)\n")
        for b in bulgular:
            a1, a2 = b["adlar"]
            isaret = "" if b["bilinen"] else "  <-- YENI"
            print(f"  [{b['lig']}] {b['tur']:5s} r={b['oran']:.2f} "
                  f"{a1!r} + {a2!r}{isaret}")
            for ad, sz in zip(b["adlar"], b["sezonlar"]):
                print(f"        {ad!r:28} " +
                      " ".join(f"{s}:{n}" for s, n in sorted(sz.items())))
        capraz = team_merge.scan_cross_league_candidates(conn)
        print(f"\nUst lig / feeder ARASI tarama: {len(capraz)} aday "
              "(HENUZ birlestirilmedi — ayri karar)\n")
        for b in capraz:
            a1, a2 = b["adlar"]
            print(f"  [{b['ust']}/{b['alt']}] cipa={b['cipa']:2d} "
                  f"{b['tur']:5s} r={b['oran']:.2f}  "
                  f"{b['ust']}:{a1!r} + {b['alt']}:{a2!r}")
        return

    eslesmeler = (team_merge.SPLIT_IDENTITIES
                  + (team_merge.CROSS_LEAGUE_IDENTITIES if args.capraz else []))
    sonuc = team_merge.merge_team_names(conn, eslesmeler, uygula=args.uygula)
    baslik = "UYGULANDI" if args.uygula else "KURU KOSUM (yazilmadi)"
    if args.capraz:
        baslik += " — lig ici + CAPRAZ (ust lig/feeder)"
    print(f"Takim kimligi birlestirme — {baslik}\n")
    toplam = 0
    for r in sonuc:
        toplam += r["tasinan"] + r["cakisan"]
        durum = "-" if not (r["tasinan"] or r["cakisan"]) else ""
        ek = f" (+{r['cakisan']} cakisan kayit katlandi)" if r["cakisan"] else ""
        print(f"  [{r['lig']}] {r['eski']!r} -> {r['yeni']!r}: "
              f"{r['tasinan']} mac{ek} {durum}")
        # Katlama, silinen satirin olcumlerini hedefteki BOSLUKLARA tasir;
        # bunu yazmak "cakisan=1" satirinin NE kazandirdigini gorunur kilar
        # (capraz-kaynak ikizinde korner bir satirda, xG otekindedir).
        if r.get("dolan_kolon"):
            print(f"      katlamada hedefe tasinan olcum: "
                  f"{', '.join(r['dolan_kolon'])}")
    print(f"\n  Toplam {toplam} mac satiri kanonik ada tasindi.")
    if toplam == 0:
        print("  (veritabani zaten birlesmis — komut idempotenttir)")
    elif not args.uygula:
        print("\n  Yazmak icin: python -m odds_sim.cli takim-birlestir --uygula")
        print("  NOT: canli veritabani SUNUCUDADIR; komut orada da kosulmali.")


def _pos_int(s: str) -> int:
    """Argparse tipi: pozitif tamsayi (O-04 — retrain-days=0 sonsuz dongu,
    legs=0 bos kombinasyon, max-events=0 falsy oldugundan SINIRSIZ davranirdi)."""
    v = int(s)
    if v <= 0:
        raise argparse.ArgumentTypeError(f"pozitif tamsayi gerekli: {s!r}")
    return v


def _nonneg_int(s: str) -> int:
    v = int(s)
    if v < 0:
        raise argparse.ArgumentTypeError(f"negatif olamaz: {s!r}")
    return v


def _unit_float(s: str) -> float:
    v = float(s)
    if not 0.0 <= v <= 1.0:
        raise argparse.ArgumentTypeError(f"0-1 araliginda deger gerekli: {s!r}")
    return v


def _pos_float(s: str) -> float:
    v = float(s)
    if v <= 0:
        raise argparse.ArgumentTypeError(f"pozitif deger gerekli: {s!r}")
    return v


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(prog="odds_sim", description="Oran bazli tahmin sistemi - veri katmani")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Veritabanini olusturur").set_defaults(func=cmd_init_db)

    p = sub.add_parser("fetch-history", help="football-data.co.uk'dan gecmis sezonlari indirir")
    p.add_argument("--leagues", nargs="+", default=["T1", "E0"],
                   help=f"Lig kodlari (varsayilan: T1 E0). Secenekler: {', '.join(football_data_uk.LEAGUES)}")
    p.add_argument("--seasons", type=_pos_int, default=5, help="Kac sezon geriye gidilecek (varsayilan: 5)")
    p.set_defaults(func=cmd_fetch_history)

    p = sub.add_parser("fetch-closing", help="Acik kuponlu, yakinda baslayacak "
                       "maclarin liglerini ceker (CLV kapanis referansi)")
    p.add_argument("--window-hours", type=_pos_float, default=3.0,
                   help="baslangica en fazla bu kadar saat kalan maclar")
    p.add_argument("--min-gap", type=_pos_float, default=90.0,
                   help="son cekim bu dakikadan tazeyse istek harcanmaz")
    p.set_defaults(func=cmd_fetch_closing)

    p = sub.add_parser("fetch-odds", help="The Odds API'den yaklasan maclarin guncel oranlarini ceker")
    p.add_argument("--leagues", nargs="+", default=["T1", "E0"], help="Lig kodlari (varsayilan: T1 E0)")
    p.set_defaults(func=cmd_fetch_odds)

    p = sub.add_parser("backtest", help="Modeli gecmis maclarda test eder (log-loss, kalibrasyon)")
    p.add_argument("--leagues", nargs="+", default=["E0"], help="Lig kodlari (varsayilan: E0)")
    p.add_argument("--retrain-days", type=_pos_int, default=28,
                   help="Kac gunde bir yeniden egitilsin (varsayilan: 28)")
    p.add_argument("--xi", type=float, default=0.001,
                   help="Zaman agirligi, gun basina (varsayilan: 0.001)")
    p.add_argument("--harman", type=_unit_float, default=None, metavar="ALFA",
                   help="Model B (xG) harman agirligi 0-1; verilmezse yalniz "
                        "Model A. SINAV bayragi — canli akisi degistirmez")
    p.set_defaults(func=cmd_backtest)

    p = sub.add_parser("predict", help="Yaklasan maclar icin model tahmini uretir")
    p.add_argument("--leagues", nargs="+", default=["E0"], help="Lig kodlari (varsayilan: E0)")
    p.add_argument("--xi", type=float, default=None,
                   help="Zaman agirligi (varsayilan: lig icin ayarlanmis deger)")
    p.set_defaults(func=cmd_predict)

    p = sub.add_parser("value", help="Model + piyasa karsilastirmasiyla degerli bahisleri listeler")
    p.add_argument("--leagues", nargs="+", default=["E0"], help="Lig kodlari (varsayilan: E0)")
    p.add_argument("--blend", type=_unit_float, default=0.5,
                   help="Model agirligi 0-1 (varsayilan 0.5; kalani piyasa konsensusu)")
    p.add_argument("--min-ev", type=float, default=0.0,
                   help="Asgari beklenen deger (varsayilan 0.0 = sadece pozitifler)")
    p.set_defaults(func=cmd_value)

    p = sub.add_parser("coupon", help="Tek mac ve kombine kupon onerileri uretir")
    p.add_argument("--leagues", nargs="+", default=["E0"], help="Lig kodlari (varsayilan: E0)")
    p.add_argument("--blend", type=_unit_float, default=0.5, help="Model agirligi (varsayilan 0.5)")
    p.add_argument("--min-ev", type=float, default=0.02,
                   help="Kupona girecek secim icin asgari EV (varsayilan 0.02)")
    p.add_argument("--legs", type=_pos_int, default=3, help="Kombine mac sayisi (varsayilan 3)")
    p.add_argument("--target-odds", type=float, default=None,
                   help="Kombine icin asgari toplam oran (istege bagli)")
    p.add_argument("--min-prob", type=_unit_float, default=0.10,
                   help="Kupon ayagi icin asgari olasilik (varsayilan 0.10; "
                        "uzun oran tuzaklarini eler)")
    p.add_argument("--top", type=_pos_int, default=5, help="Gosterilecek oneri sayisi (varsayilan 5)")
    p.add_argument("--save", action="store_true", help="Onerileri kupon olarak veritabanina kaydet")
    p.set_defaults(func=cmd_coupon)

    p = sub.add_parser("settle", help="Biten maclarin skorlarini ceker, kuponlari sonuclandirir")
    p.add_argument("--leagues", nargs="+",
                   default=list(value.PANEL_LEAGUES),
                   help="Lig kodlari (akis + izleme ligleri)")
    p.add_argument("--days", type=_pos_int, default=3, help="Kac gun geriye bakilsin (varsayilan 3)")
    p.set_defaults(func=cmd_settle)

    sub.add_parser("report", help="Kupon performans raporu (ROI)").set_defaults(func=cmd_report)

    p = sub.add_parser("kasa", help="TL kasa katmani: goster/ayarla "
                       "(platform minimumu 50 TL, ilk bahis esigi 4.000 TL)")
    p.add_argument("--set", type=float, default=None, metavar="TL",
                   help="Kasayi TL olarak ayarla (0 = TL katmanini kapat)")
    p.add_argument("--min", type=float, default=None, metavar="TL",
                   help="Platform bahis minimumunu guncelle (varsayilan 50)")
    p.add_argument("--max", type=float, default=None, metavar="TL",
                   help="Platform bahis maksimumunu guncelle (0 = limitsiz; "
                        "gubbing durumunda kullan)")
    p.set_defaults(func=cmd_kasa)

    sub.add_parser("fetch-nesine", help="Acik kupon ayaklarinin Nesine "
                   "oranlarini ceker ve makas defterine yazar (1 istek)"
                   ).set_defaults(func=cmd_fetch_nesine)

    p = sub.add_parser("fetch-xg", help="Tarihsel xG toplama: Understat "
                       "(E0/SP1/I1/F1, bedava) + API-Football (T1/B1, "
                       "damlatmali — kaldigi yerden devam eder)")
    p.add_argument("--api-limit", type=_nonneg_int, default=90,
                   help="API-Football istek tavani (vars. 90; ucretsiz kota "
                        "gunde 100, Pro 7500)")
    p.add_argument("--bekleme", type=float, default=6.5, metavar="SN",
                   help="API-Football istekleri arasi bekleme saniyesi "
                        "(vars. 6.5 = ucretsiz 10/dk siniri; Pro'da 0.3 yeter)")
    p.add_argument("--durum", action="store_true",
                   help="Yalnizca kapsam + prob defteri tablosunu goster, "
                        "istek atma")
    p.add_argument("--bayragi-sil", nargs=2, metavar=("LIG", "SEZON"),
                   dest="bayragi_sil",
                   help="xg_af_yok_<LIG>_<SEZON> kalici bayragini sil "
                        "(saglayici sezonu sonradan yayinladiysa)")
    p.set_defaults(func=cmd_fetch_xg)

    p = sub.add_parser("fetch-donem", help="Yari bazli mac istatistigi "
                       "(api-football half=true; Sonuclar detayi icin, salt "
                       "gosterim) — kaldigi yerden devam eder")
    p.add_argument("--api-limit", type=_nonneg_int, default=85,
                   help="API-Football istek tavani (vars. 85; fikstur "
                        "listesi dahil)")
    p.add_argument("--bekleme", type=float, default=1.0, metavar="SN",
                   help="istekler arasi bekleme saniyesi (vars. 1.0; "
                        "ucretsiz planda 6.5)")
    p.add_argument("--lig", dest="ligler", nargs="+", metavar="LIG",
                   help="yalniz bu ligler (vars. panel ligleri)")
    p.add_argument("--sezon", dest="sezonlar", nargs="+", metavar="YIL",
                   help="yalniz bu AF sezonlari, or. 2026 (vars. 2024'ten bugune)")
    p.add_argument("--kuru", action="store_true",
                   help="yalniz fikstur listesi + ad koprusu olcumu, "
                        "istatistik istegi atma")
    p.add_argument("--durum", action="store_true",
                   help="yalnizca kapsam tablosunu goster, istek atma")
    p.set_defaults(func=cmd_fetch_donem)

    p = sub.add_parser("fetch-bet365", help="Bet365 oran yorungesi "
                       "(api-football /odds, bookmaker 8): gunluk listeleme "
                       "fotografi — ilk fotograf = acilis; --kapanis ile "
                       "kickoff'a <=3 sa kalanlarin kapanisi (salt gosterim)")
    p.add_argument("--api-limit", type=_nonneg_int, default=80,
                   help="API-Football istek tavani (vars. 80; fikstur "
                        "listesi dahil)")
    p.add_argument("--bekleme", type=float, default=0.5, metavar="SN",
                   help="istekler arasi bekleme saniyesi (vars. 0.5)")
    p.add_argument("--lig", dest="ligler", nargs="+", metavar="LIG",
                   help="yalniz bu ligler (vars. panel ligleri)")
    p.add_argument("--kapanis", action="store_true",
                   help="listeleme yerine kapanis turu (pencere icindeki "
                        "fiksturlere mac basina 1 istek)")
    p.add_argument("--durum", action="store_true",
                   help="yalnizca kapsam ozetini goster, istek atma")
    p.set_defaults(func=cmd_fetch_bet365)

    p = sub.add_parser("makas", help="Turkiye makas olcumu: platform orani "
                       "girisi ve fis fiyatina karsi fark raporu")
    p.add_argument("--ekle", nargs=2, metavar=("AYAK_ID", "ORAN"),
                   help="Kupon ayagi icin platform oranini kaydet")
    p.set_defaults(func=cmd_makas)

    p = sub.add_parser("butce-sim", help="Kasa senaryolari Monte Carlo'su: "
                       "kapsam, P(ay zarar), K/Z banti (kapili backtest "
                       "akisi, gerceklesen sonuclar)")
    p.add_argument("--kasa", type=float, default=None,
                   help="Tek kasa senaryosu; verilmezse merdiven + mevcut kasa")
    p.add_argument("--yenile", metavar="ROI_CSV", nargs="?",
                   const=str(db.DB_PATH.parent / "roi_results.csv"),
                   help="Paket akisini roi_results.csv'den yeniden damit "
                        "(backtest-roi sonrasi)")
    p.set_defaults(func=cmd_butce_sim)

    sub.add_parser("monitor", help="Canli model izleme: sonuclanmis tahminlerin "
                   "kalitesi + CLV").set_defaults(func=cmd_monitor)

    p = sub.add_parser("backtest-corners", help="Korner modelini gecmiste test eder")
    p.add_argument("--leagues", nargs="+", default=["E0", "D1", "SP1", "I1", "F1"])
    p.add_argument("--retrain-days", type=_pos_int, default=28)
    p.set_defaults(func=cmd_backtest_corners)

    p = sub.add_parser("backtest-roi", help="Kapanis oranlariyla deger stratejisinin "
                       "ROI simulasyonu (Shin vs orantisal)")
    p.add_argument("--leagues", nargs="+",
                   default=["E0", "D1", "SP1", "I1", "F1", "T1", "N1", "P1", "B1", "G1"])
    p.add_argument("--retrain-days", type=_pos_int, default=28)
    p.add_argument("--blend", type=_unit_float, default=0.5,
                   help="model agirligi (0 = salt piyasa); 0.5 disi degerler "
                        "ayri kayit dosyasina yazar")
    p.add_argument("--harman", type=_unit_float, default=None, metavar="ALFA",
                   help="Model B (xG) harman agirligi 0-1: CIFT SINAV yolu. "
                        "Kayitlar roi_results_harman.csv'ye gider (variant "
                        "kolonu alfalari ayirir); kanonik A defteri degismez")
    p.add_argument("--anahtar-kilidini-gec", action="store_true",
                   help="Y-04 kilidini bilincli asar (kilit 2026-07-25'te "
                        "kararli anahtarla kapandi; bayrak denetim izi "
                        "olarak duruyor)")
    p.set_defaults(func=cmd_backtest_roi)

    p = sub.add_parser("roi-analiz", help="ROI kayitlarinin gerceklik testleri: "
                       "slippage/Bet365 senaryolari, EV dilimleri, MDD+Sharpe")
    p.add_argument("--file", default=str(db.DB_PATH.parent / "roi_results.csv"),
                   help="backtest-roi kayit dosyasi")
    p.set_defaults(func=cmd_roi_analiz)

    p = sub.add_parser("backtest-ht", help="Ilk yari 1X2 modelini gecmiste test eder")
    p.add_argument("--leagues", nargs="+",
                   default=["E0", "D1", "SP1", "I1", "F1", "T1", "N1", "P1", "B1", "G1"])
    p.add_argument("--retrain-days", type=_pos_int, default=28)
    p.set_defaults(func=cmd_backtest_ht)

    p = sub.add_parser("tune-xi", help="Zaman agirligi (xi) izgara taramasi")
    p.add_argument("--leagues", nargs="+", default=["E0", "D1", "SP1", "I1", "F1", "T1"])
    p.add_argument("--grid", nargs="+", type=float,
                   default=[0.0005, 0.001, 0.002, 0.003])
    p.add_argument("--retrain-days", type=_pos_int, default=28)
    p.set_defaults(func=cmd_tune_xi)

    # Help metnine SAYI yazilmaz: coupon modulu burada import edilmiyor
    # (lazy import — cli acilisini pandas ile yavaslatmamak icin) ve sabiti
    # ikinci kez elle yazmak bayatlar. Gercek sayiyi kosum ciktisi verir
    # ("N aday rutin ufkunun disinda — yalniz K gun icindeki maclar...").
    p = sub.add_parser("daily",
                       help="Gunluk rutin: oran cek + sonuc isle + tahmin "
                            "guncelle + kagit kupon (rutin ufku icindeki "
                            "maclardan)")
    # Takip edilen ligler (Hakan'in tercihi, 2026-07): Super Lig, Premier Lig,
    # La Liga, Serie A, Ligue 1 + Belcika (alt/ust kapi ligi). Butce: oran
    # 6/gun + skor yalnizca sonucu bekleyen liglere (2/lig) + kapanis
    # cekimleri. OLCULEN (22-23 Agustos 2026, sezon acikken): 42-44
    # kredi/gun -> ayda ~1.290. Tavan panel.ODDS_API_TAVAN'dadir (20.000).
    # 2026-09-05: izleme ligleri (value.IZLEME_LEAGUES, bugun D1) de rutine
    # girer — oran/tahmin/golge defter, KUPON DEGIL (_tradeable lig kapisi).
    p.add_argument("--leagues", nargs="+",
                   default=list(value.PANEL_LEAGUES),
                   help="Lig kodlari (akis + izleme ligleri)")
    p.set_defaults(func=cmd_daily)

    p = sub.add_parser("fetch-btts", help="KG (karsilikli gol) oranlarini ceker "
                       "(DIKKAT: mac basina 1 istek harcar)")
    p.add_argument("--leagues", nargs="+", default=["E0"], help="Lig kodlari")
    p.add_argument("--max-events", type=_pos_int, default=None,
                   help="Lig basina en fazla kac mac (istek butcesi icin)")
    p.set_defaults(func=cmd_fetch_btts)

    p = sub.add_parser("fetch-corners", help="Toplam korner alt/ust oranlarini ceker "
                       "(DIKKAT: mac basina 1 istek harcar)")
    p.add_argument("--leagues", nargs="+", default=["E0"], help="Lig kodlari")
    p.add_argument("--max-events", type=_pos_int, default=None,
                   help="Lig basina en fazla kac mac (istek butcesi icin)")
    p.set_defaults(func=cmd_fetch_corners)

    p = sub.add_parser("fetch-ht", help="Ilk yari 1X2 oranlarini ceker "
                       "(DIKKAT: mac basina 1 istek harcar)")
    p.add_argument("--leagues", nargs="+", default=["E0"], help="Lig kodlari")
    p.add_argument("--max-events", type=_pos_int, default=None,
                   help="Lig basina en fazla kac mac (istek butcesi icin)")
    p.set_defaults(func=cmd_fetch_ht)

    p = sub.add_parser("ad-denetimi",
                       help="Yaklasan fiksturde tarihsel evrene eslesmeyen "
                            "takim adlarini listeler (ag istegi yok)")
    p.add_argument("--leagues", nargs="+", default=list(value.PANEL_LEAGUES),
                   help="Lig kodlari (akis + izleme ligleri)")
    p.set_defaults(func=cmd_ad_denetimi)

    p = sub.add_parser("takim-birlestir",
                       help="Bolunmus takim kimliklerini tek kanonik ada indirger "
                            "(idempotent; varsayilan KURU KOSUM)")
    p.add_argument("--uygula", action="store_true",
                   help="Degisikligi gercekten yazar (varsayilan: yalniz rapor)")
    p.add_argument("--tara", action="store_true",
                   help="Birlestirme yapmaz; yeni bolunme adaylarini listeler")
    p.add_argument("--capraz", action="store_true",
                   help="Ust lig/feeder ARASI bolunmeleri de birlestirir "
                        "(feeder satirlari ust ligin yazimina cevrilir)")
    p.set_defaults(func=cmd_takim_birlestir)

    sub.add_parser("list-sports", help="The Odds API'deki futbol liglerini listeler").set_defaults(func=cmd_list_sports)
    sub.add_parser("status", help="Veritabanindaki veriyi ozetler").set_defaults(func=cmd_status)

    args = parser.parse_args()
    try:
        args.func(args)
    except odds_api.OddsApiError as e:
        print(f"HATA: {e}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
