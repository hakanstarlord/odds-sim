import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  ApiHata,
  type ButceSenaryoYaniti,
  type ButceYaniti,
  type SenaryoSatiri,
} from "../api";
import {
  Bant,
  BosDurum,
  Cip,
  type DurumTuru,
  Kart,
  Kpi,
  KpiIzgara,
  Not,
  SayfaBasligi,
  Yukleniyor,
} from "../bilesenler/Ui";
import { DASH, num, pct, tl } from "../fmt";
import { adresOku, adresYaz } from "../yonlendirme";

// Grafik kutuphanesi YOK (CSP dis kaynagi yasakliyor) — elle SVG.
// ust/alt bosluklar §8.6 icin BUYUDU: yuzdelik cizgileri artik AD + DEGER
// (iki satir) tasiyor ve alt seride eksen basligi var. Olculer viewBox
// birimindedir; dar ekranda grafik `.grafik-sar` kabinda yatay kayar.
const H = { w: 720, h: 264, sol: 46, sag: 18, ust: 40, alt: 48 };

/** §9.5: kullaniciya HAM exception yazilmaz.
 *
 * Sunucunun kural reddi 4xx + ACIK mesajla gelir ve aynen gecer (bu
 * projede kural mesaji kullanicinin kararini degistirir); ag koparsa
 * teknik metin yerine tek cumle. Deger/Ozet ile ayni kalip. */
function hataMetni(e: unknown): string {
  return e instanceof ApiHata ? e.detay : "Sunucuya ulaşılamadı.";
}

/** butce.flow_status'un cip anahtarini §7.5 durum turune cevirir.
 *
 * Bilinmeyen anahtar "muted"a duser: yeni bir durum eklenirse arayuz
 * cizilmeye devam eder ama YANLIS renk uydurmaz. */
function durumTuru(kod: string): DurumTuru {
  return kod === "ok" || kod === "info" || kod === "warn" || kod === "bad"
    ? kod
    : "muted";
}

/** Isaret bazli KPI vurgusu (§7.2 "notr beyaz; pozitif yesil"). */
function isaretTuru(
  v: number | null | undefined,
): "pozitif" | "negatif" | undefined {
  if (v == null || v === 0) return undefined;
  return v > 0 ? "pozitif" : "negatif";
}

