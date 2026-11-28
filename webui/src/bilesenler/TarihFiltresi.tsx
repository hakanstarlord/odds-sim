/** Tarih filtresi — hizli cipler + ozel aralik (DESIGN.md §7.4).
 *
 * Uc sayfada AYNI bilesen: Deger Analizi ve Kupon Oner'de MAC (kickoff)
 * ekseni, Kuponlarim'da KAYIT ekseni. Mantik `tarih.ts`te; burasi yalniz
 * sunum — sayi/gun hesabi iki yerde yapilmaz.
 *
 * §7.4 filtre cipi dilini kullanir (`.lig-secici > .cip`), yani lig
 * secicisiyle ayni gorunur; ozel aralik iki `<input type="date">`tir ve
 * girildigi an cipler dusup "Özel" durumu yazilir — hangi modun etkin
 * oldugu HER ZAMAN gorunur.
 *
 * TERS ARALIK sessizce duzeltilmez (swap yok): filtre uygulanmaz ve
 * sebebi yazilir (§9.4 "eksik/gecersiz deger uydurulmaz").
 */
import { aralikEtiketi, gecerliMi, HAZIR, OZEL,
         VARSAYILAN_KOD, type Aralik, type Kesit, type Yon } from "../tarih";

export default function TarihFiltresi({
  kesit,
  setKesit,
  yon,
  etiket,
  ad,
  aralik,
}: {
  kesit: Kesit;
  setKesit: (k: Kesit) => void;
  yon: Yon;
  /** Gorunur etiket — ekseni SOYLER ("Maç tarihi" / "Kayıt tarihi"):
   *  hangi tarihe bakildigi belirsiz kalirsa filtre yaniltir. */
  etiket: string;
  /** Kontrol grubunun erisilebilir adi (id catismasi olmasin diye ayri). */
  ad: string;
  /** ETKIN pencere — SAYFADAN gelir, burada HESAPLANMAZ (H7).
   *
   * Eskiden bu bilesen `etkinAralik`i kendisi cagiriyordu ve bu her
   * cizimde TAZE `new Date()` demekti; sayfa ise ayni pencereyi zamana
   * bagli OLMAYAN bir memo'da tutuyordu. Gece yarisini gecen oturumda
   * ikisi ayrisiyor ve AYNI EKRAN IKI FARKLI TARIH gosteriyordu. Tek
   * hesap + prop, ayrismayi yapisal olarak imkansiz kilar. */
  aralik: Aralik;
}) {
  const ozel = kesit.hazir === OZEL;
  const gecerli = gecerliMi(kesit);
  const ozet = aralikEtiketi(aralik);

  const gun = (alan: "bas" | "bit", deger: string) => {
    const y = { ...kesit, [alan]: deger };
    // Iki alan da bosalirsa hizli cip moduna DONULUR (kullanici filtreyi
    // temizlemis olur); aksi halde "ozel ama sinirsiz" gibi bir ara durum
    // kalir ve hicbir cip secili gorunmezdi.
    setKesit(y.bas || y.bit
      ? { ...y, hazir: OZEL }
      : { hazir: VARSAYILAN_KOD, bas: "", bit: "" });
  };

  return (
    <div className="tarih-filtre">
      <span className="etiket" id={`${ad}-etiket`}>{etiket}</span>
      <div className="lig-secici" role="group" aria-labelledby={`${ad}-etiket`}
           style={{ margin: 0 }}>
        {HAZIR[yon].map((h) => (
          <button
            key={h.kod}
            type="button"
            aria-pressed={!ozel && h.kod === kesit.hazir}
            className={"cip" + (!ozel && h.kod === kesit.hazir ? " secili" : "")}
            onClick={() => setKesit({ hazir: h.kod, bas: "", bit: "" })}
          >
            {h.ad}
          </button>
        ))}
      </div>

      {/* `aria-label` GORUNUR etiketi EZMEZ, KAPSAR ("Maç tarihi
          başlangıcı" icinde "Başlangıç" gecer — WCAG "label in name").
          Gerekce olculdu: sarmalayan <label> iliskisi kuruluyor ama
          erisilebilirlik agacinda ad BOS gorundu; belirsizligi burada
          kapatmak sifir maliyet. Nav ogelerindeki hatanin TERSI durum —
          orada `title` gorunur adi eziyordu. */}
      <div className="tarih-alan">
        <label>
          <span className="etiket">Başlangıç</span>
          <input
            type="date"
            aria-label={`${etiket} başlangıcı`}
            value={kesit.bas}
            max={kesit.bit || undefined}
            onChange={(e) => gun("bas", e.currentTarget.value)}
          />
        </label>
        <label>
          <span className="etiket">Bitiş</span>
          <input
            type="date"
            aria-label={`${etiket} bitişi`}
            value={kesit.bit}
            min={kesit.bas || undefined}
            onChange={(e) => gun("bit", e.currentTarget.value)}
          />
        </label>
        {ozel && (
          <button
            type="button"
            className="btn"
            onClick={() => setKesit({ hazir: VARSAYILAN_KOD, bas: "", bit: "" })}
          >
            Temizle
          </button>
        )}
      </div>

      {/* Durum METINLE de soylenir: cipin rengi tek basina anlam tasimaz
          (§3.2) ve ozel moddayken hicbir cip secili degildir. */}
      {!gecerli ? (
        <span className="tarih-ozet uyari">
          Başlangıç bitişten sonra — filtre uygulanmadı.
        </span>
      ) : ozet ? (
        <span className="tarih-ozet mono">{ozet}</span>
      ) : (
        <span className="tarih-ozet muted">tarih sınırı yok</span>
      )}
    </div>
  );
}
