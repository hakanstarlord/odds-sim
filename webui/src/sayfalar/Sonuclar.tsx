import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiHata, type DonemTaraflar, type SonucDetay,
         type SonuclarYaniti, type SonucMac } from "../api";
import Arma, { LigArma } from "../bilesenler/Arma";
import TarihFiltresi from "../bilesenler/TarihFiltresi";
import {
  Bant, BolumBasligi, BosDurum, Cip, Kart, Kpi, KpiIzgara, Not,
  SayfaBasligi, Yukleniyor, type DurumTuru,
} from "../bilesenler/Ui";
import { useBugunAnahtari } from "../bugun";
import { DASH, damga, num, odds, pct } from "../fmt";
import { etkinAralik, gecerliMi, kesitAdres, kesitOku, type Kesit } from "../tarih";
import { adresOku, adresYaz } from "../yonlendirme";

/** Sonuçlar — oynanmış maçlar ve istatistikleri.
 *
 * NEDEN AYRI SAYFA: sonuç kaydı zaten otomatiktir (cron `daily` + Veri
 * Yönetimi'ndeki "sonuç işle"); eksik olan o kaydı GÖREBİLMEKTİ. Maç
 * detayı ucu `status='scheduled'` ile sınırlı (O-03, Kupon Öner akışıyla
 * paylaşılan koruma) ve o kapı bilerek gevşetilmedi — oynanmış maç ayrı
 * uçtan okunur.
 *
 * EVREN SEZONDUR. Açık uçlu bir "tümü" YOK: defter sezona göre örgütlü ve
 * tek sezon ~2.000 maç; açık uçlu evren 25.000 satırlık bir yanıt üretir
 * ve "kırpıldı" notu evrenin tanımını yalanlardı.
 *
 * BİR MAÇ = BİR SATIR. Aynı gerçek maç veritabanında iki satır olabilir
 * (canlı akış + arşiv ikizi); birleştirme sunucuda, saf `twin` modülünde.
 * Birleştirilemeyen satır GİZLENMEZ — gerekçesiyle gösterilir.
 */

/** Birleştirme gerekçesi -> kullanıcı cümlesi + çip türü.
 *
 * Sözcük SUNUCUDAN gelen koda BAĞLIDIR (twin.py sabitleri), burada elle
 * uydurulmaz; bilinmeyen kod sessizce "iyi" gösterilmez. Boş hücrenin
 * sebebi tek bir "veri yok" cümlesine indirgenmez — her biri ayrı şey. */
// GERIYE-DOLUM CUMLESI UC KARDESTE AYNIDIR (arsiv-kapali / kaynak-yok /
// arsiv-geride) ve bu KASITLIDIR: ucu de AYNI olayi bekler, farkli olan
// yalnizca arsivin NEREDE oldugudur. 2026-08-28'de olculdu — ucu de farkli
// sayiyordu ("korner ve ilk yari" / "korner, ilk yari ve xG" / "korner, ilk
// yari, kart ve xG"), yani kullanici ayni bekleyis icin uc farkli vaat
// okuyordu. Dogru kume settle.sync_match_stats'in `_KOL` demetinden gelir:
// korner (hc/ac) + ilk yari (hthg/htag/htr) + KART (hy/ay/hr/ar). xG o
// demette YOKTUR — ayri bir hattan (xg.py: Understat/AF) gelir ve
// gecikebilir, o yuzden ayri cumlede ve KOSULLU dille aniliyor.
const IKIZ_METIN: Record<string, { tur: DurumTuru; kisa: string; tam: string }> = {
  eslesti: { tur: "ok", kisa: "İki kaynak", tam: "Canlı akış satırı ile arşiv ikizi eşleşti; istatistikler arşivden." },
  // "takip edilmemiş" DENMEZ: köprü kırıldığında (ad çözülmedi / çoklu
  // aday) maçın canlı satırı listede AYRI durur ve ona tahmin, hatta
  // kupon ayağı bağlı olabilir. Sayfa bunu doğrulayamaz, o yüzden iddia
  // etmez — iki olasılığı da söyler.
  "yalniz-arsiv": { tur: "muted", kisa: "Arşiv", tam: "Yalnız geçmiş veri kaydı: bu satıra bağlı bir canlı akış kaydı bulunamadı. Maç akışta hiç takip edilmemiş olabilir ya da ikizi eşleştirilememiş olabilir (o durumda canlı satırı listede ayrıca durur)." },
  "arsiv-kapali": { tur: "muted", kisa: "Kaynak açılmadı", tam: "football-data bu lig için yeni sezon dosyasını henüz açmadı; açıldığında korner, ilk yarı ve kart geriye dönük dolar (xG ayrı bir kaynaktan — Understat/API-Football — gelir ve gecikebilir)." },
  // GECICILIK SOYLENMELI. Ilk metin yalnizca "arsiv kaydi yok" diyordu ve
  // Hakan hakli olarak "neden bazi maclarda istatistik yok" diye sordu:
  // kardes gerekce (`arsiv-kapali`) "acildiginda geriye donuk dolar"
  // derken bu satir kalici bir eksiklik gibi okunuyordu. Olculdu
  // (2026-08-15): B1 dosyasi 200 donuyor ve icerigi 09/08'de bitiyor,
  // yani 14/08 maci icin ikiz HENUZ yok — birkac gun sonra gelecek.
  "kaynak-yok": { tur: "muted", kisa: "İkiz yok", tam: "Bu ligin geçmiş veri dosyası yayında ama henüz bu tarihe gelmedi (sağlayıcı birkaç gün gecikmeli günceller). Dosya bu maçı kapsayınca korner, ilk yarı ve kart geriye dönük dolar (xG ayrı bir kaynaktan — Understat/API-Football — gelir ve gecikebilir)." },
  // ARSIV_GERIDE — 2026-08-26'da Hakan bildirdi (25.08 SP1 Valencia-Real
  // Betis "Eşleşmedi" diyordu). Sebep ad köprüsü DEĞİLDİ: FD'nin SP1 2627
  // dosyası 24.08'de bitiyordu, ama ±1 gün toleransı komşu günün
  // satırlarını "aday" saydığı için match_twin `kaynak-yok` dalına hiç
  // girmiyordu. `muted` — bu bir ARIZA değil BEKLEYİŞtir; `eslesmedi`nin
  // turuncusu operatörü var olmayan bir ad sorununu aramaya gönderirdi.
  "arsiv-geride": { tur: "muted", kisa: "Arşiv geride", tam: "Bu ligin geçmiş veri dosyası yayında ve akıyor, ama henüz bu tarihe ulaşmadı (elimizdeki en yeni arşiv maçı bu maçtan önce). Dosya ilerleyince korner, ilk yarı ve kart geriye dönük dolar (xG ayrı bir kaynaktan — Understat/API-Football — gelir ve gecikebilir)." },
  eslesmedi: { tur: "warn", kisa: "Eşleşmedi", tam: "Arşiv kaydı var ama bu maça birebir oturmadı — istatistik gösterilmiyor." },
  "coklu-aday": { tur: "warn", kisa: "Belirsiz", tam: "Birden fazla arşiv kaydı aynı maça uyuyor; belirsizlikte eşleştirme yapılmaz." },
  "coklu-sahip": { tur: "warn", kisa: "Çift talep", tam: "Aynı arşiv kaydını birden fazla canlı akış satırı talep ediyor (çoğu zaman ertelenmiş maçın eski satırı hâlâ defterde). Belirsizlikte eşleştirme yapılmaz — hiçbiri istatistiği almaz." },
  "ad-cozulmedi": { tur: "warn", kisa: "Ad çözülmedi", tam: "Takım adı arşiv evrenine çevrilemedi (yeni/terfi eden takım ya da sağlayıcı yazımı)." },
};

