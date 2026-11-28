import { useEffect, useState } from "react";
import { api, type BenzerAramaYaniti } from "../api";
import BenzerOzet from "../bilesenler/BenzerOzet";
import { BosDurum, Kart, Not, Cip } from "../bilesenler/Ui";
import { pct } from "../fmt";
import { adresOku as adresOkuGenel, adresYaz as adresYazGenel } from "../yonlendirme";

/** Oran Arama görünümü (2026-08-30, Hakan isteği: "istediğimiz oranları
 *  girelim, aynı/aşırı yakın oranlı maçlarda neler yaşandığını görelim").
 *
 *  Maç-detayındaki "Benzer oranlı geçmiş maçlar" kartının SERBEST GİRİŞ
 *  hâli. İKİ havuz (2026-08-30 gece): 'genel' 230K arşivde PROFİL arar
 *  (marj düşülmüş), 'b365' kendi defterimizin gerçek Bet365 satırlarında
 *  HAM oranla birebir/yakın arar (benzer_oran.bet365_maclar).
 *  PANEL BİLGİSİ — değer iddiası taşımaz; dipnot (BenzerOzet) 74.070
 *  maçlık kopyalama simülasyonunun 5/5 negatif sonucunu söyler.
 *
 *  Adres: h/x/a/kaynak/ligset anahtarları YALNIZ bu görünümde yazılır
 *  (replaceState — arama bir gezinme adımı değil form durumudur; yer imi
 *  aynı aramayı geri getirir, ilk mount adreste üçlü bulursa kendiliğinden
 *  arar). Maç detayındaki "Oran arama'da aç" köprüsü de aynı anahtarlarla
 *  gelir. */

const ORAN_MIN = 1.01;
const ORAN_MAX = 1000;
// Sunucudan istenen örnek sayısı (panel_api.BENZER_ORNEK_TAVAN) —
// BenzerOzet ilk 8'i gösterir, "tümünü göster" kalanını yerel açar
// (ikinci istek yok).
const ORNEK_LIMIT = 24;

// Boş ekranın kendini anlatması için tek-tık örnek profiller — değer
// önerisi DEĞİL, giriş biçimi örneğidir (2,10/3,40/3,60 canlı kanarya
// profili).
const HAZIR_PROFILLER: { ad: string; o: [string, string, string] }[] = [
  { ad: "Ev favorisi", o: ["1,50", "4,20", "6,50"] },
  { ad: "Dengeli", o: ["2,10", "3,40", "3,60"] },
  { ad: "Ağır favori", o: ["1,20", "6,50", "12,00"] },
  { ad: "Deplasman favorisi", o: ["4,50", "3,80", "1,75"] },
];

type Ligset = "" | "aktif" | "t1";
/** Oran türü (2026-09-06, Hakan: "açılış/kapanış arşivi + filtre"): AYRI
 *  fiyat sınıfları — benzer_oran.TURLER / B365_TURLER. Açıklama metni
 *  seçiliyken gösterilir. Genel havuzda "ilk görüş" (konsensüs, gerçek
 *  açılış değil); Bet365 havuzunda onun yerine "açılış" — buronun KENDİ ilk
 *  fiyatı (api-football günlük fotoğrafı, 6 Eylül 2026'dan beri). `kaynak`
 *  verilen tür yalnız o havuzda çip olur. */
type Tur = "erken" | "kapanis" | "ilk" | "acilis";
type Kaynak = "genel" | "b365";
const TURLER: { kod: Tur; ad: string; aciklama: string; kaynak?: Kaynak }[] = [
  { kod: "erken", ad: "Erken (hafta ortası)",
    aciklama: "football-data'nın cuma/salı öğleden sonra topladığı fiyat: ne açılış ne kapanış. 2000–2025 arşivi + günlük tazeleme." },
  { kod: "kapanis", ad: "Kapanış",
    aciklama: "football-data'nın kapanış ortalaması (2019-20'den beri altı ana lig) + kendi kapanış fotoğrafımız (kickoff'a en çok 3 saat kala, 4 Eylül 2026'dan beri). Bet365 havuzunda Bet365'in kendi kapanışı. Hareket = erkenden kapanışa ev olasılığındaki değişim, puan." },
  { kod: "ilk", ad: "İlk görüş (bizim)", kaynak: "genel",
    aciklama: "Maçın bültene girdiği ilk fotoğrafımız (4 Eylül 2026'dan beri, kickoff'tan ortalama 6 gün önce). Gerçek piyasa açılışı değil. Hareket = ilk görüşten kapanışa." },
  { kod: "acilis", ad: "Açılış (Bet365)", kaynak: "b365",
    aciklama: "Bet365'in maçı fiyatladığı ilk fotoğraf: api-football'dan günlük çekim, kickoff'tan 14 güne kadar (6 Eylül 2026'dan beri; günlük kadans → açılış en çok 24 saat gecikmeli görülür). Hareket = açılıştan Bet365'in kendi kapanışına (kickoff'a en çok 3 saat kala)." },
];
const TUR_KODLARI: Tur[] = TURLER.map((t) => t.kod);
function turGecerli(t: Tur, k: Kaynak): boolean {
  const tanim = TURLER.find((x) => x.kod === t);
  return !!tanim && (!tanim.kaynak || tanim.kaynak === k);
}
type Hareket = "" | "ev" | "dep";
const HAREKETLER: { kod: Hareket; ad: string }[] = [
  { kod: "", ad: "Hareket: tümü" },
  { kod: "ev", ad: "Ev lehine (≥1 puan)" },
  { kod: "dep", ad: "Ev aleyhine (≥1 puan)" },
];
const LIGSETLER: { kod: Ligset; ad: string }[] = [
  { kod: "", ad: "Tüm ligler" },
  { kod: "aktif", ad: "Aktif ligler" },
  { kod: "t1", ad: "Türkiye" },
];

