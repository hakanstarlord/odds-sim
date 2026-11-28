// fmt.ts birim testleri (M4). DESIGN.md §3.4 bicim sozlesmesi ve fmt.py ile
// paritesi burada kilitlenir — iki panel ayni sayiyi farkli basarsa
// kullanici hangisine bakacagini bilemez ve bu projede defalarca yasanan
// "ayni ada iki olcum" sinifidir.

import { describe, expect, it } from "vitest";

import { DASH, num, odds, pct, score, signed, tl } from "./fmt";

describe("pct — yuzde isareti SONA yazilir (§3.4)", () => {
  it("referans PNG'lerdeki '+%18,9' bicimi BILEREK ALINMADI", () => {
    expect(pct(0.189, 1, true)).toBe("+18,9%");
    expect(pct(0.189, 1)).toBe("18,9%");
  });
  it("negatifin isaretini Intl koyar, pozitifi biz koyariz", () => {
    expect(pct(-0.04, 1, true)).toBe("-4,0%");
    expect(pct(0, 1, true)).toBe("+0,0%");
  });
  it("bos deger tire doner (uydurma yok)", () => {
    expect(pct(null)).toBe(DASH);
    expect(pct(undefined)).toBe(DASH);
    expect(pct(Number.NaN)).toBe(DASH);
  });
});

describe("odds — FIYAT etiketidir, binlik ayirici KOYULMAZ", () => {
  it("her zaman iki basamak, ondalik virgul", () => {
    expect(odds(2.05)).toBe("2,05");
    expect(odds(2)).toBe("2,00");
  });
  it("Intl KULLANILMAZ: fmt.py gibi 1050.5 -> '1050,50'", () => {
    // Intl olsaydi "1.050,50" cikardi ve iki panel ayrisirdi.
    expect(odds(1050.5)).toBe("1050,50");
  });
  it("bos deger tire", () => {
    expect(odds(null)).toBe(DASH);
  });
});

describe("num / signed — binlik NOKTA, ondalik VIRGUL (§3.4)", () => {
  it("kayit sayisi 126.556 bicimi", () => {
    expect(num(126556, 0)).toBe("126.556");
  });
  it("signed pozitife de isaret koyar", () => {
    expect(signed(0.21, 2)).toBe("+0,21");
    expect(signed(-0.4, 2)).toBe("-0,40");
  });
  it("bos deger tire", () => {
    expect(num(null)).toBe(DASH);
    expect(signed(Number.NaN)).toBe(DASH);
  });
});

describe("tl — para bicimi", () => {
  it("simge SONDA ve bosluklu", () => {
    expect(tl(25000)).toBe("25.000 ₺");
    expect(tl(1248, 0, true)).toBe("+1.248 ₺");
    expect(tl(-300, 0, true)).toBe("-300 ₺");
  });
  it("bos deger tire — '0 ₺' YAZILMAZ (kasa tanimsiz demek degil)", () => {
    expect(tl(null)).toBe(DASH);
  });
});

describe("score — gruplama YOK", () => {
  it("log-loss uc basamak", () => {
    expect(score(0.9823)).toBe("0,982");
    expect(score(1.01, 2)).toBe("1,01");
  });
});
