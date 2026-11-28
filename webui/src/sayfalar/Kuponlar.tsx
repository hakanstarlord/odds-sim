import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  ApiHata,
  type DogrulamaYaniti,
  type KalibrasyonBlok,
  type Kapilar,
  type KuponKarti,
  type KuponlarimYaniti,
  type Mutasyon,
} from "../api";
import { DASH, damga, num, odds, pct, score, signed, tl } from "../fmt";
import {
  aralikEtiketi, araliktaMi, etkinAralik, gecerliMi, isoGunu, kesitAdres,
  kesitOku, type Aralik, type Kesit,
} from "../tarih";
import { adresOku, adresYaz } from "../yonlendirme";
import { useBugunAnahtari } from "../bugun";
import Arma from "../bilesenler/Arma";
import KalibrasyonGrafigi from "../bilesenler/KalibrasyonGrafigi";
import TarihFiltresi from "../bilesenler/TarihFiltresi";
import {
  Bant,
  BolumBasligi,
  BosDurum,
  Cip,
  DSatir,
  Kart,
  Kpi,
  KpiIzgara,
  Not,
  SayfaBasligi,
  Yukleniyor,
} from "../bilesenler/Ui";

// Grafik kutuphanesi YOK (CSP dis kaynagi yasakliyor, Guc.tsx ile ayni
// karar): iki grafik de elle SVG.
const G = { w: 720, h: 260, sol: 46, sag: 14, ust: 14, alt: 30 };
// Kalibrasyon grafigi PAYLASILAN bilesende (Ozet ayni olcumu cizer).

const DURUMLAR: { deger: string | null; ad: string }[] = [
  { deger: null, ad: "Tümü" },
  { deger: "open", ad: "Açık" },
  { deger: "won", ad: "Kazandı" },
  { deger: "lost", ad: "Kaybetti" },
  { deger: "void", ad: "Void" },
];
// Aralik secenekleri artik ORTAK modulde (tarih.ts HAZIR.gecmis) — ayni
// kodlar ("7g"/"30g"/"90g"/"tumu"), yani eski `?aralik=` yer imleri
// calismaya devam eder; ustune ozel (mutlak) aralik geldi.

const DURUM_ADI: Record<string, string> = {
  open: "AÇIK", won: "KAZANDI", lost: "KAYBETTİ", void: "VOID",
};
const DURUM_SINIFI: Record<string, string> = {
  open: "acik", won: "kazandi", lost: "kaybetti", void: "iptal",
};

/** Kullaniciya donuk hata metni (DESIGN.md §9.5: "Teknik ayrinti ve stack
 *  trace arayuzde gosterilmez").
 *
 *  `String(e)` iki yerde birden yanlisti: `ApiHata extends Error` oldugu
 *  icin ciktiya "Error: " on eki biniyor, ag koparsa da tarayicinin
 *  "TypeError: Failed to fetch" metni (Ingilizce, teknik) ekrana dusuyordu.
 *  Sunucunun KURAL REDDI (maruziyet/kickoff/bayat oran) ise AYNEN korunur —
 *  o mesaj kullanicinin okumasi gereken karardir. */
function hataMetni(e: unknown): string {
  return e instanceof ApiHata
    ? e.detay
    : "Veri alınamadı — bağlantı kurulamadı.";
}

