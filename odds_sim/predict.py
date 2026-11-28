"""Yaklasan maclar icin model tahmini uretir ve veritabanina yazar."""

import json

import pandas as pd

from . import (backtest, cards, corners, db, halves, htft_state, kart_model,
               oran_egri, teams, xg_model, zaman)
from .model import LIVE_XG_ALPHA, DixonColes, get_xi, label_for


def build_live_model(hist, xi: float):
    """CANLI akisin modeli TEK yerden kurulur: A + B(varsa) + a=LIVE_XG_ALPHA.

    predict_league VE panel detayi (app.get_model) bunu kullanir — ayni mac
    icin iki farkli olasilik gosterilemez (bagimsiz teknik inceleme P1,
    2026-07-25: panel saf A'yi yeniden hesapliyordu)."""
    model_a = DixonColes(xi=xi).fit(hist)
    model_b = xg_model.fit_model_b(hist, xi=xi)
    return xg_model.Ensemble(model_a, model_b, LIVE_XG_ALPHA)


def audit_names(conn, leagues: list[str]) -> list[dict]:
    """Yaklasan fiksturde TARIHSEL evrene eslesmeyen takim adlarini bulur.

    Neden: eslesmeyen ad sessizce LIG SONU VARSAYILAN gucune duser
    (predict_league icinde map_name None donunce). Olculen bedeli buyuktur —
    2026-07-27'de T1 fiksturu ilk kez dustugunde sapma P1 %63,9 -> %42,2.
    Kapi bozuk tahmini kupondan uzak tutar ama panelde gorunmeye devam eder,
    yani sorun KENDILIGINDEN gorunur olmaz. Bu denetim onu gorunur kilar.

    predict_league ile AYNI evreni ve AYNI map_name cagrisini kullanir —
    yoksa denetim "temiz" derken uretim fallback'e duserdi. Ag istegi YOK,
    veritabanindaki 'scheduled' satirlardan calisir (fetch-odds sonrasi
    guncel); dolayisiyla daily icinde bedavaya kosulabilir.

    Donen her kayit: {league, team, n, ornekler}.
    """
    bulgular: list[dict] = []
    for league in leagues:
        hist = backtest.load_league(conn, league)
        if hist.empty:
            continue
        known = sorted(set(hist["home_team"]) | set(hist["away_team"]))
        eslesmeyen: dict[str, list[str]] = {}
        nedenler: dict[str, str] = {}
        rows = conn.execute(
            """SELECT date(match_date), home_team, away_team FROM matches
               WHERE league=? AND status='scheduled'
                     AND datetime(match_date) > datetime('now')
               ORDER BY match_date""", (league,)).fetchall()
        for gun, ev, dep in rows:
            for ad in (ev, dep):
                sonuc, neden = teams.map_name_explain(ad, known)
                if sonuc is None:
                    eslesmeyen.setdefault(ad, []).append(f"{gun} {ev} - {dep}")
                    nedenler[ad] = neden  # O-11: 'belirsiz' ile 'yok' ayri
        for ad, ornekler in sorted(eslesmeyen.items()):
            bulgular.append({"league": league, "team": ad,
                             "n": len(ornekler), "ornekler": ornekler[:3],
                             "neden": nedenler[ad]})
    return bulgular


def print_name_audit(bulgular: list[dict]) -> None:
    """audit_names ciktisini gunluge/ekrana basar."""
    if not bulgular:
        print("  Ad denetimi: yaklasan fiksturde eslesmeyen takim adi yok.")
        return
    n = sum(b["n"] for b in bulgular)
    print(f"  ! AD DENETIMI: {len(bulgular)} takim adi tarihsel evrene "
          f"eslesmiyor ({n} mac etkileniyor)")
    print("    Bu takimlar LIG SONU VARSAYILAN gucuyle derecelenir; kapi "
          "kupondan uzak tutar ama panelde gorunur.")
    print("    Cozum: teams.ALIASES'a dogru eslemeyi ekleyin "
          "(ad gercekten yeni bir takimsa dokunmayin).")
    for b in bulgular:
        # O-11 karantina gorunurlugu: skor-marj belirsizligi duz
        # 'eslesme yok'tan ayri basilir — alias is akisini o tetikler
        ek = ""
        if b.get("neden", "").startswith(teams.BELIRSIZ_ONEKI):
            ek = f"  [{b['neden']}]"
        print(f"    [{b['league']}] {b['team']!r} — {b['n']} mac{ek}")
        for o in b["ornekler"]:
            print(f"        {o}")


