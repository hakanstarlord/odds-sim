# Odds Simulator

> **Public snapshot.** This repository is a cleaned, single-commit export of a
> project developed privately since July 2026 (700+ commits). The private history,
> the research reports (`raporlar/`), the working journals (`CLAUDE.md`, `DEFTER.md`),
> the source images (`assets/`) and the server notes are not included, because they
> describe a live server. Links and references to those paths do not resolve here.
>
> **Data.** No third-party odds data is included. `odds_sim/backtest_stream.csv`
> (the distilled backtest stream behind the budget simulation) is not shipped; it is
> produced from your own backtest with the `butce-sim --yenile` command. Figures quoted
> in this document come from the author's private data.
>
> **Disclaimer.** Research and educational software. It is not betting advice and
> comes with no warranty (see [LICENSE](LICENSE)). You are responsible for complying
> with the laws and the data providers' terms that apply to you.

İddaa oranlarına göre tahmin üreten ve tek maç / kombine kupon önerisi oluşturan yerel yazılım.

**Durum:** 5 aşamanın tamamı bitti — veri katmanı, Dixon-Coles modeli + backtest,
değer analizi + kupon motoru, panel + sonuç takibi + günlük rutin, canlı
doğrulama altyapısı (otomatik kâğıt kuponlar + model izleme + CLV). Sistem
2026-07-18'den beri kendi sunucusunda çalışıyor ve kâğıt dönem kanıtı
biriktiriyor.

Sezon öncesi dış hakem (quant) döngüsü **7 turla kapandı** (ana rapor v1.6.2 +
tur yanıtları v1.6.3–v1.6.6); ayrıca bağımsız **kod inceleme** döngüleri
yapıldı (2026-07-24 PDF'i 36 bulgu ve 2026-08-08'de dört turluk Codex
denetimi). Metodolojinin hakem-incelemeli sunumu ve tüm yanıt raporları
[raporlar/](raporlar) altındadır. Canlıya geçiş eşiği süreye değil örneklemeye
bağlıdır: N≥300 sonuçlanmış ayak + CLV kapısı + log-loss backtest bandı.

## Panel

Canlı panel yalnız WireGuard içinden, TLS ters proxy ve OIDC üzerinden açılır:
`https://<ODDS_PANEL_HOST>`. Kök yol `/v2/`'ye gider (giriş sayfası Özet).
**v1 (Streamlit) paneli 2026-09-02'de emekliye ayrıldı:** canlıdan kaldırıldı
(birim, Caddy yolları), kodu depodan silindi; arşivi `v1-panel-son` git etiketi
ve sunucudaki `arsiv/` tarball'ıdır. v2 API'si `127.0.0.1:8502` adresine
bağlıdır ve doğrudan ağdan erişilebilir değildir. Yetkili OIDC hesapları
görüntüleyici/admin rollerine ayrılır; aşağıdaki yazma işlemleri yalnız admin
rolündedir.
Sekmeler: Özet, Tahminler (maç tablosu + İY/MS Radarı + Oran arama
görünümleri — son ikisi bilgi ekranıdır, değer iddiası ve kupon akışı
taşımaz), Değer Analizi (blend/EV eşikleriyle), Kupon Öner
(kaydetme dahil), Kuponlarım (ROI ve kupon detayları), Bütçe, Takım Güçleri,
Sonuçlar (oynanmış maçlar ve istatistikleri — YALNIZ v2), Veri Yönetimi
(oran çekme / tahmin üretme / sonuç işleme butonları).

**Panel v2 (ADR-001) — TEK PANEL.** Arayüz FastAPI (JSON, `127.0.0.1:8502`)
+ statik React SPA'dır (Streamlit'ten geçiş 2026-08-12'de bitti, v1
2026-09-02'de kaldırıldı); üretim sunucusunda Node yoktur, `webui/dist`
dağıtım makinesinde üretilip artefakta girer. Caddy `/api/*` isteklerini
API'ye, `/v2/*` isteklerini statik SPA'ya yönlendirir; **kök yol `/v2/`'ye
302 verir**, eski v1 yolları (`/v1/*`, `/auth/*`, `/oauth2callback`,
`/_stcore/*`) açık **404** döner ve dağıtım sağlık kapısı bunu ölçer — hepsi
aynı VPN + TLS duvarının arkasında. v2'nin OIDC uçları **`/api/auth/*`**
altındadır.
v2, **v1'in sekiz sayfasının sekizini de taşır**: **Özet**, **Tahminler**,
**Değer Analizi**, **Kupon Öner**, **Kuponlarım**, **Bütçe**, **Takım
Güçleri** ve **Veri Yönetimi** — kenar çubuğunda "v1" rozetli pasif sayfa
kalmamıştır ve giriş sayfası Özet'tir. **Dokuzuncu sayfa SONUÇLAR yalnız
v2'dedir** (2026-08-15): oynanmış maçlar, skor/ilk yarı/korner/xG ve maça
ait en son tahminin isabeti. Yani parite artık "v1 neyi gösteriyorsa"
ölçütünün ÜSTÜNDEDİR — v1'e geri taşınmayacak. Aynı gerçek maç defterde
İKİ satır olabildiği için (canlı akış + geçmiş veri ikizi) sayfa onları
`odds_sim/twin.py` ile fail-closed birleştirir: iki ad da köprüden
geçecek ve eşleşme tekil olacak, aksi halde satırlar AYRI kalır ve
"Kaynak" kolonu sebebini söyler. Sayfa SALT OKURDUR. Özet'in kapı ve
kalibrasyon blokları Kuponlarım'ın kanıt ucuyla **aynı yardımcıdan**
serileşir (`panel_api._kapilar_blok`), böylece iki sayfa aynı ölçüm için
farklı sayı gösteremez. Kupon önerisi fişleri bir tur Özet'e ALINMAMIŞTI
(korumaları — üretim imzası, içerik-hash yer imi, başlamış-maç süzgeci,
pencere bütçesi — Kupon Öner'e bağlıydı ve o sayfa v2'de yoktu); faz 2c
Kupon Öner'i taşıyıp korumaları sunucuya aldıktan sonra iki fiş geri
geldi, ama **salt göstergedir** — kaydetme Kupon Öner'de kalır.
Değer Analizi'nde sunucuya giden tek
eksen model ağırlığıdır (`/api/deger?blend=`); lig/EV/market süzgeçleri
istemcide uygulanır ve tarama sunucuda TTL'li önbelleğe alınır — önbellek
hem veri sürümüne hem saate bakar, çünkü tazelik kapısı saatle çalışır. Bütçe sayfası
Monte Carlo simülasyonunu sunucuda önbellekler (`/api/butce/senaryo`);
ay defteri (`/api/butce`) bilerek önbelleksizdir — açık risk kupon
kaydıyla aynı dakikada değişir. Kuponlarım İKİ uçtan
beslenir — `/api/kuponlarim` (defter) ve `/api/kuponlarim/dogrulama`
(kanıt: kapılar, kalibrasyon, makas, işlem günlüğü); ayrılmalarının sebebi
hata izolasyonudur, kanıt tarafı düşse defter yine çizilir. v2 **2026-08-12'ye kadar salt okurdu**; geçiş 2a ile ilk yazım yolu açıldı:
kasa, kupon silme (yalnız manuel+açık), makas elle girişi ve işlem günlüğü
artık v2'de. Hepsi `operations.run_mutation` zincirinden geçer (denetim
günlüğü + iş kilidi + cooldown + idempotency) ve yazım rotaları ayrı bir
bağlantı kullanır — **okuma rotaları `PRAGMA query_only=ON` ile açılmaya
devam eder**, yani salt-okurluk okuma yüzeyinde motor düzeyinde korunur.
Yazım isteklerinde `X-Odds-Panel` başlığı şarttır (CSRF; oturum çerezi
`SameSite=Lax`). Oran çekme, tahmin üretme ve sonuç işleme de v2'dedir
(faz 2b) — **senkron** çalışırlar, çünkü gerçek süreleri hiç ölçülmedi ve
iş modeli ancak ölçüm gerektirirse kurulacak. **Kupon kaydı da v2'dedir**
(faz 2c): üretim `GET /api/kupon/oner` ile salt okur çalışır, kaydetme
`POST /api/kupon/kaydet` ile yapılır ve **gövde kupon içeriği taşımaz** —
sunucu kuponu aynı parametrelerle yeniden kurar, böylece bayat ya da
kurcalanmış bir ayak listesi deftere giremez. Bayatlık kapısı sunucudadır:
oran veri sürümü değiştiyse kaydetme 409 döner ve `save_coupon`'un kendi
guard zinciri değişmeden son sözü söyler. Cutover ölçütü olan 8 sayfada
işlev paritesi **sağlanmıştır**; ayrı bir eksen olan **görsel parite de
2026-08-13'te tamamlandı ve canlıdadır** — DESIGN.md tek kaynaktır,
sayfalar ona hizalandı ve ortak bileşen katmanı (`webui/src/bilesenler/Ui.tsx`,
§14 bileşen haritası) sayfaların görsel dilini tek yerde tutar.
Ayrıntı: `raporlar/gorsel_parite_2026-08-12.md`,
`raporlar/adr_001_panel_framework_gecisi_2026-08-10.md` ve
`raporlar/panel_v2_canliya_baglama_2026-08-10.md`.

