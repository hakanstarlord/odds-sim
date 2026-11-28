// Tarih filtresi — UC SAYFANIN ORTAK sozlesmesi (Deger Analizi, Kupon
// Oner, Kuponlarim).
//
// NEDEN TEK MODUL: ayni kavram uc sayfada ayri ayri yazilsaydi "3 gun"un
// nereden basladigi (bugun mu, su an mi) ve gun sinirinin hangi dilimde
// olctugu sessizce ayrisirdi — bu projede tekrar eden hata sinifi
// ("ayni ada iki olcum"). Adres anahtarlari da ortaktir: `aralik` (hizli
// cip) ve `bas`/`bit` (ozel aralik, YEREL gun).
//
// GUN EKSENI, saat degil: kullanici takvim gunu dusunur. "7 gun" = bugun
// dahil 7 takvim gunu; eski Kuponlarim kesiti `now - 7*24sa` idi ve
// sabahin erken saatinde 8. gunun bir kismini iceriyor/disliyordu.
//
// YEREL gun: damgalar UTC saklanir, panel YEREL saatte gosterir
// (app.local_time ilkesi). Filtre de gorulen gunu suzmeli — 21:30'daki
// bir mac Istanbul'da BUGUNDUR, UTC'de 18:30.

export type Yon = "gelecek" | "gecmis";

/** Hizli cip: `gun` = araligin kac gun uzandigi (0 = yalniz bugun).
 *  `tumu` acik uclu — filtre uygulanmaz. */
export type HazirSecenek = { kod: string; ad: string; gun: number | null };

export const HAZIR: Record<Yon, HazirSecenek[]> = {
  // Kickoff ekseni: bugunden ILERI. Kupon akisi zaten yalniz gelecek
  // maclari tasir (value.drop_started), gecmis bir pencere bos donerdi.
  gelecek: [
    { kod: "tumu", ad: "Tümü", gun: null },
    { kod: "bugun", ad: "Bugün", gun: 0 },
    { kod: "3g", ad: "3 gün", gun: 2 },
    { kod: "7g", ad: "7 gün", gun: 6 },
  ],
  // Kayit tarihi ekseni: bugunden GERIYE. Kodlar Kuponlarim'in eski
  // `?aralik=` degerleriyle BIREBIR ayni tutuldu — eski yer imleri
  // calismaya devam etsin.
  gecmis: [
    { kod: "7g", ad: "7G", gun: 6 },
    { kod: "30g", ad: "30G", gun: 29 },
    { kod: "90g", ad: "90G", gun: 89 },
    { kod: "tumu", ad: "Tümü", gun: null },
  ],
};

export const VARSAYILAN_KOD = "tumu";
/** Ozel (mutlak) aralik modunun cip kodu — hazir seceneklerden BIRI DEGIL. */
export const OZEL = "ozel";

export type Kesit = {
  /** hazir cip kodu, ya da `ozel` (o zaman bas/bit gecerlidir) */
  hazir: string;
  /** "" veya "YYYY-MM-DD" (yerel gun) */
  bas: string;
  bit: string;
};

export type Aralik = { bas: string | null; bit: string | null };

export const BOS_KESIT: Kesit = { hazir: VARSAYILAN_KOD, bas: "", bit: "" };

/** Yerel gun anahtari: "YYYY-MM-DD".
 *
 * `toISOString()` KULLANILMAZ — o UTC'ye cevirir ve Istanbul'da 00:00-03:00
 * arasi tum damgalari BIR ONCEKI gune yazardi. */
