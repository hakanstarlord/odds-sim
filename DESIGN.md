<!--
KAYNAK NOTU (2026-07-26)
Bu belge, 2026-07-18 tarihli ilk "Deep Tech Betting System" taslaginin
yerini alir; onayli gorsel spesifikasyon surumu 1.0'dir. Referans ekran
goruntuleri (sekiz PNG) bilerek depoya ALINMADI — her biri ~1,5 MB ve
deploy_server.bat arsivini gereksiz sisirirdi. Goruntuler Hakan'in
makinesinde Desktop/yeni_panel/ altindadir.

Uygulama durumu: 1. asama (Streamlit panelinde tasarim sistemi)
2026-07-26'da uygulandi — kapsam, kabul kriterleri ve Streamlit'te
YAPILAMAYANLARIN durust listesi icin
raporlar/arayuz_uygulama_plani_2026-07-26.md.
-->

---
name: Odds Simulator - Deep Tech Analytics UI
version: "1.0"
status: approved-visual-specification
language: tr-TR
referenceViewport:
  desktop: "1536x1024"
  wide: "1672x941"
colors:
  background: "#0B0E11"
  sidebar: "#0A0D10"
  surfaceLow: "#11161B"
  surface: "#15191E"
  surfaceHigh: "#1D232A"
  border: "#2B3336"
  borderStrong: "#3B494B"
  text: "#EAEFF3"
  textSecondary: "#B9CACB"
  textMuted: "#849495"
  primary: "#00F0FF"
  positive: "#00E676"
  warning: "#FFB000"
  negative: "#FF3D00"
typography:
  ui: "Inter"
  data: "JetBrains Mono"
layout:
  sidebarDesktop: "240px"
  contentMax: "none; fluid"
  gridColumns: 12
  gridGap: "16px"
  pagePaddingDesktop: "24px 32px 28px"
radius:
  control: "6px"
  card: "12px"
  panel: "14px"
---

# Odds Simulator Tasarım Sistemi

Bu belge, `yeni_panel/` klasöründeki sekiz onaylı ekranın ortak görsel ve etkileşim dilini uygulanabilir bir ürün spesifikasyonuna dönüştürür. Görseller tasarım referansıdır; veri hesapları, iş kuralları ve gösterilecek gerçek değerler uygulamanın model/API katmanından gelmelidir.

## 1. Referans ekranlar

| Sayfa | Referans dosya | Ana amaç |
|---|---|---|
| Özet | [`özet.png`](./özet.png) | Günlük durum, fırsatlar, model sağlığı ve kupon özeti |
| Tahminler | [`tahminler.png`](./tahminler.png) | Olasılık tablosu, skor matrisi ve maç detayı |
| Değer Analizi | [`değer_analizi.png`](./değer_analizi.png) | Model-piyasa karşılaştırması ve EV taraması |
| Kupon Öner | [`kupon_öner.png`](./kupon_öner.png) | Kombine ve tek maç önerilerinin seçilmesi |
| Kuponlarım | [`kuponlarım.png`](./kuponlarım.png) | Açık/sonuçlanmış kuponlar ve performans takibi |
| Bütçe | [`bütçe.png`](./bütçe.png) | Kasa, risk ve aylık sonuç dağılımı |
| Takım Güçleri | [`takım_güçleri.png`](./takım_güçleri.png) | Hücum-savunma dereceleri ve takım detayı |
| Veri Yönetimi | [`veri_yönetimi.png`](./veri_yönetimi.png) | Veri kapsamı, güncelleme işleri ve operasyon geçmişi |

### Referansların kullanım sırası

1. Bu `DESIGN.md` içindeki semantik ve davranış kuralları.
2. İlgili sayfanın PNG referansı.
3. Gerçek veri modeli, hesaplama kuralları ve erişilebilirlik gereksinimleri.

PNG içindeki yapay üretim kaynaklı yazım, oran, tarih veya veri tutarsızlıkları uygulamaya taşınmamalıdır.

## 2. Ürün karakteri

Odds Simulator bir casino veya klasik bahis sitesi gibi görünmemelidir. Ürün karakteri:

- Profesyonel futbol analitiği terminali
- Finansal işlem ekranı disiplini
- Yoğun fakat taranabilir veri sunumu
- Model belirsizliğini saklamayan güvenilir karar desteği
- Uzun süreli düşük ışık kullanımına uygun koyu arayüz

### Tasarım ilkeleri

1. **Veri önce gelir.** Dekoratif öğeler tablo, grafik ve sayısal değerlerle rekabet etmez.
2. **Renk semantiktir.** Cyan etkileşimi, yeşil doğrulanmış pozitif durumu, turuncu/kırmızı riski gösterir.
3. **Yoğun ama nefes alan düzen.** Bilgi sıkıştırılır; hizalama, boşluk ve bölümleme korunur.
4. **Kanıt görünürdür.** Veri tazeliği, örneklem, kapsam ve model durumu saklanmaz.
5. **Görsel tutarlılık sayfalar arası korunur.** Sidebar, başlık, kart, tablo ve durum dilleri değişmez.
6. **Mockup değil ürün.** Loading, empty, stale, partial, error ve disabled durumları da tasarlanır.

## 3. Tasarım tokenları

### 3.1 Renkler

```css
:root {
  --bg: #0b0e11;
  --sidebar: #0a0d10;
  --surface-low: #11161b;
  --surface: #15191e;
  --surface-high: #1d232a;

  --border: #2b3336;
  --border-strong: #3b494b;

  --text: #eaeff3;
  --text-secondary: #b9cacb;
  --text-muted: #849495;

  --primary: #00f0ff;
  --primary-soft: rgba(0, 240, 255, 0.10);
  --primary-border: rgba(0, 240, 255, 0.55);

  --positive: #00e676;
  --positive-soft: rgba(0, 230, 118, 0.10);

  --warning: #ffb000;
  --warning-soft: rgba(255, 176, 0, 0.11);

  --negative: #ff3d00;
  --negative-soft: rgba(255, 61, 0, 0.10);
}
```

### 3.2 Renk kullanım kuralları

| Renk | Kullanılacağı yer | Kullanılmayacağı yer |
|---|---|---|
| Cyan | Aktif navigasyon, birincil buton, seçili satır/kart, link, progress, ana seri | Her metrik ve dekoratif ışık |
| Yeşil | Pozitif EV, başarılı işlem, kazanılan kupon, sağlıklı model göstergesi | Genel buton ve navigasyon |
| Turuncu | Kota, dikkat, kısmi veri, orta risk | Normal bilgilendirme |
| Kırmızı-turuncu | Kayıp, hata, yüksek risk, negatif bölge, yıkıcı işlem | Sıradan vurgu |
| Gri | Nötr, bilgi, pasif, eksik veya void durum | Kritik uyarı |

