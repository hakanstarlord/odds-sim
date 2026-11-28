"""Mac sonuclarini ceker, kuponlari sonuclandirir, performans raporu cikarir.

Sonuclar The Odds API'nin scores ucundan alinir ve external_id ile eslestirilir
(takim adi eslestirmesine gerek kalmaz). Sonucu gelen 'scheduled' maclar
'settled' durumuna gecer — 'finished' yapilmazlar ki gecmis veri setindeki
ayni macla cift kayit olusup model egitimini bozmasin.
"""

import re
from datetime import datetime, timezone

from . import ingest_validation, odds_api

STAKE = 1.0  # raporlamada kupon basina varsayilan birim bahis
# Kagit ROI'nin gercekci golgesi: ayak basina %1 oran kaymasi (slippage).
# Kagitta oran aninda "alinir"; canlida onaylayana kadar dusebilir. Kayit
# fiyatlarina dokunulmaz (CLV ham fiyatla olculur), yalnizca raporda ikinci
# sutun olarak gosterilir. 4. hakem turu tavsiyesi.
SLIP_RATE = 0.01

# Ertelenen/iptal edilen mac (Y-10): kickoff'tan bu kadar saat sonra hala
# sonucu yoksa mac ve acik ayaklari IPTAL (void) sayilir. 72 saat = skor
# ucunun daysFrom=3 gorusu (daha uzun beklemek sonuc getiremez) ve
# platformlarin ~48 saatlik erteleme-iptal kuralinin guvenli ustu.
# Yeniden fiksturlenen mac normalde ±14 gunde align ile TASINIR
# (db.align_scheduled_match); buraya yalniz align'in gormedigi gercek
# belirsizlik duser. Oynandigi halde skoru kacan nadir mac da 'iptal'
# olarak DURUSTCE gorunur — kupon geriye donuk acilmaz (defter kararliligi).
VOID_AFTER_HOURS = 72

# Capraz-kaynak kapisinin BEKLEME suresi. Acik kuponu olan macin skoru,
# ikinci kaynakla (football-data) dogrulanana kadar yazilmaz. Ama kapi
# suresiz beklerse mac VOID_AFTER_HOURS'a takilir ve ayak kanit defterinden
# KALICI duser (monitor.readiness void ayagi N>=300 sayacina katmaz) — yani
# kapi "bekle" degil "kaybet" anlamina gelirdi (2026-08-01 bulgusu).
#
# Cozum: ikinci kaynak bu sure icinde gelmezse tek kaynakla sonuclandirilir
# ve provenance status_log'a 'score-single-source' olarak YAZILIR. Esigin
# sartlari: (a) football-data gunluk tazeleniyor, esikten onceki kosumlar
# ona yine iki firsat verir, (b) skor ucunun daysFrom=3 penceresinin ICINDE
# kalir — 72'de beklemek skoru da kaybettirebilirdi, (c) [esik, 72h] yazim
# penceresine GUNLUK 06:00Z cron'undan EN AZ IKI kosum dusmeli — tek kosum,
# o gun daily aksarsa ayagin void olup kanit defterinden KALICI dusmesi
# demek (tek noktali dayaniklilik, olculdu, 2026-08-01 denetimi).
#
# Onceki deger 36, (c)'yi AKSAM maclarinda 45 dakikayla iskaliyordu:
# 18:45Z kickoff + 36h = 06:45Z, kosum 06:00Z'de — yazim 59 saate sarkiyor
# ve pencereye TEK kosum kaliyordu. Sezonun ilk haftasinda canlida goruldu
# (2026-08-09: Club Brugge 3-0 skoru +35.25h kosumunda yazilamadi, FD 2627
# dosyalari da henuz yayinlanmamisti). 34 = fiili en gec Avrupa kickoff'u
# (20:00Z, kis Ingiltere aksami) + 34h tam ikinci sabahin 06:00Z kosumuna
# denk gelir; settle cron icinde dakikalar sonra kostugu icin esik dolmus
# olur ve Avrupa kickoff yelpazesinde pencereye hep iki kosum duser.
#
# CELISKI ayri muamele gorur: iki kaynak FARKLI skor diyorsa sonuc gercekten
# bilinmiyordur, otomatik yazilmaz ve void yoluna birakilir.
SINGLE_SOURCE_AFTER_HOURS = 34


def _saat_gecti(kickoff: str, now: datetime, esik: float) -> bool:
    """kickoff uzerinden `esik` saatten fazla gecti mi? (cozulemezse False)"""
    try:
        an = datetime.fromisoformat(str(kickoff).replace("Z", "+00:00"))
    except ValueError:
        return False
    if an.tzinfo is None:
        an = an.replace(tzinfo=timezone.utc)
    return (now - an).total_seconds() >= esik * 3600


