// Panel v2 API istemcisi — uclarin sekli odds_sim/panel_api.py'de tanimli.
// Kimlik cerezle tasinir (same-origin fetch); tarayicida token YOKTUR.

export type KuponAyak = {
  match_id: number; mac: string | null; lig: string | null; tarih: Damga;
  market: string | null; market_ad: string; secim_ad: string;
  oran: number | null; ev: number | null; p_est: number | null;
  sirket: string;
};

/** Macin ACIK kupon ayaklari — maruziyet rozetinin gerekcesi (2026-09-05).
 *  `maruziyet` MAC bazlidir; rozet "MAÇTA KUPON VAR" der ve bu liste hangi
 *  kuponun/secimin acik oldugunu soyler (coupon.open_legs_by_match). */
export type AcikKupon = { id: number; market: string; market_ad: string; secim_ad: string };

export type KuponFis = {
  tur: "combo" | "single";
  // ICERIKTEN uretilen yer imi anahtari (UI-01): sira numarali anahtar yeni
  // uretimde BASKA kupona isaret ediyordu.
  anahtar: string;
  ayaklar: KuponAyak[];
  toplam_oran: number | null; olasilik: number | null; ev: number | null;
  kelly8: number | null; pay_tl: number | null;
  maruziyet: boolean; pencere_kod: string | null;
  acik_kuponlar: AcikKupon[];
};

export type KuponOnerYaniti = {
  // Uretim anindaki oran veri surumu; kaydetmede GERI gonderilir ve sunucu
  // yeniden hesaplayip karsilastirir (bayatlik kapisi SUNUCUDA).
  imza: string;
  // URETIMDE KULLANILAN parametreler. Kaydetme bunlari geri gonderir —
  // ekrandaki state'i DEGIL: kullanici uretimden sonra bir ayari
  // degistirdiyse sunucu baska bir liste kurar ve indisler baska kupona
  // isaret ederdi.
  parametre: { ligler: string[]; legs: number; min_ev: number | null;
               target: number | null; bas: string | null; bit: string | null };
  uygun_secim: number;
  havuz: number;
  erisim: Record<string, unknown>;
  kombineler: KuponFis[];
  tekliler: KuponFis[];
  platform: { min: number | null; max: number | null };
  kasa: number | null;
};

export type KuponKaydetYaniti = {
  sonuclar: { etiket: string; durum: string; mesaj?: string;
              kupon_id?: number | null }[];
  kaydedilen: number;
};

export type Kimlik = { email: string; name: string; role: string };
/** `izleme`: bahis akışına kapalı lig (value.IZLEME_LEAGUES) — Değer
 *  Analizi cipe işaret koyar, Kupon Öner seçiciden düşürür (2026-09-05). */
export type Lig = { kod: string; ad: string; izleme?: boolean };

export type MacSatiri = {
  id: number;
  tarih: string;
  ev: string;
  dep: string;
  /** Herhangi bir TABLO kolonu işaretli mi (fallback_kolonlar'dan türer). */
  fallback: boolean;
  /** MARKET BAZLI uyarı (2026-09-06): fallback=1 satırı olan tablo kolonları
   *  (ör. ["K9.5 Üst"] — korner modeli takımı tanımıyor, 1X2 sağlam). */
  fallback_kolonlar: string[];
  p: Record<string, number | null>;
};

export type TahminlerYaniti = {
  lig: string;
  ad: string;
  model: string;
  kolonlar: string[];
  maclar: MacSatiri[];
  /** Lig bazli oran tazeligi — Ozet ve Veri Yonetimi ile AYNI olcum.
   *  Cip bundan turer; lig listesinin DOLU olmasi tazelik demek degildir. */
  tazelik: Tazelik;
};

export type MacDetay = {
  id: number;
  lig: string;
  ad: string;
  tarih: string;
  ev: string;
  dep: string;
  model: string;
  matris: { eksen: string[]; p: number[][] };
  en_olasi: { ev: number; dep: number; p: number }[];
  tahmin: {
    home: number | null;
    draw: number | null;
    away: number | null;
    over25: number | null;
    under25: number | null;
    btts: number | null;
    lambda_home: number | null;
    lambda_away: number | null;
  };
  harman_w: number;
  iy: Record<string, number | null>;
  korner: Record<string, number | null>;
  kart: Record<string, number | null>;
  /** Kart üreticisi (2026-09-06): "M1" (SP1/F1/P1; sınav cb9a198) ya da
   *  "CardModel"; ölçü her ligde kart PUANI (sarı 1 / kırmızı 2). */
  kart_uretici?: string;
  kart_olcu?: string;
  /** §8.2 alt sira. Uc alanin da sorgusu panel.py'de hazirdi; API yalniz
   *  serilestiriyor — frontend'de hesap YOK (§16). */
  iyms: Record<string, number | null>;
  form: { ev: number[]; dep: number[] };
  /** Cekim ani basina sirketler arasi EN IYI 1X2 fiyati. Tek cekim varsa
   *  BOS gelir: iki noktasi olmayan seri "hareket" degildir. */
  oran_hareketi: { zaman: string | null; secim: string; oran: number | null }[];
  /** Benzer oranli gecmis maclar (2026-08-30) — PANEL BILGISI, deger
   *  iddiasi yok (kopyalama stratejisi 5/5 negatif olculdu, dipnot
   *  soyler). Macin orani yoksa/arsiv okunamazsa null: bolum cizilmez. */
  benzer: BenzerBlok | null;
};

/** benzer_oran.benzer_maclar çıktısı — İKİ tüketici: maç detayı kartı ve
 *  Oran Arama görünümü (2026-08-30, elle giriş). */
