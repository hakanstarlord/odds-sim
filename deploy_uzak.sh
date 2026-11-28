#!/usr/bin/env bash
# Guvenli, icerik-adresli Odds Simulator dagitimi.
set -euo pipefail
umask 077

ROOT=/opt/odds_simulator
RELEASES="$ROOT/releases"
VENV_ROOT="$ROOT/venvs"
BOOTSTRAP_PY="$ROOT/venv/bin/python"
SERVICE_USER=odds-panel
SERVICE_GROUP=odds-panel
MOD=${1:-}
ARCHIVE=${2:-}
EXPECTED_SHA=${3:-}
EXPECTED_COMMIT=${4:-}
STAGING=""
VENV=""
VENV_TMP=""
REL_TMP=""
SWITCH_TMP=""
API_UNIT=/etc/systemd/system/odds-api.service
API_PORT=8502
# Panel v2 kademeli acilis bayragi (ADR-001). Bayrak YOKKEN v2 saglik
# kapilari HIC kosmaz — v2 hazir olmadan yapilan dagitimlar bosuna geri
# donuse dusmesin. restart_api bayraktan BAGIMSIZDIR: kosan surec her
# zaman aktif release ile eslesmek zorundadir.
V2_BAYRAK=/etc/odds-panel-v2.enabled
# v1 (Streamlit) 2026-09-02'de EMEKLIYE AYRILDI (2. faz canlidan, 4. faz
# depodan kaldirdi; etiket v1-panel-son). Panelin TEK yuzu v2'dir; health()
# v1 yollarinin KAPALI kaldigini olcer (/v1/, /auth/login, /_stcore/health
# -> 404) — Caddy'ye bir v1 yolu geri sokulursa dagitim duser.

release_id_ok() {
  [[ ${1:-} =~ ^[0-9a-f]{40}(-[0-9a-f]{16})?$ ]]
}

archive_path_ok() {
  [[ ${1:-} =~ ^/tmp/odds-deploy\.[A-Za-z0-9]+\.tgz$ ]]
}

release_path() {
  local release_id=$1 resolved
  release_id_ok "$release_id" || return 1
  resolved=$(realpath -m -- "$RELEASES/$release_id")
  [[ "$resolved" == "$RELEASES/$release_id" ]] || return 1
  printf '%s\n' "$resolved"
}

migrate_previous_marker() {
  # K-01 turunda geri donus isaretcisi ONCEKI -> PREVIOUS olarak yeniden
  # adlandirildi ama GOC YAZILMADI: sunucuda ONCEKI duruyor, yeni betik
  # PREVIOUS okuyor. Istemci her kosumda YENI betigi gonderdigi icin bu,
  # 'deploy_server.bat rollback' acil cikis yolunu OLU birakiyordu.
  if [[ ! -f "$ROOT/PREVIOUS" && -f "$ROOT/ONCEKI" && ! -L "$ROOT/ONCEKI" ]]; then
    local eski
    # TOLERANSLI okuma: dosya eskiden root:root 0600 olabiliyor ([[ -f ]] salt
    # stat ister, gecer; okuma Permission denied doner) ve `set -e` altinda bu
    # TUM dagitimi — dahasi ACIL ROLLBACK yolunu — dusururdu (2026-08-01).
    if ! eski=$(tr -d '\r\n' < "$ROOT/ONCEKI" 2>/dev/null); then
      echo "UYARI: $ROOT/ONCEKI okunamadi (izin?), goc atlandi" >&2
      return 0
    fi
    if release_id_ok "$eski"; then
      printf '%s\n' "$eski" > "$ROOT/PREVIOUS"
      chmod 600 "$ROOT/PREVIOUS"
      echo "GOC: ONCEKI -> PREVIOUS ($eski)"
    else
      # Sessiz kalirsa operator bir sonraki 'isaretci yok' mesajini yanlis
      # yorumlar; gecersiz icerigi SOYLE.
      echo "UYARI: $ROOT/ONCEKI gecersiz bicimde ('$eski'), goc yapilmadi" >&2
    fi
  fi
}

active_release() {
  if [[ -f "$ROOT/current/DEPLOYMENT_ID" ]]; then
    cat "$ROOT/current/DEPLOYMENT_ID"
  elif [[ -f "$ROOT/current/RELEASE" ]]; then
    cat "$ROOT/current/RELEASE"
  else
    printf '?\n'
  fi
}

has_api() { [[ -f "${1:-$ROOT/current}/odds_sim/panel_api.py" ]]; }
has_spa() { [[ -f "${1:-$ROOT/current}/webui/dist/index.html" ]]; }

restart_api() {
  # Panel v2 sureci AKTIF RELEASE ile eslesmek zorundadir: systemd
  # ExecStart/WorkingDirectory'yi exec aninda cozer, yani current
  # symlink'inin atomik degismesi KOSAN surece etki etmez. Restart
  # olmadan "yeni SPA / eski API" catallanmasi olusur.
  #
  # ASLA `set -e` altinda olmez: bu fonksiyon switch_release'DEN SONRA,
  # health'ten ONCE kosuyor; burada olmek otomatik geri donusu hic
  # calistirmadan yarim bir yayin birakirdi. Gercek kapi health()'tir.
  [[ -f "$API_UNIT" ]] || return 0
  if has_api; then
    sudo -n systemctl restart odds-api || {
      echo "UYARI: odds-api yeniden baslatilamadi" >&2
      systemctl --no-pager --lines=20 status odds-api >&2 || true; }
  else
    # v2 ONCESI release'e donuldu: surec silinmis/bayat kodla ayakta kalmasin.
    sudo -n systemctl stop odds-api || true
  fi
  return 0
}