const DURUM_METIN: Record<string, { tur: DurumTuru; ad: string }> = {
  settled: { tur: "ok", ad: "Sonuçlandı" },
  finished: { tur: "ok", ad: "Sonuçlandı" },
  bekliyor: { tur: "warn", ad: "Sonuç bekleniyor" },
  // GRI, kirmizi DEGIL: §7.5 tablosu Void'i literal olarak GRI'ye veriyor,
  // §3.2 kirmiziyi "kayip/hata/yuksek risk"e ayiriyor ve void ayak
  // bankroll'da 1.00 ile carpilir — PARA IADE EDILIR, kaybedilmez.
  // Kuponlarim ayni durumu zaten gri gosteriyor (.d-iptal).
  void: { tur: "muted", ad: "Void" },
};

const ILK_SATIR = 100;   // ilk boya; 2.000 satir x ~12 hucre = 25.000 dugum

/** Skorun hangi kaynaktan geldiği (`skor_kaynak`, panel_api._sonuc_mac). */
const SKOR_KUNYE: Record<string, string> = {
  "iki-kaynak": "Canlı akış ve geçmiş veri AYNI skoru söylüyor.",
  celiski: "İki kaynak FARKLI skor söylüyor; ikisi de gösteriliyor, skor geriye dönük değiştirilmez.",
  canli: "Skor canlı akıştan; bu maçın geçmiş veri ikizi bulunamadı.",
  arsiv: "Skor geçmiş veri kaydından.",
};

function ikizBilgi(kod: string) {
  return IKIZ_METIN[kod] ?? { tur: "muted" as DurumTuru, kisa: kod, tam: kod };
}

function sezonAd(kod: string): string {
  return kod.length === 4 ? `${kod.slice(0, 2)}-${kod.slice(2)}` : kod;
}

/** "2-1" ya da bekleyen maçta çizgi. Skor UYDURULMAZ. */
function skorMetni(m: SonucMac): string {
  return m.ev_gol == null || m.dep_gol == null
    ? DASH : `${m.ev_gol}-${m.dep_gol}`;
}

/** Detay dönemi: maç / ilk yarı / ikinci yarı (2026-09-06, Hakan —
 *  Sofascore'un TÜMÜ / 1. / 2. sekmesi örnek). */
type Donem = "mac" | "iy" | "2y";
const DONEMLER: readonly Donem[] = ["mac", "iy", "2y"];
const DONEM_AD: Record<Donem, string> = { mac: "Maç", iy: "1. Yarı", "2y": "2. Yarı" };

/** İkinci yarı golü TÜRETİLMİŞTİR: maç sonu − ilk yarı (lig maçında uzatma
 *  yok). Skor çelişkisinde ya da ilk yarı yoksa null — uydurulmaz. */
function ikinciYari(m: SonucMac): { ev: number; dep: number } | null {
  if (m.skor_celiskili || m.iy_ev == null || m.iy_dep == null
      || m.ev_gol == null || m.dep_gol == null) return null;
  return { ev: m.ev_gol - m.iy_ev, dep: m.dep_gol - m.iy_dep };
}

/** [alt, üst] puan aralığı -> "5" ya da "5–6" (İngiliz ikinci-sarı bandı). */
function aralikMetni(a: number[]): string {
  return a[0] === a[1] ? num(a[0], 0) : `${num(a[0], 0)}–${num(a[1], 0)}`;
}

/** api-football yarı satırları (2026-09-06). Anahtar donem_istatistik.KOLONLAR
 *  ile aynı; sıra Sofascore düzenine yakın. Korner/sarı/kırmızı MAÇ
 *  sekmesinde FD'den zaten var — orada yalnız `yalnizYari` OLMAYAN AF
 *  satırları eklenir; yarı sekmelerinde hepsi AF'den. */
const AF_SATIRLAR: { k: string; ad: string; yuzde?: boolean; xg?: boolean;
                     yalnizYari?: boolean }[] = [
  { k: "xg", ad: "xG", xg: true, yalnizYari: true },
  { k: "topla", ad: "Topla oynama", yuzde: true },
  { k: "sut", ad: "Toplam şut" },
  { k: "sut_isabet", ad: "İsabetli şut" },
  { k: "sut_blok", ad: "Blok şut" },
  { k: "korner", ad: "Korner", yalnizYari: true },
  { k: "ofsayt", ad: "Ofsayt" },
  { k: "faul", ad: "Faul" },
  { k: "sari", ad: "Sarı kart", yalnizYari: true },
  { k: "kirmizi", ad: "Kırmızı kart", yalnizYari: true },
  { k: "kurtaris", ad: "Kaleci kurtarışı" },
  { k: "pas", ad: "Pas" },
  { k: "pas_yuzde", ad: "Pas isabeti", yuzde: true },
];

function AfSatirlari({ t, yari }: { t: DonemTaraflar; yari: boolean }) {
  return (
    <>
      {AF_SATIRLAR.filter((s) => yari || !s.yalnizYari).map((s) => (
        <Kiyas key={s.k} ad={s.ad} ev={t.ev[s.k]} dep={t.dep[s.k]}
               bicim={s.yuzde ? (v) => `${num(v, 0)}%` : s.xg ? (v) => num(v, 2) : undefined}
               not="Kaynak: api-football" />
      ))}
    </>
  );
}

/** Kart puanı künyesi (hücre/satır title'ı). Formül sunucuda
 *  (settle.kart_puan_araligi); burada yalnız SÖZÜ yazılır. */
function kartPuanNotu(m: SonucMac): string {
  const bant = m.kart_puan != null && m.kart_puan[0] !== m.kart_puan[1];
  return "Kart puanı (sarı 1 / kırmızı 2): toplam "
    + (m.kart_puan ? aralikMetni(m.kart_puan) : DASH)
    + (bant ? ". Aralık: İngiliz/İskoç liglerinde ikinci sarının ilk sarısı kaynakta yazılmaz." : ".");
}