export type BenzerBlok = {
  n: number;
  n_iy: number;
  /** yalniz kaynak=b365: uc oran da +-0.01 icinde eslesen mac sayisi */
  birebir?: number;
  /** Oran turu (2026-09-06): erken | kapanis | ilk (benzer_oran.TURLER);
   *  Bet365 havuzunda ilk yerine acilis (buronun kendi ilk fiyati). */
  tur?: string;
  /** Komsularda hareket (p1 kapanis − p1 erken/ilk, olasilik payi):
   *  cifti olan komsu sayisi ve ortalamasi — yalniz kapanis/ilk havuzu. */
  hareket_n?: number;
  hareket_ort?: number | null;
  pencere: string;
  /** Canlı defter uzantısı (2026-09-04): arşiv kesitinden (2025-06) sonraki
   *  bitmiş maç sayısı ve en yeni maç günü — yalnız 'genel' havuzda; FD
   *  tazelemesiyle her gün büyür. Yoksa 0 / null. */
  ek_n?: number;
  ek_son?: string | null;
  /** ek_n içinde FD ikizi henüz olmayan odds-api maçları (kendi kapanış
   *  çekimimizin bürolar-ortası fiyatıyla; İY bilinmez). */
  ek_ikiz_n?: number;
  ozet: {
    ms1: number; msx: number; ms2: number;
    o25: number; surpriz: number;
    i21: number | null; i12: number | null;
    ort_gol: number;
  };
  /** İY/MS 9-sınıf dağılımı — İY'si bilinen komşulardan (payda n_iy);
   *  İY hiç bilinmiyorsa null. Sınıf adları oran_egri.SINIFLAR tek
   *  kaynağından (radar/karne dili). */
  iyms: Record<string, number | null> | null;
  /** En sık skorlar (ilk 6) + kalanların toplam payı. Betimseldir. */
  skorlar: { skor: string; n: number; pay: number }[];
  skor_diger: number;
  /** Komşu YAKINLIĞI — birimi havuza göre: genel modda olasılık-profili
   *  L1'i (0-2), b365 modunda üç oranın toplam farkı. Uç bir profil
   *  girildiğinde "N komşu" aslında uzaktır; bunu söylememek özeti
   *  yanıltıcı kılar (dürüstlük ilkesi). */
  mesafe: { medyan: number | null; maks: number | null };
  ornekler: {
    tarih: string; lig: string; lig_ad: string; ev: string; dep: string;
    skor: string; iy: string | null; oranlar: number[];
    /** yalniz b365: satır ±0,01 birebir eşleşmelerden (sayaçla aynı tanım) */
    birebir?: boolean;
    /** kapanis/ilk havuzu: DIGER sinifin fiyati (erken ya da son) ve
     *  hareket (p1 farki, olasilik payi; pozitif = para eve gitmis) */
    oranlar2?: number[];
    hareket?: number;
  }[];
  /** Canlı defterden (arşiv kesitinden sonraki FD maçları) en yakın ≤5
   *  örnek — 230K arşiv içinde uzantı ~%2 olduğu için ana listede nadiren
   *  görünür; "dünkü yakın oranlı maç" sorusu bununla yanıtlanır. b365
   *  modunda da aynı kesitle (arşiv sonu) yakın tarihli en yakınlar. */
  ornekler_yeni?: BenzerBlok["ornekler"];
  /** yalniz maç detayı: profili üreten HAM 1X2 üçlüsü — "Oran arama'da
   *  aç" köprüsü bunu h/x/a adres anahtarlarına taşır. */
  giris_oran?: number[];
};

export type BenzerAramaYaniti = {
  profil: { p1: number; px: number; p2: number };
  benzer: BenzerBlok | null;
};

export type Damga = { iso: string; tam: boolean } | null;

/** Lig bazli oran tazeligi (panel_api._tazelik_blok) — Ozet, Veri Yonetimi,
 *  Tahminler ve kabuk AYNI olcumu tasir.
 *
 *  Sekil bir donem DORT yerde ayri ayri yazilmisti ve uctan ikisi
 *  `en_eski_saat`i hic bildirmiyordu; sunucu tek yerden serilestirdigi
 *  halde tipler ayrisiyordu. `kisa` cip TURUNDEN turer (panel.freshness_short)
 *  ve dar yuzeyler icindir — `metin` sigmadigi yerde onun YERINE gecer,
 *  yanina degil. */
export type Tazelik = {
  metin: string;
  /** ok | warn | bad | muted — Cip'in `tur`u bundan gelir */
  cip: string;
  kisa: string;
  esik_saat: number;
  en_eski_saat: number | null;
};

export type Kabuk = {
  kasa: number | null;
  acik_kupon: number;
  son_oran_cekimi: Damga;
  son_tahmin: Damga;
  kasa_salt_okur: boolean;
  tazelik: Tazelik;
  /** Rutinin otomatik kupon ufku (gun) — coupon.MAX_HORIZON_DAYS.
   *  Kupon Öner'in VARSAYILAN tarih penceresi bundan turer; sayi SPA'da
   *  sabitlenmez (rutin degisince panel yanlis pencere gosterirdi). */
  kupon_ufku_gun: number;
};

export type GucTakim = {
  takim: string;
  kisa: string;
  hucum: number | null;
  savunma: number | null;
  sira: number;
  etiket_altta: boolean;
  xg: number | null;
  xga: number | null;
  xg_mac: number;
  form: string[];
};