verify_v2_config() {
  # YALNIZ deploy dalinda ve YALNIZ bayrak acikken cagirilir.
  # secure_shared_paths'in ICINE KONMAZ: o fonksiyon ROLLBACK dalinda da
  # kosuyor ve SystemExit `set -e` altinda ACIL CIKIS YOLUNU oldururdu —
  # ayni sinif hata 2026-08-01'de ONCEKI->PREVIOUS gocunde yasandi.
  # Degerler stdout'a ASLA yazilmaz, yalniz kural adlari.
  [[ -f "$V2_BAYRAK" ]] || return 0
  sudo -u "$SERVICE_USER" "$BOOTSTRAP_PY" - "$ROOT/.env" \
    "$ROOT/.streamlit/secrets.toml" <<'PY'
import sys
import tomllib
from pathlib import Path


def env_values(path):
    result = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        result[key.strip()] = value
    return result


env = env_values(sys.argv[1])
redir = env.get("PANEL_OIDC_REDIRECT_URI", "").strip()
if not redir.startswith("https://") or not redir.endswith("/api/auth/callback"):
    raise SystemExit("HATA: PANEL_OIDC_REDIRECT_URI https://.../api/auth/callback olmali")
if env.get("PANEL_COOKIE_SECURE", "1").strip() == "0":
    raise SystemExit("HATA: uretimde PANEL_COOKIE_SECURE=0 yasak")
sirr = env.get("PANEL_SESSION_SECRET", "").strip()
if len(sirr) < 32 or "CHANGE_ME" in sirr.upper():
    raise SystemExit("HATA: PANEL_SESSION_SECRET en az 32 karakter olmali")
try:
    auth = tomllib.loads(Path(sys.argv[2]).read_text(encoding="utf-8")).get("auth", {})
except OSError:
    auth = {}
if sirr == auth.get("cookie_secret"):
    raise SystemExit("HATA: v2 oturum sirri Streamlit cookie_secret'i ile AYNI olamaz")
PY
}

cleanup() {
  if [[ -n "$STAGING" && "$STAGING" == /tmp/odds-stage.* ]]; then
    rm -rf -- "$STAGING"
  fi
  if archive_path_ok "$ARCHIVE"; then
    rm -f -- "$ARCHIVE"
  fi
  if [[ -n "$VENV_TMP" && "$VENV_TMP" == "$VENV_ROOT"/.new-* && -d "$VENV_TMP" && ! -L "$VENV_TMP" ]]; then
    chmod -R u+w "$VENV_TMP" 2>/dev/null || true
    rm -rf -- "$VENV_TMP"
  fi
  if [[ -n "$REL_TMP" && "$REL_TMP" == "$RELEASES"/.new-* && -d "$REL_TMP" && ! -L "$REL_TMP" ]]; then
    chmod -R u+w "$REL_TMP" 2>/dev/null || true
    rm -rf -- "$REL_TMP"
  fi
  if [[ -n "$SWITCH_TMP" && "$SWITCH_TMP" == "$ROOT"/.current.* && -L "$SWITCH_TMP" ]]; then
    rm -f -- "$SWITCH_TMP"
  fi
}
trap cleanup EXIT