Renk tek başına anlam taşımaz. Durumlar ikon, kısa etiket veya metinle desteklenir.

### 3.3 Tipografi

Ana arayüz fontu `Inter`, sayısal ve teknik font `JetBrains Mono` olmalıdır. Fontlar mümkünse uygulama ile birlikte barındırılmalıdır.

| Rol | Font | Boyut | Ağırlık | Satır yüksekliği |
|---|---|---:|---:|---:|
| Sayfa başlığı | Inter | 28-32px | 700 | 1.15 |
| Sayfa açıklaması | Inter | 14px | 400 | 1.45 |
| Bölüm başlığı | JetBrains Mono | 15-17px | 700 | 1.25 |
| Kart başlığı | Inter | 15-16px | 600 | 1.3 |
| Gövde | Inter | 13-14px | 400 | 1.45 |
| Yardımcı metin | Inter | 11-12px | 400 | 1.4 |
| Mikro etiket | JetBrains Mono | 10-11px | 600 | 1.3 |
| KPI değeri | JetBrains Mono | 26-32px | 700 | 1.05 |
| Tablo hücresi | Inter / Mono | 11-13px | 400-600 | 1.35 |
| Büyük para/oran | JetBrains Mono | 22-28px | 700 | 1.1 |

Mikro etiketlerde büyük harf ve `0.06em-0.10em` harf aralığı kullanılabilir. Uzun açıklamalarda tamamı büyük harf kullanılmaz.

### 3.4 Sayı, oran ve tarih biçimi

Uygulamanın tek biçimlendirme standardı:

| Tür | Doğru örnek |
|---|---|
| Para | `25.000 ₺`, `+1.248 ₺`, `-300 ₺` |
| Ondalık oran | `2,05` |
| Pozitif yüzde | `+18,9%` |
| Negatif yüzde | `-14,0%` |
| Nötr yüzde | `58,2%` |
| Olasılık | `58%` veya gerekli hassasiyette `58,2%` |
| Log-loss | `0,982` |
| Tarih | `24.05.2025` |
| Tarih ve saat | `24.05.2025 17:00` |
| Kayıt sayısı | `126.556` |

`+%18,9`, `%+18,9`, `25,000 ₺` ve `2.05` biçimleri kullanılmaz. Ham sayılar API'den sayısal gelmeli, Türkçe biçim frontend formatter tarafından uygulanmalıdır.

### 3.5 Spacing

4px tabanlı ölçek:

```text
4   xs
8   sm
12  md
16  lg
24  xl
32  2xl
40  3xl
48  4xl
```

- Sayfa iç kenarı: masaüstünde yatay 28-32px, dikey 20-28px.
- Ana grid boşluğu: 16px.
- Büyük bölüm arası: 24px.
- Kart iç boşluğu: 16-20px.
- Tablo hücresi: yatay 12-16px, dikey 10-12px.
- Sıkı kontrol grubu: 8-12px.

### 3.6 Köşe, sınır ve derinlik

- Küçük chip/rozet: 4-6px radius.
- Input ve buton: 6-8px radius.
- Kart: 10-12px radius.
- Büyük panel: 12-14px radius.
- Varsayılan sınır: `1px solid var(--border)`.
- Seçili öğe: cyan sınır + çok hafif iç ışık.
- Ağır drop-shadow kullanılmaz. Derinlik tonal yüzeyler ve sınırlarla sağlanır.
- `backdrop-filter` yalnızca sticky alt bar veya modal gibi geçici katmanlarda kullanılabilir.

## 4. Ana uygulama iskeleti

### 4.1 Desktop

```text
┌────────────────┬─────────────────────────────────────────────────────┐
│ Sabit Sidebar  │ Sayfa başlığı / durum                              │
│ 240px          ├─────────────────────────────────────────────────────┤
│                │ 12 kolonlu akışkan içerik                           │
│                │                                                     │
└────────────────┴─────────────────────────────────────────────────────┘
```

- Sidebar: 240px sabit genişlik, viewport yüksekliği, kendi footer alanı.
- Main: kalan alanı doldurur; minimum genişlik sıfırlanır.
- Ana içerik: 12 kolon, 16px gutter.
- Sayfa başlığı ve durumu aynı üst satırda hizalanır.
- `Özet` haricinde stadyum banner kullanılmaz.
- İçerik genişliği yapay olarak daraltılmaz; veri sayfaları akışkan alanı kullanır.

### 4.2 Responsive

| Aralık | Sidebar | Grid | Tablo davranışı |
|---|---|---|---|
| `>= 1280px` | 240px tam menü | 12 kolon | Tam tablo |
| `1024-1279px` | 72px ikon rail veya drawer | 8 kolon | Yatay kaydırma, kritik kolonlar sticky |
| `768-1023px` | Drawer | 8 kolon | Kart + yatay tablo hibriti |
| `< 768px` | Üst bar + drawer | Tek kolon | Satırlar özet karta dönüşür |

Mobilde fontları aşırı küçültmek yerine daha az ikincil bilgi gösterilir. Hiçbir metrik veya uyarı anlam kaybıyla gizlenmez.

## 5. Sidebar

Sidebar tüm sayfalarda aynı kalır; yalnızca aktif menü değişir.

### 5.1 Anatomi

1. Logo + `Odds Simulator`
2. Navigasyon listesi
3. Esnek boşluk
4. `Kasa (₺)` kartı
5. `Açık Kupon` kartı
6. Son veri güncelleme zamanı
7. Sorumlu kullanım notu

### 5.2 Navigasyon öğesi

- Minimum yükseklik: 44px.
- Sol ikon: 20px, 1.5-2px stroke.
- Metin: 14px Inter Medium.
- Pasif: gri metin, transparan yüzey.
- Hover: `rgba(255,255,255,.025)` yüzey.
- Aktif: 3px cyan sol çizgi, cyan ikon/metin, `primary-soft` zemin.
- Sağ durum noktası: 7-8px cyan ve kontrollü glow.
- Focus: görünür 2px cyan outline.

### 5.3 Sidebar bilgi kartları

- Ana yüzeyden bir ton yüksek kart.
- Para ve adet JetBrains Mono.
- Kasa kartında cüzdan ikonu; açık kuponda kupon ikonu.
- Kartlar etkileşimliyse hover/focus, yalnız bilgi ise pointer cursor kullanılmaz.
- Sorumlu kullanım notu 11-12px ve muted olmalıdır.

### 5.4 v2 sapmaları (Hakan kararları, 2026-08-14)

