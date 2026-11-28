import { acikKuponMetni } from "../bilesenler/MaruziyetRozeti";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  api,
  ApiHata,
  type KuponFis,
  type KuponKaydetYaniti,
  type KuponOnerYaniti,
} from "../api";
import { DASH, damga, odds, pct, tl, yerelSaat } from "../fmt";
import Arma, { LigArma } from "../bilesenler/Arma";
import TarihFiltresi from "../bilesenler/TarihFiltresi";
import {
  Bant,
  BolumBasligi,
  BosDurum,
  Cip,
  Kart,
  Not,
  SayfaBasligi,
  Yukleniyor,
} from "../bilesenler/Ui";
import {
  aralikEtiketi, etkinAralik, gecerliMi, kesitAdres, kesitOku, ufkunKodu,
  VARSAYILAN_KOD, type Kesit,
} from "../tarih";
import { adresOku, adresYaz } from "../yonlendirme";
import { useBugunAnahtari } from "../bugun";

/** Kupon Öner — v2'nin SON sayfası (faz 2c).
 *
 * BAYATLIK KAPISI SUNUCUDA. v1'de üretim `st.session_state`'te duruyordu ve
 * imza aynı süreçte karşılaştırılıyordu; REST'te istemci bayat imza
 * gönderebilir. Bu yüzden kaydetme isteği kupon İÇERİĞİ taşımaz — yalnız
 * (üretim parametreleri + imza + seçilen indisler) — ve sunucu kuponu aynı
 * parametrelerle YENİDEN KURAR. İmza tutmazsa 409 döner.
 *
 * Yer imi anahtarı İÇERİKTEN gelir (`fis.anahtar`, UI-01): sıra numaralı
 * anahtar yeni üretimde BAŞKA kupona işaret ediyordu ve eski işaret yanlış
 * kuponu kaydettirebilirdi.
 *
 * GÖRSEL PARİTE (2026-08-12): sayfa DESIGN.md §8.4'ün beş maddelik yapısını
 * izler — başlık + uygun seçim sayısı / ayar paneli / kombine kartları /
 * tekli kartlar / §7.10 STICKY seçim çubuğu. Kupon kartı ürünün imza
 * bileşenidir (§7.8): çentikli ayraç, dashed ayak ayracı, başlıkta EV
 * rozeti, alt özette hero toplam oran. EV başlıkta bir kez vurgulanır;
 * §8.4 alt özette İKİNCİ kez vurgulanmasını yasaklıyor.
 */