verify_cron_user() {
  # KRITIK ON KOSUL: secure_shared_paths data/ dizinini $SERVICE_USER:0700
  # yapiyor. Cron isleri baska bir kullaniciyla kosuyorsa daily ve
  # fetch-closing SESSIZCE oler — cikti yonlendirmesi bile acilamadigi icin
  # daily.log'a tek satir yazilmaz ve panel ayakta kaldigindan ariza gunlerce
  # fark edilmez. Bu yuzden chown'DAN ONCE, yuksek sesle durulur.
  local cron_file=/etc/cron.d/odds-simulator kullanici
  [[ -f "$cron_file" ]] || {
    echo "HATA: $cron_file yok — cron kullanicisi dogrulanamiyor." >&2
    echo "      deploy/cron/odds-simulator sablonunu kurun." >&2
    return 1; }
  # CR (Windows satir sonu) kapisi — 2026-09-03 canli kesintisi: root oturumu
  # dosyayi CRLF'li kopyadan kurdu, cron "bad minute ... this crontab file
  # will be ignored" deyip dosyayi TUMDEN yok saydi ve daily/fetch-closing
  # 13:14'ten 16:08'e kadar hic baslamadi. Asagidaki awk ayristirmasi CR'li
  # satirda da 'odds-panel' bulur, yani bu kontrol olmadan kapi CR'li dosyayi
  # TEMIZ sayardi. Kullanici kapisiyla ayni siddet: yuksek sesle dur.
  if [[ "$(tr -cd '\r' < "$cron_file" | wc -c)" -gt 0 ]]; then
    echo "HATA: $cron_file CR (Windows satir sonu) tasiyor — cron bu dosyayi TUMDEN yok sayar." >&2
    echo "      root ile temizleyin: sed -i 's/\r\$//' $cron_file" >&2
    return 1
  fi
  # cron.d bicimi iki turlu: '@daily KULLANICI komut' (kullanici 2. alan) ya da
  # '5 zaman alani + KULLANICI + komut' (6. alan). Ortam satirlari (VAR=deger)
  # elenir; yoksa 'MAILTO="a b c d e f"' 6. alandan sahte kullanici uretirdi.
  # Ucu de olculdu ve yanlis sonuc veriyordu (2026-08-01 denetimi).
  for kullanici in $(awk '
      /^[[:space:]]*#/ { next }
      /^[[:space:]]*[A-Za-z_][A-Za-z0-9_]*[[:space:]]*=/ { next }
      $1 ~ /^@/ { if (NF >= 3) print $2; next }
      NF >= 7 { print $6 }' "$cron_file" | sort -u); do
    # Cozulen deger gercekten bir kullanici mi? Degilse ayristirma hatasidir
    # ve "temiz" demek yerine YUKSEK SESLE durmak dogrudur.
    id -u "$kullanici" >/dev/null 2>&1 || {
      echo "HATA: $cron_file ayristirilamadi ('$kullanici' bir kullanici degil)." >&2
      return 1; }
    [[ "$kullanici" == "$SERVICE_USER" ]] && continue
    echo "HATA: cron isi '$kullanici' kullanicisiyla kosuyor, oysa $ROOT/data" >&2
    echo "      artik $SERVICE_USER:0700 olacak — daily/fetch-closing sessizce" >&2
    echo "      olurdu. deploy/cron/odds-simulator sablonunu kurun." >&2
    return 1
  done
}

secure_shared_paths() {
  [[ -x "$BOOTSTRAP_PY" ]] || {
    echo "HATA: bootstrap Python bulunamadi" >&2; return 1; }
  id "$SERVICE_USER" >/dev/null 2>&1 || {
    echo "HATA: girissiz $SERVICE_USER servis kullanicisi yok" >&2; return 1; }
  verify_cron_user || return 1
  [[ -f "$ROOT/.env" && ! -L "$ROOT/.env" ]] || {
    echo "HATA: $ROOT/.env normal dosya degil" >&2; return 1; }
  [[ -d "$ROOT/data" && ! -L "$ROOT/data" ]] || {
    echo "HATA: $ROOT/data normal dizin degil" >&2; return 1; }
  [[ -f "$ROOT/.streamlit/secrets.toml" && ! -L "$ROOT/.streamlit/secrets.toml" ]] || {
    echo "HATA: OIDC secrets.toml normal dosya degil" >&2; return 1; }
  # Uygulama sir dosyalarini okuyabilir ama degistiremez; yazma yetkisi yalniz
  # veri/audit dizinindedir.
  # ARGUMANSIZ sarmalayici: sudoers'a arguman kalibi yazmak zorunda kalmamak
  # icin. Argumanli kural (`find ... *`, `awk -F= *`) sudo'da tek fnmatch'e
  # dusuyor ve `-exec /bin/sh` / `BEGIN{system(...)}` ile PAROLASIZ ROOT
  # veriyordu (2026-08-01 denetim bulgusu).
  [[ -x /usr/local/sbin/odds-secure-paths ]] || {
    echo "HATA: /usr/local/sbin/odds-secure-paths kurulu degil" >&2
    echo "      deploy/bin/odds-secure-paths dosyasini kurun (bkz. deploy/SUNUCU_HAZIRLIK.md)" >&2
    return 1; }
  sudo /usr/local/sbin/odds-secure-paths >/dev/null
  [[ $(stat -c '%U:%G' "$ROOT/.env") == "root:$SERVICE_GROUP" ]] || return 1
  [[ $(stat -c '%U:%G' "$ROOT/data") == "$SERVICE_USER:$SERVICE_GROUP" ]] || return 1
  [[ $(stat -c '%U:%G' "$ROOT/.streamlit/secrets.toml") == "root:$SERVICE_GROUP" ]] || return 1
  [[ $(stat -c '%a' "$ROOT/.env") == 640 ]] || return 1
  [[ $(stat -c '%a' "$ROOT/data") == 700 ]] || return 1
  [[ $(stat -c '%a' "$ROOT/.streamlit/secrets.toml") == 640 ]] || return 1
  # Cron ve panel AYNI kullanicidir (verify_cron_user); yazabildigini OLC,
  # varsayma — is kilidi (joblock.LOCK_DIR) ve gunlukler de bu dizindedir.
  sudo -u "$SERVICE_USER" test -w "$ROOT/data" || {
    echo "HATA: $SERVICE_USER $ROOT/data icine yazamiyor" >&2; return 1; }

  # Yerel bypass'in veya ornek OIDC sirlarinin uretime tasinmasini engelle.
  # Degerler hicbir zaman stdout/stderr'e yazilmaz.
  sudo -u "$SERVICE_USER" "$BOOTSTRAP_PY" - "$ROOT/.env" \
    "$ROOT/.streamlit/secrets.toml" <<'PY'
import sys
import tomllib
from pathlib import Path


def env_values(path):
    result = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        result[key.strip()] = value
    return result


def valid_secret(value, minimum=1):
    text = str(value or "").strip()
    return len(text) >= minimum and "CHANGE_ME" not in text.upper()


env = env_values(sys.argv[1])
if env.get("PANEL_AUTH_MODE", "oidc").strip().lower() != "oidc":
    raise SystemExit("HATA: uretimde PANEL_AUTH_MODE tam olarak oidc olmali")
if env.get("PANEL_ALLOW_INSECURE_LOCAL", "0").strip() == "1":
    raise SystemExit("HATA: yerel kimlik bypass'i uretimde yasak")
if not valid_secret(env.get("PANEL_ADMIN_EMAILS")):
    raise SystemExit("HATA: PANEL_ADMIN_EMAILS bos olamaz")
if not valid_secret(env.get("AUDIT_LOG_HMAC_KEY"), 32):
    raise SystemExit("HATA: AUDIT_LOG_HMAC_KEY en az 32 bayt olmali")

secrets = tomllib.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
auth = secrets.get("auth", {})
provider_name = env.get("PANEL_OIDC_PROVIDER", "").strip()
provider = auth.get(provider_name, {}) if provider_name else auth
if not isinstance(provider, dict):
    raise SystemExit("HATA: OIDC saglayici ayari bulunamadi")
if not valid_secret(auth.get("cookie_secret"), 32):
    raise SystemExit("HATA: OIDC cookie_secret en az 32 bayt olmali")
if not str(auth.get("redirect_uri", "")).startswith("https://"):
    raise SystemExit("HATA: OIDC redirect_uri HTTPS olmali")
if not valid_secret(provider.get("client_id")) or not valid_secret(provider.get("client_secret")):
    raise SystemExit("HATA: OIDC istemci sirlari yapilandirilmamis")
if not str(provider.get("server_metadata_url", "")).startswith("https://"):
    raise SystemExit("HATA: OIDC metadata adresi HTTPS olmali")
PY
}

health() {
  # v2_modu=gevsek ROLLBACK yolundan gelir: acil cikis yolu ASLA v2'ye
  # baglanamaz (v2 oncesi bir surume donuste odds-api ve /v2 YOKTUR — bu
  # ariza degil TARIHTIR; kosulsuz olculseydi rollback kendini sagliksiz
  # ilan eder ve bozuk surume geri iterdi).
  local expected=$1 v2_modu=${2:-kati} code="" host="" tls_headers=""
  # TLS/baslik kanaryasinin uygulama yolu: v2'nin /api/saglik'i.
  local saglik_yolu=/api/saglik
  systemctl is-active --quiet caddy || return 1
  # Panelin TEK yuzu v2'dir: release v2 tasimiyorsa panel YOKTUR — gevsek
  # (rollback) modda bile bu bir arizadir.
  has_api || { echo "HATA: release panel_api.py tasimiyor — panel yok" >&2; return 1; }
  # v2 sureci restart'tan saniyeler sonra dinlemeye baslar (Type=simple
  # restart'i beklemez) — sabirla beklenir (10x3 sn). Beklenmezse asagidaki
  # TLS/baslik kanaryasi Caddy'den 502 alir: 2026-09-02'deki ilk
  # emekli-mod dagitiminda birebir yasandi (saglik dustu, otomatik rollback
  # da ayni anlik sebeple dustu; canli zaten saglikliydi).
  local api_hazir=""
  for _ in $(seq 1 10); do
    if ss -H -ltn | awk -v h="127.0.0.1:$API_PORT" '$4 == h {ok=1} END {exit !ok}' \
       && [[ $(curl --silent --connect-timeout 3 --max-time 8 \
                "http://127.0.0.1:$API_PORT/api/saglik" || true) == *'"ok":true'* ]]; then
      api_hazir=1; break
    fi
    sleep 3
  done
  [[ -n "$api_hazir" ]] || {
    echo "HATA: v2 API $API_PORT 30 sn icinde ayaga kalkmadi" >&2; return 1; }
  ss -H -ltn | awk '$4 ~ /(^|:)443$/ {ok=1} END {exit !ok}' || return 1
  # Proxy'nin yalniz port acmasi yetmez: gercek hostname/SNI, sertifika
  # dogrulamasi, uygulama health yolu ve zorunlu guvenlik basliklari sinanir.
  [[ -f /etc/odds-panel.env && ! -L /etc/odds-panel.env ]] || return 1
  [[ -x /usr/local/sbin/odds-panel-host ]] || {
    echo "HATA: /usr/local/sbin/odds-panel-host kurulu degil" >&2; return 1; }
  host=$(sudo /usr/local/sbin/odds-panel-host | tr -d '\r\n')
  [[ "$host" =~ ^[A-Za-z0-9][A-Za-z0-9.-]+$ ]] || return 1
  tls_headers=$(mktemp /tmp/odds-health-headers.XXXXXXXX)
  if ! curl --fail --silent --show-error --output /dev/null --dump-header "$tls_headers" \
      --resolve "$host:443:127.0.0.1" "https://$host$saglik_yolu"; then
    rm -f -- "$tls_headers"
    return 1
  fi
  grep -Eiq '^Strict-Transport-Security:[[:space:]]*max-age=' "$tls_headers" || {
    rm -f -- "$tls_headers"; return 1; }
  grep -Eiq '^X-Content-Type-Options:[[:space:]]*nosniff' "$tls_headers" || {
    rm -f -- "$tls_headers"; return 1; }
  rm -f -- "$tls_headers"
  [[ $(active_release) == "$expected" ]] || return 1
  # Uygulamanin VARSAYILAN DB yolu current/data bagi uzerinden gecer;
  # kanarya --db ile gercek yolu aldigindan bu bagin kopuklugunu goremez
  # (2026-08-08 bulgusu: release/data gercek bos dizin kalmisti, panel
  # tarayicida "unable to open database file" verdi, saglik YESILDI).
  [[ $(readlink "$ROOT/current/data" 2>/dev/null) == ../../data ]] || return 1
  # Kanarya: v2 API (readiness_check.py — TestClient, gecici klon DB).
  sudo -u "$SERVICE_USER" env PYTHONDONTWRITEBYTECODE=1 "$ROOT/current/venv/bin/python" \
    "$ROOT/current/scripts/readiness_check.py" --db "$ROOT/data/odds_sim.db" || return 1

  # --- panel v2 (ADR-001) — UC KOSUL BIRDEN --------------------------------
  # bayrak acik + KATI mod + release gercekten v2 tasiyor. Ucu de saglanmadan
  # tek bir v2 olcumu bile kosmaz; rollback 'gevsek' cagirdigi icin acil
  # cikis yolu v2'den tumden bagimsizdir.
  if [[ -f "$V2_BAYRAK" && "$v2_modu" == kati ]] && has_api; then
    local v2_js="" govde="" ic="" api_ss=""
    has_spa || {
      echo "HATA: release panel_api.py tasiyor ama webui/dist YOK" >&2; return 1; }
    systemctl is-active --quiet odds-api || {
      echo "HATA: odds-api aktif degil" >&2; return 1; }
    [[ $(systemctl show odds-api --property=User --value) == "$SERVICE_USER" ]] || return 1
    [[ $(systemctl show odds-api --property=NoNewPrivileges --value) == yes ]] || return 1
    # Sabirli kalip: Type=simple restart'i beklemez.
    for _ in $(seq 1 10); do
      if ss -H -ltn | awk -v h="127.0.0.1:$API_PORT" '$4 == h {ok=1} END {exit !ok}'; then
        api_ss=1; break
      fi
      sleep 3
    done
    [[ -n "$api_ss" ]] || { echo "HATA: v2 API $API_PORT dinlemiyor" >&2; return 1; }
    ic=""
    for _ in $(seq 1 10); do
      ic=$(curl --silent --connect-timeout 3 --max-time 8 \
        "http://127.0.0.1:$API_PORT/api/saglik" || true)
      [[ "$ic" == *'"ok":true'* ]] && break
      sleep 3
    done
    # /api/saglik DB'ye dokunur; 200 gelmemesi "acilamadi" demektir.
    [[ "$ic" == *'"ok":true'* ]] || {
      echo "HATA: v2 /api/saglik saglikli degil (DB acilamiyor olabilir): $ic" >&2
      return 1; }
    # Restart'in GERCEKTEN oldugunun tek kaniti: surec kendi release'ini
    # bildirir ve beklenenle birebir tutmalidir.
    [[ "$ic" == *"\"surum\":\"$expected\""* ]] || {
      echo "HATA: odds-api ESKI release'i kosuyor (restart edilmedi mi?): $ic" >&2
      return 1; }
    [[ "$ic" == *'"oturum_siri":"env"'* ]] || {
      echo "HATA: v2 oturum sirri .env'den gelmiyor (oturumlar her restart'ta duser): $ic" >&2
      return 1; }
    # FAIL-CLOSED KANITI: oturumsuz VERI ucu ASLA 200 olamaz. Uretimde
    # PANEL_ADMIN_EMAILS dolu (secure_shared_paths olcuyor) -> TAM OLARAK 401.
    # 503 gorulmesi yapilandirmanin servise ulasmadigini soyler ve DURDURUR.
    # --fail YOK: 401 burada BEKLENEN cevaptir.
    code=$(curl --silent --connect-timeout 3 --max-time 5 --output /dev/null \
      --write-out '%{http_code}' "http://127.0.0.1:$API_PORT/api/ligler" || true)
    [[ "$code" == 401 ]] || {
      echo "HATA: oturumsuz /api/ligler $code dondu (401 bekleniyordu)" >&2; return 1; }
    # Caddy yol dagitimi: /api -> 8502
    curl --fail --silent --show-error --connect-timeout 3 --max-time 8 \
      --output /dev/null --resolve "$host:443:127.0.0.1" "https://$host/api/saglik" || {
      echo "HATA: Caddy /api yonlendirmesi calismiyor" >&2; return 1; }
    # Caddy /v2 -> statik dist. DURUM KODU YETMEZ: yonlendirme sirasi
    # yanlissa /v2/ baska bir handle'a duser; durum kodu tek basina kanit degil.
    # Bu yuzden release'in KENDI index.html'indeki varlik adi aranir.
    v2_js=$(sed -n 's/.*src="\(\/v2\/assets\/[^"]*\.js\)".*/\1/p' \
      "$ROOT/current/webui/dist/index.html" | head -1)
    [[ -n "$v2_js" ]] || { echo "HATA: index.html varlik referansi yok" >&2; return 1; }
    govde=$(curl --fail --silent --show-error --connect-timeout 3 --max-time 8 \
      --resolve "$host:443:127.0.0.1" "https://$host/v2/" || true)
    [[ "$govde" == *"$v2_js"* ]] || {
      echo "HATA: /v2/ v2 kabugu DEGIL (Caddy sirasi/koku yanlis olabilir)" >&2
      return 1; }
    # SPA derin baglanti: ?lig=&mac= adres sozlesmesi bunun uzerinde durur.
    govde=$(curl --fail --silent --show-error --connect-timeout 3 --max-time 8 \
      --resolve "$host:443:127.0.0.1" "https://$host/v2/derin/yol" || true)
    [[ "$govde" == *"$v2_js"* ]] || {
      echo "HATA: /v2 derin baglanti index.html'e dusmuyor" >&2; return 1; }
    # v1 (Streamlit) 2026-09-02'de emekliye ayrildi: kapali oldugu OLCULUR.
    # Caddy'ye v1 yolu geri sokulursa (eski Streamlit portuna vekalet)
    # 502/200/302 gelir — yalniz sablonun catch-all 404'u kabul edilir.
    local yol=""
    for yol in /v1/ /auth/login /_stcore/health; do
      code=$(curl --silent --connect-timeout 3 --max-time 8 --output /dev/null \
        --write-out '%{http_code}' --resolve "$host:443:127.0.0.1" \
        "https://$host$yol" || true)
      [[ "$code" == 404 ]] || {
        echo "HATA: v1 yolu $yol $code dondu (Caddy sablonu v1'e vekalet ediyor?)" >&2
        return 1; }
    done
  fi
}

ensure_runtime_venv() {
  local requirements=$1 requirements_sha=$2 target
  [[ "$requirements_sha" =~ ^[0-9a-f]{64}$ ]] || return 1
  target="$VENV_ROOT/$requirements_sha"
  mkdir -p "$VENV_ROOT"
  chmod 755 "$VENV_ROOT"

  if [[ -e "$target" ]]; then
    [[ -d "$target" && ! -L "$target" ]] || {
      echo "HATA: runtime venv normal dizin degil" >&2; return 1; }
    [[ -f "$target/.requirements_sha256" ]] || {
      echo "HATA: mevcut runtime venv kimliksiz" >&2; return 1; }
    [[ $(tr -d '\r\n' < "$target/.requirements_sha256") == "$requirements_sha" ]] || {
      echo "HATA: runtime venv kilit kimligi uyusmuyor" >&2; return 1; }
    # -type filtresi ZORUNLU (release denetimiyle ayni kalip): venv'in kendi
    # symlink'leri (lib64->lib, bin/python->python3) Linux'ta daima 777
    # gorunur ve filtresiz kontrol onlari "degistirilebilir" sayardi —
    # requirements.lock'u degistirmeyen HER ikinci dagitim kalici olarak
    # duserdi. Symlink izin bitleri Linux'ta anlamsizdir; hedefin bitleri
    # zaten -type f/d dalinda olculur, guvenlik kaybi yok.
    if find "$target" -xdev \( -type f -o -type d \) -perm /222 -print -quit | grep -q .; then
      echo "HATA: mevcut runtime venv degistirilebilir durumda" >&2
      return 1
    fi
  else
    "$BOOTSTRAP_PY" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)' || {
      echo "HATA: bootstrap Python tam olarak 3.12 olmali" >&2; return 1; }
    VENV_TMP=$(mktemp -d "$VENV_ROOT/.new-${requirements_sha}.XXXXXXXX")
    "$BOOTSTRAP_PY" -m venv "$VENV_TMP"
    "$VENV_TMP/bin/python" -m pip install --disable-pip-version-check \
      --no-input -r "$requirements"
    "$VENV_TMP/bin/python" -m pip check
    printf '%s\n' "$requirements_sha" > "$VENV_TMP/.requirements_sha256"
    chmod -R u=rwX,go=rX "$VENV_TMP"
    chmod 444 "$VENV_TMP/.requirements_sha256"
    chmod -R a-w "$VENV_TMP"
    mv "$VENV_TMP" "$target"
    VENV_TMP=""
  fi

  "$target/bin/python" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)' || {
    echo "HATA: runtime venv Python surumu 3.12 degil" >&2; return 1; }
  "$target/bin/python" -m pip check
  VENV="$target"
}