ALT_TOTALS_MODEL_TAVAN = 10  # p_total_0..9 ayri, >=10 tek kovada (p_total_10p)


def _alt_totals_model_satiri(model, mapped, row, league, model_name, p,
                             merdiven_damgasi) -> dict:
    """Canli (harman) skor matrisinden toplam-gol marjinali — alt-totals
    model defterinin satiri. Matris Ensemble.score_matrix'tir: A ve B'nin
    w ile karisimi; toplam-gol dagilimi da ayni karisimdir (dogrusal).
    Kontrol kolonu p_over25 model.predict'ten gelir — analiz, marjinalden
    turettigi P(toplam>2.5) ile eslesmesini dogrular (yeniden kurulum)."""
    import numpy as np

    from .model import MAX_GOALS

    grid = model.score_matrix(mapped[row.home_team], mapped[row.away_team])
    goals = np.arange(MAX_GOALS + 1)
    gh, ga = np.meshgrid(goals, goals, indexing="ij")
    total = gh + ga
    satir = {
        "match_id": int(row.id), "league": league,
        "kickoff": str(row.match_date), "home": str(row.home_team),
        "away": str(row.away_team), "model": model_name,
        "merdiven_fetched_at": merdiven_damgasi,
        "w": float(p["w"]),
        "lambda_home": float(p["lambda_home"]),
        "lambda_away": float(p["lambda_away"]),
        "p_over25": float(p["over25"]),
    }
    for k in range(ALT_TOTALS_MODEL_TAVAN):
        satir[f"p_total_{k}"] = float(grid[total == k].sum())
    satir[f"p_total_{ALT_TOTALS_MODEL_TAVAN}p"] = float(
        grid[total >= ALT_TOTALS_MODEL_TAVAN].sum())
    return satir


