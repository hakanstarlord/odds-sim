import type { AcikKupon } from "../api";

/* ---- Maruziyet rozeti (2026-09-05, Hakan) ---------------------------------
   Rozet MAÇ bazlidir, secim bazli degil: API `maruziyet`i "bu macta acik
   kupon var mi" diye hesaplar (coupon.open_match_ids). Eski metin "AÇIK
   KUPON" korner satirinda "bu secim oynandi" diye okunuyordu — Rayo–Racing'de
   acik kupon Alt 2,5 iken Korner 10,5 Ust satiri rozet tasiyordu ve
   Kuponlarim'a gidince baska market gorunuyordu. Yeni metin macin durumunu
   soyler ("MAÇTA KUPON VAR"), ustune gelince / detay panelinde acik kuponun
   numarasi ve secimi yazilir (`acik_kuponlar`, coupon.open_legs_by_match —
   tek kaynak). KURAL DEGISMEDI: ayni maca ikinci kupon acilmaz (2026-08-13
   portfoy karari); yalniz rozetin sozu duzeltildi. */

/** "№079 · Üst/Alt · Alt 2,5" — Kuponlarim'in numara bicimiyle ayni
 *  (uc hane, sifir dolgulu). Liste bossa bos dize: rozet yine cizilir ama
 *  gerekce yazilamaz (API alani tasimiyorsa — eski surum). */
export function acikKuponMetni(kuponlar: AcikKupon[] | undefined): string {
  return (kuponlar ?? [])
    .map((k) => `№${String(k.id).padStart(3, "0")} · ${k.market_ad} · ${k.secim_ad}`)
    .join(" · ");
}

export default function MaruziyetRozeti({ kuponlar }: { kuponlar: AcikKupon[] | undefined }) {
  const ref = acikKuponMetni(kuponlar);
  const baslik = ref
    ? `Bu maçta açık kupon var: ${ref} — bu seçim değil. Aynı maça ikinci kupon açılmaz (portföy kuralı).`
    : "Bu maçta açık kupon var; aynı maça ikinci kupon açılmaz (portföy kuralı).";
  return (
    <span className="rozet-maruz" title={baslik} aria-label={baslik}>
      MAÇTA KUPON VAR
    </span>
  );
}