function oranParse(v: string): number | null {
  // Türkçe klavye virgülü kabul edilir ("2,10" -> 2.10)
  const f = Number(v.replace(",", "."));
  return Number.isFinite(f) && f >= ORAN_MIN && f <= ORAN_MAX ? f : null;
}

export default function OranArama() {
  const ilk = adresOkuGenel();
  const [h, setH] = useState<string>((ilk.h as string | null) ?? "");
  const [x, setX] = useState<string>((ilk.x as string | null) ?? "");
  const [a, setA] = useState<string>((ilk.a as string | null) ?? "");
  const [kaynak, setKaynak] = useState<Kaynak>(
    (ilk.kaynak as string | null) === "b365" ? "b365" : "genel",
  );
  const [ligset, setLigset] = useState<Ligset>(
    ilk.ligset === "aktif" || ilk.ligset === "t1" ? ilk.ligset : "",
  );
  const [tur, setTur] = useState<Tur>(() => {
    const t = ilk.tur as Tur;
    const k: Kaynak = (ilk.kaynak as string | null) === "b365" ? "b365" : "genel";
    return TUR_KODLARI.includes(t) && turGecerli(t, k) ? t : "erken";
  });
  const [hareket, setHareket] = useState<Hareket>(
    ilk.hareket === "ev" || ilk.hareket === "dep" ? ilk.hareket : "",
  );
  const [sonuc, setSonuc] = useState<BenzerAramaYaniti | null>(null);
  const [durum, setDurum] = useState<"bos" | "yukleniyor" | "hazir" | "hata">(
    "bos",
  );

  const gecerli =
    oranParse(h) != null && oranParse(x) != null && oranParse(a) != null;

  function ara(
    ph: number,
    px: number,
    pa: number,
    k: Kaynak = kaynak,
    ls: Ligset = ligset,
    t: Tur = tur,
    hr: Hareket = hareket,
  ) {
    setDurum("yukleniyor");
    api
      .benzerAra(ph, px, pa, k, ORNEK_LIMIT, ls || null, t, hr || null)
      .then((d) => {
        setSonuc(d);
        setDurum("hazir");
      })
      .catch((e: unknown) => {
        console.error(e);
        setDurum("hata");
      });
    // yer imi ayni aramayi geri getirsin; form durumu gezinme adimi
    // degildir -> replaceState (degistir=true)
    if (adresOkuGenel().sayfa === "tahminler") {
      adresYazGenel(
        { sayfa: "tahminler", gorunum: "arama",
          h: String(ph), x: String(px), a: String(pa),
          kaynak: k === "b365" ? "b365" : null,
          ligset: ls || null,
          tur: t === "erken" ? null : t,
          hareket: hr || null },
        true,
      );
    }
  }

  // Yer imiyle gelis: adreste gecerli uclu varsa kendiliginden ara.
  useEffect(() => {
    const ph = oranParse(h);
    const px = oranParse(x);
    const pa = oranParse(a);
    if (ph != null && px != null && pa != null) ara(ph, px, pa);
    // yalniz ilk mount — sonraki aramalar dugmeyle
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Havuz/lig cipi degisince mevcut gecerli ucluyle kendiliginden yeniden
  // arar — iki cip satirinin ortak davranisi.
  function cipDegisti(k: Kaynak, ls: Ligset,
                      t: Tur = tur, hr: Hareket = hareket) {
    // Tutarsız birleşimler sunucuda 422'dir; burada sessizce düzeltilir:
    // Bet365 havuzunda ilk görüş yok, genel havuzda açılış yok, erken
    // havuzda hareket çifti yok.
    if (!turGecerli(t, k)) t = "erken";
    if (t === "erken") hr = "";
    setKaynak(k);
    setLigset(ls);
    setTur(t);
    setHareket(hr);
    const ph = oranParse(h), px = oranParse(x), pa = oranParse(a);
    if (ph != null && px != null && pa != null) ara(ph, px, pa, k, ls, t, hr);
  }

  const alan = (
    etiket: string,
    deger: string,
    setDeger: (v: string) => void,
  ) => (
    <label className="alan">
      <span className="etiket">{etiket}</span>
      <input
        type="text"
        inputMode="decimal"
        placeholder="örn. 2,10"
        value={deger}
        aria-label={`${etiket} oranı`}
        onChange={(e) => setDeger(e.target.value)}
      />
    </label>
  );

  // "Türkiye" özel addır, toLowerCase ile küçültülmez (tarayıcıda
  // "yalnız türkiye" ölçüldü) — ek metin koşulla yazılır.
  const ligEk =
    ligset === "t1" ? " — yalnız Türkiye"
    : ligset === "aktif" ? " — yalnız aktif ligler"
    : "";

  return (
    <Kart
      baslik="Oran arama"
      sag={
        <Cip tur="muted" kucuk>
          Bilgi
        </Cip>
      }
    >
      {/* Havuz secimi (2026-08-30 gece, Hakan netlestirdi): 'b365' HAM
          Bet365 oranlariyla birebir/yakin esler (kendi defterimiz, ~14K
          mac, 2022+); 'genel' 230K arsiv + canli defter uzantisinda (arsiv
          kesitinden sonraki FD maclari, 2026-09-04) PROFIL arar (marj dusulmus). */}
      <div className="lig-secici" role="group" aria-label="Arama havuzu"
           style={{ marginBottom: 10 }}>
        <button type="button" aria-pressed={kaynak === "genel"}
          className={"cip" + (kaynak === "genel" ? " secili" : "")}
          onClick={() => kaynak !== "genel" && cipDegisti("genel", ligset)}>
          Tüm bürolar (profil)
        </button>
        <button type="button" aria-pressed={kaynak === "b365"}
          className={"cip" + (kaynak === "b365" ? " secili" : "")}
          onClick={() => kaynak !== "b365" && cipDegisti("b365", ligset)}>
          Bet365 (birebir oran)
        </button>
      </div>
      {/* Lig suzgeci — KABA gruplar (sunucu ligset=aktif|t1): komsu havuzu
          daralir, N dusebilir; BenzerOzet notu N'i zaten soyler. */}
      <div className="lig-secici" role="group" aria-label="Lig süzgeci"
           style={{ marginBottom: 10 }}>
        {LIGSETLER.map((l) => (
          <button key={l.kod || "hepsi"} type="button"
            aria-pressed={ligset === l.kod}
            className={"cip" + (ligset === l.kod ? " secili" : "")}
            onClick={() => ligset !== l.kod && cipDegisti(kaynak, l.kod)}>
            {l.ad}
          </button>
        ))}
      </div>
      {/* Oran türü (2026-09-06): AYRI fiyat sınıfları; açıklama seçiliyken.
          Havuza özgü tür (genel: ilk görüş; Bet365: açılış) yalnız o
          havuzda çip olur. */}
      <div className="lig-secici" role="group" aria-label="Oran türü"
           style={{ marginBottom: 6 }}>
        {TURLER.filter((t) => turGecerli(t.kod, kaynak)).map((t) => (
          <button key={t.kod} type="button"
            aria-pressed={tur === t.kod}
            className={"cip" + (tur === t.kod ? " secili" : "")}
            onClick={() => tur !== t.kod && cipDegisti(kaynak, ligset, t.kod, hareket)}>
            {t.ad}
          </button>
        ))}
      </div>
      <Not>{TURLER.find((t) => t.kod === tur)?.aciklama}</Not>
      {tur !== "erken" && (
        <div className="lig-secici" role="group" aria-label="Hareket süzgeci"
             style={{ margin: "8px 0 10px" }}>
          {HAREKETLER.map((hh) => (
            <button key={hh.kod || "tumu"} type="button"
              aria-pressed={hareket === hh.kod}
              className={"cip" + (hareket === hh.kod ? " secili" : "")}
              onClick={() => hareket !== hh.kod && cipDegisti(kaynak, ligset, tur, hh.kod)}>
              {hh.ad}
            </button>
          ))}
        </div>
      )}
      <form
        className="form-satir arama-form"
        style={{ alignItems: "flex-end" }}
        onSubmit={(e) => {
          e.preventDefault();
          const ph = oranParse(h);
          const px = oranParse(x);
          const pa = oranParse(a);
          if (ph != null && px != null && pa != null) ara(ph, px, pa);
        }}
      >
        {alan("Ev (1)", h, setH)}
        {alan("Beraberlik (X)", x, setX)}
        {alan("Deplasman (2)", a, setA)}
        <button
          type="submit"
          className="btn birincil"
          disabled={!gecerli || durum === "yukleniyor"}
        >
          {durum === "yukleniyor" ? "Aranıyor…" : "Ara"}
        </button>
      </form>
      {!gecerli && (h || x || a) && (
        <Not>
          Üç oran da {ORAN_MIN}–{ORAN_MAX} aralığında sayı olmalı
          (virgül de kabul: 2,10).
        </Not>
      )}

      {durum === "bos" && (
        <>
          <div className="lig-secici" style={{ marginTop: 12 }}
               role="group" aria-label="Örnek profiller">
            {HAZIR_PROFILLER.map((p) => (
              <button key={p.ad} type="button" className="cip"
                onClick={() => {
                  setH(p.o[0]);
                  setX(p.o[1]);
                  setA(p.o[2]);
                  const ph = oranParse(p.o[0]);
                  const px = oranParse(p.o[1]);
                  const pa = oranParse(p.o[2]);
                  if (ph != null && px != null && pa != null)
                    ara(ph, px, pa);
                }}>
                {p.ad}{" "}
                <span className="mono">{p.o.join(" / ")}</span>
              </button>
            ))}
          </div>
          <BosDurum
            ikon="deger"
            baslik="Bir oran profili gir"
            detay="Ev / Beraberlik / Deplasman oranlarını yaz ve Ara — ya da yukarıdaki örnek profillerden biriyle başla."
          />
        </>
      )}
      {durum === "hata" && (
        <BosDurum
          ikon="uyari"
          baslik="Arama yapılamadı"
          detay="Bağlantı ya da sunucu geçici olarak yanıt vermiyor — yeniden deneyin."
        />
      )}
      {durum === "hazir" && sonuc && (
        <>
          <Not>
            Aranan profil (marj düşülmüş):{" "}
            <span className="mono">
              1 {pct(sonuc.profil.p1, 0)} · X {pct(sonuc.profil.px, 0)} · 2{" "}
              {pct(sonuc.profil.p2, 0)}
            </span>
          </Not>
          {sonuc.benzer ? (
            <>
              {kaynak === "b365" && (
                <Not>
                  Bet365 havuzu (kendi defterimiz):{" "}
                  <span className="mono">
                    {sonuc.benzer.birebir ?? 0}
                  </span>{" "}
                  maç üç oranda da birebir (±0,01) eşleşti; özet en yakın{" "}
                  {sonuc.benzer.n} maçtan. Havuz küçük — az örneklemde
                  frekanslar gürültülüdür.
                </Not>
              )}
              <BenzerOzet
                b={sonuc.benzer}
                giris={
                  (kaynak === "b365"
                    ? `Bet365'in aynı/yakın oranlarla fiyatladığı en yakın ${sonuc.benzer.n} geçmiş maç`
                    : `Girilen 1X2 oran profiline en yakın ${sonuc.benzer.n} geçmiş maç`)
                  + (tur === "kapanis" ? " — kapanış oranıyla"
                     : tur === "ilk" ? " — ilk görüş oranıyla"
                     : tur === "acilis" ? " — Bet365 açılış oranıyla" : "")
                  + (hareket === "ev" ? ", yalnız ev lehine hareket edenler"
                     : hareket === "dep" ? ", yalnız ev aleyhine hareket edenler" : "")
                  + ligEk
                }
              />
            </>
          ) : (
            <BosDurum
              ikon="veri"
              baslik={
                tur !== "erken" || hareket
                  ? "Bu oran türü / süzgeçte komşu maç yok"
                  : ligset
                    ? "Bu lig süzgecinde komşu maç yok"
                    : "Arşiv şu an okunamıyor"
              }
              detay={
                tur !== "erken" || hareket
                  ? "Kapanış / ilk görüş havuzu kendi defterimizden dolar (kapanış 2019-20'den beri altı lig, ilk görüş 4 Eylül 2026'dan beri) ve hareket süzgeci yalnız çifti olan maçları bırakır — süzgeci gevşetmeyi ya da Erken türüne dönmeyi deneyin."
                  : ligset
                    ? "Seçilen lig grubunda bu profile yakın kayıtlı maç bulunamadı — süzgeci genişletmeyi deneyin."
                    : "Benzer maç arşivi sunucuda bulunamadı — bölüm veri gelince kendiliğinden çalışır."
              }
            />
          )}
        </>
      )}
    </Kart>
  );
}
