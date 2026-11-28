import { useEffect, useRef, useState, type CSSProperties } from "react";
import {
  ApiHata,
  api,
  type Lig,
  type MacDetay,
  type TahminlerYaniti,
} from "../api";
import Arma, { LigArma } from "../bilesenler/Arma";
import BenzerOzet from "../bilesenler/BenzerOzet";
import Ikon from "../bilesenler/Ikon";
import IymsRadar from "./IymsRadar";
import OranArama from "./OranArama";
import {
  Bant, BosDurum, Cip, cipTuru, Kart, Not, Pbar, SayfaBasligi,
} from "../bilesenler/Ui";
import { DASH, matrisEtiket, num, odds, pct, yerelSaat } from "../fmt";
import { adresOku as adresOkuGenel, adresYaz as adresYazGenel } from "../yonlendirme";

/** Tahminler sayfasi (DESIGN.md §8.2).
 *
 * Yapi §8.2'yi izler: baslik + durum cipi -> lig secici -> tahmin tablosu ->
 * skor matrisi paneli -> alt sira (IY/MS · Form · Oran hareketi).
 *
 * ALT SIRA 2026-08-12'ye kadar v2'de HIC YOKTU: sayfa detay kartindan sonra
 * bos bitiyordu. Ucunun de sorgusu panel.py'de hazirdi, API yalniz
 * serilestiriyor — burada da YALNIZ sunum var, hesap YOK (§16).
 */

// Sayfaya OZGU adres anahtarlari: ?sayfa=tahminler&lig=<kod>&mac=<id>,
// radar gorunumunde ?sayfa=tahminler&gorunum=radar&sinif=<kod>.
// Sayfa ekseni kabuga ait; burasi yalniz kendi anahtarlarini yazar —
// 'sayfa' her yazimda korunur, yoksa lig secmek kullaniciyi Tahminler'den
// dusururdu.
function adresOku(): {
  lig: string | null;
  mac: number | null;
  radar: boolean;
  arama: boolean;
} {
  const a = adresOkuGenel();
  const mac = Number(a.mac);
  const radar = a.gorunum === "radar";
  const arama = a.gorunum === "arama";
  return {
    // radar modunda `lig` COKLU listedir (radar'in kendi anahtari) —
    // tablo state'ine tekil deger olarak SIZMAMALI (ilk yuklemede
    // "E0,T1" lig sanilip duzeltme efektini bosa kosturuyordu);
    // arama modunda lig anahtari hic yazilmaz, ayni sebeple null.
    lig: radar || arama ? null : ((a.lig as string | null) ?? null),
    mac: Number.isInteger(mac) && mac > 0 ? mac : null,
    radar,
    arama,
  };
}

// `degistir` (replaceState) TUREV duzeltmeler icindir: lig degisince ilk maca
// dusmek kullanicinin YAPTIGI bir gezinme degildir. Olculdu (2026-08-10):
// hepsini pushState yapinca lig secimi IKI kayit birakiyordu ve geri tusu
// mac'siz ara duruma donuyordu (tablo duruyor, detay karti kayboluyor).
function adresYaz(lig: string | null, mac: number | null, degistir = false) {
  // KORUMA: sayfa degistiginde bu sayfanin adres-yazma efekti bir kez daha
  // kosabiliyor ve GERI TUSUNUN geri getirdigi adresin uzerine kendi slug'ini
  // damgaliyordu — kullanici geri bastiginda ayni sayfada kaliyordu
  // (2026-08-11'de tarayicida olculdu). Bir sayfa, aktif sayfa KENDISI
  // degilse adrese hic dokunmaz.
  if (adresOkuGenel().sayfa !== "tahminler") return;
  adresYazGenel(
    { sayfa: "tahminler", lig, mac: mac == null ? null : String(mac) },
    degistir,
  );
}

// Radar gorunumune GIRIS adresi: yalniz gorunum ekseni yazilir; sinif/
// lig/tarih anahtarlarini IymsRadar kendisi yonetir (okur, yazar,
// popstate'te senkronlar). Tablo gorunumune donuste adresYaz o
// anahtarlari YAZMAZ — iki gorunumun anahtarlari ayni adreste birikmez.
// Ayni sayfa-korumasi burada da gecerli (2026-08-11 dersi).
function adresYazRadar(degistir = false) {
  if (adresOkuGenel().sayfa !== "tahminler") return;
  adresYazGenel({ sayfa: "tahminler", gorunum: "radar" }, degistir);
}

// Oran Arama gorunumune GIRIS adresi — radar kalibinin aynisi: yalniz
// gorunum ekseni yazilir; h/x/a anahtarlarini OranArama kendisi yonetir.
function adresYazArama(degistir = false) {
  if (adresOkuGenel().sayfa !== "tahminler") return;
  adresYazGenel({ sayfa: "tahminler", gorunum: "arama" }, degistir);
}

/** Tablo satirinin PAYLASILABILIR adresi (v1 paritesi).
 *
 * Satir bir GERCEK baglanti tasir: orta tik / yeni sekme / baglanti kopyalama
 * calisir ve klavye kullanicisi satiri sekme ile secebilir — `<tr onClick>`
 * tek basina klavyeye KAPALIYDI (§10 "tum etkilesimler klavyeyle erisilebilir").
 */
function macAdresi(lig: string | null, mac: number): string {
  const p = new URLSearchParams();
  p.set("sayfa", "tahminler");
  if (lig) p.set("lig", lig);
  p.set("mac", String(mac));
  return "?" + p.toString();
}

/** §9.5: "Kullanici dostu hata mesaji" — teknik ayrinti arayuzde GOSTERILMEZ.
 *
 * Eskiden `String(e)` basiliyordu ve ekranda sunucunun ic kodu goruniyordu
 * ("Error: mac-bulunamadi"). Ham istisna konsola gider, kullanici ne
 * yapacagini soyleyen bir cumle gorur.
 */
function hataMetni(e: unknown): string {
  if (e instanceof ApiHata) {
    if (e.status === 404)
      return "Bu maçın detayı artık yok — kickoff geçmiş olabilir; listeden başka bir maç seçin.";
    if (e.status === 401 || e.status === 403)
      return "Oturum düştü — sayfayı yenileyin.";
  }
  return "Veri alınamadı. Bağlantı ya da sunucu geçici olarak yanıt vermiyor.";
}

// Hata KAYNAGIYLA saklanir: uc ayri istek var ve biri basarili donunce
// otekinin hatasini SILMEK yanlis olurdu (tablo geldi diye "maç detayı
// alınamadı" bandi kalkmamali).
type Kaynak = "ligler" | "tablo" | "mac";
type Hata = { kaynak: Kaynak; metin: string };