export default function Kuponlar(
  { ufukGun, kabukTazele }: { ufukGun?: number; kabukTazele?: () => void },
) {
  const ilk = adresOku();
  const [durum, setDurum] = useState<string | null>(
    (ilk.durum as string) ?? null,
  );
  /** KAYIT tarihi kesiti — TEK filtre: hem K/Z grafiğini hem kupon
   *  listesini daraltır. Kartın kendi damgası da ("Kayıt …"), grafiğin
   *  zaman ekseni de kayıt tarihidir; maç tarihi ekseninde ikinci bir
   *  süzgeç aynı sayfada iki farklı "tarih" anlamı üretirdi.
   *
   *  Liste tarafı SUNUCUDA süzülür (LIMIT kırpması istemci filtresini
   *  yanıltırdı), seri tarafı burada — ikisi de AYNI gün sınırını
   *  kullanır (yerel gün). */
  const [kesit, setKesit] = useState<Kesit>(() => kesitOku(ilk, "gecmis"));
  const tarihGecerli = gecerliMi(kesit);
  // Gun sinirini gecince tazelenen ORTAK gun anahtari (H7): "7G" penceresi
  // acik sekmede gece yarisindan sonra da DOGRU gunu gostermeli.
  const bugun = useBugunAnahtari();
  const aralik: Aralik = useMemo(
    () => (tarihGecerli ? etkinAralik(kesit, "gecmis")
                        : { bas: null, bit: null }),
    [kesit.hazir, kesit.bas, kesit.bit, tarihGecerli, bugun],
  );
  const [defter, setDefter] = useState<KuponlarimYaniti | null>(null);
  const [kanit, setKanit] = useState<DogrulamaYaniti | null>(null);
  // AYRI hata durumlari: kanit tarafi duserse defter yine cizilir
  const [defterHata, setDefterHata] = useState<string | null>(null);
  const [kanitHata, setKanitHata] = useState<string | null>(null);
  // Geri/ileri tusuyla gelen durum degisimi adrese YENIDEN yazilmamali
  // (yoksa hayalet tarihce kaydi olusur ve geri tusu kilitlenir).
  const turev = useRef(false);
  // Mutasyon sonrasi IKI ucu birden tazeler. Yerel durumu elle yamamak
  // yerine yeniden cekmek bilincli: silinen kupon sayaclari, TL katmanini
  // ve kanit tarafini da etkiliyor — yamamak onlari sessizce bayat birakir.
  const [yenile, setYenile] = useState(0);
  // kabukTazele (M6): kupon silme/makas/islem gunlugu KENAR CUBUGUNU da
  // degistirir (acik kupon sayaci). Kabuk bir kez cekiliyordu, yani
  // defter N kupon gosterirken cubuk N+1 diyordu — sunucuda kapatilan
  // "ayni ekranda iki cevap" sinifinin istemci karsiligi.
  const tazele = () => {
    setYenile((n) => n + 1);
    kabukTazele?.();
  };

  useEffect(() => {
    setDefter(null);
    setDefterHata(null);
    let iptal = false;
    api
      .kuponlarim(durum, aralik.bas, aralik.bit)
      .then((d) => {
        if (!iptal) setDefter(d);
      })
      .catch((e: unknown) => {
        if (!iptal) setDefterHata(hataMetni(e));
      });
    return () => {
      iptal = true;
    };
  }, [durum, yenile, aralik.bas, aralik.bit]);

  useEffect(() => {
    api
      .kuponDogrulama()
      .then((d) => {
        setKanit(d);
        setKanitHata(null);
      })
      .catch((e: unknown) => setKanitHata(hataMetni(e)));
  }, [yenile]);

  useEffect(() => {
    const dinle = () => {
      const a = adresOku();
      turev.current = true;
      setDurum((a.durum as string) ?? null);
      setKesit(kesitOku(a, "gecmis"));
    };
    window.addEventListener("popstate", dinle);
    return () => window.removeEventListener("popstate", dinle);
  }, []);

  useEffect(() => {
    // Sayfa sahipligi kilidi (Guc.tsx dersi): aktif sayfa bu degilse adrese
    // HIC dokunma, yoksa geri tusunun getirdigi adresi ezeriz.
    if (adresOku().sayfa !== "kuponlar") return;
    // Varsayilanlar adrese YAZILMAZ: `aralik=tumu` ve `durum=null`
    // anahtari hic acmaz, boylece ilk tur yazimi no-op olur.
    adresYaz(
      { sayfa: "kuponlar", durum, ...kesitAdres(kesit) },
      turev.current,
    );
    turev.current = false;
  }, [durum, kesit.hazir, kesit.bas, kesit.bit]);

  const seri = kesitle(defter?.seri ?? [], aralik);
  const tarihOzeti = aralikEtiketi(aralik);

  return (
    <>
      {/* §8.5 yapi 1: "Baslik + durum filtreleri + silme aksiyonu". Toplu
          silme sayfanin EN ALTINDA notr bir dugmedeydi; §7.3'e gore yikici
          aksiyon kirmizi sinir/yumusak zemin tasir ve §8.5 kurali "onay
          ister" der (v1 bunu popover + acik submit ile uyguluyor). */}
      <SayfaBasligi
        baslik="Kuponlarım ve Performans"
        alt={
          <>
            Açık kuponlar, sonuçlar ve canlı doğrulama. Kupon silme, makas
            girişi ve işlem günlüğü <strong>bu sayfada</strong>; kupon kaydı{" "}
            <strong>Kupon Öner</strong> sayfasında.
          </>
        }
        sag={<TopluSilme tazele={tazele} />}
      />

      {defterHata && <HataBandi mesaj={defterHata} tazele={tazele} />}
      {/* §9.1: nihai bilesenin boyutunu koruyan iskelet — iki uc AYRI
          geldigi icin duz "Yükleniyor…" metni sayfayi iki kez ziplatiyordu
          (KPI seridi + grafik kabi + fis izgarasi kadar yer tutulur). */}
      {!defter && !defterHata && <Yukleniyor boy={420} />}

      {defter && (
        <>
          {/* §7.2: KPI kartinin ikon yuvasi vardi ama bu sayfada hicbir kart
              ikon cizmiyordu — ayni olcum Ozet'te ikonlu gorunuyor ve §2
              ilke 5 (sayfalar arasi tutarlilik) kiriliyordu. Ikon adlari v1
              ile BIREBIR (app.py: fis/onay/deger/trend/dilim/kasa). */}
          <KpiIzgara>
            <Kpi etiket="Açık" ikon="fis" deger={String(defter.sayaclar.acik)} />
            <Kpi
              etiket="Sonuçlanan"
              ikon="onay"
              deger={String(defter.sayaclar.sonuclanan)}
              alt={
                defter.sayaclar.iptal
                  ? `${defter.sayaclar.iptal} void (K/Z dışı)`
                  : undefined
              }
            />
            <Kpi
              etiket="Kupon isabeti"
              ikon="deger"
              deger={pct(defter.birim.isabet, 1)}
              alt={
                defter.sayaclar.sonuclanan
                  ? `${defter.sayaclar.sonuclanan} sonuçlanan kupon (elle dahil)`
                  : "sezon bekleniyor"
              }
            />
            <Kpi
              etiket="Kâr/Zarar (birim)"
              ikon="trend"
              deger={signed(defter.birim.kar, 2)}
              alt="kupon başına 1 birim"
              tur={isaretTuru(defter.birim.kar)}
              // Aşağıdaki grafiğin TAM serisi (aralık filtresi uygulanmaz):
              // KPI dönemin tamamını özetler, grafik kesiti kullanıcı seçer.
              spark={
                <Sparkline
                  degerler={defter.seri.map((n) => n.k)}
                  pozitif={isaretTuru(defter.birim.kar) !== "negatif"}
                />
              }
            />
            <Kpi
              etiket="ROI"
              ikon="dilim"
              deger={pct(defter.birim.roi, 1, true)}
              alt={
                defter.sayaclar.sonuclanan
                  ? "kâğıt akış (birim bahis)"
                  : "sezon bekleniyor"
              }
              tur={isaretTuru(defter.birim.roi)}
            />
            {defter.tl && (
              <Kpi
                etiket="TL K/Z (oynanabilir)"
                ikon="kasa"
                deger={defter.tl.n ? tl(defter.tl.kar, 0, true) : DASH}
                alt={
                  defter.tl.n
                    ? `ROI ${pct(defter.tl.roi, 1, true)} · açık risk ${tl(defter.tl.acik_risk)}`
                    : `açık risk ${tl(defter.tl.acik_risk)} · sonuç bekleniyor`
                }
                tur={defter.tl.n ? isaretTuru(defter.tl.kar) : undefined}
              />
            )}
          </KpiIzgara>

          {defter.tl && defter.tl.skipped > 0 && (
            <Not>
              {defter.tl.skipped} sonuçlanan kupon{" "}
              {tl(defter.platform.min)} platform minimumunun altında kaldığı için
              TL hesabına girmedi (canlıda açılmazdı).
            </Not>
          )}

          {/* TEK tarih filtresi ve KENDİ satırında: aşağıdaki grafiği ve
              kupon listesini BİRLİKTE daraltır. Eskiden aralık çipleri
              grafik kartının içindeydi ve yalnız grafiği kesiyordu. Filtre
              etkilediği her şeyin ÜSTÜNDE durur — altındakinin daralması
              beklenen davranıştır, üstündekinin daralmaması da. */}
          <Kart sinif="filtre-kart">
            <TarihFiltresi
              kesit={kesit}
              setKesit={setKesit}
              yon="gecmis"
              etiket="Kayıt tarihi"
              ad="kuponlar-tarih"
              aralik={aralik}
            />
            <Not>
              Kuponun <strong>kayıt</strong> tarihine göre süzer — K/Z grafiği
              ve kupon listesi birlikte daralır. Üstteki sayaçlar ile aşağıdaki
              model doğrulama özeti defterin <strong>tamamını</strong> özetler;
              onlar bu filtreden etkilenmez.
            </Not>
          </Kart>

          <Kart
            baslik="Kümülatif kâr/zarar"
            sag={
              tarihOzeti ? (
                <Cip tur="muted" nokta={false} kucuk>{tarihOzeti}</Cip>
              ) : undefined
            }
          >
            {seri.length === 0 ? (
              <BosDurum
                ikon="takvim"
                baslik={
                  defter.seri.length === 0
                    ? "Sonuçlanan kupon yok"
                    : "Bu aralıkta sonuçlanan kupon yok"
                }
                detay={
                  defter.seri.length === 0
                    ? "Seri sezonla birlikte dolar."
                    : "Daha geniş bir aralık seçin."
                }
              />
            ) : (
              <KzGrafik seri={seri} />
            )}
            <Not>
              Birim bahis ölçeğinde <strong>kâğıt defter</strong>; yatay çizgi
              sıfır seviyesidir. Zaman ekseni kuponun <em>kayıt</em> tarihidir
              (sonuçlanma tarihi defterde tutulmuyor), yukarıdaki tarih filtresi
              de ona göre daraltır. Kısa dönem ROI tek başına karar değildir —
              canlıya geçiş örnekleme, CLV ve log-loss kapılarına bağlıdır.
            </Not>
          </Kart>

          <div className="lig-secici" role="group" aria-label="Durum">
            {DURUMLAR.map((d) => (
              <button
                key={d.ad}
                type="button"
                aria-pressed={d.deger === durum}
                className={"cip" + (d.deger === durum ? " secili" : "")}
                onClick={() => setDurum(d.deger)}
              >
                {d.ad}
              </button>
            ))}
          </div>

          {defter.kuponlar.length === 0 ? (
            <BosDurum
              ikon="kupon"
              baslik={
                durum || defter.aralik.bas || defter.aralik.bit
                  ? "Bu filtreyle kupon yok"
                  : "Kayıtlı kupon yok"
              }
              detay={
                <>
                  {/* Pencereyi SUNUCUNUN uyguladığı değerden yazar: ekranda
                      hangi aralığın süzüldüğünü istemcinin niyeti değil
                      sunucunun kabulü söyler. */}
                  {aralikEtiketi(defter.aralik) && (
                    <>
                      Kayıt tarihi penceresi:{" "}
                      <b>{aralikEtiketi(defter.aralik)}</b>.{" "}
                    </>
                  )}
                  {/* Rutin ufku SAYIYLA yazılır ama sabitlenmez (kabuktan
                      gelir): 2026-08-14'ten beri sabah rutini yalnız yakın
                      maçlardan kupon açıyor, yani boş bir gün fikstürün
                      uzak olmasından kaynaklanabilir — kullanıcı bunu
                      arıza sanmamalı. */}
                  Günlük rutin her sabah otomatik kâğıt kupon ekler
                  {ufukGun ? ` (yalnız ${ufukGun} gün içindeki maçlardan)` : ""};
                  elle kayıt “Kupon Öner” sayfasındadır.
                </>
              }
            />
          ) : (
            <div className="fis-izgara">
              {defter.kuponlar.map((k) => (
                <Fis key={k.id} k={k} tazele={tazele} />
              ))}
            </div>
          )}

          {defter.kirpma.toplam > defter.kirpma.gosterilen && (
            <Not>
              En yeni {defter.kirpma.gosterilen} kupon gösteriliyor (toplam{" "}
              {num(defter.kirpma.toplam, 0)}
              {aralikEtiketi(defter.aralik) && " — bu tarih penceresinde"}) —
              durum ya da tarih filtresiyle daraltabilirsin.
            </Not>
          )}
        </>
      )}

      {kanitHata && <HataBandi mesaj={kanitHata} tazele={tazele} />}

      {/* §8.5 yapi 5/6: "Sol: operasyon expander'lari · Sag: model dogrulama
          ozeti". Ikisi tam genislikte alt alta ve TERS siradaydi (once
          dogrulama, sonra islemler); v1 ayni ayrimi 5/7 kolonla yapiyor. */}
      <div className="kuponlar-alt">
        <div>
          <BolumBasligi not="hepsi denetim günlüğüne yazılır">
            Operasyon
          </BolumBasligi>
          {!kanit && !kanitHata && <Yukleniyor boy={220} />}
          {kanit && (
            <>
              <MakasBolumu d={kanit} tazele={tazele} />
              <IslemBolumu d={kanit} tazele={tazele} />
              <KalibrasyonBolumu k={kanit.kalibrasyon} />
            </>
          )}
          {defter && <MutasyonBolumu mutasyonlar={defter.mutasyonlar} />}
        </div>

        <div>
          <BolumBasligi>Model doğrulama özeti</BolumBasligi>
          {!kanit && !kanitHata && <Yukleniyor boy={320} />}
          {kanit && (
            <KapiKarti g={kanit.kapilar} />
          )}
        </div>
      </div>
    </>
  );
}