Bu bölümün v2 uygulaması **beş** noktada §5.1/§5.3'ten (5. madde ayrıca
§4.2'den) **bilinçli olarak** ayrılır. Spek gövdesi (5.1-5.3) yeniden
yazılmadı — v1 hâlâ onu uyguluyor ve gerekçeler geri dönülebilir olsun
diye burada, ayrı durur. Ayrıntı ve ölçümler CLAUDE.md'nin panel
bölümündedir. (Sayı maddelerle birlikte büyür; madde ekleyip bu cümleyi
güncellememek bu depoda tekrar eden bir bayatlık sınıfıdır.)

1. **Sorumlu kullanım notu v2 kenar çubuğunda YOK** (§5.1 madde 7, §5.3 son
   madde ve §13'ün son satırı onu şart koşar). Dayanak: panel tek
   kullanıcılı, VPN+TLS arkasında ve dışarı açılmıyor — uyarı yazarın
   kendisine hitap ediyordu. **Geri konma koşulu:** panel başkasına
   gösterilirse ya da dışarı açılırsa not geri gelir. v1'de duruyor
   (`app.py`).
2. **Esnek boşluk (madde 3) kartlardan SONRA gelir.** Madde 3'ün yeri,
   dibi dolduran üç blok (sorumluluk notu + metodoloji notu + v1 kartı)
   varken doğruydu; üçü kalkınca kartlar dibe düşüp ~200px boşluk
   bırakıyordu. Artık yalnız hesap bloğu dibe sabitlenir.
3. **Madde 4-5-6 tek panelde, 1px divider'la bölünmüş satırlar** (§7.1'in
   panel-içi bölüm kuralı). Her satır §5.3'ün istediği ikonu (cüzdan /
   kupon / saat) ve mono değerini korur. Kasa satırı §7.2'nin "mikro
   etiket / ana değer" kalıbındadır ve satırın tamamı düğmedir.
4. **Madde 6'ya oran tazeliği çipi eklendi** (§7.5 `Cip`, kısa biçim;
   tam cümle `title`da). Ölçü yeni değildir — Özet/Veri/Tahminler ile
   aynı `panel.freshness_status`; kısaltma çip türünden türer
   (`panel.freshness_short`) ve testle kilitlidir.
