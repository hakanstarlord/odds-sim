import json

import pytest

from odds_sim import audit, joblock, operations, security


def test_auth_defaults_to_fail_closed_without_admin_allowlist(monkeypatch):
    # PANEL_ADMIN_EMAILS bos -> panel KILITLI; hicbir e-posta rol alamaz.
    monkeypatch.delenv("PANEL_ADMIN_EMAILS", raising=False)
    monkeypatch.delenv("PANEL_VIEWER_EMAILS", raising=False)
    assert security.admins_configured() is False
    assert security.role_for("anyone@example.com") is None


def test_oidc_roles_are_allowlisted(monkeypatch):
    # Rol izin listesinden, buyuk/kucuk harf ve bosluktan bagimsiz; admin >
    # viewer > None. (Streamlit'li require_identity testi 2026-09-02'de v1 ile
    # birlikte kalkti; karar kaynagi role_for aynen.)
    monkeypatch.setenv("PANEL_ADMIN_EMAILS", "admin@example.com")
    monkeypatch.setenv("PANEL_VIEWER_EMAILS", "reader@example.com")
    assert security.role_for(" Admin@Example.com ") == "admin"
    assert security.role_for("Reader@Example.com") == "viewer"
    assert security.role_for("stranger@example.com") is None
    assert security.role_for("") is None
    identity = security.Identity(email="reader@example.com", name="Reader", role="viewer")
    assert not identity.is_admin
    with pytest.raises(PermissionError):
        security.require_admin(identity)


def test_audit_hmac_chain_detects_tampering(tmp_path, monkeypatch):
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "x" * 32)
    path = tmp_path / "audit.jsonl"
    audit.append_event(
        actor="admin@example.com", action="test", outcome="attempt",
        request_id="r1", details={"api_key": "must-not-appear"}, path=path)
    audit.append_event(
        actor="admin@example.com", action="test", outcome="succeeded",
        request_id="r1", details={}, path=path)
    assert audit.verify_chain(path) != "0" * 64
    assert "must-not-appear" not in path.read_text(encoding="utf-8")

    rows = path.read_text(encoding="utf-8").splitlines()
    event = json.loads(rows[0])
    event["actor"] = "attacker@example.com"
    rows[0] = json.dumps(event, separators=(",", ":"))
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    path.chmod(0o600)
    with pytest.raises(audit.AuditError, match="HMAC"):
        audit.verify_chain(path)


def _iki_kayit(path):
    for outcome in ("attempt", "succeeded"):
        audit.append_event(actor="admin@example.com", action="test",
                           outcome=outcome, request_id="r1", path=path)


def test_audit_kuyruk_budamayi_ve_tam_silmeyi_yakalar(tmp_path, monkeypatch):
    # 2026-08-01: zincir yalniz SATIR ICI degisikligi yakaliyordu; son
    # satirlari kesmek ya da dosyayi silmek dogrulamayi GECIYORDU.
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "k" * 32)
    path = tmp_path / "audit.jsonl"
    _iki_kayit(path)
    assert audit.verify_chain(path)

    rows = path.read_text(encoding="utf-8").splitlines()
    path.write_text(rows[0] + "\n", encoding="utf-8")     # kuyruk budama
    path.chmod(0o600)
    with pytest.raises(audit.AuditError, match="KISALTILMIS"):
        audit.verify_chain(path)

    path.unlink()                                          # tam silme
    with pytest.raises(audit.AuditError, match="KISALTILMIS"):
        audit.verify_chain(path)


def test_audit_capasi_bir_satir_geride_kalirsa_kilitlemez(tmp_path, monkeypatch):
    # Gunluk yazildi ama capa yazilamadan surec coktu: bu KAZADIR, kisaltma
    # degil — sistemi kilitlememeli (capa sayaci dosyadan KUCUK kalir).
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "k" * 32)
    path = tmp_path / "audit.jsonl"
    _iki_kayit(path)
    capa = tmp_path / "audit.jsonl.anchor"
    veri = json.loads(capa.read_text(encoding="utf-8"))
    satirlar = path.read_text(encoding="utf-8").splitlines()
    onceki = json.loads(satirlar[0])["hmac"]
    capa.write_text(json.dumps({"hmac": onceki, "count": 1}), encoding="utf-8")
    assert audit.verify_chain(path) == veri["hmac"]        # dogrulama GECER


def test_audit_anahtar_rotasyonu_defteri_silmeden_kilidi_acar(tmp_path, monkeypatch):
    # Eskiden anahtar donunce TUM mutasyonlar kalici kilitleniyordu ve tek
    # 'cozum' kanit defterini silmekti — kontrol kendini yok etmeye zorluyordu.
    eski, yeni = "e" * 32, "y" * 40
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", eski)
    path = tmp_path / "audit.jsonl"
    _iki_kayit(path)
    son = audit.verify_chain(path)

    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", yeni)
    with pytest.raises(audit.AuditError):                  # yeni anahtarla kilit
        audit.verify_chain(path)

    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", eski)         # rotasyon eski anahtarla
    arsiv = audit.rotate_key(yeni, path=path)
    assert arsiv.exists() and son[:16] in arsiv.name

    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", yeni)
    assert audit.verify_chain(path)                        # kilit acildi
    ilk = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert ilk["action"] == "audit_key_rotated"
    assert ilk["details"]["archived_final_hmac"] == son    # iz kesintisiz
    audit.append_event(actor="a@b.c", action="test", outcome="succeeded",
                       request_id="r2", path=path)