def fetch_scores(conn, sport_keys: list[str], days_from: int = 3, now=None) -> int:
    """Biten maclarin skorlarini ceker. Guncellenen mac sayisini dondurur.

    Not: daysFrom parametreli scores istegi API'de 2 kredi harcar.
    """
    updated = 0
    an = now or datetime.now(timezone.utc)
    for sport_key in sport_keys:
        data, quota = odds_api._get(f"/sports/{sport_key}/scores", daysFrom=days_from)
        try:
            # Olay bazli eleme: saglayici tek maci eksik skorla dondurunce
            # eskiden o sport_key'in HICBIR maci sonuclanmiyor ve cmd_daily
            # traceback ile oluyordu (2026-08-01 inceleme bulgusu).
            data, elenen = ingest_validation.valid_score_events(data)
        except ingest_validation.IngestValidationError as exc:
            print(f"UYARI {sport_key}: skor yaniti dogrulamadan gecmedi, "
                  f"atlandi - {exc}")
            odds_api.record_quota(conn, quota)  # 2 kredi harcandi: olcum kaybolmasin
            continue
        if elenen:
            print(f"  UYARI {sport_key}: {elenen} skor olayi dogrulamadan "
                  f"gecmedi, atlandi (o maclar sonuclanmadi)")
        for ev in data:
            if not ev.get("completed"):
                continue
            # int(float(...)): dogrulayici skoru finite_number ile olcuyor ve
            # '2.0'/'2e0' gibi ondalikli YAZILMIS metni gecerli sayiyor;
            # duz int() bunlarda ValueError verip tum cagriyi dusururdu
            # (kabul kumeleri ayrisiyordu, 2026-08-01 denetimi).
            scores = {s["name"]: int(float(s["score"]))
                      for s in (ev.get("scores") or [])}
            hg, ag = scores.get(ev["home_team"]), scores.get(ev["away_team"])
            if hg is None or ag is None:
                continue
            row = conn.execute(
                """SELECT id, league, match_date, home_team, away_team
                   FROM matches WHERE external_id=? AND source='the-odds-api'
                   AND status='scheduled'""",
                (ev["id"],),
            ).fetchone()
            if row is None:
                continue
            mid, league, match_date, home, away = row
            critical = conn.execute(
                """SELECT 1 FROM coupon_legs l
                   JOIN coupons c ON c.id = l.coupon_id
                   WHERE l.match_id=? AND c.status='open' LIMIT 1""",
                (mid,),
            ).fetchone() is not None
            confirmation, gerekce = _historical_score_confirmation(
                conn, league, match_date[:10], home, away, hg, ag)
            if critical and confirmation is not True:
                from . import db
                bekleme_doldu = (confirmation is None and _saat_gecti(
                    match_date, an, SINGLE_SOURCE_AFTER_HOURS))
                if bekleme_doldu:
                    # Kapi ARTIK kaybettirmiyor: ikinci kaynak gelmedi ama
                    # sonuc yazilir ve provenance deftere islenir. Aksi halde
                    # ayak 72 saatte void olup kanit defterinden duserdi.
                    db.log_status(
                        conn, mid, "scheduled", "score-single-source", "cross-source",
                        f"ikinci kaynak {SINGLE_SOURCE_AFTER_HOURS} saatte "
                        f"dogrulamadi ({gerekce}); tek kaynakla sonuclandi")
                else:
                    label = ("score-conflict" if confirmation is False
                             else "score-unverified")
                    db_message = ("ikinci kaynak skorla celisiyor"
                                  if confirmation is False
                                  else f"ikinci kaynak dogrulamadi ({gerekce})")
                    db.log_status(conn, mid, "scheduled", label,
                                  "cross-source", db_message)
                    continue
            ftr = "H" if hg > ag else ("A" if ag > hg else "D")
            cur = conn.execute(
                """UPDATE matches SET fthg=?, ftag=?, ftr=?, status='settled'
                   WHERE id=? AND status='scheduled'""",
                (hg, ag, ftr, mid),
            )
            updated += cur.rowcount
        odds_api.record_quota(conn, quota)
        print(f"{sport_key}: skorlar islendi (kalan istek hakki: "
              f"{quota.get('x-requests-remaining')})")
    conn.commit()
    return updated


def _historical_score_confirmation(conn, league: str, day: str,
                                   home: str, away: str,
                                   hg: int, ag: int) -> tuple[bool | None, str]:
    """(onay, gerekce) — onay: True/False/None.

    Gerekce UC ayri None halini ayirir; eskiden ucu de tek None'a iniyordu ve
    deftere HER durumda "ikinci kaynak gelmedi" yaziliyordu — oysa 'kaynak
    ayakta ama AD eslesmedi' bambaska bir vakadir ve tam da kapiyi ACAN
    hatadir: celiski tespiti yalniz ad eslesmesi BASARILIYSA uretilebiliyor,
    ad eslesmesinin kirilganligi ise bu depoda fazlasiyla belgeli (bolunmus
    kimlik, sponsorlu fikstur adi, mojibake). (2026-08-01 denetimi)
    """
    from . import teams

    candidates = conn.execute(
        """SELECT home_team, away_team, fthg, ftag FROM matches
           WHERE league=? AND status='finished' AND source!='the-odds-api'
             AND date(match_date) BETWEEN date(?, '-1 day') AND date(?, '+1 day')""",
        (league, day, day),
    ).fetchall()
    if not candidates:
        return None, "kaynak-yok"
    mapped_home = teams.map_name(home, [row[0] for row in candidates])
    mapped_away = teams.map_name(away, [row[1] for row in candidates])
    matches = [row for row in candidates
               if row[0] == mapped_home and row[1] == mapped_away]
    if len(matches) != 1:
        # Kaynak AYAKTA (o gun o ligde ikiz kayit var) ama bu mac eslesmedi:
        # 'kaynak-yok'tan ayri raporlanir.
        return None, "eslesmedi"
    onay = int(matches[0][2]) == int(hg) and int(matches[0][3]) == int(ag)
    return onay, "onaylandi" if onay else "celiski"


# FD notes.txt (archive.org yoluyla okundu, 2026-09-06): "English and Scottish
# yellow cards do not include the initial yellow card when a second is shown
# to a player converting it into a red, but this is included as a yellow
# (plus red) for European games." Yani Ingiliz/Iskoc liglerinde kart PUANI
# (sari 1 / kirmizi 2) kirmizi basina 1 EKSIK olabilir ve hangi kirmizinin
# ikinci sari oldugu FD'den bilinemez -> puan ARALIGI ile fail-closed.
IKINCI_SARI_HARIC_LIGLER = {"E0", "E0B", "SC0"}


def kart_puan_araligi(league: str | None, hy, ay, hr, ar) -> tuple[int, int] | None:
    """Macin kart PUANI araligi (alt, ust); dort kolon dolu degilse None.
    Avrupa liglerinde alt == ust; Ingiliz/Iskoc'ta ust = alt + kirmizi."""
    if hy is None or ay is None or hr is None or ar is None:
        return None
    alt = int(hy) + 2 * int(hr) + int(ay) + 2 * int(ar)
    ek = (int(hr) + int(ar)) if league in IKINCI_SARI_HARIC_LIGLER else 0
    return alt, alt + ek


def _leg_won(market: str, outcome: str, hg: int, ag: int, ftr: str,
             hc: int | None = None, ac: int | None = None,
             htr: str | None = None,
             kart: tuple[int, int] | None = None) -> bool | None:
    """None = degerlendirilemedi (bilinmeyen market ya da eksik veri).
    `kart` = (alt, ust) puan araligi (kart_puan_araligi); cizgi araligin
    icine duserse ayak COZULMEZ (fail-closed, 2026-09-06)."""
    if market == "1x2":
        return outcome == ftr
    if market == "ht_1x2":
        return None if htr is None else outcome == htr
    if market == "ht_ft":
        if htr is None:
            return None
        code = {"H": "1", "D": "X", "A": "2"}
        return outcome == f"{code[htr]}/{code[ftr]}"
    if market in ("totals", "corners"):
        m = re.fullmatch(r"(over|under)([0-9.]+)", outcome)
        if not m:
            return None
        if market == "corners":
            if hc is None or ac is None:
                return None  # korner verisi henuz gelmedi; ayak beklemede kalir
            total = hc + ac
        else:
            total = hg + ag
        point = float(m.group(2))
        return total > point if m.group(1) == "over" else total < point
    if market == "cards":
        m = re.fullmatch(r"(over|under)([0-9.]+)", outcome)
        if not m or kart is None:
            return None  # kart verisi henuz gelmedi; ayak beklemede kalir
        alt, ust = kart
        point = float(m.group(2))
        if m.group(1) == "over":
            if alt > point:
                return True
            if ust < point:
                return False
            return None  # belirsizlik bandinda (Ingiliz ikinci-sari)
        if ust < point:
            return True
        if alt > point:
            return False
        return None
    if market == "btts":
        both = hg > 0 and ag > 0
        return both if outcome == "yes" else not both
    return None