/** Seriyi kayit-tarihi penceresine kirpar (istemci filtresi: seri zaten
 *  elde ve LIMIT'siz — liste tarafindaki kirpma sorunu burada YOK).
 *
 *  Gun sinirini `araliktaMi` belirler, yani liste ile AYNI kural: eskiden
 *  `now - N*24sa` idi ve "7 gun" sabahin erken saatinde 8. gunun bir
 *  kismini iceriyordu; kullanici takvim gunu dusunur. */
function kesitle(seri: { t: string; k: number | null }[], aralik: Aralik) {
  if (!aralik.bas && !aralik.bit) return seri;
  return seri.filter((n) => araliktaMi(isoGunu(n.t), aralik));
}

function isaretTuru(
  v: number | null | undefined,
): "pozitif" | "negatif" | undefined {
  if (v == null || v === 0) return undefined;
  return v > 0 ? "pozitif" : "negatif";
}

/** §9.5: "Kullanici dostu hata mesaji + YENIDEN DENE aksiyonu."
 *  Bant `hata` varyantindadir — §3.2'de turuncu "dikkat/kismi veri"nin,
 *  kirmizi hatanin rengidir; burada turuncu kullaniliyordu. */
function HataBandi({ mesaj, tazele }: { mesaj: string; tazele: () => void }) {
  return (
    <Bant tur="hata">
      {mesaj}{" "}
      <button
        type="button"
        className="btn"
        style={{ marginLeft: 10 }}
        onClick={tazele}
      >
        Yeniden dene
      </button>
    </Bant>
  );
}

/** Toplu silme — §8.5 Kurallar: "`Kupon Sil` destructive ikincil aksiyondur;
 *  ONAY ISTER."
 *
 *  Onay adimi bir is akisi icadi DEGIL, spek maddesinin lafzi: v1 bunu
 *  popover + ayri submit ile uyguluyor. Silme geri alinamaz ve tek tikla
 *  cagriliyordu. */
function TopluSilme({ tazele }: { tazele: () => void }) {
  const [onay, setOnay] = useState(false);
  const { hata, mesaj, mesgul, cagir } = useMutasyon(tazele);

  // Genislik siniri onay adimi icindir: `.sayfa-bas-sag` bir flex satiridir
  // ve icindeki blok metin max-content'e kadar buyurdu, baslik satirini
  // tasirirdi. (Kalici yeri `.sil-aksiyon` kuralidir.)
  return (
    <div className="sil-aksiyon" style={{ maxWidth: 320 }}>
      {!onay ? (
        <button
          type="button"
          className="btn btn-yikici"
          onClick={() => setOnay(true)}
        >
          Kupon Sil
        </button>
      ) : (
        <>
          <div className="not" style={{ marginTop: 0 }}>
            Manuel <strong>açık</strong> kuponların tamamı silinir. Tek tek
            silme her kuponun kendi kartındadır; otomatik akış ve sonuçlanmış
            kuponlar <strong>silinemez</strong> — kanıt defteri geriye dönük
            değiştirilmez.
          </div>
          <div className="yan-btn-sira" style={{ marginTop: 8 }}>
            <button
              type="button"
              className="btn btn-yikici"
              disabled={mesgul}
              onClick={() => {
                cagir(api.kuponSilTumu(), "Manuel açık kuponlar silindi.");
                setOnay(false);
              }}
            >
              {mesgul ? "…" : "Evet, sil"}
            </button>
            <button
              type="button"
              className="btn"
              disabled={mesgul}
              onClick={() => setOnay(false)}
            >
              Vazgeç
            </button>
          </div>
        </>
      )}
      {hata && <div className="fis-hata">{hata}</div>}
      {mesaj && (
        <div className="not" style={{ marginTop: 6 }}>
          {mesaj}
        </div>
      )}
    </div>
  );
}

