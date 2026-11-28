#!/usr/bin/env bash
# Caddy YOL DAGILIMI davranis testi — izole ornekte, uretime dokunmadan.
#
# NEDEN VAR: `caddy validate` yalnız SOZDIZIMINI dogrular. Bu projede iki
# kez ölçüldü ki asıl hatalar DAVRANISTA:
#   * 2026-08-10: 'route' olmadan VPN duvari olu koda donuyordu — negatif
#     kontrolde izin listesi disindaki istemci 403 yerine 200 aliyordu ve
#     `caddy validate` "Valid configuration" diyordu.
#   * 2026-08-12: kok yolu v2'ye cevrilince Streamlit'in giris donusu
#     ('/' adresine) v2'ye dusuyordu; ancak gercek istek atilarak gorulur.
#   * 2026-09-02: v1 (Streamlit) emekliye ayrildi; v1 yollari (/v1/*,
#     /auth/*, /oauth2callback*, /_stcore/*, /static/*) artik ACIK 404'tur.
#     Caddy'nin ortulu bos-200'u dagitim saglik kapisinin "v1 kapali mi"
#     olcumunu kor birakirdi — bu yuzden catch-all `respond 404`.
#
# tests/test_deploy_artifact.py gercek sablonun METNINI kilitler (duvarin
# route icinde olmasi, 8501'e giden yol olmamasi, redir @kok, catch-all 404).
# BU BETIK ise DAVRANISI olcer: 302 hedefleri, 404'ler, sorgu dizesinin
# korunmasi. Iki katman birlikte kullanilir; biri otekinin yerine gecmez.
#
# ################ URETIMI DURDURMA TUZAGI ################
# `caddy stop` VARSAYILAN admin ucuna (localhost:2019) gider ve SISTEM
# Caddy'sini durdurur — 2026-08-10'da panel 3 dakika kapandi. Bu betik
# izole ornegi KENDI admin uctan (localhost:2029) baslatir ve PID ile
# TERM'ler. `caddy stop` ASLA cagirilmaz.
# #########################################################
#
# Kullanim (sunucuda ya da caddy kurulu herhangi bir makinede):
#   bash deploy/bin/caddy_yol_testi.sh
# Cikis kodu: 0 = tum yollar beklendigi gibi.
set -uo pipefail

PORT=${PORT:-8899}
CONF=$(mktemp /tmp/caddy_yol_testi.XXXXXX.caddyfile)

# Arka uclar STUB'dir: amac YOL DAGILIMINI olcmek, FastAPI'yi degil. Yapi
# (route + direktif sirasi + matcher'lar) uretim sablonuyla AYNI
# tutulmalidir — sablon degisince buraya da yansitilir ve fark
# test_deploy_artifact'in metin kilidiyle yakalanir.
cat > "$CONF" <<CADDY
{
    admin localhost:2029
    auto_https off
}

http://:${PORT} {
    @outside_vpn not remote_ip 10.0.0.0/24 127.0.0.0/8 ::1

    route {
        respond @outside_vpn 403

        redir /v2 /v2/ 301

        handle /api/* {
            respond "API" 200
        }

        handle /v2/* {
            respond "SPA" 200
        }

        @kok expression {http.request.uri.path} == '/'
        redir @kok /v2/ 302

        handle {
            respond 404
        }
    }
}
CADDY

caddy validate --config "$CONF" --adapter caddyfile >/dev/null || {
  echo "VALIDATE DUSTU"; rm -f "$CONF"; exit 1; }

caddy run --config "$CONF" --adapter caddyfile >/dev/null 2>&1 &
PID=$!
trap 'kill -TERM "$PID" 2>/dev/null; rm -f "$CONF" /tmp/cyt_govde' EXIT
sleep 2

HATA=0
bekle() {
  local yol="$1" desen="$2" out kod hedef govde
  out=$(curl -s -o /tmp/cyt_govde -w "%{http_code} %{redirect_url}" \
        "http://127.0.0.1:${PORT}${yol}")
  kod="${out%% *}"; hedef="${out#* }"
  govde=$(head -c 60 /tmp/cyt_govde)
  if [[ "$kod $hedef $govde" == *"$desen"* ]]; then
    printf "  OK   %-26s %s %s %s\n" "$yol" "$kod" "$hedef" "$govde"
  else
    printf "  HATA %-26s %s %s %s   (beklenen: %s)\n" \
           "$yol" "$kod" "$hedef" "$govde" "$desen"
    HATA=1
  fi
}

echo "--- YOL DAGILIMI ---"
bekle "/"                        "302"            # kok -> v2
bekle "/?sayfa=Ozet"             "302"            # sorgulu kok DA v2 (bilincli)
bekle "/v2/"                     "SPA"
bekle "/v2"                      "301"
bekle "/v2/?lig=E0&mac=1"        "SPA"            # SPA derin baglanti
bekle "/api/ozet"                "API"
bekle "/v1/"                     "404"            # v1 emekli
bekle "/v1"                      "404"
bekle "/auth/login"              "404"
bekle "/oauth2callback"          "404"
bekle "/_stcore/health"          "404"            # eski v1 saglik yolu
bekle "/static/x.js"             "404"

if (( HATA )); then
  echo "--- EN AZ BIR YOL BEKLENDIGI GIBI DEGIL ---"
  exit 1
fi
echo "--- TUM YOLLAR OK (izole ornek PID ile durduruldu) ---"
