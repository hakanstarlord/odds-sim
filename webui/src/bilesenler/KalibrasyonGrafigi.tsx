/** Kalibrasyon sacilimi: sabit [0,1] alan + kesikli capraz. Nokta yaricapi
 *  gozlem sayisiyla buyur (v1 Altair size kodlamasinin karsiligi).
 *
 *  PAYLASILAN BILESEN: Ozet ve Kuponlarim ayni olcumu cizer. Kopyalansaydi
 *  iki sayfa ayni kalibrasyonu farkli olcekte/yaricapla gosterebilirdi —
 *  bu projenin tekrar eden hata sinifi ("iki yuzey, farkli kural").
 */

export type KalibNokta = {
  aralik: string;
  tahmin_ort: number | null;
  gerceklesen: number | null;
  adet: number;
};

const K = { w: 320, h: 320, sol: 44, sag: 12, ust: 12, alt: 34 };

export default function KalibrasyonGrafigi({
  noktalar,
}: {
  noktalar: KalibNokta[];
}) {
  const enBuyuk = Math.max(1, ...noktalar.map((n) => n.adet));
  const x = (v: number) => K.sol + v * (K.w - K.sol - K.sag);
  const y = (v: number) => K.h - K.alt - v * (K.h - K.ust - K.alt);
  return (
    <div className="grafik-sar">
      <svg
        // `grafik-genis` ALMAZ: o sinif dar ekranda 720px taban dayatir
        // ve bu SVG 320 birimlik KARE bir viewBox tasidigi icin 720x720'ye
        // sisiyordu (olcek 2,25 — eksen yazisi ~25px). Dar viewBox §17
        // tabanini kendiliginden geciyor.
        className="grafik"
        viewBox={`0 0 ${K.w} ${K.h}`}
        role="img"
        aria-label="Kalibrasyon saçılımı: modelin dediği olasılığa karşı gerçekleşme oranı (ayrıntı aşağıdaki tabloda)"
      >
        <line className="eksen" x1={K.sol} y1={K.ust} x2={K.sol} y2={K.h - K.alt} />
        <line
          className="eksen"
          x1={K.sol}
          y1={K.h - K.alt}
          x2={K.w - K.sag}
          y2={K.h - K.alt}
        />
        <line className="eksen-sifir" x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} />
        {noktalar.map((n) =>
          n.tahmin_ort == null || n.gerceklesen == null ? null : (
            <circle
              key={n.aralik}
              className="kalib-nokta"
              cx={x(n.tahmin_ort)}
              cy={y(n.gerceklesen)}
              r={4 + 5 * Math.sqrt(n.adet / enBuyuk)}
            />
          ),
        )}
        <text className="eksen-yazi" x={K.sol} y={K.h - 8}>
          modelin dediği →
        </text>
        <text
          className="eksen-yazi"
          x={12}
          y={K.ust + 10}
          transform={`rotate(-90 12 ${K.ust + 10})`}
        >
          gerçekleşen →
        </text>
      </svg>
    </div>
  );
}