export type GucYaniti = {
  lig: string;
  ad: string;
  sezon: string | null;
  /** Kadro NEREDEN geldi: 'sonuc' = sezonun oynanmis maclari,
   *  'fikstur' = yeni sezon henuz baslamamis, kadro yaklasan maclardan
   *  (panel.current_squad). Sayinin yaninda kaynagi yazmak sart. */
  kadro_kaynak: "sonuc" | "fikstur";
  takimlar: GucTakim[];
  lig_xg_ort: number | null;
  model: string;
  /** Son SONUCLANMIS mac tarihi: ratingler egitim verisinden gelir, yani
   *  haritanin yasini oran cekimi degil sonuc akisi belirler. */
  model_damga: Damga;
  ozet: {
    takim_sayisi: number;
    gol_ort: number | null;
    ev_avantaji: number | null;
    egitim_maci: number;
  };
};

export type VeriYonetimi = {
  sayaclar: {
    oran_kaydi: number;
    tahmin_kaydi: number;
    aktif_lig: number;
    bekleyen_sonuc: number;
  };
  tazelik: Tazelik;
  damgalar: {
    son_oran_cekimi: Damga;
    son_tahmin: Damga;
    son_sonuc: Damga;
    /** P-09: gunluk rutinin SONUNA kadar kostugu an (cmd_daily'nin son
     *  ifadesi). Oran/tahmin damgalari taze olsa bile bu ilerlemeyebilir. */
    son_daily_tamam: Damga;
  };
  kota: {
    mod: "olcum" | "plan";
    kalan: number | null;
    tavan: number;
    kullanilan: number | null;
    olcum_zamani: string | null;
    bayat: boolean;
    bayat_esik_saat: number;
    plan_tahmini: number;
  };
  yedek: { var: boolean; yas_saat: number | null; damga: string | null };
  kapsam: {
    lig: string;
    ad: string;
    bitmis: number;
    planli: number;
    ilk: Damga;
    son: Damga;
    bekleyen: number;
    oranli: number;
    tahminli: number;
    cekim_yasi_saat: number | null;
  }[];
  mutasyonlar: { ad: string; yer: string; aciklama: string }[];
  /** Bekleyen on-kayitli esiklerin ilerlemesi — TEK panel yuzeyi
   *  (2026-09-03; 2026-09-05'te /api/ozet'ten buraya tasindi, Hakan karari).
   *  Satir kumesi odds_sim/esikler.py ile aynidir, test_esikler kilitler. */
  esikler: EsikSatiri[];
};

export type Mutasyon = { ad: string; yer: string; aciklama: string };

export type Ayak = {
  ev: string | null;
  dep: string | null;
  lig: string | null;
  lig_ad: string;
  market_ad: string;
  secim: string;
  tarih: Damga;
  oran: number | null;
  // null = ayak henuz sonuclanmadi (kupon acik)
  sonuc: "won" | "lost" | "void" | null;
  /** H2: bu ayagin macinin skoru ikinci kaynakca CELISILDI. Sonuc geriye
   *  donuk DEGISTIRILMEZ (defter kararliligi) — ayak yalnizca isaretlenir. */
  celiskili: boolean;
};

export type KuponKarti = {
  id: number;
  kind: "single" | "combo";
  durum: "open" | "won" | "lost" | "void";
  kayit: Damga;
  elle: boolean;
  toplam_oran: number | null;
  taban: number | null;
  tutma: number | null;
  // UC AYRI ANLAM: null = kayitta kasa tanimsizdi, 0 = platform minimumu
  // altinda (pay_min_alti), >0 = tutar. `!pay_tl` yazmak ilk ikisini birlestirir.
  pay_tl: number | null;
  pay_min_alti: boolean;
  maruziyet: boolean;
  /** H2: kuponun EN AZ BIR ayagi celiskili skordan sonuclandi. */
  celiskili: boolean;
  mbs_engel: boolean;
  nesine: { oran: number | null; pay_tl: number | null; taban_alti: boolean } | null;
  ayaklar: Ayak[];
};

export type KuponlarimYaniti = {
  durum: string | null;
  /** Sunucunun UYGULADIGI kayit-tarihi penceresi (yerel gun). Istemcinin
   *  niyeti ile sunucunun kabulu sessizce ayrisamasin diye geri doner. */
  aralik: { bas: string | null; bit: string | null };
  sayaclar: {
    acik: number; kazandi: number; kaybetti: number;
    iptal: number; sonuclanan: number;
  };
  birim: { kar: number | null; roi: number | null; isabet: number | null };
  // kasa tanimsizsa TUM BLOK null — "0 ₺ kâr" diye bir sey yok
  tl: {
    kasa: number | null; n: number; kar: number | null; roi: number | null;
    acik_risk: number | null; skipped: number;
  } | null;
  platform: { min: number | null; max: number | null };
  seri: { t: string; k: number | null }[];
  kirpma: { gosterilen: number; toplam: number; limit: number };
  kuponlar: KuponKarti[];
  mutasyonlar: Mutasyon[];
};

