/** Ikonografi (DESIGN.md §12): sade outline SVG, tek aile, 1.7px stroke.
 *
 * Yollar v1'in `app.py::_ICON_PATHS` tablosundan BIREBIR alindi — iki panel
 * ayni ikonu farkli cizerse "ayni urun" hissi kirilir. Unicode glif
 * (◈ ◎ ▤ ...) kullanilmaz: aile disidir, hizalamasi fonta gore kayar ve
 * ekranda "bitmemis" gorunur (2026-08-12 karsilastirmasinda birebir bu
 * gorulduu).
 */

const YOLLAR: Record<string, string> = {
  deger: `<circle cx='12' cy='12' r='8.5'/><circle cx='12' cy='12' r='4.2'/><circle cx='12' cy='12' r='1'/>`,
  fis: `<path d='M3 8.5A2 2 0 0 1 5 6.5h14a2 2 0 0 1 2 2v1.8a2 2 0 0 0 0 3.9v1.8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-1.8a2 2 0 0 0 0-3.9z'/><path d='M13.5 6.5v11' stroke-dasharray='2.4 2.4'/>`,
  kasa: `<path d='M3.5 8.2V6.6a1.6 1.6 0 0 1 1.6-1.6h11.3'/><rect x='3.5' y='8.2' width='17' height='11' rx='2'/><path d='M16.2 13.7h1.6'/>`,
  katman: `<path d='m12 3.2 8.5 4.3L12 11.8 3.5 7.5z'/><path d='m3.5 12.2 8.5 4.3 8.5-4.3'/><path d='m3.5 16.6 8.5 4.3 8.5-4.3'/>`,
  kupon: `<path d='M6.5 3h11a1 1 0 0 1 1 1v17l-2.5-1.8-2.5 1.8-2.5-1.8L8.5 21 6 19.2V4a1 1 0 0 1 .5-1z'/><path d='M9.5 8h6'/><path d='M9.5 12h6'/>`,
  nabiz: `<path d='M3 12.2h4l2.2-5.6 3.6 11 2.4-6.1h5.8'/>`,
  ozet: `<rect x='3' y='3' width='7.5' height='7.5' rx='1.5'/><rect x='13.5' y='3' width='7.5' height='7.5' rx='1.5'/><rect x='3' y='13.5' width='7.5' height='7.5' rx='1.5'/><rect x='13.5' y='13.5' width='7.5' height='7.5' rx='1.5'/>`,
  tahmin: `<path d='M3 3v18h18'/><path d='M7 17v-4'/><path d='M12 17v-8'/><path d='M17 17v-6'/>`,
  takim: `<path d='M12 3.2l7 2.8v5c0 4.4-2.9 8.1-7 9.8-4.1-1.7-7-5.4-7-9.8V6z'/><path d='m12 8.4 1.2 2.4 2.6.4-1.9 1.8.5 2.6-2.4-1.3-2.4 1.3.5-2.6-1.9-1.8 2.6-.4z'/>`,
  takvim: `<rect x='3.5' y='5' width='17' height='16' rx='2'/><path d='M3.5 10h17'/><path d='M8 3v4'/><path d='M16 3v4'/>`,
  trend: `<path d='M3.5 17.5 9 11.5l3.6 3.4 7.4-8'/><path d='M15.4 6.9h4.6v4.5'/>`,
  veri: `<ellipse cx='12' cy='6' rx='8' ry='3'/><path d='M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6'/><path d='M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6'/>`,
  // Ailenin kalani (v1 _ICON_PATHS ile BIREBIR). Ilk dilimde yalniz Ozet +
  // kabugun kullandiklari tasinmisti; diger yedi sayfa bunlari ister —
  // eksik ad `null` dondugu icin ikon SESSIZCE kaybolurdu.
  bayrak: `<path d='M5 21V4.4'/><path d='M5 5.2h11.6l-2 3.4 2 3.4H5'/>`,
  dalga: `<path d='M3 9.2c2.3-2.6 4.5-2.6 6.8 0s4.5 2.6 6.8 0 4.5-2.6 4.4 0'/><path d='M3 15.4c2.3-2.6 4.5-2.6 6.8 0s4.5 2.6 6.8 0 4.5-2.6 4.4 0'/>`,
  dilim: `<path d='M12 3.4v8.8h8.7'/><circle cx='12' cy='12.2' r='8.7'/>`,
  indir: `<path d='M12 3.6v11.2'/><path d='m7.6 10.6 4.4 4.4 4.4-4.4'/><path d='M4.4 19.6h15.2'/>`,
  kalkan: `<path d='M12 3.2l7 2.8v5c0 4.4-2.9 8.1-7 9.8-4.1-1.7-7-5.4-7-9.8V6z'/>`,
  kure: `<circle cx='12' cy='12' r='8.6'/><path d='M3.4 12h17.2'/><path d='M12 3.4a13 13 0 0 1 0 17.2 13 13 0 0 1 0-17.2z'/>`,
  olcer: `<path d='M4 18.5a8.6 8.6 0 1 1 16 0'/><path d='m12 18.5 4-5.6'/><circle cx='12' cy='18.5' r='1.1'/>`,
  onay: `<circle cx='12' cy='12' r='8.6'/><path d='m8.4 12.2 2.5 2.5 4.7-4.9'/>`,
  pano: `<rect x='5' y='4.6' width='14' height='16.4' rx='2'/><path d='M9 3.2h6a1 1 0 0 1 1 1v1.8H8V4.2a1 1 0 0 1 1-1z'/><path d='M9 11h6'/><path d='M9 15h4'/>`,
  saat: `<circle cx='12' cy='12' r='8.6'/><path d='M12 7.2V12l3.2 2'/>`,
  takimlar: `<circle cx='9' cy='8.4' r='3.4'/><path d='M2.8 19.6a6.4 6.4 0 0 1 12.4 0'/><path d='M16 5.4a3.4 3.4 0 0 1 0 6.4'/><path d='M17.6 14.6a6 6 0 0 1 3.6 5'/>`,
  uyari: `<path d='M12 4.2 2.9 20h18.2z'/><path d='M12 10v4.3'/><circle cx='12' cy='17.4' r='.9'/>`,
  yenile: `<path d='M20.2 12a8.2 8.2 0 1 1-2.4-5.8'/><path d='M20.4 4v4.6h-4.6'/>`,
};

/** Bilinen ikon adlari — cagri yerinde yazim hatasi tip hatasi olur. */
export type IkonAdi = keyof typeof YOLLAR;

export default function Ikon({
  ad,
  boyut = 20,
}: {
  ad: string;
  boyut?: number;
}) {
  const yol = YOLLAR[ad];
  if (!yol) return null;
  return (
    <svg
      className="ikon"
      width={boyut}
      height={boyut}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: yol }}
    />
  );
}