export default function Sonuclar() {
  const ilk = useRef(adresOku()).current;
  const [sezon, setSezon] = useState<string | null>(ilk.sezon ?? null);
  const [ligler, setLigler] = useState<string[]>(
    ilk.lig ? ilk.lig.split(",").filter(Boolean) : []);
  const [feeder, setFeeder] = useState(ilk.feeder === "1");
  const [kesit, setKesit] = useState<Kesit>(() => kesitOku(ilk, "gecmis"));
  const [secili, setSecili] = useState<number | null>(
    ilk.mac ? Number(ilk.mac) : null);
  const [d, setD] = useState<SonuclarYaniti | null>(null);
  const [hata, setHata] = useState<string | null>(null);
  const [limit, setLimit] = useState(ILK_SATIR);
  const [yenile, setYenile] = useState(0);

  // Adres yazma niyeti: `niyet` kullanıcı dokunuşu (pushState), `turev`
  // geri tuşuyla gelen durum (hiç yazma). Tek bayrak yetmez — filtre
  // değişince seçim de düştüğü için "düzeltme" hep true görünürdü
  // (Değer Analizi turunda ölçülmüş hata).
  const niyet = useRef(false);
  const turev = useRef(false);
  const kullanici = () => { niyet.current = true; };

  const tarihGecerli = gecerliMi(kesit);
  // Gün sınırında yeniden çizdirir: pencere zamana bağlı OLMAYAN bir
  // memo'da tutulursa gece yarısından sonra "7G" dünden başlardı (H7).
  const bugun = useBugunAnahtari();
  const aralik = useMemo(
    () => (tarihGecerli ? etkinAralik(kesit, "gecmis") : { bas: null, bit: null }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [kesit, tarihGecerli, bugun]);

  useEffect(() => {
    const kontrol = new AbortController();
    let iptal = false;                       // H5: geç yanıt yenisini EZMEZ
    setD(null);
    api.sonuclar({ sezon, feeder, bas: aralik.bas, bit: aralik.bit },
                 kontrol.signal)
      .then((y) => { if (!iptal) { setD(y); setHata(null); setLimit(ILK_SATIR); } })
      .catch((e: unknown) => {
        if (iptal || (e instanceof DOMException && e.name === "AbortError")) return;
        setHata(e instanceof ApiHata ? e.detay
          : "Sonuçlar alınamadı — bağlantıyı kontrol edin.");
      });
    return () => { iptal = true; kontrol.abort(); };
  }, [sezon, feeder, aralik.bas, aralik.bit, yenile]);

  useEffect(() => {
    const dinle = () => {
      turev.current = true;
      const a = adresOku();
      setSezon(a.sezon ?? null);
      setLigler(a.lig ? a.lig.split(",").filter(Boolean) : []);
      setFeeder(a.feeder === "1");
      setKesit(kesitOku(a, "gecmis"));
      setSecili(a.mac ? Number(a.mac) : null);
    };
    window.addEventListener("popstate", dinle);
    return () => window.removeEventListener("popstate", dinle);
  }, []);

  useEffect(() => {
    adresYaz({
      sayfa: "sonuclar",
      sezon,
      lig: ligler.length ? ligler.join(",") : null,
      feeder: feeder ? "1" : null,
      mac: secili != null ? String(secili) : null,
      ...kesitAdres(kesit),
    }, !niyet.current || turev.current);
    niyet.current = false;
    turev.current = false;
  }, [sezon, ligler, feeder, secili, kesit]);

  // LIG SUZGECI ISTEMCIDE: sunucuya giden eksen (sezon, feeder, tarih) —
  // lig altkumesi sunucu ekseni olsaydi onbellek anahtar uzayi 2^6 katina
  // cikar ve her cip tiklamasi tam sezonu yeniden kurardi.
  const gorunen = useMemo(
    () => (d?.maclar ?? []).filter(
      (m) => ligler.length === 0 || ligler.includes(m.lig)),
    [d, ligler]);

  const seciliMac = secili != null
    ? gorunen.find((m) => m.id === secili) ?? null : null;
  const olasiIkiz = gorunen.filter((m) => m.olasi_ikiz).length;
  // KPI ALTYAZISI SAYIYLA AYNI EVRENI SOYLEMELI. Sayilar `gorunen`den
  // gelir: sunucu TARIH penceresini, istemci LIG suzgecini uygular.
  // Altyazi bir donem sabit "sezon toplami" / "· 26-27" diyordu, yani
  // 7G secili bir ekranda pencereye dusmus bir 0, sezon etiketiyle
  // "unutulan mac yok" diye okunabiliyordu — oysa sayfanin var olma
  // sebebi tam da "sistem bunu unuttu mu?" sorusu.
  const kapsamMetni = [
    d && (d.aralik.bas || d.aralik.bit) ? "seçili tarih aralığında"
      : `${d ? sezonAd(d.sezon) : ""} sezonu`,
    ligler.length ? "seçili liglerde" : null,
  ].filter(Boolean).join(" · ");

  return (
    <>
      <SayfaBasligi
        baslik="Sonuçlar"
        alt={
          <>
            Oynanmış maçlar ve istatistikleri. Sonuçlar <strong>otomatik
            kaydedilir</strong> (günlük rutin + Veri Yönetimi’ndeki sonuç
            işleme); bu sayfa o kaydı gösterir, değiştirmez.
          </>
        }
        sag={d && <Cip tur="muted" nokta={false}>{sezonAd(d.sezon)} sezonu</Cip>}
      />

      {hata && (
        <Bant tur="hata">
          {hata}{" "}
          <button type="button" className="btn" style={{ marginLeft: 8 }}
                  onClick={() => setYenile((n) => n + 1)}>
            Yeniden dene
          </button>
        </Bant>
      )}

      {!d && !hata && (
        <div style={{ display: "grid", gap: 16 }}>
          <Yukleniyor boy={104} />
          <Yukleniyor boy={360} />
        </div>
      )}

      {d && (
        <>
          <Kart baslik="Filtre">
            {/* SELECT `.form-satir`in DOGRUDAN cocugu olmali: 44px dokunma
                tabani `.form-satir > select` ile veriliyor (inen secici
                bilerek daraltilmisti — `.alan` bir KOLON ve flex-basis
                orada YUKSEKLIK olarak olculuyordu). `.alan` icine
                konuldugunda 375px'te 19px olculdu. */}
            <span className="etiket" id="sezon-etiket">Sezon</span>
            <div className="form-satir">
              <select
                aria-labelledby="sezon-etiket"
                value={d.sezon}
                onChange={(e) => { kullanici(); setSecili(null);
                                   setSezon(e.target.value); }}
              >
                {d.sezonlar.map((s) => (
                  <option key={s} value={s}>{sezonAd(s)} sezonu</option>
                ))}
              </select>
            </div>

            <span className="etiket" id="lig-etiket">Lig</span>
            <div className="lig-secici" role="group" aria-labelledby="lig-etiket">
              {d.ligler.map((l) => {
                const acik = ligler.length === 0 || ligler.includes(l.kod);
                return (
                  <button
                    key={l.kod}
                    type="button"
                    className={"cip" + (acik ? " secili" : "")}
                    aria-pressed={acik}
                    onClick={() => {
                      const s = new Set(ligler.length ? ligler
                        : d.ligler.map((x) => x.kod));
                      if (s.has(l.kod)) s.delete(l.kod); else s.add(l.kod);
                      kullanici();
                      setSecili(null);
                      setLigler(s.size === d.ligler.length ? [] : [...s]);
                    }}
                  >
                    <LigArma lig={l.kod} boyut={16} /> {l.ad}
                  </button>
                );
              })}
            </div>

            {/* Eksen MAC tarihidir — Kuponlarim KAYIT tarihi kullanir ve
                belirsizlik filtreyi yaniltici yapar. Pencere TEK YERDE
                hesaplanip prop olarak gecer (H7). */}
            <TarihFiltresi
              kesit={kesit}
              setKesit={(k) => { kullanici(); setSecili(null); setKesit(k); }}
              yon="gecmis"
              etiket="Maç tarihi"
              ad="sonuc-tarih"
              aralik={aralik}
            />

            {/* `.fis-sec` = 44px dokunma tabanli onay satiri (Kupon
                Oner'de de o kullaniliyor); yeni bir sinif acilmaz. */}
            <label className="fis-sec">
              <input type="checkbox" checked={feeder}
                     onChange={(e) => { kullanici(); setSecili(null);
                                        setFeeder(e.target.checked); }} />
              <span>Besleme liglerini de göster</span>
            </label>
            {feeder && (
              <Not>
                Besleme ligleri <strong>modeli eğitir, bahis akışına
                girmez</strong>: tahmin ve kupon bağlantıları boştur. T1B ve
                B1B günlük rutinde tazelenmez, yani bu sezona ait maç
                göstermeyebilirler.
              </Not>
            )}
          </Kart>

          <KpiIzgara>
            {/* SAYILAN SEY SATIRDIR, MAC DEGIL: kopru kirildiginda ayni
                gercek mac iki satir kalir (canli + arsiv) ve ikisi de
                sayilir. Sayfa aynı ekranda "bu ikisi aynı maç olabilir"
                deyip ikisini birden saymamali — olasi ikiz varsa sayi
                SISKINDIR ve bunu KENDISI soyler. */}
            <Kpi etiket="Maç" ikon="takvim" deger={num(gorunen.length, 0)}
                 alt={
                   <>
                     {kapsamMetni}
                     {olasiIkiz > 0 && (
                       <span className="uyari-metin">
                         {" "}· {num(olasiIkiz, 0)} satır olası ikiz, sayı
                         şişkin olabilir
                       </span>
                     )}
                   </>
                 } />
            <Kpi etiket="İstatistikli" ikon="veri"
                 deger={num(gorunen.filter((m) => m.istatistik_var).length, 0)}
                 alt="korner / ilk yarı / kart verisi olan (xG ayrı kolonda)" />
            {/* KAPSAM YAZILI: Veri Yönetimi'nde AYNI ADLI bir sayaç var ve
                o TÜM defteri sayar (lig/sezon/kaynak ayrımı yok). Buraya
                oradan bağlantı verildiği için iki sayının farkı
                açıklanmazsa kullanıcı "3 maç çözülmüş" sanır. */}
            <Kpi etiket="Sonuç bekleyen" ikon="saat"
                 deger={num(gorunen.filter((m) => m.durum === "bekliyor").length, 0)}
                 tur={gorunen.some((m) => m.durum === "bekliyor")
                   ? "uyari" : undefined}
                 alt={`kickoff geçti, skor yok · ${kapsamMetni}`} />
            <Kpi etiket="Çelişkili skor" ikon="uyari"
                 deger={num(gorunen.filter((m) => m.skor_celiskili).length, 0)}
                 tur={gorunen.some((m) => m.skor_celiskili) ? "uyari" : undefined}
                 alt="iki kaynak ayrı söylüyor" />
          </KpiIzgara>

          {d.sezon_kolon_sapmasi > 0 && (
            <Bant tur="uyari">
              {d.sezon_kolon_sapmasi} arşiv kaydının sezon kolonu, tarihinden
              türetilen sezonla uyuşmuyor. Sezon sınırı Temmuz çıpasına
              dayanır; bir lig takvimini kaydırmışsa bu pencere yeniden
              ölçülmeli.
            </Bant>
          )}

          <Kart
            baslik="Maçlar"
            sag={
              <Cip tur="muted" nokta={false} kucuk>
                {num(gorunen.length, 0)} maç
              </Cip>
            }
          >
            {gorunen.length === 0 ? (
              // BOS DURUMUN SEBEBI TEK CUMLEYE INDIRILMEZ (§9.2). DIKKAT:
              // `d.maclar` SUNUCUDA zaten tarih suzgecinden gecmis halidir,
              // yani "bos mu" sorusu tek basina sezonun bos oldugunu
              // GOSTERMEZ — tarayicida goruldu: 2.063 macli sezonda 30G
              // secilince ekran "sezonda mac kaydi yok" diyordu. Ayrim
              // UYGULANAN filtreden yapilir.
              // DAL SIRASI KANITLANABILIRLIGE gore: `d.maclar` sunucuda
              // TARIHLE suzulmus ama LIG suzgeci istemcide oldugu icin,
              // "dolu geldi ama ekranda bos" KESIN olarak lig filtresini
              // suclar. Once tarihi sinamak yanlis tavsiye uretiyordu:
              // kullanici T1 secip E0 macinin oldugu gunu istediginde
              // "araligi genisletin" diyordu — 90 gune cikarmak hicbir sey
              // degistirmez, engelleyen lig cipidir.
              // Ayrica tarih dalinda "sezonda mac VAR" DENMEZ: istemci
              // bunu bilemez, cunku elindeki liste zaten tarihle suzulmus.
              <BosDurum
                ikon="takvim"
                baslik={
                  d.maclar.length > 0
                    ? "Seçili liglerde maç yok"
                    : d.aralik.bas || d.aralik.bit
                      ? "Seçilen tarih aralığında maç yok"
                      : "Bu sezonda henüz oynanmış maç yok"
                }
                detay={
                  d.maclar.length > 0
                    ? `Bu aralıkta ${num(d.maclar.length, 0)} maç var; seçili lig filtresi hepsini eliyor.`
                    : d.aralik.bas || d.aralik.bit
                      ? "Tarih aralığını genişletmeyi ya da “Tümü”ne dönmeyi deneyin. Sezon başında geçmiş veri dosyaları henüz açılmamış olabilir."
                      : "Sezon başında bu normaldir: canlı akış maçları oynandıkça, geçmiş veri dosyaları da sağlayıcı yayınladıkça dolar."
                }
              />
            ) : (
              <>
                <div className="tablo-sar yogun">
                  <table>
                    <thead>
                      <tr>
                        <th>Tarih</th>
                        <th>Lig</th>
                        <th>Maç</th>
                        <th className="sag">Skor</th>
                        <th className="sag">İY</th>
                        <th className="sag">Korner</th>
                        <th className="sag" title="Sarı kart ev-deplasman; kırmızı varsa yanında">Kart</th>
                        <th className="sag">xG</th>
                        <th>Model</th>
                        <th>Kaynak</th>
                      </tr>
                    </thead>
                    <tbody>
                      {gorunen.slice(0, limit).map((m) => (
                        <SonucSatiri
                          key={`${m.canli_id ?? "a"}-${m.arsiv_id ?? "c"}-${m.id}`}
                          m={m}
                          secili={m.id === secili}
                          sec={() => { kullanici();
                                       setSecili(m.id === secili ? null : m.id); }}
                        />
                      ))}
                    </tbody>
                  </table>
                </div>
                {gorunen.length > limit && (
                  <button type="button" className="btn"
                          style={{ marginTop: 12 }}
                          onClick={() => setLimit((n) => n + 250)}>
                    Daha fazla göster ({num(gorunen.length - limit, 0)} maç daha)
                  </button>
                )}
              </>
            )}
            <Not>
              Korner, ilk yarı, kart ve xG <strong>geçmiş veri kaydından</strong>
              {" "}gelir; canlı akış satırında xG hiç tutulmaz. Bir maçın
              geçmiş veri ikizi bulunamadıysa istatistik <em>gösterilmez</em>
              {" "}— “Kaynak” kolonu her satırda sebebini söyler. Model
              olasılığı maça ait <strong>en son</strong> tahmin etiketinden
              okunur, farklı etiketler ortalanmaz.
            </Not>
          </Kart>

          {seciliMac && (
            <Detay m={seciliMac} kapat={() => { kullanici(); setSecili(null); }} />
          )}
        </>
      )}
    </>
  );
}

function SonucSatiri({ m, secili, sec }: {
  m: SonucMac; secili: boolean; sec: () => void;
}) {
  const ikiz = ikizBilgi(m.ikiz);
  const durum = DURUM_METIN[m.durum];
  return (
    // ROL VERILMEZ (Deger.tsx:660-668 emsali). `role="button"` <tr>'nin
    // ortuk `row` rolunu ezer ve tarayici BUTTON'un TUM torunlarina
    // `presentation` uygular: dokuz <td>'nin dokuzu da yassilasir, baslik
    // <-> hucre iliskisi kopar ve satirin erisilebilirlik agacindaki tek
    // karsiligi sabit `aria-label` olur — skor, IY, korner, xG, model
    // isabeti ve bu sayfanin butun durustluk yukunu tasiyan "Kaynak"
    // gerekcesi HIC duyurulmaz. DESIGN.md §10 tablo semantigini sart
    // kosuyor. Tiklanabilirlik tabIndex + onKeyDown ile korunur.
    <tr
      className={"tiklanir" + (secili ? " secili" : "")}
      tabIndex={0}
      aria-current={secili ? "true" : undefined}
      onClick={sec}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); sec(); }
      }}
    >
      <td className="mono nowrap">{damga(m.tarih, false)}</td>
      <td className="nowrap">
        <span className="lg">
          <LigArma lig={m.lig} boyut={20} />
          <span className="nm">{m.lig_ad}</span>
        </span>
      </td>
      <td>
        {/* Iki satirli mac hucresi: Deger Analizi'ndeki `.mac-satir`
            kalibinin AYNISI — ayni kavram iki tabloda farkli sinifla
            yazilmaz. */}
        <div className="mac-satir">
          <Arma takim={m.ev} lig={m.lig} boyut={18} /> {m.ev}
        </div>
        <div className="mac-satir">
          <Arma takim={m.dep} lig={m.lig} boyut={18} /> {m.dep}
        </div>
        {m.kupon_ayak > 0 && (
          // NOTR rozet: gecmis mac sayfasinda "bu maca kupon acmistim"
          // bir uyari degil baglamdir. Uyari rengi yalnizca ASAGIDAKI
          // "olasi ikiz"e ait (o gercekten bir belirsizlik uyarisi).
          <span className="rozet-not">KUPON · {m.kupon_ayak} ayak</span>
        )}
        {m.saglayici_celiskisi && (
          <span className="rozet-maruz"
                title="Üçüncü kaynak (api-football) maç bitiminde BAŞKA bir skor bildirmişti. Skor geriye dönük değiştirilmez — bu bir işarettir, düzeltme değil.">
            SAĞLAYICI FARKLI
          </span>
        )}
        {m.olasi_ikiz && (
          <span className="rozet-maruz" title="Bu satırla eşleştirilemeyen başka bir kayıt aynı maç OLABİLİR; otomatik birleştirme yapılmadı.">
            OLASI İKİZ
          </span>
        )}
      </td>
      <td className="sag mono skor-hucre">
        {m.skor_celiskili ? (
          <span className="uyari-metin"
                title={`Canlı akış ${m.canli_skor?.join("-")}, geçmiş veri ${m.arsiv_skor?.join("-")} diyor. Skor geriye dönük değiştirilmez.`}>
            {m.canli_skor?.join("-")} / {m.arsiv_skor?.join("-")}
          </span>
        ) : m.durum === "void" ? (
          // VOID "bekliyor" DEGILDIR: mac iptal, skor hic gelmeyecek.
          // Ayni satir Kaynak kolonunda zaten "Void" diyor ve
          // "Sonuc bekleyen" KPI'si bunu SAYMIYOR — turuncu "Bekliyor"
          // cipi tabloyla KPI'yi da celistiriyordu.
          <span className="muted">{DASH}</span>
        ) : m.ev_gol == null ? (
          <Cip tur="warn" kucuk>Bekliyor</Cip>
        ) : (
          // SKOR VARSA GIZLENMEZ. Ilk yazim `durum === "bekliyor"` dalinda
          // skoru saklayip yalniz cip basiyordu, ama ayni satirin Model
          // kolonu O SKORDAN turetilen ✓/✕ isabetini gosteriyordu ve detay
          // karti hem "2-1" hem "Sonuc bekleniyor" diyordu — ayni mac icin
          // uc farkli cevap. Durum bilgisi Kaynak kolonunda ve detayda
          // kalir; skor bilindigi anda soylenir (Y-10: goster, duzeltme).
          // ALAN KUNYESI: skorun NEREDEN geldigi hucrenin kendi title'inda.
          // Satir rozeti DEGIL cunku tek "kaynak" rozeti iki BAGIMSIZ
          // olcumun uyustugunu ima ederdi — korner tek olcumdur.
          <span title={[SKOR_KUNYE[m.skor_kaynak ?? ""] ?? undefined,
                        m.durum === "bekliyor"
                          ? "Canlı akış henüz doğrulamadı (çapraz kaynak kapısı)."
                          : undefined].filter(Boolean).join(" ")}>
            {skorMetni(m)}
            {m.durum === "bekliyor" && <span className="muted"> ·&nbsp;akış bekliyor</span>}
          </span>
        )}
      </td>
      {/* BOS HUCRE KENDI SEBEBINI TASIR. Gerekce Kaynak kolonunda zaten
          yazili ama kullanicinin "—" ile o kolonu ZIHNEN baglamasi
          gerekiyordu; Hakan "bazi maclarda istatistik yok" diye sordu.
          Ayni cumle hucrenin title'ina da konur. */}
      <td className="sag mono">
        {m.iy_ev == null ? <span className="muted" title={ikiz.tam}>{DASH}</span>
          : `${m.iy_ev}-${m.iy_dep}`}
      </td>
      <td className="sag mono">
        {m.korner_ev == null ? <span className="muted" title={ikiz.tam}>{DASH}</span>
          : `${m.korner_ev}-${m.korner_dep}`}
      </td>
      {/* KART (2026-09-06): sarı kutu + sarı "ev-dep", kırmızı varsa kırmızı
          kutu + "ev-dep". İlk yazımda yalnız kırmızının kutusu vardı ve
          Hakan canlıda "2-1 ▮1-0" hücresini sordu — kutusuz sarı sayının
          yanında kırmızı sayı ne olduğu belirsiz bir ekti; iki sayı da
          kendi kutusuyla okunur. Puan (sarı 1 / kırmızı 2) ve İngiliz bandı
          hücrenin title'ında — market ekseni PUAN olduğu için (Tahminler
          "Kart 4.5 Üst") ham sayı ile puan ayrı söylenir. */}
      <td className="sag mono nowrap">
        {m.sari_ev == null || m.sari_dep == null ? (
          <span className="muted" title={ikiz.tam}>{DASH}</span>
        ) : (
          <span title={`Sarı ${m.sari_ev}-${m.sari_dep}, kırmızı ${m.kirmizi_ev ?? DASH}-${m.kirmizi_dep ?? DASH}. ${kartPuanNotu(m)}`}>
            <span className="kart-sari">
              <i className="kart-ikon sari" aria-hidden="true" />
              <span className="gorunmez">sarı </span>
              {m.sari_ev}-{m.sari_dep}
            </span>
            {((m.kirmizi_ev ?? 0) > 0 || (m.kirmizi_dep ?? 0) > 0) && (
              <span className="kart-kirmizi">
                <i className="kart-ikon" aria-hidden="true" />
                <span className="gorunmez">kırmızı </span>
                {m.kirmizi_ev}-{m.kirmizi_dep}
              </span>
            )}
          </span>
        )}
      </td>
      <td className="sag mono">
        {m.xg_ev == null ? (
          // xG icin EK sebep var: canli akis satirinda xG HIC tutulmaz,
          // yani ikiz gelmeden xG hicbir kosulda gelemez.
          <span className="muted"
                title={`${ikiz.tam} (xG yalnız geçmiş veri kaydında tutulur.)`}>
            {DASH}
          </span>
        ) : (
            <span title={`Kaynak: ${m.xg_kaynak ?? "bilinmiyor"}`}>
              {num(m.xg_ev, 2)}-{num(m.xg_dep, 2)}
            </span>
          )}
      </td>
      <td className="nowrap">
        {!m.tahmin ? <span className="muted">{DASH}</span> : (
          <span title={`Model: ${m.tahmin.model ?? DASH}`}>
            <span className="mono">{pct(
              m.tahmin[m.tahmin.mod as "H" | "D" | "A"], 0)}</span>{" "}
            <span className="muted">
              {m.tahmin.mod === "H" ? "1" : m.tahmin.mod === "D" ? "X" : "2"}
            </span>{" "}
            {m.tahmin.isabet == null ? null
              : m.tahmin.isabet
                ? <span className="pozitif" title="Model en olası dediğini tutturdu">✓</span>
                : <span className="negatif" title="Model en olası dediğini tutturamadı">✕</span>}
          </span>
        )}
      </td>
      <td className="nowrap">
        <Cip tur={ikiz.tur} kucuk nokta={false}>
          <span title={ikiz.tam}>{ikiz.kisa}</span>
          {/* Tam gerekce BIR DONEM yalniz `title`daydi, yani klavye ve
              ekran okuyucu kullanicisina hicbir yoldan ulasmiyordu —
              oysa bu kolon sayfanin butun durustluk yukunu tasiyor. */}
          <span className="gorunmez"> — {ikiz.tam}</span>
        </Cip>
        {durum && m.durum === "void" && (
          <Cip tur={durum.tur} kucuk nokta={false}>{durum.ad}</Cip>
        )}
      </td>
    </tr>
  );
}

