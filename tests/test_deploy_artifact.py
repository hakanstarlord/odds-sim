import importlib.util
import subprocess
import tarfile
from pathlib import Path

import pytest


def _module():
    path = Path(__file__).parents[1] / "scripts" / "build_deploy_artifact.py"
    spec = importlib.util.spec_from_file_location("build_deploy_artifact", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _lock_module():
    path = Path(__file__).parents[1] / "scripts" / "generate_hash_lock.py"
    spec = importlib.util.spec_from_file_location("generate_hash_lock", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _repo(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    (tmp_path / ".gitignore").write_text("static/\ntmp/\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (tmp_path / "static" / "ligler").mkdir(parents=True)
    (tmp_path / "static" / "ligler" / "E0.png").write_bytes(b"public-image")
    (tmp_path / "tmp").mkdir()
    (tmp_path / "tmp" / "browser-cookie").write_text("secret", encoding="utf-8")
    _git(tmp_path, "add", ".gitignore", "app.py")
    _git(tmp_path, "commit", "-qm", "initial")
    return tmp_path


def test_artifact_uses_allowlist_and_internal_manifest(tmp_path, monkeypatch):
    module = _module()
    root = _repo(tmp_path)
    monkeypatch.setattr(module, "ROOT", root)
    output = root / "artifact.tgz"
    metadata = module.build(output)
    assert len(metadata["sha256"]) == 64
    with tarfile.open(output, "r:gz") as archive:
        names = set(archive.getnames())
    assert "app.py" in names
    assert "static/ligler/E0.png" in names
    assert "ARTIFACT_MANIFEST.sha256" in names
    assert "tmp/browser-cookie" not in names


def test_artifact_rejects_dirty_or_untracked_worktree(tmp_path, monkeypatch):
    module = _module()
    root = _repo(tmp_path)
    (root / "b.out").write_text("local", encoding="utf-8")
    monkeypatch.setattr(module, "ROOT", root)
    with pytest.raises(module.ArtifactError, match="temiz degil"):
        module.build(root / "artifact.tgz")


def test_artifact_rejects_secret_and_private_key_names():
    module = _module()
    for name in (".env", ".streamlit/secrets.toml", "deploy/server.key", "client.p12"):
        with pytest.raises(module.ArtifactError, match="artefakta giremez"):
            module._safe_name(name)


def test_remote_deploy_is_content_addressed_and_fail_closed():
    root = Path(__file__).parents[1]
    deploy = (root / "deploy_uzak.sh").read_text(encoding="utf-8")
    service = (root / "deploy" / "systemd" / "odds-api.service").read_text(
        encoding="utf-8")

    assert "odds_deploy.tgz" not in deploy
    assert "mktemp -d /tmp/odds-stage." in deploy
    assert "ARTIFACT_MANIFEST.sha256" in deploy
    assert 'sha256sum "$ARCHIVE"' in deploy
    assert 'sha256sum "$STAGING/requirements.lock"' in deploy
    assert 'VENV_ROOT="$ROOT/venvs"' in deploy
    assert 'chmod 711 "$RELEASES"' in deploy
    assert 'flock -n 9' in deploy
    assert 'NoNewPrivileges --value) == yes' in deploy
    assert "PANEL_AUTH_MODE tam olarak oidc olmali" in deploy
    assert "yerel kimlik bypass'i uretimde yasak" in deploy
    assert 'curl --fail --silent --show-error' in deploy
    assert 'Strict-Transport-Security:' in deploy
    assert "User=odds-panel" in service
    assert "NoNewPrivileges=true" in service
    # `python -m odds_sim.panel_api`: venvs/<sha> tasindigi icin konsol
    # betiginin shebang'i gecici insa yolunu tasir ve exec 203/ENOENT verir
    # (2026-08-08 dagitim bulgusu) — bin/python zinciri mutlaktir. (v1
    # odds-panel.service 2026-09-02'de kaldirildi; ayni kural v2 biriminde.)
    assert "/current/venv/bin/python -m odds_sim.panel_api" in service


def _deploy_betigi() -> str:
    return (Path(__file__).parents[1] / "deploy_uzak.sh").read_text(encoding="utf-8")


def test_venv_degismezlik_denetimi_symlinkleri_haric_tutar():
    # 2026-08-01: filtresiz `find -perm /222` venv'in KENDI symlink'lerini
    # (lib64->lib, bin/python->python3, daima 777) yakaliyordu — ayni
    # requirements.lock ile ikinci dagitim kalici olarak duserdi.
    deploy = _deploy_betigi()
    assert 'find "$target" -xdev \\( -type f -o -type d \\) -perm /222' in deploy
    assert 'find "$target" -xdev -perm /222' not in deploy


def test_cron_kullanicisi_kapisi_chown_oncesinde_kosar():
    # data/ odds-panel:0700 olurken cron baska kullaniciyla kosuyorsa
    # daily/fetch-closing SESSIZCE olurdu; kapi chown'dan ONCE durmali.
    deploy = _deploy_betigi()
    assert "verify_cron_user() {" in deploy
    assert "/etc/cron.d/odds-simulator" in deploy
    kapi = deploy.index("verify_cron_user || return 1")
    sertlestirme = deploy.index("sudo /usr/local/sbin/odds-secure-paths")
    assert kapi < sertlestirme, "cron kapisi sertlestirmeden SONRA kosuyor"
    assert 'sudo -u "$SERVICE_USER" test -w "$ROOT/data"' in deploy
    # cron dosyasi yoksa sessizce gecmemeli (kendi 'yuksek sesle dur' ilkesi)
    assert "cron kullanicisi dogrulanamiyor" in deploy


def test_sudoers_arguman_wildcardi_icermez():
    # KRITIK: sudo, arguman kaliplarini FNM_PATHNAME'siz TEK fnmatch'e sokar.
    # `/usr/bin/find <dizin> ... *` -> `-exec /bin/sh \;` ile PAROLASIZ ROOT.
    # Bu dosyanin ilk halinde tam olarak iki boyle satir vardi.
    kok = Path(__file__).parents[1]
    kurallar = [s.strip() for s in
                (kok / "deploy" / "sudoers.d" / "odds-deploy")
                .read_text(encoding="utf-8").splitlines()
                if s.strip() and not s.lstrip().startswith("#")]
    for kural in kurallar:
        if "NOPASSWD:" not in kural:
            continue
        hedef, komut = kural.split("NOPASSWD:", 1)
        arguman = komut.strip().split(" ", 1)
        if len(arguman) > 1:
            assert "*" not in arguman[1], f"arguman wildcard'i: {kural}"
        if "(root)" in hedef:
            # root hedefli her komut ya sabit argumanli ya da ARGUMANSIZ
            # sarmalayici olmali
            assert "*" not in komut, f"root kuralinda wildcard: {kural}"


def test_sudo_sarmalayicilari_argumansiz_ve_yollari_sabit():
    kok = Path(__file__).parents[1]
    betik = (kok / "deploy" / "bin" / "odds-panel-host").read_text(encoding="utf-8")
    assert "set -euo pipefail" in betik
    # Argumansizlik sozlesmesi CALISMA ZAMANINDA zorlanmali: sudoers
    # argumansiz yetkilendiriyor, betik de arguman kabul etmemeli.
    assert "[[ $# -eq 0 ]] ||" in betik, "odds-panel-host arguman reddetmiyor"
    assert "/opt/odds_simulator" in betik or "/etc/odds-panel.env" in betik
    # odds-secure-paths SEC-01 ile FD-tabanli Python oldu (2026-08-08);
    # sozlesme AYNI kalir: argumansizlik calisma zamaninda, kok yol sabit,
    # ve isin ozu yol adi degil fd (O_NOFOLLOW) olmali
    helper = (kok / "deploy" / "bin" / "odds-secure-paths").read_text(encoding="utf-8")
    assert helper.startswith("#!/usr/bin/env python3")
    assert "len(argv) != 1" in helper, "odds-secure-paths arguman reddetmiyor"
    assert 'ROOT = "/opt/odds_simulator"' in helper
    assert "O_NOFOLLOW" in helper and "fchown" in helper
    deploy = _deploy_betigi()
    assert "sudo /usr/local/sbin/odds-secure-paths" in deploy
    assert "sudo /usr/local/sbin/odds-panel-host" in deploy
    assert "sudo awk" not in deploy and "sudo find" not in deploy


def test_geri_donus_isaretcisi_eski_addan_goc_eder():
    # Sunucuda ONCEKI duruyordu, yeni betik PREVIOUS okuyordu: rollback oluydu.
    deploy = _deploy_betigi()
    assert "migrate_previous_marker() {" in deploy
    assert '"$ROOT/ONCEKI"' in deploy
    goc = deploy.index("migrate_previous_marker\n  [[ -f \"$ROOT/PREVIOUS\" ]]")
    okuma = deploy.index('TARGET=$(tr -d \'\\r\\n\' < "$ROOT/PREVIOUS")')
    assert goc < okuma


def test_sunucu_sablonlari_surume_alindi():
    kok = Path(__file__).parents[1]
    cron = (kok / "deploy" / "cron" / "odds-simulator").read_text(encoding="utf-8")
    sudoers = (kok / "deploy" / "sudoers.d" / "odds-deploy").read_text(encoding="utf-8")
    # cron kullanicisi data/ sahibiyle AYNI olmali (deploy_uzak.sh bunu olcuyor)
    kullanicilar = {satir.split()[5] for satir in cron.splitlines()
                    if satir.strip() and not satir.startswith("#")
                    and len(satir.split()) >= 7}
    assert kullanicilar == {"odds-panel"}
    kurallar = [s for s in sudoers.splitlines() if s.strip()
                and not s.lstrip().startswith("#")]
    # 'NOPASSWD: ALL' deploy'u fiilen root yapardi — sertlestirmenin tersi
    assert not any("NOPASSWD: ALL" in s for s in kurallar)
    assert any("systemctl restart odds-api" in s for s in kurallar)
    # v1 (Streamlit) birimi 2026-09-02'de kaldirildi: kurali da yok
    assert not any("odds-panel" in s and "systemctl" in s for s in kurallar)


def test_oidc_runtime_dependencies_are_hash_locked():
    lock = (Path(__file__).parents[1] / "requirements.lock").read_text(encoding="utf-8")
    for package in ("Authlib", "httpx", "cryptography", "joserfc"):
        assert f"{package}==" in lock
    # Her pinin en az bir hash'i olmali (kilit 2026-09-02'de 63 -> 38 pine
    # indi: streamlit agaci dustu; sabit "50" o gunle birlikte bayatladi)
    pin_sayisi = sum(1 for s in lock.splitlines()
                     if "==" in s and not s.startswith(("#", "-", " ")))
    assert pin_sayisi >= 30
    assert lock.count("--hash=sha256:") >= pin_sayisi


def test_hash_lock_accepts_only_ubuntu_compatible_linux_wheels():
    module = _lock_module()
    assert module.compatible_wheel(
        "cryptography-50.0.0-cp311-abi3-manylinux2014_x86_64.whl")
    assert module.compatible_wheel(
        "numpy-2.5.1-cp312-cp312-manylinux_2_28_x86_64.whl")
    assert not module.compatible_wheel(
        "numpy-2.5.1-cp312-cp312-musllinux_1_2_x86_64.whl")
    assert not module.compatible_wheel(
        "future-1.0-cp312-cp312-manylinux_2_40_x86_64.whl")


def test_hash_lock_rejects_newer_python_abi3_wheel():
    module = _lock_module()
    assert not module.compatible_wheel(
        "future-1.0-cp313-abi3-manylinux_2_28_x86_64.whl")


# ---- panel v2 dagitim guvenligi (ADR-001, 2026-08-10) ----------------------
# Bu blogun tamami DAVRANISI DEGIL SOZLESMEYI kilitler: asagidaki dort
# ozellik ihlal edilirse ariza ancak CANLIDA, hem de en kotu anda
# (acil rollback sirasinda) gorulurdu.

def _uzak_betik() -> str:
    return (Path(__file__).parents[1] / "deploy_uzak.sh").read_text(encoding="utf-8")


def test_rollback_yolu_v2_ye_baglanmaz():
    """ACIL CIKIS YOLU v2'den BAGIMSIZ olmali.

    v2 oncesi bir surume donuldugunde o release'de panel_api.py de
    fastapi'li venv de YOKTUR. Saglik kontrolu kosulsuz yazilsaydi rollback
    kendini 'sagliksiz' ilan eder, bozuk surume geri iter ve K-01'in acil
    cikis yolu fiilen KILITLENIRDI.
    """
    d = _uzak_betik()
    # rollback dallari health'i GEVSEK cagirir
    assert 'health "$target" gevsek' in d
    assert 'health "$TARGET" gevsek' in d
    # deploy dali KATI (varsayilan) kalir
    assert 'if health "$DEPLOYMENT_ID"; then' in d
    # v2 saglik blogu ucu bir arada ister: bayrak + kati mod + release yetenegi
    assert '[[ -f "$V2_BAYRAK" && "$v2_modu" == kati ]] && has_api' in d


def test_v2_yapilandirma_kapisi_rollback_dalinda_kosmaz():
    """verify_v2_config secure_shared_paths'in ICINDE OLMAMALI.

    O fonksiyon rollback dalinda da kosuyor ve `set -e` altinda bir
    SystemExit acil cikisi oldururdu — 2026-08-01'de ONCEKI->PREVIOUS
    gocunde birebir bu sinif hata yasandi.
    """
    d = _uzak_betik()
    kapi = d.index("verify_v2_config() {")
    secure_bas = d.index("secure_shared_paths() {")
    # kapi ayri bir fonksiyon: secure_shared_paths govdesinde cagrilmiyor
    govde = d[secure_bas:d.index("\nhealth() {")]
    assert "verify_v2_config" not in govde
    assert kapi != secure_bas
    # cagri YALNIZ deploy dalinda (rollback dali 'exit 0' ile biter)
    rollback_dali = d[d.index('if [[ "$MOD" == rollback ]]'):]
    rollback_govde = rollback_dali[:rollback_dali.index("\nfi\n")]
    assert "verify_v2_config" not in rollback_govde


def test_api_restart_her_symlink_degisiminden_sonra():
    """Surec AKTIF RELEASE ile eslesmek zorunda: systemd ExecStart'i exec
    aninda cozer, symlink swing kosan surece etki etmez. Restart yoksa
    'yeni SPA / eski API' catallanmasi olusur ve baska hicbir olcum gormez.
    v1 (Streamlit) birimi 2026-09-02'de kaldirildi: odds-panel restart'i
    hicbir yerde kalmamali.
    """
    d = _uzak_betik()
    assert "systemctl restart odds-panel" not in d
    satirlar = d.splitlines()
    cagri = [i for i, s in enumerate(satirlar) if s.strip() == "restart_api"]
    # deploy / rollback / rollback_to
    assert len(cagri) == 3, f"restart_api cagri sayisi degisti: {len(cagri)} — gozden gecir"
    for i in cagri:
        oncesi = "\n".join(satirlar[max(0, i - 4):i])
        assert "switch_release" in oncesi or 'chmod 600 "$ROOT/PREVIOUS"' in oncesi, \
            "restart_api symlink degisiminden hemen sonra gelmiyor"

def test_webui_dist_artefakt_izin_listesinde():
    m = _module()
    assert m.WEBUI_DIST in m.STATIC_RULES
    izinli = m.STATIC_RULES[m.WEBUI_DIST]
    assert {".html", ".js", ".css", ".woff2"} <= izinli
    # kaynak haritasi ve serbest json BILEREK disarida
    assert ".map" not in izinli and ".json" not in izinli
    # node_modules hicbir kosulda artefakta giremez
    assert "node_modules" in m.DENIED_PARTS


def test_caddy_sablonu_route_kullanir_ve_v1_yolu_tasimaz():
    """Caddy direktif SIRASI olculdu (2026-08-10, sunucuda gercek Caddy
    2.6.2 ile): 'route' OLMADAN duvar olu koda donuyor — negatif kontrolde
    izin listesi disindaki istemci 403 yerine 200 aldi. v1 (Streamlit)
    2026-09-02'de emekliye ayrildi: 8501'e giden HICBIR yol yok, eslesmeyen
    her sey ACIK 404 (Caddy'nin ortulu bos-200'u dagitim saglik kapisinin
    'v1 kapali mi' olcumunu kor birakirdi).
    """
    ham = (Path(__file__).parents[1] / "deploy" / "caddy" / "Caddyfile") \
        .read_text(encoding="utf-8")
    # YORUMLAR ATILIR: gerekce blogu ayni dizeleri aciklama olarak gecirir.
    c = "\n".join(s for s in ham.splitlines() if not s.lstrip().startswith("#"))
    assert "route {" in c
    duvar = c.index("respond @outside_vpn 403")
    route_bas = c.index("route {")
    assert route_bas < duvar, "duvar route'un DISINDA — olu kod olur"
    assert duvar < c.index("handle /api/*"), "duvar handle'lardan SONRA"
    ilk = next(s.strip() for s in c[route_bas + len("route {"):].splitlines() if s.strip())
    assert ilk == "respond @outside_vpn 403", "VPN duvari route'un ilk direktifi degil"
    assert "handle /api/*" in c and "reverse_proxy 127.0.0.1:8502" in c
    assert "handle /v2/*" in c and "try_files" in c
    assert "root * /opt/odds_simulator/current/webui/dist" in c
    assert "redir @kok /v2/ 302" in c and "redir /v2 /v2/ 301" in c
    # v1 izi yok
    assert "8501" not in c
    for yasak in ("handle /v1/*", "handle /auth/*", "handle /oauth2callback*", "redir /v1"):
        assert yasak not in c, f"sablon v1 yolu tasiyor: {yasak}"
    # son handle: matcher'siz catch-all 404
    son_handle = c.rsplit("handle {", 1)[1]
    assert "respond 404" in son_handle

def test_M7_saat_dilimi_birimlerde_ve_cronda_SABIT():
    """Is mantigi dilime bagli — dilim pinlenmeden dagitilmaz (M7).

    5. bagimsiz inceleme: `zaman.LOCAL_TZ` sureci calistiran dilimden
    turer ve YALNIZCA GOSTERIM DEGIL KARAR besler:
      * coupon.within_horizon -> zaman.local_day_bounds (rutin ufkunun
        gun sinirlari),
      * panel.bugunun_maclari ("bugun" YEREL gundur, UI-05 karari),
      * panel tarih filtresinin sunucu tarafi.
    Dilim sessizce kayarsa rutin BASKA bir pencere oynar ve hicbir kapi
    bunu gormez — bugun etkisi sifir oldugu icin de fark edilmez. Bu
    yuzden sozlesme dagitim artefaktinda kilitlidir.
    """
    kok = Path(__file__).parents[1]
    for ad in ("odds-api.service",):
        birim = (kok / "deploy" / "systemd" / ad).read_text(encoding="utf-8")
        assert "Environment=TZ=Europe/Istanbul" in birim, (
            f"{ad}: TZ pinlenmemis — is mantigi dilimi sessizce kayabilir")
    cron = (kok / "deploy" / "cron" / "odds-simulator").read_text(encoding="utf-8")
    assert "TZ=Europe/Istanbul" in cron, (
        "cron.d: TZ pinlenmemis — daily/fetch-closing rutini sureci "
        "sistem diliminde kosar ve ufuk sinirlari sessizce kayar")


def test_webui_build_kapisi_SPA_testlerini_KOSAR():
    """Uretime giden baytlar `scripts/build_webui.py`de uretilir — SPA
    testleri o kapidan gecmezse yalnizca push SONRASI (CI'da) kapi olur.

    2026-08-15'te olculdu: vitest CI'ya eklenmisti ama depoda 93
    push'lanmamis commit vardi, yani testler FIILEN hicbir seyi
    kapamiyordu. Bu, H4'un "kapi var ama kosmuyor" sinifinin aynisi;
    deploy_uzak.sh'nin staging pytest'i bunun Python karsiligidir.
    """
    betik = (Path(__file__).parents[1] / "scripts" / "build_webui.py").read_text(
        encoding="utf-8")
    assert '["test"]' in betik, (
        "build_webui.py 'npm test' kosmuyor — SPA testleri uretime giden "
        "baytlari kapamaz")
    # Sira fail-fast olmali: kurulum -> test -> build
    assert betik.index('["ci"]') < betik.index('["test"]') < betik.index('["run", "build"]')


def test_release_budama_dagitimi_DUSUREMEZ():
    """Ev isleri dagitim sonucunu belirlemez (2026-08-15, canlida yasandi).

    Release agaci bilerek salt-okur (`chmod -R a-w`) ve budamadan once
    `chmod -R u+w` ile geri acilir; ama SERVIS kullanicisinin (odds-panel)
    yazdigi `__pycache__/*.pyc` dosyalari deploy'a ait DEGILDIR ve chmod
    "Operation not permitted" verir. `set -e` altinda bu, saglik
    kontrolunden GECMIS ve `current`i ZATEN cevirmis bir dagitimi exit 1
    ile "BASARISIZ" gosteriyordu — operatorun saglam bir surumu geri
    almasina davetiye.

    Budama artik hem chmod hem rm hatasini yutar VE basarisizligi
    kullaniciya SOYLER (sessiz kalirsa release'ler birikir).
    """
    d = _uzak_betik()
    assert "prune_release()" in d, "budama ayri bir fonksiyona alinmali"
    govde = d[d.index("prune_release()"):]
    govde = govde[:govde.index("\n}")]
    # Iki tehlikeli cagri da yutulmali
    assert 'chmod -R u+w "$hedef" 2>/dev/null || true' in govde
    assert 'rm -rf -- "$hedef" 2>/dev/null || true' in govde
    # Ciplak (yutulmamis) chmod/rm budama dongusunde KALMAMALI
    kuyruk = d[d.index("mapfile -t OLD"):]
    assert 'chmod -R u+w "$target"' not in kuyruk
    assert 'rm -rf -- "$target"' not in kuyruk
    # Basarisizlik SESSIZ kalmaz
    assert "budanamadi" in kuyruk
    # ...ve dagitim yine de BASARILI ilan edilir
    assert kuyruk.index("budanamadi") < kuyruk.index("SUNUCU GUNCELLENDI")


def test_saglik_yanitindaki_ALT_DIZELER_deploy_kapisiyla_ayrismaz(tmp_path,
                                                                  monkeypatch):
    """deploy_uzak.sh /api/saglik'i JSON olarak AYRISTIRMAZ, alt-dize arar.

    Yani uce bir alan EKLEMEK bile — alan siralamasi ya da ayirici degisirse —
    dagitim saglik kapisini SESSIZCE kirabilir ve sonuc otomatik rollback
    olur. 2026-08-18'de uce `sema` blogu eklenirken bu risk ölçüldü; test o
    an kurulmustur ki bir sonraki alan eklemesi ayni riski kor biçimde
    tasimasin. Kapinin ARADIGI desenler betikten OKUNUR, elle yazilmaz.
    """
    import os
    import re

    from fastapi.testclient import TestClient

    from odds_sim import db, panel_api

    betik = _deploy_betigi()
    # betikteki `[[ "$ic" == *'...'* ]]` ve *"\"surum\":..."* kaliplarindan
    # aranan alt-dizeleri cikar
    desenler = set(re.findall(r"""\*'(\"[a-z_]+\":[^']*?)'\*""", betik))
    assert desenler, ("deploy betiginde /api/saglik alt-dize kontrolu "
                      "bulunamadi — kalip degismis, kilit KORLESIR")
    assert '"ok":true' in desenler

    monkeypatch.delenv("PANEL_AUTH_MODE", raising=False)
    monkeypatch.delenv("PANEL_ADMIN_EMAILS", raising=False)
    monkeypatch.setenv("PANEL_SESSION_SECRET", "x" * 40)
    yol = str(tmp_path / "s.db")
    c = db.connect(yol)
    db.init_db(c)
    c.close()
    ham = TestClient(panel_api.create_app(db_path=yol)).get("/api/saglik").text

    eksik = [d for d in sorted(desenler) if d not in ham]
    assert not eksik, (
        "deploy saglik kapisinin aradigi alt-dize yanitta YOK — dagitim "
        f"otomatik rollback'e girer: {eksik}\n  yanit: {ham}")
    # surum kontrolu ayri kalipla yazili; onu da dogrula
    assert f'"surum":"{panel_api.SURUM}"' in ham
    assert os.sep not in ham   # yol sizmaz



def test_dagitim_betigi_v1_izi_tasimaz_ve_v2_kanaryasini_bekler():
    """v1 kapatma 4. faz (2026-09-02): dagitim betiginde v1 dali, bayrak,
    AppTest ve odds-panel restart'i YOK; v2'nin tek yuz oldugu olculur.
    Iki yasanmis ders kilitli: (a) TLS kanaryasindan ONCE v2 API'nin ayaga
    kalkmasi beklenir (beklenmeden Caddy 502 verdi, dagitim ve rollback
    dustu); (b) bekleme dongusunun awk satiri GERCEK satir devami tasimali
    (bir yazim araci onu literal ters-bolu-n yapmisti, bash -n gormedi).
    """
    d = _uzak_betik()
    for yasak in ("V1_BAYRAK", "v1_retired", "restart_panel", "8501", "app.py",
                  "--app", "--skip-ui", "streamlit run", "-m streamlit", "odds-panel.service"):
        assert yasak not in d, f"dagitim betiginde v1 izi: {yasak}"
    saglik = d.split("health() {", 1)[1].split("\nensure_runtime_venv()", 1)[0]
    assert "saglik_yolu=/api/saglik" in saglik
    assert "has_api || {" in saglik
    # v1 yollarinin KAPALI kaldigi olculur
    assert "for yol in /v1/ /auth/login /_stcore/health; do" in saglik
    assert '[[ "$code" == 404 ]] ||' in saglik
    assert '[[ "$code" != 404 ]] ||' not in saglik
    # API bekleme TLS kanaryasindan once
    assert 'HATA: v2 API $API_PORT 30 sn icinde ayaga kalkmadi' in saglik
    assert saglik.index('api_hazir=1') < saglik.index('tls_headers=$(mktemp')
    bolge = saglik.split('local api_hazir=""', 1)[1].split('api_hazir=1', 1)[0]
    assert '\\n' not in bolge, 'bekleme dongusunde literal ters-bolu-n var'
    satirlar = bolge.splitlines()
    awk_i = next(i for i, s in enumerate(satirlar) if "{exit !ok}'" in s)
    assert satirlar[awk_i].endswith(chr(92)), 'awk satiri ters boluyle bitmiyor'
    assert satirlar[awk_i + 1].strip().startswith('&& [['), 'awk satiri gercek satir devami tasimiyor'
    # kanarya cagrilari --app'siz (staging + health + release)
    assert d.count("scripts/readiness_check.py") == 3
    assert "readiness_check.py --db" in d


def test_artefakt_deploy_altinda_CRLF_dosyayi_REDDEDER(tmp_path, monkeypatch):
    # 2026-09-03 canli kesintisi: cron/systemd sablonlari Windows calisma
    # agacindan (core.autocrlf=true, eol niteligi yok) CRLF'li paketlendi, root
    # oturumu onlari kurdu, cron "this crontab file will be ignored" deyip
    # daily/fetch-closing'i 13:14'ten itibaren hic baslatmadi. Artefakt CR'li
    # sunucu dosyasini PAKETLEMEZ (fail-closed); LF'ye cekilince paketler.
    module = _module()
    root = _repo(tmp_path)
    cron = root / "deploy" / "cron" / "odds-simulator"
    cron.parent.mkdir(parents=True)
    cron.write_bytes(b"SHELL=/bin/sh\r\n0 9 * * * odds-panel true\r\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "crlf")
    monkeypatch.setattr(module, "ROOT", root)
    with pytest.raises(module.ArtifactError, match="CRLF"):
        module.build(root / "artifact.tgz")
    # LF'ye cekilince ayni dosya paketlenir (icerik bilerek farkli: autocrlf'li
    # makinede indeks zaten LF'dir ve ayni govde 'nothing to commit' verirdi)
    cron.write_bytes(b"# lf\nSHELL=/bin/sh\n0 9 * * * odds-panel true\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "lf")
    meta = module.build(root / "artifact2.tgz")
    with tarfile.open(meta["artifact"], "r:gz") as archive:
        assert "deploy/cron/odds-simulator" in archive.getnames()


def test_sunucuya_giden_dosyalar_LF_niteligi_tasir_ve_CR_tasimaz():
    # .gitattributes ilk sigortadir: deploy/** ve *.sh her makinede LF checkout
    # edilir. Calisma agacinda CR kalmissa test ONCE burada kirilir ("git
    # checkout -- deploy" ile duzelir) — artefakt kapisina hic gelmeden.
    kok = Path(__file__).parents[1]
    kurallar = [s.split() for s in (kok / ".gitattributes")
                .read_text(encoding="utf-8").splitlines()
                if s.strip() and not s.lstrip().startswith("#")]
    assert ["deploy/**", "text", "eol=lf"] in kurallar
    assert ["*.sh", "text", "eol=lf"] in kurallar
    crli = [p.relative_to(kok).as_posix()
            for p in sorted((kok / "deploy").rglob("*"))
            if p.is_file() and b"\r" in p.read_bytes()]
    assert crli == [], f"CR tasiyan sunucu dosyasi: {crli} — git checkout -- deploy"


def test_cron_kapisi_CRLF_dosyayi_TEMIZ_saymaz():
    # verify_cron_user'in awk ayristirmasi CR'li satirda da 'odds-panel' bulur;
    # CR kapisi olmadan dagitim, cron'un yok saydigi bir dosyayi TEMIZ sayardi.
    deploy = _deploy_betigi()
    govde = deploy[deploy.index("verify_cron_user() {"):
                   deploy.index("secure_shared_paths() {")]
    assert "tr -cd '\\r'" in govde
    assert "cron bu dosyayi TUMDEN yok sayar" in govde
    assert "return 1" in govde.split("TUMDEN yok sayar")[1][:200]


def test_favicon_baglantilari_ve_dosyalari_eslesir():
    """2026-09-05 (Hakan): sekme ikonu. index.html'deki her /v2/<ikon> linki
    webui/public'te VAR olmali (link var dosya yok = sessiz kure ikonu) ve
    en az bir rel="icon" + apple-touch-icon bulunmali. Dist'e kopyalanma
    Vite'in public/ sozlesmesidir; artefakt izin listesi .png/.ico tasir."""
    import re

    kok = Path(__file__).resolve().parents[1]
    html = (kok / "webui" / "index.html").read_text(encoding="utf-8")
    linkler = re.findall(r'<link rel="(icon|apple-touch-icon)"[^>]*href="/v2/([^"]+)"', html)
    assert any(rel == "icon" for rel, _ in linkler), "rel=icon yok"
    assert any(rel == "apple-touch-icon" for rel, _ in linkler), "apple-touch-icon yok"
    for _, dosya in linkler:
        assert (kok / "webui" / "public" / dosya).is_file(), dosya
    # artefakt izin listesi bu uzantilari tasimali (dist'e kopyalanacaklar)
    uzantilar = {Path(d).suffix for _, d in linkler}
    m = _module()
    assert uzantilar <= set(m.STATIC_RULES[m.WEBUI_DIST]), uzantilar
