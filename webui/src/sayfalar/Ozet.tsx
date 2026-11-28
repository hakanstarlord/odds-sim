import MaruziyetRozeti, { acikKuponMetni } from "../bilesenler/MaruziyetRozeti";
import { useEffect, useMemo, useState } from "react";
import { api, type OzetYaniti } from "../api";
import Arma, { LigArma } from "../bilesenler/Arma";
import KalibrasyonGrafigi from "../bilesenler/KalibrasyonGrafigi";
import {
  Bant, BosDurum, Cip, DSatir, cipTuru, Kart, Kpi, KpiIzgara, Not,
  Pbar, SayfaBasligi, TumunuGoruntule, Yukleniyor,
} from "../bilesenler/Ui";
import { DASH, damga, num, odds, pct, score, signed, tl } from "../fmt";

type Secim = OzetYaniti["degerli_secimler"][number];

/* Kanit esikleri panosu 2026-09-05'te VERI YONETIMI'ne TASINDI (Hakan
   karari; yalniz yuzey degisti) — bilesenler/KanitEsikleri.tsx. /api/ozet
   artik `esikler` alani tasimaz; bu sayfa o karti cizmez. */

/** Ozet sayfasi (DESIGN.md §8.1).
 *
 * KUPON FISLERI: bir tur BILEREK dislanmisti (korumalari Kupon Oner'e
 * bagliydi ve o sayfa v2'de yoktu). Faz 2c'den sonra sayfa v2'de ve
 * korumalar SUNUCUDA; fisler geri geldi ama SALT GOSTERGE — kaydetme
 * Kupon Oner'dedir.
 *
 * Yapi §8.1'i izler: durum cipi -> KPI seridi -> sol deger tablosu /
 * sag model sagligi -> kupon onerileri -> yaklasan mac KARTLARI.
 */
