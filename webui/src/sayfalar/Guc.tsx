import { useEffect, useState } from "react";
import { api, ApiHata, type GucTakim, type GucYaniti, type Lig } from "../api";
import Arma, { LigArma, useArmaTablo } from "../bilesenler/Arma";
import {
  Bant, BosDurum, Cip, DSatir, Kart, Kpi, KpiIzgara, Not, SayfaBasligi,
  Yukleniyor,
} from "../bilesenler/Ui";
import { DASH, damga, num, signed } from "../fmt";
import { adresOku, adresYaz } from "../yonlendirme";

// Grafik kutuphanesi YOK, elle SVG: dort grafik de basit geometri, CSP dis
// kaynagi zaten yasakliyor ve npm eklemek OSV kapisi + hash kilidi + Node
// zinciri maliyeti getirir. API cizime hazir veri gonderiyor.

const G = { w: 640, h: 420, sol: 52, sag: 16, ust: 16, alt: 44 };

/** §9.5: "Teknik ayrinti ve stack trace arayuzde gosterilmez."
 *
 * Eskiden `String(e)` yaziliyordu ve ag koptugunda ekrana ham
 * "TypeError: Failed to fetch" dusuyordu. ApiHata sunucunun KENDI acik
 * mesajini tasir (kural reddi/yetki gibi) — o aynen gosterilir; digerinde
 * tek cumlelik dostane karsilik verilir. Emsal: Deger.tsx.
 */
function hataMetni(e: unknown): string {
  return e instanceof ApiHata
    ? e.detay
    : "Veri alınamadı — sunucuya ulaşılamıyor.";
}