def predict_league(conn, league: str, xi: float | None = None,
                   alt_totals_topla: list | None = None) -> list[dict]:
    """Ligdeki 'scheduled' maclari tahmin eder; predictions tablosuna yazar.

    xi verilmezse lig icin ayarlanmis deger (model.LEAGUE_XI) kullanilir.

    alt_totals_topla verilirse (value_picks'in loo_topla/pin_topla kalibi):
    alternate totals merdiveni CEKILMIS her yaklasan mac icin canli modelin
    toplam-gol marjinali listeye eklenir (value.ALT_TOTALS_MODEL_DOSYA'ya
    daily yazar). Karar akisina SIFIR etki: predictions yazimi, etiketler
    ve donus degeri parametre verilse de verilmese de AYNIDIR (testli).
    """
    xi = xi if xi is not None else get_xi(league)
    hist = backtest.load_league(conn, league)
    if len(hist) < 200:
        print(f"{league}: gecmis veri yok/yetersiz ({len(hist)} mac) — once fetch-history calistirin.")
        return []

    # kickoff'u gecmis mac aday DEGILDIR (O-03): gun ici baslamis ama durumu
    # henuz guncellenmemis mac bayat oranla deger listesine sizmasin —
    # value.value_picks ile ayni datetime() kosulu
    upcoming = pd.read_sql_query(
        """SELECT id, match_date, home_team, away_team FROM matches
           WHERE league = ? AND status = 'scheduled'
                 AND datetime(match_date) > datetime('now')
           ORDER BY match_date""",
        conn, params=(league,),
    )
    if upcoming.empty:
        print(f"{league}: tahmin edilecek yaklasan mac yok — once fetch-odds calistirin.")
        return []

    # xG harmani CANLIDA (cift sinav + onay 2026-07-25, a=0.5): B egitilemezse
    # (xG'li mac < xg_model.MIN_XG_MATCHES) veya taraflardan biri B evreninde
    # yoksa Ensemble o macta kendiliginden salt A'ya duser (w=0) — akis hicbir
    # kosulda kirilmaz (graceful degradation).
    model = build_live_model(hist, xi)
    model_a = model.a
    model_name = label_for(xi)
    created_at = zaman.utc_now_iso()
    known = list(model_a.teams)
    # veri soyu 2. dalga (karsi-degerlendirme, 2026-07-25): egitim kesimi
    # created_at DEGIL egitim verisindeki son mac tarihidir; B'nin kaynak
    # olcek carpanlari da satira gomulur — gecmis tahmin yalniz kayittan
    # yeniden kurulabilir
    train_until = str(hist["match_date"].max())[:10]
    b_scales = json.dumps(model.b.scales) if model.b is not None else None

    # korner modeli: korner gecmisi MIN_MATCHES esigini asan her ligde.
    # ('5 buyuk lig' nitelemesi 2026-08-25'te bayat cikti — olculdu: 14 lig
    # esigi asiyor, T1 620 / B1 640 kornerli mac dahil.)
    corner_model = None
    cdf = corners.load_corner_data(conn, league)
    if len(cdf) >= corners.MIN_MATCHES:
        corner_model = corners.CornerModel(xi=xi).fit(cdf)

    # kart modeli (2026-08-28): korner emsali, kart gecmisi esigi asan her
    # ligde. PANEL BILGISIDIR — kart orani cekilmez, _tradeable/_canonical
    # kapali, kupon akisina yapisal olarak giremez (cards.py docstring).
    # >>> 2026-09-06 (Hakan karari): hedef KART PUANI (sari 1 / kirmizi 2 —
    # piyasanin olcusu, Nesine MTID 301) ve KART_M_LEAGUES'te uretici
    # kart_model.KartModelM (on-kayitli sinav cipa cb9a198: SP1/F1/P1 GECER);
    # diger ligler CardModel'de kalir (puan hedefiyle). Etiket DEGISMEZ
    # (korner/kart satirlari zaten ana etiketi tasir; O-14 sema isi sezon
    # arasinda) — uretici kimligi panel detayinda (kart_model.uretici_adi).
    card_model: kart_model.KartModelM | cards.CardModel | None = None
    if league in kart_model.KART_GOSTERIM_DISI:
        # Gosterim disi lig (2026-09-06): satir YAZILMAZ, onceki kosumlarin
        # kart satirlari da yaklasan maclardan silinir — eski model ciktisi
        # "tahmin" diye kalmasin (kart_model.KART_GOSTERIM_DISI gerekcesi).
        conn.execute(
            """DELETE FROM predictions WHERE market = 'cards' AND match_id IN
               (SELECT id FROM matches WHERE league = ? AND status = 'scheduled')""",
            (league,))
    elif league in kart_model.KART_M_LEAGUES:
        kdf = kart_model.load_kart_verisi(conn, league)
        if len(kdf) >= kart_model.MIN_MATCHES:
            card_model = kart_model.KartModelM(
                olcek=kart_model.KALIBRASYON_OLCEK.get(league, 1.0)
            ).fit(kdf, as_of=pd.Timestamp(created_at[:10]))
    else:
        kdf = cards.load_card_data(conn, league, hedef="puan")
        if len(kdf) >= cards.MIN_MATCHES:
            card_model = cards.CardModel(xi=xi).fit(kdf)

    # ilk yari: gol modelinden turetilir, sadece yari bolusum orani gerekir
    ht_df = halves.load_ht_data(conn, league)
    rho = halves.half_share(ht_df) if len(ht_df) >= halves.MIN_HT_MATCHES else None

    # IY/MS: ikinci yari orani devre skoruna kosullanir (HTFT-State C1,
    # F2 sinavi 2026-07-29 + dissal gecerlilik dogrulamasi). beta TUM
    # liglerin HAVUZUNDA fit edilir — lig bazli fit yetersizdi ve sinav da
    # havuzlu yapilandirmayi olctu. Veri yetmezse None doner ve A0'a
    # duseriz (graceful degradation); etiket de o zaman A0 etiketidir.
    htft = htft_state.fit_live_state(conn)
    # IY/MS etiketi: htft aktifken oran-egrisi karisimi da aktiftir ->
    # `+htft-c1e` ('e' = egri; dis dogrulama sinavi 2026-08-30,
    # arastirma/oran_egri_dis_sinav.py — on-kayitli GECER karari). htft
    # None ise A0 davranisi surer ve karisim da uygulanmaz (sinanmamis
    # kombinasyon); etiket o zaman model_name kalir.
    htft_name = (htft_state.label_for_egri(model_name)
                 if htft is not None else model_name)
    # Maclarin 1X2 piyasa profili (pH, pD) TEK toplu sorguyla — ht_ft
    # karisiminin girdisi. Orani olmayan mac sozlukte yoktur ve o macta
    # karisim w=0 ile saf modele duser (xG harmaninin degradation kalibi).
    piyasa_profil = (oran_egri.piyasa_1x2(conn, [int(x) for x in upcoming["id"]])
                     if htft is not None else {})

    # Alt-totals model defteri: merdiveni cekilmis maclarin son merdiven
    # damgasi (analiz merdiven anlik goruntusu <-> model satirini bununla
    # esler). Sorgu TEK ve yalniz parametre verildiginde kosar.
    alt_damga: dict[int, str] = {}
    if alt_totals_topla is not None and len(upcoming):
        from .odds_api import ALT_TOTALS_DB_MARKET
        ids = [int(x) for x in upcoming["id"]]
        alt_damga = {int(mid): str(fa) for mid, fa in conn.execute(
            f"""SELECT match_id, MAX(fetched_at) FROM odds
                WHERE market = ? AND fetched_at != 'closing'
                      AND match_id IN ({','.join('?' * len(ids))})
                GROUP BY match_id""", (ALT_TOTALS_DB_MARKET, *ids)).fetchall()}

    results = []
    for row in upcoming.itertuples():
        mapped = {}
        notes = []
        for name in (row.home_team, row.away_team):
            m = teams.map_name(name, known)
            if m is None:
                notes.append(f"{name}: gecmis veride yok, lig sonu seviyesi varsayildi")
                m = name  # model.predict bilinmeyen ada fallback rating uygular
            elif m != name:
                pass  # sessizce eslesti
            mapped[name] = m

        p = model.predict(mapped[row.home_team], mapped[row.away_team])
        if alt_totals_topla is not None and int(row.id) in alt_damga:
            alt_totals_topla.append(_alt_totals_model_satiri(
                model, mapped, row, league, model_name, p,
                alt_damga[int(row.id)]))
        # veri soyu (inceleme P1): harmanli marketlerde w/p_a/p_b kayda gecer;
        # korner/IY satirlari harman kapsami disi oldugundan NULL kalir
        anahtar = {"H": "home", "D": "draw", "A": "away",
                   "over2.5": "over25", "under2.5": "under25", "yes": "btts"}
        for market, outcome, prob in [
            ("1x2", "H", p["home"]), ("1x2", "D", p["draw"]), ("1x2", "A", p["away"]),
            ("totals", "over2.5", p["over25"]), ("totals", "under2.5", p["under25"]),
            ("btts", "yes", p["btts"]), ("btts", "no", 1 - p["btts"]),
        ]:
            if outcome == "no":
                pa_v = 1 - p["p_a"]["btts"]
                pb_v = 1 - p["p_b"]["btts"] if p["p_b"] else None
            else:
                pa_v = p["p_a"][anahtar[outcome]]
                pb_v = p["p_b"][anahtar[outcome]] if p["p_b"] else None
            db.upsert_prediction(conn, row.id, market, outcome, prob, model_name,
                                 created_at, fallback=bool(p["unknown"]),
                                 w_eff=p["w"], p_a=pa_v, p_b=pb_v,
                                 train_until=train_until, b_scales=b_scales)

        if corner_model is not None:
            cp = corner_model.predict_total(mapped[row.home_team], mapped[row.away_team])
            # korner ureticisi AYRI model (CornerModel) — harman kapsami disi;
            # w_eff/p_a/p_b bilerek NULL kalir (karsi-degerlendirme etiket
            # ayrimi: satir-duzeyi soy kolonlari gercek ureticiyi soyler,
            # tam etiket ayrimi O-14 sema isiyle sezon arasinda)
            for line in corners.LINES:
                for side in ("over", "under"):
                    db.upsert_prediction(conn, row.id, "corners", f"{side}{line}",
                                         cp[f"{side}{line}"], model_name, created_at,
                                         fallback=bool(cp["unknown"] or p["unknown"]),
                                         train_until=train_until)

        if card_model is not None:
            # korner ureticisiyle ayni soy politikasi: AYRI model, harman
            # kapsami disi, w_eff/p_a/p_b NULL kalir (2026-08-28)
            if isinstance(card_model, kart_model.KartModelM):
                # M: denge kovaryati son cekimin 1X2'sinden (yoksa d_bar),
                # sezon fazi kickoff ayindan
                kp = card_model.predict_total(
                    mapped[row.home_team], mapped[row.away_team],
                    d=kart_model.denge_yaklasan(conn, int(row.id)),
                    ay=int(str(row.match_date)[5:7]))
            else:
                kp = card_model.predict_total(mapped[row.home_team],
                                              mapped[row.away_team])
            for line in cards.LINES:
                for side in ("over", "under"):
                    db.upsert_prediction(conn, row.id, "cards", f"{side}{line}",
                                         kp[f"{side}{line}"], model_name, created_at,
                                         fallback=bool(kp["unknown"] or p["unknown"]),
                                         train_until=train_until)

        if rho is not None:
            # IY turetmesi xG HARMANI almaz — cift sinav yalniz 1x2 +
            # totals'i kapsadi, IY salt Model A'dan turetilir (kanitsiz
            # market harmani almaz — kabul kapisi ilkesi). DIKKAT: bu xG
            # eksenidir; ht_ft asagida AYRI ve KENDI SINAVIYLA gecmis bir
            # karisim alir (oran-egrisi, 2026-08-30 — o piyasa 1X2
            # profilidir, xG degil).
            hp = htft_state.predict_htft(model_a, mapped[row.home_team],
                                         mapped[row.away_team], rho, htft)
            fb = bool(hp["unknown"] or p["unknown"])
            # ht_1x2 ve ht_score ureticisi SALT Model A'dir; satir-duzeyi
            # soy bunu acikca soyler: w_eff=0, p_a=prob, p_b yok. (ht_ft'nin
            # soyu farklidir — asagidaki kendi blogunda.)
            for outcome, prob in hp["ht"].items():
                # ht_1x2 DEGISMEDI: predict_htft'in 'ht' sozlugu A0'inkiyle
                # birebir ayni (test_a0_esdegerligi) — etiket de ayni kalir
                db.upsert_prediction(conn, row.id, "ht_1x2", outcome, prob,
                                     model_name, created_at, fallback=fb,
                                     w_eff=0.0, p_a=prob,
                                     train_until=train_until)
            # ht_ft: C1'e oran-egrisi karisimi (2026-08-30, +htft-c1e).
            # Veri soyu xG kalibinin birebir aynisi: p_a = saf model,
            # p_b = egri frekansi, w_eff = uygulanan karisim agirligi
            # (orani olmayan macta 0 -> prob = p_a, satir bunu soyler).
            if htft is not None:
                karisik, w_egri, egri = oran_egri.karistir(
                    hp["iyms"], *(piyasa_profil.get(row.id) or (None, None)))
            else:
                karisik, w_egri, egri = hp["iyms"], 0.0, None
            for outcome, prob in karisik.items():
                # etiket A0'dan iki kez ayristi (A0 -> C1 -> C1e) ki eski
                # tahminlerle karismasin; htft None ise A0 etiketi kalir.
                db.upsert_prediction(conn, row.id, "ht_ft", outcome, prob,
                                     htft_name, created_at, fallback=fb,
                                     w_eff=w_egri, p_a=hp["iyms"][outcome],
                                     p_b=egri[outcome] if egri else None,
                                     train_until=train_until)
            for outcome, prob in hp["ht_skor"].items():
                # IY skoru da salt Model A + rho turetmesidir (ht_1x2 ile
                # ayni soy, state'ten bagimsiz -> etiket model_name kalir).
                # Tuketicisi IY/MS radari — panel bilgisi, kupon disi
                # (2026-08-28; value._canonical_outcomes bu marketi tanimaz,
                # fail-closed).
                db.upsert_prediction(conn, row.id, "ht_score", outcome, prob,
                                     model_name, created_at, fallback=fb,
                                     w_eff=0.0, p_a=prob,
                                     train_until=train_until)
        results.append({
            "match_id": row.id, "date": str(row.match_date)[:16],
            "home": row.home_team, "away": row.away_team,
            "pH": p["home"], "pD": p["draw"], "pA": p["away"],
            "over25": p["over25"], "btts": p["btts"],
            "w": p["w"],  # maca uygulanan xG harman agirligi (0 = salt A)
            "notes": notes,
        })
    conn.commit()
    return results


def print_predictions(league: str, results: list[dict]) -> None:
    if not results:
        return
    print(f"\n=== {league} — {len(results)} mac ===")
    print(f"  {'Tarih':16s}  {'Mac':45s} {'P1':>5s} {'PX':>5s} {'P2':>5s} "
          f"{'U2.5':>5s} {'KG':>5s} {'xG':>4s}")
    for r in results:
        matchup = f"{r['home']} - {r['away']}"
        xg_i = f"{r['w']:4.2f}" if r.get("w") else "   -"
        print(f"  {r['date']:16s}  {matchup:45s} "
              f"{r['pH']:5.2f} {r['pD']:5.2f} {r['pA']:5.2f} {r['over25']:5.2f} "
              f"{r['btts']:5.2f} {xg_i}")
    for r in results:
        for note in r["notes"]:
            print(f"  ! {note}")
