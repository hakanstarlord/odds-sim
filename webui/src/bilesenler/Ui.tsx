/** Ortak arayuz bilesenleri — DESIGN.md §14'un bilesen haritasi.
 *
 * NEDEN VAR: v2'nin sekiz sayfasi ayni gorsel dili KOPYALAYARAK kuruyordu
 * (her sayfa kendi `Kpi`sini, kendi baslik satirini, kendi bos durumunu
 * yaziyordu). Sonuc olculdu: ayni rol farkli sayfalarda farkli boyut,
 * farkli renk ve farkli sinif adiyla ciziliyordu — DESIGN.md §2 ilke 5
 * ("Gorsel tutarlilik sayfalar arasi korunur") ihlali ve kullanicinin
 * "bitmemis" dedigi hissin dogrudan kaynagi.
 *
 * KURAL: yeni bir kart turu yazmadan once buradakilerden compose edilip
 * edilemeyecegine bakilir (§14 son cumlesi).
 *
 * Bu dosya VERI URETMEZ; yalniz sunar. EV/Kelly/olasilik hesabi API'de
 * kalir (§16 "Frontend'de model/EV/Kelly hesabi cogaltmak" yasak deseni).
 */
import type { ReactNode } from "react";
import { adresYaz, type Slug } from "../yonlendirme";
import Ikon, { type IkonAdi } from "./Ikon";

/* ---------------------------------------------------------------- durum */

/** Durum cipi turleri — DESIGN.md §7.5 tablosu birebir.
 *
 * `cip` (filtre cipi, §7.4) ile AYRI bir bilesendir: biri kullanicinin
 * bastigi bir KONTROL, oteki sistemin soyledigi bir DURUM. v2'de bir
 * donem ikisi de `.cip` idi ve durum cipleri tiklanabilir gorunuyordu.
 */
export type DurumTuru = "ok" | "info" | "warn" | "bad" | "muted";

/** Sunucunun `tazelik.cip` kodu -> §7.5 durum cipi turu.
 *
 * TEK KAYNAK (2026-08-14). Bu esleme UC yerde ayri ayri yaziliydi (Ozet,
 * Tahminler, Deger) ve ZATEN AYRISMISTI: Ozet'inki `bad`i tanimiyordu ve
 * sessizce `muted`a dusuruyordu — yani ayni sunucu degeri iki sayfada
 * farkli renk verecekti. Kenar cubugu dorduncu tuketici olacakti.
 *
 * Bilinmeyen kod NOTR kalir, yesile DUSMEZ: §6 yesili "yalniz gercekten
 * guncel" durumlara ayirir; tanimadigimiz bir etikete yesil vermek onu
 * ihlal ederdi. */
export function cipTuru(kod: string): DurumTuru {
  return kod === "ok" ? "ok"
    : kod === "warn" ? "warn"
    : kod === "bad" ? "bad"
    : "muted";
}

export function Cip({
  tur = "muted",
  nokta = true,
  baslik,
  kucuk = false,
  children,
}: {
  tur?: DurumTuru;
  nokta?: boolean;
  baslik?: string;
  kucuk?: boolean;
  children: ReactNode;
}) {
  return (
    <span
      className={`durum-cip dc-${tur}${kucuk ? " dc-kucuk" : ""}`}
      title={baslik}
    >
      {/* §7.5: "Durum yalniz renkle verilmez; ikon veya metin zorunludur."
          Nokta renk TASIYICISIDIR, anlami metin verir. */}
      {nokta && <span className="dc-nokta" aria-hidden="true" />}
      {children}
    </span>
  );
}

/* --------------------------------------------------------- sayfa basligi */

/** Sayfa basligi + tek satir aciklama + sag ust durum/kontrol (§6).
 *
 * `hero` YALNIZ Ozet icindir (§4.1 "Ozet haricinde stadyum banner
 * kullanilmaz", §12 "Stadyum gorseli yalniz Ozet hero'da").
 */
