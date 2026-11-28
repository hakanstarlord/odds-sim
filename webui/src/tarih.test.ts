// tarih.ts birim testleri (M4). AGIRLIK bu turun H7 bulgusunda: gun
// sinirinin gecilmesi. O sinif YALNIZ tarayicida, sahte saatle bulunmustu;
// buradaki testler onu enjekte edilebilir `simdi` ile deterministik kilar.
//
// Kosum dilimi vitest.config.ts'te Europe/Istanbul'a SABITLENIR — yerel gun
// sozlesmesinin testi, kosucunun dilimine gore degisemez.

import { describe, expect, it } from "vitest";

import {
  araliktaMi,
  BOS_KESIT,
  damgaGunu,
  etkinAralik,
  gecerliMi,
  gunAnahtari,
  gunEtiketi,
  isoGunu,
  kesitAdres,
  kesitOku,
  OZEL,
  siraDegeri,
  ufkunKodu,
  ufukKesiti,
  VARSAYILAN_KOD,
  type Kesit,
} from "./tarih";

const kesit = (o: Partial<Kesit> = {}): Kesit => ({ ...BOS_KESIT, ...o });

describe("gunAnahtari", () => {
  it("YEREL gunu verir; toISOString'in UTC kaymasina DUSMEZ", () => {
    // Istanbul'da 00:30 -> UTC'de bir onceki gun 21:30. `toISOString()`
    // kullanilsaydi bu damga DUNE yazilirdi (tarih.ts'in kendi uyarisi).
    expect(gunAnahtari(new Date(2026, 7, 15, 0, 30))).toBe("2026-08-15");
    expect(gunAnahtari(new Date(2026, 7, 15, 23, 59))).toBe("2026-08-15");
  });

  it("ay ve gunu sifirla doldurur", () => {
    expect(gunAnahtari(new Date(2026, 0, 3))).toBe("2026-01-03");
  });
});

describe("etkinAralik — H7: pencere GUN SINIRINDA kayar", () => {
  const uc = kesit({ hazir: "3g" });

  it("gece yarisindan ONCE bugunden baslar", () => {
    expect(etkinAralik(uc, "gelecek", new Date(2026, 7, 15, 23, 59)))
      .toEqual({ bas: "2026-08-15", bit: "2026-08-17" });
  });

  it("gece yarisindan SONRA yeni gune kayar", () => {
    // H7'nin ta kendisi: Deger Analizi bu hesabi zamana bagli OLMAYAN bir
    // memo'da tutuyordu ve acik sekmede 15'inde kalmaya devam ediyordu.
    expect(etkinAralik(uc, "gelecek", new Date(2026, 7, 16, 0, 1)))
      .toEqual({ bas: "2026-08-16", bit: "2026-08-18" });
  });

  it("'bugun' tek gunluk penceredir (bas == bit)", () => {
    const a = etkinAralik(kesit({ hazir: "bugun" }), "gelecek",
                          new Date(2026, 7, 15, 12, 0));
    expect(a).toEqual({ bas: "2026-08-15", bit: "2026-08-15" });
  });

  it("gecmis yonu GERIYE uzanir ve bugunde biter", () => {
    expect(etkinAralik(kesit({ hazir: "7g" }), "gecmis",
                       new Date(2026, 7, 15, 10, 0)))
      .toEqual({ bas: "2026-08-09", bit: "2026-08-15" });
  });

  it("'tumu' filtre uygulamaz", () => {
    expect(etkinAralik(kesit({ hazir: "tumu" }), "gelecek"))
      .toEqual({ bas: null, bit: null });
  });

  it("ozel aralik MUTLAKTIR — simdi'den etkilenmez", () => {
    const k = kesit({ hazir: OZEL, bas: "2026-01-01", bit: "2026-01-31" });
    expect(etkinAralik(k, "gelecek", new Date(2030, 0, 1)))
      .toEqual({ bas: "2026-01-01", bit: "2026-01-31" });
  });

  it("ay/yil sinirini dogru gecer", () => {
    expect(etkinAralik(kesit({ hazir: "3g" }), "gelecek",
                       new Date(2026, 11, 30, 18, 0)))
      .toEqual({ bas: "2026-12-30", bit: "2027-01-01" });
  });
});

describe("gecerliMi — ters aralik SESSIZCE duzeltilmez", () => {
  it("bas > bit gecersizdir", () => {
    expect(gecerliMi(kesit({ hazir: OZEL, bas: "2026-08-20", bit: "2026-08-10" })))
      .toBe(false);
  });
  it("tek uclu ve esit-uclu aralik gecerlidir", () => {
    expect(gecerliMi(kesit({ hazir: OZEL, bas: "2026-08-20", bit: "" }))).toBe(true);
    expect(gecerliMi(kesit({ hazir: OZEL, bas: "2026-08-20", bit: "2026-08-20" })))
      .toBe(true);
  });
});