switch_release() {
  local release_id=$1 target
  target=$(release_path "$release_id")
  [[ -d "$target" ]] || { echo "HATA: release yok: $release_id" >&2; return 1; }
  SWITCH_TMP="$ROOT/.current.${release_id}.$$"
  [[ ! -e "$SWITCH_TMP" && ! -L "$SWITCH_TMP" ]] || {
    echo "HATA: gecici current bagi zaten var" >&2; return 1; }
  ln -s "releases/$release_id" "$SWITCH_TMP"
  mv -T "$SWITCH_TMP" "$ROOT/current"
  SWITCH_TMP=""
}

rollback_to() {
  local target=$1 reason=$2
  release_id_ok "$target" || { echo "HATA: gecersiz rollback kimligi" >&2; return 1; }
  echo "$reason - $target surumune geri donuluyor..."
  switch_release "$target"
  restart_api
  # 'gevsek': acil cikis yolu v2'ye BAGLANMAZ (bkz. health()).
  health "$target" gevsek
}

[[ "$MOD" == deploy || "$MOD" == rollback ]] || {
  echo "HATA: mod deploy veya rollback olmali" >&2; exit 2; }
exec 9>"$ROOT/.deploy.lock"
chmod 600 "$ROOT/.deploy.lock"
flock -n 9 || { echo "HATA: baska bir deploy/rollback calisiyor" >&2; exit 1; }

