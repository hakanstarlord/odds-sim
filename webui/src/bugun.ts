// ORTAK "BUGUN" KAYNAGI (H7, 5. bagimsiz inceleme 2026-08-14).
//
// SORUN OLCULDU (sahte saatle): tarih penceresi iki ayri yerde, iki ayri
// zamanda hesaplaniyordu.
//   * Deger.tsx: `useMemo(() => etkinAralik(kesit, "gelecek"), [kesit...])`
//     — bagimlilik listesinde ZAMAN YOK, yani pencere sayfa acildigi anin
//     gunune donuyor ve gece yarisini gecince BAYAT kaliyor. Kullanici
//     aktif olarak sayfayi kullansa bile "Bugün" dunu suzmeye devam eder.
//   * TarihFiltresi.tsx: `etkinAralik(kesit, yon)` HER CIZIMDE, yani taze
//     `new Date()` ile. Ozet etiketi yeni gunu gosterir.
// Sonuc: AYNI EKRANDA IKI FARKLI TARIH — bu projenin defalarca kapattigi
// "ayni ada iki olcum" sinifinin tarih eksenindeki hali.
//
// COZUM IKI PARCALI ve ikisi de sart:
//   (1) Pencereyi TEK YERDE hesapla ve asagi PROP olarak gecir
//       (TarihFiltresi artik `aralik`i kendisi hesaplamaz) — boylece iki
//       degerin ayrisMASI yapisal olarak imkansiz olur.
//   (2) O tek hesap GUN DEGISINCE yenilensin — `useBugun` bunu saglar.
//
// NEDEN GUN ANAHTARI, saniye degil: durum yalnizca yerel takvim gunu
// degistiginde degisir. Her saniye/dakika yeni bir Date yazmak butun
// tarih bagimli memo'lari bosa dusururdu; burada dakikada bir KONTROL
// edilir ama state ANCAK gun anahtari degisince yazilir.

import { useEffect, useState } from "react";

import { gunAnahtari } from "./tarih";

/** Kontrol araligi. Gun sinirinin en fazla bu kadar gec fark edilmesi
 *  kabul edilir; tam gece yarisina zamanlayici kurmak (setTimeout) uyku/
 *  askiya alma sonrasi GUVENILIR DEGILDIR — makine kapaliyken gecen
 *  sinir hic ateslenmez. Periyodik kontrol + gorunurluk olayi ikisi
 *  birden bu bosluğu kapatir. */
const KONTROL_MS = 60_000;

/**
 * Yerel gun anahtari ("YYYY-MM-DD") — gun degisince bilesen yeniden cizilir.
 *
 * Donen deger ANAHTARDIR, Date degil: React'te `new Date()` her cizimde
 * yeni bir referanstir ve bagimlilik listesine konursa sonsuz doguruyor;
 * metin anahtari degeriyle karsilastirilir.
 */
export function useBugunAnahtari(): string {
  const [gun, setGun] = useState(() => gunAnahtari(new Date()));

  useEffect(() => {
    const bak = () => {
      const yeni = gunAnahtari(new Date());
      // ANCAK degisince yaz: ayni degeri set etmek de yeniden cizim
      // tetikler (React ayni ilkel degerde bail-out yapar ama efekt
      // zincirini gereksiz kurcalamanin anlami yok).
      setGun((eski) => (eski === yeni ? eski : yeni));
    };
    const t = setInterval(bak, KONTROL_MS);
    // Sekme arka plandayken tarayicilar zamanlayiciyi kisar; one gelince
    // gecikmis siniri ANINDA yakalamak icin ayrica dinlenir.
    document.addEventListener("visibilitychange", bak);
    window.addEventListener("focus", bak);
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", bak);
      window.removeEventListener("focus", bak);
    };
  }, []);

  return gun;
}