// Kapilar ve kalibrasyon IKI ucta birden doner (Ozet + Kuponlarim/dogrulama)
// ve sunucuda TEK yardimciyla serilesirler (panel_api._kapilar_blok). Tip de
// tek olmali: ayri yazilsalar iki sayfa ayni readiness icin farkli alan
// okuyabilir — v1'de birebir bu yasanmisti (biri ham log, digeri expm1).
export type Kapilar = {
  n: number; n_target: number; n_ok: boolean; n_manual: number;
  clv_yuzde: number | null; clv_log: number | null; clv_lo: number | null;
  clv_ok: boolean; clv_n: number;
  clv_days: number; clv_days_min: number;
  clv_cov: number | null; clv_cov_min: number | null;
  logloss: number | null; baz_logloss: number | null; isabet: number | null;
  logloss_n: number; logloss_ok: boolean; logloss_min_n: number;
  band: (number | null)[];
  gecen: number; kapi_sayisi: number; ready: boolean;
  // kanit bilesimi: market -> ayak sayisi (log-loss kapisi 1X2 vekilidir)
  markets: Record<string, number>;
  // market bazli performans (bilgi; ayak fiyatindan duz ROI) — `markets`in
  // tipi degistirilmedi, ayri anahtar (2026-09-03)
  market_perf: Record<string, { n: number; won: number; roi_flat: number | null }>;
  // H2 serhi: N'in icindeki, skoru ikinci kaynakca CELISILEN ayak sayisi.
  // Kapi DEGIL — 'gecen'/'ready' hesabina girmez, yalnizca gorunur olur.
  n_conflict: number; conflict_matches: number;
};

export type KalibrasyonBlok = {
  yeterli: boolean; n: number; min_n: number;
  noktalar: {
    aralik: string; tahmin_ort: number | null;
    gerceklesen: number | null; adet: number;
  }[];
};

/** Kanit esikleri panosu satiri (odds_sim/esikler.py ile ayni alanlar).
 *  KAPI DEGIL, SAYAC: `durum` yalnizca sayacin esigi gecip gecmedigini
 *  soyler; karar ilgili protokolun betigindedir. `deger`/`hedef` birime
 *  gore bicimlenir (adet/gun/yuzde/log/logloss), `metin` sunucunun ASCII
 *  ozetidir (monitor ile ayni). */
export type EsikSatiri = {
  /** grup kodu (kapi/golge/korner/loo/alt) — Turkce baslik SPA'da;
   *  `grup` sunucunun ASCII etiketidir (monitor ile ayni) ve yedektir. */
  grup_kod: string; grup: string; anahtar: string; ad: string;
  deger: number | null; hedef: number | null; oran: number | null;
  durum: "dolu" | "bekliyor" | "olculemedi" | "bilgi";
  birim: "adet" | "gun" | "yuzde" | "log" | "logloss";
  kaynak: string; not: string; metin: string;
};

export type OzetYaniti = {
  kpi: {
    tahminli_mac: number; bugun_mac: number; bugun_lig: number;
    yeni_firsat: number; maruziyetli: number; acik_kupon: number;
    kar_zarar: number | null; roi: number | null; sonuclanan: number;
    kasa: number | null;
  };
  kapilar: Kapilar;
  kalibrasyon: KalibrasyonBlok;
  degerli_secimler: {
    match_id: number; lig: string | null;
    /** Kisa lig adi (fmt.league_short) — tablo/kart hucresinde KOD degil AD
     *  gosterilir; v1 ile ayni kaynak. */
    lig_ad: string;
    mac: string | null;
    tarih: Damga; market: string | null; market_ad: string;
    secim: string | null; secim_ad: string;
    oran: number | null; sirket: string;
    p_model: number | null; p_piyasa: number | null;
    ev: number | null; kelly8: number | null;
    // v1 Ozet'in kupon fisleri bunu gosteriyordu; tabloda yok
    pay_tl: number | null;
    maruziyet: boolean;
    acik_kuponlar: AcikKupon[];
  }[];
  yaklasan: {
    match_id: number; lig: string | null; lig_ad: string;
    ev_sahibi: string | null; deplasman: string | null;
    tarih: Damga;
    p_ev: number | null; p_beraberlik: number | null; p_dep: number | null;
    maruziyet: boolean;
    acik_kuponlar: AcikKupon[];
  }[];
  tarama: {
    tarandi: Damga;
    basarisiz_ligler: { lig: string; mesaj: string }[];
    max_oran_yasi_h: number; blend: number | null;
  };
  /** Lig bazli oran tazeligi — Veri Yonetimi ile AYNI olcum
   *  (panel.freshness_status). Sag ust durum cipi bundan turer; `tarama`
   *  "tarama patladi mi"dir ve tazelik YERINE gecmez. */
  tazelik: Tazelik;
  void_denetim: { n: number };
};

export type DogrulamaYaniti = {
  kapilar: Kapilar;
  kalibrasyon: KalibrasyonBlok;
  makas: {
    n: number; ort_makas: number | null; medyan_makas: number | null;
    taban_alti: number | null;
    tekli_mbs_engel: number | null; tekli_mbs_n: number;
    tekli_huni: number | null; tekli_n: number;
    by_band: { ad: string; n: number; ort_makas: number | null;
               taban_alti: number | null }[];
    by_market: { ad: string; market_ad: string; n: number;
                 ort_makas: number | null; taban_alti: number | null }[];
    by_kaynak: { ad: string; n: number; ort_makas: number | null }[];
    mbs_dagilimi: { mbs: number; n: number }[];
    fiyatlanmamis: {
      sayi: number; tavan: number; doygun: boolean;
      // v2'deki elle giris formunun secenekleri. v1 gibi: liste BOSSA form
      // hic cizilmez ("yangin merdiveni" — normal isleyiste sabah rutini
      // fiyatliyor).
      ayaklar: {
        ayak_id: number; kupon_id: number; mac: string;
        market_ad: string; secim_ad: string; fis_orani: number | null;
      }[];
    };
    acik_kuponlar: {
      kupon_id: number; fis_orani: number | null; taban_oran: number | null;
    }[];
  };
  islem: {
    n: number; gercek_n: number; iptal_orani: number | null;
    ort_kayma: number | null; iptal_ort_kayma: number | null;
  };
};

export type Esikler = {
  ilk_bahis: number | null;
  kelly_tavan: number | null;
  kapsam_cizgisi: number | null;
};