export function gunAnahtari(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Bugunden `n` gun ileri/geri kaydirilmis yerel gun anahtari. */
function kaydir(simdi: Date, n: number): string {
  const d = new Date(simdi.getFullYear(), simdi.getMonth(), simdi.getDate());
  d.setDate(d.getDate() + n);
  return gunAnahtari(d);
}

/** Kesitin MUTLAK karsiligi. Hizli cipler burada gune cevrilir; sunucuya
 *  ve suzgece daima mutlak gun gider (goreli ifade gece yarisi sinirinda
 *  uretim ile kaydetmeyi ayirirdi — panel_api.GUN_DESENI notu). */
export function etkinAralik(k: Kesit, yon: Yon, simdi = new Date()): Aralik {
  if (k.hazir === OZEL) return { bas: k.bas || null, bit: k.bit || null };
  const secenek = HAZIR[yon].find((h) => h.kod === k.hazir);
  if (!secenek || secenek.gun == null) return { bas: null, bit: null };
  const bugun = gunAnahtari(simdi);
  return yon === "gelecek"
    ? { bas: bugun, bit: kaydir(simdi, secenek.gun) }
    : { bas: kaydir(simdi, -secenek.gun), bit: bugun };
}

/** Ters aralik SESSIZCE duzeltilmez (swap yok): kullanici yazdigini
 *  gormeli. Filtre uygulanmaz, arayuz sebebini soyler, sunucu da 400 der. */
export function gecerliMi(k: Kesit): boolean {
  return !(k.hazir === OZEL && k.bas && k.bit && k.bas > k.bit);
}

/** panel_api._damga ciktisinin YEREL gun anahtari.
 *
 * `tam=false` TARIH-ONLY damgadir (football-data ingest'i boyle yazar) ve
 * SAATE CEVRILMEZ — fmt.damga ile ayni kural: cevrilirse Istanbul'da
 * var olmayan bir saat ("03:00") uydurulur ve gun bir ileri kayabilir. */
export function damgaGunu(
  d: { iso: string; tam: boolean } | null | undefined,
): string | null {
  if (!d || !d.iso) return null;
  if (!d.tam) return d.iso.slice(0, 10);
  const t = new Date(d.iso);
  return Number.isNaN(t.getTime()) ? null : gunAnahtari(t);
}

/** UTC ISO metninin yerel gun anahtari (seri noktalari gibi ham damgalar). */
export function isoGunu(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const t = new Date(iso);
  return Number.isNaN(t.getTime()) ? null : gunAnahtari(t);
}

/** Gun anahtari araliga giriyor mu (iki uc de DAHIL).
 *
 * Karsilastirma metin uzerinden: "YYYY-MM-DD" leksikografik sirasi
 * kronolojik siradir. Tarihi COZULEMEYEN satir pencereye ALINMAZ
 * (fail-closed, value.drop_started ile ayni yon) — ama filtre kapaliyken
 * elbette gorunur. */
export function araliktaMi(gun: string | null, a: Aralik): boolean {
  if (!a.bas && !a.bit) return true;
  if (!gun) return false;
  if (a.bas && gun < a.bas) return false;
  if (a.bit && gun > a.bit) return false;
  return true;
}

/** Damganin SIRALAMA degeri (epoch ms); kucuk = daha yakin.
 *
 * IKI OZEL DURUM ve ikisi de "uydurma yok" ilkesinden:
 *   * tarih-only damga (`tam=false`) saat TASIMAZ — o gunun SONUNA
 *     konur, yani ayni gunun saati bilinen maclarindan sonra gelir.
 *     Basina koymak "bu mac gunun ilk maci" diye bilinmeyen bir sey
 *     iddia etmek olurdu.
 *   * cozulemeyen/eksik damga listenin EN SONUNA duser (Infinity):
 *     "en yakin" siralamasinda one alinamaz.
 */
export function siraDegeri(
  d: { iso: string; tam: boolean } | null | undefined,
): number {
  if (!d || !d.iso) return Number.POSITIVE_INFINITY;
  const t = new Date(d.tam ? d.iso : `${d.iso.slice(0, 10)}T23:59:59Z`).getTime();
  return Number.isNaN(t) ? Number.POSITIVE_INFINITY : t;
}

/** GUN SAYISINA karsilik gelen hazir cip kodu; yoksa null.
 *
 * Kupon Öner'in varsayilan penceresi sunucudan gelen rutin ufkundan
 * (coupon.MAX_HORIZON_DAYS) turetilir — sayi arayuze SABITLENMEZ, cunku
 * rutin degisince panel sessizce baska bir pencere gosterirdi. Ufka
 * karsilik gelen cip yoksa (or. 5 gun) null doner ve cagiran mutlak
 * araliga duser. */
export function ufkunKodu(gunSayisi: number, yon: Yon = "gelecek"): string | null {
  const h = HAZIR[yon].find((x) => x.gun != null && x.gun === gunSayisi - 1);
  return h ? h.kod : null;
}

/** Ufka karsilik gelen kesit (cip varsa cip, yoksa MUTLAK aralik). */
export function ufukKesiti(gunSayisi: number, simdi = new Date()): Kesit {
  const kod = ufkunKodu(gunSayisi);
  if (kod) return { hazir: kod, bas: "", bit: "" };
  return {
    hazir: OZEL,
    bas: gunAnahtari(simdi),
    bit: kaydir(simdi, Math.max(0, gunSayisi - 1)),
  };
}

/** Adresten kesit okur (`?aralik=` ya da `?bas=&bit=`).
 *
 * `varsayilan`: adreste HIC anahtar yoksa donen kod (sayfaya gore degisir —
 * Kupon Öner rutin ufkuyla acilir, otekiler "tumu"). */
export function kesitOku(
  adres: Record<string, string | null>,
  yon: Yon,
  varsayilan: string = VARSAYILAN_KOD,
): Kesit {
  const bas = adres.bas ?? "";
  const bit = adres.bit ?? "";
  if (bas || bit) return { hazir: OZEL, bas, bit };
  const kod = adres.aralik ?? varsayilan;
  return {
    hazir: HAZIR[yon].some((h) => h.kod === kod) ? kod : VARSAYILAN_KOD,
    bas: "",
    bit: "",
  };
}

/** Kesitin adres anahtarlari. SAYFANIN VARSAYILANI yazilmaz, otekiler
 *  yazilir — "tumu" da dahil: Kupon Öner 3 gunle acildigi icin oradaki
 *  "Tümü" secimi ADRESE YAZILMAK ZORUNDA, yoksa o gorunumun yer imi
 *  ertesi gun yine 3 gun acar ve kullanicinin kaydettigi sey degisir.
 *  Iki mod ayni anda yazilmaz ki geri tusu belirsiz duruma donmesin. */
export function kesitAdres(k: Kesit, varsayilan: string = VARSAYILAN_KOD): {
  aralik: string | null; bas: string | null; bit: string | null;
} {
  if (k.hazir === OZEL) {
    return { aralik: null, bas: k.bas || null, bit: k.bit || null };
  }
  return {
    aralik: k.hazir === varsayilan ? null : k.hazir,
    bas: null,
    bit: null,
  };
}

/** "2026-08-14" -> "14.08.2026" (fmt.yerelTarih'in gun-anahtari surumu;
 *  o ISO damga bekler ve buradaki deger zaten YEREL gundur — new Date()'e
 *  sokmak gereksiz bir dilim cevrimi olurdu). */
export function gunEtiketi(gun: string): string {
  const [y, a, g] = gun.split("-");
  return g && a && y ? `${g}.${a}.${y}` : gun;
}

/** Secili araligin insan okur ozeti; filtre kapaliysa null. */
export function aralikEtiketi(a: Aralik): string | null {
  if (!a.bas && !a.bit) return null;
  if (a.bas && a.bit) {
    return a.bas === a.bit
      ? gunEtiketi(a.bas)
      : `${gunEtiketi(a.bas)} – ${gunEtiketi(a.bit)}`;
  }
  return a.bas ? `${gunEtiketi(a.bas)} ve sonrası`
               : `${gunEtiketi(a.bit as string)} ve öncesi`;
}
