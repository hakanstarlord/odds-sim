import { useEffect, useMemo, useState } from "react";
import { api, type RadarKarne, type RadarMac } from "../api";
import { LigArma } from "../bilesenler/Arma";
import TarihFiltresi from "../bilesenler/TarihFiltresi";
import { Bant, BosDurum, Cip, Kart, Not } from "../bilesenler/Ui";
import { useBugunAnahtari } from "../bugun";
import { DASH, damga, odds, pct } from "../fmt";
import {
  araliktaMi, damgaGunu, etkinAralik, gecerliMi, kesitAdres, kesitOku,
  type Kesit,
} from "../tarih";
import {
  adresOku as adresOkuGenel, adresYaz as adresYazGenel,
} from "../yonlendirme";

/** IY/MS Radari (2026-08-28, Hakan istegi; v1.1 ayni gun): "cevirme
 * (2/1, 1/2) ya da IY surprizi ihtimali en yuksek maclari filtreleyebilsek"
 * — maclar-arasi longshot SIRALAMA ekrani, Tahminler sayfasinin gorunumu.
 *
 * DEGER IDDIASI TASIMAZ ve tasiyamaz: ht_ft/ht_score icin oran AKISI yok,
 * `value._tradeable` False, kupon akisina yapisal kapali. "Model adil
 * orani" 1/p'dir; NESINE kolonu daily'nin yazdigi gunluk ICRA FIYATI
 * BILGISIDIR (anlik goruntu; EV/deger hesabi YAPILMAZ — iki sayi yan yana
 * konur, kiyas kullanicinindir). "Gecmis %" kolonu oran_egri arsiv
 * frekansidir (2026-08-30); ht_ft olasiligi ayni tarihten beri
 * oran-egrisi KARISIMLIDIR (+htft-c1e — saf modelin nadir-sinif
 * azimsamasina sinavla gecmis duzeltme). Karne, sonuclanan maclarda
 * sinif bazli tahmin-vs-gerceklesme: "bu ekrana ne kadar guveneyim"
 * sorusunun verisi.
 *
 * Adres yonetimi BU BILESENDE: sinif/lig/aralik-bas-bit anahtarlarini
 * kendisi okur-yazar (popstate dahil); Tahminler yalniz gorunum eksenini
 * tutar. Iki yazicinin ayni adresi farkli anahtar setleriyle ezmesi
 * boylece yapisal olarak imkansiz (Tahminler'in adres efekti radar
 * modunda calismaz).
 */

export const RADAR_SINIFLAR: { kod: string; ad: string }[] = [
  { kod: "cevirme", ad: "Çevirme (2/1 + 1/2)" },
  { kod: "2-1", ad: "2/1" },
  { kod: "1-2", ad: "1/2" },
  { kod: "X-1", ad: "X/1" },
  { kod: "X-2", ad: "X/2" },
  { kod: "1-X", ad: "1/X" },
  { kod: "2-X", ad: "2/X" },
  { kod: "iy21", ad: "İY 2-1" },
  { kod: "iy12", ad: "İY 1-2" },
  { kod: "iy22", ad: "İY 2-2" },
  { kod: "iydiger", ad: "İY Diğer (3+ gollü yarı)" },
];

const KARNE_SIRA = ["1/1", "1/X", "1/2", "X/1", "X/X", "X/2",
                    "2/1", "2/X", "2/2"];

export function radarSinifKodu(kod: string | null): string {
  return RADAR_SINIFLAR.some((s) => s.kod === kod) ? (kod as string) : "cevirme";
}

function sinifDegeri(m: RadarMac, kod: string): number | null {
  const p = (o: string) => m.iyms[o] ?? null;
  const s = (o: string) => m.iy_skor?.[o] ?? null;
  if (kod === "cevirme") {
    const a = p("2/1");
    const b = p("1/2");
    return a == null || b == null ? null : a + b;
  }
  if (kod === "iy21") return s("2-1");
  if (kod === "iy12") return s("1-2");
  if (kod === "iy22") return s("2-2");
  if (kod === "iydiger") return s("diger");
  return p(kod.replace("-", "/"));
}

/** Nesine kolonunun IY/MS anahtari; birlesik/IY-skor siniflarinda null —
 *  o siniflarin Nesine'de tekil karsiligi yok (IY skor marketi 2-2'yi
 *  'Diger' icinde toplar), kolon hic cizilmez. */