5. **Drawer tutamağı 56px'lik bir ÜST ŞERİDİN içinde durur ve şerit
   768-1023px'te de çizilir** (2026-08-17). §4.2 üst barı yalnız
   `< 768px` için ister, `768-1023px`'e "Drawer" der; uygulama şeridi
   tek eşikte (`≤1023px`) çiziyor. Gerekçe ÖLÇÜM: tutamak `position:
   fixed` olduğu için kaydırmada içeriğin üstüne biniyordu ve 375px'te
   iki DOKUNULABİLİR kontrolü örttüğü ölçüldü ("Asgari EV" etiketi,
   "Yalnızca oynanabilir" çipi). Dolgu bu sınıfı çözmez (fixed öğe
   viewport'ta kalır); masaüstündeki çözüm 64px'lik SOL OLUK'tur ve
   375px'te oluk ayrılamaz. Şerit, sayfanın ZATEN ayırdığı 68px'i
   kullanır — ek dikey alan maliyeti yoktur. İki eşik yerine tek eşik
   seçildi çünkü aynı `fixed` tutamak 768-1023px'te de aynı şekilde
   biniyor. Şerit salt görseldir (`pointer-events: none`); tıklama
   hedefi tutamağın kendi 44×44'üdür.

### 5.5 Tarih filtresi — spek EKLEMESİ (Hakan isteği, 2026-08-14)

Spek gövdesinde tarih filtresi YOKTUR: §8.3 filtre panelini "lig, model
ağırlığı, asgari EV, market ve oynanabilir toggle" diye sayar, §8.4 ve
§8.5 de tarih ekseni tanımlamaz. Aşağıdakiler bilinçli eklemedir; gövde
değiştirilmedi.

1. **Değer Analizi, Kupon Öner ve Kuponlarım'da tarih filtresi** — §7.4
   filtre çipi dilinde hızlı seçenekler (Bugün / 3 gün / 7 gün / Tümü,
   Kuponlarım'da 7G / 30G / 90G / Tümü) **artı** özel aralık (iki tarih
   girişi). Tek bileşen (`bilesenler/TarihFiltresi.tsx`), tek mantık
   (`tarih.ts`), üç sayfada aynı adres anahtarları (`aralik`/`bas`/`bit`).
   Eksen sayfaya göre değişir ve etiket bunu SÖYLER: Değer/Kupon Öner
   "Maç tarihi", Kuponlarım "Kayıt tarihi".
2. **Değer Analizi'nde sıralama ekseni** (`Sıralama: EV | En yakın maç`).
   §7.6 sıralanabilir kolon başlığı tanımlamadığı için kontrol filtre
   panelindedir; kolon başlığı yalnız DURUMU söyler (`aria-sort` + ok).
   Filtre neyin görüneceğini, sıralama neyin önce geleceğini belirler.
3. **Kupon Öner'in varsayılan penceresi rutin ufkudur**
   (`coupon.MAX_HORIZON_DAYS`, `/api/kabuk` ile gelir — sayı arayüzde
   sabitlenmez). Dar varsayılanın gerekçesi ekranda yazılıdır (§9.4):
   Türkiye platformlarının bülten ufku ~2-3 gün.

### 5.6 Sonuçlar sayfası — spek EKLEMESİ (Hakan isteği, 2026-08-15)

Spek gövdesinde bu sayfa YOKTUR: §1'in sayfa tablosu sekiz sayfa sayar ve
§8'in alt bölümleri de onlara aittir. Aşağıdaki DOKUZUNCU sayfa bilinçli
eklemedir; gövde ve referans PNG listesi değiştirilmedi (referansı da
yoktur — `yeni_panel/` klasöründe bu sayfanın görseli hiç üretilmemişti).

**Amaç:** oynanmış maçlar ve istatistikleri. Sonuç KAYDI zaten otomatiktir
(günlük rutin + Veri Yönetimi'ndeki sonuç işleme); sayfa o kaydı GÖSTERİR,
değiştirmez — **salt okurdur** ve tek bir yazım ucu yoktur.

**v1'de KARŞILIĞI YOKTUR** ve geri taşınmayacaktır: v1↔v2 paritesi
2026-08-12'de kapandı, bu sayfa onun ÜSTÜNE eklenmiştir.

Analojiyle uygulanan spek maddeleri: §7.6 (tablo, sayısal kolonlar sağa
hizalı ve mono), §7.4 (filtre çipi dili — sezon seçici, lig çipleri, tarih
filtresi §5.5'teki bileşenle), §7.2 (KPI şeridi), §6 (sayfa başlığı + sağ
üst çip), §9.2 (boş durum sebebini söyler), §10 (tablo başlık↔hücre
semantiği korunur — satır tıklanabilir olsa bile `role` verilmez), §17
(10px altı metin yok), §12 (takım/lig armaları, bulanık eşleme YOK).

**BU SAYFAYA ÖZGÜ İKİ KURAL** (başka sayfada karşılığı yok):

1. **Bir maç = bir satır.** Aynı gerçek maç defterde İKİ satır olabilir
   (canlı akış + geçmiş veri ikizi). Birleştirme sunucuda ve FAIL-CLOSED'dır:
   iki takım adı da köprüden geçecek ve eşleşme TEKİL olacak; belirsizlikte
   birleştirme YAPILMAZ, satırlar ayrı kalır ve "Kaynak" kolonu sebebini
   söyler. Gerekçe tek bir "veri yok" cümlesine indirgenmez — YEDİ ayrı
   sebep vardır ve boş hücrenin kendisi de o cümleyi `title`da taşır.
   (Sayı 2026-08-28'de altıdan yediye çıktı: `twin.ARSIV_GERIDE` — "arşiv
   AKIYOR ama bu tarihe gelmedi". Kaynak `twin.py`'nin gerekçe sabitleridir,
   `ESLESTI` hariç; SPA sözlüğünde ayrıca panelin kendi ürettiği
   `yalniz-arsiv` bulunur.)
2. **Alan → kaynak künyesi ALAN BAZINDADIR, satır rozeti değildir.** Tek
   bir "kaynak: canlı+arşiv" rozeti iki BAĞIMSIZ ölçümün uyuştuğunu ima
   ederdi; oysa korner tek ölçümdür. Skor çelişkisinde İKİ değer birden
   yazılır (skor geriye dönük değiştirilmez, işaretlenir) ve o satırda
   model isabeti ✓/✕ GÖSTERİLMEZ — sayfa skorda taraf tutmuyorsa isabette
   de tutmaz.

**Renk şerhi (§3.2/§7.5 uygulaması, canlıda ölçülerek düzeltildi):** Void
GRİ'dir (kırmızı değil — void ayak parayı iade eder, kaybetmez); "İkiz
yok"/"Kaynak açılmadı"/"Arşiv geride" GRİ'dir (cyan bu panelde
"seçili/aktif" demektir; üçü de ARIZA değil BEKLEYİŞTİR — turuncu
`eslesmedi`nin operatörü köprüyü incelemeye göndermesi bu yüzden ayrı);
kupon rozeti NÖTR'dür (turuncu yalnız gerçek belirsizlik uyarısına ayrılır);
model ıskalaması ✕ KIRMIZI DEĞİLDİR — %51 verilen bir seçimin tutmaması
beklenen sonuçtur, hata değil.

**Ek (Hakan isteği + onayı, 2026-09-06 — "kart bilgileri ekleyelim; 1. yarı,
2. yarı ve bütün maçı görebileceğimiz bir arayüz", Sofascore'un TÜMÜ / 1. /
2. sekmesi örnek; canlıda RELEASE `11de59c`):**
- Tabloya **Kart** kolonu: sarı kutu + sarı "ev-dep" (mono, sağa hizalı),
  kırmızı varsa kırmızı kutu + "ev-dep" (`.kart-sari` / `.kart-kirmizi` +
  `.kart-ikon`; ikon rengi §3.1 turuncu/kırmızı tokenları; renk tek başına
  anlam taşımaz — görünmez "sarı"/"kırmızı" metni ve hücre `title`ı eşlik
  eder, §3.2. Sarı kutu 2026-09-06 akşamı Hakan'ın "2-1 ▮1-0 neden böyle?"
  sorusuyla eklendi: kutusuz sarı sayının yanındaki kırmızı sayı
  okunmuyordu). Puan (sarı 1 / kırmızı 2) ve İngiliz ikinci-sarı bandı
  ("5–6") yalnız `title`da; formül sunucuda (`settle.kart_puan_araligi`).
- Detay kartı: **skor tahtası** (armalar 34px, skor 28px mono — §3.3 "büyük
  para/oran" bandı — altında İY + durum mono 11,5px), meta satırı (tarih ·
  lig · kaynak), **dönem seçici** Maç / 1. Yarı / 2. Yarı (`.lig-secici >
  .cip`, `aria-pressed`, §7.4 çip dili), **kıyas satırları** (`.kiyas`):
  sol ev / sağ deplasman değerleri mono, çubuklar ORTADAN büyür (§7.7, 5px),
  önde olan taraf cyan (§3.2 ana seri), eşitlikte ikisi gri; değer yoksa
  çizgi, sıfırla doldurulmaz (§9.4).
- Kaynak künyesi alan bazında sürer (madde 2): gol / İY / korner / kart / xG
  geçmiş veri kaydından; şut, isabet, blok, ofsayt, faul, topla oynama,
  kaleci, pas ve yarı bazlı her satır api-football'dan (`donem_istatistik`,
  yalnız detayda, yalnız arşiv ikizinden). Yarı sekmesinin notu dört hâli
  ayırır: yükleniyor / henüz çekilmedi / sağlayıcıda yok / sağlayıcı yarı
  kırılımı vermiyor. 2. yarı golü türetilmiştir (maç sonu − ilk yarı) ve
  etiketi bunu söyler; skor çelişkisinde kıyas satırı taraf tutmaz.
- Mobil: skor tahtası 640px altında tek kolona iner, skor 24px.

## 6. Sayfa başlığı ve durum

Her sayfa aşağıdaki sırayı kullanır:

```text
[Sayfa başlığı]                              [Durum chip'i / sayfa kontrolü]
[Kısa açıklama]
```

- Başlık 28-32px Inter Bold.
- Açıklama tek satır tercih edilir; 14px muted.
- Sağ üst durum chip'i bir nokta + kısa metin taşır.
- Yeşil chip yalnız gerçekten güncel/başarılı durumlarda kullanılır.
- Tarih veya kasa seçici sağ üstteyse durum chip'i ile aynı yükseklikte olmalıdır.

## 7. Temel bileşenler

### 7.1 Panel ve kart

Standart panel:

```css
.panel {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
}
```

- Panel başlığında isteğe bağlı mono uppercase başlık ve sağ aksiyon bulunur.
- Panel içi bölümler 1px koyu divider ile ayrılır.
- Kartın tamamı tıklanabilirse görünür hover ve focus durumu eklenir.
- İçeriği olmayan kart yalnız dekorasyon için kullanılmaz.

### 7.2 KPI kartı

KPI kartı şu alanları destekler:

- İkon
- Mikro etiket
- Ana değer
- Opsiyonel delta, alt açıklama, sparkline veya progress

Kurallar:

- Yükseklik aynı satırda eşit olmalıdır.
- Ana değer 26-32px mono bold.
- Nötr değer beyaz; pozitif yeşil; risk turuncu/kırmızı.
- Aynı satırda gereksiz yere birden fazla vurgu rengi kullanılmaz.
- İkon 28-36px; veri değerinden daha baskın olmaz.

### 7.3 Butonlar

| Varyant | Görünüm | Kullanım |
|---|---|---|
| Primary | Cyan dolgu, koyu metin | Ana sayfa aksiyonu |
| Secondary | Cyan sınır, cyan/beyaz metin | İkincil aksiyon |
| Tertiary | Transparan, beyaz/muted metin | Düşük öncelik |
| Positive | Yeşil sınır/yumuşak zemin | Yalnız doğrulanmış başarı |
| Destructive | Kırmızı sınır/yumuşak zemin | Silme/geri alınamaz işlem |

- Minimum yükseklik: 40px; dokunmatik hedef 44px.
- Disabled yalnız opacity ile değil, kontrast ve cursor ile de anlatılır.
- Loading sırasında genişlik değişmez; spinner + fiil kullanılır.
- Bir ekranda tek baskın primary aksiyon tercih edilir.

### 7.4 Input, select ve chip

- Yüzey: `surface-high` veya bir ton koyu.
- Sınır: `border`; focus: cyan.
- Label her zaman görünür; placeholder label yerine geçmez.
- Multi-select chip: koyu gri zemin, 1px sınır, 6px radius.
- Seçilmiş lig chip'inde yalnızca küçük `x`; gereksiz renk kullanılmaz.
- Slider değeri thumb üzerinde veya hemen üstünde mono gösterilir.
- Toggle açıkken cyan, kapalıyken gri.
- Stepper `- / değer / +` şeklinde tek bir birleşik kontroldür.

### 7.5 Durum chip'leri

| Durum | Renk | Örnek |
|---|---|---|
| Güncel / Tamamlandı / Kazandı | Yeşil | `Güncel`, `Kazandı` |
| Seçili / Açık / Aktif | Cyan | `Açık`, `Mevcut` |
| Kısmi / Uyarı | Turuncu | `Kısmi` |
| Kayıp / Başarısız | Kırmızı | `Kaybetti`, `Başarısız` |
| Bilgi / Void / Pasif | Gri | `Bilgi`, `Void` |

Chip kısa ve tek satır olmalıdır. Durum yalnız renkle verilmez; ikon veya metin zorunludur.

### 7.6 Tablolar

- Header: `surface-high`, 10-11px mono/Inter, muted.
- Satır: 42-48px; içerik yoğunluğuna göre.
- Zebra: en fazla %2-3 parlaklık farkı.
- Satır hover: hafif yüzey artışı.
- Seçili satır: 1px cyan sınır ve yumuşak cyan iç zemin.
- Sayısal kolonlar sağa hizalı; etiketler sola hizalı.
- Oran ve kritik yüzdeler mono.
- İlk önemli kolon gerektiğinde sticky.
- Pagination, satır sayısı ve toplam sonuç footer'da gösterilir.
- Empty state tablo çerçevesinin içinde açıklanır.

### 7.7 Progress bar

- Yükseklik: 4-8px.
- Track: koyu gri.
- Fill: cyan; başarı eşiği geçildiyse yeşil olabilir.
- Yüzde metni barın içine sıkıştırılmaz; yanında veya üstünde gösterilir.
- Semantik `aria-valuenow`, `aria-valuemin`, `aria-valuemax` sağlanır.

### 7.8 Kupon kartı

Kupon kartları ürünün imza bileşenidir.

- Koyu yüzey, 12px radius.
- Sağ ve solda bilet çentiği etkisi.
- Üst bölüm: tür, kupon no, durum/EV rozeti, bookmark.
- Ayaklar dashed divider ile ayrılır.
- Alt özet: toplam oran, olasılık, EV, bahis, sonuç.
- Kazandı/kaybetti/void için eğik damga kullanılabilir.
- Açık kart cyan; kazandı yeşil; kaybetti kırmızı; void gri kenar vurgusu alır.
- Kartlar gerçek kağıt veya casino bileti gibi görünmez; teknik terminal karakteri korunur.

### 7.9 Grafikler

- Grafik zemini panelle bütünleşir; ayrı parlak kutu kullanılmaz.
- Grid çizgileri düşük kontrastlıdır.
- Ana seri cyan; ikinci pozitif seri yeşil; karşılaştırma sarı; negatif turuncu/kırmızı.
- Eksen ve legend 10-12px muted/mono.
- Hover tooltip koyu, yüksek kontrastlı ve yerelleştirilmiş olmalıdır.
- Sıfır çizgisi ve karar eşikleri diğer grid çizgilerinden ayrılır.
- Grafikler erişilebilir tablo/özet alternatifi sunmalıdır.

### 7.10 Sticky seçim çubuğu

Kupon Öner sayfasındaki alt aksiyon barı:

- Viewport altına sticky.
- `rgba(17,22,27,.94)` ve hafif blur.
- Üstte 1px cyan/neutral sınır.
- Sol: seçilen adet ve toplam EV.
- Sağ: temizle, seçilenleri kaydet, tümünü kaydet.
- Mobilde iki satıra sarılır; ana aksiyon tam genişliğe çıkabilir.

## 8. Sayfa spesifikasyonları

## 8.1 Özet

Referans: [`özet.png`](./özet.png)

### Yapı

1. Stadyum hero ve sağ üst sistem durumu
2. Beş KPI kartı
3. Sol: Günün en değerli seçimleri
4. Sağ: Model sağlığı ve kalibrasyon
5. Alt sol: Yaklaşan maçlar
6. Alt sağ: İki kupon önerisi

### Kurallar

- Stadyum yalnız bu sayfada kullanılır ve metin okunurluğunu azaltmaz.
- Hero içerik dekorudur; ana verinin önüne geçmez.
- KPI satırı tek hizada ve eşit yüksekliktedir.
- Değer tablosu ile model sağlığı 7/5 veya 8/4 kolon oranında olabilir.
- Alt maç ve kupon kartlarında veri tekrarının amacı hızlı karar vermektir.
- Model hazırlık progress'i `mevcut / hedef` biçiminde gösterilir.

## 8.2 Tahminler

Referans: [`tahminler.png`](./tahminler.png)

### Yapı

1. Başlık + `Tahminler Güncel`
2. Lig seçici
3. Tahmin tablosu
4. Skor matrisi paneli
5. En olası skorlar + model olasılıkları
6. Alt sıra: İY/MS, Form, Oran Hareketi