function Detay({ m, kapat }: { m: SonucMac; kapat: () => void }) {
  const [d, setD] = useState<SonucDetay | null>(null);
  const [hata, setHata] = useState<string | null>(null);
  const [donem, setDonem] = useState<Donem>("mac");

  useEffect(() => {
    const kontrol = new AbortController();
    let iptal = false;
    setD(null);
    setHata(null);
    api.sonucDetay(m.id, kontrol.signal)
      .then((y) => { if (!iptal) setD(y); })
      .catch((e: unknown) => {
        if (iptal || (e instanceof DOMException && e.name === "AbortError")) return;
        setHata(e instanceof ApiHata ? e.detay : "Detay alınamadı.");
      });
    return () => { iptal = true; kontrol.abort(); };
  }, [m.id]);

  const ikiz = ikizBilgi(m.ikiz);
  const iyVar = m.iy_ev != null && m.iy_dep != null;
  const y2 = ikinciYari(m);
  // Yarı bazlı istatistik detaydan gelir (d yüklenene kadar yalnız gol).
  const af = d?.donem?.donemler?.[donem] ?? null;
  // Skor çelişkisinde kıyas satırı taraf TUTMAZ — tahta iki skoru yazar.
  const celiskisiz = (v: number | null) => (m.skor_celiskili ? null : v);
  return (
    <Kart
      baslik={`${m.ev} — ${m.dep}`}
      sag={
        <button type="button" className="btn" onClick={kapat}>Kapat</button>
      }
    >
      {/* SKOR TAHTASI + DÖNEM SEÇİCİ (2026-09-06, Hakan: "1. yarı, 2. yarı
          ve bütün maçın verilerini görebileceğimiz bir arayüz" —
          Sofascore'un TÜMÜ / 1. / 2. sekmesi örnek). Yarı sekmelerinde
          yalnız GOL vardır: football-data yarı bazında yalnız ilk yarı
          SKORUNU yayınlar; yarı bazlı korner/kart/xG kaynağı BAĞLI DEĞİL
          (api-football `half=true` sağlıyor — ölçüldü 2026-09-06, ayrı
          karar). İkinci yarı golü TÜRETİLMİŞTİR (maç sonu − ilk yarı) ve
          etiketi bunu söyler. */}
      <div className="skor-tahta">
        <div className="st-takim">
          <Arma takim={m.ev} lig={m.lig} boyut={34} />
          <span className="st-ad">{m.ev}</span>
        </div>
        <div className="st-orta">
          <div className="st-skor">
            {m.skor_celiskili ? (
              <span className="uyari-metin"
                    title="İki kaynak farklı skor söylüyor; skor geriye dönük değiştirilmez.">
                {m.canli_skor?.join("-")} / {m.arsiv_skor?.join("-")}
              </span>
            ) : skorMetni(m)}
          </div>
          <div className="st-alt muted">
            İY {iyVar ? `${m.iy_ev}-${m.iy_dep}` : DASH}
            {" · "}
            {m.durum === "bekliyor" && m.ev_gol != null
              // "Sonuç bekleniyor" tek başına, üstünde skor yazarken
              // çelişki okunur: bekleyen şey SKOR değil, akışın onayıdır.
              ? "akış doğrulaması bekleniyor"
              : (DURUM_METIN[m.durum]?.ad ?? m.durum)}
          </div>
        </div>
        <div className="st-takim sag">
          <span className="st-ad">{m.dep}</span>
          <Arma takim={m.dep} lig={m.lig} boyut={34} />
        </div>
      </div>
      <div className="st-meta muted">
        {damga(m.tarih, true)} · {m.lig_ad} · Kaynak: {ikiz.kisa}
      </div>

      <div className="lig-secici donem-secici" role="group" aria-label="Dönem">
        {DONEMLER.map((k) => (
          <button
            key={k}
            type="button"
            className={"cip" + (donem === k ? " secili" : "")}
            aria-pressed={donem === k}
            onClick={() => setDonem(k)}
          >
            {DONEM_AD[k]}
          </button>
        ))}
      </div>

      {donem === "mac" && (
        <div className="kiyas-liste">
          <Kiyas ad="Gol" ev={celiskisiz(m.ev_gol)} dep={celiskisiz(m.dep_gol)} />
          <Kiyas ad="xG" ev={m.xg_ev} dep={m.xg_dep} bicim={(v) => num(v, 2)}
                 not={m.xg_kaynak ? `Kaynak: ${m.xg_kaynak}` : undefined} />
          <Kiyas ad="Korner" ev={m.korner_ev} dep={m.korner_dep} />
          <Kiyas ad="Sarı kart" ev={m.sari_ev} dep={m.sari_dep} />
          <Kiyas ad="Kırmızı kart" ev={m.kirmizi_ev} dep={m.kirmizi_dep} />
          <Kiyas ad="Kart puanı"
                 ev={m.kart_puan_ev?.[0] ?? null} dep={m.kart_puan_dep?.[0] ?? null}
                 evMetin={m.kart_puan_ev ? aralikMetni(m.kart_puan_ev) : undefined}
                 depMetin={m.kart_puan_dep ? aralikMetni(m.kart_puan_dep) : undefined}
                 not={kartPuanNotu(m)} />
          {af && <AfSatirlari t={af} yari={false} />}
        </div>
      )}
      {donem === "iy" && (
        <div className="kiyas-liste">
          <Kiyas ad="Gol (ilk yarı)" ev={m.iy_ev} dep={m.iy_dep} />
          {af && <AfSatirlari t={af} yari />}
        </div>
      )}
      {donem === "2y" && (
        <div className="kiyas-liste">
          <Kiyas ad="Gol (2. yarı)" ev={y2?.ev ?? null} dep={y2?.dep ?? null}
                 not="Türetilmiş: maç sonu − ilk yarı" />
          {af && <AfSatirlari t={af} yari />}
        </div>
      )}
      {/* KAYNAK NOTU dört hâli ayırır (§9.2/§9.4 — boşluğun sebebi tek
          cümleye inmez): (a) detay yükleniyor; (b) hiç çekilmedi; (c)
          çekildi, sağlayıcıda yok; (d) sağlayıcı bu dönemi vermiyor;
          (e) veri var — çekim damgası ve faul şerhi. */}
      {donem === "mac" && af && (
        <Not>
          Şut, topla oynama, ofsayt, faul, kaleci ve pas satırları{" "}
          <strong>api-football</strong> kaynaklı (çekim {damga(d?.donem?.cekim ?? null, true)});
          gol, xG, korner ve kart geçmiş veri kaydından.
        </Not>
      )}
      {donem !== "mac" && (
        <Not>
          {af ? (
            <>
              Yarı istatistikleri <strong>api-football</strong> kaynaklı
              (çekim {damga(d?.donem?.cekim ?? null, true)}); faul sağlayıcıda
              yarı bazında yok.
            </>
          ) : !d ? (
            <>Yarı istatistikleri yükleniyor…</>
          ) : d.donem == null ? (
            <>
              Yarı istatistiği (şut, korner, kart, xG, topla oynama) henüz
              çekilmedi: günlük rutin api-football'dan en yeni maçlardan
              başlayarak çeker; sağlayıcı yarı verisini 2024 sezonundan
              itibaren tutar.
            </>
          ) : d.donem.bos ? (
            <>Sağlayıcıda (api-football) bu maç için istatistik yok; yeniden denenir.</>
          ) : (
            <>Sağlayıcı bu maç için yarı kırılımı vermiyor; maç toplamı Maç sekmesinde.</>
          )}
          {donem === "2y" && " İkinci yarı golü türetilmiştir (maç sonu − ilk yarı)."}
          {!iyVar && <> İlk yarı skoru bu maçta yok — {ikiz.tam}</>}
        </Not>
      )}
      <Not>
        {ikiz.tam}
        {/* Ad ekseninde de tek cumleye inilmez: "yeni takim" ile
            "belirsiz yazim" farkli is akislaridir (ilkinde ALIAS EKLENMEZ). */}
        {m.ikiz === "ad-cozulmedi" && m.ad_gerekce?.some(Boolean) && (
          <> Ad çözümü — ev: <em>{m.ad_gerekce[0] ?? DASH}</em>, deplasman:{" "}
            <em>{m.ad_gerekce[1] ?? DASH}</em>.{" "}
            {m.ad_gerekce.some((g) => g?.startsWith("belirsiz"))
              ? "“belirsiz” = aynı takımın farklı yazımı olabilir; teams.ALIASES’a girdi gerekir."
              : "“eşleşme yok” = takım geçmiş veride hiç yok; yeni/terfi eden takımsa alias EKLENMEZ, model birkaç maç sonra kendi verisiyle derecelendirir."}
          </>
        )}
      </Not>
      {/* Ham kimlikler GIZLENMEZ: birlestirme bir iddiadir ve denetlenebilir
          kalmali. Skor celiskisinde iki deger de yazilir, biri secilmez. */}
      <Not>
        Kayıt kimlikleri — canlı akış: {m.canli_id ?? DASH}, geçmiş veri:{" "}
        {m.arsiv_id ?? DASH}.
        {m.skor_celiskili && (
          <> <span className="uyari-metin">Skor çelişkili:</span> canlı akış{" "}
            {m.canli_skor?.join("-")}, geçmiş veri {m.arsiv_skor?.join("-")}.
            Skor geriye dönük değiştirilmez.</>
        )}
        {m.void_gerekce && <> Void gerekçesi: {m.void_gerekce}.</>}
      </Not>

      {hata && <Bant tur="hata">{hata}</Bant>}
      {!d && !hata && <Yukleniyor boy={180} />}

      {d && (
        <>
          <BolumBasligi>Model tahminleri</BolumBasligi>
          {d.tahminler.length === 0 ? (
            <BosDurum ikon="tahmin" baslik="Kayıtlı tahmin yok"
                      detay="Bu maç için tahmin üretilmemiş — canlı akışta takip edilmemiş maçlarda normaldir." />
          ) : (
            <div className="tablo-sar yogun">
              <table>
                <thead>
                  <tr>
                    <th>Market</th><th>Seçim</th>
                    <th className="sag">Olasılık</th><th>Model</th>
                  </tr>
                </thead>
                <tbody>
                  {d.tahminler.map((t, i) => (
                    <tr key={i}>
                      <td>{t.market_ad}</td>
                      <td>{t.secim_ad}</td>
                      <td className="sag mono">{pct(t.olasilik, 1)}</td>
                      <td className="mono muted">
                        {t.model}
                        {t.fallback && (
                          <Cip tur="warn" kucuk nokta={false}>
                            varsayılan güç
                          </Cip>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {d.kupon_ayaklari.length > 0 && (
            <>
              <BolumBasligi>Kupon ayakları</BolumBasligi>
              <div className="tablo-sar yogun">
                <table>
                  <thead>
                    <tr>
                      <th>Kupon</th><th>Market</th><th>Seçim</th>
                      <th className="sag">Oran</th><th>Şirket</th><th>Sonuç</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.kupon_ayaklari.map((a, i) => (
                      <tr key={i}>
                        <td className="mono">#{a.kupon_id}</td>
                        <td>{a.market_ad}</td>
                        <td>{a.secim_ad}</td>
                        <td className="sag mono odds">{odds(a.oran)}</td>
                        <td className="muted">{a.sirket}</td>
                        <td>{a.sonuc ?? <span className="muted">beklemede</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}

          {d.defter.length > 0 && (
            <>
              <BolumBasligi>Sonuç defteri</BolumBasligi>
              <div className="tablo-sar yogun">
                <table>
                  <thead>
                    <tr><th>Etiket</th><th>Kaynak</th><th>Gerekçe</th><th>Zaman</th></tr>
                  </thead>
                  <tbody>
                    {d.defter.map((r, i) => (
                      <tr key={i}>
                        <td className="mono">{r.etiket}</td>
                        <td className="muted">{r.kaynak}</td>
                        <td>{r.gerekce ?? DASH}</td>
                        <td className="mono nowrap">{damga(r.damga, true)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Not>
                Defter <strong>ne olduğunu</strong> anlatır; skor geriye
                dönük düzeltilmez.
              </Not>
            </>
          )}
        </>
      )}
    </Kart>
  );
}

/** Sofascore tarzı karşılaştırma satırı: sol ev / sağ deplasman; çubuklar
 *  ORTADAN büyür, önde olan taraf cyan (§3.2 "ana seri"), eşitlikte ikisi
 *  de gri; değer yoksa çizgi — sıfırla DOLDURULMAZ (§9.4). Çubuklar
 *  dekoratiftir (aria-hidden): sayı metin olarak zaten okunur. */
function Kiyas({ ad, ev, dep, evMetin, depMetin, bicim, not }: {
  ad: ReactNode;
  ev: number | null | undefined;
  dep: number | null | undefined;
  evMetin?: string;
  depMetin?: string;
  bicim?: (v: number) => string;
  not?: string;
}) {
  const yaz = bicim ?? ((v: number) => num(v, 0));
  if (ev == null || dep == null) {
    return (
      <div className="kiyas" title={not}>
        <div className="kiyas-ust">
          <span className="kiyas-deger mono muted">{DASH}</span>
          <span className="kiyas-ad">{ad}</span>
          <span className="kiyas-deger mono muted">{DASH}</span>
        </div>
        <div className="kiyas-barlar" aria-hidden="true">
          <span className="kiyas-bar sol" />
          <span className="kiyas-bar sag" />
        </div>
      </div>
    );
  }
  const toplam = ev + dep;
  // Pay [0, 100] aralığına kırpılır: türetilmiş 2. yarı golü bozuk arşivde
  // (İY > MS) negatif çıkabilir; sayı yine basılır, çubuk taşmaz.
  const pay = (v: number) =>
    toplam > 0 ? Math.max(0, Math.min(100, (v / toplam) * 100)) : 0;
  const one = ev > dep ? "ev" : dep > ev ? "dep" : null;
  return (
    <div className="kiyas" title={not}>
      <div className="kiyas-ust">
        <span className={"kiyas-deger mono" + (one === "ev" ? " one" : "")}>
          {evMetin ?? yaz(ev)}
        </span>
        <span className="kiyas-ad">{ad}</span>
        <span className={"kiyas-deger mono" + (one === "dep" ? " one" : "")}>
          {depMetin ?? yaz(dep)}
        </span>
      </div>
      <div className="kiyas-barlar" aria-hidden="true">
        <span className="kiyas-bar sol">
          <span className={"kiyas-dolgu" + (one === "ev" ? " one" : "")}
                style={{ width: `${pay(ev)}%` }} />
        </span>
        <span className="kiyas-bar sag">
          <span className={"kiyas-dolgu" + (one === "dep" ? " one" : "")}
                style={{ width: `${pay(dep)}%` }} />
        </span>
      </div>
    </div>
  );
}