export default function Butce() {
  const ilk = adresOku();
  const [defter, setDefter] = useState<ButceYaniti | null>(null);
  const [senaryo, setSenaryo] = useState<ButceSenaryoYaniti | null>(null);
  // AYRI hata durumlari: agir senaryo ucu duserse ay defteri yine cizilir
  const [defterHata, setDefterHata] = useState<string | null>(null);
  const [senaryoHata, setSenaryoHata] = useState<string | null>(null);
  const [kasa, setKasa] = useState<number | null>(
    ilk.kasa != null ? Number(ilk.kasa) : null,
  );
  const turev = useRef(false);

  // §9.5 "yeniden dene aksiyonu". Iki uc AYRI tazelenir: agir senaryo ucu
  // duserken ay defterini (salt-SQL, <5 ms) bosuna yeniden cekmeyiz.
  const yukleDefter = useCallback(() => {
    setDefterHata(null);
    setDefter(null);
    api
      .butce()
      .then(setDefter)
      .catch((e: unknown) => setDefterHata(hataMetni(e)));
  }, []);
  const yukleSenaryo = useCallback(() => {
    setSenaryoHata(null);
    setSenaryo(null);
    api
      .butceSenaryo()
      .then(setSenaryo)
      .catch((e: unknown) => setSenaryoHata(hataMetni(e)));
  }, []);

  useEffect(() => {
    yukleDefter();
    yukleSenaryo();
  }, [yukleDefter, yukleSenaryo]);

  useEffect(() => {
    const dinle = () => {
      const a = adresOku();
      turev.current = true;
      setKasa(a.kasa != null ? Number(a.kasa) : null);
    };
    window.addEventListener("popstate", dinle);
    return () => window.removeEventListener("popstate", dinle);
  }, []);

  const gercek = senaryo?.kasa ?? defter?.kasa ?? null;
  const satirlar = senaryo?.senaryolar ?? [];
  // Adresteki kasa merdivende yoksa GERCEK kasaya duseriz — yarim gorunum
  // yerine sessiz kayip olurdu (scenario_slice tam esitlik ister).
  const gecerli =
    kasa != null && satirlar.some((s) => s.kasa === kasa) ? kasa : gercek;
  const secili: SenaryoSatiri | null =
    satirlar.find((s) => s.kasa === gecerli) ?? null;
  const senaryoModu = gecerli != null && gercek != null && gecerli !== gercek;
  // §9.1: GECICI yukleme, KALICI veri yoklugu gibi sunulmaz. Bu pencerede
  // (olculdu: senaryo ucu soguk 0,203 sn) sayfa eskiden "akis verisi yok"
  // ve "0 simule ay" yaziyordu — ikisi de o an YANLISTI.
  const senaryoYukleniyor = !senaryo && !senaryoHata;
  const kasaYok = defter != null && !(defter.kasa != null && defter.kasa > 0);
  const akisBozuk = Boolean(defter?.akis_hata) || senaryoHata != null;

  useEffect(() => {
    // Sayfa sahipligi kilidi: aktif sayfa bu degilse adrese HIC dokunma
    // (yoksa geri tusunun getirdigi adresi ezeriz).
    if (adresOku().sayfa !== "butce") return;
    if (satirlar.length === 0) return; // veri gelmeden adres yazma
    const gecersiz = kasa != null && !satirlar.some((s) => s.kasa === kasa);
    adresYaz(
      // Varsayilan (gercek kasa) adrese YAZILMAZ: anahtar hic acilmaz.
      { sayfa: "butce", kasa: senaryoModu ? String(gecerli) : null },
      turev.current || gecersiz, // gecersiz duzeltme TUREV yazimdir
    );
    turev.current = false;
  }, [kasa, gecerli, senaryoModu, satirlar.length]);

  return (
    <>
      {/* §6: baslik SOLDA, durum cipi SAG USTTE — eskiden ciplak <h1> idi.
          YESIL CIP YOK ve bilerek: bu sayfanin kaynagi TARIHSEL backtest
          akisidir, "guncel" diye bir durumu yoktur; yesil yakmak olcusu
          olmayan bir tazelik iddiasi olurdu (§6 son iki madde). Cip yalniz
          BOZUK durumlari soyler — "Kasa tanimsiz" v1 ile birebir
          (app.py:2867 status=("Kasa tanımsız","muted")). */}
      <SayfaBasligi
        baslik="Bütçe ve Kasa Planı"
        alt={
          <>
            Kasa büyüklüğüne göre risk, kapsam ve aylık sonuç dağılımı —{" "}
            <strong>salt göstergedir</strong> — kasa kenar çubuğundan
            güncellenir, bu sayfadaki seçici yalnız görünümü değiştirir.
          </>
        }
        sag={
          kasaYok ? (
            <Cip tur="muted">Kasa tanımsız</Cip>
          ) : akisBozuk ? (
            <Cip tur="warn">Simülasyon akışı yok</Cip>
          ) : null
        }
      />

      {defterHata && (
        <Bant tur="hata">
          Ay defteri alınamadı — {defterHata}{" "}
          <button
            type="button"
            className="btn btn-ikincil"
            onClick={yukleDefter}
          >
            Yeniden dene
          </button>
        </Bant>
      )}
      {senaryoHata && (
        <Bant tur="hata">
          Kasa senaryoları hesaplanamadı — {senaryoHata} Ay defteri aşağıda
          çizilmeye devam eder.{" "}
          <button
            type="button"
            className="btn btn-ikincil"
            onClick={yukleSenaryo}
          >
            Yeniden dene
          </button>
        </Bant>
      )}
      {/* §9.1: nihai bilesenin boyutunu koruyan iskelet */}
      {!defter && !defterHata && <Yukleniyor boy={160} />}

      {satirlar.length > 0 && (
        <>
          {/* §7.4 "Label her zaman gorunur; placeholder label yerine
              gecmez": etiket eskiden yalniz `aria-label`daydi, ekranda
              hicbir sey yazmiyordu. */}
          <div className="mini-baslik" id="kasa-secici-etiket">
            İncelenen kasa (yalnız görünüm)
          </div>
          {/* role="tablist"/"tab" YANLISTI: ortada `tabpanel` ve
              `aria-controls` yok, ekran okuyucuya var olmayan bir sekme
              yapisi bildiriliyordu. Dogru sozlesme acik/kapali durum tasiyan
              DUGME GRUBUDUR (§10). */}
          <div
            className="lig-secici"
            role="group"
            aria-labelledby="kasa-secici-etiket"
          >
            {satirlar.map((s) => (
              <button
                key={s.kasa ?? 0}
                type="button"
                aria-pressed={s.kasa === gecerli}
                className={"cip" + (s.kasa === gecerli ? " secili" : "")}
                onClick={() => setKasa(s.kasa)}
              >
                {tl(s.kasa)}
                {s.mevcut && <span className="cip-ek"> · mevcut</span>}
              </button>
            ))}
          </div>
        </>
      )}

      {defter && (
        <>
          {/* §7.2: ikon / mikro etiket / ana deger / alt aciklama. Ikon
              atamasi v1 ile BIREBIR (app.py:2917 icons=["kasa","kalkan",
              "dalga","dilim"]) — iki panel ayni karti farkli ikonla
              cizerse "ayni urun" hissi kirilir. */}
          <KpiIzgara>
            <Kpi
              etiket="İncelenen kasa"
              ikon="kasa"
              deger={gecerli ? tl(gecerli) : DASH}
              alt={
                senaryoModu
                  ? `senaryo — gerçek kasan ${tl(gercek)}`
                  : gercek
                    ? "gerçek kasa (kenar çubuğundan)"
                    : "kenar çubuğundan ayarla"
              }
            />
            <Kpi
              etiket="İlk bahis eşiği"
              ikon="kalkan"
              deger={tl(defter.esikler.ilk_bahis)}
              alt={`${tl(defter.platform.min)} ÷ ${pct(defter.esikler.kelly_tavan, 2)} tavan`}
            />
            <Kpi
              etiket="Tarihsel akış kapsamı"
              ikon="dalga"
              deger={senaryoYukleniyor ? DASH : pct(secili?.kapsam, 0)}
              alt={
                senaryoYukleniyor
                  ? "hesaplanıyor…"
                  : secili
                    ? `~${num(secili.ayak_ay, 0)} ayak/ay · eşik ${pct(defter.esikler.kapsam_cizgisi, 0)}`
                    : senaryoHata
                      // Gecici hesap arizasi ile KALICI veri yoklugu ayni
                      // cumleyle anlatilmamali.
                      ? "hesaplanamadı"
                      : "akış verisi yok"
              }
              tur={
                secili?.kapsam != null &&
                defter.esikler.kapsam_cizgisi != null &&
                secili.kapsam >= defter.esikler.kapsam_cizgisi
                  ? "pozitif"
                  : undefined
              }
            />
            <Kpi
              etiket="Tipik ayda zarar olasılığı"
              ikon="dilim"
              deger={senaryoYukleniyor ? DASH : pct(secili?.p_zarar, 0)}
              alt={
                senaryoYukleniyor
                  ? "hesaplanıyor…"
                  : !senaryo
                    // `?? 0` UYDURMAYDI: hesap dusunce kart degeri `—`
                    // gosterirken alti "0 simüle ay" diyordu — iki alan
                    // birbiriyle celisiyor ve gecici bir ariza KALICI veri
                    // yoklugu gibi okunuyordu (§9.4).
                    ? "hesaplanamadı — yukarıdan yeniden deneyin"
                    : `${num(senaryo.sim_n, 0)} simüle ay · pozitif kenarla bile yüksektir`
              }
              // §8.6 kurali: "acik risk ve ZARAR OLASILIGI turuncudur".
              tur={secili?.p_zarar != null ? "uyari" : undefined}
            />
          </KpiIzgara>

          {senaryoModu && (
            <Bant tur="bilgi">
              <b>Senaryo görünümü:</b> aşağıdaki dağılım ve vurgulu satır{" "}
              {tl(gecerli)} kasaya aittir. Gerçek kasan {tl(gercek)} —{" "}
              <b>değişmedi</b>; gerçek kasa kenar çubuğundan güncellenir ve
              bu sayfada yazım yolu yoktur. “Bu ay” kartı her zaman gerçek
              kasayı gösterir.
            </Bant>
          )}

          {defter.kasa != null &&
            defter.esikler.ilk_bahis != null &&
            defter.kasa > 0 &&
            defter.kasa < defter.esikler.ilk_bahis && (
              <Bant>
                <b>Uyarı:</b> Kasa {tl(defter.esikler.ilk_bahis)} altında:{" "}
                {tl(defter.platform.min)} platform minimumuyla hiçbir seçim
                oynanamaz. Kasa eşiği aşınca akış kendiliğinden açılır.
              </Bant>
            )}

          {defter.akis_hata && (
            <Bant>
              <b>Simülasyon akışı okunamadı</b> ({defter.akis_hata.kod}):{" "}
              {defter.akis_hata.mesaj} Ay defteri aşağıda; projeksiyon ve kasa
              senaryoları bu yüzden çizilmiyor.
            </Bant>
          )}

          {defter.ay ? (
            <AyKarti d={defter} />
          ) : (
            /* §9.2: bos durumun NEDENI ve sonraki aksiyon gorunur olmali —
               eskiden kesikli kutuda duz metindi. */
            <BosDurum
              ikon="kasa"
              baslik="Kasa tanımsız — TL katmanı kapalı"
              detay="Kâğıt kupon akışı paydan bağımsız sürer; kasa kenar çubuğundan girilince ay defteri burada belirir."
            />
          )}

          {/* §9.1 "Grafik karti bos beyaz alan birakmaz": agir uc gelene
              kadar NIHAI BILESENIN boyutunda iskelet durur. */}
          {senaryoYukleniyor && (
            <Kart
              baslik="Kasa senaryoları"
              sag={
                <Cip tur="muted" nokta={false} kucuk>
                  hesaplanıyor
                </Cip>
              }
            >
              <Yukleniyor boy={240} />
            </Kart>
          )}

          {secili?.dagilim && (
            <Kart
              baslik="Tipik bir ayın kâr/zarar dağılımı"
              sag={
                <Cip tur="muted" nokta={false} kucuk>
                  {num(senaryo?.sim_n ?? 0, 0)} simülasyon · {tl(gecerli)}
                </Cip>
              }
            >
              <Histogram s={secili} />
              <Not>
                Sıfır çizgisinin solu zararda biten aylar. P5{" "}
                {tl(secili.p5, 0, true)} · medyan {tl(secili.medyan, 0, true)} ·
                P95 {tl(secili.p95, 0, true)}. Dağılımın geniş olması normaldir
                — tek ayın sonucuna bakıp müdahale edilmez (canlıya geçiş
                protokolüyle aynı ilke). Bu <em>simüle</em> bir dağılımdır,
                gerçekleşen defter değildir.
              </Not>
            </Kart>
          )}

          {satirlar.length > 0 && (
            <>
              <Kart
                baslik="Kasa senaryoları"
                sag={
                  <Cip tur="muted" nokta={false} kucuk>
                    tarihsel akış · simülasyon
                  </Cip>
                }
              >
                <div className="tablo-sar">
                  <table>
                    <thead>
                      {/* §7.6 "Sayisal kolonlar saga hizali; etiketler sola":
                          hizalama v1 ile birebir (app.py:3096
                          aligns=["l","r","r","r","r","r","r","l"]). */}
                      <tr>
                        <th>Kasa</th>
                        <th className="sag">Kapsam</th>
                        <th className="sag">Ayak/ay</th>
                        <th className="sag">Ort. bahis</th>
                        <th className="sag">P(ay zararda)</th>
                        <th className="sag">Ay bandı (P5 / medyan / P95)</th>
                        <th className="sag">
                          MDD ({senaryo?.ufuk_ay ?? 12} ay, blok)
                        </th>
                        <th>Durum</th>
                      </tr>
                    </thead>
                    <tbody>
                      {satirlar.map((s) => (
                        <tr
                          key={s.kasa ?? 0}
                          className={s.kasa === gecerli ? "secili" : undefined}
                          aria-current={s.kasa === gecerli ? "true" : undefined}
                        >
                          <td className="mono nowrap">{tl(s.kasa)}</td>
                          <td className="sag mono">{pct(s.kapsam, 0)}</td>
                          <td className="sag mono">{num(s.ayak_ay, 0)}</td>
                          <td className="sag mono">{tl(s.ort_bahis)}</td>
                          <td className="sag mono">
                            {s.p_zarar == null ? (
                              <span className="muted">akış kapalı</span>
                            ) : (
                              pct(s.p_zarar, 0)
                            )}
                          </td>
                          <td className="sag mono nowrap">
                            {s.p5 == null
                              ? DASH
                              : `${tl(s.p5, 0, true)} / ${tl(s.medyan, 0, true)} / ${tl(s.p95, 0, true)}`}
                          </td>
                          <td className="sag mono">{tl(s.blok.mdd_medyan, 0)}</td>
                          {/* §7.5: durum RENGI metni destekler, metnin
                              yerine gecmez — bos metinde cip hic cizilmez
                              (v1 app.py:3077 `if _dm else ""`); eskiden
                              metinsiz dolgulu bir cip ciziliyordu.
                              "Mevcut" §7.5 tablosunda ISMEN cyan satirinda. */}
                          <td className="nowrap">
                            {s.durum.metin && (
                              <Cip
                                tur={durumTuru(s.durum.cip)}
                                nokta={s.durum.cip !== "muted"}
                                kucuk
                              >
                                {s.durum.metin}
                              </Cip>
                            )}{" "}
                            {s.mevcut && (
                              <Cip tur="info" kucuk>
                                Mevcut
                              </Cip>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Kart>

              <Bant>
                <b>Uyarı:</b> Daha yüksek bahis tutarı riski otomatik olarak
                azaltmaz. Zarar olasılığını asıl düşüren geniş akış ve küçük
                paylardır; piyasa dalgalanması ve model belirsizliği nedeniyle
                kayıp olasılığı her kasada vardır.
              </Bant>

              {senaryo?.akis && (
                <Not>
                  <b>Kaynak:</b> kapılı ROI backtest akışı —{" "}
                  {num(senaryo.akis.ayak, 0)} ayak / {senaryo.akis.ay} ay /{" "}
                  {senaryo.akis.gun} maç günü, {senaryo.akis.ligler.length} lig
                  ({senaryo.akis.ligler.join(", ")}); pencere{" "}
                  {senaryo.akis.pencere_bas} → {senaryo.akis.pencere_son}. Market
                  bileşimi:{" "}
                  {senaryo.akis.market_dagilimi
                    .map((m) => `${m.ad} ${num(m.n, 0)}`)
                    .join(" · ")}
                  . GERÇEKLEŞEN maç sonuçlarıyla ve −{pct(senaryo.slip, 0)}/ayak
                  slippage ile simüle edilir — model olasılıkları kullanılmaz
                  (iyimserlik sızmaz). Ayak/ay üst sınırdır: pencere tavanı ve
                  maç başına tek kupon kısıtları simüle edilmez.
                  <br />
                  <b>Sabit-pay varsayımı:</b> bahis tutarları başlangıç
                  kasasından hesaplanır, kasa yolu üzerinde yeniden
                  ölçeklenmez ve sıfırda durma (ruin) modellenmez. Bu sayfadaki{" "}
                  <em>her simüle sayı</em> — P(zarar), ay bandı, MDD, su altı
                  süresi — bu idealizasyonla okunmalıdır. Canlı bahis payı ise
                  kayıt anında güncel kasadan hesaplanır.
                </Not>
              )}

              <details className="katlanir">
                <summary>Blok çekiliş (maç günü) ve su altı süresi</summary>
                <div className="not" style={{ marginTop: 0 }}>
                  Aşağıdaki <b>P(ay zararda)</b> ve <b>ay bandı</b> yukarıdaki
                  tablodakiyle aynı adı taşır ama <b>farklı çekilişten</b> gelir
                  (aynı günün ayakları birlikte çekilir, korelasyon dahil);
                  ikisi de doğrudur, ortalaması alınmaz.
                </div>
                <div className="tablo-sar">
                  <table>
                    <thead>
                      <tr>
                        <th>Kasa</th>
                        <th className="sag">P(ay zararda) — blok</th>
                        <th className="sag">Ay bandı (P5 / P95) — blok</th>
                        <th className="sag">MDD (medyan)</th>
                        <th className="sag">
                          Su altı süresi ({senaryo?.ufuk_ay ?? 12} ay içinde,
                          medyan / P95)
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {satirlar.map((s) => (
                        <tr
                          key={s.kasa ?? 0}
                          className={s.kasa === gecerli ? "secili" : undefined}
                        >
                          <td className="mono nowrap">{tl(s.kasa)}</td>
                          <td className="sag mono">
                            {s.blok.p_zarar == null ? (
                              <span className="muted">akış kapalı</span>
                            ) : (
                              pct(s.blok.p_zarar, 0)
                            )}
                          </td>
                          <td className="sag mono nowrap">
                            {s.blok.p5 == null
                              ? DASH
                              : `${tl(s.blok.p5, 0, true)} / ${tl(s.blok.p95, 0, true)}`}
                          </td>
                          <td className="sag mono">{tl(s.blok.mdd_medyan, 0)}</td>
                          <td className="sag mono nowrap">
                            {s.blok.sualti_medyan_ay == null
                              ? DASH
                              : `${num(s.blok.sualti_medyan_ay, 1)} / ${num(s.blok.sualti_p95_ay, 1)} ay`}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Not>
                  Bulgu: bu akışta blok çekiliş kuyruğu belirgin
                  derinleştirmedi (aynı gün korelasyonu zayıf) — asıl yeni bilgi
                  su altı süresidir: kasa zirvesinin altında geçirilen en uzun
                  süre. Bu normaldir ve müdahale nedeni değildir. P95 değerleri{" "}
                  {senaryo?.ufuk_ay ?? 12} aylık pencereye dayanır, yani gerçek
                  kuyruk daha uzun olabilir.
                </Not>
              </details>
            </>
          )}

          <Kart
            baslik="Veri yazan işlemler"
            sag={
              <Cip tur="muted" nokta={false} kucuk>
                nerede yapılır
              </Cip>
            }
          >
            <div className="not" style={{ marginTop: 0 }}>
              <strong>Bu sayfa</strong> salt okurdur: yukarıdaki kasa seçimi
              bir yazım yolu <em>değildir</em>, yalnız hangi senaryonun
              çizileceğini seçer. Kasanın kendisi kenar çubuğundan yazılır.
            </div>
            <div className="ikili">
              {defter.mutasyonlar.map((m) => (
                <div key={m.ad} className="d-satir">
                  <span className="etiket">
                    {m.ad}
                    <span className="muted"> — {m.aciklama}</span>
                  </span>
                  <Cip tur="muted" nokta={false} kucuk>
                    {m.yer}
                  </Cip>
                </div>
              ))}
            </div>
          </Kart>
        </>
      )}
    </>
  );
}

function AyKarti({ d }: { d: ButceYaniti }) {
  const ay = d.ay!;
  const proj = d.projeksiyon;
  return (
    <Kart
      baslik={`Bu ay — ${ay.etiket}`}
      sag={
        <Cip tur="muted" nokta={false} kucuk>
          gerçek kasa · {tl(d.kasa)}
        </Cip>
      }
    >
      {/* Ikonlar v1 ile birebir (app.py:2973 icons=["trend","uyari","onay",
          "pano","dilim"]). RENK: §7.2 "ayni satirda gereksiz yere birden
          fazla vurgu rengi kullanilmaz" derken §8.6 bu sayfa icin ACIKCA
          "pozitif ay sonucu yesil; ACIK RISK ve zarar olasiligi turuncudur"
          diyor — sayfa spesifikasyonu kazanir, vurgular gereksiz degil. */}
      <KpiIzgara>
        <Kpi
          etiket="Ay K/Z (sonuçlanan)"
          ikon="trend"
          deger={tl(ay.pnl, 0, true)}
          alt={
            d.onceki && d.onceki.sonuclanan > 0
              ? `önceki ay ${tl(d.onceki.pnl, 0, true)}`
              : "önceki ay: sonuçlanan kupon yok"
          }
          tur={isaretTuru(ay.pnl)}
        />
        <Kpi
          etiket="Açık risk"
          ikon="uyari"
          deger={tl(ay.acik.risk)}
          alt={`kasa payı ${pct(ay.acik.kasa_payi, 2)} · ${ay.acik.n_tum} açık kupon (tüm aylar)`}
          tur={(ay.acik.risk ?? 0) > 0 ? "uyari" : undefined}
        />
        <Kpi
          etiket="Sonuçlanan kupon"
          ikon="onay"
          deger={String(ay.sonuclanan)}
          alt={
            ay.sonuclanan
              ? `kazanma ${pct(ay.isabet, 0)} · slip ${tl(ay.pnl_slip, 0, true)}`
              : "sonuç bekleniyor"
          }
        />
        <Kpi
          etiket="Min altı (atlanırdı)"
          ikon="pano"
          deger={String(ay.skipped)}
          alt={
            ay.skipped_settled
              ? `${ay.skipped_settled} sonuçlandı · sanal K/Z ${tl(ay.skipped_pnl, 0, true)}`
              : `${tl(d.platform.min)}'ye yetmedi`
          }
        />
        {proj && !proj.ay_kapandi && (
          <Kpi
            etiket="Ayı ekside bitirme"
            ikon="dilim"
            deger={pct(proj.p_zarar, 0)}
            alt={`bant ${tl(proj.p5, 0, true)} … ${tl(proj.p95, 0, true)}`}
            // §8.6: zarar olasiligi turuncudur (v1'de de "sb-warn").
            tur="uyari"
          />
        )}
        {proj && proj.ay_kapandi && (
          /* Deger, ilk kartin K/Z'siyle AYNI sayidir ve orada zaten isaret
             rengini tasiyor — burada tekrar boyamak §7.2'nin "ayni satirda
             gereksiz vurgu" maddesine girer. */
          <Kpi
            etiket="Ay kapandı"
            ikon="dilim"
            deger={tl(ay.pnl, 0, true)}
            alt="kalan çekiliş yok — gösterilen K/Z kesinleşen defterdir"
          />
        )}
      </KpiIzgara>
      <Not>
        {proj && !proj.ay_kapandi && (
          <>
            Şu andan ay sonuna projeksiyon: sonuçlanan K/Z sabit; açık kuponlar
            ve kalan günlerin akışı (~{proj.n_kalan} ayak) tarihsel havuzdan
            çekilir — açık kuponların <b>kimliği değil sayısı</b> kullanılır,
            model olasılığı devreye girmez. Kötü bir ay tek başına müdahale
            nedeni değildir.{" "}
          </>
        )}
        Bu defter TL katmanıdır ve <b>kaynak ayrımı yapmaz</b>: otomatik rutinin
        ve elle açılan kuponların hepsi sayılır. Kanıt sayaçları (N, CLV)
        bundan ayrıdır ve yalnız otomatik akışı sayar. “Min altı” satırındaki
        sanal K/Z yalnız sonuçlanan kuponlardan birikir ve karar metriği
        değildir — taksitleri sürdürme motivasyonudur.
      </Not>
    </Kart>
  );
}

/** Ay sonu K/Z histogrami: isaret bazli renk + sifir cizgisi + yuzdelikler.
 *  Cizgiler ve cubuklar AYNI ornekten gelir (UI-02): ikisi de `s` satirinin
 *  alanlaridir, ayri secim adimi YOKTUR. */
function Histogram({ s }: { s: SenaryoSatiri }) {
  const d = s.dagilim!;
  const kenar = d.kenar.map((v) => v ?? 0);
  const adet = d.adet;
  const x0 = kenar[0];
  const x1 = kenar[kenar.length - 1];
  const yMax = Math.max(1, ...adet);
  const X = (v: number) =>
    x1 === x0
      ? H.sol
      : H.sol + ((v - x0) / (x1 - x0)) * (H.w - H.sol - H.sag);
  const Y = (n: number) => H.h - H.alt - (n / yMax) * (H.h - H.ust - H.alt);
  const taban = H.h - H.alt;
  const orta = (H.ust + taban) / 2;
  const cizgiler = [
    { ad: "P5", v: s.p5 },
    { ad: "Medyan", v: s.medyan },
    { ad: "P95", v: s.p95 },
  ].filter((c) => c.v != null) as { ad: string; v: number }[];
  // Uc noktalardaki etiket cizim alanindan tasmasin: KIRPILAN bir sayi
  // yanlis sayidir. Kenara yakinsa hiza kenara doner.
  const hiza = (x: number): "start" | "middle" | "end" =>
    x < H.sol + 34 ? "start" : x > H.w - H.sag - 34 ? "end" : "middle";

  return (
    <div className="grafik-sar">
      <svg
        className="grafik grafik-genis"
        viewBox={`0 0 ${H.w} ${H.h}`}
        role="img"
        aria-label={`Ay sonu kâr/zarar dağılımı: P5 ${tl(s.p5, 0, true)}, medyan ${tl(s.medyan, 0, true)}, P95 ${tl(s.p95, 0, true)}; zarar olasılığı ${pct(s.p_zarar, 0)}`}
      >
        {adet.map((n, i) => {
          const bas = kenar[i];
          const son = kenar[i + 1];
          const sinif =
            son <= 0 ? "neg" : bas >= 0 ? "poz" : "notr";
          return (
            <rect
              key={i}
              className={"hist-cubuk " + sinif}
              x={X(bas)}
              y={Y(n)}
              width={Math.max(1, X(son) - X(bas) - 0.5)}
              height={H.h - H.alt - Y(n)}
            >
              {/* §7.9 hover tooltip — kutuphanesiz, CSP'siz: SVG'nin kendi
                  <title>'i. Yeni sayi URETMEZ (§16), cubugun kendi sinirlarini
                  ve adedini yazar. */}
              <title>{`${tl(bas, 0, true)} … ${tl(son, 0, true)} · ${num(n, 0)} simüle ay`}</title>
            </rect>
          );
        })}
        {/* sifir cizgisi DUZ ve kalin; yuzdelik cizgileri KESIKLI — ikisi
            karismamali (referans kesikli sifir kullaniyordu) */}
        {x0 <= 0 && x1 >= 0 && (
          <line
            className="hist-sifir"
            x1={X(0)}
            y1={H.ust}
            x2={X(0)}
            y2={taban}
          />
        )}
        {cizgiler.map((c) => (
          <g key={c.ad}>
            <line
              className="hist-cizgi"
              x1={X(c.v)}
              y1={H.ust}
              x2={X(c.v)}
              y2={taban}
            />
            {/* §8.6: "P5, medyan ve P95 dikey cizgileri isim VE DEGER tasir."
                Deger `s`in kendi alanidir (grafigin altindaki notta da
                basiliyor) — frontend'de yeni sayi turetilmiyor. Iki satir:
                dar ekranda ad ve deger yan yana cakisirdi. */}
            <text
              className="hist-etiket"
              x={X(c.v)}
              y={H.ust - 22}
              textAnchor={hiza(X(c.v))}
            >
              {c.ad}
            </text>
            <text
              className="hist-etiket"
              x={X(c.v)}
              y={H.ust - 8}
              textAnchor={hiza(X(c.v))}
            >
              {tl(c.v, 0, true)}
            </text>
          </g>
        ))}
        <text className="eksen-yazi" x={H.sol} y={taban + 22}>
          {tl(x0, 0, true)}
        </text>
        <text className="eksen-yazi" x={H.w - H.sag} y={taban + 22} textAnchor="end">
          {tl(x1, 0, true)}
        </text>
        {/* §7.9: eksenin NE olctugu yaziliydi degildi — iki uc degeri okuyan
            kullanici y ekseninin adet mi olasilik mi oldugunu bilemiyordu. */}
        <text
          className="eksen-yazi"
          x={(H.sol + H.w - H.sag) / 2}
          y={H.h - 8}
          textAnchor="middle"
        >
          Ay sonu kâr/zarar (₺)
        </text>
        <text
          className="eksen-yazi"
          x={13}
          y={orta}
          textAnchor="middle"
          transform={`rotate(-90 13 ${orta})`}
        >
          Simüle ay
        </text>
      </svg>
    </div>
  );
}
