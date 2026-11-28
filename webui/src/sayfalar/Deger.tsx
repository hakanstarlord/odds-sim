import MaruziyetRozeti, { acikKuponMetni } from "../bilesenler/MaruziyetRozeti";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiHata, type DegerSatiri, type DegerYaniti } from "../api";
import Arma, { LigArma } from "../bilesenler/Arma";
import TarihFiltresi from "../bilesenler/TarihFiltresi";
import {
  Bant, BosDurum, Cip, DSatir, cipTuru, Kart, Kpi, KpiIzgara, Not,
  SayfaBasligi, Yukleniyor,
} from "../bilesenler/Ui";
import { DASH, damga, num, odds, pct, tl } from "../fmt";
import {
  aralikEtiketi, araliktaMi, damgaGunu, etkinAralik, gecerliMi, kesitAdres,
  kesitOku, siraDegeri, type Kesit,
} from "../tarih";
import { adresOku, adresYaz } from "../yonlendirme";
import { useBugunAnahtari } from "../bugun";

/** Değer Analizi (DESIGN.md §8.3).
 *
 * Yapı §8.3'ü izler: başlık + `Piyasa Güncel` çipi → tek satırlı filtre
 * paneli → dört KPI kartı → sol 9 kolon fırsat tablosu / sağ 3 kolon seçim
 * detayı. Renk semantiği §8.3'ün kendi cümlesinden: EV yeşil chip, oran
 * cyan, bilgi seçimleri gri chip.
 *
 * Bu sayfa SAYI ÜRETMEZ (§16): EV/Kelly/olasılık sunucudan gelir, burada
 * yalnız süzülür ve sunulur.
 */

const SAYFA_BOYU = 25;
const BLEND_ADIM = 0.05;   // panel_api.BLEND_ADIM ile AYNI: kuantalanmamış
                           // blend sunucuda yeni önbellek anahtarı açar

/** "Ev - Deplasman" → [ev, deplasman]; beklenmedik biçimde null.
 *
 * v1'in `_mac_iki_satir`'ıyla aynı davranış: ayrılamayan metin HAM basılır,
 * uydurma takım adı üretilmez. */
function ayirMac(mac: string | null): [string, string] | null {
  const p = (mac ?? "").split(" - ");
  return p.length === 2 && p[0] && p[1] ? [p[0], p[1]] : null;
}