def sync_match_stats(conn) -> int:
    """Odds API kaynakli sonuclanmis maclara, gecmis veri ikizinden korner,
    ilk yari sonuclarini ve KART sayilarini kopyalar.

    Ayni mac iki kaynakta iki ayri satirdir (farkli tarih formati ve takim adi);
    lig + gun (+-1) + esletirilmis takim adiyla ikiz bulunur. Guncellenen mac
    sayisini dondurur.

    KART KOLONLARI 2026-08-25'te EKLENDI ve buraya ait olmalari yapisaldir:
    kart, korner ve ilk yariyla AYNI SINIF olcumdur (kapili bir sonuc degil)
    ve kaynagi ayni ikizdir. Tam zaman skoru bilerek DISARIDADIR — onu
    fetch_scores capraz-kaynak kapisi altinda yazar.

    SECIM SARTI ARTIK _KOL'DAN TURETILIR — ve bu, TEMSILCI KOLON hatasini
    yapisal olarak kaldirir. Eski sart 'hc IS NULL OR htr IS NULL' idi:
    dokuz kolon KOPYALANIYOR ama tetik yalniz IKI temsilciye bakiyordu.
    Sonucu somut ve iki kademeliydi:
      (a) korneri ZATEN dolu bir satir, kart kolonlari bos olsa bile bir daha
          HIC taranmaz — migration 4 oncesi sonuclanmis her mac kalici olarak
          kartsiz kalirdi;
      (b) tetige yalniz 'hy' eklemek ayni hatanin bir seviye asagida
          tekrariydi: FD'nin _stat'i HUCRE BAZINDA calisir (bozuk tek hucre
          None doner, kardesleri saglam gelir), yani hy dolup ay/hr/ar bos
          kalabilir ve satir yine kalici olarak donardi.
    Artik "kopyalanan HERHANGI bir kolon eksikse tara" denir; liste tek
    yerde durdugu icin bir kolon eklendiginde tetik kendiliginde buyur.

    NO-OP KORUMASI SART — genisletme tek basina bir REGRESYON uretiyordu:
    arsiv ikizinde de kart yoksa (or. ikiz AF kaynakli) satir HER KOSUMDA
    yeniden secilir ve kosulsuz UPDATE, degeri degismese bile matches
    trigger'larini atesler. Etkilenen IKI GERCEK onbellek olculdu:
      - 'trg_rev_matches_u' -> rev_matches -> panel_api._sonuc_paketi
        (Sonuclar sayfasi onbellek anahtari, panel_api.py:492);
      - 'trg_rev_matches_trained_u' WHEN NEW.ftr IS NOT NULL -> sonuclanmis
        satirlarin ftr'si DOLUDUR, yani bu da atesler -> rev_matches_trained
        -> panel.model_data_version -> MODEL onbellegi (0,5-2,1 sn yeniden
        fit). Ikincisi pahali olandir ve panel.py:73-77 tam bu tehlikeyi
        anlatir ("UPDATE trigger'i deger degismese de ateslenir ... model
        onbellegi bosa duserdi") — O-13'un daraltilmis sayac karari.
    Artik yazim ancak EN AZ BIR kolon gercekten degisiyorsa yapilir; donen
    sayi da 'eslesen' degil DEGISEN mac sayisidir.

    OLCULEN MALIYET (canli, 2026-08-25): sonuclanmis odds-api satiri 87 —
    yani genis tetik altinda kosum basina en fazla 87 aday sorgusu; yazim,
    arsiv gercekten yeni bir olcum getirdiginde bir kez olur.
    """
    from . import teams

    # kolon sirasi tek yerde: SELECT / karsilastirma / UPDATE / TETIK ayrismasin
    _KOL = ("hc", "ac", "hthg", "htag", "htr", "hy", "ay", "hr", "ar")
    _EKSIK = " OR ".join(f"{k} IS NULL" for k in _KOL)
    _VAR = " OR ".join(f"{k} IS NOT NULL" for k in _KOL)

    rows = conn.execute(
        f"""SELECT id, league, match_date, home_team, away_team, {', '.join(_KOL)}
            FROM matches
            WHERE source = 'the-odds-api' AND status = 'settled'
                  AND ({_EKSIK})"""
    ).fetchall()
    n = 0
    for mid, league, mdate, home, away, *mevcut in rows:
        day = mdate[:10]
        cands = conn.execute(
            f"""SELECT home_team, away_team, {', '.join(_KOL)} FROM matches
                WHERE league = ? AND status = 'finished'
                      AND ({_VAR})
                      AND date(match_date) BETWEEN date(?, '-1 day')
                                               AND date(?, '+1 day')""",
            (league, day, day)).fetchall()
        if not cands:
            continue
        mh = teams.map_name(home, [c[0] for c in cands])
        for ch, ca, *arsiv in cands:
            if ch == mh and teams.map_name(away, [ca]) == ca:
                # COALESCE(arsiv, mevcut) semantigi: arsiv KAZANIR, ama
                # arsivde deger yoksa mevcut korunur (ALAN -> KAYNAK
                # sozlesmesi: korner/IY/kart yalniz arsiv ikizinden gelir).
                yeni = [a if a is not None else m
                        for a, m in zip(arsiv, mevcut)]
                if yeni != list(mevcut):
                    conn.execute(
                        "UPDATE matches SET "
                        + ", ".join(f"{k} = ?" for k in _KOL)
                        + " WHERE id = ?", (*yeni, mid))
                    n += 1
                break
    conn.commit()
    return n