describe("araliktaMi — FAIL-CLOSED", () => {
  const a = { bas: "2026-08-10", bit: "2026-08-12" };
  it("iki uc de DAHILDIR", () => {
    expect(araliktaMi("2026-08-10", a)).toBe(true);
    expect(araliktaMi("2026-08-12", a)).toBe(true);
  });
  it("disari duseni eler", () => {
    expect(araliktaMi("2026-08-09", a)).toBe(false);
    expect(araliktaMi("2026-08-13", a)).toBe(false);
  });
  it("tarihi COZULEMEYEN satir pencereye ALINMAZ", () => {
    expect(araliktaMi(null, a)).toBe(false);
  });
  it("filtre kapaliyken cozulemeyen satir da GORUNUR", () => {
    expect(araliktaMi(null, { bas: null, bit: null })).toBe(true);
  });
});

describe("damgaGunu / isoGunu", () => {
  it("tarih-only damga SAATE CEVRILMEZ (gun kaymaz)", () => {
    expect(damgaGunu({ iso: "2026-08-15", tam: false })).toBe("2026-08-15");
  });
  it("tam damga YEREL gune cevrilir", () => {
    // 21:30Z = Istanbul'da ertesi gun 00:30
    expect(damgaGunu({ iso: "2026-08-15T21:30:00Z", tam: true }))
      .toBe("2026-08-16");
  });
  it("bos/bozuk damga null doner", () => {
    expect(damgaGunu(null)).toBeNull();
    expect(damgaGunu({ iso: "olmayan", tam: true })).toBeNull();
    expect(isoGunu(null)).toBeNull();
  });
});

describe("siraDegeri — UYDURMA YOK", () => {
  it("tarih-only damga gunun SONUNA konur", () => {
    const gun = siraDegeri({ iso: "2026-08-15", tam: false });
    const ogle = siraDegeri({ iso: "2026-08-15T12:00:00Z", tam: true });
    expect(gun).toBeGreaterThan(ogle);
  });
  it("cozulemeyen damga EN SONA duser", () => {
    expect(siraDegeri(null)).toBe(Number.POSITIVE_INFINITY);
    expect(siraDegeri({ iso: "olmayan", tam: true }))
      .toBe(Number.POSITIVE_INFINITY);
  });
});

describe("adres sozlesmesi", () => {
  it("bas/bit varsa OZEL moddur (aralik yok sayilir)", () => {
    expect(kesitOku({ aralik: "3g", bas: "2026-08-01", bit: "2026-08-05" },
                    "gelecek"))
      .toEqual({ hazir: OZEL, bas: "2026-08-01", bit: "2026-08-05" });
  });
  it("bilinmeyen cip kodu VARSAYILANA duser", () => {
    expect(kesitOku({ aralik: "42g" }, "gelecek").hazir).toBe(VARSAYILAN_KOD);
  });
  it("adres bosken sayfanin varsayilani kullanilir", () => {
    expect(kesitOku({}, "gelecek", "3g").hazir).toBe("3g");
  });
  it("SAYFANIN varsayilani adrese YAZILMAZ, otekiler yazilir", () => {
    // Kupon Öner 3 gunle acilir: oradaki "Tümü" secimi YAZILMAK ZORUNDA,
    // yoksa yer imi ertesi gun yine 3 gun acar.
    expect(kesitAdres(kesit({ hazir: "3g" }), "3g").aralik).toBeNull();
    expect(kesitAdres(kesit({ hazir: "tumu" }), "3g").aralik).toBe("tumu");
  });
  it("iki mod ayni anda yazilmaz", () => {
    const a = kesitAdres(kesit({ hazir: OZEL, bas: "2026-08-01", bit: "" }));
    expect(a).toEqual({ aralik: null, bas: "2026-08-01", bit: null });
  });
  it("oku -> yaz -> oku ayni kesiti verir (gidis-donus)", () => {
    for (const k of [kesit({ hazir: "7g" }),
                     kesit({ hazir: OZEL, bas: "2026-08-01", bit: "2026-08-09" })]) {
      const adres = kesitAdres(k);
      expect(kesitOku(adres, "gelecek")).toEqual(k);
    }
  });
});

describe("ufuk — sayi ARAYUZE sabitlenmez", () => {
  it("rutin ufkunu cipe cevirir", () => {
    expect(ufkunKodu(3)).toBe("3g");
    expect(ufkunKodu(1)).toBe("bugun");
  });
  it("karsiligi olmayan ufukta null doner ve MUTLAK araliga dusulur", () => {
    expect(ufkunKodu(5)).toBeNull();
    const k = ufukKesiti(5, new Date(2026, 7, 15, 9, 0));
    expect(k).toEqual({ hazir: OZEL, bas: "2026-08-15", bit: "2026-08-19" });
  });
});

describe("gunEtiketi", () => {
  it("gun anahtarini Turkce bicime cevirir", () => {
    expect(gunEtiketi("2026-08-15")).toBe("15.08.2026");
  });
  it("cozulemeyen degeri HAM birakir (uydurmaz)", () => {
    expect(gunEtiketi("bozuk")).toBe("bozuk");
  });
});