export type AyDefteri = {
  kod: string;
  etiket: string;
  pnl: number | null;
  pnl_slip: number | null;
  staked: number | null;
  won: number; lost: number; void: number; sonuclanan: number;
  isabet: number | null;
  skipped: number;
  skipped_settled: number;
  skipped_pnl: number | null;
  // COHORT'SUZ: açık risk geçmiş defter değil ŞU ANKİ durumdur (RISK-02)
  acik: {
    risk: number | null; n_tl: number; n_tum: number;
    kasa_payi: number | null;
  };
  remaining_frac: number | null;
};

export type ButceYaniti = {
  kasa: number | null;
  platform: { min: number | null; max: number | null };
  esikler: Esikler;
  // kasa tanımsızsa TÜM BLOK null — "0 ₺ kâr" diye bir şey yok
  ay: AyDefteri | null;
  onceki: { pnl: number | null; sonuclanan: number } | null;
  projeksiyon: {
    p_zarar: number | null; p5: number | null;
    medyan: number | null; p95: number | null;
    n_kalan: number; ay_kapandi: boolean;
  } | null;
  akis_hata: { kod: string; mesaj: string } | null;
  mutasyonlar: Mutasyon[];
};

export type SenaryoSatiri = {
  kasa: number | null;
  kapsam: number | null;
  ayak_ay: number | null;
  mevcut: boolean;
  durum: { metin: string; cip: string };
  ort_bahis: number | null;
  p_zarar: number | null;
  p5: number | null; medyan: number | null; p95: number | null;
  // UI-02: dağılım ile yüzdelikler AYNI nesnede — biri null ise diğeri de
  dagilim: { kenar: (number | null)[]; adet: number[] } | null;
  // BLOK çekiliş AYRI iç nesne: aynı adlı alanlar farklı simülasyondan
  blok: {
    p_zarar: number | null; p5: number | null;
    medyan: number | null; p95: number | null;
    mdd_medyan: number | null;
    sualti_medyan_ay: number | null; sualti_p95_ay: number | null;
  };
};

export type ButceSenaryoYaniti = {
  sim_n: number;
  kasa: number | null;
  esikler: Esikler;
  ufuk_ay: number;
  slip: number | null;
  akis: {
    ayak: number; ay: number; gun: number; ligler: string[];
    lig_dagilimi: { ad: string; n: number }[];
    market_dagilimi: { ad: string; n: number }[];
    pencere_bas: string | null; pencere_son: string | null;
  } | null;
  hata: { kod: string; mesaj: string } | null;
  senaryolar: SenaryoSatiri[];
};

export type DegerEsikler = {
  oran_saat: number | null;
  tahmin_saat: number | null;
  ttl_sn: number | null;
  max_ev: number | null;
  max_oran_1x2: number | null;
  max_oran_totals: number | null;
  kelly_tavan: number | null;
  min_sirket: number;
  totals_ligleri: string[];
  korner_ligleri: string[];
};

export type DegerSatiri = {
  // satır indisi DEĞİL: sıra filtre/sayfa değişince kayar
  anahtar: string;
  mac_id: number;
  lig: string | null; lig_ad: string;
  mac: string | null;
  kickoff: Damga;
  market: string | null; market_ad: string;
  secim: string | null; secim_ad: string; secim_tam: string;
  oran: number | null;
  sirket: string | null; sirket_ad: string;
  p_model: number | null; p_market: number | null; p_est: number | null;
  ev: number | null;
  kelly8: number | null;
  taban_oran: number | null;
  oynanabilir: boolean;
  // geçen seçimde null (boş string DEĞİL): "kapı kapalı değil" demek
  kapi_gerekce: string | null;
  oran_yasi_saat: number | null;
  oran_yasi_simdi_saat: number | null;
  // null = kasa tanımsız, 0 = min altı (oynanmaz), >0 = tutar
  pay_tl: number | null;
  maruziyet: boolean;
  acik_kuponlar: AcikKupon[];
  mac_en_iyisi: boolean;
};

export type DegerYaniti = {
  blend: number | null;
  rutin_blend: number | null;
  tarandi: string;
  yas_sn: number | null;
  esikler: DegerEsikler;
  tazelik: { metin: string; cip: string; esik_saat: number | null };
  son_tahmin: Damga;
  kasa: number | null;
  platform: { min: number | null; max: number | null };
  ligler: { kod: string; ad: string; n: number; izleme?: boolean }[];
  basarisiz_ligler: { lig: string; mesaj: string }[];
  secimler: DegerSatiri[];
  mutasyonlar: Mutasyon[];
};

export class ApiHata extends Error {
  constructor(
    public status: number,
    public detay: string,
  ) {
    super(detay);
  }
}

/** Sunucu hatasini KULLANICIYA DONUK metne cevirir (§9.5).
 *
 * TEK YERDE: `get` ve `post` bunu ayri ayri yaziyordu ve `get`inki diziyi
 * ele almiyordu — FastAPI'nin sema hatasi (`Query(ge=..)` ihlali gibi)
 * `detail`i DIZI dondurur ve `String(dizi)` kullaniciya "[object Object]"
 * basiyordu (denetim bulgusu, 2026-08-13). Sunucunun KURAL REDDI mesaji
 * (maruziyet/kickoff/bayat oran) AYNEN korunur — o, kullanicinin okumasi
 * gereken karardir.
 */
async function _hata(r: Response): Promise<ApiHata> {
  let detay = r.statusText;
  try {
    const j = (await r.json()) as { detail?: unknown };
    if (j.detail != null) {
      detay = Array.isArray(j.detail)
        ? j.detail.map((d) => String((d as { msg?: unknown }).msg ?? d)).join("; ")
        : String(j.detail);
    }
  } catch {
    // yanit JSON degilse durum metni yeterli
  }
  return new ApiHata(r.status, detay);
}

