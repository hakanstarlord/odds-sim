"""Telegram bildirimi (istege bagli).

.env dosyasinda TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID tanimliysa gunluk rutin
sonunda ozet gonderilir; tanimli degilse sessizce atlanir.

Kurulum: Telegram'da @BotFather'a /newbot yazip token alin; bota bir mesaj
atin ve https://api.telegram.org/bot<TOKEN>/getUpdates adresinden chat id'nizi
okuyun.
"""

import html
import os

import requests

def _local_time(iso: str) -> str:
    """UTC saklanan zaman damgasini yerel saatte gosterir (kisa format).

    I-04: donusum tek kaynaktan (zaman.to_local) — buradaki kopya app.py
    ile ayrisabiliyordu."""
    from . import zaman

    return zaman.to_local(iso, fmt="%d.%m %H:%M")


def enabled() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
                and os.environ.get("TELEGRAM_CHAT_ID", "").strip())


def send(text: str) -> bool:
    if not enabled():
        return False
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat_id = os.environ["TELEGRAM_CHAT_ID"].strip()
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                  "disable_web_page_preview": True},
            timeout=15,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        # ham istisna istek URL'sini (icinde BOT TOKEN) tasiyabilir; cagiran
        # yazdirinca token loga sizardi (O-08) — durum koduyla redakte edilir
        code = getattr(getattr(e, "response", None), "status_code", None)
        raise RuntimeError("Telegram gonderimi basarisiz "
                           f"(HTTP {code if code else 'baglanti hatasi'})") from None
    return True


def format_daily(conn, new_coupon_ids: list[int], report: dict) -> str:
    """Gunluk ozet mesaji: yeni kuponlar + genel durum."""
    lines = ["<b>⚽ Odds Simulator — günlük özet</b>"]
    if new_coupon_ids:
        lines.append(f"\n<b>{len(new_coupon_ids)} yeni kâğıt kupon:</b>")
        for cid in new_coupon_ids:
            kind, price, prob, ev = conn.execute(
                "SELECT kind, total_price, win_prob, ev FROM coupons WHERE id=?",
                (cid,)).fetchone()
            label = "Kombine" if kind == "combo" else "Tek maç"
            lines.append(f"\n<b>#{cid} {label}</b> — oran {price:.2f}, "
                         f"olasılık %{prob * 100:.0f}, EV {ev:+.0%}")
            for row in conn.execute(
                """SELECT m.match_date, m.home_team, m.away_team, l.market, l.outcome, l.price
                   FROM coupon_legs l JOIN matches m ON m.id = l.match_id
                   WHERE l.coupon_id = ?""", (cid,)):
                dt, h, a, market, outcome, lprice = row
                # parse_mode=HTML: veri kaynakli metin (takim adi 'A&B',
                # '<X>') escape edilmezse mesaj reddedilir/bozulur (O-08)
                lines.append(f"  • {_local_time(dt)} {html.escape(str(h))} - "
                             f"{html.escape(str(a))} "
                             f"[{html.escape(str(market))}/{html.escape(str(outcome))}] "
                             f"{lprice:.2f}")
    else:
        lines.append("\nBugün yeni kupon yok.")

    settled = report["won"] + report["lost"]
    lines.append(f"\n<b>Durum:</b> {report['open']} açık kupon"
                 + (f", kâr/zarar {report['profit']:+.2f} birim "
                    f"(ROI {report['roi']:+.1%})" if settled else ""))
    return "\n".join(lines)
