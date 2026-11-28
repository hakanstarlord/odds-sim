import { useEffect, useState } from "react";
import { api, ApiHata, type VeriYonetimi } from "../api";
import { LigArma } from "../bilesenler/Arma";
import KanitEsikleri from "../bilesenler/KanitEsikleri";
import {
  Bant, BolumBasligi, BosDurum, Cip, DSatir, Kart, Kpi, KpiIzgara, Not, Pbar,
  SayfaBasligi, TumunuGoruntule, Yukleniyor, type DurumTuru, cipTuru,
} from "../bilesenler/Ui";
import { DASH, damga, num, pct } from "../fmt";

/** Veri Yönetimi (DESIGN.md §8.8).
 *
 * Sayfa sırası §8.8'in "Yapı" listesini birebir izler: başlık + genel sistem
 * durumu → dört KPI → kapsam tablosu → güncelleme işlemi kartları → aylık
 * kota → son işlemler. Kota bir dönem işlerin ÜSTÜNDEydi; sıra keyfi değil,
 * operasyon konsolunun okuma sırasıdır (önce "ne durumdayım", sonra "ne
 * yapabilirim", en son "ne oldu").
 *
 * KANIT EŞİKLERİ KARTI (2026-09-05, Hakan kararı): Özet'ten buraya taşındı,
 * kapsam tablosunun ALTINDA — "ne durumdayım" okumasının parçasıdır, aksiyon
 * değil. §8.8'de YOKTUR (kart 2026-09-03'te spek dışı eklenmişti); DESIGN.md
 * Hakan'ın onaylı belgesidir, tek taraflı düzenlenmez. Yalnız yüzey taşındı:
 * satırlar `/api/veri-yonetimi.esikler`ten gelir, odds_sim/esikler.py ve
 * sabitleri DEĞİŞMEDİ (bilesenler/KanitEsikleri.tsx).
 *
 * §8.8: "Bu sayfa operasyon konsoludur; dekorasyon minimumdur."
 */

/** kabukTazele (M6): oran cek / tahmin uret / sonuc isle KENAR CUBUGUNU
 *  degistirir (son oran cekimi, tazelik cipi, son tahmin). Kabuk bir kez
 *  cekiliyordu, yani bu sayfa mutasyonu yapip "tamam" derken cubuk hala
 *  eski damgayi gosteriyordu. */
