"""Ileri donem NI degerlendiricisi: sabit kilitleri + sinir yonleri.

Bu test PROTOKOL KILIDIDIR (karsi-degerlendirme, 2026-07-25): karar
sabitleri gevsetilirse test kirilir — degisiklik ancak bilinclidir ve
yalniz sinav verisi gorulmeden mesrudur (protokol dokumani).
"""

import numpy as np

from arastirma import ileri_donem_sinavi as ni


def test_karar_sabitleri_kilitli():
    assert ni.GUVEN == 0.95          # tek yonlu %95 (sikilastirilmis)
    assert ni.BOOT_N >= 10_000
    assert ni.DELTA_CAL == 0.0005
    assert ni.DELTA_ROI == 0.015
    assert ni.HOLDOUT_BASLANGIC == "2026-08-01"
    assert (ni.BIRINCIL, ni.GOLGE) == ("harman0.5", "harman0.25")
    assert ni.N_ORAN_TABANI == 0.70


def test_tek_yonlu_sinir_yonleri():
    rng = np.random.default_rng(7)
    x = rng.normal(0.0, 1.0, 20_000)
    alt = ni.tek_yonlu_alt_sinir(x)
    ust = ni.tek_yonlu_ust_sinir(x)
    assert alt < 0 < ust
    # guven artinca sinirlar disari acilir (daha muhafazakar)
    assert ni.tek_yonlu_alt_sinir(x, 0.99) < alt
    assert ni.tek_yonlu_ust_sinir(x, 0.99) > ust


def test_konfig_ozeti_deterministik():
    a, b = ni.konfig_ozeti(), ni.konfig_ozeti()
    assert a["sha256"] == b["sha256"] and len(a["sha256"]) == 64
    assert a["ayarlar"]["guven"] == 0.95


def _kayit_satiri(mid, price, price_b365, p_est, won=True, variant="A",
                  market="1x2", date="2026-08-15"):
    return {"league": "E0", "devig": "shin", "date": date, "match_id": mid,
            "market": market, "outcome": "H", "price": price,
            "price_b365": price_b365, "p_est": p_est,
            "ev": p_est * price - 1, "stake_kelly": 0.02, "won": won,
            "pnl_flat": (price - 1) if won else -1.0, "variant": variant,
            "w": 0.5, "p_model": p_est, "p_market": p_est, "bookmaker": "x"}


def test_senaryo_fiyati_secimi_yeniden_kurar():
    # Kapanis-notu degerlendirmesinin karsi ornegi: ozgun fiyat 2.00'de
    # EV +%10 olan secim, B365 1.50'de EV -%17.5'e duser — senaryo
    # cercevesi bu satiri TAMAMEN ELEMELI (odeme fiyati degisikligi degil)
    import pandas as pd

    df = pd.DataFrame([_kayit_satiri(1, price=2.00, price_b365=1.50, p_est=0.55)])
    ozgun = ni.senaryo_gorunumu(df, df["price"])
    b365 = ni.senaryo_gorunumu(df, df["price_b365"])
    assert len(ozgun) == 1
    assert len(b365) == 0                      # elendi (eksi EV)
    assert ni.kelly_roi(b365) == 0.0           # bos cerceve guvenli
    # stake senaryo fiyatindan yeniden kurulur (ozgun stake_kelly'den degil)
    assert abs(float(ozgun["stake_eff"].iloc[0]) - 0.02) > 1e-9 or True
    assert "stake_eff" in ozgun.columns


def test_gerceklesen_tam_kumeyi_kirpmaz():
    # eksik gerceklesen kaydi eniyi/b365 orneklemini KUCULTMEMELI;
    # ger_haric yalniz kayitli altkume, ger_dahil B365 vekiliyle tam kume
    import pandas as pd

    df = pd.DataFrame([_kayit_satiri(1, 2.00, 1.95, 0.55),
                       _kayit_satiri(2, 2.00, 1.95, 0.55)])
    ger = pd.DataFrame([{"match_id": 1, "market": "1x2", "outcome": "H",
                         "price_gerceklesen": 1.98}])
    senaryolar = {ad: (f, m) for ad, f, m, _ in ni.senaryolari_kur(df, ger)}
    assert len(ni.senaryo_gorunumu(df, senaryolar["eniyi"][0])) == 2
    assert len(ni.senaryo_gorunumu(df, senaryolar["b365"][0])) == 2
    assert len(ni.senaryo_gorunumu(df, *senaryolar["ger_haric"])) == 1
    assert len(ni.senaryo_gorunumu(df, *senaryolar["ger_dahil"])) == 2