export default function Deger({ ufukGun }: { ufukGun?: number }) {
  const ilk = adresOku();
  const [yanit, setYanit] = useState<DegerYaniti | null>(null);
  const [hata, setHata] = useState<string | null>(null);
  const [yukleniyor, setYukleniyor] = useState(true);
  // Elle tazeleme sayacı. Eskiden "Yenile" düğmesi `setBlend((b) => b)`
  // yazıyordu; değer değişmediği için tek veri çeken efektin bağımlılığı
  // tetiklenmiyor ve düğme HİÇBİR istek üretmiyordu (2026-08-12 görsel
  // parite turunda ölçüldü). §9.5 "yeniden dene aksiyonu" da buna bağlı.
  const [tazeleNo, setTazeleNo] = useState(0);
  const yenidenCek = () => setTazeleNo((n) => n + 1);

  // SUNUCU ekseni
  const [blend, setBlend] = useState<number>(
    ilk.blend != null ? Number(ilk.blend) : 0.5,
  );
  // Slider TASLAGI (H6): sürükleme sırasında başparmağın izlediği değer.
  // `blend` DIŞARIDAN değişebilir (geri tuşu → popstate) ve o zaman taslak
  // da hizalanmalı — kontrollü input'un tek doğru senkronu budur.
  const [blendTaslak, setBlendTaslak] = useState<number>(blend);
  useEffect(() => {
    setBlendTaslak(blend);
  }, [blend]);
  // İSTEMCİ süzgeçleri
  const [ligler, setLigler] = useState<string[]>(
    ilk.lig ? String(ilk.lig).split(",").filter(Boolean) : [],
  );
  const [minEv, setMinEv] = useState<number>(
    ilk.ev != null ? Number(ilk.ev) : 0,
  );
  const [mkt, setMkt] = useState<string>(ilk.mkt ? String(ilk.mkt) : "");
  const [yalnizOyn, setYalnizOyn] = useState(ilk.oyn === "1");
  // MAC (kickoff) tarihi kesiti — GORUNUM suzgeci. Kupon Öner'deki ayni
  // adli filtre uretimi kisitlar; burada liste zaten bilgi amaclidir.
  const [kesit, setKesit] = useState<Kesit>(() => kesitOku(ilk, "gelecek"));
  /** Tablo siralamasi: "ev" (varsayilan — sunucunun sirasi) veya "tarih"
   *  (kickoff'u en yakin olan ustte). Suzgec ile AYRI eksen: filtre neyin
   *  gorunecegini, bu neyin once gorunecegini soyler. */
  const [sira, setSira] = useState<string>(
    ilk.sira === "tarih" ? "tarih" : "ev",
  );
  const [sayfa, setSayfa] = useState<number>(
    ilk.s != null ? Math.max(1, Number(ilk.s)) : 1,
  );
  const [sec, setSec] = useState<string | null>(
    ilk.sec ? String(ilk.sec) : null,
  );
  // İKİ AYRI bayrak. Birleştirmek ÖLÇÜLEN bir hataya yol açıyordu: filtre
  // değişince seçim de listeden düştüğü için "türev düzeltme" hep doğru
  // oluyor ve kullanıcının KENDİ gezinmesi replaceState'e dönüşüyordu —
  // geri tuşu filtre geçmişini hiç görmüyordu (tarayıcıda ölçüldü).
  //   niyet : kullanıcı bir kontrole dokundu  -> pushState
  //   turev : adres geri yüklendi (popstate)  -> hiç yazma/replaceState
  const niyet = useRef(false);
  const turev = useRef(false);
  const kullanici = () => { niyet.current = true; };

  // blend değişince tek istek; geç gelen yanıt yenisini EZMESİN
  useEffect(() => {
    const ctrl = new AbortController();
    setYukleniyor(true);
    api
      .deger(blend, ctrl.signal)
      .then((d) => {
        setYanit(d);
        setHata(null);
        setYukleniyor(false);
      })
      .catch((e: unknown) => {
        if (ctrl.signal.aborted) return;      // iptal hata değildir
        setHata(e instanceof ApiHata ? e.detay : String(e));
        setYukleniyor(false);
      });
    return () => ctrl.abort();
  }, [blend, tazeleNo]);

  // Sekme öne gelince tazele: bu bir KARAR sayfası, açık sekmede bayat
  // fiyat göstermek en pahalı hatadır. Arka plan zamanlayıcısı YOK —
  // ısınmış önbellekte istek ~10 ms.
  useEffect(() => {
    const tazele = () => {
      if (document.visibilityState !== "visible") return;
      // BASARI dalinda `setHata(null)` SART: bant bir kez dusunce
      // arka plan tazelemesi basarili olsa bile ekranda kaliyor ve
      // "liste bir onceki taramadandir" diye YANLIS iddia ediyordu
      // (VPN kopup geri gelince birebir bu oluyor). Sessiz catch
      // DOGRU ve kalir: arka plan hatasi kullaniciya bant acmaz.
      api
        .deger(blend)
        .then((d) => {
          setYanit(d);
          setHata(null);
        })
        .catch(() => undefined);
    };
    window.addEventListener("focus", tazele);
    document.addEventListener("visibilitychange", tazele);
    return () => {
      window.removeEventListener("focus", tazele);
      document.removeEventListener("visibilitychange", tazele);
    };
  }, [blend]);

  useEffect(() => {
    const dinle = () => {
      const a = adresOku();
      turev.current = true;
      // Anahtarların HEPSİ geri yazılmalı: biri unutulursa bir sonraki
      // yazım onu KALICI siler.
      setBlend(a.blend != null ? Number(a.blend) : 0.5);
      setLigler(a.lig ? String(a.lig).split(",").filter(Boolean) : []);
      setMinEv(a.ev != null ? Number(a.ev) : 0);
      setMkt(a.mkt ? String(a.mkt) : "");
      setYalnizOyn(a.oyn === "1");
      setKesit(kesitOku(a, "gelecek"));
      setSira(a.sira === "tarih" ? "tarih" : "ev");
      setSayfa(a.s != null ? Math.max(1, Number(a.s)) : 1);
      setSec(a.sec ? String(a.sec) : null);
    };
    window.addEventListener("popstate", dinle);
    return () => window.removeEventListener("popstate", dinle);
  }, []);

  const tumSecimler = yanit?.secimler ?? [];
  const ligSecenek = yanit?.ligler ?? [];
  const gecerliLigler = ligler.filter((l) =>
    ligSecenek.some((x) => x.kod === l),
  );

  // Etkin tarih penceresi. TERS aralıkta filtre UYGULANMAZ (bileşen sebebi
  // yazar): sessizce boş liste göstermek "bugün fırsat yok" diye okunurdu.
  const tarihGecerli = gecerliMi(kesit);
  // Gun sinirini gecince tazelenen ORTAK gun anahtari (H7).
  const bugun = useBugunAnahtari();
  // BAGIMLILIKTA `bugun` VAR (H7): eskiden liste yalnizca kesite baghydi ve
  // `etkinAralik` icindeki `new Date()` sayfa acildigi anda donuyordu —
  // gece yarisini gecen oturumda "Bugün" DUNU suzmeye devam ediyordu
  // (sahte saatle olculdu). Gun anahtari degisince memo yeniden kosar.
  const aralik = useMemo(
    () => (tarihGecerli ? etkinAralik(kesit, "gelecek")
                        : { bas: null, bit: null }),
    [kesit.hazir, kesit.bas, kesit.bit, tarihGecerli, bugun],
  );
  const tarihSuzuluyor = aralik.bas != null || aralik.bit != null;

  // Süzme sırası: lig → TARİH → EV → market → oynanabilirlik. Tarih EV'den
  // önce gelir ki market seçenekleri de pencerede gerçekten var olan
  // marketlerden kurulsun (seçenek listesi bu kümeden türer).
  const ligEvSuzulmus = useMemo(
    () =>
      tumSecimler.filter(
        (s) =>
          (gecerliLigler.length === 0 || gecerliLigler.includes(s.lig ?? "")) &&
          araliktaMi(damgaGunu(s.kickoff), aralik) &&
          (s.ev ?? -1) >= minEv,
      ),
    [tumSecimler, gecerliLigler.join(","), minEv, aralik.bas, aralik.bit],
  );
  // Market seçenekleri lig+EV süzülmüş kümeden (v1'de de _ham ev-süzülmüştü)
  const mktSecenek = useMemo(() => {
    const m = new Map<string, string>();
    for (const s of ligEvSuzulmus) if (s.market) m.set(s.market, s.market_ad);
    return [...m.entries()].sort((a, b) => a[1].localeCompare(b[1], "tr"));
  }, [ligEvSuzulmus]);
  const gecerliMkt = mktSecenek.some(([k]) => k === mkt) ? mkt : "";

  const mktSuzulmus = gecerliMkt
    ? ligEvSuzulmus.filter((s) => s.market === gecerliMkt)
    : ligEvSuzulmus;
  const suzgecliler = yalnizOyn
    ? mktSuzulmus.filter((s) => s.oynanabilir)
    : mktSuzulmus;

  /* SIRALAMA (§16: yeni SAYI üretilmez, yalnız var olan alanlarla dizilir).
     "ev" dalında liste OLDUĞU GİBİ kalır — sunucu zaten EV azalan
     gönderiyor ve burada yeniden sıralamak aynı işi ikinci kez yapardı.
     "tarih" dalında kickoff artan (en yakın üstte); AYNI ANDA başlayan
     maçlarda ikincil anahtar EV azalandır, yoksa eşit saatteki satırların
     sırası tarayıcı sort'una kalır ve her çizimde değişebilirdi. */
  const suzulmus = useMemo(() => {
    if (sira !== "tarih") return suzgecliler;
    return [...suzgecliler].sort((a, b) => {
      const fark = siraDegeri(a.kickoff) - siraDegeri(b.kickoff);
      return fark !== 0 ? fark : (b.ev ?? 0) - (a.ev ?? 0);
    });
  }, [suzgecliler, sira]);

  const sayfaAdet = Math.max(1, Math.ceil(suzulmus.length / SAYFA_BOYU));
  const gecerliSayfa = Math.min(Math.max(1, sayfa), sayfaAdet);
  const dilim = suzulmus.slice(
    (gecerliSayfa - 1) * SAYFA_BOYU,
    gecerliSayfa * SAYFA_BOYU,
  );
  const dilimAnahtarlari = dilim.map((s) => s.anahtar);
  // Seçim listeden TÜREV: filtre değişince düşen seçim ilk satıra iner
  const seciliAnahtar = sec && dilimAnahtarlari.includes(sec)
    ? sec
    : (dilimAnahtarlari[0] ?? null);
  const secili = dilim.find((s) => s.anahtar === seciliAnahtar) ?? null;

  useEffect(() => {
    if (adresOku().sayfa !== "deger") return;
    if (!yanit) return;   // veri gelmeden adres yazma (bayraklar tükenmesin)
    adresYaz(
      {
        sayfa: "deger",
        // varsayılanlar adrese YAZILMAZ
        lig: gecerliLigler.length ? gecerliLigler.join(",") : null,
        blend: blend === 0.5 ? null : String(blend),
        ev: minEv === 0 ? null : String(minEv),
        mkt: gecerliMkt || null,
        oyn: yalnizOyn ? "1" : null,
        ...kesitAdres(kesit),
        sira: sira === "ev" ? null : sira,
        s: gecerliSayfa === 1 ? null : String(gecerliSayfa),
        sec: seciliAnahtar,
      },
      // pushState YALNIZ kullanıcının kendi gezinmesinde; ilk normalize,
      // türetilmiş seçim ve kırpma düzeltmeleri tarihçeye kayıt bırakmaz
      !niyet.current || turev.current,
    );
    niyet.current = false;
    turev.current = false;
  }, [yanit, blend, gecerliLigler.join(","), minEv, gecerliMkt, yalnizOyn,
      kesit.hazir, kesit.bas, kesit.bit, sira, gecerliSayfa, seciliAnahtar]);

  const esikler = yanit?.esikler;
  const kesifModu =
    yanit != null && yanit.rutin_blend != null && blend !== yanit.rutin_blend;
  const evTavaniAsti =
    esikler?.max_ev != null && minEv > esikler.max_ev;
  const taramaBayat =
    yanit?.yas_sn != null && esikler?.ttl_sn != null &&
    yanit.yas_sn > esikler.ttl_sn;
  const kapiEledi = mktSuzulmus.length - mktSuzulmus.filter((s) => s.oynanabilir).length;
  const oynanabilirler = suzulmus.filter((s) => s.oynanabilir);
  const ortEv = suzulmus.length
    ? suzulmus.reduce((a, s) => a + (s.ev ?? 0), 0) / suzulmus.length
    : null;
  const ortEvOyn = oynanabilirler.length
    ? oynanabilirler.reduce((a, s) => a + (s.ev ?? 0), 0) / oynanabilirler.length
    : null;
  const maksEv = suzulmus.length
    ? Math.max(...suzulmus.map((s) => s.ev ?? 0))
    : null;
  const evTavanUstu =
    maksEv != null && esikler?.max_ev != null && maksEv > esikler.max_ev;

  // §7.1: fırsat tablosunun başlığı ve sağ aksiyonu — v1 ile birebir
  // (`chip(f"{n_oyn} oynanabilir", "ok" if n_oyn else "muted")`).
  const tabloCipi = (
    <Cip tur={oynanabilirler.length ? "ok" : "muted"}
         nokta={oynanabilirler.length > 0} kucuk>
      {oynanabilirler.length} oynanabilir
    </Cip>
  );

  return (
    <>
      {/* §6 + §8.3 madde 1: başlık SOLDA, `Piyasa Güncel` durum çipi SAĞ
          ÜSTTE. Çip metnini ve türünü sunucu söyler (panel.freshness_status,
          lig bazlı) — yeşil YALNIZ tüm aktif ligler tazeyken gelir. */}
      <SayfaBasligi
        baslik="Değer Analizi"
        alt={
          <>
            Model olasılığı ile marjı temizlenmiş piyasa konsensüsünü
            karşılaştırır. Liste <strong>bilgi amaçlıdır</strong>; kupon
            akışına yalnız “Uygun” seçimler girer ve kayıt{" "}
            <strong>Kupon Öner</strong> sayfasında yapılır.
          </>
        }
        sag={
          yanit && (
            <Cip tur={cipTuru(yanit.tazelik.cip)}>
              {yanit.tazelik.metin}
            </Cip>
          )
        }
      />

      {yanit && (
        <div className="damga-serisi">
          {/* VERİNİN yaşı ile TARAMANIN yaşı AYRI iki ölçüdür — tek etikette
              birleştirmek 2026-08-11'de CLV'de kapatılan hata sınıfıdır */}
          <span className="mono muted">
            Tarama: {damga({ iso: yanit.tarandi, tam: true })}
            {yanit.yas_sn != null && ` · ${num(yanit.yas_sn / 60, 0)} dk önce`}
          </span>
          <span className="mono muted">
            Son tahmin: {damga(yanit.son_tahmin)}
          </span>
        </div>
      )}

      {/* §9.5: kullanıcı dostu mesaj + yeniden dene; ham sunucu metni
          (ya da `TypeError: Failed to fetch`) ekrana BASILMAZ — teşhis
          gerekirse başlık ipucunda durur. §9.3 gereği önceki başarılı
          tarama ekranda KALIR, o durumda bağlamı da söylenir. */}
      {hata && (
        <Bant tur="hata">
          <span title={hata}>
            Değer taraması alınamadı.
            {yanit && " Aşağıdaki liste bir önceki başarılı taramadandır."}
          </span>{" "}
          <button className="btn" onClick={yenidenCek}>Yeniden dene</button>
        </Bant>
      )}

      {/* §9.1: nihai bileşenin boyutunu koruyan iskelet — filtre paneli,
          KPI şeridi ve tablo çerçevesi. Eskiden tek satır "Yükleniyor…"
          vardı ve veri gelince sayfanın tamamı birden belirip düzen
          zıplıyordu. */}
      {!yanit && !hata && (
        <div style={{ display: "grid", gap: 16 }}>
          <Yukleniyor boy={96} />
          <Yukleniyor boy={104} />
          <Yukleniyor boy={420} />
        </div>
      )}

      {yanit && (
        <>
          <Kart sinif="filtre-kart">
            <div className="filtreler">
              <div className="filtre-alan genis">
                <label className="etiket" id="lig-etiket">Ligler</label>
                <div className="lig-secici" role="group" aria-labelledby="lig-etiket">
                  {ligSecenek.map((l) => {
                    const acik = gecerliLigler.length === 0 ||
                      gecerliLigler.includes(l.kod);
                    return (
                      <button
                        key={l.kod}
                        className={"cip" + (acik ? " secili" : "")}
                        aria-pressed={acik}
                        onClick={() => {
                          const s = new Set(
                            gecerliLigler.length ? gecerliLigler
                              : ligSecenek.map((x) => x.kod),
                          );
                          if (s.has(l.kod)) s.delete(l.kod);
                          else s.add(l.kod);
                          kullanici();
                          setLigler(s.size === ligSecenek.length ? [] : [...s]);
                          setSayfa(1);
                        }}
                      >
                        {l.ad}{l.izleme ? " · izleme" : ""}{" "}
                        <span className="cip-ek">{l.n}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="filtre-alan">
                <label className="etiket" htmlFor="f-blend">
                  Model ağırlığı <span className="mono">{num(blendTaslak, 2)}</span>
                </label>
                {/* KONTROLLÜ (H6, 5. bağımsız inceleme 2026-08-14).
                    `defaultValue` YALNIZ ilk çizimde uygulanır: blend
                    dışarıdan değişince (geri tuşu → popstate → setBlend)
                    DOM başparmağı eski yerinde kalıyordu. Ölçüldü: kirli
                    başparmak 0.2'de, state/etiket/istek 0.8.

                    COMMIT SEMANTİĞİ KORUNDU (bir sürükleme = bir istek):
                    sürükleme TASLAĞI günceller, istek yalnız bırakınca
                    gider. Etiket de taslağı gösterir — başparmakla aynı
                    sayıyı söylemesi şart, yoksa bu kez ETİKET yalan
                    söylerdi. Fark varken alt not bunu açıkça yazar. */}
                <input
                  id="f-blend"
                  type="range"
                  min={0}
                  max={1}
                  step={BLEND_ADIM}
                  value={blendTaslak}
                  onChange={(e) => setBlendTaslak(Number(e.currentTarget.value))}
                  onPointerUp={() => { kullanici(); setBlend(blendTaslak); }}
                  onKeyUp={() => { kullanici(); setBlend(blendTaslak); }}
                />
                <div className="alt-not">
                  {blendTaslak !== blend
                    ? `bırakınca uygulanır — tablo şu an ${num(blend, 2)}`
                    : "0 = piyasa · 1 = model"}
                </div>
              </div>

              <div className="filtre-alan">
                <label className="etiket" htmlFor="f-ev">
                  Asgari EV <span className="mono">{pct(minEv, 0)}</span>
                </label>
                <input
                  id="f-ev"
                  type="range"
                  min={0}
                  max={20}
                  step={1}
                  value={Math.round(minEv * 100)}
                  onChange={(e) => {
                    kullanici();
                    setMinEv(Number(e.currentTarget.value) / 100);
                    setSayfa(1);
                  }}
                />
              </div>

              {/* Tarih penceresi: liste 10 güne kadar maç taşıyor ve
                  "bugün ne oynanır" sorusu bunların içinde kayboluyordu.
                  GÖRÜNÜM süzgeci — kupon akışını Kupon Öner sayfasındaki
                  aynı adlı filtre kısıtlar. */}
              <div className="filtre-alan genis">
                <TarihFiltresi
                  kesit={kesit}
                  setKesit={(k) => { kullanici(); setKesit(k); setSayfa(1); }}
                  yon="gelecek"
                  etiket="Maç tarihi"
                  ad="deger-tarih"
                  aralik={aralik}
                />
              </div>

              {/* SIRALAMA — filtreden AYRI eksen: filtre neyin görüneceğini,
                  bu neyin önce görüneceğini söyler. §7.4 çip dili; spek
                  tabloda sıralanabilir kolon başlığı tanımlamıyor, o yüzden
                  kontrol filtre panelinde durur (keşfedilebilir). */}
              <div className="filtre-alan">
                <span className="etiket" id="sira-etiket">Sıralama</span>
                <div className="lig-secici" role="group"
                     aria-labelledby="sira-etiket" style={{ margin: 0 }}>
                  {[["ev", "EV"], ["tarih", "En yakın maç"]].map(([kod, ad]) => (
                    <button
                      key={kod}
                      type="button"
                      aria-pressed={sira === kod}
                      className={"cip" + (sira === kod ? " secili" : "")}
                      onClick={() => { kullanici(); setSira(kod); setSayfa(1); }}
                    >
                      {ad}
                    </button>
                  ))}
                </div>
              </div>

              <div className="filtre-alan">
                <label className="etiket" htmlFor="f-mkt">Market</label>
                <select
                  id="f-mkt"
                  value={gecerliMkt}
                  onChange={(e) => { kullanici(); setMkt(e.currentTarget.value); setSayfa(1); }}
                >
                  <option value="">Tümü</option>
                  {mktSecenek.map(([k, ad]) => (
                    <option key={k} value={k}>{ad}</option>
                  ))}
                </select>
              </div>

              <div className="filtre-alan">
                <label className="etiket" htmlFor="f-oyn">Kapı</label>
                <button
                  id="f-oyn"
                  className={"cip" + (yalnizOyn ? " secili" : "")}
                  aria-pressed={yalnizOyn}
                  onClick={() => { kullanici(); setYalnizOyn(!yalnizOyn); setSayfa(1); }}
                >
                  Yalnızca oynanabilir
                </button>
              </div>
            </div>
            {/* §9.1: spinner YALNIZ iş gerçekten sürüyorsa */}
            {yukleniyor && <Not>Tarama koşuyor…</Not>}
          </Kart>

          {kesifModu && (
            <Bant tur="bilgi">
              <b>Keşif görünümü:</b> model ağırlığı {num(yanit.rutin_blend, 2)}{" "}
              değil <b>{num(blend, 2)}</b>. Aşağıdaki EV, Kelly/8 ve
              “oynanabilir” sayısı <b>rutinin kullandığı değerler değildir</b> —
              kâğıt akış ve kupon önerileri her zaman{" "}
              {num(yanit.rutin_blend, 2)} ile koşar.
            </Bant>
          )}

          {evTavaniAsti && (
            <Bant>
              <b>Uyarı:</b> Asgari EV, kabul kapısının EV tavanının (
              {pct(esikler?.max_ev, 0)}) üstünde — bu ayarla listelenen{" "}
              <b>her seçim kupon dışı</b> kalır.
            </Bant>
          )}

          {taramaBayat && (
            <Bant>
              Bu tarama {num((yanit.yas_sn ?? 0) / 60, 0)} dakika önce yapıldı.{" "}
              <button className="btn" onClick={yenidenCek}>Yenile</button>
            </Bant>
          )}

          {yanit.basarisiz_ligler.length > 0 && (
            <Bant>
              Bazı ligler taranamadı:{" "}
              {yanit.basarisiz_ligler.map((b) => b.lig).join(", ")} — liste
              eksik olabilir.
            </Bant>
          )}

          {/* §8.3 madde 3: dört KPI kartı. İkonlar v1 ile BİREBİR
              (app.py icons=[deger, onay, trend, nabiz]) — aynı ölçü iki
              panelde aynı ikonu taşımalı. */}
          <KpiIzgara>
            <Kpi etiket="Listelenen seçim" ikon="deger"
                 deger={String(suzulmus.length)} alt="süzgeçlerden sonra" />
            <Kpi etiket="Oynanabilir" ikon="onay"
                 deger={String(oynanabilirler.length)}
                 alt="kabul kapılarından geçen"
                 tur={oynanabilirler.length ? "pozitif" : undefined} />
            <Kpi etiket="Ortalama EV (tüm liste)" ikon="trend"
                 deger={pct(ortEv, 1, true)}
                 alt={oynanabilirler.length
                   ? `oynanabilirlerde ${pct(ortEvOyn, 1, true)}`
                   : "oynanabilir seçim yok"} />
            <Kpi
              etiket="En yüksek EV"
              ikon="nabiz"
              deger={pct(maksEv, 1, true)}
              alt={evTavanUstu
                ? "tavanın üstünde — kupon dışı"
                : "listedeki en büyük ayrışma"}
              tur={evTavanUstu ? "uyari" : undefined}
            />
          </KpiIzgara>

          {suzulmus.length === 0 ? (
            /* §7.6: "Empty state tablo çerçevesinin içinde açıklanır" —
               kart ve başlığı ayakta kalır, içi §9.2'ye göre doldurulur. */
            <Kart baslik="Değer fırsatları" sag={tabloCipi}>
              {yanit.tazelik.cip !== "ok" ? (
                <BosDurum
                  ikon="deger"
                  baslik="Uygun seçim yok — fiyatlar bayat olabilir"
                  detay={
                    <>
                      {yanit.tazelik.metin}. Oran veya tahmin{" "}
                      {num(esikler?.oran_saat, 0)} saatten eskiyse o maç+market
                      değer analizine <b>hiç girmez</b>; asgari EV’yi düşürmek
                      bunu değiştirmez.
                    </>
                  }
                />
              ) : tarihSuzuluyor ? (
                /* §9.2: boş durum NEDENİNİ söyler. Tarih penceresi
                   açıkken "asgari EV'yi düşürün" tavsiyesi ölçülebilir
                   biçimde yanlış olabilir — pencerede hiç maç yoksa hiçbir
                   eşik onu değiştirmez. */
                <BosDurum
                  ikon="takvim"
                  baslik="Seçilen tarih aralığında uygun seçim yok"
                  detay={
                    <>
                      Pencere: <b>{aralikEtiketi(aralik)}</b>. Aralığı
                      genişletmeyi ya da “Tümü”ne dönmeyi deneyin; bu ekran
                      yalnız <b>başlamamış</b> maçları listeler.
                    </>
                  }
                />
              ) : (
                <BosDurum
                  ikon="deger"
                  baslik="Bu filtrelerle uygun seçim bulunamadı"
                  detay="Asgari EV’yi düşürmeyi, market kısıtını kaldırmayı veya lig eklemeyi deneyin; sezon arasında bu ekranın boş kalması normaldir."
                />
              )}
            </Kart>
          ) : (
            <div className="deger-govde">
              <Kart baslik="Değer fırsatları" sag={tabloCipi}>
                <div className="tablo-sar">
                  <table>
                    <thead>
                      {/* §7.6: sayısal kolonlar sağa hizalı (`sag`),
                          etiketler sola. Kolon sırası Özet ile aynı
                          başlıyor (Lig · Maç · Saat) — §2 ilke 5. */}
                      {/* Aktif sıralama kolon başlığında da GÖRÜNÜR:
                          `aria-sort` ekran okuyucuya, ok işareti göze.
                          Kontrolün kendisi filtre panelindedir — başlık
                          burada durumu SÖYLER, ikinci bir kontrol değildir. */}
                      <tr>
                        <th>Lig</th>
                        <th>Maç</th>
                        <th aria-sort={sira === "tarih" ? "ascending" : "none"}>
                          Saat{sira === "tarih" && " ↑"}
                        </th>
                        <th>Seçim</th>
                        <th className="sag">En iyi oran</th>
                        <th>Şirket</th>
                        <th className="sag">Model</th>
                        <th className="sag">Piyasa</th>
                        <th className="sag"
                            aria-sort={sira === "ev" ? "descending" : "none"}>
                          EV{sira === "ev" && " ↓"}
                        </th>
                        <th>Kapı</th>
                      </tr>
                    </thead>
                    <tbody>
                      {dilim.map((s) => {
                        const takimlar = ayirMac(s.mac);
                        return (
                        <tr
                          key={s.anahtar}
                          /* `maruz`: o maca ikinci kupon acilamaz, satir bir
                             AKSIYON degil — geri cekilir ama SIRA ve tum
                             degerler yerinde kalir (Ozet ile ayni kural,
                             Hakan karari 2026-08-13). SECILI satir bundan
                             etkilenmez: kullanici onu bilerek acmistir ve
                             detay panelinde `gate-why.expo` sebebi zaten
                             yaziyor. */
                          className={
                            "tiklanir" +
                            (s.maruziyet ? " maruz" : "") +
                            (s.anahtar === seciliAnahtar ? " secili" : "")
                          }
                          aria-current={s.anahtar === seciliAnahtar ? "true" : undefined}
                          tabIndex={0}
                          aria-label={`${s.mac}, ${s.secim_tam}, oran ${odds(s.oran)}, EV ${pct(s.ev, 1, true)}`}
                          onClick={() => { kullanici(); setSec(s.anahtar); }}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              kullanici();
                              setSec(s.anahtar);
                            }
                          }}
                        >
                          <td>
                            <span className="lg">
                              <LigArma lig={s.lig} boyut={16} />
                              <span className="muted nowrap">{s.lig_ad}</span>
                            </span>
                          </td>
                          {/* §12 + §7.6: iki satırlı maç hücresi, takım
                              armaları 18px. Arma eşleşmezse baş harfe düşer
                              (BULANIK EŞLEME YOK — Arma.tsx). */}
                          <td>
                            {takimlar ? (
                              <>
                                <div className="mac-satir">
                                  <Arma takim={takimlar[0]} lig={s.lig} boyut={18} />
                                  {takimlar[0]}
                                </div>
                                <div className="mac-satir">
                                  <Arma takim={takimlar[1]} lig={s.lig} boyut={18} />
                                  {takimlar[1]}
                                </div>
                              </>
                            ) : (
                              <div className="mac-satir">{s.mac ?? DASH}</div>
                            )}
                            {s.maruziyet && (
                              <MaruziyetRozeti kuponlar={s.acik_kuponlar} />
                            )}
                          </td>
                          <td className="mono muted nowrap">{damga(s.kickoff)}</td>
                          <td className="nowrap">{s.secim_tam}</td>
                          {/* §8.3: "oran cyan" — `.odds` mono/bold/cyan */}
                          <td className="sag odds">{odds(s.oran)}</td>
                          <td className="nowrap muted">{s.sirket_ad}</td>
                          <td className="sag mono">{pct(s.p_model, 0)}</td>
                          <td className="sag mono">{pct(s.p_market, 0)}</td>
                          {/* §8.3: "EV yeşil chip". Negatif varyant YOK:
                              liste `ev >= minEv` ile süzülüyor ve minEv
                              tabanı 0 — bu tabloda EV negatif olmaz. */}
                          <td className="sag">
                            <span className="ev-rozet">{pct(s.ev, 1, true)}</span>
                          </td>
                          <td className="nowrap">
                            {s.oynanabilir ? (
                              <Cip tur="ok" kucuk>Uygun</Cip>
                            ) : (
                              <Cip tur="muted" nokta={false} kucuk>Kupon dışı</Cip>
                            )}
                          </td>
                        </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {/* §7.6: "Pagination, satır sayısı ve toplam sonuç footer'da
                    gösterilir" — sayı eskiden yalnız sayfalayıcının içinde
                    duruyordu ve tek sayfalık listede hiç görünmüyordu. */}
                <div className="tablo-ozet">
                  <span className="mono">
                    {(gecerliSayfa - 1) * SAYFA_BOYU + 1}–
                    {Math.min(gecerliSayfa * SAYFA_BOYU, suzulmus.length)} /{" "}
                    {suzulmus.length} seçim
                  </span>
                  {sayfaAdet > 1 && (
                    // marginTop sıfırlanır: `.sayfalama` tek başına dururken
                    // tablodan ayrılmak için 10px alıyor, footer satırının
                    // İÇİNDE ise sol metne göre kayardı.
                    <div className="sayfalama" style={{ marginTop: 0 }}>
                      <button className="btn" disabled={gecerliSayfa <= 1}
                              aria-label="Önceki sayfa" title="Önceki sayfa"
                              onClick={() => { kullanici(); setSayfa(gecerliSayfa - 1); }}>‹</button>
                      <span className="mono">
                        {gecerliSayfa} / {sayfaAdet}
                      </span>
                      <button className="btn" disabled={gecerliSayfa >= sayfaAdet}
                              aria-label="Sonraki sayfa" title="Sonraki sayfa"
                              onClick={() => { kullanici(); setSayfa(gecerliSayfa + 1); }}>›</button>
                    </div>
                  )}
                </div>

                <Not>
                  <b>En iyi oran</b>, veritabanındaki şirketler arasındaki en
                  yüksek fiyattır — kendi platformunda bulunmayabilir; makas
                  Kuponlarım sayfasında ayrıca ölçülür.{" "}
                  {/* Bu cümle RUTİNİN kurallarını sayar; rutin değişince
                      BAYATLAR. 2026-08-14'te tarih ufku eklendi ve liste
                      eksik kalmıştı — sayı sabitlenmez, kabuktan gelir. */}
                  <b>Uygun</b> kapıdan geçti demektir, <b>kuponluk demek
                  değildir</b>: rutin maç başına tek seçim alır, asgari %2 EV
                  ister
                  {ufukGun ? `, yalnız ${ufukGun} gün içindeki maçları oynar` : ""},
                  pencere tavanı ve açık maruziyet ayrıca eler. Kupon
                  akışı <b>Kupon Öner</b> sayfasındadır.
                  {kapiEledi > 0 && (
                    <> Bu filtrede kapı {kapiEledi}/{mktSuzulmus.length} seçimi
                    eledi.</>
                  )}{" "}
                  Oran yaşı her istekte yeniden ölçülür; tahmin yaşı yalnız
                  tarama anında ölçülür.
                </Not>
              </Kart>

              {secili && <Detay s={secili} esikler={esikler} kasa={yanit.kasa} />}
            </div>
          )}

          <Kart
            baslik="Veri yazan işlemler"
            sag={<Cip tur="muted" nokta={false} kucuk>nerede yapılır</Cip>}
          >
            <div className="ikili">
              {yanit.mutasyonlar.map((m) => (
                <div key={m.ad} className="d-satir">
                  <span className="etiket">
                    {m.ad}
                    <span className="muted"> — {m.aciklama}</span>
                  </span>
                  <Cip tur="muted" nokta={false} kucuk>{m.yer}</Cip>
                </div>
              ))}
            </div>
          </Kart>
        </>
      )}
    </>
  );
}

function Detay({
  s, esikler, kasa,
}: {
  s: DegerSatiri;
  esikler: DegerYaniti["esikler"] | undefined;
  kasa: number | null;
}) {
  const takimlar = ayirMac(s.mac);
  return (
    <Kart
      sinif="detay-yapiskan"
      /* §12: seçim detayında takım arması 22px. `.lg` inline-flex'i sarmaya
         AÇILIR — detay başlığı `.tablo-sar` gibi kaydırılabilir bir kapta
         DEĞİL, uzun takım adında sayfayı yatay kaydırırdı (375px'te ölçülen
         hata sınıfı). */
      baslik={
        takimlar ? (
          <span className="lg" style={{ flexWrap: "wrap" }}>
            <Arma takim={takimlar[0]} lig={s.lig} boyut={22} />
            {takimlar[0]}
            <span className="muted">–</span>
            <Arma takim={takimlar[1]} lig={s.lig} boyut={22} />
            {takimlar[1]}
          </span>
        ) : (
          s.mac ?? DASH
        )
      }
      sag={
        <Cip tur={s.oynanabilir ? "ok" : "muted"} nokta={s.oynanabilir} kucuk>
          {s.oynanabilir ? "Uygun" : "Kupon dışı"}
        </Cip>
      }
    >
      <div className="detay-alt">
        {s.secim_tam} ·{" "}
        <span className="lg">
          <LigArma lig={s.lig} boyut={16} />
          {s.lig_ad}
        </span>{" "}
        · {damga(s.kickoff)}
      </div>

      {/* §8.3: "Model, piyasa ve harman olasılıkları aynı ölçekte yatay
          barlarla karşılaştırılır" */}
      <Bar ad="Model" v={s.p_model} />
      <Bar ad="Piyasa (marjsız)" v={s.p_market} />
      <Bar ad="Harman" v={s.p_est} vurgu />

      <div className="ikili" style={{ marginTop: 10 }}>
        {/* §8.3 renk semantiği: oran cyan, EV yeşil chip; kalanlar nötr
            mono kalır (§7.2'nin "gereksiz yere birden fazla vurgu rengi
            kullanılmaz" ilkesi detay panelinde de geçerli). */}
        <DSatir ad="En iyi oran" deger={<span className="odds">{odds(s.oran)}</span>} />
        <DSatir ad="Şirket" deger={s.sirket_ad} />
        <DSatir ad="EV" deger={<span className="ev-rozet">{pct(s.ev, 1, true)}</span>} />
        <DSatir ad="Kelly/8" deger={pct(s.kelly8, 2)} />
        <DSatir ad="Taban oran" deger={odds(s.taban_oran)} />
        <DSatir
          ad="Oran tazeliği"
          deger={s.oran_yasi_saat == null ? DASH
            : `tarama anında ${num(s.oran_yasi_saat, 1)} sa`}
        />
        {kasa != null && (
          <DSatir
            ad="Önerilen bahis"
            deger={s.pay_tl == null ? DASH
              : s.pay_tl === 0 ? "min altı — oynanmaz" : tl(s.pay_tl)}
          />
        )}
      </div>

      {s.kapi_gerekce && (
        <div className="gate-why">
          <div className="gate-baslik">Neden kupon dışı?</div>
          {s.kapi_gerekce}
          <Not>
            Kapılar 2022-25 ROI backtestinden türetilmiştir ve yeni kanıt
            olmadan gevşetilmez.
          </Not>
        </div>
      )}

      {s.maruziyet && (
        <div className="gate-why expo">
          <div className="gate-baslik">Açık maruziyet</div>
          {/* 2026-09-05 (Hakan): hangi kuponun/secimin acik oldugu yazilir —
              rozet mac bazli, bu satirin secimi oynanmis DEGIL. */}
          {acikKuponMetni(s.acik_kuponlar) ? (
            <>
              Bu maçta zaten açık bir kupon var:{" "}
              <span className="mono">{acikKuponMetni(s.acik_kuponlar)}</span>{" "}
              — bu seçim değil.{" "}
            </>
          ) : (
            <>Bu maçta zaten açık bir kupon var.{" "}</>
          )}
          Aynı maça ikinci kupon açılmaz — bu bir kabul kapısı değil, portföy
          kuralıdır.
        </div>
      )}

      {!s.mac_en_iyisi && (
        <Not>
          Rutin maç başına tek seçim alır; bu maçta daha yüksek EV’li başka bir
          seçim var.
        </Not>
      )}

      {esikler && s.market === "1x2" && (
        <Not>
          Maç sonucu kapısı: yalnız {odds(esikler.max_oran_1x2)} altı oranlar,
          EV tavanı {pct(esikler.max_ev, 0)}.
        </Not>
      )}
    </Kart>
  );
}

/** Olasılık karşılaştırma barı (§8.3): sol etiket / ortak ölçekli yol /
 *  sağ mono değer. Ui'daki `Pbar` ile KARIŞTIRILMAZ — o bir ilerleme
 *  göstergesidir (hedefe ne kadar kalındı), bu üç seriyi AYNI ölçekte
 *  yan yana okutan bir karşılaştırmadır ve sol etiket kolonu şart. */
function Bar({ ad, v, vurgu }: { ad: string; v: number | null; vurgu?: boolean }) {
  const yuzde = Math.max(0, Math.min(100, (v ?? 0) * 100));
  return (
    <div className="bar-satir">
      <span className="etiket">{ad}</span>
      <div
        className="bar-yol"
        role="meter"
        aria-label={ad}
        aria-valuenow={Math.round(yuzde)}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div
          className={"bar-dolgu " + (vurgu ? "poz" : "notr")}
          style={{ left: 0, width: `${yuzde}%` }}
        />
      </div>
      <span className="deger mono">{pct(v, 1)}</span>
    </div>
  );
}