def void_stale_matches(conn, now=None) -> int:
    """Kickoff + VOID_AFTER_HOURS gectigi halde sonucu gelmeyen 'scheduled'
    maclari kapatir: bekleyen kupon ayaklari 'void', mac kaydi 'void'.

    Mac 'void' olunca deger/kapanis/skor akislarindan kendiliginden duser
    (hepsi status='scheduled' arar) — zombi mac her gun bosuna skor istegi
    de tetiklemez. Guncellenen mac sayisini dondurur. (kod inceleme Y-10)
    """
    from . import db

    now_s = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    mids = [r[0] for r in conn.execute(
        """SELECT id FROM matches
           WHERE status = 'scheduled'
                 AND datetime(match_date) < datetime(?, ?)""",
        (now_s, f"-{VOID_AFTER_HOURS} hours"))]
    for mid in mids:
        conn.execute("""UPDATE coupon_legs SET result = 'void'
                        WHERE match_id = ? AND result IS NULL""", (mid,))
        conn.execute("UPDATE matches SET status = 'void', "
                     "void_reason = 'zaman-asimi-72h' WHERE id = ?", (mid,))
        # Y-10 kalici uzlastirma kaydi: zaman-asimi cikarimla void — defter
        # satiri, saglayici probu ayni maci daha once isaretlediyse
        # (UNIQUE farkli kaynak) her iki izi de korur
        db.log_status(conn, mid, "scheduled", "void", "timeout-72h",
                      f"kickoff +{VOID_AFTER_HOURS} saat sonucsuz", now_s)
    conn.commit()
    return len(mids)


def single_source_recheck(conn) -> int:
    """Tek kaynakla yazilmis skorlari SONRADAN gelen ikizle karsilastirir.

    Bu, tek-kaynak yaziminin karsi agidir. Duzeltmeden once dogrulanmamis
    mac 72 saatte void olurdu ve void_played_audit onu 'olcum kaybi' olarak
    RAPORLARDI; tek kaynakla yazmaya gecince o mac 'settled' oldu ve
    void_played_audit'in kapsamindan CIKTI — yani provenance yaziliyor ama
    hicbir kod yolu bir daha bakmiyordu (2026-08-01 denetimi).

    Ag istegi YOK: DB'deki ikizden calisir. Skor GERIYE DONUK DEGISTIRILMEZ
    (defter kararliligi) — uyusmazlik yalniz 'score-late-conflict' olarak
    deftere yazilir ve monitor'de gorunur. Yeni yazilan kayit sayisini doner.
    """
    from . import db

    rows = conn.execute(
        """SELECT m.id, m.league, m.match_date, m.home_team, m.away_team,
                  m.fthg, m.ftag
           FROM matches m JOIN status_log s ON s.match_id = m.id
           WHERE s.new_status = 'score-single-source'
                 AND m.status = 'settled'
                 AND m.fthg IS NOT NULL AND m.ftag IS NOT NULL""").fetchall()
    n = 0
    for mid, league, mdate, home, away, hg, ag in rows:
        onay, gerekce = _historical_score_confirmation(
            conn, league, mdate[:10], home, away, hg, ag)
        if onay is True:
            n += db.log_status(conn, mid, "settled", "score-late-confirmed",
                               "cross-source", "ikinci kaynak sonradan dogruladi")
        elif onay is False:
            n += db.log_status(conn, mid, "settled", "score-late-conflict",
                               "cross-source",
                               "ikinci kaynak SONRADAN celisti; skor geriye "
                               "donuk degistirilmedi")
        # onay None ise ikiz hala yok/eslesmedi: bir sonraki kosumda yeniden bakilir
    conn.commit()
    return n


# ---- Saglayici skoru <-> bizim skorumuz (ucuncu capraz-kaynak, 2026-08-15)
#
# `reconcile_status` FT gordugunde skoru YAZMAZ (Y-10 tespit-odakli), yalniz
# deftere "saglayici FT: 2-1" diye yazar. O skor bugune kadar sonradan BIZIM
# yazdigimizla HIC karsilastirilmiyordu: saglayici 2-1 deyip biz 3-1 yazsak
# hicbir sey fark etmezdi. Bu, elde HAZIR duran ucuncu bir capraz-kaynak
# sinyalinin kullanilmamasiydi (canli/arsiv celiskisi icin `conflicted_matches`
# zaten var). Denetim 2026-08-15'te ELLE yapildi: 8 kaydin 8'i uyuyordu.
#
# FORMAT TEK KAYNAK: yazar ve okuyucu asagidaki iki fonksiyonu paylasir, yani
# mesaj yeniden yazilirsa ayristirma sessizce bozulamaz (round-trip testi).
_GEC_SONUC_DESENI = re.compile(r"^saglayici (\w+): (\d+)-(\d+) —")


def gec_sonuc_gerekce(durum: str, gol_h, gol_a) -> str:
    """`gec-sonuc` defter satirinin gerekce metni."""
    return f"saglayici {durum}: {gol_h}-{gol_a} — skor akisimiz kacirdi"


def gec_sonuc_skoru(gerekce: str) -> tuple[int, int] | None:
    """Gerekce metninden saglayicinin bildirdigi skor; cozulemezse None.

    YALNIZ 'FT' kabul edilir. AET/PEN de `_FINISHED_STATUSES` icindedir ama
    saglayicinin `goals` alani UZATMA/PENALTI dahil skoru tasir; bizim
    `fthg/ftag` ise 90 dakikalik sonuctur — ikisini karsilastirmak SAHTE
    celiski uretirdi. Lig maclarinda uzatma yoktur, yani bu dal bugun
    ulasilamaz; muhafiz ileriye donuktur (kupa formatli bir lig eklenirse).
    """
    m = _GEC_SONUC_DESENI.match(str(gerekce or ""))
    if not m or m.group(1) != "FT":
        return None
    return int(m.group(2)), int(m.group(3))


def provider_score_conflicts(conn) -> list[tuple]:
    """Saglayicinin bildirdigi skor ile BIZIM yazdigimizin AYRISTIGI maclar.

    SALT OKUR (panel `query_only` altinda cagirir; `void_played_audit`'in
    gizli INSERT dersi). Otomatik DUZELTME YOK — Y-10: skor geriye donuk
    degistirilmez, yalniz gorunur kilinir.

    (mac_id, lig, gun, ev, dep, saglayici_skor, bizim_skor) dondurur.
    """
    out = []
    for mid, gerekce, lg, gun, ev, dep, fthg, ftag in conn.execute(
            """SELECT s.match_id, s.reason, m.league, m.match_date,
                      m.home_team, m.away_team, m.fthg, m.ftag
               FROM status_log s JOIN matches m ON m.id = s.match_id
               WHERE s.new_status = 'gec-sonuc' AND s.source = 'api-football'
                 AND m.fthg IS NOT NULL AND m.ftag IS NOT NULL
               ORDER BY m.match_date, s.match_id"""):
        skor = gec_sonuc_skoru(gerekce)
        if skor is None or skor == (int(fthg), int(ftag)):
            continue
        out.append((int(mid), lg, str(gun)[:10], ev, dep,
                    f"{skor[0]}-{skor[1]}", f"{int(fthg)}-{int(ftag)}"))
    return out


