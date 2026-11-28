import { useEffect, useState } from "react";
import { api } from "../api";

/** Takım/lig arması (DESIGN.md §12).
 *
 * BULANIK EŞLEME YOK — v1 ile aynı ilke: tablo ne diyorsa o. Yanlış arma
 * göstermek armasız bırakmaktan KÖTÜDÜR (CLAUDE.md'deki Atlético→Real
 * vakası). Eşleşmeyen takım baş harflerine düşer.
 *
 * Tablo bir kez çekilip modül düzeyinde paylaşılır: her kart kendi isteğini
 * atsaydı tek sayfada onlarca aynı istek olurdu.
 */
type Tablo = { takimlar: Record<string, Record<string, string>>;
               ligler: string[]; taban: string };

let _tablo: Tablo | null = null;
let _bekleyen: Promise<Tablo> | null = null;
const _dinleyiciler = new Set<(t: Tablo) => void>();

function tabloyuAl(): Promise<Tablo> {
  if (_tablo) return Promise.resolve(_tablo);
  if (!_bekleyen) {
    _bekleyen = api
      .armalar()
      .then((t) => {
        _tablo = t;
        _dinleyiciler.forEach((f) => f(t));
        return t;
      })
      .catch(() => {
        // Tablo alınamazsa sayfa DÜŞMEZ, herkes baş harfe düşer.
        const bos: Tablo = { takimlar: {}, ligler: [], taban: "/api/arma" };
        _tablo = bos;
        _dinleyiciler.forEach((f) => f(bos));
        return bos;
      });
  }
  return _bekleyen;
}

/** Arma tablosuna DOĞRUDAN erişim.
 *
 * `Arma`/`LigArma` bileşenleri `<img>` üretir; SVG içinde `<image>` gerekir
 * (Takım Güçleri haritası elle çizilen SVG'dir). İkinci bir istek atmamak
 * için aynı modül düzeyi önbelleği paylaşır. */
export function useArmaTablo(): Tablo | null {
  return useTablo();
}

function useTablo(): Tablo | null {
  const [t, setT] = useState<Tablo | null>(_tablo);
  useEffect(() => {
    if (_tablo) return;
    _dinleyiciler.add(setT);
    void tabloyuAl();
    return () => {
      _dinleyiciler.delete(setT);
    };
  }, []);
  return t;
}

export default function Arma({
  takim,
  lig,
  boyut = 20,
}: {
  takim: string | null;
  lig: string | null;
  boyut?: number;
}) {
  const t = useTablo();
  const dosya = takim && lig ? t?.takimlar?.[lig]?.[takim] : undefined;
  if (!dosya) {
    const bas =
      (takim ?? "")
        .split(" ")
        .slice(0, 2)
        .map((p) => p[0])
        .filter(Boolean)
        .join("")
        .toUpperCase() || "?";
    return (
      <span className="tmark" style={{ width: boyut, height: boyut }}
            title={takim ?? undefined}>
        {bas}
      </span>
    );
  }
  return (
    <img
      className="arma"
      src={`${t?.taban ?? "/api/arma"}/takimlar/${dosya}.png`}
      width={boyut}
      height={boyut}
      alt=""
      // Arma DEKORATIFTIR: takim adi zaten yaninda yazili. alt="" ve
      // aria-hidden ekran okuyucuya adi IKI kez okutmaz.
      aria-hidden="true"
      loading="lazy"
    />
  );
}

export function LigArma({ lig, boyut = 18 }: { lig: string | null; boyut?: number }) {
  const t = useTablo();
  if (!lig || !t?.ligler?.includes(lig)) return null;
  return (
    <img className="arma" src={`${t.taban}/ligler/${lig}.png`}
         width={boyut} height={boyut} alt="" aria-hidden="true" loading="lazy" />
  );
}
