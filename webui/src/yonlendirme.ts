// Adres sozlesmesi: ?sayfa=<slug> + sayfaya OZGU anahtarlar.
//
// ASCII slug BILINCLI: v1'in Turkce `?sayfa=Özet` degeriyle ayri tutuluyor
// (iki panel baglanti paylasmiyor, percent-encoding gurultusu gereksiz).
//
// KURAL: sayfa degisince o sayfaya ait OLMAYAN tum anahtarlar SILINIR.
// Aksi halde Tahminler'den Guc'e gecerken `?mac=123` asili kalir ve bir
// sonraki Tahminler ziyaretinde baska ligin macini secmeye calisir.

export type Slug = "ozet" | "tahminler" | "deger" | "kupon" | "kuponlar"
  | "butce" | "guc" | "sonuclar" | "veri";

export type SayfaTanim = {
  slug: Slug;
  ad: string;
  ikon: string;        // bilesenler/Ikon.tsx anahtari (unicode glif DEGIL)
  anahtarlar: string[];
};

export const SAYFALAR: SayfaTanim[] = [
  { slug: "ozet", ad: "Özet", ikon: "ozet", anahtarlar: [] },
  // 'gorunum' + 'sinif': IY/MS Radari (2026-08-28) — gorunum=radar iken
  // sayfa tablo yerine maclar-arasi longshot siralamasini cizer; iki
  // gorunumun anahtar setleri AYRISIKTIR (radar lig/mac yazmaz, tablo
  // gorunum/sinif yazmaz) ve yazicilar bunu kendi dallarinda saglar.
  // 'h'/'x'/'a': Oran Arama gorunumu (2026-08-30, gorunum=arama) — elle
  // girilen 1X2 oranlari; yer imi ayni aramayi geri getirsin diye adreste
  // (Kupon Oner'in uretim-parametreleri-adreste ilkesi). 'kaynak' havuz
  // (genel|b365), 'ligset' kaba lig suzgeci (aktif|t1). Yalniz arama
  // gorunumu yazar, oteki iki gorunum bu anahtarlara dokunmaz.
  { slug: "tahminler", ad: "Tahminler", ikon: "tahmin",
    anahtarlar: ["lig", "mac", "gorunum", "sinif", "h", "x", "a", "kaynak",
                 "ligset", "tur", "hareket"] },
  // 'n' (satir basi) BILEREK YOK: v1'de oturum durumu adresi eziyordu ve
  // kisisel okuma tercihi paylasilabilir gorunum durumu degildir; sayfa
  // boyu 25'te sabit.
  // 'aralik' + 'bas'/'bit': tarih filtresi (tarih.ts) — UC SAYFADA ayni
  // anahtar adi ve ayni kodlama. `aralik` hizli cip (goreli, yer imi
  // yarin acilinca yine "3 gun" demeli), `bas`/`bit` ozel MUTLAK aralik;
  // ikisi ayni anda yazilmaz.
  // 'sira': tablo siralamasi (ev | tarih). Kisisel okuma tercihi DEGIL —
  // paylasilabilir gorunum durumu: "en yakin maclar" gorunumunun linki
  // ayni listeyi acmali (satir basi 'n' bu yuzden BILEREK adreste yok).
  { slug: "deger", ad: "Değer Analizi", ikon: "deger",
    anahtarlar: ["lig", "blend", "ev", "mkt", "oyn", "aralik", "bas", "bit",
                 "sira", "s", "sec"] },
  // Kupon Oner: uretim parametreleri adreste tasinir ki yer imi/geri tusu
  // ayni ayarlari geri getirsin. Uretimin KENDISI adreste DEGIL (buton
  // ister) — bayat bir baglanti acilinca kendiliginden kupon uretilmemeli.
  // 'lig' Deger Analizi'yle AYNI ad ve AYNI kodlama (virgullu liste, hepsi
  // seciliyken anahtar YAZILMAZ) — ayni kavram iki sayfada farkli anahtarla
  // tasinmaz.
  { slug: "kupon", ad: "Kupon Öner", ikon: "kupon",
    anahtarlar: ["lig", "legs", "ev", "hedef", "aralik", "bas", "bit"] },
  { slug: "kuponlar", ad: "Kuponlarım", ikon: "fis",
    // 'aralik' + 'bas'/'bit': KAYIT tarihi kesiti. Hem K/Z grafigini hem
    // kupon listesini daraltir (tek filtre); liste tarafi SUNUCUDA
    // suzulur cunku liste LIMIT ile kirpilir.
    anahtarlar: ["durum", "aralik", "bas", "bit"] },
  // 'kasa' YALNIZ GORUNUM secer (gercek kasa v1'de yazilir); varsayilan
  // (gercek kasa) adrese yazilmaz, anahtar yalniz senaryo modunda acilir.
  { slug: "butce", ad: "Bütçe", ikon: "katman", anahtarlar: ["kasa"] },
  { slug: "guc", ad: "Takım Güçleri", ikon: "takim",
    anahtarlar: ["lig", "takim"] },
  // Sonuclar: oynanmis maclar + istatistikleri. 'sezon' evrenin KENDISIDIR
  // (acik uclu "tumu" YOK — defter sezona gore orgutlu ve tek sezon ~2.000
  // mac; acik uclu evren 25.000 satirlik yanit uretirdi). 'aralik'/'bas'/
  // 'bit' UC SAYFAYLA AYNI ad ve kodlama, ama eksen MAC tarihidir
  // (Kuponlarim KAYIT tarihi kullanir — etiket bunu soyler).
  { slug: "sonuclar", ad: "Sonuçlar", ikon: "onay",
    anahtarlar: ["sezon", "lig", "aralik", "bas", "bit", "feeder", "mac"] },
  { slug: "veri", ad: "Veri Yönetimi", ikon: "veri", anahtarlar: [] },
];

