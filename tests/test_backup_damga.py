"""OPS-01 off-host yedek damgasi: monitor.backup_status sozlesmesi.

Sessiz basarisizligin panzehiri damganin yasini BAGIMSIZ gozun okumasidir;
bu testler uc durumu kilitler: damga yok (kurulum bekliyor — uyari degil),
taze damga (OK), bozuk damga (sonsuz yas — bayattan az suphe cekmemeli).
"""

from datetime import datetime, timedelta, timezone

from odds_sim import monitor


def _yaz(p, damga):
    p.write_text('{"last_ok_utc": "%s", "snapshot": "abc123"}' % damga,
                 encoding="utf-8")


def test_damga_yok_kurulum_bekliyor(tmp_path):
    # 'escrow' alani 2026-08-18'de eklendi (HMAC anahtarinin sunucu disi
    # escrow durumu). TAM SOZLUK esitligi bilerek korunuyor: donus sekli
    # sessizce buyurse monitor'un okudugu sozlesme de sessizce degisirdi.
    st = monitor.backup_status(tmp_path / "backup_state.json")
    assert st == {"var": False, "yas_saat": None, "damga": None,
                  "escrow": None}


def test_taze_ve_bayat_damga(tmp_path):
    p = tmp_path / "backup_state.json"
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    now = datetime.now(timezone.utc)
    _yaz(p, (now - timedelta(hours=2)).strftime(fmt))
    st = monitor.backup_status(p)
    assert st["var"] and 1.5 < st["yas_saat"] < 2.5
    assert st["yas_saat"] < monitor.BACKUP_STALE_HOURS
    # 3 gunluk damga esigi asar
    _yaz(p, (now - timedelta(days=3)).strftime(fmt))
    assert monitor.backup_status(p)["yas_saat"] > monitor.BACKUP_STALE_HOURS


def test_bozuk_damga_sonsuz_yas(tmp_path):
    p = tmp_path / "backup_state.json"
    p.write_text("{bozuk json", encoding="utf-8")
    st = monitor.backup_status(p)
    assert st["var"] and st["yas_saat"] == float("inf")
    assert st["damga"] == "BOZUK"
    # tarih alani bozuksa da ayni siniftir
    _yaz(p, "dun aksam")
    assert monitor.backup_status(p)["yas_saat"] == float("inf")
