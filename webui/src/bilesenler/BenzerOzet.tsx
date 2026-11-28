import { useState } from "react";
import type { BenzerBlok } from "../api";
import { DASH, num, odds, pct, signed } from "../fmt";
import { Not } from "./Ui";

/** Benzer oranli gecmis maclarin ortak govdesi (2026-08-30): ozet
 *  frekans satiri + en sik skorlar + katlanir IY/MS dagilimi + en yakin
 *  ornek maclar + durustluk dipnotu. IKI tuketici: mac detayindaki
 *  BenzerKart ve Oran Arama gorunumu — ayni icerik iki yerde ayri
 *  yazilirsa dipnot/sinif setleri sessizce ayrisirdi (tazelik bloklarinin
 *  "ayni kavram iki yuzeyde farkli" dersi).
 *  Deger iddiasi TASIMAZ; dipnot 74.070 maclik simulasyon sonucunu soyler.
 *  Tum yeni bloklar BETIMSELDIR (IY/MS, skorlar, yakinlik) — "sunu oyna"
 *  katmani arastirmada curudu ve buraya giremez. */

const ORNEK_KATLA = 8; // ilk gosterilen ornek sayisi (fazlasi dugmeyle)
const YON = ["1", "X", "2"] as const;

export default function BenzerOzet({
  b,
  giris,
}: {
  b: BenzerBlok;
  /** Not'un ilk cumlesi baglama gore degisir (mac karti / serbest arama). */
  giris: string;
}) {
  const [tumu, setTumu] = useState(false);
  const oz = b.ozet;
  // b365 havuzunda mesafe birimi HAM ORAN farkidir, genelde olasilik
  // profili — ayni sayiyi iki farkli birimle etiketlemek yalan olurdu.
  const b365 = b.birebir != null;
  // Hareket kolonu (2026-09-06): yalnız kapanis/ilk havuzunda çift var.
  const hareketVar = b.ornekler.some((o) => o.hareket != null);
  const hareketBaslik =
    b.tur === "ilk" ? "İlk→kapanış"
    : b.tur === "acilis" ? "Açılış→kapanış"
    : "Erken→kapanış";
  const hareketHucre = (o: BenzerBlok["ornekler"][number]) =>
    o.hareket == null ? (
      <span className="muted">{DASH}</span>
    ) : (
      // RENKSIZ: yon bir 'iyi/kotu' degil, paranin nereye gittigidir; yesil/kirmizi
      // (§3.2 pozitif EV / kayip) yanlis okutur — isaret ve title yeter.
      <span title={o.oranlar2 ? `${b.tur === "ilk" ? "Kapanış" : "Erken"}: ${o.oranlar2.map(odds).join(" / ")}` : undefined}>
        {signed(o.hareket * 100, 1)} p
      </span>
    );
  const ornekler =
    tumu || b.ornekler.length <= ORNEK_KATLA
      ? b.ornekler
      : b.ornekler.slice(0, ORNEK_KATLA);
  return (
    <>
      <div className="tablo-sar">
        <table>
          <caption className="gorunmez">
            Benzer 1X2 oran profilli geçmiş maçlarda sonuç frekansları
          </caption>
          <thead>
            <tr>
              <th className="sag">1</th>
              <th className="sag">X</th>
              <th className="sag">2</th>
              <th className="sag">Ü2,5</th>
              <th className="sag">Sürpriz</th>
              <th className="sag">2/1</th>
              <th className="sag">1/2</th>
              <th className="sag">Ort. gol</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td className="sag mono">{pct(oz.ms1, 0)}</td>
              <td className="sag mono">{pct(oz.msx, 0)}</td>
              <td className="sag mono">{pct(oz.ms2, 0)}</td>
              <td className="sag mono">{pct(oz.o25, 0)}</td>
              <td className="sag mono">{pct(oz.surpriz, 0)}</td>
              <td className="sag mono">{pct(oz.i21, 1)}</td>
              <td className="sag mono">{pct(oz.i12, 1)}</td>
              {/* num: ondalık VİRGÜL (§3.4) — ham sayı "2.58" basıyordu,
                  tarayıcıda ölçüldü (2026-08-30 genişleme turu) */}
              <td className="sag mono">{num(oz.ort_gol, 2)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {b.skorlar.length > 0 && (
        <div className="skor-frekans">
          <span className="etiket">En sık skorlar</span>
          {b.skorlar.map((s) => (
            <span key={s.skor} className="mono">
              {s.skor} {pct(s.pay, 0)}
            </span>
          ))}
          {b.skor_diger > 0 && (
            <span className="mono soluk">diğer {pct(b.skor_diger, 0)}</span>
          )}
        </div>
      )}
      {b.iyms && (
        <details className="katlanir" style={{ margin: "10px 0 0" }}>
          <summary>
            İY/MS dağılımı — bu komşularda ({b.n_iy} maç)
          </summary>
          <div className="tablo-sar">
            <table>
              <caption className="gorunmez">
                Benzer oranlı komşularda ilk yarı / maç sonu dağılımı
              </caption>
              <thead>
                <tr>
                  <th>İY \ MS</th>
                  {YON.map((ms) => (
                    <th key={ms} className="sag">
                      MS {ms}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {YON.map((iy) => (
                  <tr key={iy}>
                    <th scope="row">İY {iy}</th>
                    {YON.map((ms) => (
                      <td key={ms} className="sag mono">
                        {pct(b.iyms?.[`${iy}/${ms}`], 1)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      <div className="tablo-sar" style={{ marginTop: 10 }}>
        <table>
          <caption className="gorunmez">
            En yakın oran profilli örnek maçlar
          </caption>
          <thead>
            <tr>
              <th>Tarih</th>
              <th>Lig</th>
              <th>Maç</th>
              <th className="sag">İY</th>
              <th className="sag">MS</th>
              <th className="sag">1 / X / 2</th>
              {hareketVar && <th className="sag" title="Ev kazanma olasılığındaki değişim (puan); pozitif = para eve gitmiş">{hareketBaslik}</th>}
            </tr>
          </thead>
          <tbody>
            {ornekler.map((o, i) => (
              <tr key={i}>
                <td className="mono">{o.tarih}</td>
                <td title={o.lig}>{o.lig_ad ?? o.lig}</td>
                <td>
                  {o.ev} — {o.dep}
                  {o.birebir && <span className="rozet-not">birebir</span>}
                </td>
                <td className="sag mono nowrap">{o.iy ?? DASH}</td>
                <td className="sag mono nowrap">{o.skor}</td>
                {/* odds: her oran İKİ basamak virgüllü ("1,80") — ham
                    join "1.8 / 3.5 / 4" basıyordu (fiyat etiketi kuralı) */}
                <td className="sag mono nowrap">
                  {o.oranlar.map(odds).join(" / ")}
                </td>
                {hareketVar && <td className="sag mono nowrap">{hareketHucre(o)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {b.ornekler.length > ORNEK_KATLA && !tumu && (
        <button
          type="button"
          className="cip"
          style={{ marginTop: 8 }}
          onClick={() => setTumu(true)}
        >
          Tüm {b.ornekler.length} örneği göster
        </button>
      )}
      {b.ornekler_yeni && b.ornekler_yeni.length > 0 && (
        <div className="tablo-sar" style={{ marginTop: 10 }}>
          <table>
            <caption className="gorunmez">
              Canlı defterden en yakın oran profilli maçlar
            </caption>
            <thead>
              <tr>
                <th colSpan={hareketVar ? 7 : 6} style={{ textAlign: "left" }}>
                  {b365
                    ? "Yakın tarihli en yakınlar — arşiv kesiti sonrası, son"
                    : b.tur === "kapanis" || b.tur === "ilk"
                      ? "Kendi çekimimizden en yakınlar — son"
                      : "Canlı defterden en yakınlar — arşiv sonrası, son"}{" "}
                  {b.ek_son ?? DASH}
                </th>
              </tr>
              <tr>
                <th>Tarih</th>
                <th>Lig</th>
                <th>Maç</th>
                <th className="sag">İY</th>
                <th className="sag">MS</th>
                <th className="sag">1 / X / 2</th>
                {hareketVar && <th className="sag">{hareketBaslik}</th>}
              </tr>
            </thead>
            <tbody>
              {b.ornekler_yeni.map((o, i) => (
                <tr key={i}>
                  <td className="mono">{o.tarih}</td>
                  <td title={o.lig}>{o.lig_ad ?? o.lig}</td>
                  <td>
                    {o.ev} — {o.dep}
                  </td>
                  <td className="sag mono nowrap">{o.iy ?? DASH}</td>
                  <td className="sag mono nowrap">{o.skor}</td>
                  <td className="sag mono nowrap">
                    {o.oranlar.map(odds).join(" / ")}
                  </td>
                  {hareketVar && <td className="sag mono nowrap">{hareketHucre(o)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {b.hareket_n ? (
        <Not>
          Hareket ({hareketBaslik.toLowerCase()}): komşuların {num(b.hareket_n, 0)}'inde
          çift var, ortalama{" "}
          <span className="mono">{signed((b.hareket_ort ?? 0) * 100, 1)} puan</span>
          {" "}(pozitif = ev kazanma olasılığı kapanışa doğru arttı).
        </Not>
      ) : null}
      <Not>
        {giris} ({b.pencere} arşivi
        {!b365 && b.ek_n
          ? ` + canlı defter ${num(b.ek_n, 0)} maç, son ${b.ek_son ?? DASH}` +
            (b.ek_ikiz_n ? ` (${num(b.ek_ikiz_n, 0)}'i kendi çekimimizden, İY'siz)` : "")
          : ""}
        ; İY frekansları İY skoru bilinen{" "}
        {b.n_iy} maçtan).{" "}
        {b365 ? (
          <>
            Komşu yakınlığı — üç oranın toplam farkı: medyan{" "}
            <span className="mono">{num(b.mesafe.medyan, 2)}</span>, en uzak{" "}
            <span className="mono">{num(b.mesafe.maks, 2)}</span>.
          </>
        ) : (
          <>
            Komşu yakınlığı — 1X2 olasılık profili farkı: medyan ±
            <span className="mono">
              {num((b.mesafe.medyan ?? 0) * 100, 1)}
            </span>
            , en uzak ±
            <span className="mono">{num((b.mesafe.maks ?? 0) * 100, 1)}</span>{" "}
            puan.
          </>
        )}{" "}
        Fikir verir, değer iddiası taşımaz: bu frekansları kopyalayarak
        oynamak 74.070 maçlık simülasyonda her varyantta kaybettirdi —
        oranlar bu geçmişi zaten fiyatlıyor.
      </Not>
    </>
  );
}
