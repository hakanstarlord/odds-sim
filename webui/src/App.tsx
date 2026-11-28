import { useCallback, useEffect, useState } from "react";
import { api, ApiHata, type Kabuk, type Kimlik } from "./api";
import { damga, tl } from "./fmt";
import Ikon from "./bilesenler/Ikon";
import { Cip, cipTuru } from "./bilesenler/Ui";
import Butce from "./sayfalar/Butce";
import Deger from "./sayfalar/Deger";
import Guc from "./sayfalar/Guc";
import KuponOner from "./sayfalar/KuponOner";
import Kuponlar from "./sayfalar/Kuponlar";
import Ozet from "./sayfalar/Ozet";
import Sonuclar from "./sayfalar/Sonuclar";
import Tahminler from "./sayfalar/Tahminler";
import Veri from "./sayfalar/Veri";
import { adresOku, adresYaz, SAYFALAR, type Slug } from "./yonlendirme";

type Oturum =
  | { durum: "yukleniyor" }
  | { durum: "anon" }
  | { durum: "kilitli"; mesaj: string }
  | { durum: "ok"; kimlik: Kimlik };

export default function App() {
  const [oturum, setOturum] = useState<Oturum>({ durum: "yukleniyor" });

  useEffect(() => {
    api
      .me()
      .then((kimlik) => setOturum({ durum: "ok", kimlik }))
      .catch((e: unknown) => {
        if (e instanceof ApiHata && e.status === 401)
          setOturum({ durum: "anon" });
        else if (e instanceof ApiHata && e.status === 503)
          setOturum({ durum: "kilitli", mesaj: e.detay });
        else
          setOturum({
            durum: "kilitli",
            mesaj: "API'ye ulaşılamadı — sunucu çalışıyor mu?",
          });
      });
  }, []);

  if (oturum.durum === "yukleniyor")
    return <div className="orta muted">Yükleniyor…</div>;
  if (oturum.durum === "anon")
    return (
      <div className="orta">
        <div className="giris-kart">
          <div className="marka">
            ODDS<span>SIM</span> <em>v2 önizleme</em>
          </div>
          <p>Bu panel uygulama kimliği gerektirir.</p>
          <a className="btn btn-birincil" href="/api/auth/giris">
            Güvenli giriş yap
          </a>
        </div>
      </div>
    );
  if (oturum.durum === "kilitli")
    return (
      <div className="orta">
        <div className="giris-kart uyari">{oturum.mesaj}</div>
      </div>
    );
  return <Kabukk kimlik={oturum.kimlik} />;
}

/** Kenar cubugu daraltma durumu (§4.2: 1024-1279px'te 72px ikon rail).
 *
 * Tercih SAKLANIR: her sayfa yenilemesinde genise donmek, dar ekranda
 * calisan kullanicinin ayni isi tekrar yapmasi demekti. localStorage
 * erisimi try ile sarili — gizli pencerede erisim hata atabilir ve bir
 * gorunum tercihi ugruna panel acilmamazlik etmemeli. */
const RAIL_ANAHTAR = "odds.yan.dar";

/** Baslangic durumu. DAR EKRANDA VARSAYILAN KAPALI: §4.2 <=1023px icin
 *  "Drawer" diyor — acik bir kenar cubugu o genislikte icerigin onune
 *  gecerdi. Genis ekranda varsayilan ACIK (§4.1 "Sabit Sidebar"). */
function railOku(): boolean {
  try {
    const kayit = window.localStorage.getItem(RAIL_ANAHTAR);
    if (kayit != null) return kayit === "1";
  } catch {
    /* gizli pencerede erisim hata atabilir — genislige duseriz */
  }
  return window.innerWidth < 1024;
}

