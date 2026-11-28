// yonlendirme.ts birim testleri (M4).
//
// Bu modulun EN PAHALI kurali "sayfa degisince o sayfaya ait olmayan
// anahtarlar DUSER" — tarayicida bir kez kirildiginda Tahminler'den cikip
// donunce BASKA ligin macini secmeye calisiyordu. Kural burada saf sekilde
// olculebilir; jsdom GEREKMEZ, `window`in kullanilan iki parcasi
// (location.search, history) sahtelenir. Bagimlilik yuzeyini buyutmemek
// bilincli (dar kapsam karari).

import { beforeEach, describe, expect, it } from "vitest";

import { adresOku, adresYaz, SAYFALAR, tanim } from "./yonlendirme";

type Cagri = { tur: "push" | "replace"; url: string };
let cagrilar: Cagri[] = [];

function adresKur(search: string) {
  cagrilar = [];
  (globalThis as unknown as { window: unknown }).window = {
    location: { pathname: "/v2/", search },
    history: {
      pushState: (_s: unknown, _t: string, url: string) =>
        cagrilar.push({ tur: "push", url }),
      replaceState: (_s: unknown, _t: string, url: string) =>
        cagrilar.push({ tur: "replace", url }),
    },
  };
}

const sorgu = (url: string) =>
  Object.fromEntries(new URLSearchParams(url.split("?")[1] ?? ""));

beforeEach(() => adresKur(""));

describe("adresOku", () => {
  it("bilinmeyen slug VARSAYILANA (ozet) duser", () => {
    adresKur("?sayfa=olmayan");
    expect(adresOku().sayfa).toBe("ozet");
  });

  it("anahtar YOKSA null doner (bos metin degil)", () => {
    adresKur("?sayfa=tahminler");
    expect(adresOku()).toEqual({
      sayfa: "tahminler",
      lig: null,
      mac: null,
      gorunum: null, // IY/MS radari (2026-08-28)
      sinif: null,
      h: null, // Oran Arama (2026-08-30)
      x: null,
      a: null,
      kaynak: null,
      ligset: null,
      tur: null, // Oran türü (2026-09-06)
      hareket: null, // hareket süzgeci (2026-09-06)
    });
  });

  it("YALNIZ sayfaya ait anahtarlari okur", () => {
    // `mac` Tahminler'in anahtari; Guc onu okumamali.
    adresKur("?sayfa=guc&lig=E0&mac=123&takim=Arsenal");
    const a = adresOku();
    expect(a).toEqual({ sayfa: "guc", lig: "E0", takim: "Arsenal" });
    expect("mac" in a).toBe(false);
  });
});

describe("adresYaz — SAYFA DEGISINCE yabanci anahtar DUSER", () => {
  it("onceki sayfanin anahtari tasinmaz", () => {
    adresKur("?sayfa=tahminler&lig=E0&mac=123");
    adresYaz({ sayfa: "guc" });
    expect(sorgu(cagrilar[0].url)).toEqual({ sayfa: "guc" });
  });

  it("bos ve null degerler anahtar ACMAZ", () => {
    adresKur("?sayfa=ozet");
    adresYaz({ sayfa: "kuponlar", durum: null, aralik: "", bas: "2026-08-01" });
    expect(sorgu(cagrilar[0].url)).toEqual({
      sayfa: "kuponlar", bas: "2026-08-01",
    });
  });

  it("AYNI adres yazilmaz — hayalet tarihce kaydi olusmaz", () => {
    adresKur("?sayfa=guc&lig=E0");
    adresYaz({ sayfa: "guc", lig: "E0" });
    expect(cagrilar).toHaveLength(0);
  });

  it("turev duzeltme replaceState, kullanici gezinmesi pushState", () => {
    adresKur("?sayfa=ozet");
    adresYaz({ sayfa: "guc", lig: "E0" }, true);
    expect(cagrilar[0].tur).toBe("replace");
    adresKur("?sayfa=ozet");
    adresYaz({ sayfa: "guc", lig: "E0" });
    expect(cagrilar[0].tur).toBe("push");
  });
});

describe("sayfa tanimlari", () => {
  it("slug'lar benzersiz", () => {
    const s = SAYFALAR.map((x) => x.slug);
    expect(new Set(s).size).toBe(s.length);
  });

  it("bilinmeyen slug ilk sayfaya duser (tanim fail-safe)", () => {
    expect(tanim("olmayan" as never).slug).toBe(SAYFALAR[0].slug);
  });

  it("tarih filtreli UC SAYFA da AYNI anahtar adlarini kullanir", () => {
    // tarih.ts sozlesmesi: `aralik` + `bas`/`bit`. Bir sayfada farkli
    // adlandirmak, ayni kavrami iki anahtarla tasimak olurdu.
    for (const slug of ["deger", "kupon", "kuponlar"] as const) {
      const a = tanim(slug).anahtarlar;
      expect(a).toContain("aralik");
      expect(a).toContain("bas");
      expect(a).toContain("bit");
    }
  });
});