/** Yazan islemlerin ortak ucusu (mesgul/mesaj/hata). Kural reddi sunucudan
 *  AYNEN gelir (ExposureError / KickoffError / StaleOddsError); yalnizca
 *  beklenmeyen ag hatasi genel mesaja cevrilir (§9.5). */
function useMutasyon(tazele: () => void) {
  const [hata, setHata] = useState<string | null>(null);
  const [mesaj, setMesaj] = useState<string | null>(null);
  const [mesgul, setMesgul] = useState(false);

  const cagir = (p: Promise<unknown>, basarili: string) => {
    setMesgul(true);
    setHata(null);
    setMesaj(null);
    p.then(() => {
      setMesaj(basarili);
      tazele();
    })
      .catch((e: unknown) => setHata(hataMetni(e)))
      .finally(() => setMesgul(false));
  };

  return { hata, mesaj, mesgul, cagir };
}

/** KPI kartındaki küçük eğilim çizgisi (DESIGN.md §7.2).
 *
 * YENİ bir metrik üretmez — aşağıdaki grafikte zaten çizilen seriyi
 * küçültüp gösterir. İki noktadan az veriyle HİÇ çizilmez: tek nokta
 * "eğilim" değildir ve düz çizgi yanıltır.
 */
function Sparkline({
  degerler, pozitif,
}: {
  degerler: (number | null)[]; pozitif: boolean;
}) {
  const v = degerler.filter((x): x is number => x != null && Number.isFinite(x));
  if (v.length < 2) return null;
  const [w, h] = [74, 26];
  const lo = Math.min(...v);
  const rng = Math.max(...v) - lo || 1;
  const adim = w / (v.length - 1);
  const pts = v
    .map((x, i) => `${(i * adim).toFixed(1)},${(h - 2 - ((x - lo) / rng) * (h - 4)).toFixed(1)}`)
    .join(" ");
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none"
         fill="none" aria-hidden="true">
      <polyline points={pts} strokeWidth="1.6" strokeLinejoin="round"
                strokeLinecap="round"
                stroke={pozitif ? "var(--positive)" : "var(--negative)"} />
    </svg>
  );
}

/** Kumulatif K/Z cizgisi.
 *
 * §8.5: "K/Z grafiginde sifir cizgisi BELIRGINDIR." Olculdu ve tersiydi:
 * sifir `--border` (#2b3336) ile ciziliyordu, yani sayfadaki EN SONUK
 * cizgiydi — eksen (#3b494b) bile ondan belirgindi. Artik Butce
 * histogramiyla AYNI olcu (`.kz-sifir`, 1.6px text-secondary) ve
 * izgaradan ayrilir (§7.9 "Sifir cizgisi ve karar esikleri diger grid
 * cizgilerinden ayrilir").
 *
 * Izgara cizgileri ETIKETLIDIR: etiketsiz cizgi dekordur (§17) ve zaten
 * eksende yazan degerlerin uzantisidir — yeni sayi turetilmez.
 */
function KzGrafik({ seri }: { seri: { t: string; k: number | null }[] }) {
  const noktalar = seri
    .map((n) => ({ t: new Date(n.t).getTime(), k: n.k ?? 0 }))
    .filter((n) => Number.isFinite(n.t));
  if (noktalar.length === 0) return null;
  const t0 = noktalar[0].t;
  const t1 = noktalar[noktalar.length - 1].t;
  const kler = noktalar.map((n) => n.k);
  // 0 daima eksene dahil: sadece degerlerin araligini almak "her sey
  // pozitif" izlenimi verirdi
  const kMin = Math.min(0, ...kler);
  const kMax = Math.max(0, ...kler);
  const pad = (kMax - kMin) * 0.1 || 1;
  const x = (t: number) =>
    t1 === t0
      ? (G.sol + G.w - G.sag) / 2
      : G.sol + ((t - t0) / (t1 - t0)) * (G.w - G.sol - G.sag);
  const y = (k: number) =>
    G.h - G.alt -
    ((k - (kMin - pad)) / (kMax + pad - (kMin - pad))) * (G.h - G.ust - G.alt);
  const yol = noktalar
    .map((n, i) => `${i ? "L" : "M"}${x(n.t).toFixed(1)} ${y(n.k).toFixed(1)}`)
    .join(" ");
  const son = noktalar[noktalar.length - 1];
  // Tik degerleri: ust sinir, orta ve alt sinir. Ayni degere denk gelenler
  // (ornegin seri tamamen pozitifse kMin = 0) tekillestirilir.
  const tikler = [kMax, (kMin + kMax) / 2, kMin].filter(
    (v, i, a) => a.findIndex((o) => Math.abs(o - v) < 1e-9) === i,
  );
  const gun = (t: number) =>
    damga({ iso: new Date(t).toISOString(), tam: true }, false);

  return (
    <div className="grafik-sar">
      <svg
        className="grafik grafik-genis"
        viewBox={`0 0 ${G.w} ${G.h}`}
        role="img"
        aria-label={`Kümülatif kâr/zarar serisi, ${noktalar.length} sonuçlanan kupon, güncel toplam ${signed(son.k, 2)} birim`}
      >
        {tikler.map((v) => (
          <g key={v}>
            {Math.abs(v) > 1e-9 && (
              <line
                className="izgara-cizgi"
                x1={G.sol}
                y1={y(v)}
                x2={G.w - G.sag}
                y2={y(v)}
              />
            )}
            <text
              className="eksen-yazi"
              x={G.sol - 6}
              y={y(v) + 4}
              textAnchor="end"
            >
              {signed(v, 1)}
            </text>
          </g>
        ))}
        <line className="eksen" x1={G.sol} y1={G.ust} x2={G.sol} y2={G.h - G.alt} />
        <line
          className="kz-sifir"
          x1={G.sol}
          y1={y(0)}
          x2={G.w - G.sag}
          y2={y(0)}
        />
        <path className="grafik-cizgi" d={yol} />
        <circle className="nokta" cx={x(son.t)} cy={y(son.k)} r={3.5} />
        {/* §7.9 hover tooltip: gorunur daireden BUYUK seffaf hedef +
            gercek <title> (erisilebilir agacta da okunur). Yeni sayi yok —
            grafikte zaten cizilen tarih ve toplam. */}
        {noktalar.map((n, i) => (
          <circle
            key={i}
            className="nokta-hedef"
            cx={x(n.t)}
            cy={y(n.k)}
            r={9}
          >
            <title>{`${gun(n.t)} · ${signed(n.k, 2)} birim`}</title>
          </circle>
        ))}
        <text className="eksen-yazi" x={G.sol} y={G.h - 8}>
          {gun(t0)}
        </text>
        <text className="eksen-yazi" x={G.w - G.sag} y={G.h - 8} textAnchor="end">
          {gun(t1)}
        </text>
      </svg>
    </div>
  );
}

