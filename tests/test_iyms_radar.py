"""IY/MS radari v1.1 (2026-08-28): Nesine IY/MS olcumu + radar karnesi.

Kilitler:
- IYMS_N eslemesi VARSAYILMAZ: her macta IY 1X2 (MTID=7) marjinal
  tutarlilik kontrolu — referans market yoksa ya da gruplar uyusmuyorsa
  olay YAZILMAZ (fail-closed; korner N-yonu dersinin IY/MS karsiligi),
- iyms_olcum_yaz her kosumda TAM YENIDEN yazar (append tarihce sisirir,
  radar guncel anlik goruntuyu okur),
- karne sinifi "IY/MS" yonundedir (iy/ms — ters cevrilirse 2/1 ile 1/2
  yer degistirir ve azimsama okumasi sessizce tersine doner),
- CSV okuyucu bozuk dosyada BOS doner (radar sayfasi dusmez).
"""

import csv
import os
from datetime import datetime, timedelta, timezone

from odds_sim import db, nesine, panel
from odds_sim.model import model_name

# 2026-08-28 sondasindan GERCEK Monaco-Marsilya oranlari — satir-major
# esleme ile IY 1X2 tutarliligi o olcumde kanitlandi; fikstur bunu sabitler.
MONACO_IYMS = [3.35, 12.4, 26.0, 5.85, 5.55, 6.44, 23.65, 12.5, 3.89]


def _ms(h=2.15, x=3.29, a=2.44):
    return {"MTID": 1, "SOV": 0.0, "MBS": 1,
            "OCA": [{"N": 1, "O": h}, {"N": 2, "O": x}, {"N": 3, "O": a}]}


def _iy1x2(h=2.63, x=2.2, a=2.91):
    return {"MTID": nesine.IY1X2_MTID, "SOV": 0.0, "MBS": 1,
            "OCA": [{"N": 1, "O": h}, {"N": 2, "O": x}, {"N": 3, "O": a}]}


def _iyms(oranlar=MONACO_IYMS, mbs=1):
    return {"MTID": nesine.IYMS_MTID, "SOV": 0.0, "MBS": mbs,
            "OCA": [{"N": i + 1, "O": o} for i, o in enumerate(oranlar)]}


def _event(hn, an, d="15.08.2026", markets=None):
    return {"TYPE": 1, "GT": 1, "HN": hn, "AN": an, "D": d,
            "MA": markets if markets is not None else
            [_ms(), _iy1x2(), _iyms()]}


def _bulletin(events):
    dolgu = [{"TYPE": 1, "GT": 1, "HN": f"Ev{i}", "AN": f"Dep{i}",
              "D": "15.08.2026", "MA": [_ms(2.0, 3.4, 3.6)]}
             for i in range(25)]
    return {"sg": {"EA": events + dolgu}}


def test_iyms_oranlari_dogrulanmis_esleme():
    oranlar = nesine._iyms_oranlari(_event("A", "B"))
    assert oranlar is not None
    assert oranlar["1/1"] == (3.35, 1)
    assert oranlar["1/2"] == (26.0, 1)
    assert oranlar["2/1"] == (23.65, 1)
    assert oranlar["2/2"] == (3.89, 1)
    assert len(oranlar) == 9


def test_iyms_oranlari_referans_yoksa_fail_closed():
    e = _event("A", "B", markets=[_ms(), _iyms()])  # IY 1X2 marketi yok
    assert nesine._iyms_oranlari(e) is None


def test_iyms_oranlari_marjinal_tutarsizlik_yazilmaz():
    # IY 1X2 referansi gruplara uymuyor -> esleme dogrulanamaz -> None
    e = _event("A", "B", markets=[_ms(), _iy1x2(5.0, 2.0, 2.0), _iyms()])
    assert nesine._iyms_oranlari(e) is None