if [[ "$MOD" == rollback ]]; then
  migrate_previous_marker
  [[ -f "$ROOT/PREVIOUS" ]] || {
    echo "HATA: geri donulecek surum isaretcisi yok ($ROOT/PREVIOUS)" >&2; exit 1; }
  secure_shared_paths
  TARGET=$(tr -d '\r\n' < "$ROOT/PREVIOUS")
  CURRENT=$(active_release)
  release_id_ok "$TARGET" || { echo "HATA: PREVIOUS gecersiz" >&2; exit 1; }
  release_id_ok "$CURRENT" || { echo "HATA: aktif surum gecersiz" >&2; exit 1; }
  [[ "$TARGET" != "$CURRENT" ]] || { echo "PREVIOUS zaten aktif ($TARGET)"; exit 0; }
  switch_release "$TARGET"
  printf '%s\n' "$CURRENT" > "$ROOT/PREVIOUS"
  chmod 600 "$ROOT/PREVIOUS"
  restart_api
  if health "$TARGET" gevsek; then
    echo "ROLLBACK OK ($TARGET)"
  else
    rollback_to "$CURRENT" "rollback sagliksiz cikti"
    exit 1
  fi
  exit 0
fi

archive_path_ok "$ARCHIVE" || { echo "HATA: gecersiz gecici artefakt yolu" >&2; exit 2; }
[[ "$EXPECTED_SHA" =~ ^[0-9a-f]{64}$ ]] || { echo "HATA: gecersiz SHA-256" >&2; exit 2; }
[[ "$EXPECTED_COMMIT" =~ ^[0-9a-f]{40}$ ]] || { echo "HATA: gecersiz commit" >&2; exit 2; }
[[ -f "$ARCHIVE" && ! -L "$ARCHIVE" ]] || { echo "HATA: artefakt normal dosya degil" >&2; exit 1; }
[[ $(stat -c '%U' "$ARCHIVE") == "$(id -un)" ]] || { echo "HATA: artefakt sahibi yanlis" >&2; exit 1; }
[[ $(sha256sum "$ARCHIVE" | awk '{print $1}') == "$EXPECTED_SHA" ]] || {
  echo "HATA: artefakt SHA-256 uyusmuyor" >&2; exit 1; }