def conflicted_matches(conn) -> set[int]:
    """Skoru ikinci kaynakca CELISILEN maclarin id kumesi (H2).

    Tek kaynak: 'score-late-conflict' defter satiri (single_source_recheck
    yazar). Skor geriye donuk DEGISTIRILMEZ — bu kume yalnizca "bu ayagin
    sonucu tartismali" demenin resmi yoludur.
    """
    return {int(r[0]) for r in conn.execute(
        """SELECT DISTINCT match_id FROM status_log
           WHERE new_status = 'score-late-conflict'""")}


def conflicted_coupon_ids(conn) -> set[int]:
    """Celiskili skorlu bir maca ayagi olan kuponlar (H2 duyarlilik icin)."""
    return {int(r[0]) for r in conn.execute(
        """SELECT DISTINCT l.coupon_id FROM coupon_legs l
           WHERE l.match_id IN (SELECT match_id FROM status_log
                                WHERE new_status = 'score-late-conflict')""")}


def conflict_summary(conn) -> dict:
    """H2 serhi: kac mac / kac SONUCLANMIS ayak / kac kupon etkileniyor.

    5. bagimsiz inceleme (2026-08-14) bulgusu: celiski defterde duruyordu
    ama report/readiness onu HIC okumuyordu ve panelde izi yoktu — yani
    kanit sayaclari (N, isabet, ROI) tartismali bir skoru sessizce kesin
    sayiyordu. Sayi ve kirilim gorunur olmadan N>=300 okunmamalidir.
    """
    maclar = conflicted_matches(conn)
    if not maclar:
        return {"matches": 0, "legs": 0, "legs_auto": 0, "coupons": 0}
    isaret = ",".join("?" * len(maclar))
    p = tuple(sorted(maclar))
    legs, legs_auto = conn.execute(
        f"""SELECT COUNT(*), SUM(c.source = 'auto')
            FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
            WHERE l.match_id IN ({isaret}) AND l.result IN ('won','lost')""",
        p).fetchone()
    kupon = conn.execute(
        f"""SELECT COUNT(DISTINCT l.coupon_id)
            FROM coupon_legs l JOIN coupons c ON c.id = l.coupon_id
            WHERE l.match_id IN ({isaret}) AND c.status IN ('won','lost')""",
        p).fetchone()[0]
    return {"matches": len(maclar), "legs": int(legs or 0),
            "legs_auto": int(legs_auto or 0), "coupons": int(kupon or 0)}


def single_source_summary(conn, days: int = 7) -> dict:
    """Son `days` gunde tek kaynakla sonuclanan mac sayaclari (monitor icin)."""
    satirlar = conn.execute(
        """SELECT new_status, COUNT(*) FROM status_log
           WHERE new_status IN ('score-single-source', 'score-late-conflict',
                                'score-late-confirmed')
                 AND datetime(detected_at) > datetime('now', ?)
           GROUP BY new_status""", (f"-{int(days)} days",)).fetchall()
    sayac = {k: 0 for k in ("score-single-source", "score-late-conflict",
                            "score-late-confirmed")}
    sayac.update({k: int(v) for k, v in satirlar})
    return sayac


def void_played_audit(conn, log: bool = True) -> list[tuple]:
    """Void sayilmis ama gecmis-veri ikizinde SONUCU gorunen maclar.

    Olcum kaybi gostergesidir: mac oynanmis ama skor akisindan kacmis ya da
    erteleme 72 saati asip oynanmis. Kupon GERI ACILMAZ (defter kararliligi;
    canli platform da iade edilen kuponu geri acmaz) — yalnizca gorunur
    raporlanir (Y-10 karsi-degerlendirmesi: tespit-odakli gec-sonuc
    uzlastirmasi). (lig, gun, ev, dep, ikiz_sonucu) listesi dondurur.
    """
    from . import teams

    out = []
    rows = conn.execute(
        """SELECT id, league, match_date, home_team, away_team FROM matches
           WHERE status = 'void'""").fetchall()
    for _mid, league, mdate, home, away in rows:
        day = mdate[:10]
        cands = conn.execute(
            """SELECT home_team, away_team, ftr FROM matches
               WHERE league = ? AND status = 'finished' AND ftr IS NOT NULL
                     AND date(match_date) BETWEEN date(?, '-1 day')
                                              AND date(?, '+1 day')""",
            (league, day, day)).fetchall()
        if not cands:
            continue
        mh = teams.map_name(home, [c[0] for c in cands])
        for ch, ca, ftr in cands:
            if ch == mh and teams.map_name(away, [ca]) == ca:
                out.append((league, day, home, away, ftr))
                # Y-10: tespit KALICI deftere de yazilir (idempotent) —
                # eskiden her kosumda yeniden hesaplanip hicbir yere
                # kaydedilmiyordu, alarm izi ucucuydu.
                #
                # log=False SALT OKUR cagri icindir (panel v2 API'si
                # `PRAGMA query_only=ON` altinda kosar ve buradaki INSERT
                # OperationalError -> HTTP 500 verirdi). Ariza ARALIKLI
                # olurdu: db.log_status'un oku-once muhafizi sayesinde satir
                # zaten defterdeyse yazim olmaz, yani tohumlanmis test yesil
                # gecer ve hata YALNIZ ilk tespit aninda canlida patlardi.
                # Alarm izi kaybolmaz: monitor varsayilan log=True ile cagirir.
                if log:
                    from . import db
                    db.log_status(conn, _mid, "void", "gec-sonuc", "fd-ikiz",
                                  f"ikiz sonucu {ftr} — olcum kaybi (kupon "
                                  "geri acilmaz)")
                break
    if log and conn.in_transaction:  # yeni kayit yoksa commit yok
        conn.commit()
    return out


def _af_season(day: str) -> int:
    """api-football sezon parametresi (Avrupa: Temmuz+ = baslangic yili)."""
    y, m = int(day[:4]), int(day[5:7])
    return y if m >= 7 else y - 1