/** Kayitli kupon fisi (v1 saved_coupon_slip paritesi). */
function Fis({ k, tazele }: { k: KuponKarti; tazele: () => void }) {
  const [hata, setHata] = useState<string | null>(null);
  const [siliniyor, setSiliniyor] = useState(false);
  // Silme YALNIZ elle acilmis ve ACIK kuponda gorunur: otomatik akis kanit
  // defteridir, sonuclanmis kupon da geriye donuk degistirilemez. Sunucu
  // ikisini de reddediyor; dugmeyi hic cizmemek kullaniciya ONCEDEN soyler.
  const silinebilir = k.elle && k.durum === "open";
  const tek = k.kind !== "combo";
  const kaseli = k.durum !== "open";
  // `.fis-kaseli`: egik damga (§7.8) artik kartin alt-sag kosesinde duruyor
  // ve alt meta satiriyla ayni hizada — meta ona yer ayirmali (v1'de
  // .slip-compact .slip-meta ayni 86px'i ayiriyor).
  const sinif =
    "fis fis-" + (DURUM_SINIFI[k.durum] ?? "acik") +
    (kaseli ? " fis-kaseli" : "") +
    (k.maruziyet ? " fis-maruz" : "");
  return (
    <article className={sinif}>
      {kaseli && (
        <div className={"fis-kase kase-" + DURUM_SINIFI[k.durum]}>
          {DURUM_ADI[k.durum]}
        </div>
      )}
      <div className="fis-bas">
        <span className="fis-id">
          №{String(k.id).padStart(3, "0")} ·{" "}
          {tek ? "TEK MAÇ" : `KOMBİNE ${k.ayaklar.length}'Lİ`}
        </span>
        <span className={"fis-durum d-" + (DURUM_SINIFI[k.durum] ?? "acik")}>
          {DURUM_ADI[k.durum] ?? k.durum}
        </span>
      </div>

      {/* Gorunur METIN, tooltip DEGIL: ekran okuyucu da gormeli */}
      {k.maruziyet && <div className="fis-uyari">AÇIK MARUZİYET</div>}
      {/* H2: sonuc, ikinci kaynagin CELISTIGI bir skordan turedi. Skor
          geriye donuk degistirilmez (defter kararliligi) — kullanici
          kuponun kasesine bakip "kesin" sanmasin diye kart soyler. */}
      {k.celiskili && (
        <div
          className="fis-uyari"
          title="İkinci kaynak bu maçın skoruyla çelişti; skor geriye dönük değiştirilmez, sonuç tartışmalıdır."
        >
          ÇELİŞKİLİ SKOR
        </div>
      )}

      <div className="fis-ayaklar">
        {k.ayaklar.map((a, i) => (
          <div className="fis-ayak" key={i}>
            <div className="ayak-takim">
              {/* Tekli kuponda ayak sonucu = kupon durumu; kase + kenarlik
                  zaten soyluyor, isaret tekrar olurdu (v1 ile ayni kural) */}
              {!tek && (
                <span className={"ayak-isaret m-" + (a.sonuc ?? "none")}>
                  {a.sonuc === "won" ? "✓"
                    : a.sonuc === "lost" ? "✗"
                    : a.sonuc === "void" ? "–" : "•"}
                </span>
              )}
              {/* IKI takimin da armasi (§12 + §2 ilke 5): deplasman armasiz
                  kaliyordu, oysa ayni uygulamanin mac hucresi kalibi ikisini
                  de basiyor. Bulanik eslesme YOK — Arma eslesmeyen takimi
                  bas harfe dusurur (yanlis arma armasizdan kotudur). */}
              <Arma takim={a.ev} lig={a.lig} boyut={16} />
              {a.ev} -{" "}
              <Arma takim={a.dep} lig={a.lig} boyut={16} />
              {a.dep}
            </div>
            <div className="ayak-alt">
              <span className="a-secim">{a.secim}</span>
              {/* Kombinede HANGI ayagin tartismali oldugu kart basligindan
                  okunamaz; teklide kart satiri zaten soyluyor (ayni kural
                  ✓/✗ isaretinde de uygulaniyor — tekrar basilmaz). */}
              {!tek && a.celiskili && (
                <span className="rozet-maruz" title="İkinci kaynak bu maçın skoruyla çelişti">
                  ÇELİŞKİLİ
                </span>
              )}
              <span className="a-tarih">{damga(a.tarih)}</span>
              {/* Tekli kuponda ayak orani = kupon orani (save_coupon
                  "single" yolu) — iki kez basilmaz */}
              {!tek && <span className="a-oran mono">{odds(a.oran)}</span>}
            </div>
          </div>
        ))}
      </div>

      <div className="fis-ozet">
        <div className="fis-perf" />
        <div className="fis-anahtar">
          <span className="k-etiket">{tek ? "oran" : "toplam oran"}</span>
          <span className="fis-toplam mono">{odds(k.toplam_oran)}</span>
          {k.pay_tl != null && k.pay_tl > 0 && (
            <span className="fis-pay">kayıtta {tl(k.pay_tl)}</span>
          )}
          {k.pay_min_alti && <span className="fis-atla">MİN ALTI</span>}
        </div>
        {/* `.fis-alt` DEGIL: o sinif Kupon Oner/Ozet'te flex ozet satiridir
            ve ayni ozgullukte ikinci kez tanimlanip bu satiri eziyordu
            (olculdu — muted 11px yerine flex 12px cizilliyordu). Tasidigi
            sey taban orani ve tutmadir, adi da onu soyler. */}
        <div className="fis-taban mono">
          taban {odds(k.taban)} · tutma {pct(k.tutma, 0)}
        </div>
        <div className="fis-etiketler">
          {k.mbs_engel ? (
            <span className="fis-kotu">MBS ENGELİ</span>
          ) : k.nesine ? (
            k.nesine.taban_alti ? (
              <span className="fis-kotu">NESİNE TABAN ALTI</span>
            ) : k.nesine.pay_tl != null && k.nesine.pay_tl > 0 ? (
              <span className="fis-pay">
                NESİNE {odds(k.nesine.oran)} · şimdi {tl(k.nesine.pay_tl)}
              </span>
            ) : k.nesine.pay_tl != null ? (
              <span className="fis-atla">NESİNE PAYI MİN ALTI</span>
            ) : (
              <span className="fis-atla">NESİNE {odds(k.nesine.oran)}</span>
            )
          ) : null}
        </div>
        <div className="fis-meta">
          Kayıt {damga(k.kayit, false)}
          {k.elle && " · elle"}
          {silinebilir && (
            <button
              type="button"
              className="fis-sil"
              disabled={siliniyor}
              onClick={() => {
                setSiliniyor(true);
                setHata(null);
                api
                  .kuponSil(k.id)
                  .then(tazele)
                  .catch((e: unknown) => setHata(hataMetni(e)))
                  .finally(() => setSiliniyor(false));
              }}
            >
              {siliniyor ? "…" : "Sil"}
            </button>
          )}
        </div>
        {hata && <div className="fis-hata">{hata}</div>}
      </div>
    </article>
  );
}

