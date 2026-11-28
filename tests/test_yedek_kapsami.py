"""OPS-01 yedek KAPSAMI (2026-08-18): fail-open model + escrow kilitleri.

NEDEN VAR: kapsam eskiden `find -name '*.log'` BEYAZ LISTESIYDI, yani
listede olmayan her yeni dosya SESSIZCE yedek disinda kalirdi. Bedeli
olculdu — `data/roi_results.csv` (KANONIK ROI defteri, kapi sabitlerinin
gerekcesi) aylardir yedeklenmiyordu ve bunu ne monitor ne restore
tatbikati gorebiliyordu. Buradaki testler yeni modelin (dizini yedekle,
BILINCLI disla) geri donmemesini ve iki olculmus tuzagin kapali
kalmasini kilitler.

Script kabuk oldugu icin kilit METIN duzeyindedir (Caddyfile/systemd
emsali); DAVRANIS kaniti `odds-backup --kuru` (restic --dry-run) ile
sunucuda alinir — biri otekinin yerine gecmez.
"""

from pathlib import Path

import pytest

KOK = Path(__file__).parents[1]
BETIK = KOK / "deploy" / "bin" / "odds-backup"
TATBIKAT = KOK / "deploy" / "bin" / "odds-restore-tatbikat"


@pytest.fixture(scope="module")
def betik() -> str:
    return BETIK.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def kod() -> str:
    """Yorumsuz kabuk kodu.

    OLCULMUS TUZAK (ilk yazimda birebir yasandi): yasak deseni ACIKLAYAN
    yorum, deseni ALINTILADIGI icin kilidi kendi kuyrugunu isirir hale
    getiriyordu. Deponun kendi dersi ('bayat/yasak degerler yorumda bile
    alintilanmaz' — makas kilidi, 2026-08-16) burada da gecerli; cozum
    kilidi KOD uzerinde kurmak, yorumu ozgur birakmak.
    """
    return "\n".join(s for s in BETIK.read_text(encoding="utf-8").splitlines()
                     if not s.lstrip().startswith("#"))


def test_kapsam_BEYAZ_LISTEYE_geri_donmez(kod):
    """find-tabanli gunluk-dosyasi beyaz listesi geri gelirse kapsam yine
    fail-closed olur ve bir sonraki yeni kanit dosyasi sessizce dusuverir."""
    assert "-name '*.log'" not in kod, (
        "kapsam gunluk-dosyasi beyaz listesine geri dondu — yeni kanit "
        "dosyalari SESSIZCE yedek disinda kalir (roi_results.csv boyle kacti)")
    assert "LOGLAR=" not in kod, "eski beyaz liste degiskeni geri geldi"
    # Dizinin TAMAMI yedeklenmeli; disladiklarimiz acik olmali
    assert '"$DATA_DIR"' in kod.split("restic backup", 1)[1][:400], \
        "restic backup hedefi DATA_DIR olmali (fail-open kapsam)"


def test_disladiklarimiz_MUTLAK_yol(kod):
    """OLCULMUS TUZAK: restic'te goreli desen ('odds_sim.db') agacin HER
    yerinde eslesir ve VACUUM anlik goruntumuzu ($SNAP_DIR/odds_sim.db) de
    elerdi — yedek DB'siz cikardi. Her --exclude $DATA_DIR ile baslamali."""
    satirlar = [s.strip() for s in kod.splitlines()
                if s.strip().startswith("--exclude")]
    assert satirlar, "--exclude satiri bulunamadi"
    for s in satirlar:
        assert '"$DATA_DIR/' in s, (
            f"goreli dislama deseni: {s} — anlik goruntu kopyasini da elerdi")


def test_canli_DB_dislanir_anlik_goruntu_dislanmaz(kod):
    """Canli dosya ASLA duz kopyalanmaz (WAL riski); yedege giren VACUUM
    kopyasidir. Ikisi de ayni ada sahip oldugu icin ayrim yol bazlidir."""
    assert '--exclude "$DATA_DIR/odds_sim.db"' in kod
    for yan in ("-wal", "-shm"):
        assert f'--exclude "$DATA_DIR/odds_sim.db{yan}"' in kod, \
            f"odds_sim.db{yan} dislanmali"
    assert "VACUUM INTO" in kod
    # Anlik goruntu SNAP_DIR icinde ve SNAP_DIR dislanmiyor olmali
    assert 'SNAP_DIR="$DATA_DIR/.yedek-anlik"' in kod
    assert '--exclude "$DATA_DIR/.yedek' not in kod, \
        "anlik goruntu dizini dislanirsa yedek DB'siz cikar"


