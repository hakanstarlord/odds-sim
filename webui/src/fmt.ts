// odds_sim/fmt.py'nin kucuk TS izdusumu (DESIGN.md §3.4): ondalik VIRGUL,
// yuzde isareti SONDA (`58%`, `+18,9%`), eksik deger `—` (0 ile doldurulmaz,
// §9.4). Python tarafi tek kaynak kalir; buradaki kurallar oradan kopyalanir.

export const DASH = "—";

export function pct(
  v: number | null | undefined,
  dec = 0,
  isaretli = false,
): string {
  if (v == null || Number.isNaN(v)) return DASH;
  // isaretli: EV/CLV/ROI gibi YON tasiyan metriklerde pozitife de isaret
  // konur (fmt.py signed_). Varsayilan dec burada 0, Python'da 1 —
  // cagrilarda dec ACIK yazilir.
  return _tr(v * 100, dec, isaretli) + "%";
}

/** Ondalik oran, HER ZAMAN iki basamak: `2,05`.
 *
 *  Intl BILEREK KULLANILMAZ: fmt.py `f"{v:.2f}"` yazar ve binlik ayirici
 *  KOYMAZ (1050.5 -> "1050,50"). Intl "1.050,50" uretir ve iki panel ayni
 *  orani farkli basardi — oran alani sayi degil FIYAT etiketidir.
 */
export function odds(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return DASH;
  return v.toFixed(2).replace(".", ",");
}

/** Log-loss ve benzeri skor: `0,982` (fmt.py score; gruplama yok). */
export function score(v: number | null | undefined, dec = 3): string {
  if (v == null || Number.isNaN(v)) return DASH;
  return v.toFixed(dec).replace(".", ",");
}

// Binlik ayirici NOKTA, ondalik VIRGUL (DESIGN.md §3.4: "Kayıt sayısı
// 126.556"). Elle toFixed().replace() binlik ayirici YAPMAZ — 126556 diye
// basardi; Intl bunu dogru yapan tek yol.
function _tr(v: number, dec: number, isaretli: boolean): string {
  const s = new Intl.NumberFormat("tr-TR", {
    minimumFractionDigits: dec,
    maximumFractionDigits: dec,
  }).format(v);
  // Intl negatifin isaretini kendisi koyar; pozitif/sifir icin biz koyariz.
  return isaretli && v >= 0 ? "+" + s : s;
}

export function num(v: number | null | undefined, dec = 2): string {
  if (v == null || Number.isNaN(v)) return DASH;
  return _tr(v, dec, false);
}

/** Isaretli sayi: `+0,21` / `-0,40`. Yon tasiyan metrikler icin. */
export function signed(v: number | null | undefined, dec = 2): string {
  if (v == null || Number.isNaN(v)) return DASH;
  return _tr(v, dec, true);
}

/** Para: `25.000 ₺`, `+1.248 ₺`, `-300 ₺` (DESIGN.md §3.4). */
export function tl(
  v: number | null | undefined,
  dec = 0,
  isaretli = false,
): string {
  if (v == null || Number.isNaN(v)) return DASH;
  return _tr(v, dec, isaretli) + " ₺";
}

// UTC saklanir, YEREL gosterilir (app.local_time ilkesi; tarayici dilimi)
export function yerelSaat(utcIso: string): string {
  const d = new Date(utcIso);
  if (Number.isNaN(d.getTime())) return utcIso;
  return d.toLocaleString("tr-TR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Yalniz tarih, YILLI: `09.08.2026`. Durum cipleri ve kapsam tablosu
 *  gibi gun ekseninde konusan yerler icin — yerelSaat yili tasimaz. */
export function yerelTarih(utcIso: string): string {
  const d = new Date(utcIso);
  if (Number.isNaN(d.getTime())) return utcIso;
  return d.toLocaleDateString("tr-TR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

/** panel_api._damga ciktisini bicimler.
 *
 *  KRITIK: `tam=false` TARIH-ONLY damgadir (football-data ingest'i boyle
 *  yazar). Onu new Date()'e sokmak UTC gece yarisi varsayimi uretir ve
 *  Istanbul'da "03:00" UYDURUR — var olmayan bir saat gostermek sistemin
 *  "uydurma yok" ilkesinin sessiz ihlalidir. Tarih-only deger SAATE HIC
 *  cevrilmez, oldugu gibi gun olarak basilir.
 */
export function damga(
  d: { iso: string; tam: boolean } | null | undefined,
  saatli = true,
): string {
  if (!d || !d.iso) return DASH;
  if (!d.tam) {
    const [y, a, g] = d.iso.slice(0, 10).split("-");
    return g && a && y ? `${g}.${a}.${y}` : d.iso;
  }
  return saatli ? yerelSaat(d.iso) : yerelTarih(d.iso);
}

// Skor matrisi hucre etiketi — app.py._cell_label ile ayni esikler:
// >=%2 tam yuzde, >=%0,05 tek ondalik, altinda bos (tooltip tasir).
export function matrisEtiket(p: number): string {
  if (p >= 0.02) return pct(p, 0);
  if (p >= 0.0005) return pct(p, 1);
  return "";
}