/** Kapi durumu tek yerden: v1'in _kapi_etiketi'nin karsiligi — yeni bir
 *  yargi URETMEZ, yalniz gecti/beklenir der. */
function kapiMetni(gecti: boolean): string {
  return gecti ? "İyi" : "Eşik bekleniyor";
}

/** §8.5 yapi 6: model dogrulama ozeti (sag kolon). */
function KapiKarti({ g }: { g: Kapilar }) {
  return (
    <Kart
      baslik="Canlıya geçiş kapıları"
      sag={
        <Cip tur={g.ready ? "ok" : "muted"}>
          {g.gecen}/{g.kapi_sayisi} kapı
        </Cip>
      }
    >
      {/* Ikon adlari v1 ile ayni (app.py: olcer/deger/nabiz/dilim/katman),
          eslestirme POZISYONA degil OLCUME gore. */}
      <KpiIzgara>
        <Kpi
          etiket="Canlı log-loss"
          ikon="olcer"
          deger={score(g.logloss)}
          alt={
            g.logloss == null
              // `minN` DEGIL: o KALIBRASYONUN esigi (10) ve buraya baglanmisti,
              // yani olcum yokken kart "en az 10 gerekli" diyordu — oysa
              // log-loss kapisi 30'da acilir ve KARTIN OTEKI DALI zaten
              // `g.logloss_min_n` yaziyordu. Ayni kart kendi icinde celisiyor,
              // ustelik Ozet ve v1 ayni kapi icin "≥30" gosteriyordu: tek
              // kullanici uc yuzeyde iki farkli sayi okuyordu. Bu, projenin
              // 2026-08-11'de CLV gosterimini tekleştirirken kapattigi hatanin
              // aynisi (denetim faziniz bulgusu, 2026-08-13).
              ? `${g.logloss_n} maç · en az ${g.logloss_min_n} gerekli`
              : `frekans bazı (ex-post) ${score(g.baz_logloss)} · kapı ≥${g.logloss_min_n} maçta açılır`
          }
          tur={g.logloss_ok ? "pozitif" : undefined}
        />
        <Kpi
          etiket="CLV (otomatik ayaklar)"
          ikon="nabiz"
          deger={pct(g.clv_yuzde, 1, true)}
          alt={
            g.clv_n
              ? `${g.clv_n} ayak · ort. log ${signed(g.clv_log, 4)}`
              : "kapanış verisi bekleniyor"
          }
          tur={g.clv_ok ? "pozitif" : undefined}
        />
        <Kpi
          etiket="Kapanış kapsamı"
          ikon="dilim"
          deger={g.clv_n ? pct(g.clv_cov, 0) : DASH}
          alt={`eşik ${pct(g.clv_cov_min, 0)} · ${g.clv_days}/${g.clv_days_min} maç günü`}
        />
        {/* §8.1: "Model hazirlik progress'i `mevcut / hedef` biciminde
            gosterilir." Yuzde duz yazi olarak alt satirdaydi; artik
            §7.7 ilerleme cubugu (aria-value* ile) tasiyor. */}
        <Kpi
          etiket="Sonuçlanan otomatik ayak"
          ikon="katman"
          deger={`${g.n} / ${g.n_target}`}
          oran={g.n / Math.max(1, g.n_target)}
          oranOk={g.n_ok}
          alt={
            /* H2: iki serh de aynı KPI'nın altında — "sayaç neyi sayıyor"
               sorusunun cevabı tek yerde durmalı. Çelişkili ayak sayacı
               DÜŞÜRMEZ (skor geriye dönük değiştirilmez), ama sayının
               içindeki tartışmalı payı görünmeden N≥300 okunmamalı. */
            [
              g.n_manual ? `${g.n_manual} elle ayak sayaç dışı` : null,
              g.n_conflict ? `${g.n_conflict} ayak çelişkili skordan` : null,
            ]
              .filter(Boolean)
              .join(" · ") || undefined
          }
          tur={g.n_ok ? "pozitif" : undefined}
        />
        <Kpi
          etiket="Modelin 1X2 isabeti"
          ikon="deger"
          deger={pct(g.isabet, 1)}
          alt="sonuçlanan tahminler — kupon açılmamış maçlar dahil"
        />
      </KpiIzgara>
      <div className="ikili" style={{ marginTop: 12 }}>
        <DSatir
          ad={`Örneklem kapısı (N ≥ ${g.n_target})`}
          deger={kapiMetni(g.n_ok)}
          tur={g.n_ok ? "pozitif" : undefined}
        />
        <DSatir
          ad="CLV kapısı (alt sınır > 0)"
          deger={kapiMetni(g.clv_ok)}
          tur={g.clv_ok ? "pozitif" : undefined}
        />
        <DSatir
          ad={`Log-loss kapısı (≤ ${score(g.band[1], 2)})`}
          deger={kapiMetni(g.logloss_ok)}
          tur={g.logloss_ok ? "pozitif" : undefined}
        />
        <DSatir ad="CLV %95 alt sınırı" deger={signed(g.clv_lo, 4)} />
      </div>
      <Not>
        <strong>N ve CLV yalnız otomatik akıştan sayılır</strong> (source=auto);
        elle açılan kuponlar kanıt defterini kirletmez. CLV değeri kapının
        kendi büyüklüğünden türetilir (ort. log CLV’nin yüzde karşılığı) —
        panelde tek CLV ölçümü vardır. Kapanış kapsamı ve maç günü sayısı
        CLV’nin <em>ön şartıdır</em>, ayrı kapı değildir. Kâğıt dönemde ara
        sıra oynanan gerçek bahisler bu sayaçlara girmez; işlem günlüğünde
        ayrıca işaretlenir.
      </Not>
    </Kart>
  );
}

/** Turkiye makasi — olcum + "yangin merdiveni" elle giris formu.
 *
 * §8.5 yapi 5 geregi AKORDEON: v1'de de expander'dir ("Türkiye makası —
 * otomatik ölçüm"). Form yalniz olcumsuz yakin ayak VARSA cizilir; o
 * durumda akordeon ACIK baslar, cunku o bir istisna halidir ve kapali
 * kutuda saklanirsa kullanici hic gormez.
 */