def test_redundant_DB_kopyalari_dislanir(kod):
    """~250 MB'lik elle DB kopyalari: restic zaten kendi gecmisini tutuyor."""
    assert '--exclude "$DATA_DIR/odds_sim.db.bak-*"' in kod
    assert '--exclude "$DATA_DIR/odds_sim_yedek_*"' in kod
    assert '--exclude "$DATA_DIR/*.kilit"' in kod, \
        "is kilitleri geri yuklenirse 'baska kosum aktif' yalani soyler"


def test_KANIT_defterleri_gerekce_belgeli(betik):
    """Kapsamin NEDEN genisledigi script'te yazili olmali: bir sonraki
    okuyucu 'bu CSV'ler niye yedekte' diye silmeye kalkmasin."""
    for iz in ("roi_results.csv", "roi_calib.csv", "Matches_ext.csv",
               "ingest_snapshots", "security_audit"):
        assert iz in betik, f"kapsam gerekcesinde {iz} anilmali"
    assert "KANONIK ROI DEFTERI" in betik


def test_escrow_uyarisi_YEDEGI_DUSURMEZ(betik):
    """Escrow eksik diye yedek almamak, korunmasiz zinciri hic
    yedeklememek demektir — daha kotusu. Uyari `exit 1` uretmemeli."""
    i = betik.index("HMAC ESCROW DENETIMI")
    j = betik.index("ANLIK GORUNTU + YEDEK")
    blok = betik[i:j]
    assert "UYARI:" in blok
    assert "exit 1" not in blok and "exit 2" not in blok, \
        "escrow eksikligi yedegi durdurmamali"


def test_escrow_ANAHTARI_yedege_koymaz(kod):
    """OPS-01 karari: yedek deposuna SIR tasinmaz. Escrow mekanizmasi
    anahtarin KENDISINI degil sha256 PARMAK IZINI tasir."""
    assert "sha256" in kod and "hexdigest()[:16]" in kod
    # damgaya yazilan alan 'hmac_iz' — anahtarin kendisi asla
    assert '"hmac_iz": "%s"' in kod
    assert "$ANAHTAR_IZ" in kod
    # .env dosyasi yedek hedefine EKLENMEMELI
    assert '"$APP_ENV"' not in kod.split("restic backup", 1)[1][:400], \
        ".env yedek hedefine giremez (sir tasinmaz)"


def test_tatbikat_KAPSAMI_de_denetler():
    """Tatbikat eskiden YALNIZ DB'ye bakiyordu: kapsam sessizce daralsa
    'TATBIKAT OK' demeye devam ederdi — onlemesi gereken sinifi kacirirdi."""
    metin = TATBIKAT.read_text(encoding="utf-8")
    assert "roi_results.csv" in metin and "roi_calib.csv" in metin
    assert "ingest_snapshots" in metin
    assert "KAPSAM DARALDI" in metin
    assert "exit 1" in metin, "eksik kapsam tatbikati DUSURMELI"
    # kosullu dosyalar (henuz uretilmemis olabilir) HATA saymamali
    assert "security_audit.jsonl" in metin
    i = metin.index("Kosullu olanlar")
    assert "HATA DEGIL" in metin[i:i + 300]


def test_monitor_escrow_durumunu_OKUR():
    """Damga alani uretiliyor ama kimse okumazsa mekanizma sessiz kalir
    ('kapi var ama kosmuyor' sinifi)."""
    import inspect

    from odds_sim import monitor

    kaynak = inspect.getsource(monitor.print_monitor)
    assert 'yedek.get("escrow")' in kaynak
    assert "DOGRULANAMAZ" in kaynak


def test_backup_status_escrow_alani(tmp_path):
    """Eski damgalarda alan YOKTUR — None donmeli (bilinmiyor), uyari
    uretmemeli; yeni damgada deger aynen tasinmali."""
    import json

    from odds_sim import monitor

    p = tmp_path / "backup_state.json"
    from datetime import datetime, timezone
    simdi = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    p.write_text(json.dumps({"last_ok_utc": simdi, "snapshot": "abc"}),
                 encoding="utf-8")
    assert monitor.backup_status(p)["escrow"] is None      # eski damga

    p.write_text(json.dumps({"last_ok_utc": simdi, "snapshot": "abc",
                             "escrow": "yok", "hmac_iz": "deadbeef"}),
                 encoding="utf-8")
    d = monitor.backup_status(p)
    assert d["escrow"] == "yok" and d["yas_saat"] < 1

    p.write_text("{bozuk", encoding="utf-8")
    bozuk = monitor.backup_status(p)
    assert bozuk["damga"] == "BOZUK" and bozuk["escrow"] is None
    assert monitor.backup_status(tmp_path / "yok.json")["escrow"] is None