migrate_previous_marker
secure_shared_paths
# YALNIZ deploy dalinda: rollback dalina (satir ~510) BILEREK eklenmez.
verify_v2_config
mkdir -p "$RELEASES"
# Servis aktif symlink uzerinden release'e ulasabilir; dizin listesini ise
# yalniz sahibi okuyabilir.
chmod 711 "$RELEASES"
STAGING=$(mktemp -d /tmp/odds-stage.XXXXXXXXXX)

# Arsiv isim/tur/boyutlarini acmadan once dogrula; symlink, hardlink, device,
# mutlak yol ve '..' girdileri kabul edilmez. Dosyalar tek tek guvenli hedefe yazilir.
"$BOOTSTRAP_PY" - "$ARCHIVE" "$STAGING" <<'PY'
import os
import shutil
import sys
import tarfile
from pathlib import Path, PurePosixPath

archive, destination = sys.argv[1:]
root = Path(destination).resolve()
total = 0
with tarfile.open(archive, "r:gz") as tar:
    members = tar.getmembers()
    if not members or len(members) > 5000:
        raise SystemExit("HATA: artefakt uye sayisi gecersiz")
    for member in members:
        name = PurePosixPath(member.name)
        if name.is_absolute() or ".." in name.parts or "\\" in member.name:
            raise SystemExit(f"HATA: guvensiz arsiv yolu: {member.name!r}")
        if not (member.isfile() or member.isdir()):
            raise SystemExit(f"HATA: arsivde yasakli uye turu: {member.name!r}")
        if member.size > 50 * 1024 * 1024:
            raise SystemExit(f"HATA: dosya cok buyuk: {member.name!r}")
        total += member.size
    if total > 300 * 1024 * 1024:
        raise SystemExit("HATA: acilmis artefakt boyut sinirini asiyor")
    for member in members:
        target = (root / member.name).resolve()
        if target != root and root not in target.parents:
            raise SystemExit("HATA: arsiv hedef disina cikiyor")
        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        source = tar.extractfile(member)
        if source is None:
            raise SystemExit("HATA: arsiv dosyasi okunamadi")
        with source, target.open("xb") as output:
            shutil.copyfileobj(source, output)
        os.chmod(target, 0o600)
PY

