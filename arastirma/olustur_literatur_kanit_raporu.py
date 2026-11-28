from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path


ROOT = Path(r"C:\Users\USER\Desktop\odds_simulator")
REPORT_DIR = ROOT / "raporlar"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

generated_at = datetime.now().astimezone().isoformat(timespec="seconds")

sources = [
    {
        "id": "evidence_coding",
        "label": "Sekiz çalışma için elle kodlanmış kanıt matrisi",
        "path": "arastirma/olustur_literatur_kanit_raporu.py",
        "query": {
            "engine": "manual_review",
            "language": "python",
            "query": "verified_components = forward_oos + probability_calibration + economic_backtest + return_uncertainty + direct_htft",
            "description": "Yayıncı kayıtları ve erişilebilen tam metinlerden doğrulanan değerlendirme unsurlarını çalışma düzeyinde kodlar.",
            "executed_at": generated_at,
        },
    },
    {
        "id": "dixon_coles_1997",
        "label": "Dixon ve Coles (1997) - Oxford Academic",
        "href": "https://academic.oup.com/jrsssc/article-abstract/46/2/265/6990546",
    },
    {
        "id": "karlis_ntzoufras_2003",
        "label": "Karlis ve Ntzoufras (2003) - Wiley",
        "href": "https://rss.onlinelibrary.wiley.com/doi/10.1111/1467-9884.00366",
    },
    {
        "id": "koopman_lit_2015",
        "label": "Koopman ve Lit (2015) - VU tam metin ön baskı",
        "href": "https://research.vu.nl/ws/files/3167073/12099.pdf",
    },
    {
        "id": "baio_blangiardo_2010",
        "label": "Baio ve Blangiardo (2010) - UCL tam metin",
        "href": "https://discovery.ucl.ac.uk/id/eprint/16040/1/16040.pdf",
    },
    {
        "id": "brechot_flepp_2020",
        "label": "Brechot ve Flepp (2020) - SAGE kısıtlı erişim özeti",
        "href": "https://journals.sagepub.com/doi/10.1177/1527002519897962",
    },
    {
        "id": "boshnakov_kharrat_mchale_2017",
        "label": "Boshnakov, Kharrat ve McHale (2017) - Manchester kabul edilmiş metin",
        "href": "https://pure.manchester.ac.uk/ws/portalfiles/portal/49399144/ijfpaper.pdf",
    },
    {
        "id": "angelini_de_angelis_2019",
        "label": "Angelini ve De Angelis (2019) - ScienceDirect",
        "href": "https://www.sciencedirect.com/science/article/pii/S0169207018301134",
    },
    {
        "id": "rue_salvesen_2000",
        "label": "Rue ve Salvesen (2000) - Wiley",
        "href": "https://rss.onlinelibrary.wiley.com/doi/10.1111/1467-9884.00243",
    },
]

evidence_sql = """
WITH evidence(
    paper, year, method_family, access_level,
    forward_oos, probability_calibration, economic_backtest,
    return_uncertainty, direct_htft
) AS (
    VALUES
    ('Dixon-Coles (1997)', 1997, 'Poisson/DC', 'Yayıncı özeti', 1, 0, 1, 0, 0),
    ('Rue-Salvesen (2000)', 2000, 'Bayesian dinamik GLM', 'Yayıncı özeti', 0, 0, 1, 0, 0),
    ('Karlis-Ntzoufras (2003)', 2003, 'Bivariate Poisson', 'Yayıncı özeti', 0, 0, 0, 0, 0),
    ('Baio-Blangiardo (2010)', 2010, 'Bayesian hiyerarşik Poisson', 'Tam metin', 0, 0, 0, 0, 0),
    ('Koopman-Lit (2015)', 2015, 'Dinamik bivariate Poisson', 'Tam metin ön baskı', 1, 0, 1, 0, 0),
    ('Boshnakov vd. (2017)', 2017, 'Weibull count + copula', 'Kabul edilmiş tam metin', 1, 1, 1, 1, 0),
    ('Angelini-De Angelis (2019)', 2019, 'Piyasa etkinliği', 'Geniş yayıncı önizlemesi', 0, 0, 1, 0, 0),
    ('Brechot-Flepp (2020)', 2020, 'xG performans değerlendirmesi', 'Kısıtlı yayıncı özeti', 0, 0, 0, 0, 0)
)
SELECT *,
       forward_oos + probability_calibration + economic_backtest
       + return_uncertainty + direct_htft AS verified_components
FROM evidence
ORDER BY verified_components DESC, year ASC
""".strip()