export default function Veri({ kabukTazele }: { kabukTazele?: () => void }) {
  const [d, setD] = useState<VeriYonetimi | null>(null);
  const [hata, setHata] = useState<string | null>(null);
  const [yenile, setYenile] = useState(0);

  useEffect(() => {
    api
      .veriYonetimi()
      .then((y) => {
        setD(y);
        // Yeniden denemede eski bant kalmamali; yoksa "Yeniden dene"
        // basarili olsa bile hata ekranda durur.
        setHata(null);
      })
      // §9.5: kullanici dostu mesaj, teknik ayrinti/stack trace YOK.
      // `String(e)` ham Error metnini basiyordu.
      .catch((e: unknown) =>
        setHata(e instanceof ApiHata
          ? e.detay
          : "Veri alınamadı — bağlantıyı kontrol edin."));
  }, [yenile]);

  // §6: baslik SOLDA, durum cipi SAG USTTE. Cip KISA olmali; `warn`
  // metni ("Oranlar kısmen taze: 3/6 lig — en eskisi 41 sa") cipe
  // sigmaz, tam hali BANTTA kalir. ok/muted metinleri sunucudan AYNEN
  // gelir (tek kaynak panel.freshness_status).
  //
  // KISALTMA ARTIK SUNUCUDAN (2026-08-14): burada "Kısmi tazelik" diye
  // ELDE yazilmisti ve kenar cubugu ayni durumu baska sozcukle
  // soyleyecekti. `tazelik.kisa` panel.freshness_short'tan gelir, yani
  // cip TURUNUN metin karsiligidir ve renkten ayrisamaz.
  const tazelikKisa = d
    ? (d.tazelik.cip === "warn" ? d.tazelik.kisa : d.tazelik.metin)
    : "";

  return (
    <>
      <SayfaBasligi
        baslik="Veri Yönetimi"
        alt={
          <>
            Kapsam, tazelik, kota ve kanıt eşikleri durumu. Oran çekme, tahmin
            üretme ve sonuç
            işleme <strong>bu sayfada</strong>; kupon kaydı{" "}
            <strong>Kupon Öner</strong> sayfasında.
          </>
        }
        sag={
          d && (
            <Cip tur={cipTuru(d.tazelik.cip)}>{tazelikKisa}</Cip>
          )
        }
      />

      {hata && (
        <Bant tur="hata">
          {hata}{" "}
          {/* §9.5: hata mesaji tek basina yetmez, YENIDEN DENE aksiyonu ister */}
          <button
            type="button"
            className="btn"
            style={{ marginLeft: 8 }}
            onClick={() => setYenile((n) => n + 1)}
          >
            Yeniden dene
          </button>
        </Bant>
      )}
      {/* §9.1: nihai bilesenin boyutunu koruyan iskelet — tek satirlik
          "Yükleniyor…" metni veri gelince sayfayi ziplatiyordu. */}
      {!d && !hata && (
        <div style={{ display: "grid", gap: 16 }}>
          <Yukleniyor boy={104} />
          <Yukleniyor boy={300} />
        </div>
      )}

      {d && (
        <>
          {/* §7.2: KPI karti ikon tasir. Ikon secimi v1 ile AYNI
              (app.py scoreboard icons=["veri","tahmin","kure","saat"]) —
              iki panel ayni metrigi farkli ikonla gostermemeli. */}
          <KpiIzgara>
            <Kpi
              etiket="Aktif lig"
              ikon="kure"
              deger={String(d.sayaclar.aktif_lig)}
              alt="alt ligler hariç"
            />
            <Kpi
              etiket="Oran kaydı"
              ikon="veri"
              deger={num(d.sayaclar.oran_kaydi, 0)}
              alt="closing dahil"
            />
            <Kpi
              etiket="Tahmin kaydı"
              ikon="tahmin"
              deger={num(d.sayaclar.tahmin_kaydi, 0)}
            />
            <Kpi
              etiket="Sonuç bekleyen"
              ikon="saat"
              deger={String(d.sayaclar.bekleyen_sonuc)}
              alt={
                <>
                  kickoff geçti, skor yok
                  {/* "Sonuc isledim -> ne oldu?" akisi burada kapanir:
                      sayac bir SAYI verir, Sonuclar sayfasi GEREKCEYI. */}
                  <TumunuGoruntule sayfa="sonuclar" etiket="Sonuçlar" />
                </>
              }
              tur={d.sayaclar.bekleyen_sonuc > 0 ? "uyari" : undefined}
            />
          </KpiIzgara>

          {/* Bant YALNIZ tazelik `ok` DEGILKEN cizilir: durum zaten sag ust
              cipte yaziyor ve §3.2 turuncuyu "normal bilgilendirme"de
              yasakliyor. `muted` (fikstur yok) bir UYARI degil BAGLAM
              bildirimidir — bant turu de onu soyler. */}
          {d.tazelik.cip !== "ok" && (
            <Bant tur={d.tazelik.cip === "warn" ? "uyari" : "bilgi"}>
              {d.tazelik.metin}
            </Bant>
          )}

          <Kart
            baslik="Lig kapsamı"
            sag={
              <Cip tur="muted" nokta={false} kucuk>
                {d.kapsam.length} lig
              </Cip>
            }
          >
            {d.kapsam.length === 0 ? (
              // §9.2: neden bos oldugu aciklanir + sonraki aksiyon
              <BosDurum
                ikon="kure"
                baslik="Kapsam verisi yok"
                detay="Henüz hiçbir ligde maç kaydı yok. Fikstür ve oranlar aşağıdaki güncelleme işlemleriyle çekilir."
              />
            ) : (
              <div className="tablo-sar">
                <table>
                  <thead>
                    <tr>
                      <th>Lig</th>
                      <th>Durum</th>
                      <th className="sag">Bitmiş</th>
                      <th className="sag">Yaklaşan</th>
                      <th className="sag">Oranlı</th>
                      <th className="sag">Tahminli</th>
                      <th>Oran kapsamı</th>
                      <th>Son çekim</th>
                      <th>İlk kayıt</th>
                      <th>Son kayıt</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.kapsam.map((k) => {
                      // "Oran KAPSAMI" — tazelik DEGIL (Codex'in adlandirma
                      // bulgusu, v1'de de duzeltilmisti). Yaklasan maci
                      // olmayan ligde oran YOK degil, YUKUMLULUK yok.
                      const yukumlu = k.bekleyen > 0;
                      const kaps = yukumlu ? k.oranli / k.bekleyen : null;
                      const yas = k.cekim_yasi_saat;
                      const bayat = yas != null && yas > d.tazelik.esik_saat;
                      // §8.8: kapsam "Güncel / Kısmi / Eksik" durumlarini
                      // ACIKCA ayirir; §9.4: kismi veri yesil basari gibi
                      // gosterilmez. Esikler v1 ile birebir.
                      const durum: { tur: DurumTuru; metin: string } =
                        !yukumlu
                          ? { tur: "muted", metin: "Fikstür yok" }
                          : kaps != null && kaps >= 0.99
                            ? { tur: "ok", metin: "Oran tam" }
                            : kaps
                              ? { tur: "warn", metin: "Kısmi oran" }
                              : { tur: "bad", metin: "Oran yok" };
                      return (
                        <tr key={k.lig}>
                          {/* §12: lig armasi tabloda 24px, satir ici 18px.
                              Arma tablosunda olmayan lig icin LigArma hic
                              cizmez (bulanik esleme YOK). Ham kod adin
                              yerine gecmez (§13), yaninda muted durur. */}
                          <td className="nowrap">
                            <span className="lg">
                              <LigArma lig={k.lig} boyut={20} />
                              {k.ad}
                              <span className="mono muted"> · {k.lig}</span>
                            </span>
                          </td>
                          <td>
                            <Cip tur={durum.tur} kucuk nokta={durum.tur !== "muted"}>
                              {durum.metin}
                            </Cip>
                          </td>
                          <td className="sag">{num(k.bitmis, 0)}</td>
                          <td className="sag">
                            {k.bekleyen ? num(k.bekleyen, 0) : DASH}
                          </td>
                          <td className="sag">
                            {k.oranli ? num(k.oranli, 0) : DASH}
                          </td>
                          <td className="sag">
                            {k.tahminli ? num(k.tahminli, 0) : DASH}
                          </td>
                          {/* §8.8: "Kapsam progress'i oran tazeligi ile ayni
                              satirdadir" + §7.7: yuzde barin ICINE
                              sikistirilmaz, aria-value* saglanir. */}
                          <td>
                            {kaps == null ? (
                              <span className="muted">{DASH}</span>
                            ) : (
                              <Pbar
                                oran={kaps}
                                ok={kaps >= 0.99}
                                etiket={pct(kaps, 0)}
                              />
                            )}
                          </td>
                          {/* §9.3: bayat veri turuncu ile isaretlenir ve
                              RENK TEK BASINA anlam tasimaz — metin de "bayat"
                              der. `cekim_yasi_saat == null` TEK BASINA "hic
                              cekilmemis" DEMEZ: yaklasan maci olmayan lig
                              sozluge hic girmiyor (panel.league_fetch_ages),
                              ayrim `bekleyen` ile yapilir. */}
                          <td className="nowrap sag">
                            {yas == null ? (
                              yukumlu ? (
                                <Cip tur="bad" kucuk>Hiç çekilmemiş</Cip>
                              ) : (
                                <span className="muted">{DASH}</span>
                              )
                            ) : (
                              <span className={bayat ? "uyari-metin" : undefined}>
                                {num(yas, 1)} sa{bayat ? " · bayat" : ""}
                              </span>
                            )}
                          </td>
                          <td className="mono nowrap">{damga(k.ilk, false)}</td>
                          <td className="mono nowrap">{damga(k.son, false)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <Not>
              <strong>Oran kapsamı</strong> = yaklaşan maçlardan oranı
              çekilmiş olanların payı — kapsam ≠ tazelik; tazelik son çekimin
              yaşıdır ve eşiği {d.tazelik.esik_saat} saattir (bu eşiği geçen
              maç+market değer analizine hiç girmez). “Tahminli” = tahmini{" "}
              <em>olan</em> maç sayısı; güncel model etiketiyle üretildiği
              anlamına gelmez. Yaklaşan maçı olmayan lig tazelik yükümlülüğü
              taşımaz.
            </Not>
          </Kart>

          {/* Kanıt eşikleri — 2026-09-05'te Özet'ten taşındı (bkz. dosya
              başlığı). Kapı değil sayaç; satırlar sunucudan, SPA sayı
              üretmez. Satır yoksa bileşen hiç çizilmez. */}
          <KanitEsikleri satirlar={d.esikler} />

          <Isler
            d={d}
            tazele={() => {
              setYenile((n) => n + 1);
              kabukTazele?.();
            }}
          />

          <div className="ikili-izgara">
            <Kart
              baslik="Aylık kota"
              sag={
                // §7.5: durum yalniz renkle verilmez — metin de degisir.
                // Bir donem bayat olcum de "ölçüm" yaziyordu.
                <Cip
                  tur={d.kota.bayat ? "warn" : d.kota.mod === "olcum" ? "ok" : "muted"}
                  nokta={d.kota.bayat}
                  kucuk
                >
                  {d.kota.bayat
                    ? "Ölçüm bayat"
                    : d.kota.mod === "olcum"
                      ? "Ölçüm"
                      : "Plan tahmini"}
                </Cip>
              }
            >
              {d.kota.mod === "olcum" ? (
                <>
                  <div className="kota-buyuk mono">
                    {num(d.kota.kalan, 0)}{" "}
                    <span className="muted">/ {num(d.kota.tavan, 0)}</span>
                  </div>
                  {/* §8.8: "Aylik kota hem sayi hem progress ile gosterilir."
                      YALNIZ olcum modunda: plan modunda cubuk cizmek
                      olculmemis bir kalan sayisi ima ederdi. */}
                  {d.kota.kalan != null && d.kota.tavan > 0 && (
                    <Pbar
                      oran={d.kota.kalan / d.kota.tavan}
                      etiket={pct(d.kota.kalan / d.kota.tavan, 0)}
                    />
                  )}
                  <div className="ikili" style={{ marginTop: 12 }}>
                    <DSatir ad="Kullanılan" deger={num(d.kota.kullanilan, 0)} />
                    <DSatir
                      ad="Ölçüm zamanı"
                      deger={
                        d.kota.olcum_zamani
                          ? damga({ iso: d.kota.olcum_zamani, tam: true })
                          : DASH
                      }
                    />
                  </div>
                  {d.kota.bayat && (
                    <Not>
                      <span className="uyari-metin">
                        Ölçüm {d.kota.bayat_esik_saat} saatten eski
                      </span>{" "}
                      — sağlayıcı başlığı son çekimden geliyor, aradaki
                      kullanım burada görünmez.
                    </Not>
                  )}
                </>
              ) : (
                <>
                  <div className="kota-buyuk mono muted">{DASH}</div>
                  <Not>
                    Henüz ölçüm yok (sağlayıcı başlığı ilk oran çekiminde
                    yazılır). Plan tahmini: ayda ~{d.kota.plan_tahmini} /{" "}
                    {d.kota.tavan} istek. <strong>Uydurma bir kalan sayısı
                    gösterilmez.</strong>
                  </Not>
                </>
              )}
            </Kart>

            <Kart baslik="Off-host yedek">
              {d.yedek.var ? (
                <>
                  <div className="ikili">
                    <DSatir
                      ad="Yaş"
                      deger={
                        d.yedek.yas_saat == null
                          ? DASH
                          : `${num(d.yedek.yas_saat, 1)} sa`
                      }
                    />
                    <DSatir
                      ad="Damga"
                      deger={
                        d.yedek.damga
                          ? damga({ iso: d.yedek.damga, tam: true })
                          : DASH
                      }
                    />
                  </div>
                </>
              ) : (
                <BosDurum
                  ikon="katman"
                  baslik="Kurulum bekliyor"
                  detay="Yedek damgası yok — bu bir arıza değil, henüz kurulmamış demektir."
                />
              )}
            </Kart>
          </div>

          {/* §8.8 madde 6: "Son islemler" bir TABLODUR (is / zaman / kapsam /
              durum). SURE KOLONU YOK ve bu bilincli: sure hicbir yerde
              olculmuyor, uydurulmaz (v1'in belgeli durusu). */}
          <Kart baslik="Son işlemler">
            <div className="tablo-sar">
              <table>
                <thead>
                  <tr>
                    <th>İş</th>
                    <th>Son kayıt zamanı</th>
                    <th>Kapsam</th>
                    <th>Durum</th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    {
                      ad: "Oranları çek",
                      zaman: d.damgalar.son_oran_cekimi,
                      saatli: true,
                      kapsam: `${num(d.sayaclar.oran_kaydi, 0)} oran`,
                    },
                    {
                      ad: "Tahmin üret",
                      zaman: d.damgalar.son_tahmin,
                      saatli: true,
                      kapsam: `${num(d.sayaclar.tahmin_kaydi, 0)} tahmin`,
                    },
                    {
                      ad: "Sonuçları işle",
                      zaman: d.damgalar.son_sonuc,
                      saatli: false,
                      kapsam: "settlement girdisi",
                    },
                    {
                      /* P-09: rutinin SONUNA kadar kostugunun kaniti. Ustteki
                         uc damga taze olsa bile bu ilerlememisse rutin ortada
                         patlamistir (kupon/settlement adimlari kosmamistir). */
                      ad: "Günlük rutin tamamlandı",
                      zaman: d.damgalar.son_daily_tamam,
                      saatli: true,
                      kapsam: "daily'nin son adımı",
                    },
                  ].map((s) => (
                    <tr key={s.ad}>
                      <td className="nowrap">{s.ad}</td>
                      <td className="mono nowrap">{damga(s.zaman, s.saatli)}</td>
                      <td className="muted">{s.kapsam}</td>
                      <td>
                        <Cip
                          tur={s.zaman ? "ok" : "muted"}
                          kucuk
                          nokta={Boolean(s.zaman)}
                        >
                          {s.zaman ? "Kayıt var" : "Kayıt yok"}
                        </Cip>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Not>
              Bu tablo ayrı bir iş günlüğü tablosundan değil, veritabanındaki
              gerçek zaman damgalarından türetilir; <strong>süre
              ölçülmüyor</strong>, uydurulmaz. “Sonuçları işle” satırındaki
              zaman işin koşma anı değil, sonucu işlenmiş en yeni maçın
              başlama anıdır. Hata ayrıntısı sunucudaki günlük dosyasındadır.
            </Not>
          </Kart>

          <Kart
            baslik="Veri yazan işlemler"
            sag={
              <Cip tur="muted" nokta={false} kucuk>
                nerede yapılır
              </Cip>
            }
          >
            <Not>
              Aşağıdaki işler <strong>denetim günlüğü, iş kilidi ve
              cooldown</strong> zincirinden geçer. Sabah rutini (09:00)
              üçünü de zaten kendiliğinden koşar; buradaki düğmeler elle
              müdahale yoludur. Okuma bağlantısı
              <span className="mono"> query_only</span> ile açılır.
            </Not>
            <div className="ikili">
              {d.mutasyonlar.map((m) => (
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
          </Kart>
        </>
      )}
    </>
  );
}

/** Uzun süren işler (faz 2b). SENKRON çağrı — v1 de böyleydi.
 *
 * Gerçek süreler HİÇ ölçülmedi (bu düğmeler canlıda hiç basılmamıştı), bu
 * yüzden iş modeli (başlat + durum sorgula) KURULMADI: ölçülmemiş bir
 * soruna mimari kurmak projenin kendi disiplinine aykırı olurdu. Buton
 * basılıyken devre dışı ve "sürüyor" der; istek uzun sürerse tarayıcı
 * bekler. İlk kullanımlardan sonra denetim günlüğü attempt→succeeded
 * farkını verir ve iş modeli ancak o sayılar gerektirirse kurulur.
 *
 * KOTA GÖRÜNÜR: her düğme kaç istek harcayacağını ÖNCEDEN yazar (aylık
 * tavan sunucudan gelir, `kota.tavan`; burada sayı sabitlenmez — eski
 * "bütçe 500" ifadesi 2026-08-24 plan değişikliğiyle bayatlamıştı) —
 * v1'in kalıbı, sayı gizlenmez.
 *
 * §8.8: her iş AYRI karttır ve "seçili lig, maliyet, son çalışma"yı
 * gösterir; yüksek maliyette maliyet çipi turuncuya döner (eşikler v1 ile
 * birebir: oran çekmede 6, sonuç işlemede 4 lig). Ayrı bir ONAY adımı bu
 * turun dışında bırakıldı — o bir iş akışı değişikliğidir.
 */
function Isler({ d, tazele }: { d: VeriYonetimi; tazele: () => void }) {
  // Varsayılan: oran sağlayıcısında karşılığı olan TÜM ligler. Kapsam
  // tablosundaki lig kodları kaynaktır; sağlayıcıda karşılığı olmayan lig
  // sunucuda 422 alır (sessizce atlanmaz).
  const ligler = d.kapsam.map((k) => ({ kod: k.lig, ad: k.ad }));
  const [secili, setSecili] = useState<string[]>(ligler.map((l) => l.kod));
  const [mesgul, setMesgul] = useState<string | null>(null);
  const [hata, setHata] = useState<{ tur: "uyari" | "hata"; metin: string } | null>(
    null,
  );
  const [mesaj, setMesaj] = useState<string | null>(null);

  const cagir = (ad: string, p: () => Promise<unknown>, ozet: (y: never) => string) => {
    setMesgul(ad);
    setHata(null);
    setMesaj(null);
    p()
      .then((y) => {
        setMesaj(ozet(y as never));
        tazele();
      })
      // Sunucunun KURAL REDDI (422/429/409) bir hata degil UYARIDIR ve
      // kullaniciya AYNEN gosterilir; beklenmeyen 5xx ve ag hatasi §9.5
      // dilinde, teknik ayrinti olmadan.
      .catch((e: unknown) =>
        setHata(
          e instanceof ApiHata
            ? { tur: e.status >= 500 ? "hata" : "uyari", metin: e.detay }
            : { tur: "hata", metin: "İstek tamamlanamadı — bağlantıyı kontrol edin." },
        ),
      )
      .finally(() => setMesgul(null));
  };

  const n = secili.length;
  const kilit = mesgul !== null || n === 0;
  // §9.6: "Neden devre disi oldugu tooltip veya yardimci metinle aciklanir."
  const kilitNeden = mesgul
    ? `${mesgul} sürüyor — bitene kadar diğer işler kilitli.`
    : n === 0
      ? "En az bir lig seçin."
      : undefined;

  return (
    <>
      <BolumBasligi not={mesgul ? `${mesgul} sürüyor…` : `${n} lig seçili`}>
        Güncelleme işlemleri
      </BolumBasligi>

      {hata && <Bant tur={hata.tur}>{hata.metin}</Bant>}
      {mesaj && <Bant tur="ok">{mesaj}</Bant>}

      <Kart>
        <Not>
          Seçili ligler için çalışır. Sabah rutini (09:00) üçünü de zaten
          koşar; bunlar elle müdahale yoludur. Uzun sürebilir — istek bitene
          kadar düğmeler kilitli kalır.
        </Not>
        {/* §13: ic kod adi ("E0", "SP1") kullaniciya TEK BASINA gosterilmez;
            okunur lig adi ve armasi (§12) esas, kod baslikta durur. */}
        <div className="lig-secici" role="group" aria-label="Ligler">
          {ligler.map((l) => (
            <button
              key={l.kod}
              type="button"
              className={"cip" + (secili.includes(l.kod) ? " secili" : "")}
              aria-pressed={secili.includes(l.kod)}
              title={`${l.ad} · ${l.kod}`}
              onClick={() =>
                setSecili((s) =>
                  s.includes(l.kod) ? s.filter((x) => x !== l.kod) : [...s, l.kod],
                )
              }
            >
              <LigArma lig={l.kod} boyut={18} />
              {l.ad}
            </button>
          ))}
        </div>
        {n === 0 && (
          <Not>
            <span className="uyari-metin">En az bir lig seçin</span> — işler
            yalnız seçili liglerde çalışır, bu yüzden düğmeler kilitli.
          </Not>
        )}
      </Kart>

      <div className="is-izgara">
        <Kart
          baslik="Oranları çek"
          sag={
            <Cip tur={n > 6 ? "warn" : "muted"} nokta={n > 6} kucuk>
              {n} istek
            </Cip>
          }
        >
          <Not>Seçili liglerden güncel oran verilerini çeker.</Not>
          <DSatir ad="Seçili lig" deger={String(n)} />
          <DSatir ad="API maliyeti" deger={`${n} istek`} />
          <DSatir ad="Son çalışma" deger={damga(d.damgalar.son_oran_cekimi)} />
          <button
            type="button"
            className="btn btn-birincil"
            style={{ width: "100%", textAlign: "center", marginTop: 12 }}
            disabled={kilit}
            title={kilitNeden}
            aria-busy={mesgul === "Oran çekme"}
            onClick={() =>
              cagir("Oran çekme", () => api.oranCek(secili), (y: {
                lig_sayisi: number;
              }) => `Oranlar güncellendi (${y.lig_sayisi} lig).`)
            }
          >
            {/* §7.3: yukleme sirasinda genislik degismez (dugme kart
                genisligindedir) ve FIIL kullanilir. */}
            {mesgul === "Oran çekme"
              ? "Oranlar çekiliyor…"
              : `Oranları çek (${n} istek)`}
          </button>
        </Kart>

        <Kart
          baslik="Tahmin üret"
          sag={
            <Cip tur="ok" nokta={false} kucuk>
              0 istek
            </Cip>
          }
        >
          <Not>Model ile yaklaşan maçların tahminlerini üretir.</Not>
          <DSatir ad="Seçili lig" deger={String(n)} />
          <DSatir ad="API maliyeti" deger="0 istek" tur="pozitif" />
          <DSatir ad="Son çalışma" deger={damga(d.damgalar.son_tahmin)} />
          <button
            type="button"
            className="btn"
            style={{ width: "100%", textAlign: "center", marginTop: 12 }}
            disabled={kilit}
            title={kilitNeden}
            aria-busy={mesgul === "Tahmin üretme"}
            onClick={() =>
              cagir("Tahmin üretme", () => api.tahminUret(secili), (y: {
                lig_sayisi: number;
              }) => `${y.lig_sayisi} ligin tahmini güncellendi.`)
            }
          >
            {mesgul === "Tahmin üretme"
              ? "Tahminler üretiliyor…"
              : "Tahmin üret (0 istek)"}
          </button>
        </Kart>

        <Kart
          baslik="Sonuçları işle"
          sag={
            <Cip tur={n > 4 ? "warn" : "muted"} nokta={n > 4} kucuk>
              {2 * n} istek
            </Cip>
          }
        >
          <Not>Maç sonuçlarını işler ve kupon yerleşimi yapar.</Not>
          <DSatir ad="Bekleyen maç" deger={String(d.sayaclar.bekleyen_sonuc)} />
          <DSatir ad="API maliyeti" deger={`${2 * n} istek`} />
          <DSatir
            ad="Son işlenen sonuç"
            deger={damga(d.damgalar.son_sonuc, false)}
          />
          <button
            type="button"
            className="btn"
            style={{ width: "100%", textAlign: "center", marginTop: 12 }}
            disabled={kilit}
            title={kilitNeden}
            aria-busy={mesgul === "Sonuç işleme"}
            onClick={() =>
              cagir("Sonuç işleme", () => api.sonucIsle(secili), (y: {
                mac: number; ayak: number; kupon: number; void: number;
              }) =>
                `${y.mac} maç sonucu işlendi; ${y.ayak} ayak çözüldü, ` +
                `${y.kupon} kupon kapandı` +
                (y.void ? `, ${y.void} maç iptal sayıldı` : "") + ".")
            }
          >
            {mesgul === "Sonuç işleme"
              ? "Sonuçlar işleniyor…"
              : `Sonuçları işle (${2 * n} istek)`}
          </button>
        </Kart>
      </div>
    </>
  );
}