export default function KuponOner(
  { ufukGun, kabukTazele }: { ufukGun?: number; kabukTazele?: () => void },
) {
  const ilk = adresOku();
  /** Sayfanın VARSAYILAN tarih penceresi = rutinin kupon ufku
   *  (coupon.MAX_HORIZON_DAYS, kabuktan gelir). Gerekçe: Türkiye'deki
   *  platformların bülten ufku ~2-3 gün, yani daha ileri tarihli bir maç
   *  bugün oynanamıyor; sayfa varsayılan olarak oynanabilir pencereyi
   *  açar, kullanıcı tek tıkla genişletebilir ("panel söyler, engellemez").
   *  Sayı BURADA SABİTLENMEZ — rutin değişirse panel sessizce yanlış
   *  pencere gösterirdi. */
  const varsayilanKod =
    (ufukGun != null ? ufkunKodu(ufukGun) : null) ?? VARSAYILAN_KOD;
  const [legs, setLegs] = useState(Number(ilk.legs) || 3);
  const [minEv, setMinEv] = useState(Number(ilk.ev) || 2);
  const [target, setTarget] = useState(Number(ilk.hedef) || 0);
  /** Seçilebilir ligler (sunucudan) ve KULLANICI seçimi.
   *
   * v2'de lig seçici HİÇ YOKTU: `ligler` sessizce tüm liglerle doluyor ve
   * öylece gönderiliyordu, yani v1'in "yalnız şu ligler" kısıtı v2'de
   * ulaşılamaz durumdaydı (ekran görüntüsüyle bildirildi).
   *
   * BOŞ = HEPSİ (Değer Analizi ile aynı sözleşme): kullanıcı son ligi de
   * kapatırsa seçim hepsine döner — üretim liste boşken sunucuda
   * `isin([])` ile HER SATIRI eler ve sayfa sebepsiz boş görünürdü. */
  const [ligSecenek, setLigSecenek] = useState<{ kod: string; ad: string }[]>([]);
  const [secLigler, setSecLigler] = useState<string[]>(
    ilk.lig ? String(ilk.lig).split(",").filter(Boolean) : [],
  );
  const tumKodlar = ligSecenek.map((l) => l.kod);
  const etkinLigler = secLigler.length ? secLigler : tumKodlar;
  /** MAÇ (kickoff) tarihi penceresi — burada bir ÜRETİM PARAMETRESİDİR:
   *  sunucu kuponu bu pencerede kurar (Değer Analizi'ndeki aynı adlı
   *  filtre yalnız görünümü daraltır). Hızlı çip tıklandığı an mutlak
   *  güne çevrilir; sunucuya göreli ifade gitmez. */
  const [kesit, setKesit] = useState<Kesit>(
    () => kesitOku(ilk, "gelecek", varsayilanKod),
  );
  /* Kabuk GEÇ gelirse (ilk çizimde ufuk bilinmiyordu) varsayılanı BİR KEZ
     düzelt: adreste tarih anahtarı yoksa ve kullanıcı henüz dokunmadıysa
     pencere rutin ufkuna çekilir. Kullanıcının seçimi EZİLMEZ — dokunulmuş
     bir kesit `dokunuldu` ile korunur. */
  const dokunuldu = useRef(false);
  useEffect(() => {
    if (dokunuldu.current || varsayilanKod === VARSAYILAN_KOD) return;
    const a = adresOku();
    if (a.sayfa !== "kupon" || a.aralik || a.bas || a.bit) return;
    setKesit((k) => (k.hazir === VARSAYILAN_KOD && !k.bas && !k.bit
      ? { hazir: varsayilanKod, bas: "", bit: "" } : k));
  }, [varsayilanKod]);
  const tarihSec = (k: Kesit) => { dokunuldu.current = true; setKesit(k); };
  const tarihGecerli = gecerliMi(kesit);
  /* `bugun` (H7): pencere satir ici hesaplansa da bilesen gun degisince
     YENIDEN CIZILMEK zorunda — yoksa gece yarisini gecen acik sekmede
     "3 gün" DUNDEN baslayan bir pencere URETIR ve bu, Deger Analizi'nin
     aksine, bir GORUNUM degil URETIM PARAMETRESIDIR. */
  const bugun = useBugunAnahtari();
  const aralik = useMemo(
    () => (tarihGecerli ? etkinAralik(kesit, "gelecek")
                        : { bas: null, bit: null }),
    [kesit.hazir, kesit.bas, kesit.bit, tarihGecerli, bugun],
  );

  const [yanit, setYanit] = useState<KuponOnerYaniti | null>(null);
  // Hata KAYNAĞINI da taşır: üretim hatası sayfanın başında "yeniden dene"
  // ile gösterilir, kaydetme hatası ise kullanıcının bastığı yerde —
  // sticky çubuğun hemen üstünde (§8.4 "kaydetme mesajı sticky bar içinde
  // gösterilebilir"). Tek bir üst banda basmak, sayfanın dibindeki
  // kullanıcıya görünmeyen bir hata bırakıyordu.
  const [hata, setHata] = useState<{
    metin: string;
    kaynak: "uret" | "kaydet" | "ligler";
  } | null>(null);
  // H8 (5. bagimsiz inceleme 2026-08-14): lig listesi cekimi SESSIZ
  // dusuyordu. `catch(() => setLigSecenek([]))` hatayi yutuyor, uretim
  // dugmesi `!ligSecenek.length` yuzunden KALICI kapali kaliyor ve
  // kullanici ne sebebi ne de cikis yolunu goruyordu — ekranda yalnizca
  // tepkisiz bir dugme kaliyordu. Sayac yeniden denemeyi tetikler.
  const [ligDeneme, setLigDeneme] = useState(0);
  const [uretiliyor, setUretiliyor] = useState(false);
  const [kaydediyor, setKaydediyor] = useState(false);
  // Sonuç HAM haliyle saklanır (önceden tek satırlık metne düzleştiriliyordu):
  // "hepsi kaydedildi" ile "biri atlandı" farklı durumlardır ve bandın rengi
  // bunu söylemeli — yeşil YALNIZ doğrulanmış başarıdır (§3.2).
  const [sonuc, setSonuc] = useState<KuponKaydetYaniti["sonuclar"] | null>(null);
  const [secili, setSecili] = useState<Set<string>>(new Set());
  // Üretim anı (§9.3 "son başarılı güncelleme zamanı görünür"). Yaş ekseni
  // ayrı bir bilgidir: veri sürümü değişmeden de kart yaşlanır (kickoff
  // yaklaşır, fiyat bayatlar) — v1 ile aynı 1 saatlik ufuk.
  const [uretimAn, setUretimAn] = useState<string | null>(null);
  const [simdi, setSimdi] = useState(() => Date.now());

  useEffect(() => {
    let iptal = false;
    api
      .ligler()
      .then((d) => {
        if (iptal) return;
        // İzleme ligleri (bahis akışına kapalı) üretime giremez: seçiciden
        // düşer, Değer Analizi'nde görünmeye devam eder (2026-09-05).
        setLigSecenek(d.filter((l) => !l.izleme));
        setHata((h) => (h && h.kaynak === "ligler" ? null : h));
      })
      .catch((e: unknown) => {
        if (iptal) return;
        setLigSecenek([]);
        setHata({
          metin: hataMetni(e, "Lig listesi alınamadı — üretim yapılamaz."),
          kaynak: "ligler",
        });
      });
    return () => {
      iptal = true;
    };
  }, [ligDeneme]);

  // Yaş bandı zamanla belirir; React kendiliğinden yeniden çizmez. Sayaç
  // YALNIZ üretim varken döner ve dakikada bir tetikler — bayatlık uyarısı
  // kullanıcı sayfaya dokunmasa da görünsün diye.
  useEffect(() => {
    if (!uretimAn) return;
    const t = setInterval(() => setSimdi(Date.now()), 60_000);
    return () => clearInterval(t);
  }, [uretimAn]);

  useEffect(() => {
    if (adresOku().sayfa !== "kupon") return;
    adresYaz({
      sayfa: "kupon",
      legs: legs === 3 ? null : String(legs),
      ev: minEv === 2 ? null : String(minEv),
      hedef: target === 0 ? null : String(target),
      lig: secLigler.length ? secLigler.join(",") : null,
      ...kesitAdres(kesit, varsayilanKod),
    });
  }, [legs, minEv, target, secLigler, kesit.hazir, kesit.bas, kesit.bit,
      varsayilanKod]);

  /* GERİ/İLERİ TUŞU: adres yazılıyordu ama HİÇ OKUNMUYORDU — geri tuşu
     adresi değiştirip arayüzü olduğu yerde bırakıyordu (tarayıcıda
     ölçüldü: adres `lig=I1,SP1`, ekranda 1 lig seçili). App.tsx yalnız
     SAYFA slug'ını dinler; sayfaya özgü durumu her sayfa kendi
     senkronlar (Değer Analizi'nde var, buraya hiç konmamış).

     Ayrı "türev" bayrağına gerek YOK: popstate'ten sonra durum adresle
     zaten aynı olduğu için yazma efekti `adresYaz`ın "aynı adres →
     erken çık" dalına düşer ve tarihçeye kayıt bırakmaz. */
  useEffect(() => {
    const dinle = () => {
      const a = adresOku();
      if (a.sayfa !== "kupon") return;
      setLegs(Number(a.legs) || 3);
      setMinEv(Number(a.ev) || 2);
      setTarget(Number(a.hedef) || 0);
      setSecLigler(a.lig ? String(a.lig).split(",").filter(Boolean) : []);
      setKesit(kesitOku(a, "gelecek", varsayilanKod));
    };
    window.addEventListener("popstate", dinle);
    return () => window.removeEventListener("popstate", dinle);
    // `varsayilanKod` BAĞIMLILIKTA: dinleyici boş listeyle kurulsaydı
    // kabuktan ÖNCEKİ değeri ("tumu") kapatır ve geri tuşu adreste tarih
    // anahtarı olmayan bir kayda dönünce yanlış varsayılana düşerdi.
  }, [varsayilanKod]);

  // mesajiKoru: kaydetmeden SONRA tazeleme yapiliyorsa sonuc listesi
  // SILINMEMELI. Tarayicida olculdu — kaydetme 200 donuyor, kupon
  // maruziyet korumasiyla atlaniyor ve kullanici HICBIR SEY gormuyordu
  // cunku uret() mesaji hemen temizliyordu.
  const uret = (mesajiKoru = false) => {
    setUretiliyor(true);
    setHata(null);
    if (!mesajiKoru) setSonuc(null);
    // Yeni üretimde eski işaretler DÜŞER: anahtar içerikten üretilse de
    // birikmiş seçim yeni listeye taşınmamalı (v1 ile aynı davranış).
    setSecili(new Set());
    api
      .kuponOner(etkinLigler, legs, minEv / 100, target, aralik.bas, aralik.bit)
      .then((y) => {
        setYanit(y);
        setUretimAn(new Date().toISOString());
        setSimdi(Date.now());
      })
      .catch((e: unknown) =>
        setHata({
          metin: hataMetni(e, "Öneriler alınamadı — sunucuya ulaşılamadı."),
          kaynak: "uret",
        }),
      )
      .finally(() => setUretiliyor(false));
  };

  const kaydet = (hepsi: boolean) => {
    if (!yanit) return;
    const kIdx = yanit.kombineler
      .map((k, i) => (hepsi || secili.has(k.anahtar) ? i + 1 : 0))
      .filter(Boolean);
    const tIdx = yanit.tekliler
      .map((t, i) => (hepsi || secili.has(t.anahtar) ? i + 1 : 0))
      .filter(Boolean);
    if (!kIdx.length && !tIdx.length) return;
    setKaydediyor(true);
    setHata(null);
    setSonuc(null);
    api
      .kuponKaydet({
        // TAMAMI ÜRETİM PARAMETRELERİNDEN. `min_ev` ve `target` bir dönem
        // ekrandaki state'ten gidiyordu ve bu gerçek bir hataydı: sunucu
        // kuponu gönderilen parametrelerle YENİDEN kurar, yani kullanıcı
        // üretimden sonra asgari EV'yi değiştirip kaydete basarsa liste
        // başka bir liste olur ve indis 1 BAŞKA kuponu işaret ederdi.
        // İmza kapısı bunu yakalamaz — o yalnız oran veri sürümüdür.
        // (null teorik: sunucu bu alanları daima sayı döndürür.)
        ligler: yanit.parametre.ligler,
        legs: yanit.parametre.legs,
        min_ev: yanit.parametre.min_ev ?? minEv / 100,
        target: yanit.parametre.target ?? target,
        bas: yanit.parametre.bas,
        bit: yanit.parametre.bit,
        imza: yanit.imza,
        kombine_indisleri: kIdx,
        tekli_indisleri: tIdx,
      })
      .then((y) => {
        setSonuc(y.sonuclar);
        setSecili(new Set());
        // defter değişti: kart listesi ve maruziyet tazelenmeli — ama
        // sonuç mesajı KALMALI (yoksa kullanıcı ne olduğunu göremez)
        uret(true);
        // M6: kenar çubuğunun "Açık kupon" sayacı da bu kayıtla değişti.
        kabukTazele?.();
      })
      .catch((e: unknown) =>
        setHata({
          metin: hataMetni(e, "Kupon kaydedilemedi — sunucuya ulaşılamadı."),
          kaynak: "kaydet",
        }),
      )
      .finally(() => setKaydediyor(false));
  };

  const secTekil = (anahtar: string) =>
    setSecili((s) => {
      const y = new Set(s);
      if (y.has(anahtar)) y.delete(anahtar);
      else y.add(anahtar);
      return y;
    });

  const nSecili = secili.size;
  const nKart = (yanit?.kombineler.length ?? 0) + (yanit?.tekliler.length ?? 0);
  // §9.3: kartlar üretim anının fotoğrafıdır. Ayar değiştiyse ekrandaki
  // kartlar ARTIK O AYARLARI göstermiyor; yaş eşiği ise fiyatın kendi
  // bayatlığıdır. İkisi de yalnız SÖYLER — kaydetmeyi sunucunun imza
  // kapısı (409) durdurur, düğme kapatılmaz.
  const p = yanit?.parametre;
  const ayarDegisti =
    !!p &&
    (p.legs !== legs ||
      Math.abs((p.min_ev ?? 0) - minEv / 100) > 1e-9 ||
      Math.abs((p.target ?? 0) - target) > 1e-9 ||
      // TARİH ekseni de bir üretim parametresidir: pencere değişince
      // ekrandaki kartlar artık o pencereyi göstermiyor.
      (p.bas ?? null) !== aralik.bas ||
      (p.bit ?? null) !== aralik.bit ||
      // LİG ekseni de bir ayardır: kullanıcı ligi kısınca ekrandaki
      // kartlar artık o seçimi göstermiyor. Sıra önemsiz, küme karşılaştır.
      [...etkinLigler].sort().join(",") !==
        [...(p.ligler ?? [])].sort().join(","));
  const yaslandi =
    !!uretimAn && (simdi - Date.parse(uretimAn)) / 1000 > 3600;

  return (
    <>
      {/* §6: başlık SOLDA, durum çipi SAĞ ÜSTTE. Yeşil çip YALNIZ gerçekten
          uygun seçim varken; üretimden önce nötr. Sayı ÜRETİMDEN gelir —
          v1 başlıktan önce ayrı bir tarama koşturuyordu, o yol v2'ye
          TAŞINMADI (fazladan API isteği olurdu). */}
      <SayfaBasligi
        baslik="Kupon Önerileri"
        alt={
          <>
            Pozitif beklenen değerli seçimlerden kontrollü kuponlar oluştur.
            Kaydetme <strong>bu sayfada</strong>; kupon yalnız kabul
            kapılarından geçen seçimlerden kurulur.
          </>
        }
        sag={
          yanit ? (
            <Cip tur={yanit.uygun_secim ? "ok" : "muted"}>
              {yanit.uygun_secim
                ? `${yanit.uygun_secim} uygun seçim`
                : "uygun seçim yok"}
            </Cip>
          ) : (
            <Cip tur="muted">öneri üretilmedi</Cip>
          )
        }
      />

      {/* §9.5: teknik ayrıntı arayüzde gösterilmez, yeniden dene aksiyonu
          sunulur. ApiHata.detay SUNUCUNUN kullanıcıya dönük mesajıdır
          (kapı gerekçesi, 409 bayatlık) — o aynen gösterilir. */}
      {hata?.kaynak === "uret" && (
        <Bant tur="hata">
          {hata.metin}{" "}
          <button
            type="button"
            className="btn btn-ikincil"
            style={{ marginLeft: 8 }}
            disabled={uretiliyor}
            onClick={() => uret()}
          >
            Yeniden dene
          </button>
        </Bant>
      )}
      {/* H8: üretim düğmesinin KAPALI olmasının sebebi ve çıkış yolu.
          Bu bant olmadan kullanıcı tepkisiz bir düğmeye bakıyordu. */}
      {hata?.kaynak === "ligler" && (
        <Bant tur="hata">
          {hata.metin} Lig listesi gelmeden üretim yapılamaz: sunucu
          seçimleri <b>lig kümesine göre</b> süzer ve boş küme her satırı
          eler.{" "}
          <button
            type="button"
            className="btn btn-ikincil"
            style={{ marginLeft: 8 }}
            onClick={() => setLigDeneme((n) => n + 1)}
          >
            Yeniden dene
          </button>
        </Bant>
      )}

      <Kart
        baslik="Ayarlar"
        sag={
          yanit &&
          uretimAn && (
            <Cip tur="muted" nokta={false} kucuk>
              üretim {yerelSaat(uretimAn)} · havuz {yanit.havuz}
              {/* Kartların hangi pencerede üretildiği künyede durmalı:
                  ayar sonradan değişirse "güncel değil" bandı da bu
                  ekseni karşılaştırıyor. */}
              {pencereEtiketi(yanit) && ` · ${pencereEtiketi(yanit)}`}
            </Cip>
          )
        }
      >
        {/* LİG SEÇİCİ — §7.4 filtre çipi (Değer Analizi ile AYNI bileşen ve
            AYNI "boş = hepsi" sözleşmesi; iki sayfa aynı işi farklı
            kontrolle yaptırmamalı). v1 bunu çoklu seçim kutusuyla
            gösteriyor; v2'nin çip dili aynı işi yapar ve dokunmatikte
            daha iyi (panel telefondan okunuyor). */}
        {ligSecenek.length > 0 && (
          <div className="filtre-alan genis">
            <label className="etiket" id="kupon-lig-etiket">Ligler</label>
            <div className="lig-secici" role="group"
                 aria-labelledby="kupon-lig-etiket">
              {ligSecenek.map((l) => {
                const acik = !secLigler.length || secLigler.includes(l.kod);
                return (
                  <button
                    key={l.kod}
                    type="button"
                    className={"cip" + (acik ? " secili" : "")}
                    aria-pressed={acik}
                    onClick={() => {
                      const s = new Set(
                        secLigler.length ? secLigler : tumKodlar,
                      );
                      if (s.has(l.kod)) s.delete(l.kod);
                      else s.add(l.kod);
                      // Hepsi seçiliyse BOŞ tutulur: "hepsi" durumu tek
                      // bir gösterimle anlatılsın (adres de kısa kalır).
                      setSecLigler(
                        s.size === tumKodlar.length || s.size === 0
                          ? []
                          : [...s],
                      );
                    }}
                  >
                    {l.ad}
                  </button>
                );
              })}
            </div>
          </div>
        )}
        {/* MAÇ TARİHİ PENCERESİ — üretimi gerçekten kısıtlar (sunucu
            kuponu bu pencerede kurar). Lig seçicisiyle aynı satır dilinde
            durur; kaydetme de üretimde kullanılan pencereyi geri gönderir. */}
        <div className="filtre-alan genis" style={{ marginTop: 10 }}>
          <TarihFiltresi
            kesit={kesit}
            setKesit={tarihSec}
            yon="gelecek"
            etiket="Maç tarihi"
            ad="kupon-tarih"
            aralik={aralik}
          />
        </div>
        <div className="form-satir">
          <label className="alan">
            Kombine maç sayısı
            <input
              type="number"
              min={2}
              max={5}
              value={legs}
              onChange={(e) => setLegs(Number(e.target.value))}
            />
          </label>
          <label className="alan">
            Asgari seçim EV (%)
            <input
              type="number"
              min={0}
              max={10}
              step={0.5}
              value={minEv}
              onChange={(e) => setMinEv(Number(e.target.value))}
            />
          </label>
          <label className="alan">
            Asgari toplam oran (0 = yok)
            <input
              type="number"
              min={0}
              step={0.5}
              value={target}
              onChange={(e) => setTarget(Number(e.target.value))}
            />
          </label>
          <button
            type="button"
            className="btn btn-birincil"
            /* Lig listesi YÜKLENMEDEN üretim yapılamaz: sunucu
               `league.isin(ligler)` uyguluyor, yani boş liste HER SATIRI
               eler ve kullanıcı sebepsiz "aday yok" görürdü.
               TERS tarih aralığında da üretilmez: filtre uygulanmadığı
               için kullanıcı pencere sandığı şey OLMADAN kupon üretirdi —
               Değer Analizi'nde liste bilgi, burası akıştır. */
            disabled={uretiliyor || !ligSecenek.length || !tarihGecerli}
            onClick={() => uret()}
          >
            {uretiliyor ? "Üretiliyor…" : "Kuponları Oluştur"}
          </button>
        </div>
        {/* §9.4 dürüstlük: dar bir varsayılanın SEBEBİ yazılmazsa
            kullanıcı listeyi "bozuk" sanır. Sayı sabitlenmez, sunucudan
            gelen rutin ufkudur. */}
        {varsayilanKod !== VARSAYILAN_KOD && (
          <Not>
            Varsayılan pencere <b>{ufukGun} gün</b>: sabah rutini de yalnız bu
            aralıktaki maçlardan kupon açıyor, çünkü Türkiye’deki bahis
            platformları daha ileri tarihli maçların oranlarını çoğunlukla
            henüz açmıyor. Aralığı genişletebilirsin — bu bir kabul kapısı
            değil, <b>oynanabilirlik</b> penceresidir.
          </Not>
        )}
        {yanit && (
          <Not>
            Havuz {yanit.havuz} seçim · maç başına tek seçim alınır; başlıktaki
            “uygun seçim” sayısı bundan büyük olabilir (aynı maçta iki seçim
            varsa). Kartlar üretim anının fiyat ve olasılıklarını gösterir;
            kaydetme anında sunucu kuponu <strong>yeniden kurar</strong> ve
            oran verisi değiştiyse kaydetmez.
          </Not>
        )}
      </Kart>

      {/* §9.3: bayat veri turuncu bantla belirtilir ve GÖSTERİLEN VERİ
          KAYBOLMAZ — kartlar bağlamıyla durur. */}
      {yanit && (ayarDegisti || yaslandi) && (
        <Bant tur="uyari">
          <b>Bu öneriler güncel değil:</b>{" "}
          {ayarDegisti
            ? "ayarlar üretimden sonra değişti"
            : "üretimin üzerinden 1 saatten fazla geçti"}
          . Kartlar {uretimAn ? yerelSaat(uretimAn) : DASH} anının fiyat ve
          olasılıklarını gösterir; kaydetmeden önce{" "}
          <b>Kuponları Oluştur</b>’a yeniden basın — oran verisi değiştiyse
          sunucu kaydı zaten reddeder.
        </Bant>
      )}

      {/* §9.1: iskelet NİHAİ BİLEŞENİN boyutunu korur — ilk üretimde ekran
          tamamen boşalıyordu ve düzen sonradan zıplıyordu. */}
      {uretiliyor && !yanit && (
        <div className="fis-izgara">
          <Yukleniyor boy={236} />
          <Yukleniyor boy={236} />
          <Yukleniyor boy={236} />
        </div>
      )}

      {!yanit && !uretiliyor && (
        <BosDurum
          ikon="kupon"
          baslik="Henüz kupon önerisi üretilmedi"
          detay="Ayarları seçip “Kuponları Oluştur” düğmesine basın. Öneriler yalnızca kabul kapılarından geçen seçimlerden kurulur."
        />
      )}

      {yanit && nKart === 0 && (
        // Tek bir boş durum: hem havuzu hem kombinenin NEDEN kurulamadığını
        // söyler (§9.2 "neden boş olduğu açıklanır").
        <BosDurum
          ikon="kupon"
          baslik="Kupon adayı yok"
          detay={
            <>
              Kabul kapılarından geçen seçim havuzu {yanit.havuz}.{" "}
              {kombineNeden(yanit)}{" "}
              {pencereEtiketi(yanit) && (
                <>
                  Üretim <b>{pencereEtiketi(yanit)}</b> penceresiyle koştu —
                  aralığı genişletmek havuzu büyütebilir.{" "}
                </>
              )}
              Asgari EV’yi düşürmek ya da asgari toplam oranı kaldırmak
              denenebilir — oranlar bayatsa bu ikisi de sonucu değiştirmez.
            </>
          }
        />
      )}

      {yanit && nKart > 0 && (
        <>
          <BolumBasligi
            not={
              yanit.kombineler.length
                ? `${yanit.havuz} adaylık havuzdan EV'ce en iyi ${yanit.kombineler.length} kupon`
                : undefined
            }
          >
            Kombine kuponlar
          </BolumBasligi>
          {yanit.kombineler.length ? (
            <div className="fis-izgara">
              {yanit.kombineler.map((k, i) => (
                <Fis
                  key={k.anahtar}
                  k={k}
                  baslik={`KOMBİNE #${i + 1} · ${k.ayaklar.length} MAÇ`}
                  secili={secili.has(k.anahtar)}
                  sec={() => secTekil(k.anahtar)}
                />
              ))}
            </div>
          ) : (
            // Kombine yok ama tekli varken sayfa SESSİZ kalıyordu: nedeni
            // taşıyan `erisim` verisi yanıtta duruyor ama okunmuyordu.
            // BAĞLAM bildirimi UYARI değildir (§3.2) — cyan bant.
            <Bant tur="bilgi">{kombineNeden(yanit)}</Bant>
          )}

          {yanit.tekliler.length > 0 && (
            <>
              <BolumBasligi
                not={
                  yanit.platform.min != null
                    ? `${yanit.havuz} adaylık havuzdan EV'ce en iyi ${yanit.tekliler.length} aday · platform minimumu ${tl(yanit.platform.min)}`
                    : `${yanit.havuz} adaylık havuzdan EV'ce en iyi ${yanit.tekliler.length} aday`
                }
              >
                Tekli adaylar
              </BolumBasligi>
              <div className="fis-izgara">
                {yanit.tekliler.map((t, i) => (
                  <Fis
                    key={t.anahtar}
                    k={t}
                    baslik={`TEKLİ ADAY #${i + 1}`}
                    secili={secili.has(t.anahtar)}
                    sec={() => secTekil(t.anahtar)}
                  />
                ))}
              </div>
            </>
          )}

          {/* Kaydetme geri bildirimi kullanıcının BASTIĞI yerde: sticky
              çubuğun hemen üstünde (§8.4). Yeşil YALNIZ hepsi kaydedildiyse;
              bir tanesi bile atlandıysa bant turuncudur. */}
          {sonuc && (
            <Bant
              tur={sonuc.every((s) => s.durum === "kaydedildi") ? "ok" : "uyari"}
            >
              {sonuc.map((s, i) => (
                <div key={`${s.etiket}:${i}`}>
                  {s.etiket}:{" "}
                  {s.durum === "kaydedildi"
                    ? `kaydedildi${s.kupon_id ? ` (#${s.kupon_id})` : ""}`
                    : `atlandı — ${s.mesaj ?? ""}`}
                </div>
              ))}
            </Bant>
          )}
          {hata?.kaynak === "kaydet" && <Bant tur="hata">{hata.metin}</Bant>}

          {/* §7.10 sticky seçim çubuğu — maddenin tamamı bu sayfa için
              yazılmış. Sol: seçilen adet (TOPLAM EV frontend'de HESAPLANMAZ,
              §16). Sağ: temizle, seçilenleri kaydet, tümünü kaydet. */}
          <div className="secim-cubugu">
            <div className="sol">
              <span>
                <b className="mono">{nSecili}</b> / {nKart} kupon seçildi
              </span>
              <span className="muted">
                Aynı maça ikinci açık kupon açılmaz; zaten kayıtlı kupon
                atlanır.
              </span>
            </div>
            <div className="sag">
              <button
                type="button"
                className="btn"
                disabled={nSecili === 0}
                onClick={() => setSecili(new Set())}
              >
                Seçimi Temizle
              </button>
              <button
                type="button"
                className="btn btn-birincil"
                disabled={kaydediyor || nSecili === 0}
                onClick={() => kaydet(false)}
              >
                {kaydediyor ? "Kaydediliyor…" : `Seçilenleri Kaydet (${nSecili})`}
              </button>
              <button
                type="button"
                className="btn"
                disabled={kaydediyor}
                onClick={() => kaydet(true)}
              >
                Tümünü Kaydet
              </button>
            </div>
          </div>
        </>
      )}
    </>
  );
}

/** Üretimin koştuğu tarih penceresinin okunur özeti; pencere yoksa null.
 *
 * Kaynak SUNUCUNUN döndürdüğü `parametre`dir, ekrandaki kesit DEĞİL:
 * kartlar üretim anının fotoğrafıdır ve o an hangi pencere kullanıldıysa
 * onu söylemeli. */
function pencereEtiketi(y: KuponOnerYaniti): string | null {
  return aralikEtiketi({ bas: y.parametre.bas, bit: y.parametre.bit });
}

/** ApiHata.detay SUNUCUNUN kullanıcıya dönük mesajıdır (kapı gerekçesi,
 *  409 bayatlık…) ve aynen gösterilir. Diğerleri ham JS metnidir
 *  (ağ kesintisinde "TypeError: Failed to fetch") — §9.5 teknik ayrıntıyı
 *  arayüzde göstermeyi yasaklıyor, sabit Türkçe cümleye çevrilir. */
function hataMetni(e: unknown, yedek: string): string {
  return e instanceof ApiHata ? e.detay : yedek;
}

/** `erisim` (coupon.combo_reach çıktısı) alanlarını tip güvenli okur. */
function sayi(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** Kombine kurulamadıysa NEDENİNİ söyler (v1 app.py ile aynı üç dal).
 *
 * Veri zaten yanıtta: `erisim` = coupon.combo_reach. YENİ SAYI ÜRETİLMEZ —
 * yalnız gelen alanlar cümleye dizilir. Kapı eşikleri (bacak başına oran
 * tavanı) sayıyla YAZILMAZ: o sabitler payload'da yok, uydurulamaz (§16).
 */
function kombineNeden(y: KuponOnerYaniti): ReactNode {
  const e = y.erisim ?? {};
  const havuz = sayi(e.havuz) ?? 0;
  const maks = sayi(e.maks);
  const gerekenAyak = sayi(e.gereken_ayak);
  const gerekenMaks = sayi(e.gereken_maks);
  const gerekenProb = sayi(e.gereken_prob);
  const legs = y.parametre.legs;
  const hedef = y.parametre.target;

  if (havuz < legs) {
    return (
      <>
        Havuzda <b>{havuz}</b> aday var, {legs} maçlık kombine için yetmiyor.
        Maç sayısını düşürün veya lig seçimini genişletin.
      </>
    );
  }
  if (hedef && maks != null) {
    return (
      <>
        Hedef <b>{odds(hedef)}</b>’a ulaşan {legs} maçlık kombinasyon yok —
        havuzdaki en yüksek {legs} maçlık toplam <b>{odds(maks)}</b>.{" "}
        {gerekenAyak ? (
          <>
            {odds(hedef)} için en az <b>{gerekenAyak} maç</b> gerekir (
            {odds(gerekenMaks)}, tutma olasılığı {pct(gerekenProb, 1)}).
          </>
        ) : (
          <>
            Bu hedefe 5 maçla da ulaşılmıyor: kabul kapıları bacak başına oran
            tavanı uyguluyor.
          </>
        )}
      </>
    );
  }
  return <>Kabul kapılarından geçen seçimlerle kombine kurulamadı.</>;
}

/** Kupon adayı fişi — DESIGN.md §7.8 imza bileşeni.
 *
 * Kuponlarım'ın kayıtlı kupon fişiyle AYNI sınıf dilini kullanır (§2 ilke 5:
 * aynı bileşen iki sayfada farklı çizilmez): `.fis-perf` çentikli ayraç,
 * `.fis-ayak + .fis-ayak` dashed ayraç, `.fis-ozet` kartın tabanına yapışır.
 *
 * EV BAŞLIKTA, alt özette TEKRAR EDİLMEZ (§8.4). Toplam oran hero'dur
 * (§3.3 "büyük para/oran mono, 700"); v1'in üçüncü hücresi olan "Taban Oran"
 * ALINMADI — o 1/olasılık'tır, yani frontend hesabı olurdu (§16).
 */
function Fis({
  k,
  baslik,
  secili,
  sec,
}: {
  k: KuponFis;
  baslik: string;
  secili: boolean;
  sec: () => void;
}) {
  // KENARLIK: sıra değil ÖZGÜLLÜK belirler — `.fis-secili:not(.fis-maruz)`
  // (styles.css). Sınıf attribute'unun sırası CSS'te hiçbir şey ifade
  // etmez; eski yorum yanlış bir güvence veriyordu.
  const sinif =
    "fis" + (secili ? " fis-secili" : "") + (k.maruziyet ? " fis-maruz" : "");
  const evPozitif = k.ev != null && k.ev > 0;
  return (
    <article className={sinif}>
      <div className="fis-bas">
        <label className="fis-sec">
          <input type="checkbox" checked={secili} onChange={sec} />
          <span className="fis-id">{baslik}</span>
        </label>
        {/* §7.8 üst bölüm: tür/no + durum-EV rozeti + bookmark. Rozet
            YEŞİL yalnız pozitif EV'de — renk semantik görevinin dışında
            kullanılmaz (§3.2). */}
        {evPozitif ? (
          <span className="ev-rozet">EV {pct(k.ev, 1, true)}</span>
        ) : (
          <span className="mono muted">EV {pct(k.ev, 1, true)}</span>
        )}
      </div>

      {/* Maruziyet GÖRÜNÜR ŞERİT olarak (ekran okuyucu da görmeli), başlık
          rozeti olarak DEĞİL: başlıkta EV rozeti duruyor ve 375px'te ikisi
          birbirini taşırıyordu. Kenarlık zaten turuncu (§8.4). */}
      {k.maruziyet && (
        <div className="fis-uyari">
          AÇIK MARUZİYET
          {acikKuponMetni(k.acik_kuponlar) ? ` · ${acikKuponMetni(k.acik_kuponlar)}` : ""}
        </div>
      )}

      <div className="fis-ayaklar">
        {k.ayaklar.map((a) => (
          <div key={`${a.match_id}:${a.market}`} className="fis-ayak">
            <div className="ayak-takim">
              <Arma
                takim={a.mac?.split(" - ")[0] ?? null}
                lig={a.lig}
                boyut={16}
              />
              {a.mac ?? DASH}
            </div>
            <div className="ayak-alt">
              <span className="a-secim">
                {a.secim_ad} · {a.market_ad}
              </span>
              <span className="a-tarih">{damga(a.tarih)}</span>
              {/* §7.6/§3.2: oran cyan mono — kartın fiyat alanı */}
              <span className="a-oran odds">{odds(a.oran)}</span>
            </div>
            <div className="ayak-alt">
              <span className="a-secim">
                <LigArma lig={a.lig} boyut={14} />
                {a.lig ?? DASH} · {a.sirket}
              </span>
            </div>
          </div>
        ))}
      </div>

      <div className="fis-ozet">
        {/* Bilet çentiği + dashed ayraç (§7.8 "sağ ve solda bilet çentiği") */}
        <div className="fis-perf" />
        <div className="fis-anahtar">
          <span className="k-etiket">toplam oran</span>
          <span className="fis-toplam fis-hero mono">{odds(k.toplam_oran)}</span>
        </div>
        <div className="fis-alt">
          <span>
            Tutma olasılığı <b className="mono">{pct(k.olasilik, 1)}</b>
          </span>
          <span>
            Kelly/8 <b className="mono">{pct(k.kelly8, 2)}</b>
          </span>
          {/* §9.4: eksik değer SIFIRLA DOLDURULMAZ. Üç ayrı durum var ve
              üçü farklı şey söyler: null = kasa katmanı kapalı (satır hiç
              çizilmez), > 0 = önerilen tutar, 0 = pay platform minimumunun
              ALTINDA kalıyor, canlıda oynanmaz. Eskiden üçüncüsü "0 ₺"
              olarak basılıyordu. */}
          {k.pay_tl != null &&
            (k.pay_tl > 0 ? (
              <span>
                Önerilen bahis <b className="mono">{tl(k.pay_tl)}</b>
              </span>
            ) : (
              <span className="muted">
                Önerilen bahis <b className="mono">min altı — oynanmaz</b>
              </span>
            ))}
        </div>
      </div>

      {k.pencere_kod && (
        <div className="fis-not">
          Rutin bu seçimi almazdı: <span className="mono">{k.pencere_kod}</span>{" "}
          — pencere bütçesi. Etiket <b>engellemez</b>, söyler.
        </div>
      )}
    </article>
  );
}