export default function Guc() {
  const ilk = adresOku();
  const [ligler, setLigler] = useState<Lig[] | null>(null);
  const [lig, setLig] = useState<string | null>((ilk.lig as string) ?? null);
  const [veri, setVeri] = useState<GucYaniti | null>(null);
  const [takim, setTakim] = useState<string | null>(
    (ilk.takim as string) ?? null,
  );
  const [hata, setHata] = useState<string | null>(null);
  // §9.5 "yeniden dene aksiyonu": sayac degisince iki cekim de bastan kosar.
  const [deneme, setDeneme] = useState(0);

  useEffect(() => {
    api
      .gucLigler()
      .then(setLigler)
      .catch((e: unknown) => setHata(hataMetni(e)));
  }, [deneme]);

  useEffect(() => {
    if (!ligler || ligler.length === 0) return;
    if (!lig || !ligler.some((l) => l.kod === lig)) setLig(ligler[0].kod);
  }, [ligler, lig]);

  useEffect(() => {
    if (!lig) return;
    // Lig degisiminde veri BILEREK bosaltilir: eski ligin takimlarini yeni
    // lig cipi secili haldeyken gostermek Tahminler turunda olculen
    // "capraz-lig gorunum" hatasinin aynisi olurdu. Bosluk duz metinle
    // degil ISKELETLE doldurulur (§9.1), boylece duzen ziplamaz.
    setVeri(null);
    let iptal = false;
    api
      .guc(lig)
      .then((d) => {
        if (iptal) return;
        setVeri(d);
        setHata(null);
        // Adresteki takim bu ligde degilse BIRINCIYE dus (lig degisince
        // eski ligin takimi asili kalmasin).
        setTakim((eski) =>
          d.takimlar.some((t) => t.takim === eski)
            ? eski
            : (d.takimlar[0]?.takim ?? null),
        );
      })
      .catch((e: unknown) => {
        if (!iptal) setHata(hataMetni(e));
      });
    return () => {
      iptal = true;
    };
  }, [lig, deneme]);

  useEffect(() => {
  // KORUMA: sayfa degistiginde bu sayfanin adres-yazma efekti bir kez daha
  // kosabiliyor ve GERI TUSUNUN geri getirdigi adresin uzerine kendi slug'ini
  // damgaliyordu — kullanici geri bastiginda ayni sayfada kaliyordu
  // (2026-08-11'de tarayicida olculdu). Bir sayfa, aktif sayfa KENDISI
  // degilse adrese hic dokunmaz.
    if (adresOku().sayfa !== "guc") return;
    adresYaz({ sayfa: "guc", lig, takim }, true);
  }, [lig, takim]);

  // Secim VERIDEN turetilir (ayri durum tutulsa lig degisiminde capraz-lig
  // takim kalirdi — Tahminler turunun dersi).
  const secili: GucTakim | null =
    veri?.takimlar.find((t) => t.takim === takim) ?? veri?.takimlar[0] ?? null;

  /* Sezon etiketi KADRONUN KAYNAGINI soyler. "18 takım" iki halde de
     yazilir ama ayni seyi anlatmaz: sezon ortasinda o sezonun oynamis
     takimlaridir, sezon SINIRINDA ise henuz oynamamis yeni kadrodur
     (panel.current_squad). Kaynak yazilmazsa kullanici gecen sezonun
     ligine bakiyor olabilecegini goremez — Super Lig'de tam bu oldu. */
  const sezon =
    veri?.kadro_kaynak === "fikstur"
      ? "yaklaşan fikstürden"
      : veri?.sezon
        ? `${veri.sezon.slice(0, 2)}-${veri.sezon.slice(2)} sezonu`
        : null;
  /* Takim detayi kartinin alt satiri: orada "yaklasan fiksturden" YANLIS
     okunurdu (o satir takimin hangi sezonun verisiyle ozetlendigini
     soyler), o yuzden hep sezon kodu kalir. */
  const veriSezonu = veri?.sezon
    ? `${veri.sezon.slice(0, 2)}-${veri.sezon.slice(2)} sezonu`
    : null;

  return (
    <>
      {/* §8.7 Yapi 1: "Baslik + model tarihi" — durum cipi SAG USTTE (§6).
          RENK SECIMI: cip YESIL DEGIL gri. Yesil §7.5'te "Guncel" demektir
          ve haritanin guncelligini olcebilecek bir esik API'den GELMIYOR
          (oran tazeliginin MAX_ODDS_AGE_H'si burada gecersiz — ratingler
          oran degil SONUC akisiyla yaslanir). Esigi arayuzde uydurmak
          projenin "kapi sabiti tek kaynaktan" disiplinini kirardi; durust
          bicim tarihi SOYLEMEKTIR, guncellik IDDIA ETMEK degil.
          Model etiketi tooltip'te durur — baslikta yer kaplamadan gorunur. */}
      <SayfaBasligi
        baslik="Takım Güç Haritası"
        alt="Zaman ağırlıklı Dixon-Coles hücum ve savunma dereceleri"
        sag={
          veri && (
            <Cip
              tur={veri.model_damga ? "muted" : "warn"}
              baslik={`Model: ${veri.model}`}
            >
              {veri.model_damga
                ? `Son sonuç ${damga(veri.model_damga, false)}`
                : "Geçmiş veri yok"}
            </Cip>
          )
        }
      />

      {hata && (
        <Bant tur="hata">
          {hata}{" "}
          <button
            className="btn btn-ikincil"
            onClick={() => {
              setHata(null);
              setDeneme((d) => d + 1);
            }}
          >
            Yeniden dene
          </button>
        </Bant>
      )}

      {ligler && ligler.length === 0 && (
        // §9.2: neden bos oldugu ve SONRAKI ADIM yazili, ikonlu kompakt kart
        // (v1'in `empty_state(..., "veri")` metinleri birebir).
        <BosDurum
          ikon="veri"
          baslik="Model için veri yok"
          detay="Önce fetch-history ile geçmiş maçları indirin."
        />
      )}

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
                setTakim(null);
              }}
            >
              {l.ad}
            </button>
          ))}
        </div>
      )}

      {/* §9.1: "Nihai bilesenin boyutunu koruyan skeleton... Grafik karti
          bos beyaz alan birakmaz." Boylar gercek bilesenlerin olcusune
          yakin secildi ki veri gelince duzen ziplamasin. */}
      {!veri && !hata && ligler?.length !== 0 && (
        <>
          <KpiIzgara>
            <Yukleniyor boy={92} />
            <Yukleniyor boy={92} />
            <Yukleniyor boy={92} />
            <Yukleniyor boy={92} />
          </KpiIzgara>
          <div className="guc-govde">
            <Yukleniyor boy={460} />
            <Yukleniyor boy={300} />
          </div>
        </>
      )}

      {veri && (
        <>
          {/* §7.2: KPI kartinin ilk alani IKON. Adlar v1 ile AYNI
              (app.py scoreboard icons=[takimlar, deger, kalkan, veri]) —
              ayni rol iki panelde ayni ikonu almazsa "ayni urun" hissi
              kirilir. */}
          <KpiIzgara>
            <Kpi
              etiket="Takım sayısı"
              ikon="takimlar"
              deger={String(veri.ozet.takim_sayisi)}
              alt={sezon}
            />
            <Kpi
              etiket="Lig gol ort."
              ikon="deger"
              deger={num(veri.ozet.gol_ort, 2)}
              alt="maç başına"
            />
            <Kpi
              etiket="Ev avantajı"
              ikon="kalkan"
              deger={signed(veri.ozet.ev_avantaji, 3)}
              alt="gol ölçeğinde log-etki"
              tur={(veri.ozet.ev_avantaji ?? 0) > 0 ? "pozitif" : undefined}
            />
            <Kpi
              etiket="Eğitim maçı"
              ikon="veri"
              deger={num(veri.ozet.egitim_maci, 0)}
              alt="zaman ağırlıklı fit"
            />
          </KpiIzgara>

          {/* §8.7 Yapi 4-5: "Sol 9 kolon: guc scatter'i / Sag 3 kolon: takim
              detayi ve guc profili". Iki kart bir donem ALT ALTA akiyordu;
              9/3.5 izgara `.guc-govde` ile kuruldu (emsali `.deger-govde`)
              ve 1279px altinda tek kolona duser. Sag kolon TEK bir sarmal
              olmak zorunda: iki `<section>` dogrudan izgara cocugu olsaydi
              ikisi AYRI kolonlara dagilirdi. */}
          <div className="guc-govde">
            <Kart
              baslik="Hücum ve savunma güç haritası"
              sag={
                <Cip tur="muted" nokta={false} kucuk>
                  {veri.takimlar.length} takım
                </Cip>
              }
            >
              <Harita
                takimlar={veri.takimlar}
                lig={veri.lig}
                secili={secili}
                sec={(t) => setTakim(t)}
              />
              {/* §10: "Grafik bilgisi yalniz renk ile aktarilmaz; legend,
                  tooltip ve metinsel ozet bulunur." Tooltip (nokta <title>)
                  ve ozet not zaten vardi, LEGEND eksikti. */}
              <div className="legend">
                {/* Efsane ÇİZİLENİ anlatmalı: noktalar armaya döndüğü için
                    "● Takım" artık yanlış okunurdu. Cyan nokta bugün
                    yalnızca ARMASI OLMAYAN takımı gösteriyor (uydurma arma
                    yok, §12) ve efsane bunu açıkça söyler. */}
                <span className="oge">
                  <span className="im arma" aria-hidden="true" />
                  Takım (arması)
                </span>
                <span className="oge">
                  <span className="im" aria-hidden="true" />
                  Arması olmayan takım
                </span>
                <span className="oge">
                  <span className="im halka" aria-hidden="true" />
                  Seçili takım
                </span>
                <span className="oge">
                  <span className="im cizgi" aria-hidden="true" />0 = lig
                  ortalaması
                </span>
              </div>
              <Not>
                Kesikli çizgiler lig ortalamasıdır (0 noktası). Sağ üst
                çeyrek: hem çok gol atan hem az yiyen takımlar. Sol alt: her
                iki tarafta da zayıf. Nokta etiketleri lig içinde çakışmasız
                kısaltmadır — tam ad noktanın üzerine gelince görünür.
                Noktaya tıklayarak ya da sağdaki listeden takım seç.
              </Not>
            </Kart>

            <div>
              {secili && veri && (
                <>
                  <TakimDetay
                    t={secili}
                    lig={veri.lig}
                    sezon={veriSezonu}
                    toplam={veri.takimlar.length}
                    takimlar={veri.takimlar}
                    sec={(t) => setTakim(t)}
                  />
                  <GucProfili t={secili} ligXg={veri.lig_xg_ort} />
                </>
              )}
            </div>
          </div>
        </>
      )}
    </>
  );
}