### Kurallar

- Tahmin tablosunda P1/PX/P2, Üst/Alt 2.5 ve KG olasılıkları progress ile gösterilir.
- Seçili maç satırı cyan outline alır.
- Skor matrisinde yüksek olasılık daha parlak cyan; boş/çok düşük hücre yüzeye yaklaşır.
- Isı haritası hücresinde yüzde okunabilir kontrastta kalır.
- `En Olası Skorlar` ve `Model Olasılıkları` ayrı fakat aynı panel içinde gruplanabilir.
- İlk yarı verisi bilgi amaçlıysa açıklama veya info ikonu gösterilir.
- Form ve oran hareketi aynı yükseklikte kartlardır.

## 8.3 Değer Analizi

Referans: [`değer_analizi.png`](./değer_analizi.png)

### Yapı

1. Başlık + `Piyasa Güncel`
2. Tek satırlı filtre paneli
3. Dört KPI kartı
4. Sol 9 kolon: fırsat tablosu
5. Sağ 3 kolon: seçim detayı

### Kurallar

- Filtre paneli lig, model ağırlığı, asgari EV, market ve oynanabilir toggle içerir.
- `Filtreleri Uygula` satırın tek primary aksiyonudur.
- EV yeşil chip; oran cyan; bilgi seçimleri gri chip alır.
- Sağ detay paneli seçili satırla senkronize olur.
- Model, piyasa ve harman olasılıkları aynı ölçekte yatay barlarla karşılaştırılır.
- Risk notu turuncu başlık taşır; sansasyonel dil kullanmaz.
- Backtest kapısı yalnız gerçek hesap sonucu geldiyse yeşil gösterilir.

## 8.4 Kupon Öner

Referans: [`kupon_öner.png`](./kupon_öner.png)

### Yapı

1. Başlık + uygun seçim sayısı
2. Filtre/stepper paneli
3. Üç kombineli kupon kartı
4. Dört tek maç adayı
5. Sticky seçim çubuğu

### Kurallar

- `Kuponları Oluştur` ana aksiyondur.
- Kupon kartlarında aynı maçın açık maruziyet kuralı görünür biçimde ele alınır.
- Bookmark ve checkbox durumları keyboard erişilebilir olmalıdır.
- Seçili tek maç kartı cyan sınır alır.
- EV kart başında ve alt özette gereksiz yere iki kez vurgulanmaz; bilgi mimarisi korunur.
- Kaydetme sırasında progress, başarı ve çakışma mesajı sticky bar içinde gösterilebilir.

## 8.5 Kuponlarım

Referans: [`kuponlarım.png`](./kuponlarım.png)

### Yapı

1. Başlık + durum filtreleri + silme aksiyonu
2. Beş KPI kartı
3. Kümülatif kâr/zarar grafiği
4. Kupon kartı grid'i
5. Sol: operasyon expander'ları
6. Sağ: model doğrulama özeti

### Kurallar

- `Kupon Sil` destructive ikincil aksiyondur; onay ister.
- Sonuçlanan kuponlarda damga ve satır durumları birlikte gösterilir.
- K/Z grafiğinde sıfır çizgisi belirgindir.
- Açık, kazandı, kaybetti ve void durumları hem filtrede hem kartta aynıdır.
- Model doğrulama özeti log-loss, CLV, kapsam ve örneklemi gösterir.
- Kısa dönem ROI'nin tek başına karar olmadığı açıklama/tooltip ile korunur.

## 8.6 Bütçe

Referans: [`bütçe.png`](./bütçe.png)

### Yapı

1. Başlık + kasa seçici
2. Dört üst KPI
3. Ay içi durum paneli ve dört KPI
4. Ay sonu K/Z histogramı
5. Kasa senaryoları tablosu
6. Risk uyarısı

### Kurallar

- Pozitif ay sonucu yeşil; açık risk ve zarar olasılığı turuncudur.
- Histogram negatiften pozitife turuncu -> nötr -> cyan/yeşil geçiş kullanabilir.
- P5, medyan ve P95 dikey çizgileri isim ve değer taşır.
- Sıfır çizgisi ayrı ve görünürdür.
- Mevcut kasa satırı cyan outline ve `Mevcut` chip'i alır.
- Uyarı paneli daha yüksek bahis tutarının riski otomatik azaltmadığını açıklar.
- Grafik altındaki metodoloji notu 11-12px muted olmalıdır.

## 8.7 Takım Güçleri

Referans: [`takım_güçleri.png`](./takım_güçleri.png)

### Yapı

1. Başlık + model tarihi
2. Lig seçici
3. Dört KPI
4. Sol 9 kolon: güç scatter'ı
5. Sağ 3 kolon: takım detayı ve güç profili

### Kurallar

- X ekseni hücum, Y ekseni savunma gücüdür.
- Sıfır çizgileri lig ortalamasını gösterir.
- Dört quadrant metni düşük vurgu ile köşelerde yer alır.
- Noktalar cyan; seçili takım yeşil dış halka alır.
- Etiket çakışmaları çözülür; gerekirse hover'da tam takım adı gösterilir.
- Takım detayı ham güç, sıra, xG/xGA ve son 5 formu içerir.
- Güç profili aynı sıfır noktasına göre karşılaştırmalı bar kullanır.

## 8.8 Veri Yönetimi

Referans: [`veri_yönetimi.png`](./veri_yönetimi.png)

### Yapı

1. Başlık + genel sistem durumu
2. Dört KPI
3. Veri kapsamı tablosu ve bölge filtreleri
4. Güncelleme işlemi kartları
5. Aylık kota paneli
6. Son işlemler tablosu

### Kurallar

- Bu sayfa operasyon konsoludur; dekorasyon minimumdur.
- Veri kapsamı `Güncel`, `Kısmi`, `Eksik`, `Hata` durumlarını açıkça ayırır.
- Kapsam progress'i oran tazeliği ile aynı satırdadır.
- Güncelleme kartı seçili lig, maliyet, son çalışma ve hazır olma durumunu gösterir.
- Yüksek maliyetli işlemde turuncu uyarı ve onay gerekir.
- Aylık kota hem sayı hem progress ile gösterilir.
- Son işlemler; zaman, iş, süre, etkilenen kayıt ve durum kolonlarını taşır.
- Başarısız iş satırı kullanıcıyı ayrıntı loguna götürebilir.

## 9. Etkileşim durumları

Her veri bileşeni aşağıdaki durumları desteklemelidir:

### 9.1 Loading