# Manifest tum normal dosyalari eksiksiz baglar; ekstra veya eksik dosya reddedilir.
"$BOOTSTRAP_PY" - "$STAGING" <<'PY'
import hashlib
import re
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
manifest_path = root / "ARTIFACT_MANIFEST.sha256"
expected = {}
for line in manifest_path.read_text(encoding="utf-8").splitlines():
    match = re.fullmatch(r"([0-9a-f]{64})  ([^\r\n\\]+)", line)
    if not match or match.group(2) in expected:
        raise SystemExit("HATA: bozuk veya yinelenen manifest girdisi")
    expected[match.group(2)] = match.group(1)
actual = {}
for path in root.rglob("*"):
    if path.is_symlink():
        raise SystemExit("HATA: staging symlink iceriyor")
    if not path.is_file() or path == manifest_path:
        continue
    name = path.relative_to(root).as_posix()
    actual[name] = hashlib.sha256(path.read_bytes()).hexdigest()
if actual != expected:
    raise SystemExit("HATA: artefakt manifesti icerikle uyusmuyor")
PY

COMMIT=$(tr -d '\r\n' < "$STAGING/RELEASE")
[[ "$COMMIT" == "$EXPECTED_COMMIT" ]] || { echo "HATA: RELEASE commit uyusmuyor" >&2; exit 1; }
DEPLOYMENT_ID="$COMMIT-${EXPECTED_SHA:0:16}"
release_id_ok "$DEPLOYMENT_ID" || { echo "HATA: deployment kimligi gecersiz" >&2; exit 1; }
REQUIREMENTS_SHA=$(sha256sum "$STAGING/requirements.lock" | awk '{print $1}')
ensure_runtime_venv "$STAGING/requirements.lock" "$REQUIREMENTS_SHA"

echo "STAGING testleri kosuyor ($DEPLOYMENT_ID)..."
chmod -R u=rwX,go=rX "$STAGING"
(
  cd "$STAGING"
  # Cikti DOSYAYA yazilir: `| tail -1` ozeti gosterip GERI IZI yutuyordu —
  # 2026-08-08 dagitiminda staging "1 failed" dedi ve hangi test oldugu
  # hicbir yerde gorunmedi (teshis icin dort ayri koşum gerekti). Basari
  # durumunda yine tek satir ozet basilir; basarisizlikta son 40 satir
  # (kirilan testin adi + geri izi) stderr'e dokulur ve dagitim durur.
  if PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" -m pytest tests -q \
       --tb=short -p no:cacheprovider > "$STAGING/.pytest.log" 2>&1; then
    tail -1 "$STAGING/.pytest.log"
  else
    echo "HATA: staging testleri basarisiz — son 40 satir:" >&2
    tail -40 "$STAGING/.pytest.log" >&2
    exit 1
  fi
  # Tedarik zinciri kapisi (3. tur DEP-01): dagitilan kilit OSV'den gecmeden
  # yayina cikamaz — "deploy OSV kosar" iddiasi artik kodla destekli.
  # Ag hatasi dagitimi keser (fail-closed); acil asim bilincli karardir.
  PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" scripts/osv_scan.py requirements.lock
  # Staging kanaryasi: v2 API kanaryasi (staging venv'i + canli DB klonu).
  sudo -u "$SERVICE_USER" env PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" \
    scripts/readiness_check.py --db "$ROOT/data/odds_sim.db"
)

REL=$(release_path "$DEPLOYMENT_ID")
if [[ -e "$REL" ]]; then
  [[ -f "$REL/.artifact_sha256" ]] || { echo "HATA: mevcut release dogrulanamiyor" >&2; exit 1; }
  [[ $(cat "$REL/.artifact_sha256") == "$EXPECTED_SHA" ]] || {
    echo "HATA: ayni release kimligi farkli icerige bagli" >&2; exit 1; }
  [[ $(readlink "$REL/data") == ../../data ]] || { echo "HATA: release data bagi gecersiz" >&2; exit 1; }
  [[ $(readlink "$REL/venv") == "../../venvs/$REQUIREMENTS_SHA" ]] || {
    echo "HATA: release runtime bagi gecersiz" >&2; exit 1; }
  [[ $(readlink "$REL/.env") == ../../.env ]] || { echo "HATA: release env bagi gecersiz" >&2; exit 1; }
  [[ $(readlink "$REL/.streamlit/secrets.toml") == ../../../.streamlit/secrets.toml ]] || {
    echo "HATA: release OIDC sir bagi gecersiz" >&2; exit 1; }
  if find "$REL" -xdev \( -type f -o -type d \) -perm /222 -print -quit | grep -q .; then
    echo "HATA: mevcut release degistirilebilir durumda" >&2
    exit 1
  fi
  # -type filtresi izin denetimini dogru yapar ama symlink'lerin VARLIGINI da
  # kapsam disina cikardi: yukarida yalniz DORT bilinen bag readlink ile
  # kontrol ediliyor, besinci bir bag hicbir kapiya takilmazdi ve
  # `$REL/scripts` gibi bir bagin takas edilmesi fiilen KOD CALISTIRIR
  # (deploy_uzak.sh release'ten readiness_check.py kosuyor). Bag kumesi
  # BEKLENEN listeyle birebir eslesmeli (2026-08-01 denetimi).
  beklenen_baglar=$(printf '%s\n' .env .streamlit/secrets.toml data venv | sort)
  # -P (varsayilan) symlink'i IZLEMEZ, dolayisiyla venv/data agacinin ICINE
  # inilmez ve prune gerekmez; yalniz baglarin KENDILERI listelenir.
  mevcut_baglar=$(find "$REL" -xdev -type l -printf '%P\n' | sort)
  if [[ "$mevcut_baglar" != "$beklenen_baglar" ]]; then
    echo "HATA: release symlink kumesi beklenenden farkli" >&2
    echo "  beklenen: $(echo "$beklenen_baglar" | tr '\n' ' ')" >&2
    echo "  mevcut:   $(echo "$mevcut_baglar" | tr '\n' ' ')" >&2
    exit 1
  fi