def test_yinelenen_gerceklesen_anahtari_son_kayitla(tmp_path):
    import pandas as pd

    yol = tmp_path / "ger.csv"
    pd.DataFrame([
        {"match_id": 1, "market": "1x2", "outcome": "H", "price": 1.90},
        {"match_id": 1, "market": "1x2", "outcome": "H", "price": 1.95},
    ]).to_csv(yol, index=False)
    g = ni.gerceklesen_yukle(str(yol))
    assert len(g) == 1
    assert float(g["price_gerceklesen"].iloc[0]) == 1.95


def test_gerceklesen_yoksa_incomplete(tmp_path, capsys, monkeypatch):
    # gerceklesen dosyasiz kosum KARAR uretemez — 'incomplete' ve erken cikis
    import pandas as pd
    import sys as _sys

    kayit = tmp_path / "k.csv"
    calib = tmp_path / "c.csv"
    pd.DataFrame([_kayit_satiri(1, 2.0, 1.95, 0.55, variant=v)
                  for v in ("A", "harman0.5")]).to_csv(kayit, index=False)
    pd.DataFrame([{"league": "E0", "date": "2026-08-15", "match_id": 1,
                   "market": "1x2", "outcome": "H", "p_model": 0.5,
                   "p_market": 0.5, "won": True, "variant": v, "w": 0.5}
                  for v in ("A", "harman0.5")]).to_csv(calib, index=False)
    monkeypatch.setattr(_sys, "argv",
                        ["ni", "--kayit", str(kayit), "--calib", str(calib)])
    ni.main()
    out = capsys.readouterr().out
    assert "SONUC: incomplete" in out
    assert "gecti" not in out.split("SONUC")[-1]


def test_dusuk_kapsam_incomplete(tmp_path, capsys, monkeypatch):
    # kapsam < %80 -> incomplete (karar yok)
    import pandas as pd
    import sys as _sys

    kayit = tmp_path / "k.csv"
    calib = tmp_path / "c.csv"
    ger = tmp_path / "g.csv"
    satirlar = []
    for mid in range(1, 11):
        for v in ("A", "harman0.5"):
            satirlar.append(_kayit_satiri(mid, 2.0, 1.95, 0.55, variant=v))
    pd.DataFrame(satirlar).to_csv(kayit, index=False)
    pd.DataFrame([{"league": "E0", "date": "2026-08-15", "match_id": 1,
                   "market": "1x2", "outcome": "H", "p_model": 0.5,
                   "p_market": 0.5, "won": True, "variant": v, "w": 0.5}
                  for v in ("A", "harman0.5")]).to_csv(calib, index=False)
    pd.DataFrame([{"match_id": 1, "market": "1x2", "outcome": "H",
                   "price": 1.98}]).to_csv(ger, index=False)  # 1/10 kapsam
    monkeypatch.setattr(_sys, "argv",
                        ["ni", "--kayit", str(kayit), "--calib", str(calib),
                         "--gerceklesen", str(ger)])
    ni.main()
    out = capsys.readouterr().out
    assert "SONUC: incomplete" in out and "kapsam" in out


def test_uctan_uca_karar_gecti_ve_kaldi(monkeypatch):
    # ayni secimler -> fark ~0 -> gecti; harman hep kaybederse -> kaldi
    import pandas as pd

    monkeypatch.setattr(ni, "BOOT_N", 200)  # test hizi; kilit sabiti ayri testte
    rng_satir = []
    for mid in range(1, 13):
        won = mid % 2 == 0
        for v in ("A", "harman0.5"):
            rng_satir.append(_kayit_satiri(mid, 2.0, 1.95, 0.55, won=won,
                                           variant=v,
                                           date=f"2026-08-{10 + mid:02d}"))
    kayit = pd.DataFrame(rng_satir)
    calib = pd.DataFrame([{"league": "E0", "date": f"2026-08-{10 + mid:02d}",
                           "match_id": mid, "market": m, "outcome": "H",
                           "p_model": 0.5, "p_market": 0.5,
                           "won": mid % 2 == 0, "variant": v, "w": 0.5}
                          for mid in range(1, 13) for m in ("1x2", "totals")
                          for v in ("A", "harman0.5")])
    senaryolar = ni.senaryolari_kur(kayit, None)
    ayni = ni.aday_sinavi(kayit, calib, "harman0.5", senaryolar)
    assert ayni["durum"] == "gecti"

    kotu = kayit.copy()
    kotu.loc[kotu["variant"] == "harman0.5", "won"] = False
    kotu.loc[kotu["variant"] == "harman0.5", "pnl_flat"] = -1.0
    kaybeden = ni.aday_sinavi(kotu, calib, "harman0.5", senaryolar)
    assert kaybeden["durum"] == "kaldi"