- Nihai bileşenin boyutunu koruyan skeleton kullanılır.
- Spinner yalnız işlem gerçekten sürüyorsa kullanılır.
- Tabloda header korunur, satırlar skeleton olur.
- Grafik kartı boş beyaz alan bırakmaz.

### 9.2 Empty

- Neden boş olduğu açıklanır.
- Mümkünse bir sonraki aksiyon sunulur.
- Büyük dekoratif illüstrasyon yerine kompakt, marka uyumlu ikon kullanılır.

Örnek: `Bu filtrelerle uygun seçim bulunamadı. Asgari EV değerini düşürmeyi deneyin.`

### 9.3 Stale

- Son başarılı güncelleme zamanı görünür.
- Stale veri turuncu bant/chip ile belirtilir.
- Kullanıcıya gösterilen mevcut veri kaybolmaz; bağlamıyla sunulur.

### 9.4 Partial

- Eksik alanlar `—` ile gösterilir; sıfırla doldurulmaz.
- Kısmi kapsam oranı veya eksik lig/market açıklanır.
- Kısmi veri yeşil başarı gibi gösterilmez.

### 9.5 Error

- Kullanıcı dostu hata mesajı + yeniden dene aksiyonu.
- Teknik ayrıntı ve stack trace arayüzde gösterilmez.
- İşlem kimliği veya log bağlantısı admin sayfasında bulunabilir.

### 9.6 Disabled

- Kontrast düşer fakat metin okunur kalır.
- Neden devre dışı olduğu tooltip veya yardımcı metinle açıklanır.
- Cursor ve focus davranışı doğru olmalıdır.

## 10. Erişilebilirlik

- Normal metinde en az WCAG AA kontrast hedeflenir.
- Cyan ince yazı küçük boyutta kullanılmaz; gerekirse daha açık varyant kullanılır.
- Tüm etkileşimler klavyeyle erişilebilir olmalıdır.
- Focus state hiçbir zaman kaldırılmaz.
- Minimum dokunma hedefi 44x44px.
- Grafik bilgisi yalnız renk ile aktarılmaz; legend, tooltip ve metinsel özet bulunur.
- Tablo header/hücre ilişkileri semantik olarak işaretlenir.
- Icon-only butonlarda erişilebilir isim bulunur.
- Hareketler `prefers-reduced-motion` ayarına uyar.
- Pozitif/negatif değerler ekran okuyucu için `artı`/`eksi` bağlamıyla okunabilir olmalıdır.

## 11. Hareket ve mikro etkileşim

- Hover geçişi: 120-160ms.
- Panel seçimi: sınır ve yüzey parlaklığı değişir; büyük scale kullanılmaz.
- Buton basımı: 80-120ms hafif translate/brightness.
- Tooltip: 100-150ms gecikme.
- Grafik güncellemesi: 200-300ms; veri anlamını bozacak bounce kullanılmaz.
- Glow sabit ve düşük yoğunlukta olmalıdır; pulse yalnız canlı durum noktalarında ve çok hafif kullanılabilir.

## 12. İkonografi ve görseller