def _radar_mac(conn, home="Arsenal", away="Chelsea"):
    now = datetime.now(timezone.utc)
    mid = db.upsert_match(
        conn, league="E0",
        match_date=(now + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        home_team=home, away_team=away, status="scheduled", source="t")
    et = model_name("E0") + "+htft-c1"
    for o in ("1/1", "1/X", "1/2", "X/1", "X/X", "X/2", "2/1", "2/X", "2/2"):
        db.upsert_prediction(conn, mid, "ht_ft", o, 0.1, et,
                             now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    conn.commit()
    return mid


def test_iyms_olcum_yaz_tam_yeniden_ve_icerik(conn, tmp_path):
    mid = _radar_mac(conn)
    _radar_mac(conn, home="Bilinmeyen", away="Takim")  # bultende yok
    # bulten gunu MACIN gunune hizali (dinamik — sabit tarih, mac now+6h
    # oldugu icin +-1 gun eslesmesini hic tutturamazdi)
    gun = (datetime.now(timezone.utc) + timedelta(hours=6)).strftime("%d.%m.%Y")
    b = _bulletin([_event("Arsenal", "Chelsea", d=gun)])
    yol = tmp_path / "iyms.csv"

    s1 = nesine.iyms_olcum_yaz(conn, b, yol=yol)
    assert s1["yazilan_mac"] == 1 and s1["eslesmeyen"] == 1
    satirlar = list(csv.DictReader(open(yol, newline="", encoding="utf-8")))
    assert len(satirlar) == 9
    kayit = {r["sinif"]: r for r in satirlar}
    assert float(kayit["1/1"]["oran"]) == 3.35
    assert float(kayit["2/2"]["oran"]) == 3.89
    assert int(kayit["1/1"]["match_id"]) == mid

    # ikinci kosum TAM YENIDEN yazar — append tarihce sisirirdi
    nesine.iyms_olcum_yaz(conn, b, yol=yol)
    assert len(list(csv.DictReader(
        open(yol, newline="", encoding="utf-8")))) == 9


def test_htft_karne_sinif_yonu_ve_etiket(conn):
    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"
    et = model_name("E0") + "+htft-c1"
    # IY deplasman onde (0-1), MS ev kazanir (H) -> gercek sinif 2/1
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-20T14:00:00Z",
                          home_team="Ev", away_team="Dep", fthg=2, ftag=1,
                          ftr="H", hthg=0, htag=1, status="settled",
                          source="t")
    dagilim = {"1/1": 0.2, "1/X": 0.05, "1/2": 0.03, "X/1": 0.15,
               "X/X": 0.2, "X/2": 0.07, "2/1": 0.04, "2/X": 0.06,
               "2/2": 0.2}
    for o, p in dagilim.items():  # eski etiket: okunMAmali
        db.upsert_prediction(conn, mid, "ht_ft", o, 0.9, "eski-model",
                             (now - timedelta(days=2)).strftime(fmt_))
    for o, p in dagilim.items():
        db.upsert_prediction(conn, mid, "ht_ft", o, p, et,
                             now.strftime(fmt_))
    # eksik tahmin setli mac (5 sinif) karneye GIRMEZ
    m2 = db.upsert_match(conn, league="E0", match_date="2026-08-21T14:00:00Z",
                         home_team="Yarim", away_team="Set", fthg=1, ftag=1,
                         ftr="D", hthg=1, htag=1, status="settled", source="t")
    for o in ("1/1", "1/X", "1/2", "X/1", "X/X"):
        db.upsert_prediction(conn, m2, "ht_ft", o, 0.1, et,
                             now.strftime(fmt_))
    conn.commit()

    karne = panel.htft_karne(conn)
    assert karne["n"] == 1
    assert karne["siniflar"]["2/1"]["gercek"] == 1
    assert karne["siniflar"]["2/1"]["pay"] == 1.0
    assert karne["siniflar"]["2/1"]["tahmin_ort"] == 0.04  # eski 0.9 degil
    assert karne["siniflar"]["1/2"]["gercek"] == 0


def test_iyms_nesine_oku_cache_ve_bozuk_dosya(tmp_path):
    from odds_sim import panel_api

    yol = tmp_path / nesine.IYMS_NESINE_DOSYA
    with open(yol, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["recorded_at", "match_id",
                                          "sinif", "oran", "mbs"])
        w.writeheader()
        w.writerow({"recorded_at": "2026-08-28T09:00:00Z", "match_id": 7,
                    "sinif": "2/1", "oran": 26.0, "mbs": 1})
    damga, tablo = panel_api._iyms_nesine_oku(tmp_path)
    assert damga == "2026-08-28T09:00:00Z"
    assert tablo[7]["2/1"] == {"oran": 26.0, "mbs": 1}
    # ayni mtime -> onbellekten ayni nesne
    damga2, tablo2 = panel_api._iyms_nesine_oku(tmp_path)
    assert tablo2 is tablo
    # bozuk dosya sayfayi dusuremez: bos doner. mtime ACIKCA degistirilir —
    # ardisik yazimlar Linux'ta ayni mtime_ns'i paylasabiliyor ve onbellek
    # eski tabloyu dondururdu (staging bunu yakaladi; Windows'un ns
    # cozunurlugu ayni testi yeselde birakiyordu — LOO staging dersi).
    yol.write_text("recorded_at,match_id,sinif,oran,mbs\nX,BOZUK,a,b,c\n",
                   encoding="utf-8")
    os.utime(yol, ns=(1_000_000_000, 1_000_000_000))
    damga3, tablo3 = panel_api._iyms_nesine_oku(tmp_path)
    assert (damga3, tablo3) == (None, {})
    # dosya yoksa da bos
    assert panel_api._iyms_nesine_oku(tmp_path / "yok") == (None, {})