## Kurulum

```
pip install -r requirements.txt
python -m odds_sim.cli init-db
```

Güncel oranları çekebilmek için [the-odds-api.com](https://the-odds-api.com) adresinden API anahtarı alın,
`.env.example` dosyasını `.env` olarak kopyalayın ve anahtarı içine yazın. Ücretsiz katman ayda 500 kredi verir;
bu kurulum 2026-08-24'ten beri **ayda 20.000 kredi**lik ücretli kademede koşar. Geçiş gerekçesi o günün
ölçümüydü: 42-44 kredi/gün, yani ~1.290/ay — ücretsiz katman yapısal olarak yetmiyordu. **Bu rakam
2026-08-31 kota paketinden sonra BAYATTIR** (bulk'a spreads, korner çekimi beş bölgeye, gün içi korner
turu, alternate totals merdiveni; 2026-09-04'ten beri oran yörüngesi turu); yeni günlük tüketim henüz tam bir gün boyunca ölçülmedi ve
`panel.ODDS_API_PLAN_TAHMINI` bu ölçümle güncellenecek.

Panel için ayrıca:

1. `.streamlit/secrets.toml.example` dosyasını `secrets.toml` olarak kopyalayıp
   OIDC istemci bilgilerini ve HTTPS callback adresini girin.
2. `.env` içinde `PANEL_ADMIN_EMAILS`, gerekirse `PANEL_VIEWER_EMAILS` ve en az
   32 baytlık rastgele `AUDIT_LOG_HMAC_KEY` tanımlayın.
3. Yalnız yerel loopback geliştirmede `PANEL_AUTH_MODE=disabled` ile birlikte
   `PANEL_ALLOW_INSECURE_LOCAL=1` kullanılabilir. Bu iki değişken üretimde yasaktır.

## Güvenli dağıtım ve işletim

- `deploy_server.bat` artık temiz Git ağacı ister. Artefakt yalnız izlenen dosyalar
  ve izin verilen `static/` varlıklarından kurulur; iç manifest ve dış SHA-256
  sunucuda doğrulanır. İzlenmeyen rapor, çıktı veya geçici dosya üretime taşınmaz.
- Uzak paket adı sunucuda `mktemp` ile oluşturulur. Her içerik benzersiz
  `<commit>-<sha16>` release dizinine açılır; mevcut release yerinde değiştirilmez.
- Her `requirements.lock` içeriği kendi değiştirilemez, hash-adresli sanal ortamına
  kurulur; aktif release yalnız kendi doğrulanmış ortamını kullanır.
- `deploy/systemd/odds-panel.service` ayrı, girişsiz `odds-panel` kullanıcısı ve
  systemd sandbox ayarlarıyla kurulmalıdır. Dağıtım bu kullanıcı/izinler yoksa
  güvenli biçimde durur.
- `deploy/systemd/odds-api.service` panel v2 API'sini (loopback 8502) aynı
  kullanıcı ve aynı sandbox ayarlarıyla koşturur. `ExecCondition` sayesinde v2
  taşımayan bir release'e geri dönüldüğünde birim **zarifçe atlar** (başarısız
  sayılmaz), böylece acil geri dönüş yolu v2'den bağımsız kalır. Dağıtım
  `current` symlink'ini çevirdikten sonra bu servisi de yeniden başlatır —
  systemd `ExecStart`'ı exec anında çözdüğü için restart olmadan "yeni arayüz /
  eski API" çatallanması oluşurdu.
- Panel v2 arayüzü `python scripts/build_webui.py` ile üretilir (npm ci + build
  + tazelik damgası). Artefakt üreteci damgayı doğrular ve `webui/dist` bayat
  ya da eksikse dağıtımı **reddeder**; dist Git'te izlenmediği için temiz-ağaç
  denetimi onu göremez.
- `deploy/caddy/Caddyfile` TLS, yalnız WireGuard kaynakları, erişim günlüğü ve
  güvenlik başlıkları için üretim şablonudur. Dağıtım sağlık kontrolü Caddy'nin
  aktif, 443'ün açık, sertifikanın güvenilir, güvenlik başlıklarının mevcut ve
  v2 API'sinin yalnız loopback'te olduğunu doğrular. Caddy ortamı için
  `deploy/systemd/caddy-odds-panel.conf` drop-in'i de kurulmalıdır.
- **Yedekleme (OPS-01, 2026-08-10'dan beri canlı): off-host, restic + Backblaze B2.**
  Sunucudaki `/usr/local/bin/odds-backup` her gün 09:40'ta veritabanının
  `VACUUM INTO` anlık görüntüsünü ve **`data/` dizininin tamamını** uçtan uca
  şifreli olarak B2'ye yollar; pazar 10:10'da `prune` (saklama 7 gün / 4 hafta
  / 6 ay). Kapsam 2026-08-18'de **beyaz listeden bilinçli dışlamaya** çevrildi:
  eskiden yalnız `*.log` toplanıyordu ve bu yüzden kanonik ROI defteri
  (`data/roi_results.csv` — kapı sabitlerinin gerekçesi) aylarca yedek dışında
  kalmıştı. Artık yeni bir kanıt dosyası kendiliğinden kapsama girer;
  dışlananlar (canlı DB — VACUUM kopyası kullanılır, elle DB kopyaları,
  önbellek, iş kilitleri) betikte gerekçeleriyle yazılı.
  Depo parolası `/etc/odds-backup.parola` (root:odds-panel 0640) ve Hakan'ın
  parola yöneticisinde — **kaybı yedeklerin kaybıdır**. `monitor` çıktısındaki
  "Off-host yedek" satırı damgayı izler (>48 saat = uyarı).
  **Denetim zinciri ve HMAC escrow:** `data/security_audit.jsonl` yedeğe
  girer ama onu mühürleyen `AUDIT_LOG_HMAC_KEY` **bilerek girmez** (yedek
  deposuna sır taşınmaz; HMAC simetriktir, anahtarı ele geçiren sahte kayıt
  üretebilirdi). Anahtar sunucu dışında escrow edilir ve `odds-backup`
  yalnız sha256 parmak izini damgaya yazar. Escrow'un sınavı
  `odds-restore-tatbikat --zincir`: geri yüklenen zinciri **parola
  yöneticisinden girilen** anahtarla doğrular (`.env`'den okumaz — okusaydı
  hiçbir şey kanıtlamazdı).
  Not: repodaki `scripts/secure_backup.sh` (age ile şifreli yerel yedek) bu
  akıştan ÖNCEKİ çözümdür ve üretimde KULLANILMAZ; yerel/elle yedek için durur.
- Runtime ve CI bağımlılıkları hash kilitlidir. Güncelleme sonrası
  `scripts/generate_hash_lock.py` ile `requirements.lock` ve
  `requirements-ci.lock` yeniden üretilmeli; OSV ve sır kapıları yeşil olmalıdır.

## Komutlar

```
python -m odds_sim.cli fetch-history --leagues E0 D1 SP1 I1 F1 --seasons 5
    Geçmiş sezonların maç sonuçlarını indirir (model eğitimi için).

python -m odds_sim.cli fetch-odds --leagues T1 E0
    Yaklaşan maçların güncel 1X2, alt/üst ve Asya handikapı (spreads — veri
    akımı, karar akışına kapalı) oranlarını The Odds API'den çeker (lig
    başına 1 istek; kredi = market sayısı, bugün 3).

python -m odds_sim.cli fetch-closing [--window-hours 2] [--min-gap 90]
    Yakında başlayacak maçların liglerini çeker — CLV kapanış referansı.
    2026-08-31'den beri kupon şartı YOK: penceredeki TÜM maçların kapanışı
    deftere girer ("sanal CLV" araştırma evreni; CLV kapısının evreni
    değişmedi). Ayrıca gün içi korner keşif turunu koşar (2 saat kadans,
    dar pencere). Penceresinde maç yoksa ya da taze çekim varsa kapanış
    isteği harcamaz; sunucuda 12-23 arası her 30 dakikada cron ile çalışır.

python -m odds_sim.cli list-sports
    The Odds API'nin şu an sunduğu futbol liglerini listeler.

python -m odds_sim.cli status
    Veritabanındaki verinin özetini gösterir.

python -m odds_sim.cli backtest --leagues E0 D1 SP1 I1 F1
    Modeli geçmişte "kullanılsaydı ne olurdu" mantığıyla test eder: ilk 2 sezon
    burn-in, sonrası yalnızca o tarihten önceki maçlarla eğitilmiş modelle
    tahmin edilir. Log-loss, Brier, isabet ve kalibrasyon raporu basar.

python -m odds_sim.cli predict --leagues E0
    Yaklaşan (fetch-odds ile çekilmiş) maçlar için 1X2, alt/üst 2.5 ve KG
    olasılıkları üretir; predictions tablosuna yazar.

python -m odds_sim.cli value --leagues E0 --blend 0.5 --min-ev 0.0
    Model olasılığı ile marjı temizlenmiş piyasa konsensüsünü harmanlar
    (p = blend×model + (1-blend)×piyasa) ve pozitif beklenen değerli (EV)
    seçimleri en iyi oranla listeler. Kelly/8 önerilen kasa yüzdesidir.

python -m odds_sim.cli coupon --leagues E0 --legs 3 [--target-odds 10] [--save]
    Değerli seçimlerden tek maç önerileri ve EV'ye göre en iyi kombineleri
    kurar. --save ile kuponlar veritabanına kaydedilir (sonuç takibi için).

python -m odds_sim.cli settle --leagues T1 E0
    Biten maçların skorlarını çeker (lig başına 2 istek), kupon ayaklarını ve
    kuponları won/lost olarak günceller, ROI raporu basar.
    Skor yazımı ÜÇ kaynağa karşı denetlenir ve hiçbiri skoru geriye dönük
    DEĞİŞTİRMEZ (Y-10 tespit-odaklı): açık kuponlu maçta canlı skor ancak
    geçmiş veri ikizi doğrularsa yazılır (34 saat sonra tek kaynakla yazılır
    ve defterde gerekçelenir); ikinci kaynak sonradan çelişirse
    `score-late-conflict` düşülür; api-football maç bitiminde BAŞKA bir skor
    bildirmişse `settle.provider_score_conflicts` bunu yakalar ve `monitor`
    ile Sonuçlar sayfası işaretler. Üçü de yalnızca GÖRÜNÜR kılar.

python -m odds_sim.cli report
    Kupon performans özeti (istek harcamaz).

python -m odds_sim.cli daily
    Günlük rutin: oranları çek → sonuçları işle → tahminleri güncelle →
    gölge defteri doldur (EV eşiğini geçen TÜM adayların ilk anlık görüntüsü;
    kapıların eledikleri dahil — sezon içinde fırsat maliyeti analizi için) →
    günün kâğıt kuponlarını otomatik kaydet (source='auto', mükerrer +
    maruziyet korumalı; YALNIZ `coupon.MAX_HORIZON_DAYS` = 3 takvim günü
    içindeki maçlardan — Türkiye platformlarının bülten ufku ~2-3 gün
    olduğu için daha ileri tarihli bir kupon açıldığı gün canlıda
    oynanamazdı ve çok erken alınan fiyat CLV'yi iyimser tarafa kaydırır;
    ufuk dışında kalan aday sayısı log'a yazılır ve gölge deftere ufuk
    UYGULANMADAN girer) → ROI raporu (ham + %1 slippage'lı) → canlı izleme
    (log-loss, CLV auto/manuel kırılımıyla, auto-only N/300 sayacı).

python -m odds_sim.cli monitor
    Canlı model izleme: sonuçlanmış maçlardaki tahminlerin log-loss/isabet/
    kalibrasyonu (backtest'in canlı devamı) + CLV (karar kapısı: auto-only
    ort. log CLV %95 alt sınırı > 0 — v1.6.5; beat rate bilgi metriği,
    çizgi %60) + Pinnacle sınavı
    (bahisler keskin piyasa kapanışından oynansaydı ROI / +EV payı).
    NOT: tarihsel defterin fiyatları PRE-CLOSING'tir (ölçüm 2026-08-18) —
    bu senaryo "kapanıştan oynasaydık" sorusunu tarihsel olarak yanıtlamaz.

python -m odds_sim.cli backtest-roi [--blend 0.5]
    Rolling model tahminleri + 2022-25 tarihsel (PRE-CLOSING) oranlarla değer
    stratejisinin ROI simülasyonu; bahis + kalibrasyon kayıtlarını üretir.

python -m odds_sim.cli roi-analiz
    Kayıtların gerçeklik testleri: EV dilimleri, slippage/piyasa-ort. senaryoları,
    kasa yönetimi varyantları (MDD/Sharpe), lig-beceri, NB/ZIP ve alfa
    tabloları. Rapordaki tüm tablolar bu komutla yeniden üretilir.
```

### Telegram bildirimi (isteğe bağlı — bu kurulumda BİLİNÇLİ OLARAK kapalı)

Bu projede kullanılmıyor: panele telefondan VPN ile bakılıyor, rutin token
bulamayınca sessizce atlıyor. Aşağıdakiler yalnız isteyen için referanstır.

Günlük rutinin sonunda yeni kâğıt kuponları ve durumu Telegram'a gönderir:

1. Telegram'da **@BotFather**'a `/newbot` yazıp bot oluşturun, verdiği token'ı alın.
2. Botunuza herhangi bir mesaj atın, sonra tarayıcıda
   `https://api.telegram.org/bot<TOKEN>/getUpdates` açıp `chat.id` değerini okuyun.
3. İkisini `.env` dosyasına `TELEGRAM_BOT_TOKEN` ve `TELEGRAM_CHAT_ID` olarak yazın.

Tanımlı değilse bildirim sessizce atlanır.

### Testler

```
pytest tests -q
```

Panel v2 SPA'sının saf modülleri ayrı koşar (vitest; `tarih.ts`,
`yonlendirme.ts`, `fmt.ts`):

```
npm test --prefix webui
```

İkisi de ağ erişimi gerektirmez. Her push'ta GitHub Actions'ta da koşarlar
([.github/workflows/tests.yml](.github/workflows/tests.yml)) — orada
bağımsız kapılar birbirini gizlemez (`if: !cancelled()`), yani bir lint
hatası gizlilik/tedarik-zinciri taramalarını atlatmaz. SPA testleri ayrıca
`scripts/build_webui.py` içinde koşar: üretime giden baytlar orada
üretildiği için kapının **build'in kendisinde** olması gerekir.

### Günlük otomasyon (Hetzner sunucusunda, 2026-07-18'den beri)

Tüm zamanlamalar 7/24 açık sunucudadır (`/opt/odds_simulator`,
`/etc/cron.d/odds-simulator`, saat dilimi İstanbul):

- **09:00** — `daily`: oran çek → sonuç işle → tahmin güncelle → kâğıt kupon
  kaydet (yalnız 3 gün içindeki maçlardan) → Telegram bildirimi.
- **12:00–23:30 arası her 30 dk** — `fetch-closing`: 2 saat içinde
  başlayacak TÜM maçların liglerini çeker (CLV kapanış referansı; kupon
  şartı 2026-08-31'de kalktı — kuponsuz maçın kapanışı da deftere girer) ve
  gün içi korner keşif turunu koşar; penceresinde maç yoksa ya da taze
  çekim varsa kapanış isteği harcamaz.

Panel `odds-panel.service` ile sürekli açıktır (yalnızca WireGuard arayüzüne
bağlı). Kod güncellemesi: yerelde geliştir → `deploy_server.bat` (data/ hariç
gönderir, sunucuda testleri koşar, paneli yeniden başlatır). Yerel makinede
hiçbir zamanlayıcı yoktur; canlı veritabanı sunucudadır.

Lig kodları: `E0` Premier Lig, `D1` Bundesliga, `SP1` La Liga, `I1` Serie A, `F1` Ligue 1,
`T1` Süper Lig, `N1` Eredivisie, `P1` Primeira Liga, `B1` Belçika, `G1` Yunanistan.
Alt ligler (yalnızca model eğitimi için): `E0B` Championship, `T1B` TFF 1. Lig,
`D1B` 2. Bundesliga, `SP1B` Segunda, `I1B` Serie B, `F1B` Ligue 2.

`fetch-donem` (2026-09-06): api-football yarı bazlı maç istatistiği
(`/fixtures/statistics?half=true`, tablo `donem_istatistik`; Sonuçlar maç
detayının Maç / 1. Yarı / 2. Yarı sekmeleri için SALT GÖSTERİM, karar
akışına girmez). Günlük rutin xG diliminden sonra kendiliğinden koşar
(sezon-major, günde 250 istek, 2024-25'ten geriye dolar); elle
`--kuru / --lig / --sezon / --durum`. Pro aboneliğine bağlı.

`fetch-bet365` (2026-09-06): Bet365 oran yörüngesi — api-football `/odds`
(bookmaker 8) günlük listeleme fotoğrafı (tablo `buro_yorungesi`; AF
kickoff'tan ~14 güne kadar listeler, ilk fotoğraf = Bet365 **açılışı**),
`--kapanis` ile kickoff'a ≤3 sa kala Bet365 kapanışı. Günlük rutin ve
kapanış turu kendiliğinden koşar; Oran Arama'nın Bet365 modundaki
"Açılış" türü buradan dolar. SALT GÖSTERİM, karar akışına girmez; geçmişe
dönük gerçek açılış hiçbir meşru kaynakta olmadığı için arşiv ancak
bugünden ileri birikir. Pro aboneliğine bağlı.

Diğer komutlar: `tune-xi` (zaman ağırlığı taraması), `fetch-btts` ve `fetch-corners`
(KG / toplam korner oranları — **maç başına istek harcar** ve kredi =
market × bölge; btts için günlük rutine koymayın. Korner 2026-08-18'den
beri bu uyarının DIŞINDA: `daily` kapsamlı korner keşfi koşar — yalnız
kalibrasyon kapısını geçen ligler, kickoff ≤36 saat, kota tabanı altında
atlanır — ve 2026-08-31'den beri `fetch-closing` gün içi keşif turları da
ekler (2 saat kadans; daily'nin düştüğü/atladığı günler için ikinci şans).
Korner çekimleri beş bölgeden gelir (`CORNER_REGIONS`, maç başına 5 kredi —
eu'da yalnız Pinnacle korner kote ederken beş bölgede 11 büro ölçüldü;
kırılım: us 4, uk 4, us2 2, eu 1, au 0);
`fetch-closing` açık korner ayaklı maçlara kapanış çeker),
`backtest-corners`, `monitor`, `report`.

Bu uyarının **ikinci istisnası alternate totals**'tır (2026-09-01): `daily`
piyasanın tam gol merdivenini (`alternate_totals`, 0.5–7.5) altı aktif ligde
toplar — kickoff ≤36 saat, 20 saat tazelik, aynı kota tabanı, `regions=eu`
ile maç başına **1 kredi**. Bu bir **araştırma akımıdır ve bahis akışına
yapısal olarak kapalıdır**: defterde ayrı market adı (`alt_totals`) tutulur,
konsensüs kurulamaz, tahmin yazılmaz, sonuçlandırma tanımaz. Amacı
Dixon-Coles gol dağılımına piyasa referansı sağlamaktır. **Okuma şerhi:**
merdivenin yalnız yarım çizgileri (X.5) doğrudan `P(toplam > k)`'dır; tam
çizgiler (2.0, 3.0) push taşır ve çeyrek çizgiler (2.25, 2.75) Asya bölünmüş
bahsidir — üçü de naif okumada aynı yönde yanlıdır.

**Üçüncü istisna oran yörüngesi**dir (2026-09-04): `fetch-closing` her 2 saatte
(`odds_api.YORUNGE_KADANS_SAAT`) önümüzdeki 24 saatte (`YORUNGE_UFUK_SAAT`)
maçı olan aktif liglerin bulk oranını çeker (lig başına 3 kredi) ve
`oran_yorungesi` tablosuna **yalnız konsensüsü** yazar — büro sayısı, bürolar
ortası ortalama fiyat, Pinnacle fiyatı, tetikleyen kaynak; ham büro satırı
yazılmaz. Sabah `daily` ve kapanış çekimleri de aynı tabloya ek istek atmadan
fotoğraf bırakır. Amacı fiyat hareketini (açılış → kapanış yönü) ve gölge
defterin ölçemediği "kapanışa karşı ne kaçırıldı" sorusunu ileride ön-kayıtlı
bir okumayla yanıtlamaktır; bugün tüketicisi yoktur ve `tests/test_yorunge.py`
tabloyu karar akışındaki hiçbir modülün okumadığını kilitler. Kota tabanı
(`KORNER_KOTA_TABANI`) burada da geçerlidir; beklenen maliyet hafta içi ~20,
hafta sonu ~100 kredi/gün, ölçümü haftalık bakım nöbeti okur.

### Korner modeli

5 büyük ligde geçmiş korner sayıları (ayna CSV'lerin HC/AC kolonları) ile ayrı bir
korner modeli eğitilir ([odds_sim/corners.py](odds_sim/corners.py)): takım başına
korner üretme/yaptırma gücü + ev avantajı; toplam korner dağılımından 8.5/9.5/10.5
alt-üst olasılıkları türetilir. Korner sayıları Poisson'dan saçılımlı olduğu için
eğitim verisinden Negatif Binom saçılım parametresi (k) türetilir. Korner tahmini
`corners.MIN_MATCHES=300` eşiğini aşan her ligde çalışır — 2026-08-25 ölçümü: **14 lig**
eşiği aşıyor (T1 620, B1 640 kornerli maç dahil; eşiğin altında kalan tek lig G1, 236).
"Süper Lig'de korner geçmişi ücretsiz kaynaklarda yok" cümlesi bu tarihe kadar burada
bayat durdu.
Günlük rutin ayna verisini tazeleyip Odds API maç kayıtlarına korner sonuçlarını
eşleştirir; korner kupon ayakları böylece otomatik sonuçlanır.

Backtest kapısı (2026-07): korner modeli yalnızca **Serie A ve La Liga'da** frekans
bazını geçti — korner seçimleri değer analizine/kuponlara sadece bu iki ligde girer
(`value.CORNER_VALUE_LEAGUES`); diğer liglerde tahminler panelde bilgi amaçlıdır.

**Fiyat tavanı (2026-08-16):** `MAX_PRICE_CORNERS = 2.50`. Korner dalı o güne
kadar fiyat tavanı taşımıyordu; 1X2'de 2,00 ve alt/üstte 2,50 tavan varken bu
asimetri gerekçesizdi. Tavan **ihtiyattır, ROI'den türetilmemiştir** —
kornerin kapılı ROI kanıtı yok (dayanağı kalibrasyon), bu yüzden değer
alt/üst ailesinden devralınır. Ölçüldü: korner adil fiyatları I1'de
1,14-8,20 / SP1'de 1,16-7,08 aralığına yayılıyor, yani 1X2'de ROI'nin
−%35,6'ya düştüğü uzun-ihtimal rejimine ulaşıyor.

**Akışa bağlandı (2026-08-18):** günlük rutin, kalibrasyon kapısını geçen
liglerde (I1/SP1) kickoff'a ≤36 saat kalan maçların korner oranlarını
kapsamlı biçimde çeker; FD güncel sezon arşivi akmıyorsa lig kendiliğinden
atlanır (korner ayağı `hc+ac` ile yalnız oradan sonuçlanır) ve aylık kota
tabanının altında keşif ertelenir. Açık korner ayaklı maçlara kapanış
çekimi de yapılır — korner ayağının CLV referansı ancak böyle oluşur.
Kornerin kapılı ROI kanıtı bu akışla İLERİYE DÖNÜK birikmeye başlar;
karar anında N'in market bileşimi ayrıca okunur.

Sonraki iyileştirme adayı: uç olasılıklardaki aşırı özgüven (saçılım parametresi).

### İlk yarı modeli

Gol modelinin lambda'ları, veriden öğrenilen yarı bölüşüm oranıyla (ρ: gollerin ilk
yarıda atılan payı, tipik ~0.44) ikiye ayrılır ([odds_sim/halves.py](odds_sim/halves.py));
iki yarının bağımsız Poisson dağılımlarından **İlk yarı 1X2** (`ht_1x2`, oran kaynağı
`h2h_h1` — `fetch-ht` komutu, maç başına 1 istek) ve **İY/MS** 9-sonuç olasılıkları
(`ht_ft` — The Odds API'de `halftime_fulltime` marketi mevcut [2026-07 keşfi]
ama şirketler maç gününe yakın fiyatlıyor; ROI kanıtı olmadığı için panelde
bilgi amaçlı) türetilir. İlk yarı
verisi 10 ligin tamamında mevcut (Süper Lig dahil). Sonuçlandırma: İY skorları
ayna/API-Football ikizinden kopyalanır (`sync_match_stats`).

Backtest kapısı (2026-07): İY 1X2 modeli **10 ligin 10'unda** frekans bazını geçti,
kalibrasyon tutarlı. **Market yine de 2026-08-08'de kupon/değer akışına
KAPATILDI** (Codex 3. tur, MODEL-05): ayrık İY oran geçmişi yok, dolayısıyla
kendi kapılı ROI kanıtı hiç üretilemedi — log-loss başarısı ekonomik kanıt
değildir ("kanıtsız market akışa giremez" ilkesi). Tahminler panelde bilgi
amaçlı durur; kapı ancak kapılı ROI kanıtıyla açılır.

### xG tarihsel toplama (yol haritası #2, 2026-07-24)

[odds_sim/xg.py](odds_sim/xg.py): üç kaynaktan `matches.xg_h/xg_a/xg_source`
kolonlarına — Understat (E0/SP1/I1/F1; `getLeagueData` ucu `X-Requested-With`
başlığıyla, sezon başına 1 istek, 2021-22'den bugüne), API-Football (T1 lig
203 / B1 lig 144; maç başına 1 istatistik isteği, ücretsiz plan yalnızca
2022-24 sezonları + günde 100 istek → günlük rutinin `fetch-xg` dilimi 85
istekle damlatır, backlog ~3 haftada biter, bitince istek harcamaz) ve
2026-08-29'dan beri football-data'nın kendi `HxG/AxG` kolonları (yalnız
2026-27 dosyalarında var; dört FD feeder'ı + T1/B1 Pro yedeği — fill-only,
mevcut Understat/AF değeri asla ezilmez; ana dörtlüye bilerek yazılmaz,
ölçüm `raporlar/fd_hxg_kesif_2026-08-29.md`).
Eşleştirme: tarih ±3 gün + iki takım adı (`teams.py`); tutmazsa sezon içinde
benzersiz ev-deplasman çifti aranır (ertelenen maç vakası) — tekil değilse
uydurulmaz, "eşleşmedi" sayılır. Doğrulama (2022 sezonu): E0/I1 380/380,
SP1 380/380 ("Athletic Club" takma adıyla), F1 380/380, T1 örneklemi 0 kayıp.
Amaç MODEL VALİDASYONU: DC xG/gol harman varyantı çift sınava (kalibrasyon +
kapılı ROI) sokulacak; canlı akışa giriş ancak o sınavla.

## Veri kaynakları ve bilinen kısıtlar

- **Geçmiş sonuçlar:** football-data.co.uk. Bu site Türkiye'den DNS seviyesinde erişime
  engelli olduğu için kod otomatik olarak GitHub'daki güncel aynaya
  ([datasets/football-datasets](https://github.com/datasets/football-datasets)) düşer.
  - Ayna yalnızca 5 büyük Avrupa ligini içerir. Aynada olmayan ligler (T1 Süper Lig,
    N1, P1, B1, G1) için üçüncü kaynak olarak **API-Football** kullanılır
    (`API_FOOTBALL_KEY` gerekli, ücretsiz kayıt: api-football.com). Ücretsiz planda
    günde 100 / dakikada 10 istek sınırı vardır ve erişilebilen sezonlar plana göre
    kısıtlı olabilir — kısıtlı sezonlar hata mesajıyla atlanır.
  - Ayna CSV'lerinde geçmiş kapanış oranları yoktur (sadece sonuç + maç istatistikleri).
    Oran geçmişini `fetch-odds`'u düzenli çalıştırarak kendimiz biriktiriyoruz; bu veri
    ileride değer analizinin geriye dönük testinde kullanılacak.
- **Güncel oranlar:** The Odds API (ayda 20.000 kredi; 2026-08-24'e kadar ücretsiz katman 500'dü).

## Model (Aşama 2)

Dixon-Coles gol modeli ([odds_sim/model.py](odds_sim/model.py)): takım başına hücum/savunma
gücü, ev avantajı, düşük skor düzeltmesi (rho) ve üstel zaman ağırlığı (xi, gün başına).
Skor matrisinden 1X2, alt/üst 2.5 ve KG olasılıkları türetilir.

Model, üst ligi **alt ligiyle birlikte** eğitir (E0+Championship, T1+TFF 1. Lig vb.):
iki lig arasında inip çıkan takımlar ölçekleri birbirine bağlar ve lige yeni çıkan
takımlar varsayılan yerine gerçek maç verisiyle derecelenir. Alt lig maçları yalnızca
eğitimde kullanılır, test/tahmin üst ligdedir.

Backtest sonuçları (son 3 sezon, 28 günde bir yeniden eğitim): 5 ligin tamamında model
log-loss'u frekans bazının altında (örn. E0: 0.984 vs 1.072), isabet ~%52, kalibrasyon
tutarlı. Yeni çıkan (geçmiş verisi olmayan) takımlara lig sonu seviyesi varsayılır ve
çıktıda `!` ile işaretlenir.

Takım adı eşleme ([odds_sim/teams.py](odds_sim/teams.py)): The Odds API'nin uzun adları
("Manchester United") geçmiş verinin kısa adlarına ("Man United") alias tablosu +
normalizasyon + bulanık eşleştirmeyle çevrilir.

## ROI backtesti ve strateji kapıları (2026-07)

`backtest-roi` komutu, rolling model tahminlerini 2022-25 tarihsel oranlarıyla
(harici veri seti: xgabora/Club-Football-Match-Data; piyasa ortalaması + piyasa
maksimumu, [odds_sim/ext_odds.py](odds_sim/ext_odds.py) ile içeri alınır)
birleştirip değer stratejisini simüle eder.

> **Fiyat provenansı ölçüldü (2026-08-18, 7. bağımsız inceleme).** Bu oranlar
> **kapanış değil, PRE-CLOSING**'tir: football-data'nın C eki taşımayan
> kolonlarıyla %100 eşleşir (gerçek kapanış C'li kolonlardadır); ölçüm ham FD
> sezon dosyalarıyla birebir join edilerek yapıldı. Ayrıca defterin `bet365`
> etiketli fiyatı **gerçek Bet365 değil, ~17 büronun ortalamasıdır** (FD `Avg*`
> ile %100, gerçek `B365*` ile %7 eşleşme) — yani **defterde tek bir büronun
> gerçek fiyatı yoktur**. Etiketler kodda bilinçli olarak değiştirilmedi
> (bölüm anahtarı + donmuş defter); ayrıntı ve iki sonucun ölçümü
> [odds_sim/ext_odds.py](odds_sim/ext_odds.py) başında. Marj temizleme **Shin metoduyla** yapılır
(`value.shin_probs`). ~7.400 bahislik bulgular ve türetilen kapılar:

- **1X2:** yalnızca ≤2.00 oranlar pozitif; oran büyüdükçe ROI monoton kötüleşir
  (7+ oranlarda −%35,6; Kelly ağırlıklı, Shin — ölçüm 2026-08-16, önceki
  "−%40" defterden yeniden üretilemedi). → `MAX_PRICE_1X2 = 2.0`. (İY 1X2'ye "ihtiyaten"
  ödünçlenmesi 2026-08-08'de kaldırıldı — İY marketi kanıt gelene dek kapalı.)
- **EV tavanı:** iddia edilen EV büyüdükçe gerçek ROI kötüleşir — model %15'ten
  fazla "değer" görüyorsa piyasa haklıdır (bilgi asimetrisi). → `MAX_EV = 0.15`.
- **Alt/üst:** iki kriterli evrensel lig kapısı — (1) kalibrasyon becerisi
  (blend log-loss < piyasa) VE (2) kapılı ROI > 0. Güncel küme **SP1, I1, B1**
  ve ≤2.50 oranlar (D1 ve F1 ROI'de pozitifti ama beceri kriterini geçemedi —
  şans işareti). → `TOTALS_VALUE_LEAGUES` + `MAX_PRICE_TOTALS`.
- **KG:** tarihsel oran verisi yok → kanıtlanana kadar kupon dışı.
- Kapılardan geçmeyen seçimler panelde "Oynanabilir: —" olarak görünür,
  kuponlara ve otomatik kâğıt bahislere girmez.

Gerçeklik testleri (`roi-analiz`): kârın kaynağı en-iyi-fiyat avcılığıdır —
17 şirket maksimumuyla +%3,7 Kelly ROI, −%2 fiyat kesintisinde +%1,2, piyasa
ortalaması fiyatında −%0,6. Canlıda çoklu büro fiyat karşılaştırması önkoşuldur.
(Son satır 2026-08-18'e kadar "tek büroda / yalnızca Bet365" diye etiketliydi;
ölçüldü, o kolon piyasa ortalamasıdır — **gerçek tek-büro senaryosu bu defterle
hâlâ ölçülememektedir**, yukarıdaki provenans notuna bakın.)
Harman sınavı: kalibrasyonda 1X2 için α≈0 (salt piyasa) kazanır ama ROI sınavında
strateji çöker (499→38 bahis, −%4,4) — seçim sinyali model-piyasa ayrışmasının
kendisidir, harman 0.5'te kalmıştır ("çift sınav ilkesi").

Test edilip **reddedilenler** (kanıt `roi-analiz` tablolarında): sigmoid Kelly
cezası, NB alt/üst, ZIP alt/üst, drawdown-shrinkage freni, lig bazlı harman α'sı.

Risk tavanları: boyutlandırma **Kelly/8**, tek bahis kasa payı ≤%1.25
(Kelly/4'e göre MDD −%40 → −%22, Sharpe yatay); aynı 2 saatlik dilimde toplam
≤%7, pencere başına en fazla 3 bahis ve aynı (lig, market) grubundan en fazla 2
(çeşitlendirme kısıtı). Bütçe, penceredeki adaylara EV/varyans sırasıyla dağıtılır
(açgözlü sırt çantası). CLV referansı: varsa Pinnacle fiyatı.

## Değer analizi ve kuponlar (Aşama 3)

[odds_sim/value.py](odds_sim/value.py): her bahis şirketinin 1/oran toplamı marjı verir;
(1/oran)/marj o şirketin adil olasılığıdır, şirketler arası ortalaması piyasa konsensüsüdür
(en az 3 şirket şartı). Model ve piyasa olasılığı `--blend` ağırlığıyla harmanlanır;
EV = p × en_iyi_oran − 1. Geçmiş verisi olmayan takım içeren maçlar değer analizinden
otomatik dışlanır (`predictions.fallback` bayrağı).

[odds_sim/coupon.py](odds_sim/coupon.py): maç başına en iyi seçim kuralıyla kombinatorik
arama; kombine EV = ∏p × ∏oran − 1. `--save` ile kuponlar `coupons`/`coupon_legs`
tablolarına yazılır; sonuç takibi Aşama 4'te gelecek.

### TL kasa katmanı (2026-07, bütçe Faz 1)

[odds_sim/bankroll.py](odds_sim/bankroll.py): Kelly/8 kasa paylarını TL bahis tutarına
çevirir. Kasa `meta['bankroll_tl']` anahtarında tutulur (panel kenar çubuğu veya
`cli kasa --set`); 0/tanımsız ise katman kapalıdır ve kâğıt akış paydan bağımsız sürer.
Oynanacak platformun bahis minimumu **50 TL platform sabitidir** (kullanıcı ayarı değil):
payı minimuma yetmeyen seçim yukarı yuvarlanMAZ, atlanır — yuvarlamak fiilen Kelly/4+
olurdu (3. hakem turu kanıtı Kelly/8'i seçti). %1.25 bahis tavanı gereği ilk bahsin
açılabildiği asgari kasa 50/0.0125 = **4.000 TL**; altında panel/CLI "akış kapalı" der.
Kupon kaydında pay (`stake_share`) ve o anki kasayla TL tutar (`stake_tl`) sabitlenir
(kasa sonradan değişse de defter değişmez; `stake_tl=0` "min altı — canlıda açılmazdı",
NULL "kayıtta kasa tanımsızdı" demektir). `report` çıktısına ve Kuponlarım'a yalnızca
oynanabilir (≥50 TL) kuponları sayan TL bloku eklenir; birim rapor aynen korunur.

**Faz 2 — bütçe simülasyonu:** [odds_sim/butce.py](odds_sim/butce.py) + `cli butce-sim`
+ panelde "Bütçe" sayfası. 2022-25 kapılı backtest akışı (1.229 ayak / 21 ay; yalnızca
AKTİF 6 lig — aday liglerin 129 ayağı v1.6.5'te çıkarıldı — ve MAÇ BAŞINA TEK SEÇİM —
canlı kupon havuzu kuralı, 3. dış inceleme v1.6.6: aynı maçın iki market seçiminden
yalnız EV-max olanı akışta kalır, 1.339 → 1.229) pakete damıtılır
(`odds_sim/backtest_stream.csv`; `butce-sim
--yenile` ile `roi_results.csv`'den yeniden üretilir — deploy `data/`yi göndermediği için
akış kodla taşınır; league/market/outcome/match_id kolonları audit için akışta korunur).
Monte Carlo
(10.000 ay) kasa senaryolarını karşılaştırır: kapsam, ayak/ay, P(ay zararda), P5/medyan/P95.
Dürüstlük ilkeleri: sonuçlar model olasılığıyla değil GERÇEKLEŞEN maç sonuçlarıyla simüle
edilir; −%1/ayak slippage dahildir; ayak/ay üst sınırdır (pencere tavanı simüle edilmez);
aynı gün/lig korelasyonu ihmal edilir. Bulgular (1.229 ayaklı üretim-eşdeğeri akış):
kasa/kapsam 4k → %22, 6k → %48, 8k → %65, 10k → %79, 12k → %87, 16k → %95;
**P(ay zararda) her kasada ~%38-45** — kasa büyütmek
olasılığı değil kapsamı/bandı değiştirir; riski asıl düşüren geniş akış + küçük paylardır.
ÜRETİM EŞDEĞERİ ANA METRİK (v1.6.6): kapılı akışın slip'li ROI'si tam akışta
+%3,16/+%3,19 iken maç-başına-tek-seçim kuralıyla **+%2,60 düz / +%2,72 Kelly** —
canlıda oynanacak akışın beklentisi budur; tam akış kanıt defteri olarak raporlanmaya
devam eder (`roi-analiz` her ikisini gösterir).

> **Bu bir nokta tahminidir ve aralığı sıfırı içerir (2026-08-18).** Gün-kümeli
> tohumlu bootstrap (10.000 örneklem) %95 iki yönlü aralığı: tek seçim düz
> **[−%2,65, +%7,86]**, Kelly **[−%2,57, +%7,99]**; tam akış düz [−%1,77, +%8,10].
> Yani **bu defterle pozitif kenar istatistiksel olarak kurulmuş değildir** —
> nokta tahmini beklentidir, kanıt değil. Aynı disiplin lig bazında zaten
> uygulanmıştı (`raporlar/y09_lig_kapisi_2026-07-31.md`: hiçbir lig ayırt
> edilemiyor); eksik olan havuzlanmış manşete taşınmasıydı. Aralık `roi-analiz`
> çıktısında **koddan** üretilir (`roi.headline_metric_table`), böylece defter
> yeniden üretilirse kendiliğinden güncellenir. Karar hakemi zaten ileriye
> dönüktür: N≥300 + CLV + log-loss.
>
> **Giriş kapısı alınamayan fiyattan uygulanıyor (aynı turda ölçüldü).** Yayınlanan
> satır EV penceresini MAX fiyattan uygular, slip'i sonra ekler; yani slipli fiyatta
> EV'si %2 eşiğinin altına düşen 210 ayak hâlâ sayılır — canlı akış onları açmaz.
> Aynı kural alınabilir fiyattan uygulandığında **1.019 ayak, +%2,02 düz / +%2,37
> Kelly** (aralık [−%3,62, +%7,72] / [−%3,49, +%8,19]). Fark bacak seçiminden değil
> ayak sayısındandır. Yayınlanan satır düşürülmedi; `roi-analiz` üçünü birden
> gösterir ki "daha iyi görüneni seç" davranışı mümkün olmasın.

**Faz 3 — ay içi takip:** `butce.month_status` içinde bulunulan yerel ayın TL defterini
çıkarır (sonuçlanan K/Z + slip gölgesi, min altı sayısı; yalnızca kasa katmanlı
kuponlar). **Açık risk ay cohort'undan bağımsızdır** (Codex RISK-02, 2026-08-08):
önceki ayda açılıp hâlâ açık olan kupon da sayılır — açık maruziyet geçmiş defter
değil şu anki durumdur; panel bunu "(tüm aylar)" etiketiyle gösterir.
`butce.simulate_month_close` "şu andan ay sonuna" projeksiyonu verir: sonuçlanan
K/Z sabit, açık kuponlar + kalan günlerin akışı tarihsel havuzdan çekilir (açık kuponların
kimliği değil SAYISI kullanılır — model olasılığı devreye girmez). Panelde Bütçe sayfasının
"Ay içi durum" bölümü ve `butce-sim` çıktısının ay bloku bunu gösterir: ayı ekside bitirme
olasılığı + ay sonu bandı. Kötü bir ay tek başına müdahale nedeni değildir (canlıya geçiş
protokolüyle aynı ilke).

### 5. hakem turu eklemeleri (2026-07-21)

**Platform limitleri config'tir:** `platform_min_tl` (varsayılan 50) ve `platform_max_tl`
(varsayılan limitsiz) meta anahtarları; `cli kasa --min/--max` ile güncellenir (panel ayarı
BİLEREK değildir). Gubbing (platform max düşürmesi) veya minimum artışı senaryosunda kod
değişikliği gerekmez. Max limiti tutarı AŞAĞI kırpar: Kelly'nin altında kalmak serbest,
üstüne çıkmak yasaktır.

**Maç günü blok çekilişi + dayanıklılık:** `simulate_matchdays` aynı günün ayaklarını
birlikte çeker (korelasyon doğal yoldan dahil) ve 12 aylık ardışık yol üzerinden MDD ile
"su altı süresi"ni (kasa zirvesi altında geçirilen en uzun süre) verir. Bulgular (2022-25
akışı): blok çekiliş P5'i IID'den belirgin derinleştirmedi — bu akışta aynı gün korelasyonu
zayıf (3 sezon gerçek bir "kara kuğu" kümesi içermeyebilir, ihtiyat notu düşüldü). Asıl
yeni bilgi dayanıklılık: MDD medyanı kasanın ~%16-18'i, su altı süresi medyan ~5 ay,
P95 ~11 ay — pozitif kenarlı sistemde bile yılın çoğunu zirve altında geçirmek normaldir.

**Fırsat maliyeti göstergesi:** minimum filtresine takılan SONUÇLANMIŞ kuponların sanal
K/Z'si (pay × mevcut kasa yaklaşıklaması, slippage'lı) ay defterinde raporlanır — "limit
olmasaydı bu ay ne olurdu". Taksitleri sürdürme motivasyonudur, karar metriği değildir.

**Tavan frekansı analizi (hakem itirazına kanıt):** tavana vuran 343 ayak gerçekte DAHA
İYİ performans verdi (isabet %65.3, düz ROI slip'li +%5.8; tavan altı 1.125 ayak +%1.9).
Aşırı özgüven işareti yok (aşırı özgüvenli kuyruk zaten EV>%15 kapısıyla dışarıda); tavan
genişliği getiri değil risk kararıdır (3. tur Kelly/4 MDD kanıtı) — değişiklik yapılmadı.

**Taban oran + Türkiye makas ölçümü:** her fişte "taban" — seçimin oynanabilir
kaldığı en düşük oran (1/p_est; kombinede 1/tutma). Canlı kural: platformdaki
oran tabanın altındaysa o fiş atlanır — Türkiye oran makası sorununu bahis
başına evet/hayır kararına çevirir. Makas ölçümü ([odds_sim/makas.py](odds_sim/makas.py),
`platform_quotes` tablosu, `cli makas [--ekle]`, panel Kuponlarım'da giriş formu):
kâğıt dönemde 30-50 ayak için platform oranı girilir; ortalama makas, canlıya
geçiş öncesi roi-analiz slippage senaryolarına gerçek girdi olur. Kanıt bağlamı
(tek kaynak `makas.SLIP_ROI_KELLY`, ölçüm 2026-08-16): makas −2% → Kelly ROI
+1,2%; −3% → **−0,6%**, yani −3% makas akışı **zaten** eksiye çevirir; başabaş
nokta bu iki ölçümün arasındadır. Makas ~%3'e ulaşırsa dürüst sonuç "bu
platformda bu haliyle oynanmaz" olur.

**Nesine otomatik ölçüm (makas Faz A):** [odds_sim/nesine.py](odds_sim/nesine.py) —
`bulten.nesine.com` (nesine.com'un kendi bülten servisi; resmî/ilan edilmiş API
DEĞİL, kimlik doğrulamasız herkese açık JSON, günde 1 istek). Günlük rutin,
kuponlar kesildikten hemen sonra açık ayakların Nesine oranlarını çekip makas
defterine yazar (`source='nesine'`); elle form eşleşmeyen ayaklar için yedek.
Seçim eşlemeleri 24.07.2026'da site görüntüsüyle doğrulandı: MTID=1 = MS
(N 1/2/3 = 1/X/2), MTID=12 = Alt/Üst (N1=Alt, N2=Üst; SOV = çizgi). Format
kayarsa akıl sağlığı kontrolü (maç sayısı + MS marj bandı) yazımı durdurur —
sessizce yanlış ölçüm yerine gürültüyle elle protokole dönüş. Metodoloji:
makas, fiş fiyatına değil ÖLÇÜM anındaki uluslararası en iyi fiyata karşı
hesaplanır (`ref_price`; rutin oranları aynı sabah çektiği için bedava) —
kupon erken kesilip Nesine maçı geç listelediğinde oran hareketi makasa
karışmaz. Kuponlarım fişlerinde tüm ayakları ölçülen kuponun toplam Nesine
oranı tabanla karşılaştırılır: altındaysa kırmızı "NESİNE TABAN ALTI" uyarısı
(o fiş Nesine'de oynanmazdı).

**Nesine payı yeniden kalibrasyonu (7. hakem turu, HAYATİ):** taban kuralı
"oynanabilir mi"yi çözer; "KAÇA oynanır" Nesine oranıyla YENİDEN hesaplanır.
Düşük oranda uluslararası fiyata göre mühürlenmiş payı basmak aşırı bahistir
(örnek: p=%55, uluslararası 2.00 → Kelly/8 %1.25; Nesine 1.85'te doğru pay
%0.26 — aynı payı basmak ~5× aşırı bahis, Kelly/2'den agresif). Fişlerde
"NESİNE oran · ₺" rozeti bu yeniden kalibre tutarı gösterir; canlıda oynanacak
tutar mühürlü pay değil BUDUR. Küçülen paylar 50 TL minimuma daha sık takılır —
makas raporundaki "birleşik huni" metriği (taban + MBS + yeniden kalibre pay)
tekli akışın Nesine'de gerçekten oynanabilir payını ölçer.

**Son saniye kontrolü (canlı işlem kuralı, 7. hakem turu):** kupon platforma
girilirken ekrandaki ANLIK oran, fişteki taban oranının altındaysa — 0.01
bile — kupon DERHAL iptal edilir. Sabah ölçümü onay vermiş olsa dahi kural
budur; FOMO'ya karşı tek panzehir yazılı kuraldır.

**İki dünya raporu (v1.7 artefaktı):** birim kâğıt defter "kısıtsız
uluslararası platformda ne olurdu" sorusunun cevabıdır (kuponlar uluslararası
fiyatla kesilir ve Nesine kısıtlarından bağımsız sonuçlanır); taban+MBS+pay
kayıtları ise "Nesine gerçeğinde ne kalır" alt kümesini tanımlar. v1.7'de iki
dünyanın ROI'si yan yana raporlanır.

**Hacim çölü beklentisi (8. tur kapanışı):** 4.000 TL kasada oynanabilirlik
eşiği (%1.25 pay) Kelly tavanının kendisidir; Nesine kalibrasyonu payları
küçülttüğü için kasa ~8-10k'ya ulaşana dek TL katmanında günlerce/haftalarca
SIFIR oynanabilir fiş görülebilir. Bu bir arıza değil, 50 TL mutlak kısıtın
koruma biçimidir — İŞLEM YAPMAMAK DA +EV KARARDIR. MBS/minimum kuralları
asla esnetilmez. Kâğıt kanıt defteri bu çölden ETKİLENMEZ: N/CLV/log-loss
sayaçları kısıtlardan bağımsız dolar.

**Platform stratejisi yeniden değerlendirme tetiği (önceden yazılmış karar):**
N≥300 dolduğunda iki dünya raporunda (a) kısıtsız defter ROI ≥ +%3 VE
(b) birleşik huni tekli akışın ≥%80'ini boğuyorsa, "platform stratejisi
yeniden değerlendirme" maddesi tetiklenir. Tetik yalnızca DEĞERLENDİRMEYİ
başlatır; alternatifin ne olacağı (limit görüşmesi, akış kompozisyonu,
başka yasal seçenekler) ayrı bir karardır ve yurt dışı/lisanssız platform
seçenekleri Türkiye'de oyuncular için de yasal yaptırım alanıdır — bu
boyut model kapsamı dışındadır ve kullanıcının kendi araştırma/karar
alanına bırakılmıştır.

**Canlı işlem günlüğü (8. tur):** kupon platforma girilirken görülen ANLIK
toplam oran ve verilen karar (oynandı/iptal) `execution_log` tablosuna işlenir
(panel Kuponlarım'daki form). İptal kayıtları kayıp veri değil ALTIN veridir:
sabah yakalanan değerin piyasa tarafından ne hızla fiyatlandığını ölçer —
CLV'nin tamamlayıcısı. Kayma = görülen oran / sabah Nesine ölçümü (yoksa fiş
oranı) − 1.

**Canlıya geçiş sayacı (panel Özet):** üç kapının canlı durumu — sonuçlanan
OTOMATİK ayak N/300 (manuel/yangın-merdiveni kuponlar sayaca girmez — v1.6.5),
CLV kapısı ve canlı log-loss (bant 0.97–1.01; kapı üst
sınıra bakar, küçük örneklemde bandın altı şans olabilir ve engel değildir).
Eşiği geçen kapı yeşile döner; üçü yeşilse "HAZIR". Kaynak: `monitor.readiness`.
CLV kapısının formülasyonu (v1.6.5 kararı, kâğıt defter boşken donduruldu):
maç-günü kümeli **ortalama log CLV'nin %95 alt güven sınırı > 0** — beat rate
(hedef çizgisi %60) panelde BİLGİ metriği olarak kalır, karara girmez. Gerekçe:
beat rate büyüklüğü atar; çok küçük artı + az büyük eksi profili (örn. %60
ayakta +%1, %40'ta −%2,5 → beat %60 ama ortalama CLV −%0,4) eski kapıyı
geçerdi. Alt sınır şartı n=300'de kabaca "ortalama CLV ≥ +%0,7" ekonomik
eşiğine denk gelir (%1 ödeme kesintisi + Türkiye makası varken bunun altı
zaten oynanmazdı); tek maç günüyle aralık kurulamaz, kapı kapalı kalır.
Erken sezon notu (6. hakem turu): ilk ~4 haftada log-loss'un bandın üstünde
gezmesi "model bozuldu" değil "örneklem küçük + kadrolar oturmamış" demektir —
eşik GEVŞETİLMEZ, karar zaten N≥300'de verilir; erken haftalardaki kırmızı
kapı "bekle ve örneklemi büyüt" olarak okunur, müdahale nedeni değildir.
Karar anında ek kontrol: lig bileşimi (tek ligin payı >%40 ise örneklem uzar) VE
market bileşimi (3. dış inceleme, v1.6.6): log-loss kapısı 1X2 vekilidir, akışın
kanıtı ağırlıkla alt/üst marketinden geliyorsa CLV/N o markette de kendi başına
ikna edici olmalıdır — panel ve `monitor` kanıt bileşimini market kırılımıyla gösterir.

**Kanıt eşikleri panosu (2026-09-03; panel Veri Yönetimi + `monitor` —
kart 2026-09-05'e kadar Özet'teydi, Hakan kararıyla taşındı, yalnız yüzey
değişti):** bekleyen
ön-kayıtlı eşiklerin tamamı tek listede — N/300, CLV ön-şartları (maç günü,
kapanış kapsamı, alt sınır), log-loss bandı, gölge defterin 1X2 fiyat tavanı
sınıfı (yeniden koşum eşiği ≥400 ayak / ≥40 maç günü — 2026-09-05'te
200/20'den taşındı, rapor 2026-09-05 §7; 200/20 aynı gün dolmuş ve üçüncü
koşum yapılmıştı),
korner sınav protokolünün örneklem eşikleri (Y-09 min-N üçlüsü, lig başına
maç günü), LOO konsensüs protokolü ve alternate totals protokolünün
(ikisi de 2026-09-03'te veri görülmeden donduruldu:
`raporlar/loo_konsensus_sinav_protokolu_2026-09-03.md` →
`arastirma/loo_sinavi.py`, `raporlar/alt_totals_sinav_protokolu_2026-09-03.md`
→ `arastirma/alt_totals_sinavi.py`; ikincisinin ön-şartı olan model
defteri `data/alt_totals_model.csv` daily'de dolar) örneklem
sayaçları. **Kapı değil, sayaçtır:** hiçbir satır karar vermez; eşikler
kodun dondurulmuş sabitlerinden okunur (`monitor.N_TARGET`, `roi.GATE_MIN_*`)
ve sonuç büyüklüğü (ROI, CLV farkı) basılmaz — protokollerin tek bakış
kuralı sonuca bakmayı yasaklar, sayaca değil. Kaynak: `odds_sim/esikler.py`;
monitor ile panel aynı fonksiyonu okur, ayrışamaz (testle kilitli).

**Kâr alma (temettü) protokolü — canlı dönem için, şimdiden yazıldı:** kasa hedefi
10.000 TL; kasa 15.000 TL'yi aştığında aşan kısmın aylık net kârının %50'si sistemden
çekilir (reel paraya döner), kalan yarısı kasada birikir. Çekimler kasa güncellemesiyle
kaydedilir; Kelly payları güncel kasadan hesaplandığı için protokol boyutlandırmayı
otomatik ölçekler. Amaç: kâğıt başarıyı gerçek hayatta ödüllendirmek ve büro limitlerine
(gubbing) yaklaşırken sistemde gereksiz sermaye tutmamak.

## Veritabanı

`data/odds_sim.db` (SQLite). Tablolar:

- `matches` — maçlar (bitmiş sonuçlar + yaklaşan fikstür). Benzersizlik: lig + tarih + ev + deplasman.
- `odds` — oran kayıtları (maç, bahis şirketi, market, seçim, oran, çekilme zamanı).
  Geçmiş kapanış oranlarında `fetched_at = 'closing'`.
- `predictions` — model olasılıkları (maç, market, seçim, olasılık, model adı, fallback bayrağı).
- `coupons` / `coupon_legs` — kaydedilen kupon önerileri ve ayakları (durum: open/won/lost).
  `stake_share`/`stake_tl`: kayıt anındaki Kelly/8 payı ve TL tutarı (TL kasa katmanı).

## Uyarı

Bu yazılım istatistiksel tahmin üretir; kazanç garantisi yoktur. Bahis kararları ve
sorumluluğu tamamen kullanıcıya aittir.