function MakasBolumu({
  d, tazele,
}: {
  d: DogrulamaYaniti; tazele: () => void;
}) {
  const m = d.makas;
  const ayaklar = m.fiyatlanmamis.ayaklar;
  const { hata, mesaj, mesgul, cagir } = useMutasyon(tazele);
  const [ayakId, setAyakId] = useState<number | null>(null);
  const [ayakOran, setAyakOran] = useState("");
  const sayi = (v: string) => Number(v.replace(",", "."));
  // KONTROLLU acilis: `open={ayaklar.length > 0}` iken basarili kayit
  // listeyi bosaltiyor (makas.unquoted_near_legs fiyatlanan ayagi artik
  // dondurmez) ve panel kullanicinin gozunun onunde KAPANIYORDU — onay
  // mesajini gorme sansi olmadan. Ilk deger ayni kosuldan gelir, sonrasi
  // kullanicinindir.
  const [acik, setAcik] = useState(ayaklar.length > 0);

  return (
    <details
      className="katlanir"
      open={acik}
      onToggle={(e) => setAcik((e.currentTarget as HTMLDetailsElement).open)}
    >
      <summary>
        Türkiye makası — otomatik ölçüm
        <span className="cip-ek" style={{ marginLeft: 10 }}>
          {m.n} ölçülen ayak
        </span>
      </summary>

      {m.n === 0 ? (
        <BosDurum
          ikon="dalga"
          baslik="Henüz ölçüm yok"
          detay="Sabah rutini, maçlar Nesine’nin bülten ufkuna (~2-3 gün) girdikçe oranları otomatik ölçer."
        />
      ) : (
        <>
          <div className="ikili">
            <DSatir
              ad="Ort. makas"
              deger={pct(m.ort_makas, 1, true)}
              tur={isaretTuru(m.ort_makas)}
            />
            <DSatir ad="Medyan makas" deger={pct(m.medyan_makas, 1, true)} />
            <DSatir ad="Taban altı" deger={pct(m.taban_alti, 0)} />
            <DSatir
              ad={`MBS engeli (n=${m.tekli_mbs_n})`}
              deger={pct(m.tekli_mbs_engel, 0)}
            />
            <DSatir
              ad={`Birleşik huni (n=${m.tekli_n})`}
              deger={pct(m.tekli_huni, 0)}
            />
            <DSatir
              ad="Fiyatlanmamış yakın ayak"
              deger={
                m.fiyatlanmamis.doygun
                  ? `${m.fiyatlanmamis.tavan}+`
                  : String(m.fiyatlanmamis.sayi)
              }
            />
          </div>
          {m.by_band.length > 0 && (
            <>
              <div className="mini-baslik">Oran bandı kırılımı</div>
              <div className="ikili">
                {m.by_band.map((b) => (
                  <DSatir
                    key={b.ad}
                    ad={`${b.ad} (n=${b.n})`}
                    deger={pct(b.ort_makas, 1, true)}
                  />
                ))}
              </div>
            </>
          )}
          {m.by_market.length > 0 && (
            <>
              <div className="mini-baslik">Market kırılımı</div>
              <div className="ikili">
                {m.by_market.map((b) => (
                  <DSatir
                    key={b.ad}
                    ad={`${b.market_ad} (n=${b.n})`}
                    deger={pct(b.ort_makas, 1, true)}
                  />
                ))}
              </div>
            </>
          )}
          {m.by_kaynak.length > 0 && (
            <>
              <div className="mini-baslik">Ölçüm kaynağı</div>
              <div className="ikili">
                {m.by_kaynak.map((b) => (
                  <DSatir
                    key={b.ad}
                    ad={`${b.ad} (n=${b.n})`}
                    deger={pct(b.ort_makas, 1, true)}
                  />
                ))}
              </div>
              <Not>
                Kaynak, kuponu kimin açtığı değil <em>platform oranının
                nasıl ölçüldüğüdür</em> (nesine = otomatik çekim, manuel =
                yedek elle giriş).
              </Not>
            </>
          )}
          {/* SAYILAR odds_sim/makas.py SLIP_ROI_KELLY ile AYNI olmak
              zorunda (tek kaynak); tests/test_docs.py bu satiri o sabite
              karsi kilitler. Onceki metin bayat setti ve −3% satirini
              POZITIF gosteriyordu (bayat degerler bilerek alintilanmaz —
              kilit onlari yasakli metin olarak arar). */}
          <Not>
            Karar bağlamı: makas −2% → Kelly ROI +1,2%; −3% → −0,6% (zaten
            eksi); piyasa ort. −0,6%. Kapısız üst sınır +3,7%. Başabaş nokta
            −2% ile −3% arasındadır; karar toptan değil bant bazlı verilir.
          </Not>
        </>
      )}

      {/* Bantlar guard'in DISINDA: icerideyken basarili kayit
          `ayaklar.length`i 0'a dusuruyor, guard kapaniyor ve "Platform
          orani kaydedildi." mesaji FORMLA BIRLIKTE yok oluyordu — yani
          kullanici tam da islemi yaptigi an geri bildirimi kaybediyordu. */}
      {hata && <Bant tur="hata">{hata}</Bant>}
      {mesaj && <Bant tur="ok">{mesaj}</Bant>}

      {/* v1'in "yangin merdiveni" kurali: form yalniz olcumsuz yakin ayak
          VARSA cizilir. Normal isleyiste sabah rutini fiyatliyor. */}
      {ayaklar.length > 0 && (
        <div className="form-blok">
          <div className="mini-baslik">Makas — elle giriş</div>
          <div className="not" style={{ marginTop: 0 }}>
            Maçına 2 günden az kalıp otomatik fiyatlanamayan {ayaklar.length}{" "}
            ayak var. Bu form normalde görünmez; Nesine ucu kırıldığında
            yangın merdivenidir.
          </div>
          <div className="form-satir">
            <select
              aria-label="Ölçümsüz ayak"
              value={ayakId ?? ""}
              onChange={(e) => setAyakId(Number(e.target.value) || null)}
            >
              <option value="">Ayak seç…</option>
              {ayaklar.map((a) => (
                <option key={a.ayak_id} value={a.ayak_id}>
                  {a.mac} · {a.secim_ad} · fiş {odds(a.fis_orani)}
                </option>
              ))}
            </select>
            <input
              type="number"
              step="0.01"
              min="1.01"
              placeholder="Platform oranı"
              aria-label="Platform oranı"
              value={ayakOran}
              onChange={(e) => setAyakOran(e.target.value)}
            />
            <button
              type="button"
              className="btn"
              disabled={mesgul || ayakId == null || !ayakOran}
              onClick={() =>
                cagir(
                  api.makasKotasyon(ayakId as number, sayi(ayakOran)),
                  "Platform oranı kaydedildi.",
                )
              }
            >
              Kaydet
            </button>
          </div>
        </div>
      )}
    </details>
  );
}