else
  REL_TMP="$RELEASES/.new-$DEPLOYMENT_ID"
  [[ ! -e "$REL_TMP" ]] || { echo "HATA: artik gecici release dizini var" >&2; exit 1; }
  mkdir "$REL_TMP"
  rsync -a --chmod=Du=rwx,Dgo=rx,Fu=rw,Fgo=r "$STAGING/" "$REL_TMP/"
  # Staging kosumu (pytest/kanarya) bos bir data/ birakabiliyor (db.connect
  # mkdir'i). `ln -s` hedef dizinken bagi onun ICINE koyar — 2026-08-08 canli
  # bulgusu: release/data gercek bos dizin kaldi, uygulama varsayilan yolla
  # DB'yi acamadi; kanarya --db ile gercek yolu aldigindan GORMEDI. Artefakt
  # data/ icermez, kalinti guvenle silinir. -T hedefi asla dizin olarak
  # yorumlamaz: catisma olursa sessizce ic ice gecmek yerine YUKSEK SESLE
  # duser.
  rm -rf "$REL_TMP/data"
  ln -sT ../../data "$REL_TMP/data"
  ln -sT "../../venvs/$REQUIREMENTS_SHA" "$REL_TMP/venv"
  ln -sT ../../.env "$REL_TMP/.env"
  ln -sT ../../../.streamlit/secrets.toml "$REL_TMP/.streamlit/secrets.toml"
  printf '%s\n' "$EXPECTED_SHA" > "$REL_TMP/.artifact_sha256"
  printf '%s\n' "$DEPLOYMENT_ID" > "$REL_TMP/DEPLOYMENT_ID"
  chmod 444 "$REL_TMP/.artifact_sha256" "$REL_TMP/DEPLOYMENT_ID"
  chmod -R a-w "$REL_TMP"
  # Kurulum dali eskiden HIC bag dogrulamiyordu (denetim yalniz
  # mevcut-release dalindaydi) — ayni bulgunun ikinci yarisi. Yeni release,
  # mevcut-release denetimiyle AYNI kume kosulundan gecmeden yayina cikamaz.
  yeni_baglar=$(find "$REL_TMP" -xdev -type l -printf '%P\n' | sort)
  kurulum_beklenen=$(printf '%s\n' .env .streamlit/secrets.toml data venv | sort)
  if [[ "$yeni_baglar" != "$kurulum_beklenen" ]]; then
    echo "HATA: yeni release symlink kumesi beklenenden farkli" >&2
    echo "  beklenen: $(echo "$kurulum_beklenen" | tr '\n' ' ')" >&2
    echo "  mevcut:   $(echo "$yeni_baglar" | tr '\n' ' ')" >&2
    exit 1
  fi
  [[ $(readlink "$REL_TMP/data") == ../../data ]] || {
    echo "HATA: yeni release data bagi gecersiz" >&2; exit 1; }
  mv "$REL_TMP" "$REL"
  REL_TMP=""
fi

# Tam kanarya release icindeki gercek data/.env symlinkleriyle, servis
# kullanicisi olarak calisir; bozuk import/uc yayin degisiminden once durur.
sudo -u "$SERVICE_USER" env PYTHONDONTWRITEBYTECODE=1 "$REL/venv/bin/python" \
  "$REL/scripts/readiness_check.py" --db "$ROOT/data/odds_sim.db"

PREVIOUS=$(active_release)
release_id_ok "$PREVIOUS" || { echo "HATA: aktif release kimligi gecersiz" >&2; exit 1; }
printf '%s\n' "$PREVIOUS" > "$ROOT/PREVIOUS"
chmod 600 "$ROOT/PREVIOUS"
switch_release "$DEPLOYMENT_ID"
restart_api
if health "$DEPLOYMENT_ID"; then
  echo "SAGLIK OK: servis + TLS proxy/basliklar + uygulama kanaryasi + DB salt-okuma"
else
  rollback_to "$PREVIOUS" "saglik kontrolu BASARISIZ"
  exit 1
fi

# En yeni bes release tutulur. Silme yalniz dogrulanmis release kimliklerinde,
# releases kokunun tam altinda ve aktif/onceki hedefler haricinde yapilir.
#
# BUDAMA ASLA DAGITIMI DUSURMEZ (2026-08-15, canlida yasandi). Release agaci
# bilerek salt-okur yapiliyor (yukarida `chmod -R a-w`) ve silmeden once
# `chmod -R u+w` ile geri aciliyor; ama SERVIS KULLANICISININ (odds-panel)
# yazdigi `__pycache__/*.pyc` dosyalari deploy'a ait DEGIL, dolayisiyla
# chmod "Operation not permitted" verir. `set -e` altinda bu, saglik
# kontrolunden GECMIS ve `current`i ZATEN cevirmis bir dagitimi exit 1 ile
# "BASARISIZ" gosteriyordu — operatorun saglam bir surumu geri almasina
# davetiye. Ev islerinin dagitim sonucunu belirlemesi yanlistir: budanamayan
# eski release yer kaplar, zarar vermez.
prune_release() {
  local hedef=$1
  chmod -R u+w "$hedef" 2>/dev/null || true
  rm -rf -- "$hedef" 2>/dev/null || true
  [[ -e "$hedef" ]] && return 1
  return 0
}

CURRENT=$(active_release)
mapfile -t OLD < <(find "$RELEASES" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %f\n' \
  | sort -nr | awk 'NR>5 {print $2}')
for candidate in "${OLD[@]}"; do
  release_id_ok "$candidate" || continue
  [[ "$candidate" == "$CURRENT" || "$candidate" == "$PREVIOUS" ]] && continue
  target=$(release_path "$candidate")
  if [[ -d "$target" && ! -L "$target" ]]; then
    if prune_release "$target"; then
      echo "BUDANDI: $candidate"
    else
      # Sessiz kalmaz: her dagitimda tekrarlar ve release'ler birikir.
      echo "UYARI: $candidate budanamadi (servis kullanicisinin yazdigi" \
           "dosyalar deploy tarafindan silinemiyor). DAGITIM ETKILENMEDI;" \
           "temizlik root ile yapilir." >&2
    fi
  fi
done
echo "SUNUCU GUNCELLENDI $DEPLOYMENT_ID"