with sqlite3.connect(":memory:") as connection:
    connection.row_factory = sqlite3.Row
    evidence_rows = [dict(row) for row in connection.execute(evidence_sql).fetchall()]

evidence_source = next(item for item in sources if item["id"] == "evidence_coding")
evidence_source["query"].pop("query", None)
evidence_source["query"].update({"engine": "sqlite", "language": "sql", "sql": evidence_sql})

evaluation_chart = {
    "id": "evaluation_coverage",
    "title": "Çalışma bazında doğrulanabilen değerlendirme kapsamı",
    "subtitle": "Beş unsur sayıldı: ileri tarihli OOS, olasılık kalibrasyonu, ekonomik backtest, getiri belirsizliği ve doğrudan HT/FT testi.",
    "intent": "comparison",
    "question": "İncelenen çalışmaların hangileri önerilen doğrulama protokolünün daha fazla unsurunu doğrulanabilir biçimde içeriyor?",
    "rationale": "Yatay çubuklar, heterojen performans yüzdelerini karşılaştırmadan sekiz çalışmadaki doğrulama kapsamı boşluklarını görünür kılar.",
    "type": "horizontalBar",
    "dataset": "evidence_coverage",
    "sourceId": "evidence_coding",
    "encodings": {
        "x": {"field": "paper", "type": "nominal", "label": "Çalışma"},
        "y": {"field": "verified_components", "type": "quantitative", "label": "Doğrulanmış unsur sayısı"},
    },
    "valueFormat": "number",
    "layout": "full",
    "labels": {"values": "all"},
    "settings": {"sort": "descending"},
}


def block(block_id: str, body: str) -> dict[str, str]:
    return {"id": block_id, "type": "markdown", "body": body.strip()}