function Harita({
  takimlar,
  lig,
  secili,
  sec,
}: {
  takimlar: GucTakim[];
  lig: string;
  secili: GucTakim | null;
  sec: (t: string) => void;
}) {
  const armaTablo = useArmaTablo();
  /* ARMA BOYU TAKIM SAYISINA GÖRE (viewBox birimi; çizim alanı 572×360).
     ÖLÇÜLDÜ (gerçek ratingler, en yakın komşu mesafesi): 20 takımlı E0'da
     medyan 23,7 / en yakın 6,7 — 22 birimlik armada 20 takımın 8'i
     komşusuyla çakışıyordu. Kalabalık ligde arma küçülür, 9 takımlı B1'de
     büyük kalır. Çakışma SIFIRLANAMAZ (iki takım gerçekten aynı güçte
     olabilir); amaç onu istisna tutmak, gizlemek değil — nokta konumu
     VERİDİR, estetiğe kaydırılmaz. */
  const boy = takimlar.length <= 12 ? 26 : takimlar.length <= 16 ? 23 : 20;
  const xs = takimlar.map((t) => t.hucum ?? 0);
  const ys = takimlar.map((t) => t.savunma ?? 0);
  // Dejenere aralik korumasi (tek takim / ozdes rating): bolme sifira
  // dusmesin, nokta ortaya otursun.
  const xmin = Math.min(...xs);
  const xmax = Math.max(...xs);
  const ymin = Math.min(...ys);
  const ymax = Math.max(...ys);
  const dx = (xmax - xmin || 1) * 0.12;
  const dy = (ymax - ymin || 1) * 0.12;
  const px = (v: number) =>
    G.sol +
    ((v - (xmin - dx)) / (xmax + dx - (xmin - dx) || 1)) *
      (G.w - G.sol - G.sag);
  const py = (v: number) =>
    G.h -
    G.alt -
    ((v - (ymin - dy)) / (ymax + dy - (ymin - dy) || 1)) *
      (G.h - G.ust - G.alt);

  // §8.7: "Dort quadrant metni dusuk vurgu ile koselerde yer alir."
  // Metinler v1 ile BIREBIR (app.py::_quad). Yargi degil eksen okumasidir:
  // yukari = savunma gucu, saga = hucum gucu. Konum veri ucundan degil
  // CIZIM ALANI kosesinden alinir — dejenere aralikta metin cerceve
  // disina tasmasin.
  const q = [
    { x: G.sol + 10, y: G.ust + 13, hiza: "start", t: "SAVUNMA GÜÇLÜ" },
    { x: G.w - G.sag - 10, y: G.ust + 13, hiza: "end", t: "ELİT DENGE" },
    { x: G.sol + 10, y: G.h - G.alt - 10, hiza: "start", t: "GELİŞİM ALANI" },
    { x: G.w - G.sag - 10, y: G.h - G.alt - 10, hiza: "end", t: "HÜCUM GÜÇLÜ" },
  ] as const;

  return (
    <div className="grafik-sar">
      <svg
        viewBox={`0 0 ${G.w} ${G.h}`}
        className="grafik grafik-genis"
        role="img"
        aria-label="Hücum gücüne karşı savunma gücü dağılım grafiği"
      >
        {/* sifir cizgileri: lig ortalamasi ekseni. §7.9 "Sifir cizgisi ve
            karar esikleri diger grid cizgilerinden ayrilir" — sayfanin
            anlamca en onemli cizgisi eksenden SONUK olamaz; guclendirme
            `.eksen-orta` ile gelir, o kural eklenmezse `.eksen-sifir`
            mevcut gorunumu korur (cizgi kaybolmaz). */}
        {xmin < 0 && xmax > 0 && (
          <line
            x1={px(0)}
            y1={G.ust}
            x2={px(0)}
            y2={G.h - G.alt}
            className="eksen-sifir eksen-orta"
          />
        )}
        {ymin < 0 && ymax > 0 && (
          <line
            x1={G.sol}
            y1={py(0)}
            x2={G.w - G.sag}
            y2={py(0)}
            className="eksen-sifir eksen-orta"
          />
        )}
        <line
          x1={G.sol}
          y1={G.h - G.alt}
          x2={G.w - G.sag}
          y2={G.h - G.alt}
          className="eksen"
        />
        <line
          x1={G.sol}
          y1={G.ust}
          x2={G.sol}
          y2={G.h - G.alt}
          className="eksen"
        />
        {q.map((k) => (
          <text
            key={k.t}
            x={k.x}
            y={k.y}
            className="quad"
            textAnchor={k.hiza}
          >
            {k.t}
          </text>
        ))}
        <text x={G.w - G.sag} y={G.h - 14} className="eksen-yazi" textAnchor="end">
          Hücum gücü →
        </text>
        <text
          x={G.sol - 8}
          y={G.ust + 4}
          className="eksen-yazi"
          textAnchor="end"
          transform={`rotate(-90 ${G.sol - 8} ${G.ust + 4})`}
        >
          Savunma gücü →
        </text>

        {/* SEÇİLİ EN SONA: SVG'de boyama sırası z-eksenidir. Armalar
            komşularıyla çakışabildiği için (ölçüldü) seçili takım en üstte
            çizilmezse kendi halkası bir başkasının logosunun ALTINDA
            kalabilirdi. */}
        {[...takimlar]
          .sort((a, b) =>
            Number(secili?.takim === a.takim) - Number(secili?.takim === b.takim),
          )
          .map((t) => {
          const x = px(t.hucum ?? 0);
          const y = py(t.savunma ?? 0);
          const bu = secili?.takim === t.takim;
          const dosya = armaTablo?.takimlar?.[lig]?.[t.takim];
          const yari = boy / 2;
          // Etiket armanın dışında kalmalı; yarıçap sabit değil, boyla büyür.
          const etiketY = t.etiket_altta ? yari + 11 : -(yari + 4);
          return (
            <g key={t.takim} className={"nokta-g" + (bu ? " secili" : "")}>
              {/* ARMA varsa logo, YOKSA cyan nokta. Uydurma arma YOK
                  (DESIGN.md §12 + Arma.tsx ilkesi: yanlış arma göstermek
                  armasız bırakmaktan kötüdür) ve harf avatarı da
                  KULLANILMAZ — haritada 20 takımın yanına iki harflik
                  rozet koymak, zaten çakışma sınırındaki alanı ikinci bir
                  metin katmanıyla doldururdu; kısa etiket bu işi görüyor.
                  §12: logo doğrudan koyu yüzeye oturur, altına karo/zemin
                  konmaz (PNG'ler koyu tema varyantı). */}
              {dosya ? (
                <image
                  className="nokta-arma"
                  href={`${armaTablo?.taban ?? "/api/arma"}/takimlar/${dosya}.png`}
                  x={x - yari}
                  y={y - yari}
                  width={boy}
                  height={boy}
                  preserveAspectRatio="xMidYMid meet"
                />
              ) : (
                /* §8.7: "Noktalar cyan; secili takim YESIL DIS HALKA alir."
                   Nokta bir donem secilince yesile BOYANIYORDU, yani cyan
                   olmaktan cikiyordu. */
                <circle cx={x} cy={y} r={bu ? 7 : 5.5} className="nokta" />
              )}
              {/* Halka v1'in `mark_point(strokeWidth=2.2)` karşılığı; armalı
                  noktada logoyu ÇEVRELER, armasızda eski yarıçapta kalır. */}
              {bu && (
                <circle
                  cx={x}
                  cy={y}
                  r={dosya ? yari + 3 : 11}
                  className="nokta-halka"
                />
              )}
              <text
                x={x}
                y={y + etiketY}
                className={"nokta-etiket" + (bu ? " secili" : "")}
                textAnchor="middle"
              >
                {t.kisa}
              </text>
              {/* Dokunma/tiklama hedefi: gorunur isaretten BUYUK, seffaf.
                  Ayrica gercek <title> ile tam ad erisilebilir agacta.
                  DAR EKRAN NOTU: SVG viewBox ile olceklendigi icin bu hedef
                  375px'te 44px tabanin altina iner — o yuzden secimin TEK
                  yolu harita degildir, detay kartinda ayrica liste var. */}
              <circle
                cx={x}
                cy={y}
                r={Math.max(16, yari + 4)}
                className="nokta-hedef"
                onClick={() => sec(t.takim)}
                role="button"
                tabIndex={0}
                aria-label={`${t.takim} — sıra ${t.sira}`}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") sec(t.takim);
                }}
              >
                <title>{t.takim}</title>
              </circle>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

const FORM_AD: Record<string, string> = { w: "G", d: "B", l: "M" };

/** Takim detayi (§8.7: "ham guc, sira, xG/xGA ve son 5 form").
 *
 * v1'de sag kolon IKI karttir (Takim detayi + Guc profili); v2'de tek kart
 * ve `.detay-izgara` ile ciziliyordu — o izgaranin UC acik track'i var ve
 * iki cocukla kullaninca saginda ~%35'lik BOS kolon kaliyordu (§7.1
 * "Icerigi olmayan kart yalniz dekorasyon icin kullanilmaz"). Ayrica 3
 * kolonluk dar sag serit icinde ic-izgara zaten sigmaz: bloklar alt alta.
 */
function TakimDetay({
  t,
  lig,
  sezon,
  toplam,
  takimlar,
  sec,
}: {
  t: GucTakim;
  lig: string;
  sezon: string | null;
  toplam: number;
  takimlar: GucTakim[];
  sec: (t: string) => void;
}) {
  const xgVar = t.xg != null && t.xg_mac > 0;
  return (
    <Kart
      baslik="Takım detayı"
      // §7.5 tablosu: "Secili / Acik / Aktif -> CYAN". v1 bu cipi yesil
      // yaziyordu; yesil orada "Guncel/Kazandi" demek ve secim durumu
      // degildir. Grafikteki YESIL halka ayri bir madde (§8.7) — cip
      // rengi onu izlemez.
      sag={
        <Cip tur="info" nokta={false} kucuk>
          Seçili takım
        </Cip>
      }
    >
      {/* §10 "Minimum dokunma hedefi 44x44px" + klavye erisimi: secimin TEK
          yolu SVG noktasi olamaz (dar ekranda hedef ~16px'e iner ve klavye
          kullanicisi butun noktalari tek tek gezer). v1'in
          `st.selectbox("Takım", ...)` kontrolunun karsiligi — yeni veri
          degil, ayni listenin ikinci sunumu. */}
      <div className="form-satir" style={{ marginTop: 0 }}>
        <select
          aria-label="Takım seç"
          value={t.takim}
          onChange={(e) => sec(e.target.value)}
        >
          {takimlar.map((x) => (
            <option key={x.takim} value={x.takim}>
              {x.sira}. {x.takim}
            </option>
          ))}
        </select>
      </div>

      {/* §12: "takim karti 26px" arma; lig armasi 18px. BULANIK ESLEME YOK
          (Arma.tsx): eslesmeyen takim bas harfe duser. */}
      <div className="takim-bas">
        <Arma takim={t.takim} lig={lig} boyut={26} />
        <strong>{t.takim}</strong>
      </div>
      <div className="lg takim-alt">
        <LigArma lig={lig} boyut={18} />
        {sezon && <span className="muted">{sezon}</span>}
      </div>

      <DSatir
        ad="Hücum gücü"
        deger={signed(t.hucum)}
        tur={
          t.hucum == null ? undefined : t.hucum > 0 ? "pozitif" : "negatif"
        }
      />
      <DSatir
        ad="Savunma gücü"
        deger={signed(t.savunma)}
        tur={
          t.savunma == null ? undefined : t.savunma > 0 ? "pozitif" : "negatif"
        }
      />
      <DSatir ad="Hücum sırası" deger={`${t.sira}. / ${toplam}`} />
      {/* xG YOKSA sifir yazilmaz (§9.4): 0 xG "hic sut atmadi" demek olurdu,
          veri yoklugu degil — tek satirda DASH ile bildirilir. */}
      {xgVar ? (
        <>
          <DSatir ad="Beklenen gol (xG)" deger={num(t.xg, 2)} />
          <DSatir ad="Beklenen gol yeme (xGA)" deger={num(t.xga, 2)} />
          <DSatir ad="xG örneklemi" deger={`${t.xg_mac} maç`} />
        </>
      ) : (
        <DSatir ad="Beklenen gol (xG)" deger={DASH} />
      )}
      <div className="d-satir">
        <span className="etiket">Son 5 maç</span>
        {t.form.length ? (
          <span className="form-seri">
            {t.form.map((f, i) => (
              <span key={i} className={"fb fb-" + f} title={FORM_AD[f]}>
                {FORM_AD[f] ?? "?"}
              </span>
            ))}
          </span>
        ) : (
          <span className="deger mono">{DASH}</span>
        )}
      </div>
    </Kart>
  );
}

/** Guc profili (§8.7: "ayni sifir noktasina gore karsilastirmali bar").
 *
 * Sifir ekseninin NE OLDUGU bir donem hicbir yerde yazmiyordu; v1 bunu
 * kart basliginin saginda cip olarak soyluyor.
 */
function GucProfili({ t, ligXg }: { t: GucTakim; ligXg: number | null }) {
  // Guc profili: lig ortalamasina GORE fark. xG yoksa alanlar None gelir ve
  // profil iki barla cizilir — 0 ile DOLDURULMAZ (0 xG "hic sut atmadi"
  // demek olurdu, veri yoklugu degil).
  const barlar: { ad: string; deger: number | null }[] = [
    { ad: "Hücum (model)", deger: t.hucum },
    { ad: "Savunma (model)", deger: t.savunma },
  ];
  if (t.xg != null && ligXg != null) {
    barlar.push({ ad: "xG farkı", deger: t.xg - ligXg });
    if (t.xga != null) barlar.push({ ad: "xGA farkı", deger: ligXg - t.xga });
  }
  const enb = Math.max(...barlar.map((b) => Math.abs(b.deger ?? 0)), 0.001);

  return (
    <Kart
      baslik="Güç profili"
      sag={
        <Cip tur="muted" nokta={false} kucuk>
          0 = lig ortalaması
        </Cip>
      }
    >
      <div className="bar-liste">
        {barlar.map((b) => (
          <div key={b.ad} className="bar-satir">
            <span className="etiket">{b.ad}</span>
            <div className="bar-yol">
              <div
                className={"bar-dolgu " + ((b.deger ?? 0) >= 0 ? "poz" : "neg")}
                style={{
                  width: `${(Math.abs(b.deger ?? 0) / enb) * 50}%`,
                  [((b.deger ?? 0) >= 0 ? "left" : "right") as string]: "50%",
                }}
              />
              <div className="bar-orta" />
            </div>
            <span className="deger mono">{signed(b.deger, 2)}</span>
          </div>
        ))}
      </div>
      {t.xg == null && (
        <Not>
          Bu ligde/sezonda xG verisi yok — profil iki ölçütle gösteriliyor.
        </Not>
      )}
    </Kart>
  );
}