async function get<T>(yol: string, signal?: AbortSignal): Promise<T> {
  // signal: Değer Analizi'nde blend kaydırıcısı hızlı değişirse geç gelen
  // yanıt yenisini EZMEMELİ (Tahminler turunda ölçülmüş yarış sınıfı).
  const r = await fetch(yol, { headers: { Accept: "application/json" }, signal });
  if (!r.ok) throw await _hata(r);
  return (await r.json()) as T;
}

/** Mutasyon cagrisi.
 *
 * `X-Odds-Panel: 1` basligi SART (sunucu yoksa 403 verir). Gerekce: oturum
 * cerezi SameSite=Lax oldugu icin caprazsite POST'ta cerez zaten gitmez,
 * ama ozel baslik ikinci katmandir — tarayici caprazsite bir fetch'e ozel
 * baslik ekleyemez (CORS on-ucus gerekir, sunucuda CORS middleware yok).
 *
 * Sunucudaki kural reddi (maruziyet / baslamis mac / bayat oran / cooldown)
 * 4xx + ACIK mesajla doner ve ApiHata olarak firlatilir — cagiran onu
 * KULLANICIYA GOSTERMELI, yutmamali.
 */
async function post<T>(yol: string, govde?: unknown): Promise<T> {
  const r = await fetch(yol, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "X-Odds-Panel": "1",
    },
    body: govde === undefined ? "{}" : JSON.stringify(govde),
  });
  if (!r.ok) throw await _hata(r);
  return (await r.json()) as T;
}

/** Sonuclar sayfasi: birlesmis mac varligi.
 *
 * `canli_id` ve `arsiv_id` AYRI AYRI tasinir cunku bir maci veritabaninda
 * IKI satir temsil edebilir (canli akis + arsiv ikizi) ve birlestirme
 * kaniti kullanicidan gizlenmez — detayda ham kimlikler gorunur.
 *
 * `ikiz` birlestirme gerekcesidir (odds_sim/twin.py sabitleri): rozet
 * SOZCUGU buradan TURETILIR, arayuzde elle yazilmaz. */
export type SonucMac = {
  id: number; canli_id: number | null; arsiv_id: number | null;
  lig: string; lig_ad: string; tarih: Damga;
  ev: string | null; dep: string | null;
  ev_gol: number | null; dep_gol: number | null; sonuc: string | null;
  skor_kaynak: string | null; skor_celiskili: boolean;
  canli_skor: number[] | null; arsiv_skor: number[] | null;
  iy_ev: number | null; iy_dep: number | null;
  korner_ev: number | null; korner_dep: number | null;
  xg_ev: number | null; xg_dep: number | null; xg_kaynak: string | null;
  /** KART (2026-09-06) — korner ile AYNI sozlesme: yalniz arsiv ikizinden
   *  (panel._varlik). Puan araliklari [alt, ust] settle.kart_puan_araligi
   *  kaynakli (sari 1 / kirmizi 2; Ingiliz/Iskoc liglerinde FD ikinci
   *  sarinin ilk sarisini yazmadigi icin ust = alt + kirmizi). */
  sari_ev: number | null; sari_dep: number | null;
  kirmizi_ev: number | null; kirmizi_dep: number | null;
  kart_puan: number[] | null; kart_puan_ev: number[] | null;
  kart_puan_dep: number[] | null;
  sezon: string | null; durum: string; void_gerekce: string | null;
  ikiz: string; olasi_ikiz: boolean; istatistik_var: boolean;
  /** UCUNCU kaynak (api-football) FT'de BASKA skor bildirmisti.
   *  Skor geriye donuk degistirilmez (Y-10) — isaretlenir. */
  saglayici_celiskisi: boolean;
  /** [ev adi gerekcesi, deplasman adi gerekcesi] — teams.map_name_explain'in
   *  cikisi. "eslesme yok" (yeni/terfi eden takim: alias EKLENMEZ) ile
   *  "belirsiz: …" (ayni takimin farkli yazimi: ALIASES'a girdi eklenir)
   *  AYRI is akislaridir; tek cumleye indirilirse kullanici yanlis akisa
   *  yonlenir (O-11 karantina gorunurlugu). */
  ad_gerekce: (string | null)[];
  kupon_ayak: number;
  tahmin: {
    model: string | null; H: number | null; D: number | null; A: number | null;
    mod: string;
    /** null = macin sonucu YOK; false DEGIL — bekleyen mac "model yanildi"
     *  diye okunmamali. */
    isabet: boolean | null;
  } | null;
};

export type SonuclarYaniti = {
  sezon: string; sezonlar: string[];
  pencere: { bas: string; bit: string };
  feeder: boolean;
  aralik: { bas: string | null; bit: string | null };
  ligler: Lig[];
  /** Pencerenin TAMAMI — kirpma YOK. Sayfa sayaclarini bu listeden kendi
   *  turetir; lig suzgeci ISTEMCIDE oldugu icin sunucu lig-suzgecli bir
   *  sayi zaten uretemez. (Sunucu bir donem ayrica `sayaclar` blogu
   *  donduruyordu; hicbir yerde okunmuyordu ve testle kilitliydi —
   *  kaldirildi.) */
  maclar: SonucMac[];
  sezon_kolon_sapmasi: number;
};

/** Yari bazli istatistik (2026-09-06, api-football half=true) — yalniz
 *  DETAYDA ve yalniz arsiv ikizinden. null: hic cekilmedi; `bos`:
 *  cekildi, saglayicida yok; donem null: o donem saglayicida yok. */