def reconcile_status(conn, leagues: list[str], now=None) -> dict:
    """Y-10 saglayici durum uzlastirmasi: kickoff'u gecmis ama sonucu
    gelmemis 'scheduled' maclarin durumunu api-football'dan sorar.

    72 saatlik zaman-asimi CIKARIMDI; bu prob GERCEK saglayici durumunu
    getirir (1 istek / sorunlu lig; sorunlu mac yoksa istek yok). Karar
    TESPIT-ODAKLIDIR (Y-10 felsefesi): yalniz iki takimi da AYNI maca
    eslesen KESIN vakalarda iptal-sinifi durum (CANC/ABD/AWD/WO) maci
    void'a cevirir; erteleme (PST/TBD/...) ve gec-sonuc (FT) yalniz kalici
    deftere + alarma yazilir — skor OTOMATIK yazilmaz (olcum kanali farki;
    normal skor/tarihsel tazeleme kanallari getirir). Ad-eslesme suphesinde
    void YOK, yalniz 'iptal-suphesi' kaydi (yanlis eslesmeyle mac kapatmak
    geri alinamaz; bolunme/karantina O-11 ile ayni guvenli yon)."""
    from . import api_football, db, teams, xg

    if not api_football.has_key():
        return {"atlandi": "API_FOOTBALL_KEY yok"}
    now_s = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute(
        """SELECT id, league, match_date, home_team, away_team FROM matches
           WHERE status = 'scheduled' AND league IN (%s)
                 AND datetime(match_date) < datetime(?)"""
        % ",".join("?" * len(leagues)),
        (*leagues, now_s)).fetchall()
    sayac = {"sorunlu": len(rows), "istek": 0, "erteleme": 0,
             "iptal_void": 0, "iptal_suphesi": 0, "gec_sonuc": 0,
             "bos_yanit": 0}
    if not rows:
        return sayac
    by_league: dict[str, list] = {}
    for r in rows:
        by_league.setdefault(r[1], []).append(r)
    # Codex bulgu 7: sezon EN GEC mactan turetiliyordu — sorunlu maclar sezon
    # sinirina yayilmissa (Haziran + Temmuz) erken sezona ait olanlar yanitta
    # HIC donmez ve sessizce atlanirdi. Artik (lig, sezon) ciftine gore
    # gruplanir: normal halde davranis birebir ayni (tek sezon -> tek istek),
    # yalniz sinir vakasinda 2. istek atilir.
    gruplar: dict = {}
    for lg, grup in by_league.items():
        for r in grup:
            gruplar.setdefault((lg, _af_season(r[2][:10])), []).append(r)
    for (lg, sezon), grup in sorted(gruplar.items()):
        gunler = sorted(r[2][:10] for r in grup)
        try:
            fixler = api_football.fixture_statuses(
                lg, gunler[0], gunler[-1], sezon)
        except api_football.ApiFootballError as e:
            print(f"  {lg}: durum probu atlandi ({e})")
            xg.af_saglik_kaydet(conn, False, f"Y-10 {lg}: {e}")
            sayac["atlanan_lig"] = sayac.get("atlanan_lig", 0) + 1
            continue
        sayac["istek"] += 1
        xg.af_saglik_kaydet(conn, True)
        if not fixler:
            # Codex bulgu 4: BOS yanit dali arizayi saglik gibi raporluyordu.
            # dogrula_fikstur bos listeyi reddetmez (mesru da olabilir), ama
            # BURADA bos yanit anomalidir: kickoff'u gecmis maclarimiz oldugu
            # bir lig+tarih araligini soruyoruz. Eski kodda hicbir mac
            # eslesmez, tum sayaclar 0 kalir ve cikti "sorun yok" gibi okunur
            # — ucretsiz plana dusus 200 + bos response ile de reddedebilir
            # (rapor bolum 7 acik soru 1) ve o hal gorunmez olurdu.
            sayac["bos_yanit"] += 1
            print(f"  ! {lg}: durum probu BOS yanit dondu — {len(grup)} sorunlu "
                  f"mac soruldu ({gunler[0]}..{gunler[-1]}), saglayici hic "
                  "fikstur dondurmedi. Plan/kapsam degisikligi olabilir.")
            continue
        af_evren = sorted({f["home"] for f in fixler}
                          | {f["away"] for f in fixler})
        for mid, _lg, mdate, home, away in grup:
            af_home = teams.map_name(home, af_evren)
            af_away = teams.map_name(away, af_evren)
            eslesen = [f for f in fixler
                       if f["kickoff"][:10] == mdate[:10]
                       and (f["home"] == af_home or f["away"] == af_away)]
            if not eslesen:
                continue
            # kesin (iki takim da eslesen) aday varsa ONU sec — ayni gun
            # cift-fiksturde API sirasi kismi eslesmeyi one koyabiliyordu
            # (inceleme bulgusu: gercek kesin-CANC golgede kaliyordu)
            tam = [f for f in eslesen
                   if f["home"] == af_home and f["away"] == af_away]
            f = (tam or eslesen)[0]
            kesin = bool(tam)
            st = f["status"]
            if st in api_football.POSTPONED_STATUSES:
                if db.log_status(conn, mid, "scheduled", "postponed",
                                 "api-football", f"saglayici durumu {st}"):
                    sayac["erteleme"] += 1
                    print(f"  ! {lg} {home} - {away}: saglayici ERTELENDI "
                          f"({st}) diyor — yeni tarih align'i beklenir")
            elif st in api_football.CANCELLED_STATUSES:
                if kesin:
                    conn.execute(
                        """UPDATE coupon_legs SET result = 'void'
                           WHERE match_id = ? AND result IS NULL""", (mid,))
                    conn.execute(
                        "UPDATE matches SET status = 'void', void_reason = ? "
                        "WHERE id = ?", (f"saglayici-iptal ({st})", mid))
                    db.log_status(conn, mid, "scheduled", "void",
                                  "api-football", f"saglayici durumu {st} — "
                                  "iki takim da kesin eslesti", now_s)
                    sayac["iptal_void"] += 1
                    print(f"  ! {lg} {home} - {away}: saglayici IPTAL ({st}) "
                          "— mac ve acik ayaklar void")
                else:
                    if db.log_status(conn, mid, "scheduled", "iptal-suphesi",
                                     "api-football",
                                     f"saglayici durumu {st} ama ad eslesmesi "
                                     "kesin degil — elle bakilmali"):
                        sayac["iptal_suphesi"] += 1
                        print(f"  ! {lg} {home} - {away}: iptal SUPHESI ({st}; "
                              "eslesme kesin degil) — void YAPILMADI")
            elif st in api_football._FINISHED_STATUSES:
                # Gerekce metni TEK KAYNAKTAN: `provider_score_conflicts`
                # bu satiri geri ayristirip saglayici skorunu bizimkiyle
                # karsilastiriyor; format burada elle yazilirsa ayristirma
                # SESSIZCE bozulurdu (round-trip testi kilitliyor).
                if db.log_status(conn, mid, "scheduled", "gec-sonuc",
                                 "api-football",
                                 gec_sonuc_gerekce(st, f["goals_h"],
                                                   f["goals_a"])):
                    sayac["gec_sonuc"] += 1
                    print(f"  ! {lg} {home} - {away}: saglayicida OYNANMIS "
                          f"({f['goals_h']}-{f['goals_a']}) — skor akisi "
                          "kacirdi, normal kanallar beklenir")
    conn.commit()
    return sayac