/** Canli islem gunlugu — olcum ozeti + kayit formu (v1'de tek expander). */
function IslemBolumu({
  d, tazele,
}: {
  d: DogrulamaYaniti; tazele: () => void;
}) {
  const kuponlar = d.makas.acik_kuponlar;
  const { hata, mesaj, mesgul, cagir } = useMutasyon(tazele);
  const [kuponId, setKuponId] = useState<number | null>(null);
  const [islemOran, setIslemOran] = useState("");
  const [karar, setKarar] = useState("oynandi");
  const sayi = (v: string) => Number(v.replace(",", "."));

  return (
    <details className="katlanir">
      <summary>
        Canlı işlem günlüğü — platforma giriş anı
        <span className="cip-ek" style={{ marginLeft: 10 }}>
          {d.islem.n} kayıt
        </span>
      </summary>

      {d.islem.n === 0 ? (
        <BosDurum
          ikon="dalga"
          baslik="Kayıt yok"
          detay="KURAL: platforma girerken ekrandaki oran fişteki tabanın altındaysa — 0.01 bile — kupon derhal iptal edilir ve buraya işlenir. İptal kaydı kayıp değil altın veridir: sabah yakalanan değerin piyasaca ne hızla fiyatlandığını ölçer."
        />
      ) : (
        <>
          <div className="ikili">
            <DSatir ad="İptal oranı" deger={pct(d.islem.iptal_orani, 0)} />
            <DSatir ad="Ort. kayma" deger={pct(d.islem.ort_kayma, 1, true)} />
            <DSatir
              ad="İptallerde kayma"
              deger={pct(d.islem.iptal_ort_kayma, 1, true)}
            />
            <DSatir
              ad="Gerçek para kaydı"
              deger={
                d.islem.gercek_n
                  ? `${d.islem.gercek_n} / ${d.islem.n}`
                  : `0 / ${d.islem.n}`
              }
            />
          </div>
          <Not>
            Kayma = görülen ÷ sabah ölçümü − 1. “Gerçek para” ayrımı
            10.08.2026’dan itibaren kaydediliyor; öncesi ayrımsızdır (geriye
            dönük uydurma yok). Bu bir <em>karar kaydıdır</em>; N ve CLV
            sayaçları source=auto ayaklardan sayılır ve bundan etkilenmez.
          </Not>
        </>
      )}

      {/* Bantlar guard'in DISINDA (makas bolumuyle ayni gerekce): basarili
          kayit listeyi degistirip formu kapatabilir, onay mesaji formla
          birlikte kaybolmamali. */}
      {hata && <Bant tur="hata">{hata}</Bant>}
      {mesaj && <Bant tur="ok">{mesaj}</Bant>}

      {kuponlar.length > 0 && (
        <div className="form-blok">
          <div className="mini-baslik">Kayıt ekle</div>
          <div className="not" style={{ marginTop: 0 }}>
            Platforma giriş anında görülen <strong>toplam oran</strong> ve
            karar. İptal kayıtları kayıp değil veridir: sabah değerinin ne
            hızla fiyatlandığını ölçer.
          </div>
          <div className="form-satir">
            <select
              aria-label="Kupon"
              value={kuponId ?? ""}
              onChange={(e) => setKuponId(Number(e.target.value) || null)}
            >
              <option value="">Kupon seç…</option>
              {kuponlar.map((k) => (
                <option key={k.kupon_id} value={k.kupon_id}>
                  No {k.kupon_id} · fiş {odds(k.fis_orani)} · taban{" "}
                  {odds(k.taban_oran)}
                </option>
              ))}
            </select>
            <input
              type="number"
              step="0.01"
              min="1.01"
              placeholder="Görülen toplam oran"
              aria-label="Görülen toplam oran"
              value={islemOran}
              onChange={(e) => setIslemOran(e.target.value)}
            />
            <select
              aria-label="Karar"
              value={karar}
              onChange={(e) => setKarar(e.target.value)}
            >
              {/* Gercek/olcum ayrimi (2026-08-10 Hakan karari): kagit
                  donemde ara sira kucuk GERCEK bahis var; defter bunu
                  acikca tasir, tur ayrimsiz kayit anlatiyi bulandirirdi. */}
              <option value="oynandi">oynadım (ölçüm)</option>
              <option value="oynandi-gercek">oynadım (gerçek para)</option>
              <option value="iptal">iptal (taban altı)</option>
            </select>
            <button
              type="button"
              className="btn"
              disabled={mesgul || kuponId == null || !islemOran}
              onClick={() =>
                cagir(
                  api.islemKaydet(kuponId as number, karar, sayi(islemOran)),
                  "İşlem günlüğüne yazıldı.",
                )
              }
            >
              Kaydet
            </button>
          </div>
        </div>
      )}
    </details>
  );
}

/** Kalibrasyon AYRINTISI. Ozet metrikler sag kolonda HER ZAMAN gorunur;
 *  grafik bir tik uzakta (v1'in dizilimi birebir bu). */
function KalibrasyonBolumu({ k }: { k: KalibrasyonBlok }) {
  return (
    <details className="katlanir">
      <summary>
        Canlı model izleme — kalibrasyon grafiği
        <span className="cip-ek" style={{ marginLeft: 10 }}>
          {k.yeterli ? `${k.n} maç` : "örneklem yetersiz"}
        </span>
      </summary>
      {k.yeterli ? (
        <>
          <KalibrasyonGrafigi noktalar={k.noktalar} />
          <div className="tablo-sar">
            <table>
              <thead>
                <tr>
                  <th>Aralık</th>
                  <th className="sag">Modelin dediği</th>
                  <th className="sag">Gerçekleşen</th>
                  <th className="sag">Gözlem</th>
                </tr>
              </thead>
              <tbody>
                {k.noktalar.map((n) => (
                  <tr key={n.aralik}>
                    <td className="mono">{n.aralik}</td>
                    <td className="sag">{pct(n.tahmin_ort, 1)}</td>
                    <td className="sag">{pct(n.gerceklesen, 1)}</td>
                    <td className="sag">{n.adet}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Not>
            Noktalar kesikli çapraza ne kadar yakınsa model o kadar dürüst
            konuşuyor; nokta büyüklüğü o banttaki gözlem sayısıdır.
          </Not>
        </>
      ) : (
        <BosDurum
          ikon="olcer"
          baslik="Örneklem yetersiz"
          detay={
            <>
              En az {k.min_n} sonuçlanan maç gerekir; şu an {k.n} var. Sezon
              ilerledikçe kendiliğinden dolar, <strong>nokta uydurulmaz</strong>.
            </>
          }
        />
      )}
    </details>
  );
}

/** Yazan islemlerin kunyesi — hangi yuzeyde yapildigi. Liste sunucudan
 *  gelir (panel_api.MUTASYON_KUNYE tek kaynak); elle yazilan cumleler
 *  bayatlayip yanlis yer soyluyordu. */
function MutasyonBolumu({ mutasyonlar }: { mutasyonlar: Mutasyon[] }) {
  return (
    <details className="katlanir">
      <summary>Veri yazan işlemler — nerede yapılır</summary>
      <div className="not" style={{ marginTop: 0 }}>
        Hepsi denetim günlüğü, iş kilidi ve cooldown zincirinden geçer
        (<span className="mono">operations.run_mutation</span>). Kupon
        kaydı <strong>Kupon Öner</strong> sayfasındadır; koruma zinciri
        oraya bağlıdır.
      </div>
      <div className="ikili" style={{ marginTop: 8 }}>
        {mutasyonlar.map((m) => (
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
    </details>
  );
}