# ---- ESCROW SINAVI: odds-zincir-dogrula (2026-08-18) ----------------------
# Escrow'un TAM kaniti, yedekten geri yuklenen zincirin Hakan'in KENDI
# kaydindan alinan anahtarla dogrulanmasidir. Buradaki testler METIN
# kilidi degil DAVRANIS testidir: gercek bir zincir kurulur, dogru anahtar
# gecer, yanlis anahtar DUSER.

DOGRULAYICI = KOK / "deploy" / "bin" / "odds-zincir-dogrula"


def _zincir_kur(tmp_path, anahtar: str, n: int = 2):
    """Gercek HMAC zinciri uretir (audit.append_event ile)."""
    import os

    from odds_sim import audit

    eski = os.environ.get("AUDIT_LOG_HMAC_KEY")
    os.environ["AUDIT_LOG_HMAC_KEY"] = anahtar
    yol = tmp_path / "security_audit.jsonl"
    try:
        for i in range(n):
            audit.append_event(actor="a@b.c", action="test",
                               outcome="attempt" if i % 2 == 0 else "succeeded",
                               request_id=f"r{i}", path=yol)
    finally:
        if eski is None:
            os.environ.pop("AUDIT_LOG_HMAC_KEY", None)
        else:
            os.environ["AUDIT_LOG_HMAC_KEY"] = eski
    return yol


def _kosustur(yol, iz, anahtar: str):
    import subprocess
    import sys

    return subprocess.run(
        [sys.executable, str(DOGRULAYICI), str(yol), iz],
        input=anahtar.encode("utf-8"), capture_output=True, cwd=str(KOK))


def _iz(anahtar: str) -> str:
    import hashlib

    return hashlib.sha256(anahtar.encode("utf-8")).hexdigest()[:16]


def test_zincir_dogrulayici_DOGRU_anahtari_gecirir(tmp_path):
    a = "k" * 40
    yol = _zincir_kur(tmp_path, a)
    r = _kosustur(yol, _iz(a), a)
    assert r.returncode == 0, r.stdout + r.stderr
    cikti = r.stdout.decode()
    assert "ZINCIR DOGRULANDI: 2 satir" in cikti
    assert a not in cikti, "ANAHTAR EKRANA BASILAMAZ"


def test_zincir_dogrulayici_YANLIS_anahtari_reddeder(tmp_path):
    """Escrow'un anlami bu: yanlis anahtar zinciri dogrulayamaz."""
    a, yanlis = "k" * 40, "y" * 40
    yol = _zincir_kur(tmp_path, a)
    r = _kosustur(yol, _iz(a), yanlis)      # iz DOGRU beklenen, anahtar yanlis
    assert r.returncode == 1
    cikti = r.stdout.decode()
    assert "PARMAK IZI TUTMADI" in cikti
    assert yanlis not in cikti and a not in cikti, "ANAHTAR SIZDIRILAMAZ"


def test_zincir_dogrulayici_KURCALANMIS_zinciri_yakalar(tmp_path):
    """Parmak izi tutsa BILE bozuk zincir gecmemeli — iki ayri kontrol."""
    import json

    a = "k" * 40
    yol = _zincir_kur(tmp_path, a)
    satirlar = yol.read_text(encoding="utf-8").splitlines()
    olay = json.loads(satirlar[0])
    olay["actor"] = "saldirgan@x.y"
    satirlar[0] = json.dumps(olay, separators=(",", ":"))
    yol.write_text("\n".join(satirlar) + "\n", encoding="utf-8")
    yol.chmod(0o600)

    r = _kosustur(yol, _iz(a), a)
    assert r.returncode == 1
    assert "ZINCIR DOGRULANAMADI" in r.stdout.decode()


def test_zincir_dogrulayici_ZINCIR_YOKSA_hata_saymaz(tmp_path):
    """Panel mutasyonu hic kosmadiysa zincir YOKTUR; tatbikat bunu
    basarisizlik saymamali (bugunku canli durum tam olarak budur)."""
    a = "k" * 40
    r = _kosustur(tmp_path / "olmayan.jsonl", _iz(a), a)
    assert r.returncode == 3, "zincir yoklugu ayri cikis kodu olmali"
    assert "ZINCIR YOK" in r.stdout.decode()


def test_zincir_dogrulayici_ANAHTARI_ARGV_ile_ALMAZ():
    """Sir argumana konmaz: komut satiri `ps` ciktisinda ve kabuk
    gecmisinde gorunur. Anahtar STDIN'den okunmali."""
    metin = DOGRULAYICI.read_text(encoding="utf-8")
    assert "sys.stdin.buffer.read()" in metin
    assert "argv" in metin and "ARGV" in metin  # gerekce belgeli
    # tatbikat da ayni kurala uymali: read -rs + stdin ile boru
    t = TATBIKAT.read_text(encoding="utf-8")
    assert "read -rs ANAHTAR" in t
    assert 'printf \'%s\' "$ANAHTAR" |' in t, "anahtar stdin ile gecirilmeli"
    assert "unset ANAHTAR" in t