// Ozet YAZILDIGI ICIN varsayilan artik o (v1 ile ayni inis sayfasi).
// DIKKAT: App.tsx'teki son `: <...  />` dali bu degerle AYNI sayfayi
// cizmeli — ayrisirsa bilinmeyen slug'da nav "Özet" gosterirken
// baska sayfa cizilir ve hata SESSIZ olur.
const VARSAYILAN: Slug = "ozet";

export function tanim(slug: Slug): SayfaTanim {
  return SAYFALAR.find((s) => s.slug === slug) ?? SAYFALAR[0];
}

export type Adres = { sayfa: Slug; [k: string]: string | null };

export function adresOku(): Adres {
  const p = new URLSearchParams(window.location.search);
  const ham = p.get("sayfa") as Slug | null;
  // Bilinmeyen slug varsayilana duser ("bilinmeyen deger Ozet'e duser"
  // kurali; `hazir` bayragi 2026-09-02'de kalkti — her sayfa yazildi).
  const bulunan = SAYFALAR.find((s) => s.slug === ham);
  const sayfa: Slug = bulunan ? bulunan.slug : VARSAYILAN;
  const out: Adres = { sayfa };
  for (const k of tanim(sayfa).anahtarlar) out[k] = p.get(k);
  return out;
}

export function adresYaz(a: Adres, degistir = false) {
  const p = new URLSearchParams();
  p.set("sayfa", a.sayfa);
  for (const k of tanim(a.sayfa).anahtarlar) {
    const v = a[k];
    if (v != null && v !== "") p.set(k, String(v));
  }
  const yeni = window.location.pathname + "?" + p.toString();
  if (yeni === window.location.pathname + window.location.search) return;
  // Turev duzeltmeler (ilk lige dusme gibi) tarihceye kayit BIRAKMAZ;
  // yalniz kullanicinin kendi gezinmesi pushState olur.
  if (degistir) window.history.replaceState(null, "", yeni);
  else window.history.pushState(null, "", yeni);
}