function nesineAnahtari(kod: string): string | null {
  if (kod === "cevirme" || kod.startsWith("iy")) return null;
  return kod.replace("-", "/");
}

/** "Benzer oran profili gecmisi" degeri: secili sinifin, macin 1X2 oran
 *  profiline dusen hucredeki tarihsel frekansi (oran_egri). Cevirme =
 *  2/1 + 1/2 toplami; IY-skor siniflari egri kapsami disi (null — kolon
 *  cizilmez); macin orani yoksa null (hucre "—", uydurma frekans yok). */
function gecmisDegeri(m: RadarMac, kod: string): number | null {
  const g = m.gecmis;
  if (!g || kod.startsWith("iy")) return null;
  if (kod === "cevirme") {
    const a = g["2/1"];
    const b = g["1/2"];
    return a == null || b == null ? null : a + b;
  }
  return g[kod.replace("-", "/")] ?? null;
}

function enOlasi(m: RadarMac): { ad: string; p: number } | null {
  let ad: string | null = null;
  let en = -1;
  for (const [k, v] of Object.entries(m.iyms)) {
    if (v != null && v > en) {
      en = v;
      ad = k;
    }
  }
  return ad == null ? null : { ad, p: en };
}

// Tahminler.macAdresi ile AYNI bicim. Oradan import etmek DONGUSEL olurdu
// (Tahminler bu dosyayi import ediyor); bicim ayrisirsa satir linki yanlis
// maca gider — degistiren iki yeri birden degistirmeli.
function macHref(lig: string, mac: number): string {
  const p = new URLSearchParams();
  p.set("sayfa", "tahminler");
  p.set("lig", lig);
  p.set("mac", String(mac));
  return "?" + p.toString();
}

function adresYazRadar(sinif: string, ligler: string[], kesit: Kesit,
                       degistir = false) {
  if (adresOkuGenel().sayfa !== "tahminler") return;
  adresYazGenel(
    {
      sayfa: "tahminler",
      gorunum: "radar",
      // varsayilan degerler adrese YAZILMAZ (kesitAdres sozlesmesi)
      sinif: sinif === "cevirme" ? null : sinif,
      lig: ligler.length ? ligler.join(",") : null,
      ...kesitAdres(kesit),
    },
    degistir,
  );
}

function ligParcala(v: string | null): string[] {
  return v ? v.split(",").filter(Boolean) : [];
}

