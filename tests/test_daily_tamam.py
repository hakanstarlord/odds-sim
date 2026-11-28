"""P-09 — daily tamamlanma damgasi (7. bagimsiz inceleme acik kalemi,
2026-09-03'te kapandi).

Kilitlenenler: damga cmd_daily'nin SON ifadesidir (AST — ondan once patlayan
kosum damgayi ilerletmez); yaz/oku turu ve 26 saatlik gecikme esigi;
print_monitor uc hali (damga yok / taze / gecikti) basar; Veri Yonetimi ucu
damgayi tasir (oran/tahmin damgalari taze kalirken rutin ortada patlarsa
tek gorunur iz budur).
"""

import ast
import inspect
import textwrap
from datetime import datetime, timedelta, timezone

from odds_sim import cli, db, monitor


def test_damga_cmd_daily_nin_SON_ifadesidir():
    agac = ast.parse(textwrap.dedent(inspect.getsource(cli.cmd_daily)))
    fonk = agac.body[0]
    son = fonk.body[-1]
    assert isinstance(son, ast.Expr) and isinstance(son.value, ast.Call)
    assert ast.unparse(son.value).startswith("monitor.daily_tamamlandi_yaz("), \
        ast.unparse(son)


def test_yaz_oku_ve_gecikme_esigi(conn):
    assert monitor.daily_tamamlanma(conn) == {
        "damga": None, "yas_saat": None, "gecikti": False}
    t0 = datetime(2026, 9, 3, 6, 4, tzinfo=timezone.utc)
    yazilan = monitor.daily_tamamlandi_yaz(conn, now=t0)
    assert yazilan == "2026-09-03T06:04:00Z"
    assert db.get_meta(conn, monitor.DAILY_TAMAM_META) == yazilan
    taze = monitor.daily_tamamlanma(conn, now=t0 + timedelta(hours=24))
    assert taze["damga"] == yazilan and not taze["gecikti"]
    assert abs(taze["yas_saat"] - 24.0) < 1e-9
    gec = monitor.daily_tamamlanma(
        conn, now=t0 + timedelta(hours=monitor.DAILY_TAMAM_STALE_HOURS + 0.5))
    assert gec["gecikti"] is True
    # ikinci yazim ustune yazar (meta ON CONFLICT), cogalmaz
    monitor.daily_tamamlandi_yaz(conn, now=t0 + timedelta(days=1))
    assert conn.execute("SELECT COUNT(*) FROM meta WHERE key=?",
                        (monitor.DAILY_TAMAM_META,)).fetchone()[0] == 1


def test_print_monitor_uc_hali_basar(conn, capsys, monkeypatch):
    monkeypatch.setattr(monitor, "fd_tazelik", lambda c, *a, **k: [])
    monitor.print_monitor(conn)
    assert "Daily tamamlanma damgasi: henuz yok" in capsys.readouterr().out
    monitor.daily_tamamlandi_yaz(conn)
    monitor.print_monitor(conn)
    assert "Son tamamlanan daily:" in capsys.readouterr().out
    eski = (datetime.now(timezone.utc)
            - timedelta(hours=monitor.DAILY_TAMAM_STALE_HOURS + 3))
    monitor.daily_tamamlandi_yaz(conn, now=eski)
    monitor.print_monitor(conn)
    cikti = capsys.readouterr().out
    assert "UYARI: son TAMAMLANAN daily" in cikti
    assert "sonuna kadar kosmadi" in cikti


def test_veri_yonetimi_ucu_damgayi_tasir(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from odds_sim import panel_api

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp = tmp_path / "t.db"
    c = db.connect(dbp)
    db.init_db(c)
    monitor.daily_tamamlandi_yaz(c, now=datetime(2026, 9, 3, 6, 4,
                                                 tzinfo=timezone.utc))
    c.close()
    r = TestClient(panel_api.create_app(db_path=dbp)).get("/api/veri-yonetimi")
    assert r.status_code == 200, r.text
    d = r.json()["damgalar"]["son_daily_tamam"]
    assert d and d["iso"].startswith("2026-09-03T06:04")