export type DonemIstatistik = Record<string, number | null>;
export type DonemTaraflar = { ev: DonemIstatistik; dep: DonemIstatistik };
export type DonemPaketi = {
  kaynak: string | null; cekim: Damga; fixture_id: number | null; bos: boolean;
  donemler: Record<string, DonemTaraflar | null>;
};

export type SonucDetay = SonucMac & {
  donem: DonemPaketi | null;
  tahminler: { market: string | null; market_ad: string; secim: string | null;
               secim_ad: string; olasilik: number | null; model: string | null;
               olusma: Damga; fallback: boolean; harman_w: number | null }[];
  kupon_ayaklari: { kupon_id: number; market: string | null; market_ad: string;
                    secim_ad: string; oran: number | null;
                    olasilik: number | null; sirket: string;
                    sonuc: string | null }[];
  oran_hareketi: { damga: Damga; secim: string | null; oran: number | null }[];
  defter: { etiket: string | null; kaynak: string | null;
            gerekce: string | null; damga: Damga }[];
};

/** IY/MS radari (2026-08-28): maclar-arasi longshot filtre VERISI.
 *  SALT model olasiligi — EV/deger alani BILEREK yok (kupon disi);
 *  siralama/sinif/lig/tarih secimi istemcide. iy_skor bos gelebilir
 *  (ht_score o mac icin henuz uretilmemis). `nesine` daily'nin yazdigi
 *  ICRA FIYATI BILGISIDIR (gunluk anlik goruntu, kismi kapsam — IY/MS
 *  her macta acilmiyor); `karne` sonuclanan maclarda sinif bazli
 *  tahmin-vs-gerceklesme. */
export type RadarNesine = { oran: number; mbs: number };

export type RadarMac = {
  id: number;
  lig: string;
  ad: string;
  tarih: Damga;
  ev: string;
  dep: string;
  iyms: Record<string, number | null>;
  iy_skor: Record<string, number | null>;
  nesine: Record<string, RadarNesine>;
  // benzer 1X2 oran profilli geçmiş maçların İY/MS frekansları
  // (oran_egri 24-hücre arşivi); maçın oranı yoksa null
  gecmis: Record<string, number | null> | null;
};

export type RadarKarne = {
  n: number;
  siniflar: Record<
    string,
    { gercek: number; pay: number | null; tahmin_ort: number | null }
  >;
};

export type RadarYaniti = {
  maclar: RadarMac[];
  nesine_damga: string | null;
  karne: RadarKarne;
};