export function SayfaBasligi({
  baslik,
  alt,
  sag,
  hero = false,
}: {
  baslik: string;
  alt?: ReactNode;
  sag?: ReactNode;
  hero?: boolean;
}) {
  const govde = (
    <div className="sayfa-bas">
      <div className="sayfa-bas-metin">
        <h1>{baslik}</h1>
        {alt && <p className="alt-baslik">{alt}</p>}
      </div>
      {sag && <div className="sayfa-bas-sag">{sag}</div>}
    </div>
  );
  return hero ? <div className="hero">{govde}</div> : govde;
}

/* ------------------------------------------------------------------ KPI */

/** KPI karti — §7.2.
 *
 * Alanlar: ikon / mikro etiket / ana deger / (delta, alt aciklama,
 * sparkline veya progress). Ayni satirda yukseklik esittir (izgara
 * `align-items: stretch`), ana deger 26-32px mono bold.
 */
export function Kpi({
  etiket,
  deger,
  ikon,
  alt,
  tur,
  oran,
  oranOk,
  spark,
}: {
  etiket: string;
  deger: ReactNode;
  ikon?: IkonAdi;
  alt?: ReactNode;
  /** Deger rengi. §7.2: "Ayni satirda gereksiz yere birden fazla vurgu
   *  rengi kullanilmaz" — cagri yeri bunu bilerek secer. */
  tur?: "pozitif" | "negatif" | "uyari";
  oran?: number | null;
  oranOk?: boolean;
  spark?: ReactNode;
}) {
  return (
    <div className={"kpi" + (tur ? ` kpi-${tur}` : "")}>
      {ikon && (
        <span className="kpi-ikon" aria-hidden="true">
          <Ikon ad={ikon} boyut={19} />
        </span>
      )}
      <div className="kpi-govde">
        <div className="kpi-etiket">{etiket}</div>
        <div className="kpi-deger">{deger}</div>
        {oran != null && (
          <div style={{ marginTop: 9 }}>
            <Pbar oran={oran} ok={oranOk} />
          </div>
        )}
        {spark}
        {alt && <div className="kpi-alt">{alt}</div>}
      </div>
    </div>
  );
}

export function KpiIzgara({ children }: { children: ReactNode }) {
  return <div className="kpi-izgara">{children}</div>;
}

/* ---------------------------------------------------------------- panel */

/** Standart panel (§7.1): surface zemin, 1px sinir, 12px radius,
 *  opsiyonel mono-uppercase baslik ve sag aksiyon. */
export function Kart({
  baslik,
  sag,
  sinif = "",
  children,
}: {
  baslik?: ReactNode;
  sag?: ReactNode;
  sinif?: string;
  children: ReactNode;
}) {
  return (
    <section className={"kart" + (sinif ? " " + sinif : "")}>
      {(baslik || sag) && (
        <div className="kart-baslik">
          {baslik ? <h2>{baslik}</h2> : <span />}
          {sag}
        </div>
      )}
      {children}
    </section>
  );
}

/** Panel ici kucuk aciklama — §8.6 "metodoloji notu 11-12px muted". */
export function Not({ children }: { children: ReactNode }) {
  return <div className="not">{children}</div>;
}

/** Bolum basligi + yanina KAPSAM notu (§7.1 mono uppercase).
 *
 * Not alani sessiz kirpmayi engeller: "8 uygun secim" yazip 4 kart
 * gostermek gorunmeyen adaylari kullanicidan saklamak olurdu (v1'de
 * ayni gerekce ile eklenmisti). */
export function BolumBasligi({
  children,
  not,
}: {
  children: ReactNode;
  not?: ReactNode;
}) {
  return (
    <div className="bolum-basligi">
      {children}
      {not && <span className="bolum-not">{not}</span>}
    </div>
  );
}

/* ------------------------------------------------------------- durumlar */

/** Bos durum — §9.2: neden bos oldugu ACIKLANIR, mumkunse sonraki aksiyon
 *  sunulur, buyuk dekoratif illustrasyon yerine kompakt marka ikonu. */
export function BosDurum({
  baslik,
  detay,
  ikon = "deger",
}: {
  baslik: string;
  detay?: ReactNode;
  ikon?: IkonAdi;
}) {
  return (
    <div className="bos">
      <span className="bos-ikon" aria-hidden="true">
        <Ikon ad={ikon} boyut={30} />
      </span>
      <div className="bos-baslik">{baslik}</div>
      {detay && <div className="bos-detay">{detay}</div>}
    </div>
  );
}

