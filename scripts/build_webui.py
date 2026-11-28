"""webui (panel v2 SPA) build sarmalayicisi — ADR-001.

URETIM SUNUCUSUNDA NODE YOKTUR: webui/dist bu makinede uretilir ve
build_deploy_artifact.py tarafindan izin listesiyle paketlenir.

BUILD'IN YERI KARARI (ADR-001'in acik biraktigi soru): build DAGITIM
MAKINESINDE kosar, CI'da degil. Artefakt akisi bugun bastan sona yerel,
temiz-Git ve icerik-adreslidir; CI artefaktini indirmek akisa ag
bagimliligi, ikinci bir guven halkasi ve ayri bir imza dogrulamasi
eklerdi. CI yine de bagimsiz kapidir (npm ci + build + OSV), ama
URETIME GIDEN baytlar burada uretilir.

Betik build'den sonra webui/.build_stamp.json yazar: izlenen webui
kaynaklarinin ozeti + uretilen dist'in ozeti. build_deploy_artifact bu
damgayi dogrular ve tutmuyorsa dagitimi REDDEDER — "npm run build'i
unuttum" hatasi sessizce eski SPA yayinlamak yerine dagitimi durdurur.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_deploy_artifact import (  # noqa: E402
    WEBUI_STAMP,
    webui_dist_digest,
    webui_source_digest,
)

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"


def main() -> int:
    npm = shutil.which("npm")
    if npm is None:
        print("HATA: npm bulunamadi. Node 22 kurulu olmali (uretim sunucusunda "
              "DEGIL, yalniz dagitim/gelistirme makinesinde).", file=sys.stderr)
        return 1
    # npm ci: package-lock.json'a BIREBIR uyar ve node_modules'u sifirdan
    # kurar. 'npm install' kilidi sessizce guncelleyebilir ve o degisiklik
    # OSV kapisindan gecmemis olurdu.
    #
    # 'test' ADIMI BURADA (2026-08-15, M4'un devami): vitest CI'ya eklenmisti
    # ama URETIME GIDEN BAYTLAR BU BETIKTE uretiliyor ve buradan gecmiyordu.
    # Yani SPA testleri yalnizca push'tan SONRA kapiydi; o an depoda 93
    # push'lanmamis commit vardi, dolayisiyla testler fiilen HICBIR SEYI
    # kapamiyordu — H4'un "kapi var ama kosmuyor" sinifinin aynisi.
    # deploy_uzak.sh zaten staging'de pytest kosuyor; bu onun SPA karsiligi.
    # Sira fail-fast: kurulum -> test -> build.
    for adim in (["ci"], ["test"], ["run", "build"]):
        # noqa gerekcesi: argumanlarin tamami SABIT (npm yolu shutil.which'ten,
        # alt komutlar bu dosyada literal), shell=False. Kullanici girdisi yok.
        sonuc = subprocess.run([npm, *adim], cwd=WEBUI, shell=False)  # noqa: S603
        if sonuc.returncode != 0:
            print(f"HATA: 'npm {' '.join(adim)}' basarisiz "
                  f"(exit={sonuc.returncode})", file=sys.stderr)
            return sonuc.returncode

    damga = {
        "kaynak_sha256": webui_source_digest(),
        "dist_sha256": webui_dist_digest(),
    }
    (ROOT / Path(WEBUI_STAMP)).write_text(
        json.dumps(damga, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    print(f"webui build OK — kaynak {damga['kaynak_sha256'][:12]}... "
          f"dist {damga['dist_sha256'][:12]}...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