def test_audit_bayat_capa_kismi_budamayi_serbest_birakmiyor(tmp_path, monkeypatch):
    # Olculdu: capa count=1 iken 5->2 budama GECIYORDU (sayac > beklenen
    # dalinda hicbir kontrol yoktu). Mesru gecikme TAM 1 satirdir.
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "b" * 32)
    path = tmp_path / "audit.jsonl"
    for i in range(5):
        audit.append_event(actor="a", action="t", outcome="attempt",
                           request_id=f"r{i}", path=path)
    capa = tmp_path / "audit.jsonl.anchor"
    ilk = json.loads(path.read_text(encoding="utf-8").splitlines()[0])["hmac"]
    capa.write_text(json.dumps({"hmac": ilk, "count": 1}), encoding="utf-8")
    with pytest.raises(audit.AuditError, match="BAYAT"):
        audit.verify_chain(path)


def test_audit_boyut_kapisi_salt_okur_denetimi_kilitlemiyor(tmp_path, monkeypatch):
    # Boyut kapisi okuma yolunda da uygulaninca 20MB'i asan defterde
    # verify_chain VE mesajin onerdigi TEK arsivleme yolu da kapaniyordu.
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "c" * 32)
    path = tmp_path / "audit.jsonl"
    audit.append_event(actor="a", action="t", outcome="attempt",
                       request_id="r", path=path)
    monkeypatch.setattr(audit, "MAX_LOG_BYTES", 1)
    assert audit.verify_chain(path)                    # SALT-OKUR gecer
    with pytest.raises(audit.AuditError, match="boyut"):
        audit.append_event(actor="a", action="t", outcome="attempt",
                           request_id="r2", path=path)  # YAZMA reddedilir


def test_audit_arsiv_butunlugu_denetleniyor(tmp_path, monkeypatch):
    # rotate_key arsivin sha256'sini zincire yaziyordu ama hicbir kod
    # OKUMUYORDU — 'kesintisiz iz' iddiasinin dayanagi denetlenmemisti.
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "d" * 32)
    path = tmp_path / "audit.jsonl"
    _iki_kayit(path)
    arsiv = audit.rotate_key("n" * 40, path=path)
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "n" * 40)
    assert [a["durum"] for a in audit.verify_archives(path)] == ["tamam"]
    assert audit.health(path)["capa_var"] is True

    arsiv.chmod(0o600)
    arsiv.write_text("kurcalandi\n", encoding="utf-8")
    assert [a["durum"] for a in audit.verify_archives(path)] == ["ozet-uyusmuyor"]
    arsiv.unlink()
    assert [a["durum"] for a in audit.verify_archives(path)] == ["eksik"]


def test_mutations_are_serialized_rate_limited_and_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "y" * 32)
    lock_dir = tmp_path / "locks"
    state = tmp_path / "state.json"
    log = tmp_path / "audit.jsonl"
    calls = []

    result = operations.run_mutation(
        "fetch_odds", "admin@example.com", lambda: calls.append(1) or 7,
        cooldown_seconds=300, idempotency_key="same", lock_dir=lock_dir,
        state_path=state, audit_path=log, now=lambda: 1000)
    assert result == 7 and calls == [1]
    with pytest.raises(operations.RateLimited):
        operations.run_mutation(
            "fetch_odds", "admin@example.com", lambda: calls.append(2),
            cooldown_seconds=300, idempotency_key="same", lock_dir=lock_dir,
            state_path=state, audit_path=log, now=lambda: 1001)
    assert calls == [1]

    operations.run_mutation(
        "coupon_save", "admin@example.com", lambda: 1,
        idempotency_key="coupon-a", lock_dir=lock_dir,
        state_path=state, audit_path=log, now=lambda: 2000)
    with pytest.raises(operations.DuplicateOperation):
        operations.run_mutation(
            "coupon_save", "admin@example.com", lambda: 2,
            idempotency_key="coupon-a", lock_dir=lock_dir,
            state_path=state, audit_path=log, now=lambda: 2001)
    assert audit.verify_chain(log)


def test_active_cron_job_blocks_panel_mutation(tmp_path, monkeypatch):
    monkeypatch.setenv("AUDIT_LOG_HMAC_KEY", "z" * 32)
    lock = joblock.acquire("daily", lock_dir=tmp_path)
    assert lock is not None
    try:
        with pytest.raises(operations.OperationBusy):
            operations.run_mutation(
                "settle", "admin@example.com", lambda: None,
                lock_dir=tmp_path, state_path=tmp_path / "state.json",
                audit_path=tmp_path / "audit.jsonl")
    finally:
        lock.release()