/** Yukleniyor — §9.1: "Nihai bilesenin boyutunu koruyan skeleton".
 *  Boy verilirse o yukseklikte iskelet cizilir, layout ziplamaz. */
export function Yukleniyor({ boy = 120 }: { boy?: number }) {
  return (
    <div className="iskelet" style={{ height: boy }} role="status"
         aria-label="Yükleniyor">
      <span className="gorunmez">Yükleniyor…</span>
    </div>
  );
}

/** Uyari/bilgi/hata bandi. `tur`:
 *  - `uyari` (varsayilan, turuncu): dikkat isteyen durum
 *  - `bilgi` (cyan): baglam bildirimi — UYARI DEGIL (§3.2: turuncu
 *    "bir sey ters gitti" okutur)
 *  - `ok` (yesil): yalniz DOGRULANMIS basari
 *  - `hata` (kirmizi): §9.5 — kullanici dostu mesaj, stack trace YOK
 */
export function Bant({
  tur = "uyari",
  children,
}: {
  tur?: "uyari" | "bilgi" | "ok" | "hata";
  children: ReactNode;
}) {
  return (
    <div className={`bant bant-${tur}`}>
      <span className="bant-ikon" aria-hidden="true">
        <Ikon ad={tur === "ok" ? "onay" : "uyari"} boyut={17} />
      </span>
      <span>{children}</span>
    </div>
  );
}

/* --------------------------------------------------------------- olcum */

/** Ilerleme cubugu — §7.7: 4-8px yukseklik, koyu track, cyan dolgu
 *  (esik gecildiyse yesil), yuzde metni barin ICINE SIKISTIRILMAZ,
 *  semantik aria-value* saglanir. */
export function Pbar({
  oran,
  etiket,
  ok = false,
}: {
  oran: number;
  etiket?: string | null;
  ok?: boolean;
}) {
  const v = Math.max(0, Math.min(1, Number.isFinite(oran) ? oran : 0));
  const yazi = etiket === null ? "" : (etiket ?? `${Math.round(v * 100)}%`);
  return (
    <div
      className="pbar"
      role="progressbar"
      aria-valuenow={Math.round(v * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <span className="pbar-yol">
        <span
          className={"pbar-dolgu" + (ok ? " ok" : "")}
          style={{ width: `${v * 100}%` }}
        />
      </span>
      {yazi !== "" && <span className="pbar-deger">{yazi}</span>}
    </div>
  );
}

/** Detay paneli satiri: sol etiket / sag mono deger. */
export function DSatir({
  ad,
  deger,
  tur,
}: {
  ad: ReactNode;
  deger: ReactNode;
  tur?: "pozitif" | "negatif" | "uyari";
}) {
  return (
    <div className="d-satir">
      <span className="etiket">{ad}</span>
      <span className={"deger mono" + (tur ? " " + tur : "")}>{deger}</span>
    </div>
  );
}

/* ---------------------------------------------------------- gezinme eki */

/** Tablo alti "Tumunu Goruntule ›" baglantisi.
 *
 * GERCEK `<a href>`'tir (orta tik / yeni sekme / baglanti kopyalama
 * calisir), ama sol tikta SPA icinde gezinir: tam sayfa yeniden yukleme
 * SPA'da butun veriyi yeniden cektirirdi. Slug tipi yonlendirme.ts'ten
 * gelir — sayfa adi degisirse DERLEME hatasi olur, sessiz olu baglanti
 * degil. */
export function TumunuGoruntule({
  sayfa,
  etiket = "Tümünü Görüntüle",
}: {
  sayfa: Slug;
  etiket?: string;
}) {
  return (
    <a
      className="tablo-daha"
      href={`?sayfa=${sayfa}`}
      onClick={(e) => {
        // Yeni sekme/pencere niyetlerine DOKUNMA (ctrl/cmd/shift/orta tik).
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
        e.preventDefault();
        adresYaz({ sayfa });
        // App.tsx adresi popstate ile dinler; pushState onu tetiklemez.
        window.dispatchEvent(new PopStateEvent("popstate"));
      }}
    >
      {etiket}
      <span className="ok" aria-hidden="true">
        ›
      </span>
    </a>
  );
}
