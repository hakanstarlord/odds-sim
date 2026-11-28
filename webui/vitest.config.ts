/// <reference types="vitest" />
import { defineConfig } from "vitest/config";

// DILIM SABITLENIR (M7'nin istemci karsiligi): tarih.ts'in tum sozlesmesi
// YEREL gun uzerinedir ("21:30'daki mac Istanbul'da BUGUNDUR"). Kosucunun
// dilimi degisirse testler makineye gore farkli sonuc verir ve "yesil"
// hicbir sey kanitlamaz. Uretim dilimi Europe/Istanbul (systemd + cron'da
// pinli), test de onu kullanir.
process.env.TZ = "Europe/Istanbul";

export default defineConfig({
  test: {
    // DAR KAPSAM (5. bagimsiz inceleme §4 madde 7 / M4): yalniz SAF
    // modullerin birim testleri — tarih.ts, yonlendirme.ts, fmt.ts.
    // Bilesen/DOM testleri AYRI KARARDIR: jsdom + testing-library tedarik
    // zincirini buyutur ve bu turun bulgularini (H5/H6/H7) kilitlemek icin
    // GEREKMEZ; o siniftaki mantik zaten bu uc modulde.
    include: ["src/**/*.test.ts"],
    environment: "node",
    // Kosum tamamen offline: ag istegi yapan test YOK (api.ts kapsam disi).
    watch: false,
  },
});