blocks = [
    block(
        "title",
        """
# Futbol Skor ve HT/FT Tahmini İçin Kaynak Denetimli Literatür Matrisi
""",
    ),
    block(
        "technical_summary",
        """
## Teknik sonuç: Literatür güçlü bileşenler sunuyor, fakat doğrudan HT/FT modeli sunmuyor

- İncelenen sekiz çalışmanın hiçbiri dokuz sınıflı devre/maç sonucu pazarını doğrudan tahmin edip kalibrasyonunu sınamıyor. Bu nedenle HT/FT modeli, mevcut çalışmaların aynen kopyası değil; doğrulanmış parçaların yeni bir ortak mimaride birleştirilmesi olmalıdır.
- En savunulabilir çekirdek, Dixon-Coles düşük skor düzeltmesini veya bivariate Poisson bağımlılığını, zamana göre değişen takım güçleriyle birleştirmektir. Koopman-Lit bu dinamik birleşim için en güçlü yöntemsel dayanağı sağlar.
- Boshnakov-Kharrat-McHale çalışması, rolling out-of-sample tahmin, kalibrasyon eğrileri ve önceden ayrılmış bahis testi bakımından sekizli içindeki en ayrıntılı doğrulama örneğidir. Bildirilen getiriler umut vericidir ancak seçilen bahis alt kümesine, eşik seçimine ve tek lig dönemine bağlıdır.
- Bookmaker oranları yalnızca bahis kararı için değil, güçlü bir tahmin kıstası ve olası bir önsel özellik olarak kullanılmalıdır. Angelini-De Angelis, ortalama oranlarla en iyi mevcut oranların aynı ekonomik sonucu vermeyebileceğini gösterir.
- xG, Brechot-Flepp çalışmasında performans değerlendirmesi için kullanılır; tek başına doğrulanmış bir skor veya HT/FT tahmin motoru değildir. Tarihsel skor tekrarları ve fikstür zincirleri ise bu sekiz kaynakta bilimsel bir tahmin yöntemi olarak desteklenmez.
""",
    ),
    block(
        "scope_and_definitions",
        """
## Kanıt kapsamı ve güven düzeyleri

Bu rapor, önceden DOI düzeyinde doğrulanan sekiz çekirdek çalışmayı kapsar. Üç çalışma ayrıntılı tam metinden incelendi: Koopman-Lit ön baskısı, Baio-Blangiardo yazar metni ve Boshnakov-Kharrat-McHale kabul edilmiş metni. Diğer beş çalışma için yayıncı özeti, genişletilmiş yayıncı önizlemesi veya bibliyografik kayıt kullanıldı. Tam metin görülmeyen çalışmalarda tablo numarası, kesin getiri ve ayrıntılı örneklem iddiaları rapora alınmadı.

**Doğrudan HT/FT kanıtı**, bir çalışmanın hem devre hem maç sonu durumlarını hedef olarak kullanması demektir. **Dolaylı uygunluk**, model bileşeninin HT ve ikinci yarı skor artışlarına uygulanabilir olmasıdır; bu sınıflama raporun metodolojik çıkarımıdır, makalenin ampirik bulgusu değildir.

Tarihsel örüntü, aynı skorların veya fikstür zincirlerinin geçmişte tekrarlanmasına dayalı kural üretimini ifade eder. Böyle bir özellik yalnızca maç başlamadan önce hesaplanabiliyor, minimum destek eşiği taşıyor ve dokunulmamış gelecek dönemde ek değer gösteriyorsa modele alınmalıdır.
""",
    ),
    block(
        "evidence_matrix",
        """
## Sekiz çalışma farklı sorunları çözüyor

**Dixon ve Coles (1997).** [DOI kaydı](https://doi.org/10.1111/1467-9876.00065). İngiliz lig ve kupa verisiyle Poisson regresyonu, takım hücum-savunma gücünü, düşük skor düzeltmesini ve zamansal ağırlığı birleştirir. Yayıncı özeti 1995-1996 oran sınamasında pozitif getiri bildirir; ayrıntılı sayı tam metin olmadan kullanılmadı. HT/FT için dönemsel Poisson baseline'ının temelidir.

**Rue ve Salvesen (2000).** [DOI kaydı](https://doi.org/10.1111/1467-9884.00243). Premier League ve Division 1'in 1997-1998 sezonunda Bayesian dinamik GLM ve MCMC kullanır. Bahis, sıralama ve sürpriz maç uygulamaları vardır; kesin getiri doğrulanmış tam metin olmadan kullanılmadı. HT/FT mimarisine dinamik takım gücü katmanı sağlar.

**Karlis ve Ntzoufras (2003).** [DOI kaydı](https://doi.org/10.1111/1467-9884.00366). Bivariate Poisson ile ev-deplasman skor korelasyonunu ve beraberlikler için diagonal inflation'ı inceler. Yayıncı kaydı 1991-1992 Serie A ve 1999 su topu uygulamalarını doğrular; rolling ekonomik test doğrulanmadı. Ortak skor bağımlılığı için adaydır.

**Baio ve Blangiardo (2010).** [DOI kaydı](https://doi.org/10.1080/02664760802684177). Tam metin, Serie A 1991-1992'de 306 ve 2007-2008'de 360 maçı kapsar. Bayesian hiyerarşik Poisson ve overshrinkage için üç bileşenli karışım önerir. Posterior predictive kontrol vardır, fakat gerçek rolling test yoktur. Yeni takım ve küçük örneklem düzenlileştirmesinde değerlidir.

**Koopman ve Lit (2015).** [DOI kaydı](https://doi.org/10.1111/rssa.12042). Dokuz EPL sezonunda stokastik takım güçlerini bivariate Poisson state-space modelinde birleştirir. Son iki sezon out-of-sample'dır; yazarlar bahis örneğinden kesin sonuç çıkarılamayacağını belirtir. HT ve ikinci yarı için dinamik latent güç bakımından en güçlü dayanaklardan biridir.

**Boshnakov, Kharrat ve McHale (2017).** [DOI kaydı](https://doi.org/10.1016/j.ijforecast.2016.11.006). On EPL sezonunda Weibull count marjinalleri, Frank copula ve zaman ağırlıklı takım güçleri kullanır. 4,5 sezonluk rolling pencere, 1.140 OOS maç, kalibrasyon ve Kelly testi içerir. Dağılım ve bağımlılık için güçlü challenger'dır.

**Angelini ve De Angelis (2019).** [DOI kaydı](https://doi.org/10.1016/j.ijforecast.2018.07.008). Geniş yayıncı önizlemesi 41 bookmaker, 11 lig ve 33.060 maçı doğrular. Ortalama oranlarda bahisçi üstünlüğü bulunmazken en iyi oranlarda üç ligde kârlı fırsat bildirilir. De-vig piyasa priorı ve ekonomik kıyas tasarımını destekler.

**Brechot ve Flepp (2020).** [DOI kaydı](https://doi.org/10.1177/1527002519897962). Kısıtlı yayıncı özeti, xG'nin kısa dönem sonuç rastlantısallığını performans değerlendirmesinden ayırmak için kullanıldığını doğrular. Skor tahmini veya ekonomik backtest kanıtı yoktur; xG çekirdek model değil, özellik katmanı olarak ele alınmalıdır.
""",
    ),
    block(
        "paper_level_findings",
        """
## Tam metinler doğrulama tasarımındaki kritik farkları ortaya çıkarıyor

**Koopman-Lit**, dokuz EPL sezonunu kullanır; ilk yedi sezon model kurulumu ve tanılama, son iki sezon 760 bahis fırsatından oluşan out-of-sample dönemdir. Buna rağmen getiri, değer eşiğine ve az sayıdaki yüksek oranlı sonuca duyarlıdır. Makale açıkça bahis bölümünün kesin sonuç üretmediğini söyler. Bu nedenle çalışma, dinamik model lehine güçlü bir yöntem kanıtıdır; tekrarlanabilir kâr garantisi değildir.

**Baio-Blangiardo**, 1991-1992 sezonunda 18 takım ve 306 maçla koşullu bağımsız Poisson skorları, ortak hiyerarşik hiperparametreler üzerinden ilişkilendirir. 2007-2008 örneğinde 20 takım ve 360 maç bulunur. Basit hiyerarşi uç takımları ortalamaya fazla çektiği için üç bileşenli saldırı-savunma karışımı önerilir. Ancak yazarların belirttiği üzere bütün sezon sonuçlarıyla parametreleri kurup aynı sezonu tek partide üretmek, ileri tarihli gerçek tahmin değildir.

**Boshnakov-Kharrat-McHale**, 2006/07-2015/16 arasında 10 EPL sezonu kullanır. Model her hafta 4,5 sezonluk 1.710 maçlık pencereyle yeniden kurulur ve sonraki haftayı tahmin eder. Toplam 1.140 out-of-sample maçın 120'si değer eşiğini belirlemek için ayrılır; kalan 1.020 maç nihai bahis testidir. Copula-Weibull modeli için bildirilen ROI, 1X2 pazarında yüzde 21,2 ve 2,5 gol pazarında yüzde 15,5'tir. Bu sonuç 100 bootstrap tekrarıyla incelenmiştir; yine de bahislerin seçilmiş bir alt kümeye ait olması ve tek lig dönemi dış geçerliliği sınırlar.

**Angelini-De Angelis**, bahis ekonomisinin model doğruluğundan ayrı değerlendirilmesi gerektiğini gösterir. Ortalama piyasa oranları kullanıldığında saptanan yanlılıklar bookmaker lehinedir. Farklı bookmakerlar arasındaki en iyi oran seçildiğinde ise üç ligde favourite-longshot bias, komisyonu aşan fırsat üretir. Sonuç, hangi oran anlık görüntüsünün kullanıldığının backtest sonucunu değiştirebileceğini gösterir.
""",
    ),
    block(
        "model_comparison",
        """
## Proje için model ailesi değil, kontrollü bir model merdiveni gerekiyor

- **Zorunlu alt sınırlar:** Bağımsız Poisson basit ve yorumlanabilirdir; skor bağımlılığını kaçırır. Dixon-Coles düşük skor hücrelerini ve yakın geçmişi düzeltir; ana klasik baseline olmalıdır.
- **Bağımlılık modelleri:** Bivariate Poisson ev-deplasman skor korelasyonunu açıkça modeller, fakat standart biçimi sınırlı bağımlılık taşır. Weibull count + copula daha esnektir; karmaşıklığı ve tek bir güçlü çalışmaya dayanması nedeniyle challenger olarak kalmalıdır.
- **Düzenlileştirme ve zaman:** Bayesian hiyerarşi yeni takımlar ile küçük örneklemlerde kısmi pooling sağlar; overshrinkage riski taşır. Dinamik state-space form değişimini latent güçte taşır ve önerilen üretim çekirdeğidir.
- **Harici bilgi:** xG, skor öncesi performans kalitesini yakalayabilir; sağlayıcı tanımı ve fiyatlara gömülme riski vardır. De-vig piyasa olasılığı güçlü bir baseline, prior ve stacking girdisidir; marj yöntemi ile oran zamanı sabitlenmelidir.
- **Tarihsel örüntü:** Skor ve fikstür tekrarları nadir bağlam sinyali yakalayabilir; büyük hipotez uzayı ve seçim yanlılığı nedeniyle yalnızca shrinkage, minimum destek ve çoklu-sınama kontrolüyle yardımcı özellik olarak kullanılmalıdır.
""",
    ),
    block(
        "htft_architecture",
        """
## Önerilen HT/FT mimarisi iki bağlantılı skor sürecini modellemeli

Tam zaman skoru doğrudan tek Poisson çekilişi olarak üretmek yerine maç iki döneme ayrılmalıdır:

1. İlk yarı skorları `(H1, A1)`, dinamik takım hücum-savunma güçleri, ev avantajı, xG formu ve maç öncesi piyasa priorıyla tahmin edilir.
2. İkinci yarı skor artışları `(H2, A2)`, ilk yarı skor durumu ve yalnızca maç öncesinde mevcut değişkenlerle koşullandırılır. Canlı kullanım ayrıca devre xG'si, kırmızı kart ve oyuncu değişikliği gibi devre anı verilerini ayrı bir sürümde kullanabilir.
3. Maç sonu skoru `(H1 + H2, A1 + A2)` olarak kurulur. Dokuz HT/FT olasılığı, uygun skor hücreleri toplanarak elde edilir.
4. İlk sürümde Dixon-Coles düzeltmeli dönemsel Poisson kullanılmalı; dinamik bivariate Poisson ve Weibull-copula modelleri challenger olarak aynı rolling bölmelerde karşılaştırılmalıdır.
5. Piyasa olasılığı yalnızca rakip değil, stacking girdisi olarak da sınanmalıdır. Modelin piyasanın üzerinde bilgi taşıyıp taşımadığı, market-only modele karşı ek log-loss ve kalibrasyon kazanımıyla ölçülmelidir.

Bu yapı, `HT=beraberlik, FT=ev` gibi bir sınıfı tarihsel tekrar sayısından değil, ortak skor sürecinden üretir. Böylece dokuz sınıf birbiriyle tutarlı olur ve 1X2, toplam gol ve doğru skor pazarları aynı temel dağılımdan türetilebilir.
""",
    ),
    block(
        "validation_protocol",
        """
## Başarı ölçütü isabet değil, zaman içinde kalibre edilmiş ek olasılık değeridir

**Zaman bölmesi:** Lig ve sezonlar kronolojik rolling-origin düzende yürütülmelidir. Her maç için veri kesim zamanı kaydedilmeli; sonradan düzeltilen kadro, xG veya kapanış oranı tahmin girdisine sızmamalıdır.

**Tahmin metrikleri:** Dokuz sınıflı HT/FT için ana metrikler multiclass log-loss ve Brier score olmalıdır. Sınıf bazında kalibrasyon eğrileri, calibration intercept/slope ve güven aralıkları raporlanmalıdır. RPS yalnızca önceden gerekçelendirilmiş bir sınıf sıralaması varsa kullanılmalıdır; HT/FT'nin dokuz hücresi doğal olarak tek boyutlu sıralı değildir.

**Kıyaslar:** Bağımsız Poisson, Dixon-Coles, dinamik bivariate Poisson, xG eklenmiş dinamik model, Weibull-copula ve de-vig market-only model aynı maçlarda karşılaştırılmalıdır. Model seçimi yalnızca final test döneminden önce yapılmalıdır.

**Ekonomik test:** Oran anlık görüntüsü, bookmaker kapsamı, marj temizleme yöntemi, minimum odds, bahis limiti ve stake kuralı sabitlenmelidir. Unit stake ile capped fractional Kelly birlikte raporlanmalı; kapanış çizgisi değeri, ROI, maksimum düşüş, bahis sayısı ve bootstrap güven aralıkları verilmelidir.

**Çoklu sınama:** Bu sekiz kaynak çoklu model ve örüntü aramasını yeterince ele almıyor. Proje, model varyantlarını önceden kaydetmeli; özellik ve kural taramalarında Holm veya Benjamini-Hochberg düzeltmesi uygulamalı ve seçilmiş stratejiyi son bir dokunulmamış dönemde yeniden sınamalıdır. Tarihsel örüntü ailesi ayrıca permütasyon ve sahte fikstür testlerinden geçmelidir.
""",
    ),
    block(
        "limitations",
        """
## Kanıtın sınırları raporlanan getirilerden daha önemlidir

- Çalışmalar farklı lig, dönem, oran sağlayıcısı ve bahis kuralı kullanır; ROI değerleri doğrudan karşılaştırılamaz.
- Dixon-Coles, Karlis-Ntzoufras, Rue-Salvesen ve Brechot-Flepp için bu turda ayrıntılı yayıncı tam metni doğrulanamadı. Bu kaynaklara ait ayrıntılı tablo değerleri rapora alınmadı.
- Koopman-Lit metni yayın öncesi sürümdür; Boshnakov-Kharrat-McHale metni kabul edilmiş yazar sürümüdür. Bibliyografik kayıtlar yayıncı DOI'siyle sabitlendi, ancak sayfa düzeni nihai baskıdan farklı olabilir.
- Boshnakov çalışmasındaki yüksek ROI, önceden seçilmiş bahis alt kümesine aittir ve tek başına piyasa üstü genellenebilirlik kanıtı değildir.
- Baio-Blangiardo'nun posterior predictive kontrolü gerçek zamanlı rolling tahmin yerine bütün sezonu kullandığından operasyonel performans tahmini olarak yorumlanmamalıdır.
- Sekizli çekirdek, doğrudan HT/FT, canlı veri, line movement, likidite, limit ve çoklu sınama literatürünü tam kapsamaz. Bu alanlar ek kaynak turu gerektirir.
""",
    ),
    block(
        "next_steps",
        """
## Uygulama sırası önce baseline'ı, sonra karmaşıklığı sınamalı

1. Maç, devre ve oran verileri için değişmez `as_of` zaman damgalı veri sözleşmesi oluşturun.
2. İlk yarı ve ikinci yarı için bağımsız Poisson ile Dixon-Coles baseline'larını aynı özellik seti üzerinde kurun.
3. Dokuz HT/FT sınıfını ortak skor matrisinden türetin ve market-only modele karşı rolling log-loss farkını ölçün.
4. Dinamik latent takım gücünü ekleyin; yeni yükselen takımlar için hiyerarşik pooling kullanın.
5. xG formunu ayrı bir ablation olarak ekleyin. Katkıyı skor geçmişinden ve piyasa oranından sonra ölçün.
6. Bivariate Poisson ve Weibull-copula challenger'larını yalnızca baseline protokolü dondurulduktan sonra çalıştırın.
7. Tarihsel örüntü özelliklerini tek bir önceden tanımlı aile olarak ekleyin; minimum destek, shrinkage ve çoklu sınama düzeltmesini zorunlu tutun.
8. Son model seçimini dokunulmamış bir sezon ve en az bir farklı lig üzerinde doğrulayın; ardından sınırlı kağıt bahis aşamasına geçin.
""",
    ),
    block(
        "further_questions",
        """
## Sonraki kaynak turunda cevaplanması gereken sorular

- İlk yarı ve ikinci yarı skorlarını ortak veya koşullu süreç olarak doğrudan modelleyen hakemli çalışmalar hangileridir?
- Dokuz HT/FT hücresi için en uygun kalibrasyon ve bağımlı proper-scoring yaklaşımı nedir?
- Bookmaker HT/FT marjını temizlerken multiplicative, power ve odds-ratio yöntemleri hangi koşullarda farklı sonuç verir?
- xG sağlayıcıları arasındaki tanım değişikliği ve veri revizyonu rolling tahmini ne kadar etkiler?
- Aynı karşılaşmada 1X2, toplam gol ve HT/FT pazarlarına eşzamanlı bahis yapıldığında portföy korelasyonu nasıl sınırlandırılmalıdır?
""",
    ),
    block(
        "references",
        """
## Kaynaklar ve erişim düzeyi

1. Dixon, M. J. ve Coles, S. G. (1997). *Modelling Association Football Scores and Inefficiencies in the Football Betting Market*. DOI: [10.1111/1467-9876.00065](https://doi.org/10.1111/1467-9876.00065). Yayıncı özeti.
2. Karlis, D. ve Ntzoufras, I. (2003). *Analysis of sports data by using bivariate Poisson models*. DOI: [10.1111/1467-9884.00366](https://doi.org/10.1111/1467-9884.00366). Yayıncı özeti ve indekslenmiş yazar PDF'si.
3. Rue, H. ve Salvesen, O. (2000). *Prediction and Retrospective Analysis of Soccer Matches in a League*. DOI: [10.1111/1467-9884.00243](https://doi.org/10.1111/1467-9884.00243). Yayıncı özeti ve indekslenmiş ön baskı.
4. Koopman, S. J. ve Lit, R. (2015; online-first 2013). *A Dynamic Bivariate Poisson Model for Analysing and Forecasting Match Results in the English Premier League*. DOI: [10.1111/rssa.12042](https://doi.org/10.1111/rssa.12042). Kurumsal depo tam metin ön baskı.
5. Baio, G. ve Blangiardo, M. (2010). *Bayesian hierarchical model for the prediction of football results*. DOI: [10.1080/02664760802684177](https://doi.org/10.1080/02664760802684177). UCL yazar tam metni.
6. Brechot, M. ve Flepp, R. (2020). *Dealing With Randomness in Match Outcomes: How to Rethink Performance Evaluation in European Club Football Using Expected Goals*. DOI: [10.1177/1527002519897962](https://doi.org/10.1177/1527002519897962). Kısıtlı yayıncı özeti.
7. Boshnakov, G., Kharrat, T. ve McHale, I. G. (2017). *A Bivariate Weibull Count Model for Forecasting Association Football Scores*. DOI: [10.1016/j.ijforecast.2016.11.006](https://doi.org/10.1016/j.ijforecast.2016.11.006). Kurumsal depo kabul edilmiş tam metin.
8. Angelini, G. ve De Angelis, L. (2019). *Efficiency of online football betting markets*. DOI: [10.1016/j.ijforecast.2018.07.008](https://doi.org/10.1016/j.ijforecast.2018.07.008). Geniş yayıncı önizlemesi.
""",
    ),
]

