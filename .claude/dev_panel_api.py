"""Panel v2'yi YEREL doğrulama için ayağa kaldırır (geliştirme aracı).

NEDEN `.claude/` ALTINDA: bu bir geliştirme kolaylığı, üretim kodu değil.
`.claude` dağıtım artefaktının `DENIED_PARTS` listesindedir
(scripts/build_deploy_artifact.py), yani dosya repoda durur ama sunucuya
HİÇBİR koşulda gitmez. Bir dönem bu betik oturuma özel scratchpad
dizinindeydi ve `.claude/launch.json` oraya işaret ediyordu — dizin
silinince yerel önizleme sessizce kırılıyordu.

KULLANIM: Browser panelinden `preview_start {name: "panel-v2"}` ya da

    python .claude/dev_panel_api.py

Sonra http://127.0.0.1:8502/v2/index.html?sayfa=ozet

PORT: `launch.json` autoPort ile koşar — 8502 doluysa (aynı depoda ikinci
bir oturum önizleme kaldırmışsa) harness serbest bir port atar ve adresi
`preview_start` çıktısında bildirir. Elle koşumda 8502 kalır.

DİKKAT: uvicorn reload YOK — `odds_sim/*.py` değişince sunucu yeniden
başlatılmalı; SPA değişikliği için `cd webui && npx vite build` şart
(sayfa dist'ten servis edilir).

KİMLİK DOĞRULAMA KAPALI ve çerez güvenliği gevşek — YALNIZ 127.0.0.1
geliştirme koşumu içindir. Üretimde bu bayraklar yok: dış duvar VPN + TLS,
kimlik Google OIDC (odds_sim/panel_auth.py).

VERİ: yerel `data/odds_sim.db` bayattır (canlı veritabanı sunucudadır ve
deploy onu göndermez). Görsel/yerleşim doğrulaması için yeterli; DOLU tablo
gerektiren kontroller VPN'den canlı panele bakılarak yapılır.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[1]

os.environ.setdefault("PANEL_AUTH_MODE", "disabled")
os.environ.setdefault("PANEL_ALLOW_INSECURE_LOCAL", "1")
os.environ.setdefault("PANEL_COOKIE_SECURE", "0")
os.environ.setdefault("ODDS_DB_PATH", str(KOK / "data" / "odds_sim.db"))
# PORT: harness "autoPort" ile serbest bir port atar (ayni depoda IKI
# oturum ayni anda onizleme kaldirabilsin diye). Elle koslulunca 8502.
os.environ.setdefault("PANEL_API_PORT", os.environ.get("PORT", "8502"))

sys.path.insert(0, str(KOK))
os.chdir(KOK)

from odds_sim.panel_api import main  # noqa: E402

main()