export const api = {
  me: () => get<Kimlik>("/api/me"),
  ligler: () => get<Lig[]>("/api/ligler"),
  radar: () => get<RadarYaniti>("/api/radar"),
  // Elle oran aramasi (2026-08-30): girilen 1X2 uclusune en yakin gecmis
  // maclar — deger iddiasi yok, panel bilgisi. `limit` ornek listesinin
  // boyu (sunucu tavani 24); `ligset` kaba lig grubu (aktif|t1).
  benzerAra: (h: number, x: number, a: number,
              kaynak: "genel" | "b365" = "genel",
              limit?: number, ligset?: "aktif" | "t1" | null,
              tur: "erken" | "kapanis" | "ilk" | "acilis" = "erken",
              hareket?: "ev" | "dep" | null) => {
    const q = new URLSearchParams({
      h: String(h), x: String(x), a: String(a), kaynak,
    });
    if (limit) q.set("limit", String(limit));
    if (ligset) q.set("ligset", ligset);
    if (tur !== "erken") q.set("tur", tur);
    if (hareket) q.set("hareket", hareket);
    return get<BenzerAramaYaniti>(`/api/benzer?${q}`);
  },
  // Arma esleme tablosu — BULANIK ESLEME YOK, tablo ne diyorsa o.
  armalar: () => get<{ takimlar: Record<string, Record<string, string>>;
                       ligler: string[]; taban: string }>("/api/armalar"),
  tahminler: (lig: string) =>
    get<TahminlerYaniti>(`/api/tahminler/${encodeURIComponent(lig)}`),
  mac: (id: number) => get<MacDetay>(`/api/mac/${id}`),
  kabuk: () => get<Kabuk>("/api/kabuk"),
  gucLigler: () => get<Lig[]>("/api/guc-ligler"),
  guc: (lig: string) => get<GucYaniti>(`/api/guc/${encodeURIComponent(lig)}`),
  veriYonetimi: () => get<VeriYonetimi>("/api/veri-yonetimi"),
  // Sunucuya giden eksenler: sezon + feeder + tarih araligi. LIG suzgeci
  // ISTEMCIDE (Deger Analizi emsali) — lig altkumesi sunucu ekseni olsaydi
  // onbellek anahtar uzayi 2^6 katina cikardi ve cip tiklamasi her seferinde
  // tam sezonu yeniden kurardi.
  sonuclar: (p: { sezon?: string | null; feeder?: boolean;
                  bas?: string | null; bit?: string | null } = {},
             signal?: AbortSignal) => {
    const q = new URLSearchParams();
    if (p.sezon) q.set("sezon", p.sezon);
    if (p.feeder) q.set("feeder", "1");
    if (p.bas) q.set("bas", p.bas);
    if (p.bit) q.set("bit", p.bit);
    const s = q.toString();
    return get<SonuclarYaniti>(`/api/sonuclar${s ? "?" + s : ""}`, signal);
  },
  sonucDetay: (id: number, signal?: AbortSignal) =>
    get<SonucDetay>(`/api/sonuclar/${id}`, signal),
  // ONBELLEKSIZ (sunucuda da): acik kupon/kar-zarar kupon kaydiyla degisir ve
  // bu sayfa "su an ne durumdayim" sorusuna cevap verir — bayat gosterilemez.
  ozet: () => get<OzetYaniti>("/api/ozet"),

  // --- MUTASYONLAR. Gecis 2a anlik islerle basladi; uzun suren isler (2b)
  // ve kupon kaydi (2c) ayni gun geldi — v1'de mutasyon KALMADI.
  kasaYaz: (tutar: number) => post<{ kasa: number | null }>("/api/kasa", { tutar }),
  kuponSil: (id: number) => post<{ silinen: number }>(`/api/kupon/${id}/sil`),
  kuponSilTumu: () =>
    post<{ silinen_sayi: number }>("/api/kupon/manuel-sil-tumu"),
  makasKotasyon: (ayak_id: number, oran: number) =>
    post<{ ayak_id: number; oran: number | null }>("/api/makas/kotasyon", {
      ayak_id,
      oran,
    }),
  // FAZ 2b — UZUN SUREN ISLER. Senkron: v1 de boyleydi (Streamlit arayuzu
  // bloklardi) ve gercek sureler HIC olculmedi (dugmeler canlida hic
  // basilmamisti). Is modeli (baslat + durum sorgula) ancak ilk gercek
  // kullanimlarin denetim gunlugu sureleri gerektirirse kurulur.
  oranCek: (ligler: string[]) =>
    post<{ lig_sayisi: number; istek: number; sonuc: number | null }>(
      "/api/veri/oran-cek", { ligler }),
  tahminUret: (ligler: string[]) =>
    post<{ lig_sayisi: number }>("/api/veri/tahmin-uret", { ligler }),
  sonucIsle: (ligler: string[]) =>
    post<{ mac: number; ayak: number; kupon: number; void: number; istek: number }>(
      "/api/veri/sonuc-isle", { ligler }),
  // FAZ 2c — URETIM SALT OKUR (GET), kaydetme tek mutasyon.
  // `bas`/`bit`: MAC tarihi penceresi, YEREL gun ("2026-08-14"). Goreli
  // ifade ("son 3 gun") GONDERILMEZ — hizli cip arayuzde mutlak gune
  // cevrilir, boylece uretim ile kaydetme gece yarisi sinirinda ayni
  // pencereyi konusur (panel_api.GUN_DESENI).
  kuponOner: (ligler: string[], legs: number, minEv: number, target: number,
              bas: string | null = null, bit: string | null = null) => {
    const q = new URLSearchParams();
    ligler.forEach((l) => q.append("lig", l));
    q.set("legs", String(legs));
    q.set("min_ev", String(minEv));
    q.set("target", String(target));
    if (bas) q.set("bas", bas);
    if (bit) q.set("bit", bit);
    return get<KuponOnerYaniti>(`/api/kupon/oner?${q}`);
  },
  // GOVDE KUPON ICERIGI TASIMAZ, yalniz secim indisi + imza: sunucu kuponu
  // yeniden kurar, istemcinin gonderdigi ayak listesine guvenilmez.
  kuponKaydet: (g: {
    ligler: string[]; legs: number; min_ev: number; target: number;
    bas: string | null; bit: string | null;
    imza: string; kombine_indisleri: number[]; tekli_indisleri: number[];
  }) => post<KuponKaydetYaniti>("/api/kupon/kaydet", g),
  islemKaydet: (kupon_id: number, karar: string, oran: number) =>
    post<{ kupon_id: number; karar: string }>("/api/islem", {
      kupon_id,
      karar,
      oran,
    }),
  // Iki AYRI uc: defter hafif ve her filtre degisiminde yeniden cekilir,
  // kanit tarafi agirdir ve bir kez cekilir. Ayrilmalarinin asil sebebi
  // HATA IZOLASYONU: kanit tarafindaki bir ariza defteri ekrandan silmemeli.
  // Tarih suzgeci SUNUCUDA: liste KUPON_LIMIT ile kirpilir, istemcide
  // suzmek "en yeni 50 kuponun icinden" secerdi ve daha eski bir araligi
  // seceni sessizce bos ekranla karsilardi.
  kuponlarim: (durum: string | null, bas: string | null = null,
               bit: string | null = null) => {
    const q = new URLSearchParams();
    if (durum) q.set("durum", durum);
    if (bas) q.set("bas", bas);
    if (bit) q.set("bit", bit);
    const s = q.toString();
    return get<KuponlarimYaniti>("/api/kuponlarim" + (s ? `?${s}` : ""));
  },
  kuponDogrulama: () => get<DogrulamaYaniti>("/api/kuponlarim/dogrulama"),
  // Defter HER istekte taze (açık risk kupon kaydıyla değişir, önbelleklenemez);
  // senaryo AĞIR (Monte Carlo) ve sunucuda önbelleklidir. Ayrı çekilirler ki
  // biri düşse öteki çizilsin.
  butce: () => get<ButceYaniti>("/api/butce"),
  butceSenaryo: () => get<ButceSenaryoYaniti>("/api/butce/senaryo"),
  // SUNUCUYA GİDEN TEK EKSEN blend: lig/EV/market/oynanabilirlik süzgeçleri
  // istemcide uygulanır (hepsi tam kümenin alt kümesi), böylece çip
  // tıklaması ısınmış önbellekte SIFIR istek eder.
  deger: (blend: number, signal?: AbortSignal) =>
    get<DegerYaniti>(`/api/deger?blend=${encodeURIComponent(String(blend))}`,
                     signal),
  cikis: () => fetch("/api/auth/cikis", { method: "POST" }),
};