def test_tatbikat_zincir_modu_ENV_DEN_OKUMAZ():
    """Escrow'un sinavi anahtarin SUNUCU DISI kopyasidir; .env'den okunsa
    yalnizca 'sunucu kendini dogrulayabiliyor' denirdi."""
    t = TATBIKAT.read_text(encoding="utf-8")
    i = t.index("DENETIM ZINCIRI")
    blok = t[i:]
    assert "/.env" not in blok and "APP_ENV" not in blok
    assert "--zincir" in t
    # varsayilan kosum gozetimsiz kalabilmeli (TTY istemez)
    assert 'ZINCIR=0' in t and '[ "${1:-}" = "--zincir" ]' in t


def test_zincir_dogrulayici_MUTLAK_YOLLA_cagrilabilir(tmp_path):
    """OLCULEN HATA (ilk yazimda gercekten vardi): Python sys.path'e BETIGIN
    dizinini koyar, cwd'yi DEGIL. Betik mutlak yolla cagrildiginda —
    tatbikatin yaptigi ve /usr/local/bin kurulumunda MECBURI olan sey —
    `import odds_sim` duserdi. Sunucuda da kirilacakti."""
    import subprocess
    import sys

    a = "k" * 40
    yol = _zincir_kur(tmp_path, a)
    # cwd DEPO DISINDA: yalnizca betigin kendi konum cikarimi kurtarabilir
    r = subprocess.run([sys.executable, str(DOGRULAYICI), str(yol), _iz(a)],
                       input=a.encode("utf-8"), capture_output=True,
                       cwd=str(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ZINCIR DOGRULANDI" in r.stdout.decode()


# ---------------------------------------------------------------------------
# Depo butunluk kontrolu (2026-09-01). Gunluk `restic backup` YAZMA yolunu
# sinar; prune'un repack'inin urettigi pack/indeks hasarini GORMEZ ve yedek
# yesil gorunmeye devam eder. O sessiz dal, bugune kadar ancak ELLE restore
# tatbikatinda gorunurdu ve tatbikatin ilan ettigi kadans "sezon arasi".
# ---------------------------------------------------------------------------

def test_prune_ONCE_butunluk_kontrolu_yapar(kod):
    """`restic check` PRUNE'DAN ONCE kosmali.

    Sira KEYFI DEGIL: prune veri siler ve hasarli bir depoda calistirmak
    kurtarilabilir olani da goturebilir. 'Once zarar verme'.
    """
    assert "restic check" in kod, "prune dalinda butunluk kontrolu YOK"
    i, j = kod.index("restic check"), kod.index("restic forget")
    assert i < j, "restic check, restic forget'ten SONRA kosuyor — hasarli " \
                  "depo prune edilirdi"


def test_butunluk_kontrolu_DUSERSE_prune_ATLANIR(betik):
    """Kontrol duserse prune kosmamali ve cikis kodu 0 OLMAMALI — sessizce
    devam etmek, gostergeyi kendi arizasinda susturmak olurdu."""
    i = betik.index('if [ "${1:-}" = "prune" ]')
    j = betik.index("KURU=0")
    blok = betik[i:j]
    hata_dali = blok[blok.index("else"):blok.index("restic forget")]
    assert "exit 3" in hata_dali, "kontrol dustugunde exit 3 ile durmali"
    assert "restic forget" not in hata_dali, "hata dalinda prune KOSMAMALI"


def test_butunluk_damgasi_MONITOR_ile_AYNI_alanlari_tasir(kod):
    """Betik yazar, monitor okur — alan adlari ayrisirsa gosterge SESSIZCE
    'kurulum bekliyor' der ve hicbir sey olcmez (deponun tekrar eden
    'yazan ile okuyan ayrismasi' sinifi)."""
    from odds_sim import monitor

    assert "backup_check.json" in kod
    assert '"last_run_utc"' in kod and '"durum"' in kod
    an = {"last_run_utc": "2026-09-01T10:00:00Z", "durum": "ok"}
    import json as _json
    import tempfile
    from pathlib import Path as _P
    with tempfile.TemporaryDirectory() as d:
        p = _P(d) / "backup_check.json"
        p.write_text(_json.dumps(an), encoding="utf-8")
        assert monitor.backup_check_status(p)["durum"] == "ok"


def test_butunluk_kontrolu_TAM_read_data_kullanmaz(kod):
    """--read-data (tam) her hafta TUM depoyu B2'den indirir; kadans
    haftalik oldugu icin maliyet gereksiz buyur. Alt kume yeterlidir:
    ~10 haftada depo bastan sona okunmus olur."""
    assert "--read-data-subset" in kod
    assert "--read-data " not in kod and not kod.rstrip().endswith("--read-data")