/** Uygulama iskeleti: kenar cubugu + aktif sayfa (DESIGN.md §4.1, §5). */
function Kabukk({ kimlik }: { kimlik: Kimlik }) {
  const [sayfa, setSayfa] = useState<Slug>(() => adresOku().sayfa);
  const [kabuk, setKabuk] = useState<Kabuk | null>(null);
  const [kabukHata, setKabukHata] = useState(false);
  const [dar, setDar] = useState(railOku);

  useEffect(() => {
    api
      .kabuk()
      .then(setKabuk)
      .catch(() => setKabukHata(true));
  }, []);

  /* KABUK TAZELEME (M6, 5. bagimsiz inceleme 2026-08-14).
     Kabuk BIR KEZ cekiliyordu ve hicbir sey onu tazelemiyordu; oysa
     tasidigi her sey mutasyonla degisir: acik kupon sayisi (kupon
     kaydet/sil), son oran cekimi ve tazelik cipi (oran cek), son tahmin
     (tahmin uret). Sonuc, sunucuda kilitlenen "ayni ekranda iki cevap"
     sinifinin ISTEMCIDE yeniden acilmasiydi — Kuponlarim N+1 kupon
     gosterirken kenar cubugu N diyordu.

     BASARISIZ TAZELEME EKRANI BOSALTMAZ: elde gecerli bir kabuk varken
     gecici bir ag hatasi yuzunden kenar cubugunu hata durumuna dusurmek
     mevcut bilgiyi de yok ederdi. Ilk yukleme hatasi (yukaridaki efekt)
     ayri eksendir ve orada hata durumu DOGRU. */
  const kabukTazele = useCallback(() => {
    api
      .kabuk()
      .then((d) => {
        setKabuk(d);
        setKabukHata(false);
      })
      .catch(() => {
        /* eldeki kabuk korunur */
      });
  }, []);

  // Sekme one gelince tazele: kabugun tasidigi degerler CRON ile de degisir
  // (09:00 daily, */30 fetch-closing) — Deger Analizi'ndeki ayni kalip.
  useEffect(() => {
    const tazele = () => {
      if (document.visibilityState === "visible") kabukTazele();
    };
    window.addEventListener("focus", tazele);
    document.addEventListener("visibilitychange", tazele);
    return () => {
      window.removeEventListener("focus", tazele);
      document.removeEventListener("visibilitychange", tazele);
    };
  }, [kabukTazele]);

  // Geri/ileri tusu: adres tek kaynak, durum ondan TURETILIR.
  useEffect(() => {
    const dinle = () => setSayfa(adresOku().sayfa);
    window.addEventListener("popstate", dinle);
    return () => window.removeEventListener("popstate", dinle);
  }, []);

  const git = useCallback((hedef: Slug) => {
    // Sayfa degisince o sayfaya ait OLMAYAN anahtarlar DUSER (yonlendirme.ts);
    // yoksa Tahminler'den cikarken `mac=123` asili kalir ve donuste baska
    // ligin macini secmeye calisirdi.
    adresYaz({ sayfa: hedef });
    setSayfa(hedef);
    // Dar ekranda drawer icerigin ONUNDE durur: secim yapildiktan sonra
    // acik kalirsa kullanici gittigi sayfayi goremez. Genis ekranda
    // kenar cubugu sabittir, kapatilmaz.
    if (window.innerWidth < 1024) setDar(true);
  }, []);

  const cikis = useCallback(() => {
    void api.cikis().then(() => window.location.reload());
  }, []);

  const daralt = useCallback(() => {
    setDar((o) => {
      const y = !o;
      try {
        window.localStorage.setItem(RAIL_ANAHTAR, y ? "1" : "0");
      } catch {
        /* tercih saklanamadi — gorunum yine de degisir */
      }
      return y;
    });
  }, []);

  return (
    <div className="kabuk">
      {/* Kenar cubugu KAPALIYKEN geri getiren dugme (§4.2 drawer). Icerigin
          icinde durur ki kapali durumda ekranda gorunur bir tutamak kalsin. */}
      {dar && (
        <button
          type="button"
          className="yan-ac"
          onClick={daralt}
          aria-label="Menüyü aç"
          aria-expanded={false}
        >
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none"
               stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
               aria-hidden="true">
            <path d="M4 7h16M4 12h16M4 17h16" />
          </svg>
        </button>
      )}
      {/* Dar ekranda drawer acikken ARKA ORTU: disari dokunmak kapatir
          (drawer'in beklenen davranisi) ve icerigin altta kaldigini
          gorsel olarak soyler. Genis ekranda hic cizilmez. */}
      {!dar && <button type="button" className="yan-ortu" aria-label="Menüyü kapat"
                       onClick={daralt} tabIndex={-1} />}
      <nav className={"yan" + (dar ? " yan-gizli" : "")} aria-label="Ana gezinme">
        {/* DESIGN.md §5.1: logo + "Odds Simulator". §12: "Orijinal Odds
            Simulator logosu korunur; yeniden cizilmis AI varyanti
            kullanilmaz" — bir tur elle cizilmis jenerik kure SVG'si
            duruyordu, urunun kendi logosu degildi. Gorsel
            arastirma/panel_gorselleri_hazirla.py ile 96px'e indirilir
            (872 KB -> 10 KB); v1 ayni dosyayi base64 gomuyordu. */}
        <div className="yan-marka">
          <img className="marka-logo" src="/v2/logo.png" alt="" width={40}
               height={40} aria-hidden="true" />
          <span className="marka-ad">
            Odds<br />Simulator
          </span>
          {/* §4.2 iki secenek sunar: "72px ikon rail VEYA drawer". RAIL
              OLCULEREK REDDEDILDI (v1'de de: assets/panel.css:1249-1258) —
              o genislikte kasa degeri kirpiliyor ("10.000" yerine "100")
              ve §13'un sabit kalmasini istedigi sorumlu kullanim notu
              kelime kelime tasiyor; yanlis rakam gostermek gizlemekten
              kotudur. Drawer'da bilgi KAYBOLMAZ, bir tiklama uzaga gider. */}
          <button
            type="button"
            className="yan-daralt"
            onClick={daralt}
            aria-label="Kenar çubuğunu gizle"
            aria-expanded
          >
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none"
                 stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
                 strokeLinejoin="round" aria-hidden="true">
              <path d="m15 6-6 6 6 6" />
            </svg>
          </button>
        </div>
        <div className="nav">
          {SAYFALAR.map((s) => (
            <button
              key={s.slug}
              className={"nav-oge" + (s.slug === sayfa ? " aktif" : "")}
              aria-current={s.slug === sayfa ? "page" : undefined}
              // `title` KULLANILMAZ: erisilebilir adi EZER (2026-08-11 a11y
              // olcumu; ayni hata Tahminler satir baglantilarinda da yasandi).
              onClick={() => git(s.slug)}
            >
              <span className="nav-ikon">
                <Ikon ad={s.ikon} boyut={20} />
              </span>
              <span className="nav-ad">{s.ad}</span>
            </button>
          ))}
        </div>

        {/* §5.1 anatomi 4-6 (kasa / acik kupon / son guncelleme) TEK panelde,
            §7.1'in 1px divider'iyla bolunmus satirlar halinde.
            NEDEN (2026-08-14, Hakan bildirdi: "inanilmaz kalabalik"): ucu de
            AYRI cerceveli kutuydu, ikisi ustune kendi ust-cizgisini de
            ekliyordu ve her biri etiketi degerin USTUNE koyup iki satir
            harciyordu. Nav'in altinda alti ayri blok birikiyordu; olculen
            toplam ~986px, yani 900px'lik gorunumde kenar cubugunun KENDISI
            kayiyordu. Bilgi KAYBOLMADI — satira indi; §5.3'un istedigi
            ikonlar (cuzdan/kupon) ve mono deger yerinde.

            KONUM: panel NAV'IN HEMEN ALTINDA, esnek boslugun USTUNDE.
            §5.1 anatomisi boslugu (madde 3) kartlardan ONCE sayar, yani
            kartlar dibe yapisir — o siralama sorumlu kullanim notu +
            metodoloji notu + v1 karti oradayken dibi DOLDURUYORDU. Uc blok
            kalkinca ayni kural 250px'lik bir bosluga ve dibe dusmus tek
            panele donustu (Hakan bildirdi, ekran goruntusuyle). Artik
            yalniz HESAP BLOGU dibe sabitlenir; olculer nav ile birlikte
            okunur. Bu bilincli bir §5.1 sapmasidir. */}
        {kabuk && (
          <div className="yan-durum">
            <KasaSatiri kabuk={kabuk} setKabuk={setKabuk} />
            <div className="yan-satir">
              <span className="yan-satir-ikon">
                <Ikon ad="fis" boyut={15} />
              </span>
              <span className="yan-satir-ad">Açık kupon</span>
              <span className="yan-satir-deger">{kabuk.acik_kupon}</span>
            </div>
            <div className="yan-satir yan-satir-meta">
              <span className="yan-satir-ikon">
                <Ikon ad="saat" boyut={15} />
              </span>
              <span className="yan-satir-ad">Son oran çekimi</span>
              <span className="yan-satir-deger">
                {damga(kabuk.son_oran_cekimi)}
              </span>
              {/* Damganin YANINDA tazelik hukmu: okuyan bir donem "13/08
                  09:00" ile 36 saatlik esigi KAFADAN karsilastirmak
                  zorundaydi. Olcu YENI DEGIL — Ozet, Veri Yonetimi ve
                  Tahminler ile AYNI `_tazelik_blok`tan gelir (parity
                  testi ayrismada kirilir). Cip'te KISA bicim durur
                  (`tazelik.kisa`, panel.freshness_short): tam metin
                  ("Oranlar kısmen taze: 0/4 lig — en eskisi 20 gün")
                  240px'e sigmaz ve dort satira sarardi; tam hali
                  `baslik` ile bir hover uzakta, ayrintisi Veri
                  Yonetimi'nde. Kisaltma UYDURULMAZ, cip TURUNDEN turer —
                  yani renk neyse sozcuk odur (§3.2/§7.5: renk tek basina
                  anlam tasimaz). */}
              <span className="yan-satir-alt">
                <Cip
                  tur={cipTuru(kabuk.tazelik.cip)}
                  kucuk
                  baslik={kabuk.tazelik.metin}
                >
                  {kabuk.tazelik.kisa}
                </Cip>
              </span>
              <span className="yan-satir-alt">
                son tahmin {damga(kabuk.son_tahmin)}
              </span>
            </div>
          </div>
        )}
        {/* §9.1: veri gelmeden panelin yeri KORUNUR, yoksa kenar cubugu
            veri gelince zipliyordu. */}
        {!kabuk && !kabukHata && (
          <div className="yan-iskelet">
            <div className="iskelet" style={{ height: 126 }} />
          </div>
        )}
        {/* §9.5: hata muted bir not degil, HATA dilinde gosterilir. */}
        {kabukHata && (
          <div className="yan-hata">
            Kenar çubuğu verisi alınamadı.
            <button
              type="button"
              className="yan-mini-btn"
              onClick={() => window.location.reload()}
            >
              Yeniden dene
            </button>
          </div>
        )}

        {/* Esnek bosluk ARTIK BURADA (§5.1 madde 3'un yeri degisti — bkz.
            yukaridaki KONUM gerekcesi): olculer nav'a yapisik kalir,
            yalnizca hesap blogu dibe iner. */}
        <div className="yan-bosluk" />

        {/* NOT: burada bir donem ikinci bir gri metin blogu daha vardi
            ("Kanit defteri kagit olcekte tutulur; kisa donem sonuclari tek
            basina karar metrigi degildir"). KALDIRILDI — silinmedi, ZATEN
            bulundugu yerde duruyor: ayni sav Kuponlarim'in K/Z grafiginin
            altinda tam haliyle yaziyor ("Kisa donem ROI tek basina karar
            degildir — canliya gecis ornekleme, CLV ve log-loss kapilarina
            baglidir") ve Ozet'in kapi blogu ayni seyi sayilarla soyluyor.
            Metodoloji serhi DEFTERIN yaninda anlamli; sekiz sayfanin
            HEPSINDE tekrarlanmasi sorumlu kullanim notunu da boguyordu. */}
        {/* SORUMLU KULLANIM NOTU DA KALDIRILDI — HAKAN KARARI (2026-08-14).
            "İstatistiksel tahmin aracıdır; kazanç garantisi yoktur.
            Sorumluluk kullanıcıya aittir." burada duruyordu ve v1'de
            (app.py:1194) HALA duruyor.

            BU BILINCLI BIR SPEK SAPMASIDIR, unutulmus bir madde degil:
            DESIGN.md §5.1 anatomi 7 + §5.3 + §13 ("sidebar altinda SABIT
            kalir") notu sart kosar ve 72px rail'in olcumle reddedilme
            gerekcelerinden biri de "§13'un sabit istedigi not kelime
            kelime tasiyor" idi — o gerekce artik YALNIZ kasa degerinin
            kirpilmasina dayanir, rail karari degismez.

            KARARIN DAYANAGI: panel tek kullanicilidir (Hakan), VPN+TLS
            duvarinin arkasindadir ve disariya acilmaz; uyari yazarin
            KENDISINE hitap ediyordu. Panel bir gun baskasina gosterilirse
            ya da disari acilirsa BU NOT GERI KONUR — DESIGN.md hala onu
            sart kosuyor ve spek Hakan'in onayli belgesidir, tek tarafli
            degistirilmedi. */}

        {/* KULLANICI BLOGU — kenar cubugunun KENDI footer alani (§4.1).
            v2'de bir donem sayfanin ustunde ayri bir serit vardi; §4.1
            iskeletinde boyle bir serit YOK ("Sabit Sidebar | Sayfa basligi
            / durum | icerik") ve serit §6'nin baslik satirini asagi
            itiyordu. v1 de bu bilgiyi kenar cubugunda tasir. */}
        <div className="yan-kullanici">
          <div className="yan-kim" title={`${kimlik.email} · ${kimlik.role}`}>
            <span className="yan-eposta">{kimlik.email}</span>
            <span className="yan-rol">{kimlik.role}</span>
          </div>
          <div className="yan-btn-sira">
            <button type="button" className="yan-mini-btn" onClick={cikis}>
              Oturumu kapat
            </button>
            {/* "v1 paneli" baglantisi 2026-09-02'de KALDIRILDI (v1 kapatma
                turu 1. faz): Caddy gunlukleri son gercek v1 istegini
                2026-08-18'de gosterdi, mutasyonlarin tamami v2'de
                (panel_api.MUTASYON_KUNYE 8/8). v1 2. fazda canlidan
                kaldirilir; kod 4. faza kadar git'te durur. */}
          </div>
        </div>
      </nav>

      <div className="icerik">
        <div className="sayfa">
          {/* `ufukGun` KABUKTAN gecer (coupon.MAX_HORIZON_DAYS): Kupon
              Öner'in VARSAYILAN tarih penceresi rutinin ufkuyla ayni olsun
              diye. Kabuk henuz gelmediyse prop undefined kalir ve sayfa
              "Tümü" ile acilir — yanlis bir varsayilan gostermektense
              sinirsiz gostermek yeglenir (uydurma yok). */}
          {sayfa === "ozet" ? <Ozet />
            : sayfa === "guc" ? <Guc />
            : sayfa === "veri" ? <Veri kabukTazele={kabukTazele} />
            : sayfa === "kupon" ? <KuponOner ufukGun={kabuk?.kupon_ufku_gun}
                                             kabukTazele={kabukTazele} />
            : sayfa === "kuponlar" ? <Kuponlar ufukGun={kabuk?.kupon_ufku_gun}
                                               kabukTazele={kabukTazele} />
            : sayfa === "butce" ? <Butce />
            : sayfa === "deger" ? <Deger ufukGun={kabuk?.kupon_ufku_gun} />
            : sayfa === "sonuclar" ? <Sonuclar />
            : sayfa === "tahminler" ? <Tahminler />
            : <Ozet />}
        </div>
      </div>
    </div>
  );
}


