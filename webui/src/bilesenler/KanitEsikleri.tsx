import { useMemo } from "react";
import type { EsikSatiri } from "../api";
import { DASH, num, pct, score } from "../fmt";
import { Cip, Kart, Not, Pbar } from "./Ui";

/* ---- Kanit esikleri panosu (2026-09-03) ----------------------------------
   2026-09-05'te OZET'TEN VERI YONETIMI'NE TASINDI (Hakan: "kanit esiklerini
   Veri Yonetimi'ne tasiyalim; ozellikleri kesinlikle degismesin, yalniz
   arayuz"). Yalniz YUZEY degisti: satirlar yine odds_sim/esikler.py'den
   gelir (monitor ile AYNI fonksiyon), sabitlere ve satir kumesine
   dokunulmadi; SPA yeni sayi URETMEZ, gelen satiri bicimler. Bilesen
   sayfadan bagimsizdir — hangi sayfada cizildigi sayfanin karari,
   satirlarin anlami sunucunun.

   Grup kodu -> Turkce baslik. Sunucu ASCII etiket de gonderir (monitor ile
   ayni); tanimadigimiz kod o etikete duser, sessizce kaybolmaz. */
const ESIK_GRUP_AD: Record<string, string> = {
  kapi: "Canlıya geçiş kapısı (N + CLV + log-loss)",
  golge: "Gölge defter — 1X2 fiyat tavanı sınıfı (yeniden koşum eşiği)",
  korner: "Korner sınav protokolü (2026-09-01)",
  kart: "Kart sınav protokolü (2026-09-06)",
  loo: "LOO konsensüs protokolü (2026-09-03)",
  alt: "Alternate totals protokolü (2026-09-03)",
};

/** Sayac metni birime gore; olculemeyen satirda sunucunun ASCII ozeti.
 *  Sayilar fmt.ts'ten gecer (§3.4: virgullu ondalik, yuzde isareti sonda). */
function esikMetin(s: EsikSatiri): string {
  if (s.durum === "bilgi" || s.deger == null) return s.metin || DASH;
  switch (s.birim) {
    case "adet":
      return s.hedef == null ? num(s.deger, 0) : `${num(s.deger, 0)} / ${num(s.hedef, 0)}`;
    case "gun":
      return s.hedef == null
        ? `${num(s.deger, 0)} gün`
        : `${num(s.deger, 0)} / ${num(s.hedef, 0)} gün`;
    case "yuzde":
      return `${pct(s.deger, 0)} / ${pct(s.hedef, 0)}`;
    case "log":
      return `${pct(s.deger, 2, true)} / > 0`;
    case "logloss":
      return `${score(s.deger)} / ≤ ${num(s.hedef, 2)}`;
    default:
      return s.metin || DASH;
  }
}

const ESIK_DURUM: Record<EsikSatiri["durum"], [string, "ok" | "warn" | "muted"]> = {
  dolu: ["doldu", "ok"],
  bekliyor: ["bekliyor", "muted"],
  olculemedi: ["ölçülemedi", "warn"],
  bilgi: ["bilgi", "muted"],
};

/** Kanit esikleri karti (2026-09-03, Hakan: "bekleyen kanit esiklerini tek
 *  yuzeyde goster"). Proje sekiz ayri "esik dolunca karar" oyunu oynuyor ve
 *  bunlari yalniz zamanlanmis gorevler hatirliyordu — "kimse hatirlamaz"
 *  sinifi. KAPI DEGIL, SAYAC: satirlar odds_sim/esikler.py'den gelir,
 *  monitor ile AYNI fonksiyon; esikler kodun donmus sabitlerinden okunur.
 *  Sonuc buyuklugu (ROI/CLV farki) basilmaz — tek bakis kurali.
 *  Satir yoksa kart HIC cizilmez (Ozet'teki davranisla ayni). */
export default function KanitEsikleri({ satirlar }: { satirlar: EsikSatiri[] }) {
  /* Esik satirlari grup koduna gore, SUNUCU SIRASI korunarak (Map ekleme
     sirasi) — pano sirasi esikler.py'de sabittir, burada yeniden dizilmez. */
  const gruplar = useMemo(() => {
    const m = new Map<string, EsikSatiri[]>();
    for (const s of satirlar) {
      const liste = m.get(s.grup_kod) ?? [];
      liste.push(s);
      m.set(s.grup_kod, liste);
    }
    return Array.from(m.entries());
  }, [satirlar]);

  if (satirlar.length === 0) return null;

  return (
    <Kart
      baslik="Kanıt eşikleri"
      sag={
        <Cip tur="muted" nokta={false} kucuk>
          Kapı değil, sayaç
        </Cip>
      }
    >
      <div className="esik-izgara">
        {gruplar.map(([kod, satirlar]) => (
          <div key={kod} className="esik-grup">
            <div className="mini-baslik">
              {ESIK_GRUP_AD[kod] ?? satirlar[0].grup}
            </div>
            {satirlar.map((s) => (
              <div
                key={s.anahtar}
                className="esik-satir"
                title={`Kaynak: ${s.kaynak}`}
              >
                <div className="d-satir">
                  <span className="etiket">{s.ad}</span>
                  <span
                    className={
                      "deger mono" + (s.durum === "dolu" ? " pozitif" : "")
                    }
                  >
                    {esikMetin(s)}
                  </span>
                </div>
                <div className="esik-alt">
                  {s.oran != null ? (
                    <Pbar oran={s.oran} ok={s.durum === "dolu"} etiket={null} />
                  ) : (
                    <span />
                  )}
                  <Cip tur={ESIK_DURUM[s.durum][1]} kucuk>
                    {ESIK_DURUM[s.durum][0]}
                  </Cip>
                </div>
                {s.not && <div className="esik-not">{s.not}</div>}
              </div>
            ))}
          </div>
        ))}
      </div>
      <Not>
        Eşikler kodun dondurulmuş sabitlerinden okunur (N hedefi, CLV
        ön-şartları, Y-09 min-N üçlüsü, gölge raporunun yeniden koşum
        eşiği); hiçbiri elle yazılmaz. Bir sayacın dolması karar
        değildir: ilgili protokolün betiği koşulabilir hâle gelir,
        kararı o üretir. Sonuç büyüklüğü burada basılmaz — tek bakış
        kuralı sayaca bakmayı değil sonuca bakmayı yasaklar.
      </Not>
    </Kart>
  );
}