export default function IymsRadar({
  onMacSec,
}: {
  /** Satir tiklamasi: tablo gorunumune gecip o macin detayini acar. */
  onMacSec: (lig: string, mac: number) => void;
}) {
  const ilk = adresOkuGenel();
  const [sinif, setSinif] = useState<string>(
    radarSinifKodu((ilk.sinif as string | null) ?? null));
  const [ligler, setLigler] = useState<string[]>(
    ligParcala((ilk.lig as string | null) ?? null));
  const [kesit, setKesit] = useState<Kesit>(() => kesitOku(ilk, "gelecek"));
  const [maclar, setMaclar] = useState<RadarMac[] | null>(null);
  const [nesineDamga, setNesineDamga] = useState<string | null>(null);
  const [karne, setKarne] = useState<RadarKarne | null>(null);
  const [hata, setHata] = useState<string | null>(null);
  const [deneme, setDeneme] = useState(0);

  useEffect(() => {
    let iptal = false; // H5 kalibi: bayat yanit yenisini ezmesin
    api
      .radar()
      .then((d) => {
        if (iptal) return;
        setMaclar(d.maclar);
        setNesineDamga(d.nesine_damga);
        setKarne(d.karne);
        setHata(null);
      })
      .catch((e: unknown) => {
        if (iptal) return;
        console.error(e);
        setHata("Radar verisi alınamadı. Bağlantı ya da sunucu geçici olarak yanıt vermiyor.");
      });
    return () => {
      iptal = true;
    };
  }, [deneme]);

  // geri/ileri: durum ZATEN adreste — yalniz senkronla, yazma (Tahminler'in
  // popstate dinleyicisi gorunum eksenini ayni olaydan senkronlar; sira
  // belirsiz oldugu icin guard sart)
  useEffect(() => {
    const dinle = () => {
      const a = adresOkuGenel();
      if (a.sayfa !== "tahminler" || a.gorunum !== "radar") return;
      setSinif(radarSinifKodu((a.sinif as string | null) ?? null));
      setLigler(ligParcala((a.lig as string | null) ?? null));
      setKesit(kesitOku(a, "gelecek"));
    };
    window.addEventListener("popstate", dinle);
    return () => window.removeEventListener("popstate", dinle);
  }, []);

  const sec = (yeniSinif: string, yeniLigler: string[], yeniKesit: Kesit) => {
    setSinif(yeniSinif);
    setLigler(yeniLigler);
    setKesit(yeniKesit);
    adresYazRadar(yeniSinif, yeniLigler, yeniKesit, false);
  };

  // Pencere TEK yerde hesaplanir ve filtre bilesenine PROP gecer (H7);
  // `bugun` bagimliligi gun sinirinda yeniden cizdirir.
  const bugun = useBugunAnahtari();
  const tarihGecerli = gecerliMi(kesit);
  const aralik = useMemo(
    () => (tarihGecerli ? etkinAralik(kesit, "gelecek")
                        : { bas: null, bit: null }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [kesit.hazir, kesit.bas, kesit.bit, tarihGecerli, bugun],
  );

  const ligSecenekleri = useMemo(() => {
    const gorulen = new Map<string, string>();
    for (const m of maclar ?? []) {
      if (!gorulen.has(m.lig)) gorulen.set(m.lig, m.ad);
    }
    return [...gorulen.entries()].sort((a, b) => a[1].localeCompare(b[1], "tr"));
  }, [maclar]);

  // Suzme zinciri ARA SAYILARIYLA: bos ekranin SUCLUSU kanitlanabilir
  // olmali (Sonuclar dersi) — sinif, lig ve tarih ayri ayri olculur.
  const sinifli = (maclar ?? [])
    .map((m) => ({ m, deger: sinifDegeri(m, sinif) }))
    .filter((r): r is { m: RadarMac; deger: number } => r.deger != null);
  const ligli = ligler.length
    ? sinifli.filter((r) => ligler.includes(r.m.lig))
    : sinifli;
  const satirlar = ligli
    .filter((r) => araliktaMi(damgaGunu(r.m.tarih), aralik))
    .sort((a, b) => b.deger - a.deger);

  const nesKol = nesineAnahtari(sinif);
  // gecmis kolonu IY-skor siniflarinda cizilmez (egri yalniz 9-sinif IY/MS)
  const gecmisKol = !sinif.startsWith("iy");
  const sinifAd = RADAR_SINIFLAR.find((s) => s.kod === sinif)?.ad ?? sinif;
  const iySkorYok = sinif.startsWith("iy") && maclar != null
    && maclar.length > 0 && sinifli.length === 0;

  return (
    <>
      <div className="lig-secici" role="group" aria-label="İY/MS sınıfı">
        {RADAR_SINIFLAR.map((s) => (
          <button
            key={s.kod}
            type="button"
            aria-pressed={s.kod === sinif}
            className={"cip" + (s.kod === sinif ? " secili" : "")}
            onClick={() => sec(s.kod, ligler, kesit)}
          >
            {s.ad}
          </button>
        ))}
      </div>

      {ligSecenekleri.length > 1 && (
        <div className="lig-secici" role="group" aria-label="Lig">
          {ligSecenekleri.map(([kod, ad]) => {
            const secili = ligler.includes(kod);
            return (
              <button
                key={kod}
                type="button"
                aria-pressed={secili}
                className={"cip" + (secili ? " secili" : "")}
                onClick={() => {
                  // bos secim = HEPSI (Deger Analizi sozlesmesi)
                  const yeni = secili
                    ? ligler.filter((l) => l !== kod)
                    : [...ligler, kod];
                  sec(sinif, yeni, kesit);
                }}
              >
                <LigArma lig={kod} boyut={18} />
                {ad}
              </button>
            );
          })}
        </div>
      )}

      <div className="filtre-alan genis" style={{ marginBottom: 12 }}>
        <TarihFiltresi
          kesit={kesit}
          setKesit={(k) => sec(sinif, ligler, k)}
          yon="gelecek"
          etiket="Maç tarihi"
          ad="radar-tarih"
          aralik={aralik}
        />
      </div>

      {!tarihGecerli && (
        <Bant tur="uyari">
          Tarih aralığı ters (başlangıç bitişten sonra) — filtre
          uygulanmadı; liste tüm maçları gösteriyor.
        </Bant>
      )}

      {hata && (
        <Bant tur="hata">
          {hata}{" "}
          <button
            className="btn"
            style={{ marginLeft: 8 }}
            onClick={() => setDeneme((d) => d + 1)}
          >
            Yeniden dene
          </button>
        </Bant>
      )}

      {maclar == null && !hata && (
        <Kart baslik="İY/MS Radarı">
          <div
            role="status"
            aria-label="Radar yükleniyor"
            style={{ display: "grid", gap: 6 }}
          >
            {Array.from({ length: 7 }, (_, i) => (
              <div key={i} className="iskelet" style={{ height: 40 }} aria-hidden="true" />
            ))}
          </div>
        </Kart>
      )}

      {maclar != null && maclar.length === 0 && (
        <BosDurum
          ikon="takvim"
          baslik="Radar için yaklaşan maç yok"
          detay="İY/MS tahminleri günlük rutinle üretilir; yaklaşan fikstür geldiğinde bu liste dolar."
        />
      )}

      {iySkorYok && (
        <BosDurum
          ikon="takvim"
          baslik="İY skor tahmini henüz üretilmedi"
          detay="İY skor ekseni bir sonraki tahmin üretiminde eklenir — Veri Yönetimi'nden 'tahmin üret' ile erken de tetiklenebilir. Diğer sınıflar bu beklemeden etkilenmez."
        />
      )}

      {/* Bos ekranin suclusu: lig suzgeci istemcide oldugu icin KESIN
          bilinir; tarih dalinda "sezonda mac var" IDDIA EDILMEZ. */}
      {maclar != null && maclar.length > 0 && !iySkorYok
        && sinifli.length > 0 && ligli.length === 0 && (
        <BosDurum
          ikon="takvim"
          baslik="Seçili liglerde maç yok"
          detay="Lig çiplerini genişletin — diğer liglerde bu sınıf için satır var."
        />
      )}
      {ligli.length > 0 && satirlar.length === 0 && (
        <BosDurum
          ikon="takvim"
          baslik="Seçilen tarih aralığında maç yok"
          detay="Tarih filtresini genişletin — aralık dışında bu sınıf için satır var."
        />
      )}

      {satirlar.length > 0 && (
        <Kart
          baslik="İY/MS Radarı"
          sag={
            <Cip tur="muted" nokta={false} kucuk>
              {satirlar.length} maç
            </Cip>
          }
        >
          <div className="tablo-sar">
            <table>
              <thead>
                <tr>
                  <th>Maç</th>
                  <th>Lig</th>
                  <th>Kickoff</th>
                  <th className="sag">P({sinifAd})</th>
                  <th className="sag">Model adil oranı</th>
                  {gecmisKol && (
                    <th
                      className="sag"
                      title="Benzer 1X2 oran profilli geçmiş maçlarda (158 bin maçlık arşiv, 2000-2023) bu sonucun görülme sıklığı — değer iddiası değil, tarihsel frekans"
                    >
                      Geçmiş %
                    </th>
                  )}
                  {nesKol && <th className="sag">Nesine</th>}
                  <th className="sag">En olası İY/MS</th>
                </tr>
              </thead>
              <tbody>
                {satirlar.map(({ m, deger }) => {
                  const olasi = enOlasi(m);
                  const nes = nesKol ? m.nesine?.[nesKol] : undefined;
                  return (
                    <tr
                      key={m.id}
                      className="tiklanir"
                      onClick={(e) => {
                        if (e.metaKey || e.ctrlKey || e.shiftKey) return;
                        onMacSec(m.lig, m.id);
                      }}
                    >
                      <td>
                        {/* GERCEK baglanti: orta tik / yeni sekme /
                            klavye erisimi (Tahminler satir kalibi) */}
                        <a
                          href={macHref(m.lig, m.id)}
                          aria-label={`${m.ev} - ${m.dep} maç detayı`}
                          style={{
                            display: "block",
                            color: "inherit",
                            textDecoration: "none",
                          }}
                          onClick={(e) => {
                            if (e.metaKey || e.ctrlKey || e.shiftKey
                                || e.button !== 0) return;
                            e.preventDefault();
                            onMacSec(m.lig, m.id);
                          }}
                        >
                          {m.ev} — {m.dep}
                        </a>
                      </td>
                      <td>
                        <LigArma lig={m.lig} boyut={18} /> {m.ad}
                      </td>
                      <td className="mono">
                        {m.tarih ? damga(m.tarih) : DASH}
                      </td>
                      <td className="sag mono">{pct(deger, 1)}</td>
                      <td className="sag mono">{odds(1 / deger)}</td>
                      {gecmisKol && (
                        <td className="sag mono">
                          {(() => {
                            const gv = gecmisDegeri(m, sinif);
                            return gv == null ? DASH : pct(gv, 1);
                          })()}
                        </td>
                      )}
                      {nesKol && (
                        <td className="sag mono">
                          {nes ? (
                            <>
                              {odds(nes.oran)}
                              {nes.mbs > 1 && (
                                <span
                                  className="rozet-not"
                                  style={{ marginLeft: 6 }}
                                  title="İddaa minimum bahis sayısı — tekli oynanamaz"
                                >
                                  MBS {nes.mbs}
                                </span>
                              )}
                            </>
                          ) : DASH}
                        </td>
                      )}
                      <td className="sag mono">
                        {olasi ? `${olasi.ad} (${pct(olasi.p, 0)})` : DASH}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Not>
            Bu ekran değer iddiası taşımaz: sıralama model olasılığıdır
            (İY/MS tahmini, saf modelin nadir sınıfları azımsadığı F2
            ölçümüyle sabit olduğundan, oran-arşivi karışımı taşır —
            +htft-c1e), &quot;model adil oranı&quot; 1/p&apos;dir ve piyasa oranı
            değildir; bu marketlerin oran akışı yoktur, kuponlara girmez.
            Platform İY/MS marjı yüksektir (~%30 ölçüldü) — uzun vadede bu
            marj yenilmez; küçük, kaybı üzmeyecek eğlence bahisleri için
            bir filtredir.
            {gecmisKol && (
              <>
                {" "}&quot;Geçmiş %&quot; kolonu, benzer 1X2 oran profilli
                geçmiş maçlarda bu sonucun görülme sıklığıdır (158 bin
                maçlık donuk arşiv) — tarihsel frekanstır, değer iddiası
                değildir; maçın oranı henüz çekilmemişse boştur.
              </>
            )}
            {nesKol && (
              <>
                {" "}Nesine kolonu günlük rutinin anlık görüntüsüdür
                {nesineDamga ? ` (${damga({ iso: nesineDamga, tam: true })})`
                             : ""}{" "}
                ve İY/MS her maçta açılmaz — boş hücre normaldir.
              </>
            )}
          </Not>
        </Kart>
      )}

      {karne != null && karne.n > 0 && (
        <details className="katlanir" style={{ marginTop: 14 }}>
          <summary>Radar karnesi — sınıf bazlı tahmin vs gerçekleşme
            ({karne.n} sonuçlanmış maç)</summary>
          {karne.n < 50 && (
            <Not>
              Örneklem küçük ({karne.n} maç) — paylar gürültülüdür, karne
              zamanla dolar.
            </Not>
          )}
          <div className="tablo-sar">
            <table>
              <thead>
                <tr>
                  <th>Sınıf</th>
                  <th className="sag">Gerçekleşen</th>
                  <th className="sag">Pay</th>
                  <th className="sag">Ort. tahmin</th>
                </tr>
              </thead>
              <tbody>
                {KARNE_SIRA.filter((s) => karne.siniflar[s]).map((s) => {
                  const v = karne.siniflar[s];
                  return (
                    <tr key={s}>
                      <td className="mono">{s}</td>
                      <td className="sag mono">{v.gercek}</td>
                      <td className="sag mono">
                        {v.pay == null ? DASH : pct(v.pay, 1)}
                      </td>
                      <td className="sag mono">
                        {v.tahmin_ort == null ? DASH : pct(v.tahmin_ort, 1)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Not>
            Nadir sınıflarda gerçekleşmenin ortalama tahminin ÜSTÜNDE
            çıkması beklenir — modelin ölçülmüş azımsaması (F2). Büyük
            sapmalar örneklem doldukça anlam kazanır.
          </Not>
        </details>
      )}
    </>
  );
}