- İkonlar sade outline, 1.5-2px stroke ve aynı aileden olmalıdır.
- İkon boyutları: nav 20px, kontrol 16-18px, KPI 28-36px.
- Orijinal Odds Simulator logosu korunur; yeniden çizilmiş AI varyantı kullanılmaz.
- Takım ve lig logoları yalnız kullanım hakkı ve doğru asset varsa kullanılır.
- **Lig ve takım logoları resmi logolardır** (2026-07-26 kararı, Hakan): `static/ligler/<lig kodu>.png` (10 lig) ve `static/takimlar/<dosya>.png` (242 arma), toplam ~2,6 MB. Kaynaklar Transfermarkt turnuva logoları ve `github.com/luukhopman/football-logos`; ikisi de `arastirma/lig_logo_hazirla.py` / `arastirma/takim_logo_hazirla.py` ile yeniden üretilebilir. Bunlar tescilli markadır; panel kişisel ve yereldir, logolar yeniden dağıtılmaz ve marka sahibiyle ilişki ima edilmez.
- **Logo karo/zemin olmadan doğrudan koyu yüzeye oturur.** Beyaz karo denendi ve reddedildi (2026-07-26, Hakan) — koyu arayüzde yama gibi duruyordu. Bunu mümkün kılan şey asset'in **koyu tema varyantı** olarak hazırlanmasıdır; hazırlama üç adımdır:
  1. **Beyaz kutu şoförleme** — logoya gömülü beyaz zemin kutusu (Serie A %66, Liga Portugal %47) saydama çevrilir. Yalnız görüntü kenarına bağlı bileşenler silinir; iç beyazlar (Bundesliga'nın kırmızı karesindeki koşan figür) korunur.
  2. **Koyu mürekkebi açma** — `#0B0E11`'e karşı WCAG kontrastı 3:1'in altındaki pikseller açılır. Renkli mürekkep **tonunu korur** (Premier League moru mor kalır, açılır); renksiz mürekkep (Ligue 1'in siyahı, Trendyol'un siyah yazısı) beyaza çekilir. Açma **ölçeklemeden sonra** yapılır, yoksa yeniden örneklemenin ürettiği ara tonlar eşiğin altında kalır.
  3. **Geniş kilit tasarımlarda sembol kırpma** — en/boy > 2:1 olan logoda (Jupiler Pro League 139×47) yalnız sembol kısmı alınır; kilidin tamamı kareye sığdırılınca kutunun %30'unu kullanıp soluk kalıyordu.
- Küçültme **premultiplied alfada** (`RGBa`) yapılır: düz RGBA'da LANCZOS, kenar piksellerini saydam komşuların `(0,0,0)` rengiyle harmanlayıp karartıyor.
- Ölçüt: her logonun piksellerinin en az %95'i `#0B0E11`'e karşı 3:1 kontrastı geçmelidir.
- Ülke bayrağı kullanılmaz: rozet ülkeyi değil ligi temsil etmelidir (Almanya bayrağı 2. Bundesliga'yı da gösterirdi).
- Boyutlar — lig: tabloda 24px, yoğun tabloda 26px (lig adı düştüğü için tek tanımlayıcı odur), satır içi 18px. Takım: tabloda 20px, yoğun tabloda 18px, seçim detayı 22px, takım kartı 26px.
- Logo verisi HTML'e gömülmez; dosyalar **Streamlit statik sunumuyla** (`.streamlit/config.toml` → `enableStaticServing`) `/app/static/...` adresinden gider. Data URI ile gömülseler her yeniden çalıştırmada HTML'e yeniden yazılırlardı; statik dosyayı tarayıcı bir kez indirip önbelleğe alır.
- **Takım adı eşlemesi çalışma anında YAPILMAZ.** `static/takimlar/eslesme.json` ({lig: {panel adı: dosya}}) hazırlama betiğinde üretilir, panel yalnız bu tabloya bakar. Betikteki eşleme muhafazakârdır: birebir normalize eşleşme, elle `ALIAS`, veya ikinciyle arasında belirgin fark olan yüksek bulanık oran. Alt-küme eşleşmesi kapalıdır — `Ath Madrid` için en iyi bulanık aday `Real Madrid` (0,76) idi, yani gevşek eşik rakibin armasını bastırırdı. **Yanlış arma göstermek armasız bırakmaktan kötüdür.**
- Kapsam: 279 panel takımının 274'ü (%98). Kalan 5'i (N1 De Graafschap / Den Bosch / Dordrecht / Roda, B1 Patro Eisden) depoda yok — depo ülke başına tek lig tutuyor.
- Logosu/arması olmayanda nötr işarete düşülür (lig: harf kısaltması, takım: baş harfleri); uydurma arma çizilmez.
- Yeni takım geldiğinde `arastirma/takim_logo_hazirla.py` yeniden koşulur; eşleşmeyenler betiğin sonunda kopyala-yapıştır hazır `ALIAS` satırı olarak raporlanır.
- Stadyum görseli yalnız Özet hero'da kullanılır.
- Casino, para destesi, poker çipi, rulet ve agresif bahis görseli kullanılmaz.

## 13. İçerik ve dil

- Arayüz dili Türkçedir.
- Kısa, doğrudan ve teknik olarak doğru cümleler kullanılır.
- `vs` kullanımı sayfalar arasında tutarlı olmalıdır.
- Market adları kullanıcıya dönük biçimde yerelleştirilir: `Üst 2.5`, `KG Var`, `Maç Sonucu`.
- İç model alan adları (`h2h`, `totals`, `H`, `A`) kullanıcıya ham gösterilmez.
- Garanti veya kesinlik ifade eden dil kullanılmaz.
- Risk ve veri eksikleri görünür biçimde belirtilir.
- Sorumlu kullanım notu sidebar altında sabit kalır. (**v2'de KALDIRILDI**
  — Hakan kararı, gerekçesi ve geri konma koşulu §5.4 madde 1'de; v1'de
  yerinde duruyor.)

## 14. Uygulama bileşen haritası

Önerilen tekrar kullanılabilir bileşenler:

```text
AppShell
├── Sidebar
│   ├── Brand
│   ├── NavigationItem
│   ├── BankrollCard
│   ├── OpenCouponsCard
│   └── DataFreshness
├── PageHeader
│   ├── TitleAndSubtitle
│   └── StatusChip / PageControl
├── FilterPanel
│   ├── Select
│   ├── MultiSelect
│   ├── Slider
│   ├── Stepper
│   └── Toggle
├── KpiCard
├── DataTable
├── StatusChip
├── ProgressBar
├── ChartPanel
├── CouponTicket
├── MatchCard
├── DetailPanel
├── EmptyState
├── AlertBanner
└── StickyActionBar
```

Sayfa içinde yeni bir kart türü oluşturmadan önce mevcut bileşenlerden compose edilip edilemeyeceği kontrol edilmelidir.

## 15. Katman ve z-index

```text
0    sayfa zemini
10   normal içerik ve kartlar
20   sticky header / tablo header
30   sidebar / sticky action bar
40   dropdown / popover
50   tooltip
60   modal overlay
70   modal
80   toast
```

Dropdown ve tooltip'lerin panel overflow'u tarafından kesilmemesi gerekir.

## 16. Tasarım kalite kontrol listesi

### Global

- [ ] Sidebar tüm sayfalarda aynı genişlik, sıra ve aktif durum diline sahip.
- [ ] Renkler semantik görevleri dışında kullanılmıyor.
- [ ] Türkçe sayı, oran, para ve tarih biçimi doğru.
- [ ] Inter ve JetBrains Mono doğru rollerde.
- [ ] Kart radius, border ve spacing değerleri tutarlı.
- [ ] Ekran 1440px, 1024px, 768px ve 390px genişlikte kontrol edildi.
- [ ] Loading, empty, stale, partial, error ve disabled durumları mevcut.
- [ ] Klavye focus görünür.
- [ ] Grafikler renk dışında açıklama/legend içeriyor.
- [ ] Yapay mockup verileri gerçek veri kaynağıyla karıştırılmıyor.

### Veri doğruluğu

- [ ] EV, Kelly, CLV, ROI ve olasılıklar frontend'de yeniden hesaplanmıyor.
- [ ] Eksik değer `0` yerine `—` veya `null` karşılığıyla gösteriliyor.
- [ ] Son veri güncelleme zamanı doğru timezone ile sunuluyor.
- [ ] Pozitif/negatif işaretler ham veriye göre doğru.
- [ ] Model kapıları ve oynanabilirlik durumu API kaynağıyla eşleşiyor.

### Görsel sadakat

- [ ] Ana grid referans ekranla aynı bilgi hiyerarşisini koruyor.
- [ ] Cyan yalnız aktif/seçili/etkileşimli alanlarda baskın.
- [ ] Yeşil yalnız olumlu ve doğrulanmış durumda.
- [ ] Tablo ve grafikler okunabilir; fontlar sığdırmak için küçültülmemiş.
- [ ] Kupon kartları aynı imza görünümünü taşıyor.
- [ ] Özet haricinde gereksiz stadyum/dekoratif görsel yok.

## 17. Kaçınılacak desenler

- Casino, altın, para ve agresif bahis estetiği
- Aşırı neon/cyberpunk ışık
- Her kartta farklı gradient
- Yüksek blur ve ağır shadow
- Tamamı yuvarlak, oyuncak görünümlü bileşenler
- Her metrik için farklı vurgu rengi
- 10px altı okunması gereken metin
- Uzun açıklamayı tooltip'e tamamen saklamak
- Renkle tek başına durum anlatmak
- Sahte/uydurulmuş takım veya bahis şirketi logoları
- PNG'deki örnek sayıları hard-code etmek
- Frontend'de model/EV/Kelly hesabı çoğaltmak

## 18. Kaynak gerçekliği notu

Bu klasördeki görseller hedef görünümü tanımlar; aşağıdakileri tanımlamaz:

- Gerçek model sonucu
- API veya veritabanı şeması
- Market kabul kapıları
- Kullanıcının gerçek kasa değeri
- Canlı veri tazeliği
- İşlem yetkisi ve güvenlik politikası

Görseldeki metrik ile gerçek sistem arasında çelişki olursa gerçek iş kuralı korunur; tasarım bu değeri doğru ve tutarlı biçimde sunacak şekilde uyarlanır.