def pending_score_leagues(conn, now=None) -> set[str]:
    """Baslamis ama sonucu islenmemis maci olan ligler (skor istegi hedefi).

    Karsilastirma datetime() ile yapilir: match_date'in 'T'li ISO metni,
    datetime('now') ciktisindaki bosluktan buyuk siralandigi icin ayni gun
    baslamis maclar metin karsilastirmasinda atlaniyordu (kod inceleme Y-07).
    """
    now_s = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {lg for (lg,) in conn.execute(
        """SELECT DISTINCT league FROM matches
           WHERE status = 'scheduled' AND datetime(match_date) < datetime(?)""",
        (now_s,))}


def settle_coupons(conn) -> tuple[int, int]:
    """Sonucu belli olan ayaklari ve kuponlari gunceller.

    Donus (kod inceleme O-01): (bu kosuda COZULEN ayak, bu kosuda KAPANAN
    kupon). Onceden ilk deger sonucu gelen tum ayaklari (cozulemeyenler
    dahil), ikincisi veritabanindaki TOPLAM kapali kuponu sayiyordu —
    cron/CLI mesajlari yaniltici oluyordu.

    Kupon kurallari: tek ayagi kaybeden kaybeder; void ayak kombineyi
    dusurmez (oran 1.00 sayilir, odeme etkin carpimla — bkz. report);
    TUM ayaklari void olan kupon 'void' (pay iade).
    """
    rows = conn.execute(
        """SELECT l.id, l.market, l.outcome, m.fthg, m.ftag, m.ftr, m.hc, m.ac, m.htr,
                  m.league, m.hy, m.ay, m.hr, m.ar
           FROM coupon_legs l JOIN matches m ON m.id = l.match_id
           WHERE l.result IS NULL AND m.ftr IS NOT NULL
                 AND m.status IN ('settled', 'finished')"""
    ).fetchall()
    resolved = 0
    for leg_id, market, outcome, hg, ag, ftr, hc, ac, htr, lig, hy, ay, hr, ar in rows:
        won = _leg_won(market, outcome, hg, ag, ftr, hc, ac, htr,
                       kart=kart_puan_araligi(lig, hy, ay, hr, ar))
        if won is not None:
            conn.execute("UPDATE coupon_legs SET result=? WHERE id=?",
                         ("won" if won else "lost", leg_id))
            resolved += 1

    lost_n = conn.execute(
        """UPDATE coupons SET status='lost' WHERE status='open' AND id IN
           (SELECT DISTINCT coupon_id FROM coupon_legs WHERE result='lost')"""
    ).rowcount
    void_n = conn.execute(
        """UPDATE coupons SET status='void' WHERE status='open' AND id NOT IN
           (SELECT coupon_id FROM coupon_legs
            WHERE result IS NULL OR result != 'void')"""
    ).rowcount
    won_n = conn.execute(
        """UPDATE coupons SET status='won' WHERE status='open'
           AND id NOT IN (SELECT coupon_id FROM coupon_legs
                          WHERE result IS NULL OR result = 'lost')
           AND id IN (SELECT DISTINCT coupon_id FROM coupon_legs
                      WHERE result = 'won')"""
    ).rowcount
    conn.commit()
    return resolved, lost_n + void_n + won_n


def run_settlement(conn, now=None) -> dict:
    """Settlement orkestrasyonu — TUM giris noktalari (gunluk rutin, CLI
    settle, panel dugmesi) BUNU cagirir (kod inceleme O-02): once istatistik
    ikizi senkronu (korner/IY ayaklari cozulebilsin), sonra eskime/void,
    sonra kupon cozumu. Idempotent: ikinci cagri yeni is bulamaz.
    """
    stats = sync_match_stats(conn)
    # Tek kaynakla yazilmis skorlar SONRADAN gelen ikizle karsilastirilir —
    # provenance'in karsi agi. Ag istegi yok, DB'den calisir; skor geriye
    # donuk degistirilmez, yalniz deftere yazilir.
    gec_kontrol = single_source_recheck(conn)
    voided = void_stale_matches(conn, now=now)
    legs, coupons = settle_coupons(conn)
    return {"stats": stats, "voided": voided, "legs": legs, "coupons": coupons,
            "gec_kontrol": gec_kontrol}