export default function Ozet() {
  const [d, setD] = useState<OzetYaniti | null>(null);
  const [hata, setHata] = useState<string | null>(null);
  // §9.5 "yeniden dene aksiyonu": sayaci artirmak fetch'i yeniden kosar.
  const [deneme, setDeneme] = useState(0);

  useEffect(() => {
    let iptal = false;
    setHata(null);
    api
      .ozet()
      .then((y) => {
        if (!iptal) setD(y);
      })
      // §9.5: teknik ayrinti/stack trace ARAYUZDE GOSTERILMEZ. Eskiden
      // `String(e)` basiliyordu — kullaniciya "TypeError: Failed to fetch"
      // demek bilgi degil gurultudur, karsiligi olan aksiyon zaten tek.
      .catch(() => {
        if (!iptal) setHata("Özet verisi alınamadı.");
      });
    return () => {
      iptal = true;
    };
  }, [deneme]);

  const g = d?.kapilar;

  /* Yaklasan mac karti ile gunun degerli secimlerini match_id uzerinden
     eslestirir (v1 app.py `firsat.setdefault(p.match_id, p)` ile AYNI
     kural): liste EV'ye gore sirali geldigi icin bir maca ait ILK satir
     kazanir. Yeni sayi URETILMEZ — ayni yanittaki iki listeyi bagliyoruz. */
  const firsatlar = useMemo(() => {
    const m = new Map<number, Secim>();
    for (const s of d?.degerli_secimler ?? []) {
      if (!m.has(s.match_id)) m.set(s.match_id, s);
    }
    return m;
  }, [d]);

  return (
    <>
      {/* DESIGN.md §6: başlık SOLDA, durum çipi SAĞ ÜSTTE. Yeşil çip YALNIZ
          gerçekten güncel durumda — bayat oranlı lig varsa uyarıya düşer.
          §8.1 + §12: stadyum hero YALNIZ bu sayfada; dekordur, metin
          okunurluğunu azaltmaz (iki katmanlı gradyan başlığın arkasını
          karartır). */}
      <SayfaBasligi
        hero
        baslik="Özet"
        alt={
          <>
            Model, piyasa ve kupon performansına genel bakış — bu sayfa{" "}
            <strong>salt göstergedir</strong>; kupon kaydı{" "}
            <strong>Kupon Öner</strong> sayfasında yapılır.
          </>
        }
        /* Cipin OLCUSU veri tazeligidir, tarama hatasi DEGIL. Bir donem
           `basarisiz_ligler`den turetiliyordu: tarama basariliyken oranlar
           gunlerce bayat olsa bile yesil yaniyordu (§6 "yesil chip yalniz
           gercekten guncel"). Olcum /api/veri-yonetimi ile AYNI cagridir
           (panel.freshness_status) — ucuncu bir tazelik tanimi yazilmaz.
           Tarama hatasi kendi bandinda, asagida. */
        sag={
          d && (
            <Cip
              tur={cipTuru(d.tazelik.cip)}
              baslik={`Tazelik eşiği ${d.tazelik.esik_saat} saat`}
            >
              {d.tazelik.metin}
            </Cip>
          )
        }
      />

      {hata && (
        <Bant tur="hata">
          {hata}{" "}
          <button
            type="button"
            className="btn btn-ikincil"
            onClick={() => setDeneme((n) => n + 1)}
          >
            Yeniden dene
          </button>
        </Bant>
      )}
      {/* §9.1: nihai bilesenin boyutunu koruyan iskelet — uc ONBELLEKSIZ
          oldugu icin bu bosluk gercekten goruluyor. */}
      {!d && !hata && <Yukleniyor boy={160} />}

      {d && g && (
        <>
          <KpiIzgara>
            <Kpi
              etiket="Tahminli maç"
              ikon="takvim"
              deger={String(d.kpi.tahminli_mac)}
              alt={
                d.kpi.bugun_mac
                  ? `bugün ${d.kpi.bugun_mac} maç · ${d.kpi.bugun_lig} lig`
                  : "bugün maç yok"
              }
            />
            {/* Etiket "Değerli seçim" DEGIL "Yeni fırsat": sayi degeri degil
                ACILABILIRLIGI olcuyor (maruziyetliler dusuluyor), etiketle
                sayi ayni seyi soylemeli. */}
            <Kpi
              etiket="Yeni fırsat"
              ikon="deger"
              deger={String(d.kpi.yeni_firsat)}
              alt={
                d.kpi.maruziyetli
                  ? `${d.kpi.maruziyetli} maçta zaten kupon var`
                  : d.kpi.yeni_firsat
                    ? "kabul kapılarından geçen"
                    : "bugün aday yok"
              }
            />
            <Kpi etiket="Açık kupon" ikon="fis" deger={String(d.kpi.acik_kupon)} />
            {/* Etiket Kuponlarim v2 ile AYNI olmali: sayi BIRIM olceginde
                (kupon basina 1 birim), TL degil. Ciplak "Kâr/Zarar" yaninda
                kenar cubugunda "Kasa 10.000 ₺" durdugu icin TL sanilirdi ve
                iki v2 sayfasi ayni sayiya farkli ad verirdi. */}
            <Kpi
              etiket="Kâr/Zarar (birim)"
              ikon="trend"
              deger={signed(d.kpi.kar_zarar)}
              alt={
                d.kpi.sonuclanan
                  ? `ROI ${pct(d.kpi.roi, 1, true)} · kupon başına 1 birim`
                  : "sezon bekleniyor"
              }
              tur={
                d.kpi.kar_zarar == null || !d.kpi.sonuclanan
                  ? undefined
                  : d.kpi.kar_zarar >= 0
                    ? "pozitif"
                    : "negatif"
              }
            />
            <Kpi
              etiket="Model hazırlık"
              ikon="katman"
              oran={g.n / Math.max(1, g.n_target)}
              oranOk={g.n_ok}
              deger={`${g.n} / ${g.n_target}`}
              alt={
                g.ready
                  ? "üç kapı da yeşil"
                  : `canlıya geçiş kapısı ${g.gecen}/${g.kapi_sayisi}`
              }
              tur={g.ready ? "pozitif" : undefined}
            />
            {/* CLV karti KOSULLU: kapanis verisi yokken bos yuva
                gostermeye degmez, veri birikince kendiliginden belirir. */}
            {g.clv_n > 0 && (
              <Kpi
                etiket="CLV (otomatik ayaklar)"
                ikon="nabiz"
                deger={pct(g.clv_yuzde, 1, true)}
                alt={`${g.clv_n} ayak · kapanış kapsamı ${pct(g.clv_cov, 0)}`}
                tur={g.clv_ok ? "pozitif" : undefined}
              />
            )}
          </KpiIzgara>

          {/* §9.3 Stale: bayat veri turuncu BANT ile de belirtilir ve
              SONUCU yazilir — cipin tasimadigi bilgi budur (kisa liste
              "bugun firsat yok" degil "fiyat bayat" demek olabilir).
              'muted' (fikstur yok) bayatlik DEGILDIR, band cikmaz. */}
          {d.tazelik.cip === "warn" && (
            <Bant>
              {d.tazelik.metin} — tazelik eşiği {d.tazelik.esik_saat} saat; bu
              eşiği geçen maç+market değer analizine <b>hiç girmez</b>, yani
              aşağıdaki liste olduğundan kısa görünebilir.
            </Bant>
          )}

          {d.tarama.basarisiz_ligler.length > 0 && (
            <Bant>
              {d.tarama.basarisiz_ligler.length} ligin değer taraması
              başarısız oldu ({d.tarama.basarisiz_ligler
                .map((b) => b.lig)
                .join(", ")}) — aşağıdaki liste diğer liglerle çizildi.
            </Bant>
          )}

          {d.void_denetim.n > 0 && (
            <Bant>
              {d.void_denetim.n} iptal (void) sayılan maç, geçmiş-veri
              ikizinde sonuçlu görünüyor — ölçüm kaybı olarak kayda geçer;
              kupon geri açılmaz (defter kararlılığı).
            </Bant>
          )}

          {/* `.detay-izgara` UC kolonludur (Tahminler'in mesru sekli);
              Ozet'te IKI kart var ve ucuncu kolon ~%35 olu alan olarak
              kaliyordu. §8.1 "deger tablosu ile model sagligi 7/5 veya 8/4
              kolon oraninda olabilir" + §4.1 "icerik genisligi yapay olarak
              daraltilmaz" — sayfaya ozel `.ozet-govde` o bandi kurar. */}
          <div className="detay-izgara ozet-govde">
            <Kart
              baslik="Günün en değerli seçimleri"
              /* Ciplak damga belirsiz: VERININ yasi mi TARAMANIN yasi mi?
                 Deger Analizi ikisini ayri gosteriyor, burada tek olan
                 tarama zamanidir ve adiyla yazilir. */
              sag={
                <Cip tur="muted" nokta={false} kucuk>
                  Tarama {damga(d.tarama.tarandi)}
                </Cip>
              }
            >
              {d.degerli_secimler.length === 0 ? (
                <BosDurum
                  ikon="deger"
                  baslik="Bugün pozitif değerli seçim yok"
                  detay={`Kabul kapılarından geçen aday bulunamadı. Sezon arasında ve oranlar bayatken bu ekranın boş kalması normaldir (tazelik eşiği ${d.tarama.max_oran_yasi_h} saat).`}
                />
              ) : (
                <>
                  {/* `yogun`: on kolonluk tablo dar kartta yatay kayiyordu
                      (olculdu 1900px'te 924px istek / 879px kap). YALNIZ
                      YATAY dolgu kisilir — v2 dikey dolguyu bilerek 12px
                      tutuyor (§7.6 satir bandi 42-48px; 7px dolgu ~30px
                      satir uretiyor ve daha once olculup reddedilmis). */}
                  <div className="tablo-sar yogun">
                    <table>
                      <thead>
                        <tr>
                          <th>Lig</th>
                          <th>Maç</th>
                          <th>Saat</th>
                          <th>Market</th>
                          <th>Seçim</th>
                          <th className="sag">Model</th>
                          <th className="sag">Piyasa</th>
                          <th className="sag">Oran</th>
                          <th className="sag">EV</th>
                          <th className="sag">Kelly/8</th>
                        </tr>
                      </thead>
                      <tbody>
                        {d.degerli_secimler.map((s) => {
                          const [ev1, dep1] = (s.mac ?? "").split(" - ");
                          return (
                          /* MARUZIYETLI SATIR GERI CEKILIR, SIRA BOZULMAZ
                             (Hakan karari, 2026-08-13). Liste EV'ye gore
                             sirali KALIR — baslik "en degerli secimler"
                             diyor ve dogru sozu soylemeli; maruziyetlileri
                             sona atmak basligi yalanlardi. Ama o maca ikinci
                             kupon acilamiyor, yani satir bir AKSIYON degil:
                             gorsel olarak geri ceker, goz acilabilir olana
                             gider. Metin `--text-muted`a duser (AA'yi gecen
                             token) — opacity ile KORLESTIRILMEZ. */
                          <tr key={`${s.match_id}:${s.market}:${s.secim}`}
                              className={s.maruziyet ? "maruz" : undefined}>
                            {/* Lig hucresi v1'in YOGUN tablo kurali: on
                                kolonluk tabloda lig ADI dusurulur ve logo
                                26px'e buyuyup TEK tanimlayici kalir
                                (assets/panel.css `table.tbl.dense .lg .nm`).
                                Ham kod ("SP1") zaten gosterilmez — §13 onu
                                bir veritabani alani sayar.
                                v1'den FARK: ad DOM'da kalir, yalnizca
                                GORSEL olarak gizlenir; `display:none` onu
                                erisilebilirlik agacindan da siler ve logo
                                `alt=""` oldugu icin hucre ekran okuyucuya
                                tamamen sessiz kalirdi. Kural `.arma + .nm`
                                oldugu icin ARMASI OLMAYAN ligde (LigArma
                                null doner) ad GORUNUR kalir — hucre asla
                                bos kalmaz. */}
                            <td>
                              <span className="lg lg-yogun" title={s.lig_ad}>
                                <LigArma lig={s.lig} boyut={24} />
                                <span className="nm">{s.lig_ad || s.lig || DASH}</span>
                              </span>
                            </td>
                            {/* IKI SATIRLI mac hucresi: v1'in kalibi —
                                takim adlari armalariyla alt alta, ayrac
                                geri cekilir (DESIGN.md §7.6). */}
                            <td>
                              <div className="mac-satir">
                                <Arma takim={ev1 ?? null} lig={s.lig} boyut={18} />
                                {ev1 ?? DASH}
                              </div>
                              {/* MARUZIYET ROZETI deplasman satirinin ICINDE:
                                  kendi satirini aldiginda (12,5px `.cip`)
                                  satiri 63 -> 81px yapiyordu ve alti satirin
                                  altisi maruziyetliyken tablo bir turuncu
                                  duvara donusuyordu (olculdu; maruziyet
                                  doygunlugu sezon basinda BEKLENEN durum).
                                  Deger Analizi'ndeki `.rozet-maruz` ile ayni
                                  bilesen — 10,5px mono, satir ici, EK
                                  YUKSEKLIK YOK. Bilgi silinmiyor, yalnizca
                                  kendi olcusune iniyor. */}
                              <div className="mac-satir">
                                <Arma takim={dep1 ?? null} lig={s.lig} boyut={18} />
                                {dep1 ?? ""}
                                {s.maruziyet && (
                                  <MaruziyetRozeti kuponlar={s.acik_kuponlar} />
                                )}
                              </div>
                            </td>
                            <td className="mono muted nowrap">{damga(s.tarih)}</td>
                            <td className="muted nowrap">{s.market_ad}</td>
                            <td className="nowrap">{s.secim_ad}</td>
                            <td className="sag mono">{pct(s.p_model, 0)}</td>
                            <td className="sag mono">{pct(s.p_piyasa, 0)}</td>
                            <td className="sag odds">{odds(s.oran)}</td>
                            <td className="sag">
                              <span className="ev-rozet">{pct(s.ev, 1, true)}</span>
                            </td>
                            <td className="sag mono">{pct(s.kelly8, 2)}</td>
                          </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  {/* §8.1: ozet tablosu KIRPILMIS bir gorunumdur; tam liste
                      ve filtreler Deger Analizi'ndedir (§7.6 tablo alti
                      baglantisi). */}
                  <TumunuGoruntule sayfa="deger" />
                  <Not>
                    EV = harman olasılığı × en iyi oran − 1 (harman{" "}
                    {num(d.tarama.blend, 2)}). Yalnızca kabul kapılarından
                    geçen (oynanabilir) seçimler listelenir; tam liste ve
                    ayarlar Değer Analizi sayfasındadır.
                  </Not>
                </>
              )}
            </Kart>

            <Kart
              baslik="Model sağlığı"
              /* Kap KART'tir: `container-type` tasiyan eleman kendi
                 boyutuna gore sorgulanamaz, torunlari sorgulanir. */
              sinif="saglik-kart"
              sag={
                <Cip tur={g.ready ? "ok" : "muted"} kucuk>
                  {g.ready ? "Kapılar açık" : "Canlı teste devam"}
                </Cip>
              }
            >
              {/* IKI KOLON (v1 paritesi): DESIGN.md §8.1 dorduncu maddesi
                  "Model sagligi VE kalibrasyon" diyerek ikisini TEK panel
                  sayar — kalibrasyon ayri bir kart degil, bu panelin sag
                  yarisidir. v2 ikisini alt alta yigiyordu ve kart 653px
                  boyunda bir sutuna donuyordu.
                  Esik CONTAINER sorgusudur, viewport degil: kart genisligi
                  kenar cubugu daraltilinca da degisir ve olcut "bu KARTA
                  iki kolon sigar mi"dir. 520px altinda alt alta kalir —
                  v1 grafigin 217px'e sikismasini olcup reddetmisti. */}
              <div className="saglik-izgara">
                <div className="saglik-olcumler">
              <DSatir
                ad="Canlı log-loss"
                deger={score(g.logloss)}
                tur={g.logloss_ok ? "pozitif" : undefined}
              />
              {/* "Kalibrasyon bandi" DEGIL: bu LOGLOSS bandidir. Kalibrasyon
                  ayri bir olcumdur ve asagida cizilir. */}
              <DSatir
                ad="Log-loss bandı"
                deger={
                  g.logloss == null
                    ? `${g.logloss_n} maç (≥${g.logloss_min_n})`
                    : `${num(g.band[0], 2)}–${num(g.band[1], 2)}`
                }
              />
              {/* Deger kapinin KENDI buyuklugunden turetilir (expm1); ham log
                  alt satirda okunur kalir. Populasyon ETIKETTE. */}
              <DSatir
                ad="CLV (otomatik ayaklar)"
                deger={pct(g.clv_yuzde, 1, true)}
                tur={g.clv_ok ? "pozitif" : undefined}
              />
              <DSatir ad="Kapanış kapsamı" deger={g.clv_n ? pct(g.clv_cov, 0) : DASH} />
              <DSatir
                ad="Sonuçlanan otomatik ayak"
                deger={`${g.n} / ${g.n_target}`}
                tur={g.n_ok ? "pozitif" : undefined}
              />
              <DSatir
                ad="Kapı durumu"
                deger={
                  g.ready
                    ? `${g.kapi_sayisi}/${g.kapi_sayisi} · hazır`
                    : `${g.gecen}/${g.kapi_sayisi} · kâğıt`
                }
                tur={g.ready ? "pozitif" : undefined}
              />
              {/* §8.1: "Model hazirlik progress'i mevcut / hedef biciminde" */}
              <div style={{ marginTop: 12 }}>
                <Pbar
                  oran={g.n / Math.max(1, g.n_target)}
                  ok={g.n_ok}
                  etiket={`${g.n}/${g.n_target}`}
                />
              </div>
                </div>

                <div className="saglik-kalibrasyon">
                  {/* Baslik yanindaki sayi v1'in `mini-title`/`mt-n`
                      kalibi: ornekleme dayali her grafik KENDI N'ini
                      soylemeli (§7.1 kapsam notu). */}
                  <div className="mini-baslik">
                    Kalibrasyon grafiği
                    <span className="mb-n">{d.kalibrasyon.n} maç</span>
                  </div>
                  {d.kalibrasyon.yeterli ? (
                    <KalibrasyonGrafigi noktalar={d.kalibrasyon.noktalar} />
                  ) : (
                    /* §9.2: bos durumun NEDENI gorunur olmali — duz bir not
                       satiri "burada bir sey olmasi gerekiyordu"yu
                       anlatmiyordu. */
                    <BosDurum
                      ikon="dilim"
                      baslik="Örneklem yetersiz"
                      detay={`En az ${d.kalibrasyon.min_n} sonuçlanan maç gerekir; şu an ${d.kalibrasyon.n} var. Sezon ilerledikçe kendiliğinden dolar — nokta uydurulmaz.`}
                    />
                  )}
                </div>
              </div>

              {g.clv_n === 0 && (
                <Not>
                  Kapanış verisi bekleniyor — CLV kapısı sezonla birlikte
                  ölçülmeye başlar.
                </Not>
              )}
              {/* Uzun metodoloji notlari KATLANIR: panel kalabaligini azaltir
                  ama bilgi SILINMEZ (durustluk sarti) — bir tiklama uzakta
                  durur. v1'de de ayni desen (app.py "Metodoloji" expander'i). */}
              {(g.clv_n > 0 || Object.keys(g.markets).length > 0) && (
                <details className="katlanir" style={{ marginTop: 12 }}>
                  <summary>Metodoloji</summary>
                  {g.clv_n > 0 && (
                    <Not>
                      CLV yeterlilik: kapanış kapsamı {pct(g.clv_cov, 0)} (eşik{" "}
                      {pct(g.clv_cov_min, 0)}) · {g.clv_days} maç günü (eşik{" "}
                      {g.clv_days_min}) — gerçek kapanış, kickoff'a ≤3 saat
                      penceresindeki son çekimdir; eşikler dolmadan CLV kapısı
                      açılmaz.
                    </Not>
                  )}
                  {Object.keys(g.markets).length > 0 && (
                    <Not>
                      Kanıt bileşimi:{" "}
                      {Object.entries(g.markets)
                        .sort(([a], [b]) => a.localeCompare(b))
                        .map(([m, k]) => {
                          /* market bazli duz ROI (bilgi): ayak fiyatindan,
                             Kelly degil; kucuk N'de okunmaz */
                          const p = g.market_perf?.[m];
                          return p && p.roi_flat != null
                            ? `${m} ${k} (isabet ${p.won}/${p.n}, düz ROI ${pct(p.roi_flat, 1, true)})`
                            : `${m} ${k}`;
                        })
                        .join(" · ")}{" "}
                      — log-loss kapısı 1X2 vekilidir; karar anında lig ve market
                      bileşimi birlikte kontrol edilir.
                    </Not>
                  )}
                </details>
              )}
            </Kart>
          </div>

          {/* ALT SIRA — DESIGN.md §8.1 madde 5/6: "Alt sol: Yaklasan
              maclar / Alt sag: Iki kupon onerisi". v2 ikisini TAM GENISLIK
              iki blok halinde alt alta yiginca (a) spek yapisi bozuluyor,
              (b) mac izgarasi 6 karti tek sirada eziyor ve (c) fisler
              gereksiz genisleyip icerigi seyreliyordu. Oran v1'in olculmus
              8/4,6'si. */}
          <div className="ozet-alt">
          <Kart
            baslik="Yaklaşan maçlar"
            sag={
              <Cip tur="muted" nokta={false} kucuk>
                {d.yaklasan.length} maç
              </Cip>
            }
          >
            {d.yaklasan.length === 0 ? (
              <BosDurum
                ikon="takvim"
                baslik="Yaklaşan maç yok"
                detay="Fikstür ve oranlar Veri Yönetimi sayfasından çekilir; yeni sezon fikstürleri ağustos başında oranlanır."
              />
            ) : (
              // DESIGN.md §8.1: alt bölüm KART'tır, tablo değil; kart hızlı
              // karar için veriyi tekrarlar (§8.1 kuralı).
              <div className="mac-izgara">
                {d.yaklasan.map((y) => {
                  const f = firsatlar.get(y.match_id);
                  /* En yuksek olasilik cyan: modelin MODU, tavsiye DEGIL —
                     oynanabilir secim yalnizca asagidaki firsat kutusunda
                     durur (v1 `fixture_card` ile ayni kural ve ayni
                     gerekce). §3.2'nin yasakladigi sey YESIL-KIRMIZI
                     semadir: renk kazanmayi degil deger/riski anlatir. */
                  const p = [y.p_ev, y.p_beraberlik, y.p_dep];
                  let en = -1, enV = -Infinity;
                  p.forEach((v, i) => {
                    if (v != null && v > enV) { enV = v; en = i; }
                  });
                  return (
                  <article key={y.match_id}
                           /* Cyan kenarlik "oynanabilir" demektir, o yuzden
                              MARUZIYETLI kart ALMAZ: o maca ikinci kupon
                              hicbir yoldan acilamaz (v1 ile ayni kural). */
                           className={
                             "mac-kart" +
                             (y.maruziyet ? " mac-maruz" : f ? " mac-sicak" : "")
                           }>
                    <div className="mac-kart-bas">
                      <span className="lg">
                        <LigArma lig={y.lig} boyut={18} />
                        <span className="nm">{y.lig_ad || DASH}</span>
                      </span>
                      <span className="mac-saat">{damga(y.tarih)}</span>
                    </div>
                    {/* §12 boyut tablosu: takim karti armasi 26px. Ad
                        KESILMEZ, alt satira SARAR — v1 ucunu de olcup
                        yazmis: ellipsis kimligi yok ediyor, tasma bozuk,
                        break-word kelimeyi ortadan boluyor
                        ("Wes/terlo"). */}
                    <div className="mac-takimlar">
                      <span className="mac-taraf">
                        <Arma takim={y.ev_sahibi} lig={y.lig} boyut={26} />
                        <span className="tk">{y.ev_sahibi}</span>
                      </span>
                      <span className="mac-taraf">
                        <Arma takim={y.deplasman} lig={y.lig} boyut={26} />
                        <span className="tk">{y.deplasman}</span>
                      </span>
                    </div>
                    {/* Kutusuz 1/X/2 seridi (v1 `.fx-probs`): dar kartta
                        alti kenarlik gorsel gurultuydu ve sayilari
                        kucultuyordu. */}
                    <div className="mac-olasilik">
                      {(["1", "X", "2"] as const).map((et, i) => (
                        <div className="mo" key={et}>
                          <span className="mo-et">{et}</span>
                          <span className={"mo-dg" + (i === en ? " one" : "")}>
                            {pct(p[i], 0)}
                          </span>
                        </div>
                      ))}
                    </div>
                    {/* §8.1: "alt mac kartlarinda veri tekrarinin amaci hizli
                        karar vermektir" — kartin tabanindaki firsat kutusu
                        ayni yanittaki degerli secimden gelir, yeni hesap YOK.
                        Eslesme yoksa §9.2 geregi NEDEN gorunur kalir. */}
                    {f ? (
                      // `firsat-maruz`: o maca ikinci kupon acilamaz, yani
                      // kutu bir AKSIYON degil. Kural CSS'te vardi ama TSX
                      // hic uretmiyordu — kart "giremezsin" derken kutu cyan
                      // kenarlik + yesil rozetle "buraya bas" diyordu.
                      <div className={"mac-firsat" + (y.maruziyet ? " firsat-maruz" : "")}>
                        {/* Sebep ETIKETTE (v1 `.o-lbl`/`.o-expo`): ayri bir
                            uyari cipi ayni bilgiyi ikinci kez soyleyip
                            karta bir satir daha ekliyordu. */}
                        <span className="mf-etiket">
                          Değerli fırsat
                          {y.maruziyet && (
                            <span className="mf-maruz">açık kupon var</span>
                          )}
                        </span>
                        <span className="mf-secim">{f.secim_ad}</span>
                        <span className="odds mono">{odds(f.oran)}</span>
                        <span className="ev-rozet">{pct(f.ev, 1, true)}</span>
                      </div>
                    ) : (
                      <div className="mac-firsat-yok">
                        {/* Firsat kutusu yokken maruziyet BASKA hicbir yerde
                            yazmiyor (v1'de bu bilgi tamamen kayboluyordu) */}
                        {y.maruziyet
                          ? "Bu maçta açık kupon var; kabul kapılarından geçen yeni seçim yok"
                          : "Kabul kapılarından geçen seçim yok"}
                      </div>
                    )}
                  </article>
                  );
                })}
              </div>
            )}
            <TumunuGoruntule sayfa="tahminler" etiket="Tüm tahminleri görüntüle" />
          </Kart>

          {d.degerli_secimler.length > 0 ? (
            <Kart
              baslik="Kupon önerileri"
              sag={
                <Cip tur="muted" nokta={false} kucuk>
                  ilk 2
                </Cip>
              }
            >
              {/* v1 Ozet'te iki tekli fis vardi ve tabloda OLMAYAN bir bilgi
                  tasiyordu: onerilen bahis tutari. Kart SALT GOSTERGEDIR —
                  kaydetme Kupon Oner'dedir, cunku uretim imzasi ve pencere
                  butcesi oraya baglidir. */}
              {/* §7.8 IMZA BILESENI: fis Kuponlarim'daki iskeletin AYNISI
                  olmali (ust bolum tur + EV rozeti, ayak blogu, ayrac
                  centigi, alt ozette hero oran). Ayni urunun iki fisi
                  farkli dilde cizilirse §16 "gorsel sadakat" duser. */}
              <div className="fis-izgara">
                {d.degerli_secimler.slice(0, 2).map((s2) => (
                  <article
                    key={`${s2.match_id}:${s2.market}:${s2.secim}`}
                    className={"fis" + (s2.maruziyet ? " fis-maruz" : "")}
                  >
                    <div className="fis-bas">
                      <span className="fis-id">TEKLİ ÖNERİ</span>
                      <span className="ev-rozet">
                        EV {pct(s2.ev, 1, true)}
                      </span>
                    </div>
                    {/* Gorunur METIN olarak serit — tooltip degil (ekran
                        okuyucu da gormeli); Kuponlarim ile ayni bilesen. */}
                    {s2.maruziyet && (
                      <div className="fis-uyari">
                        MAÇTA KUPON VAR
                        {acikKuponMetni(s2.acik_kuponlar)
                          ? ` · ${acikKuponMetni(s2.acik_kuponlar)}`
                          : ""}
                      </div>
                    )}
                    <div className="fis-ayaklar">
                      <div className="fis-ayak">
                        <div className="ayak-takim">
                          <Arma
                            takim={s2.mac?.split(" - ")[0] ?? null}
                            lig={s2.lig}
                            boyut={16}
                          />
                          {s2.mac ?? DASH}
                        </div>
                        <div className="ayak-alt">
                          <span className="a-secim">
                            {s2.secim_ad} · {s2.market_ad}
                          </span>
                          <span className="a-tarih">{damga(s2.tarih)}</span>
                        </div>
                      </div>
                    </div>
                    <div className="fis-ozet">
                      {/* Bilet centigi (::before/::after) bu ayraca bagli */}
                      <div className="fis-perf" />
                      <div className="fis-anahtar">
                        <span className="k-etiket">oran</span>
                        <span className="fis-toplam mono">{odds(s2.oran)}</span>
                        <span className="k-etiket">{s2.sirket}</span>
                        {/* pay_tl UC AYRI ANLAM tasir: null = kasa tanimsiz,
                            0 = platform minimumu ALTINDA (oynanmaz), >0 =
                            tutar. "Onerilen 0 ₺" yazmak ucunu birlestirip
                            yanlis okuturdu. */}
                        {s2.pay_tl != null && s2.pay_tl > 0 && (
                          <span className="fis-pay">öneri {tl(s2.pay_tl)}</span>
                        )}
                        {s2.pay_tl === 0 && (
                          <span className="fis-atla">PAY MİN ALTI</span>
                        )}
                      </div>
                      <div className="fis-taban mono">
                        Kelly/8 {pct(s2.kelly8, 2)}
                      </div>
                    </div>
                  </article>
                ))}
              </div>
              <Not>
                Tam liste ve kombineler Kupon Öner sayfasındadır.
              </Not>
            </Kart>
          ) : (
            /* Bos yuva birakmak yerine NEDENI yazilir (§9.2). v1 ayni
               yerde ayni bos durumu cizer — iki panel bos gunde de ayni
               seyi soylemeli. */
            <Kart baslik="Kupon önerileri">
              <BosDurum
                ikon="fis"
                baslik="Aday yok"
                detay="Kabul kapılarından geçen pozitif değerli seçim olmadan kupon adayı üretilmez."
              />
            </Kart>
          )}
          </div>

          <Not>
            Yukarıdaki kartlar <strong>salt göstergedir</strong>; kaydetme{" "}
            <strong>Kupon Öner</strong> sayfasındadır — üretim imzası,
            içerik-hash yer imi, başlamış-maç süzgeci ve pencere bütçesi
            oraya bağlıdır ve onlarsız kayıt açılmamalı.
          </Not>
        </>
      )}
    </>
  );
}