// tbody icindeki satir basligi: `thead th` kurali yalniz thead'i hedefler,
// `th.sag` ise sayisal kolonlar icindir — IY/MS'in satir etiketi ikisine de
// girmiyor, hizalama/dolgu burada verilir.
const SATIR_BAS: CSSProperties = {
  padding: "12px",
  textAlign: "left",
  fontWeight: 600,
  color: "var(--text-secondary)",
};

export default function Tahminler() {
  const ilk = adresOku();
  const [ligler, setLigler] = useState<Lig[] | null>(null);
  const [lig, setLig] = useState<string | null>(ilk.lig);
  const [tablo, setTablo] = useState<TahminlerYaniti | null>(null);
  const [macId, setMacId] = useState<number | null>(ilk.mac);
  const [detay, setDetay] = useState<MacDetay | null>(null);
  const [radarMod, setRadarMod] = useState<boolean>(ilk.radar);
  const [aramaMod, setAramaMod] = useState<boolean>(ilk.arama);
  const [hata, setHata] = useState<Hata | null>(null);
  // §9.5 "yeniden dene aksiyonu": sayac her artisinda uc istek de yeniden
  // kosar. Ayri bir "tazele" yolu yazmak yerine efektlerin bagimliligi
  // olmasi, yeniden denemenin gercekten AYNI yoldan gitmesini garanti eder.
  const [deneme, setDeneme] = useState(0);
  // Bir sonraki adres yazimi TUREV mi (otomatik ilk-mac secimi / lig
  // duzeltmesi) yoksa kullanicinin gezinmesi mi — bkz. adresYaz.
  const turevRef = useRef(true); // ilk cizim: adresi degistir, kayit ekleme

  useEffect(() => {
    api
      .ligler()
      .then((d) => {
        setLigler(d);
        setHata((h) => (h && h.kaynak === "ligler" ? null : h));
      })
      .catch((e: unknown) => {
        console.error(e);
        setHata({ kaynak: "ligler", metin: hataMetni(e) });
      });
  }, [deneme]);

  // lig secimi: adresteki gecerliyse o, degilse ilk lig
  useEffect(() => {
    if (!ligler || ligler.length === 0) return;
    if (!lig || !ligler.some((l) => l.kod === lig)) {
      turevRef.current = true;
      setLig(ligler[0].kod);
    }
  }, [ligler, lig]);

  /* IPTAL KALIBI (H5, 5. bagimsiz inceleme 2026-08-14). Bu efekt iptal
     TASIMIYORDU; hemen asagidaki mac-detay efekti ise TASIYOR — yani
     dogru kalip zaten dosyadaydi, yalnizca burada uygulanmamisti.

     Yanlis VERI cizilmiyordu (guncelTablo `tablo.lig === lig` suzguecinden
     gecer), ama ASILI ISKELET gercekti: hizli lig degisiminde B'nin yaniti
     A'nindan once gelirse A'nin gec yaniti B'yi EZER; B'nin istegi coktan
     bitmis oldugu icin bir daha hicbir sey gelmez ve tablo KALICI olarak
     iskelette kalir. Olculen yaris penceresi < 5 ms — dar ama gercek.

     `iptal` bayragi React'in kanonik cozumudur: yalnizca EN SON efektin
     yaniti duruma yazilir. AbortController'a gecilmedi cunku api.get
     signal almiyor ve istegi gercekten kesmek gerekmiyor — gereken sey
     bayat yanitin YAZMAMASI. */
  useEffect(() => {
    // Radar/arama gorunumunde tablo istegi ATILMAZ (israf) — donuste mod
    // bagimliligi efekti yeniden kosturur ve tablo o zaman yuklenir.
    if (!lig || radarMod || aramaMod) return;
    let iptal = false;
    setTablo(null);
    api
      .tahminler(lig)
      .then((d) => {
        if (iptal) return;
        setTablo(d);
        setHata((h) => (h && h.kaynak === "tablo" ? null : h));
      })
      .catch((e: unknown) => {
        if (iptal) return;
        console.error(e);
        setHata({ kaynak: "tablo", metin: hataMetni(e) });
      });
    return () => {
      iptal = true;
    };
  }, [lig, deneme, radarMod, aramaMod]);

  // Tablo LIGINE BAGLI okunur: yanit kendi lig kodunu tasir ve secili ligle
  // tutmayan tablo YOK sayilir. Olculdu (2026-08-10): lig degisiminde bu
  // guard olmadan adres etkisi eski lig tablosuyla kosuyor ve tarihceye
  // KARISIK bir kayit yaziliyordu (?lig=T1&mac=<B1 maci>) — geri tusu tam o
  // kayda donuyordu. Ayni guard "B1 secili iken T1 macinin detayi ekranda
  // kaldi" yarisini da kapatir.
  const guncelTablo = tablo && tablo.lig === lig ? tablo : null;
  // Etkin secim TUREVDIR, ayri bir durum degil: tabloda macId varsa o, yoksa
  // ilk mac; tablo yuklenirken hic yok.
  const seciliMac: number | null = guncelTablo
    ? (guncelTablo.maclar.some((m) => m.id === macId)
        ? macId
        : (guncelTablo.maclar[0]?.id ?? null))
    : null;

  useEffect(() => {
    // Bayrak YALNIZ gercekten yazim yapildiginda tukenir. Eskiden dışarıda
    // duruyordu: tablo yuklenmeden once kosan bos turda bayrak harcaniyor,
    // ILK GERCEK yazim pushState oluyor ve fazladan bir gecmis kaydi
    // birakiyordu. Tek sayfali donemde zararsizdi; cok sayfali kabukta
    // "geri" tusu o hayalet kaydi yiyor ve kullanici ayni sayfada kaliyordu
    // (2026-08-11'de tarayicida olculdu).
    // Radar/arama gorunumunde bu efekt adrese DOKUNMAZ: dokunsa tablo
    // anahtar setini yazip ?gorunum=radar&sinif= (ya da arama&h/x/a)
    // ezerdi (iki efekt ayni adresi farkli setlerle yaris halinde yazamaz).
    if (radarMod || aramaMod) return;
    if (guncelTablo) {
      adresYaz(lig, seciliMac, turevRef.current);
      turevRef.current = false;
    }
    if (seciliMac == null) {
      setDetay(null);
      // Hata ekseni de kapanmali: secim kalmayinca "bu macin detayi artik
      // yok — listeden baska bir mac secin" bandi ekranda kaliyordu ve
      // secilecek mac YOKKEN uygulanamaz bir talimat gosteriyordu.
      setHata((h) => (h && h.kaynak === "mac" ? null : h));
      return;
    }
    setDetay(null);
    let iptal = false;
    api
      .mac(seciliMac)
      .then((d) => {
        if (iptal) return;
        setDetay(d);
        setHata((h) => (h && h.kaynak === "mac" ? null : h));
      })
      .catch((e: unknown) => {
        if (iptal) return;
        console.error(e);
        setHata({ kaynak: "mac", metin: hataMetni(e) });
      });
    // hizli tiklamada gec gelen yanit yenisini EZMESIN
    return () => {
      iptal = true;
    };
  }, [lig, seciliMac, guncelTablo, deneme, radarMod]);

  // geri/ileri tusu adresi geri getirir; gelen durum ZATEN adreste oldugu
  // icin yeniden yazim turevdir (kayit eklenmez)
  useEffect(() => {
    const dinle = () => {
      const a = adresOku();
      turevRef.current = true;
      // radar/arama modunda lig/mac adreste yoktur ve adresOku null doner;
      // tablo state'leri o gorunume girmeden onceki degerlerinde KALIR ki
      // "Mac tablosu"na donus kullaniciyi ayni yerde bulsun. (aramaMod bu
      // dinleyicide bir donem HIC senkronlanmiyordu — arama gorunumunden
      // geri tusu cikaramiyordu ve `!a.radar` dali arama modunda tablonun
      // lig secimini siliyordu; 2026-08-30 aksami olculdu ve duzeltildi.)
      if (!a.radar && !a.arama) {
        setLig(a.lig);
        setMacId(a.mac);
      }
      setRadarMod(a.radar);
      setAramaMod(a.arama);
    };
    window.addEventListener("popstate", dinle);
    return () => window.removeEventListener("popstate", dinle);
  }, []);

  const tabloYukleniyor = lig != null && !guncelTablo && hata?.kaynak !== "tablo";
  const detayYukleniyor =
    seciliMac != null && detay == null && hata?.kaynak !== "mac";

  // Gorunum gecisi kullanicinin GEZINMESIDIR: radar'a gecis adresi hemen
  // pushState ile yazar; tabloya donuste yazimi mevcut adres efekti yapar
  // (turev bayragi dusuk -> pushState) — tek yazici ilkesi korunur.
  const tabloMod = !radarMod && !aramaMod;
  const gorunumSecici = (
    <div className="lig-secici" role="group" aria-label="Görünüm">
      <button
        type="button"
        aria-pressed={tabloMod}
        className={"cip" + (tabloMod ? " secili" : "")}
        onClick={() => {
          if (tabloMod) return;
          turevRef.current = false;
          setRadarMod(false);
          setAramaMod(false);
        }}
      >
        Maç tablosu
      </button>
      <button
        type="button"
        aria-pressed={radarMod}
        className={"cip" + (radarMod ? " secili" : "")}
        onClick={() => {
          if (radarMod) return;
          setAramaMod(false);
          setRadarMod(true);
          adresYazRadar(false);
        }}
      >
        İY/MS Radarı
      </button>
      <button
        type="button"
        aria-pressed={aramaMod}
        className={"cip" + (aramaMod ? " secili" : "")}
        onClick={() => {
          if (aramaMod) return;
          setRadarMod(false);
          setAramaMod(true);
          adresYazArama(false);
        }}
      >
        Oran arama
      </button>
    </div>
  );

  if (aramaMod) {
    return (
      <>
        <SayfaBasligi
          baslik="Oran arama"
          alt={
            <>
              İstediğin 1X2 oranlarını gir — aynı ya da çok yakın oranlı
              geçmiş maçlarda neler yaşandığını gör. Bilgi ekranı; değer
              iddiası ve kupon akışı <strong>yoktur</strong>.
            </>
          }
        />
        {gorunumSecici}
        <OranArama />
      </>
    );
  }

  if (radarMod) {
    return (
      <>
        <SayfaBasligi
          baslik="İY/MS Radarı"
          alt={
            <>
              Çevirme ve sürpriz senaryolarının model olasılıkları —
              bilgi ekranı; değer iddiası ve kupon akışı{" "}
              <strong>yoktur</strong>.
            </>
          }
        />
        {gorunumSecici}
        <IymsRadar
          onMacSec={(macLig, mac) => {
            turevRef.current = false;
            setRadarMod(false);
            setLig(macLig);
            setMacId(mac);
          }}
        />
      </>
    );
  }

  return (
    <>
      {/* §6: baslik SOLDA, durum cipi SAG USTTE. Yesil cip YALNIZ gercekten
          guncel durumda — fiksturu olan lig yoksa notr griye duser (v1'in
          kosulu birebir budur). */}
      <SayfaBasligi
        baslik="Tahminler ve maç detayı"
        alt={
          <>
            Model olasılıkları ve skor senaryoları — okuma amaçlı önizleme;
            kupon akışı <strong>Kupon Öner</strong> sayfasındadır.
          </>
        }
        /* Cipin OLCUSU veri tazeligidir. Bir donem `ligler.length`ten
           turetiliyordu — o "gelecek fiksturu olan lig var mi"dir ve
           fiksturu olup orani gunlerce bayat kalan ligde bile YESIL
           yaniyordu (§6 "yesil chip yalniz gercekten guncel"). Ozet'te
           ayni hata kapatildi; olcum AYNI cagridir (freshness_status). */
        sag={
          guncelTablo && (
            <Cip
              tur={cipTuru(guncelTablo.tazelik.cip)}
              baslik={`Tazelik eşiği ${guncelTablo.tazelik.esik_saat} saat`}
            >
              {guncelTablo.tazelik.metin}
            </Cip>
          )
        }
      />

      {hata && (
        <Bant tur="hata">
          {hata.metin}{" "}
          <button
            className="btn"
            style={{ marginLeft: 8 }}
            onClick={() => setDeneme((d) => d + 1)}
          >
            Yeniden dene
          </button>
        </Bant>
      )}

      {ligler && ligler.length === 0 && (
        <BosDurum
          ikon="takvim"
          baslik="Yaklaşan maç yok"
          detay="Veri Yönetimi sayfasından oran çekin; yeni sezon fikstürleri ağustos başında oranlanmaya başlar."
        />
      )}

      {gorunumSecici}

      {ligler && ligler.length > 0 && (
        <div className="lig-secici" role="group" aria-label="Lig">
          {ligler.map((l) => (
            <button
              key={l.kod}
              type="button"
              aria-pressed={l.kod === lig}
              className={"cip" + (l.kod === lig ? " secili" : "")}
              onClick={() => {
                setLig(l.kod);
                setMacId(null);
              }}
            >
              {/* §12: lig armasi satir ici 18px; armasi olmayan lig sessizce
                  metne duser (LigArma null doner) — uydurma rozet cizilmez. */}
              <LigArma lig={l.kod} boyut={18} />
              {l.ad}
            </button>
          ))}
        </div>
      )}

      {/* §9.1: "Tabloda header korunur, satirlar skeleton olur" — lig
          degisiminde tablo iz birakmadan kaybolup layout ziplyordu. */}
      {tabloYukleniyor && (
        <Kart baslik="Tahmin tablosu">
          <div
            role="status"
            aria-label="Tahmin tablosu yükleniyor"
            style={{ display: "grid", gap: 6 }}
          >
            {Array.from({ length: 7 }, (_, i) => (
              <div key={i} className="iskelet" style={{ height: 40 }} aria-hidden="true" />
            ))}
          </div>
        </Kart>
      )}

      {guncelTablo && (
        <Kart
          baslik="Tahmin tablosu"
          sag={
            <Cip tur="muted" nokta={false} kucuk>
              {guncelTablo.maclar.length} maç
            </Cip>
          }
        >
          {guncelTablo.maclar.length === 0 ? (
            // §7.6: "Empty state tablo cercevesinin icinde aciklanir" — fikstur
            // VAR ama tahmin YOKSA (predict kosmamis) tablo bos kalirdi ve tek
            // kelime aciklama olmazdi.
            <BosDurum
              ikon="tahmin"
              baslik="Bu ligde tahmin yok"
              detay="Fikstür var ama bu lig için tahmin üretilmemiş — Veri Yönetimi sayfasından 'Tahmin üret' çalıştırın."
            />
          ) : (
            <>
              <div className="tablo-sar">
                <table>
                  <thead>
                    <tr>
                      <th>Tarih</th>
                      <th>Maç</th>
                      {guncelTablo.kolonlar.map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {guncelTablo.maclar.map((m) => {
                      const bu = m.id === seciliMac;
                      return (
                        <tr
                          key={m.id}
                          // `tiklanir` SART: ortak CSS imleci yalniz bu sinifa
                          // veriyor (salt-gosterge tablolar tiklanabilir
                          // gorunmesin diye).
                          className={"tiklanir" + (bu ? " secili" : "")}
                          onClick={(e) => {
                            // Yeni sekme niyetine DOKUNMA: ctrl/cmd/shift ile
                            // tiklayan kullanici baglantiyi ayri sekmede acar,
                            // bu sayfanin durumu degismemeli.
                            if (e.metaKey || e.ctrlKey || e.shiftKey) return;
                            setMacId(m.id);
                          }}
                        >
                          <td className="mono nowrap">{yerelSaat(m.tarih)}</td>
                          <td>
                            {/* GERCEK baglanti: klavye erisimi + paylasilabilir
                                adres + orta tik. Sol tikta SPA icinde gezinir —
                                tam sayfa yuklemesi butun veriyi yeniden
                                cektirirdi. Baglanti gorunumu satirin dilinden
                                sapmasin diye renk/alti-cizgi devraliniyor
                                (styles.css bu turda baska bir ajanin
                                sahipliginde; kural oraya tasinabilir). */}
                            <a
                              href={macAdresi(lig, m.id)}
                              aria-label={`${m.ev} - ${m.dep} maç detayı`}
                              aria-current={bu ? "true" : undefined}
                              style={{
                                display: "block",
                                color: "inherit",
                                textDecoration: "none",
                              }}
                              onClick={(e) => {
                                if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0)
                                  return;
                                e.preventDefault();
                                setMacId(m.id);
                              }}
                            >
                              {/* §12: takim armasi yogun tabloda 18px; iki
                                  satirli mac hucresi Ozet'le AYNI kalip. */}
                              <span className="mac-satir">
                                <Arma takim={m.ev} lig={guncelTablo.lig} boyut={18} />
                                {m.ev}
                              </span>
                              <span className="mac-satir">
                                <Arma takim={m.dep} lig={guncelTablo.lig} boyut={18} />
                                {m.dep}
                              </span>
                            </a>
                          </td>
                          {guncelTablo.kolonlar.map((k) => {
                            const v = m.p[k] ?? null;
                            // MARKET BAZLI uyari (2026-09-06, Hakan): isaret
                            // MACIN degil HUCRENIN yanindadir. Eski satir-
                            // duzeyi isaret, D1'de korner modelinin tanimadigi
                            // terfi takimini "gecmis verisi olmayan takim"
                            // diye 1X2 hucresine de lekeliyordu; oysa yalniz
                            // korner satiri fallback'ti.
                            const uyari = (m.fallback_kolonlar ?? []).includes(k);
                            return (
                              <td key={k}>
                                {/* §9.4: eksik market 0 ile DOLDURULMAZ */}
                                {v == null ? (
                                  <span className="muted">{DASH}</span>
                                ) : uyari ? (
                                  <div className="pbar-uyari">
                                    <span
                                      className="uyari-isaret"
                                      title="Bu market için takımlardan birinin geçmiş verisi yok (lig ortalaması varsayıldı) — bu hücre değer analizinden otomatik dışlanır"
                                    >
                                      <Ikon ad="uyari" boyut={12} />
                                    </span>
                                    <Pbar oran={v} etiket={pct(v, 0)} />
                                  </div>
                                ) : (
                                  <Pbar oran={v} etiket={pct(v, 0)} />
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <Not>
                Satıra tıkla — maç detayı o maça geçer.
                {/* Uyari isaretinin ANLAMI ekranda YAZILI olmali: v1 panelde bu
                    aciklama vardi, v2'de yalniz `title` ipucu kalmisti ve
                    dokunmatik ekranda title HIC gorunmez — kullanici anlamini
                    bilmedigi bir uyari isareti gorurdu. */}
                {guncelTablo.maclar.some((m) => (m.fallback_kolonlar ?? []).length > 0) && (
                  <>
                    {" "}
                    <span
                      className="uyari-isaret"
                      style={{ display: "inline-flex", verticalAlign: "-2px" }}
                      aria-hidden="true"
                    >
                      <Ikon ad="uyari" boyut={13} />
                    </span>{" "}
                    işaretli hücrede o marketin modeli takımlardan birini
                    tanımıyor (geçmiş verisi yok, lig ortalaması varsayıldı);
                    işaretli hücrenin tahmini değer analizinden otomatik
                    dışlanır, satırın diğer marketleri etkilenmez.
                  </>
                )}{" "}
                Model: <span className="mono">{guncelTablo.model}</span>
              </Not>
            </>
          )}
        </Kart>
      )}

      {detayYukleniyor && (
        <Kart baslik="Maç detayı — skor matrisi">
          <div
            role="status"
            aria-label="Maç detayı yükleniyor"
            className="iskelet"
            style={{ height: 300 }}
          />
        </Kart>
      )}

      {detay && (
        <>
          <MacDetayKart d={detay} />
          <AltSira
            d={detay}
            onAramaAc={(o) => {
              // "Oran arama'da aç" köprüsü (2026-08-30): kartın profilini
              // üreten HAM üçlü h/x/a anahtarlarıyla taşınır; OranArama
              // mount'ta adresi okuyup kendiliğinden arar. Görünüm geçişi
              // kullanıcının gezinmesidir -> pushState (radar kalıbı).
              turevRef.current = false;
              setRadarMod(false);
              setAramaMod(true);
              adresYazGenel(
                { sayfa: "tahminler", gorunum: "arama",
                  h: String(o[0]), x: String(o[1]), a: String(o[2]) },
                false,
              );
            }}
          />
        </>
      )}
    </>
  );
}

function MacDetayKart({ d }: { d: MacDetay }) {
  const pmax = Math.max(...d.matris.p.flat());
  const t = d.tahmin;
  const uc: [string, number | null][] = [
    ["1", t.home],
    ["X", t.draw],
    ["2", t.away],
  ];
  const enYuksek = uc.reduce(
    (iyi, [, v], i) => ((v ?? -1) > (uc[iyi][1] ?? -1) ? i : iyi),
    0,
  );
  return (
    <Kart
      baslik="Maç detayı — skor matrisi"
      sag={
        <Cip tur={d.harman_w > 0 ? "info" : "muted"} nokta={false} kucuk>
          {d.harman_w > 0
            ? `xG harmanı · α = ${num(d.harman_w, 2)}`
            : "xG yok · salt gol modeli"}
        </Cip>
      }
    >
      {/* §12: secim detayinda takim armasi 22px, lig armasi satir ici 18px */}
      <div className="detay-alt">
        <LigArma lig={d.lig} boyut={18} />
        <span className="lg">
          <Arma takim={d.ev} lig={d.lig} boyut={22} />
          {d.ev}
        </span>
        <span className="muted"> — </span>
        <span className="lg">
          <Arma takim={d.dep} lig={d.lig} boyut={22} />
          {d.dep}
        </span>
        <span className="mono muted"> · {yerelSaat(d.tarih)}</span>
      </div>
      <div className="detay-izgara">
        <div>
          <div className="matris" style={{ ["--n" as string]: 8 }}>
            <div className="m-kose" />
            {d.matris.eksen.map((e) => (
              <div key={"u" + e} className="m-baslik">
                {e}
              </div>
            ))}
            {d.matris.p.map((satir, i) => (
              <MatrisSatir
                key={i}
                etiket={d.matris.eksen[i]}
                satir={satir}
                pmax={pmax}
              />
            ))}
          </div>
          <div className="matris-aciklama muted">
            Satır: {d.ev} golü · Sütun: {d.dep} golü · “6+” kuyruğu katlar,
            kütle korunur
          </div>
        </div>
        <div>
          <div className="mini-baslik">En olası skorlar</div>
          <div className="altpanel">
            {d.en_olasi.map((s, i) => (
              <div key={i} className="skor-satir">
                <span className="sira">{i + 1}</span>
                <span className="skor mono">
                  {s.ev} - {s.dep}
                </span>
                <span className="deger mono">{pct(s.p, 1)}</span>
              </div>
            ))}
          </div>
        </div>
        <div>
          <div className="mini-baslik">Model olasılıkları</div>
          <div className="uclu">
            {uc.map(([ad, v], i) => (
              <div key={ad} className="uclu-hucre">
                <span className="etiket">{ad}</span>
                <span className={"deger mono" + (i === enYuksek ? " one" : "")}>
                  {pct(v, 0)}
                </span>
              </div>
            ))}
          </div>
          <div className="ikili">
            <Satir ad="Üst 2.5" v={pct(t.over25, 0)} />
            <Satir ad="Alt 2.5" v={pct(t.under25, 0)} />
            <Satir ad="KG Var" v={pct(t.btts, 0)} />
            <Satir ad="KG Yok" v={pct(t.btts == null ? null : 1 - t.btts, 0)} />
          </div>
          <div className="mini-baslik">Gol beklentisi (λ)</div>
          <div className="ikili">
            <Satir ad={d.ev} v={num(t.lambda_home, 2)} />
            <Satir ad={d.dep} v={num(t.lambda_away, 2)} />
          </div>
          {Object.keys(d.iy).length > 0 && (
            <>
              <div className="mini-baslik">İlk yarı</div>
              <div className="uclu kucuk">
                {(["H", "D", "A"] as const).map((o, i) => (
                  <div key={o} className="uclu-hucre">
                    <span className="etiket">{["1", "X", "2"][i]}</span>
                    <span className="deger mono">{pct(d.iy[o], 0)}</span>
                  </div>
                ))}
              </div>
              {/* §8.2: "Ilk yari verisi bilgi amacliysa aciklama gosterilir" +
                  §17: uzun aciklamayi tooltip'e TAMAMEN saklamak yasak — bu
                  cumle bir donem yalniz `title` icindeydi ve dokunmatik
                  ekranda hic gorunmuyordu. */}
              <Not>
                İlk yarı türetmesi salt Model A'dan gelir ve oran kaynağı
                yoktur — bilgi amaçlıdır, kuponlara girmez.
              </Not>
            </>
          )}
          {Object.keys(d.korner).length > 0 && (
            <>
              <div className="mini-baslik">Korner (toplam üst)</div>
              <div className="ikili">
                {["8.5", "9.5", "10.5"].map(
                  (cizgi) =>
                    d.korner[`over${cizgi}`] != null && (
                      <Satir
                        key={cizgi}
                        ad={cizgi}
                        v={pct(d.korner[`over${cizgi}`], 0)}
                      />
                    ),
                )}
              </div>
            </>
          )}
          {d.kart_uretici !== "gosterim-disi" &&
            Object.keys(d.kart ?? {}).length > 0 && (
            <>
              <div className="mini-baslik">Kart puanı (toplam üst)</div>
              <div className="ikili">
                {["3.5", "4.5", "5.5"].map(
                  (cizgi) =>
                    d.kart[`over${cizgi}`] != null && (
                      <Satir
                        key={cizgi}
                        ad={cizgi}
                        v={pct(d.kart[`over${cizgi}`], 0)}
                      />
                    ),
                )}
              </div>
              {/* IY blogunun ayni durustluk notu: oran kaynagi yok,
                  kuponlara girmez (2026-08-28 sondasi + ayni gun
                  duzeltmesi: saglayicida 2 buro; Nesine kart PUANI
                  marketini yalniz secili buyuk maclarda mac gunu acar
                  — puan!=adet, konsensus/kanit/settle engelleri surer) */}
              <Not>
                Kart puanı (sarı 1 / kırmızı 2) tahmini bilgi amaçlıdır — oran
                kaynağı yoktur, kuponlara girmez. Üretici:{" "}
                {d.kart_uretici ?? "CardModel"}
                {d.kart_uretici === "M1"
                  ? " (lig seviyesi + sezon fazı + takım eğilimi + maç dengesi; ön-kayıtlı sınav 2026-09-06)"
                  : ""}
                .
              </Not>
            </>
          )}
          {d.kart_uretici === "gosterim-disi" && (
            <Not>
              Kart: bu ligde hiçbir kart modeli lig ortalamasını geçemedi
              (ön-kayıtlı sınav 2026-09-06); tahmin gösterilmiyor.
            </Not>
          )}
        </div>
      </div>

      {/* Uzun metodoloji notu SILINMEZ, katlanir (Ozet'te ayni desen; v1'de de
          "Metodoloji" expander'i vardi). Yeni sayi URETILMEZ — yukaridaki
          λ degerlerinin ne olduğu yazilir. */}
      <details className="katlanir" style={{ marginTop: 14 }}>
        <summary>Metodoloji</summary>
        <Not>
          λ, bu maç 100 kez oynansa takımların ortalama gol sayısıdır; skor
          tahmini değildir — yukarıdaki tüm olasılıklar bu iki sayıdan ve
          Dixon-Coles düşük skor düzeltmesinden türetilir. xG ayrı bir modeldir
          (Model B) ve λ ile aynı şey değildir; xG karışan maçlarda başlıktaki
          harman çipi görünür.
        </Not>
        <Not>
          Model: <span className="mono">{d.model}</span>
        </Not>
      </details>
    </Kart>
  );
}

/* ------------------------------------------------- §8.2 yapi 6: alt sira */

/** IY/MS · Form · Oran hareketi — ucu de AYNI yukseklikte kartlar (§8.2
 *  "Form ve oran hareketi ayni yukseklikte kartlardir"; izgara satirlari
 *  varsayilan olarak gerilir).
 *
 *  TABAN GENISLIK 420px, 260 DEGIL — TARAYICIDA OLCULDU (1440px ekran):
 *  260'lik taban 1440'ta uc kolon uretiyor, kart 329px kaliyor ve SVG
 *  viewBox'i (460 birim) 0,715 ile olcekleniyor; 11px eksen yazisi
 *  ekranda 7,9px'e dusuyordu — §17'nin "10px alti okunmasi gereken metin"
 *  yasagi. 420 tabanla ayni ekranda IKI kolon olur (~575px kart, olcek
 *  1,25) ve ucuncu kart alta iner; §8.2 "alt sira" der, uc kolon SART
 *  KOSMAZ. Grafikler yine de kendi `.grafik-sar` kabinda kayabilir. */
function AltSira({ d, onAramaAc }: {
  d: MacDetay;
  onAramaAc: (o: number[]) => void;
}) {
  return (
    <div
      style={{
        display: "grid",
        // `min(420px, 100%)` SART: ciplak 420px tabani 375px ekranda kolonu
        // ekrandan TASIRIYOR (olculdu: 61px yatay kayma). min() ile dar
        // ekranda taban kabin kendisine duser ve tek kolon olur.
        gridTemplateColumns: "repeat(auto-fit, minmax(min(420px, 100%), 1fr))",
        gap: 16,
      }}
    >
      <IymsKart d={d} />
      <BenzerKart d={d} onAramaAc={onAramaAc} />
      <FormKart d={d} />
      <OranKart d={d} />
    </div>
  );
}

const IY_SIRA = ["1", "X", "2"] as const;

function IymsKart({ d }: { d: MacDetay }) {
  const degerler = Object.values(d.iyms).filter(
    (v): v is number => v != null && Number.isFinite(v),
  );
  const enb = degerler.length ? Math.max(...degerler) : 0;
  return (
    <Kart
      baslik="İY/MS olasılıkları"
      sag={
        <Cip tur="muted" kucuk>
          Bilgi
        </Cip>
      }
    >
      {degerler.length === 0 ? (
        <BosDurum
          ikon="tahmin"
          baslik="İY/MS tahmini yok"
          detay="Bu maç için İY/MS türetmesi üretilmemiş."
        />
      ) : (
        <>
          <div className="tablo-sar">
            <table>
              <caption className="gorunmez">
                İlk yarı / maç sonu olasılıkları: satır ilk yarı sonucu, sütun
                maç sonucu
              </caption>
              <thead>
                <tr>
                  <th />
                  {IY_SIRA.map((b) => (
                    <th key={b} className="sag">
                      MS {b}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {IY_SIRA.map((a) => (
                  <tr key={a}>
                    <th scope="row" style={SATIR_BAS}>
                      İY {a}
                    </th>
                    {IY_SIRA.map((b) => {
                      const v = d.iyms[`${a}/${b}`] ?? null;
                      // Isi haritasi skor matrisiyle AYNI olcektedir (§2 ilke
                      // 5): ayni urunde ayni kodlama. Yogunluk yeni bir sayi
                      // degil, gelen olasiligin GORSEL kodlamasidir.
                      const yogun = v != null && enb > 0 ? v / enb : 0;
                      return (
                        <td
                          key={b}
                          className="sag mono"
                          style={
                            v == null
                              ? undefined
                              : {
                                  // Tavan 0,26 (0,82 DEGIL) ve KOYU DAL YOK:
                                  // 0,82'de metin AA'nin altina dusuyordu
                                  // (olculdu: 2,70:1 ve 3,44:1) ve esigi
                                  // kaydirmak cozmuyordu — o alfada saf beyaz
                                  // bile 4,58:1. Tavani dusurmek yogunluk
                                  // SIRALAMASINI korur, kontrasti kurtarir.
                                  background: `rgba(0, 240, 255, ${(0.04 + yogun * 0.26).toFixed(3)})`,
                                  color: "var(--text-secondary)",
                                }
                          }
                        >
                          {pct(v, 1)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Not>
            Satır: ilk yarı sonucu, sütun: maç sonucu. Bu market için oran
            kaynağı yok — bilgi amaçlıdır, kuponlara girmez.
          </Not>
        </>
      )}
    </Kart>
  );
}

const FG = { w: 460, h: 260, sol: 36, sag: 14, ust: 14, alt: 34 };

/** Benzer oranli gecmis maclar (2026-08-30, Hakan istegi: "fikir versin").
 *  PANEL BILGISI — govde BenzerOzet ortak bileseninde (Oran Arama
 *  gorunumuyle paylasilir; dipnot/sinif setleri ayrisamaz). */
function BenzerKart({ d, onAramaAc }: {
  d: MacDetay;
  onAramaAc: (o: number[]) => void;
}) {
  const b = d.benzer;
  if (!b) return null; // oran yok ya da arsiv okunamadi — bolum cizilmez
  return (
    <Kart
      baslik={`Benzer oranlı geçmiş maçlar (${b.n})`}
      sag={
        <Cip tur="muted" kucuk>
          Bilgi
        </Cip>
      }
    >
      <BenzerOzet
        b={b}
        giris={`Bu maçın 1X2 oran profiline en yakın ${b.n} geçmiş maç`}
      />
      {b.giris_oran && b.giris_oran.length === 3 && (
        <button
          type="button"
          className="cip"
          style={{ marginTop: 8 }}
          onClick={() => onAramaAc(b.giris_oran!)}
        >
          Bu profili Oran arama'da aç ›
        </button>
      )}
    </Kart>
  );
}

function FormKart({ d }: { d: MacDetay }) {
  const ev = d.form.ev;
  const dep = d.form.dep;
  const varMi = ev.length > 0 || dep.length > 0;
  return (
    <Kart
      baslik="Form"
      sag={
        <Cip tur="muted" nokta={false} kucuk>
          Son 10 maç
        </Cip>
      }
    >
      {!varMi ? (
        <BosDurum
          ikon="tahmin"
          baslik="Form verisi yok"
          detay="Bu iki takımın geçmiş maçı bulunamadı."
        />
      ) : (
        <>
          <FormGrafik ev={ev} dep={dep} evAd={d.ev} depAd={d.dep} />
          {/* §10: "Grafik bilgisi yalniz renk ile aktarilmaz; legend, tooltip
              ve metinsel ozet bulunur." */}
          <div className="legend">
            <span className="oge">
              <span className="im" />
              {d.ev}
            </span>
            <span className="oge">
              <span className="im" style={{ background: "var(--positive)" }} />
              {d.dep}
            </span>
          </div>
          <Not>
            Puan birikimi; üst + alt lig maçları dahil. Dik çıkan çizgi =
            kazanma serisi. Seri sonu:{" "}
            <span className="mono">
              {d.ev} {ev.length ? ev[ev.length - 1] : DASH}
            </span>{" "}
            ·{" "}
            <span className="mono">
              {d.dep} {dep.length ? dep[dep.length - 1] : DASH}
            </span>{" "}
            puan.
          </Not>
        </>
      )}
    </Kart>
  );
}

function FormGrafik({
  ev,
  dep,
  evAd,
  depAd,
}: {
  ev: number[];
  dep: number[];
  evAd: string;
  depAd: string;
}) {
  const n = Math.max(ev.length, dep.length);
  const enb = Math.max(1, ...ev, ...dep);
  const x = (i: number) =>
    n <= 1
      ? (FG.sol + FG.w - FG.sag) / 2
      : FG.sol + (i / (n - 1)) * (FG.w - FG.sol - FG.sag);
  const y = (v: number) => FG.h - FG.alt - (v / enb) * (FG.h - FG.ust - FG.alt);
  const yol = (s: number[]) =>
    s.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(" ");

  return (
    <div className="grafik-sar">
      <svg
        className="grafik grafik-genis"
        viewBox={`0 0 ${FG.w} ${FG.h}`}
        role="img"
        aria-label={`Kümülatif puan serisi: ${evAd} ve ${depAd} son ${n} maçta; seri sonu ${evAd} ${ev[ev.length - 1] ?? 0}, ${depAd} ${dep[dep.length - 1] ?? 0} puan`}
      >
        <line className="eksen" x1={FG.sol} y1={FG.ust} x2={FG.sol} y2={FG.h - FG.alt} />
        <line
          className="eksen"
          x1={FG.sol}
          y1={FG.h - FG.alt}
          x2={FG.w - FG.sag}
          y2={FG.h - FG.alt}
        />
        {/* §7.9 "Grid cizgileri dusuk kontrastlidir": tepe degerin cizgisi */}
        <line
          className="izgara-cizgi"
          x1={FG.sol}
          y1={y(enb)}
          x2={FG.w - FG.sag}
          y2={y(enb)}
        />
        {/* §7.9: ana seri cyan, ikinci seri yesil */}
        {ev.length > 1 && <path className="grafik-cizgi" d={yol(ev)} />}
        {dep.length > 1 && (
          <path className="grafik-cizgi" style={{ stroke: "var(--positive)" }} d={yol(dep)} />
        )}
        {ev.map((v, i) => (
          <circle key={"e" + i} className="nokta" cx={x(i)} cy={y(v)} r={3} />
        ))}
        {dep.map((v, i) => (
          <circle
            key={"d" + i}
            className="nokta"
            style={{ fill: "var(--positive)" }}
            cx={x(i)}
            cy={y(v)}
            r={3}
          />
        ))}
        <text className="eksen-yazi" x={4} y={y(enb) + 4}>
          {enb}
        </text>
        <text className="eksen-yazi" x={4} y={FG.h - FG.alt + 4}>
          0
        </text>
        <text className="eksen-yazi" x={FG.sol} y={FG.h - 10}>
          eski → yeni (kümülatif puan)
        </text>
      </svg>
    </div>
  );
}

const OG = { w: 480, h: 260, sol: 44, sag: 14, ust: 14, alt: 34 };

// §13: ic model alan adlari (H/D/A) kullaniciya HAM gosterilmez.
// §7.9: ana seri cyan, karsilastirma sari, negatif turuncu-kirmizi.
const ORAN_SERI = [
  { anahtar: "H", ad: "1 (ev)", renk: "var(--primary)" },
  { anahtar: "D", ad: "X", renk: "var(--warning)" },
  { anahtar: "A", ad: "2 (dep)", renk: "var(--negative)" },
];

function OranKart({ d }: { d: MacDetay }) {
  // API tek cekimli maci BOS dondurur ("hareket" iki nokta ister); burada
  // yalniz gecersiz damga/fiyat elenir.
  const noktalar: { t: number; secim: string; o: number }[] = [];
  for (const r of d.oran_hareketi) {
    const t = r.zaman ? new Date(r.zaman).getTime() : NaN;
    if (!Number.isFinite(t) || r.oran == null) continue;
    noktalar.push({ t, secim: r.secim, o: r.oran });
  }
  const seriler = ORAN_SERI.map((s) => ({
    ...s,
    dizi: noktalar.filter((n) => n.secim === s.anahtar).sort((a, b) => a.t - b.t),
  })).filter((s) => s.dizi.length > 0);
  const sonZaman = noktalar.length
    ? new Date(Math.max(...noktalar.map((n) => n.t))).toISOString()
    : null;

  return (
    <Kart
      baslik="Oran hareketi"
      sag={
        <Cip tur="muted" nokta={false} kucuk>
          Piyasa
        </Cip>
      }
    >
      {noktalar.length === 0 ? (
        <BosDurum
          ikon="trend"
          baslik="Oran seyri henüz yok"
          detay="Bu grafik için en az iki farklı oran çekimi gerekir — günlük rutin çalıştıkça oranın seyri burada görünecek."
        />
      ) : (
        <>
          <OranGrafik noktalar={noktalar} seriler={seriler} />
          <div className="legend">
            {seriler.map((s) => (
              <span key={s.anahtar} className="oge">
                <span className="im" style={{ background: s.renk }} />
                {s.ad}{" "}
                <b className="odds">{odds(s.dizi[s.dizi.length - 1].o)}</b>
              </span>
            ))}
          </div>
          <Not>
            Oranlar {sonZaman ? yerelSaat(sonZaman) : DASH} itibarıyladır. Düşen
            oran = piyasa o sonuca inanmaya başladı; aldığın oranın kapanışa
            göre iyi olması (pozitif CLV) uzun vadede kazandırır.
          </Not>
        </>
      )}
    </Kart>
  );
}

function OranGrafik({
  noktalar,
  seriler,
}: {
  noktalar: { t: number; secim: string; o: number }[];
  seriler: { anahtar: string; ad: string; renk: string; dizi: { t: number; o: number }[] }[];
}) {
  const tler = noktalar.map((n) => n.t);
  const oran = noktalar.map((n) => n.o);
  const t0 = Math.min(...tler);
  const t1 = Math.max(...tler);
  // Sifir tabani BILEREK YOK (v1 `scale(zero=False)`): oranlar 1'in altina
  // inmez, ekseni sifirdan baslatmak hareketi duz cizgiye ezerdi.
  const omin = Math.min(...oran);
  const omax = Math.max(...oran);
  const pad = (omax - omin) * 0.12 || 0.1;
  const x = (t: number) =>
    t1 === t0
      ? (OG.sol + OG.w - OG.sag) / 2
      : OG.sol + ((t - t0) / (t1 - t0)) * (OG.w - OG.sol - OG.sag);
  const y = (o: number) =>
    OG.h -
    OG.alt -
    ((o - (omin - pad)) / (omax + pad - (omin - pad))) * (OG.h - OG.ust - OG.alt);

  return (
    <div className="grafik-sar">
      <svg
        className="grafik grafik-genis"
        viewBox={`0 0 ${OG.w} ${OG.h}`}
        role="img"
        aria-label={
          "En iyi 1X2 oranlarının çekim zamanına göre seyri; son değerler " +
          seriler
            .map((s) => `${s.ad} ${odds(s.dizi[s.dizi.length - 1].o)}`)
            .join(", ")
        }
      >
        <line className="eksen" x1={OG.sol} y1={OG.ust} x2={OG.sol} y2={OG.h - OG.alt} />
        <line
          className="eksen"
          x1={OG.sol}
          y1={OG.h - OG.alt}
          x2={OG.w - OG.sag}
          y2={OG.h - OG.alt}
        />
        {seriler.map((s) => (
          <g key={s.anahtar}>
            {s.dizi.length > 1 && (
              <path
                className="grafik-cizgi"
                style={{ stroke: s.renk }}
                d={s.dizi
                  .map((n, i) => `${i ? "L" : "M"}${x(n.t).toFixed(1)} ${y(n.o).toFixed(1)}`)
                  .join(" ")}
              />
            )}
            {s.dizi.map((n, i) => (
              <circle
                key={i}
                className="nokta"
                style={{ fill: s.renk }}
                cx={x(n.t)}
                cy={y(n.o)}
                r={3}
              />
            ))}
          </g>
        ))}
        <text className="eksen-yazi" x={4} y={y(omax) + 4}>
          {odds(omax)}
        </text>
        <text className="eksen-yazi" x={4} y={y(omin) + 4}>
          {odds(omin)}
        </text>
        <text className="eksen-yazi" x={OG.sol} y={OG.h - 10}>
          {yerelSaat(new Date(t0).toISOString())}
        </text>
        <text
          className="eksen-yazi"
          x={OG.w - OG.sag}
          y={OG.h - 10}
          textAnchor="end"
        >
          {yerelSaat(new Date(t1).toISOString())}
        </text>
      </svg>
    </div>
  );
}

function MatrisSatir({
  etiket,
  satir,
  pmax,
}: {
  etiket: string;
  satir: number[];
  pmax: number;
}) {
  return (
    <>
      <div className="m-baslik">{etiket}</div>
      {satir.map((p, j) => {
        const yogun = pmax > 0 ? p / pmax : 0;
        return (
          <div
            key={j}
            className="m-hucre mono"
            style={{
              // Alfa tavani IY/MS ile AYNI gerekceyle 0,26 (bkz. yukarisi):
              // ayni urunde ayni kodlama, ayni kontrast tabani.
              background: `rgba(0, 240, 255, ${(0.04 + yogun * 0.26).toFixed(3)})`,
              color: "var(--text-secondary)",
            }}
            title={pct(p, 1)}
          >
            {matrisEtiket(p)}
          </div>
        );
      })}
    </>
  );
}

function Satir({ ad, v }: { ad: string; v: string }) {
  return (
    <div className="d-satir">
      <span className="etiket">{ad}</span>
      <span className="deger mono">{v}</span>
    </div>
  );
}
