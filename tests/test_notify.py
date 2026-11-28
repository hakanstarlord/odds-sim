from conftest import stamp_odds

from odds_sim import db, notify
from odds_sim.coupon import save_coupon


def test_disabled_without_env(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert notify.enabled() is False
    assert notify.send("test") is False  # ag erisimi olmadan sessizce False


def test_format_daily(conn):
    mid = db.upsert_match(conn, league="T1", match_date="2099-08-08T17:00:00Z",
                          home_team="Fenerbahçe", away_team="Antalyaspor",
                          status="scheduled", source="test")
    leg = {"match_id": mid, "market": "1x2", "outcome": "H",
           "price": 2.55, "p_est": 0.6}
    stamp_odds(conn, [leg])
    cid = save_coupon(conn, "single", [leg], 2.55, 0.6, 0.53, source="auto")
    text = notify.format_daily(conn, [cid], {"open": 1, "won": 0, "lost": 0,
                                             "profit": 0.0, "roi": 0.0})
    assert "Fenerbahçe" in text and "2.55" in text and f"#{cid}" in text


def test_format_daily_no_coupons(conn):
    text = notify.format_daily(conn, [], {"open": 0, "won": 2, "lost": 1,
                                          "profit": 3.5, "roi": 1.17})
    assert "yeni kupon yok" in text.lower()
    assert "+3.50" in text


def test_format_daily_html_escape(conn):
    # O-08: parse_mode=HTML — veri kaynakli metin ('A&B', '<X>') escape
    # edilmezse Telegram mesaji reddeder/bozar
    from odds_sim import db, notify
    from odds_sim.coupon import save_coupon

    mid = db.upsert_match(conn, league="E0", match_date="2099-08-15T18:00:00Z",
                          home_team="A&B", away_team="<X>",
                          status="scheduled", source="test")
    leg = {"match_id": mid, "market": "1x2", "outcome": "H",
           "price": 2.0, "p_est": 0.55}
    stamp_odds(conn, [leg])
    cid = save_coupon(conn, "single", [leg], 2.0, 0.55, 0.1)
    msg = notify.format_daily(conn, [cid], {"open": 1, "won": 0, "lost": 0,
                                            "profit": 0.0, "roi": 0.0})
    assert "A&amp;B" in msg and "&lt;X&gt;" in msg