def report(conn) -> dict:
    """Kupon performans ozeti (kupon basina STAKE birim bahis varsayimiyla).

    TL bloku ("tl"): kayit aninda kasa tanimliysa kuponlarin TL karsiligi.
    stake_tl > 0 olanlar "oynanabilir" (canlida acilirdi); 0 olanlar platform
    minimumu 50 TL'nin altinda kaldigi icin atlanirdi — ikisi ayri sayilir,
    birim rapora dokunulmaz (kagit kanit birikimi paydan bagimsizdir).
    """
    from . import bankroll

    rows = conn.execute(
        "SELECT id, kind, status, total_price, source, stake_tl FROM coupons"
    ).fetchall()
    # Etkin oran: void ayak 1.00 sayilir (platform kurali) — kazanan kuponun
    # odemesi void-haric ayak carpimidir; slip'li karsiligi da ayni kumeden
    # (%1/ayak kirpilmis). result'i NULL kalan ayaklar eski davranisla
    # carpima girer (acik kupon odemeye zaten girmez).
    eff_totals: dict[int, float] = {}
    slip_totals: dict[int, float] = {}
    for cid, price, res in conn.execute(
            "SELECT coupon_id, price, result FROM coupon_legs"):
        if res == "void":
            continue
        eff_totals[cid] = eff_totals.get(cid, 1.0) * price
        slipped = max(1.01, price * (1 - SLIP_RATE))
        slip_totals[cid] = slip_totals.get(cid, 1.0) * slipped
    # dict[str, Any]: degerler karisik (int/float/ic sozluk) — anotasyonsuz
    # mypy 'object' cikariyor ve her toplama/setdefault hata veriyordu (H4).
    out: dict = {"open": 0, "won": 0, "lost": 0, "void": 0, "staked": 0.0,
                 "returned": 0.0, "returned_slip": 0.0,
                 "by_kind": {}, "by_source": {}}
    # H2 duyarliligi: celiskili skorlu ayak tasiyan kuponlar AYRICA da
    # toplanir ki "bu ayaklar cikarilsa ROI/isabet ne olurdu" sorusu
    # tahminle degil olcumle cevaplansin. Kupon defterden SILINMEZ ve skor
    # geriye donuk degistirilmez — bu yalnizca ikinci bir okuma.
    celiskili = conflicted_coupon_ids(conn)
    temiz = {"won": 0, "lost": 0, "staked": 0.0, "returned": 0.0}
    tl = {"bankroll": bankroll.get_bankroll(conn), "won": 0, "lost": 0,
          "void": 0, "staked": 0.0, "returned": 0.0, "returned_slip": 0.0,
          "open_risk": 0.0, "skipped": 0}
    for cid, kind, status, total_price, source, stake_tl in rows:
        k = out["by_kind"].setdefault(kind, {"won": 0, "lost": 0, "profit": 0.0})
        s = out["by_source"].setdefault(source, {"won": 0, "lost": 0, "profit": 0.0})
        playable = stake_tl is not None and stake_tl > 0
        if status == "open":
            out["open"] += 1
            if playable:
                tl["open_risk"] += stake_tl
            continue
        if status == "void":
            # pay iade: ne yatirilan ne donen — K/Z ve ROI'ye girmez
            out["void"] += 1
            if playable:
                tl["void"] += 1
            continue
        out[status] += 1
        out["staked"] += STAKE
        cln = temiz if cid not in celiskili else None
        if cln is not None:
            cln[status] += 1
            cln["staked"] += STAKE
        if playable:
            tl[status] += 1
            tl["staked"] += stake_tl
        elif stake_tl is not None:
            tl["skipped"] += 1
        if status == "won":
            pay = eff_totals.get(cid, total_price)
            out["returned"] += STAKE * pay
            out["returned_slip"] += STAKE * slip_totals.get(cid, pay)
            if cln is not None:
                cln["returned"] += STAKE * pay
            if playable:
                tl["returned"] += stake_tl * pay
                tl["returned_slip"] += stake_tl * slip_totals.get(cid, pay)
            for d in (k, s):
                d["won"] += 1
                d["profit"] += STAKE * (pay - 1)
        else:
            for d in (k, s):
                d["lost"] += 1
                d["profit"] -= STAKE
    out["profit"] = out["returned"] - out["staked"]
    out["roi"] = out["profit"] / out["staked"] if out["staked"] else 0.0
    out["profit_slip"] = out["returned_slip"] - out["staked"]
    out["roi_slip"] = (out["profit_slip"] / out["staked"]
                       if out["staked"] else 0.0)
    tl["profit"] = tl["returned"] - tl["staked"]
    tl["roi"] = tl["profit"] / tl["staked"] if tl["staked"] else 0.0
    tl["profit_slip"] = tl["returned_slip"] - tl["staked"]
    tl["roi_slip"] = (tl["profit_slip"] / tl["staked"]
                      if tl["staked"] else 0.0)
    out["tl"] = tl
    # H2 serhi + duyarlilik. "clean" = celiskili ayak tasiyan kuponlar HARIC
    # ayni hesap; celiski yoksa (bugunun canli hali) ana rapordan farksizdir.
    ozet = conflict_summary(conn)
    n_temiz = temiz["won"] + temiz["lost"]
    ozet["clean"] = {
        "won": temiz["won"], "lost": temiz["lost"],
        "settled": n_temiz,
        "hit": temiz["won"] / n_temiz if n_temiz else None,
        "staked": temiz["staked"],
        "profit": temiz["returned"] - temiz["staked"],
        "roi": ((temiz["returned"] - temiz["staked"]) / temiz["staked"]
                if temiz["staked"] else None),
    }
    out["conflict"] = ozet
    return out


def print_report(r: dict) -> None:
    settled = r["won"] + r["lost"]
    print("\n=== Kupon performansi (kupon basina 1 birim varsayimi) ===")
    print(f"  acik kupon      : {r['open']}")
    if r.get("void"):
        print(f"  iptal (void)    : {r['void']}  (pay iade — K/Z'ye girmez)")
    print(f"  sonuclanan      : {settled}  (kazanan {r['won']}, kaybeden {r['lost']})")
    if settled:
        print(f"  isabet orani    : {r['won'] / settled:.1%}")
        print(f"  yatirilan       : {r['staked']:.1f} birim")
        print(f"  geri donen      : {r['returned']:.2f} birim")
        print(f"  kar/zarar       : {r['profit']:+.2f} birim  (ROI {r['roi']:+.1%})")
        print(f"  slip -%1/ayak   : {r['profit_slip']:+.2f} birim  "
              f"(ROI {r['roi_slip']:+.1%})  — canli kayma golgesi")
        for kind, k in r["by_kind"].items():
            n = k["won"] + k["lost"]
            if n:
                print(f"    {kind:6s}: {n} kupon, {k['won']} kazandi, "
                      f"kar/zarar {k['profit']:+.2f}")
        for source, s in r["by_source"].items():
            n = s["won"] + s["lost"]
            if n:
                label = "otomatik (kagit)" if source == "auto" else source
                print(f"    {label}: {n} kupon, {s['won']} kazandi, "
                      f"kar/zarar {s['profit']:+.2f}")
    # H2: celiskili skor SERHI. Skor duzeltilmez, sayi gizlenmez.
    ck = r.get("conflict") or {}
    if ck.get("legs"):
        c = ck.get("clean") or {}
        print("\n  --- Celiskili skor serhi (H2) ---")
        print(f"  {ck['matches']} macin skoru ikinci kaynakca CELISILDI; "
              f"{ck['legs']} sonuclanan ayak ({ck['legs_auto']} otomatik), "
              f"{ck['coupons']} kupon etkileniyor.")
        print("  Skor geriye donuk DEGISTIRILMEZ (defter kararliligi) — "
              "asagisi 'bu kuponlar cikarilsa' okumasidir:")
        if c.get("settled"):
            print(f"  celiskisiz      : {c['settled']} kupon, isabet "
                  f"{c['hit']:.1%}, kar/zarar {c['profit']:+.2f} birim "
                  f"(ROI {c['roi']:+.1%})")
        else:
            print("  celiskisiz      : sonuclanan kupon kalmiyor")
    tl = r.get("tl", {})
    if tl.get("bankroll", 0) > 0:
        n_tl = tl["won"] + tl["lost"]
        print(f"\n  --- TL katmani (kasa {tl['bankroll']:,.0f} TL, "
              f"platform minimumu 50 TL) ---")
        if n_tl:
            print(f"  oynanabilir     : {n_tl} kupon "
                  f"({tl['skipped']} kupon 50 TL altinda — atlanirdi)")
            print(f"  yatirilan       : {tl['staked']:,.0f} TL, acik risk "
                  f"{tl['open_risk']:,.0f} TL")
            print(f"  kar/zarar       : {tl['profit']:+,.0f} TL  "
                  f"(ROI {tl['roi']:+.1%})")
            print(f"  slip -%1/ayak   : {tl['profit_slip']:+,.0f} TL  "
                  f"(ROI {tl['roi_slip']:+.1%})")
        else:
            print("  sonuclanan oynanabilir kupon henuz yok "
                  f"(acik risk {tl['open_risk']:,.0f} TL, "
                  f"{tl['skipped']} kupon min alti).")