evidence_matrix_index = next(i for i, item in enumerate(blocks) if item["id"] == "evidence_matrix")
blocks.insert(
    evidence_matrix_index + 1,
    {"id": "evaluation_coverage_chart", "type": "chart", "chartId": "evaluation_coverage", "layout": "full"},
)

artifact = {
    "surface": "report",
    "manifest": {
        "version": 1,
        "surface": "report",
        "title": "Futbol Skor ve HT/FT Tahmini İçin Kaynak Denetimli Literatür Matrisi",
        "generatedAt": generated_at,
        "blocks": blocks,
        "cards": [],
        "charts": [evaluation_chart],
        "tables": [],
        "sources": sources,
    },
    "snapshot": {
        "version": 1,
        "generatedAt": generated_at,
        "status": "ready",
        "datasets": {"evidence_coverage": evidence_rows},
    },
    "sources": sources,
}

artifact_path = REPORT_DIR / "futbol_literatur_kanit_matrisi_artifact_2026-07-28.json"
artifact_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")

notes = """# Kaynak çıkarım notları

Oluşturulma: {generated_at}

## Rapor omurgası

- Soru: Sekiz doğrulanmış çalışma, skor ve HT/FT tahmin projesi için hangi model ve doğrulama parçalarını güvenle destekliyor?
- Karar: Dinamik skor süreci + piyasa kıstası çekirdek olmalı; doğrudan HT/FT kanıtı yok; tarihsel örüntüler yalnızca kontrollü yardımcı özellik olmalı.
- Karşılaştırma: bağımsız Poisson, Dixon-Coles, bivariate Poisson, Bayesian hiyerarşi, state-space, Weibull-copula, xG, market priorı.
- Grafik kararı: Heterojen ROI ve isabet oranları ortak eksende karşılaştırılmadı. Bunun yerine, beş önceden tanımlı doğrulama unsurunun çalışma bazındaki kapsamasını gösteren tek bir yatay çubuk grafik kullanıldı; ölçüm kodları artifact veri kümesinde saklandı.

## Tam metin sayfa kanıtları

- Koopman-Lit ön baskı, PDF s. 4-6: model, dokuz sezon ve son iki sezon out-of-sample. PDF s. 25-26: 760 fırsat, uzun oran duyarlılığı, ortalama 28-40 bookmaker oranı ve "no definitive conclusions" uyarısı.
- Baio-Blangiardo, PDF s. 1-3: 1991-1992 Serie A, 18 takım, 306 maç, hiyerarşik Poisson. PDF s. 6-11: overshrinkage, 2007-2008 360 maç, mixture model ve tek parti tahmin sınırlaması.
- Boshnakov-Kharrat-McHale, PDF s. 2-7: Weibull count, Frank copula ve zaman ağırlığı. PDF s. 9-13: 10 sezon, 4,5 sezon/1.710 maç rolling pencere, 1.140 OOS, 120 eşik seçimi, 1.020 nihai test, Kelly sonuçları ve bootstrap.

## Yayıncı düzeyi kanıtlar

- Dixon-Coles: Oxford Academic özeti; 1992-1995 veri dönemi, 1995-1996 oran sınaması, Poisson regresyon ve pozitif bahis getirisi.
- Karlis-Ntzoufras: Wiley özeti; skor korelasyonu, diagonal inflation, beraberlik iyileştirmesi, futbol ve su topu uygulaması.
- Rue-Salvesen: Wiley özeti; 1997-1998 Premier League ve Division 1, Bayesian dinamik GLM, MCMC, bahis ve retrospektif sıralama.
- Brechot-Flepp: SAGE kısıtlı özeti; xG tabanlı performans değerlendirmesi ve rastlantısallık.
- Angelini-De Angelis: ScienceDirect geniş önizleme; 41 bookmaker, 11 lig, 33.060 maç, 2006-2017; ortalama ve maksimum oran ayrımı.

## Yapısal sınırlamalar

- Tam metin görülmeyen kaynaklardan kesin tablo değerleri kullanılmadı.
- HT/FT uygunluğu makalelerin doğrudan bulgusu değil, raporun model tasarım çıkarımıdır.
- Çoklu sınama önerileri sekiz makaleden değil, projenin veri madenciliği riskinden doğan metodolojik gerekliliktir.
""".format(generated_at=generated_at)

notes_path = REPORT_DIR / "futbol_literatur_kanit_notlari_2026-07-28.md"
notes_path.write_text(notes, encoding="utf-8")

print(artifact_path)
print(notes_path)