/** Kasa satiri — v2'nin ILK yazim yuzeyi (gecis 2a).
 *
 * kasa_salt_okur ROLDEN gelir: viewer'a duzenleyici CIZILMEZ (cizilseydi
 * kaydete basinca 403 yerdi). Sunucudaki kural reddi (cooldown, yetki)
 * 4xx + acik mesajla doner ve OLDUGU GIBI gosterilir — yutulmaz.
 *
 * SATIRIN KENDISI DUGMEDIR (§5.3 "kartlar etkilesimliyse hover/focus"):
 * "Degistir" ayri bir satira inen mini butondu ve tek basina 38px
 * harciyordu. Ikon ailesine kalem GLIFI EKLENMEDI — yollar v1'in
 * `_ICON_PATHS`'inden birebir gelir ve tek gorsel icin aile bozulmaz;
 * bunun yerine eylem SOZCUKLE durur ("Değiştir", hover'da cyan).
 * `aria-label` burada bilincli olarak icerigi EZER: ekran okuyucuda
 * "Kasa 10.000 ₺ — değiştir" tek anlamli bir ad, nav ogelerindeki
 * (hepsi ayni adi soyleyen) hatanin tersi.
 */
function KasaSatiri({
  kabuk,
  setKabuk,
}: {
  kabuk: Kabuk;
  setKabuk: (k: Kabuk) => void;
}) {
  const [duzenle, setDuzenle] = useState(false);
  const [deger, setDeger] = useState("");
  const [hata, setHata] = useState<string | null>(null);
  const [kaydediyor, setKaydediyor] = useState(false);

  const kaydet = () => {
    const sayi = Number(deger.replace(",", "."));
    if (!Number.isFinite(sayi) || sayi < 0) {
      setHata("Geçerli bir tutar girin.");
      return;
    }
    setKaydediyor(true);
    setHata(null);
    api
      .kasaYaz(sayi)
      .then((y) => {
        setKabuk({ ...kabuk, kasa: y.kasa });
        setDuzenle(false);
      })
      .catch((e: unknown) =>
        setHata(e instanceof ApiHata ? e.detay : String(e)),
      )
      .finally(() => setKaydediyor(false));
  };

  if (!duzenle)
    return kabuk.kasa_salt_okur ? (
      <div className="yan-satir yan-kasa">
        <span className="yan-satir-ikon">
          <Ikon ad="kasa" boyut={15} />
        </span>
        <span className="yan-kasa-ad">Kasa</span>
        <span className="yan-kasa-deger">{tl(kabuk.kasa)}</span>
        <span className="yan-satir-alt">
          görüntüleyici rolü — değiştiremezsiniz
        </span>
      </div>
    ) : (
      <button
        type="button"
        className="yan-satir yan-kasa yan-satir-btn"
        aria-label={`Kasa ${tl(kabuk.kasa)} — değiştir`}
        onClick={() => {
          setDeger(kabuk.kasa == null ? "" : String(kabuk.kasa));
          setHata(null);
          setDuzenle(true);
        }}
      >
        <span className="yan-satir-ikon">
          <Ikon ad="kasa" boyut={15} />
        </span>
        <span className="yan-kasa-ad">Kasa</span>
        <span className="yan-satir-eylem" aria-hidden="true">
          Değiştir
        </span>
        <span className="yan-kasa-deger">{tl(kabuk.kasa)}</span>
      </button>
    );

  return (
    <div className="yan-satir-form">
      <label className="yan-form-ad" htmlFor="kasa-tutar">
        Kasa tutarı (₺)
      </label>
      <input
        id="kasa-tutar"
        className="yan-input"
        type="number"
        min={0}
        step={100}
        value={deger}
        onChange={(e) => setDeger(e.target.value)}
        autoFocus
      />
      <div className="yan-btn-sira">
        <button
          type="button"
          className="yan-mini-btn birincil"
          onClick={kaydet}
          disabled={kaydediyor}
        >
          {kaydediyor ? "…" : "Kaydet"}
        </button>
        <button
          type="button"
          className="yan-mini-btn"
          onClick={() => {
            setDuzenle(false);
            setHata(null);
          }}
        >
          Vazgeç
        </button>
      </div>
      {hata && <div className="yan-not hata-metin">{hata}</div>}
    </div>
  );
}
