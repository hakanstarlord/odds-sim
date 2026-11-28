"""CLI sayisal parametre dogrulamasi (kod inceleme O-04): retrain-days=0
sonsuz dongu, legs=0 bos kombinasyon, max-events=0 falsy oldugundan sinirsiz
davranirdi; blend 0-1 disi gecersiz olasilik uretirdi.
"""

import pytest
from argparse import ArgumentTypeError

from odds_sim.cli import _nonneg_int, _pos_float, _pos_int, _unit_float


def test_pos_int():
    assert _pos_int("3") == 3
    for bad in ("0", "-1"):
        with pytest.raises(ArgumentTypeError):
            _pos_int(bad)


def test_nonneg_int():
    assert _nonneg_int("0") == 0
    with pytest.raises(ArgumentTypeError):
        _nonneg_int("-5")


def test_unit_float():
    assert _unit_float("0.5") == 0.5
    assert _unit_float("0") == 0.0 and _unit_float("1") == 1.0
    for bad in ("-0.1", "1.5"):
        with pytest.raises(ArgumentTypeError):
            _unit_float(bad)


def test_pos_float():
    assert _pos_float("3.0") == 3.0
    with pytest.raises(ArgumentTypeError):
        _pos_float("0")


def test_backtest_roi_y04_kilidi(capsys, monkeypatch):
    # Y-04 kilidi 2026-07-25'te kararli olay anahtariyla KAPANDI
    # (stable_merge + STABLE_*_KEYS; READY=True). Kilit kodu guvenlik agi
    # olarak yerinde: bayrak herhangi bir nedenle gerilerse kosu yine durmali.
    from argparse import Namespace

    from odds_sim import roi
    from odds_sim.cli import cmd_backtest_roi

    assert roi.STABLE_KEY_READY is True  # kapanis kaydi (xG paketi)
    monkeypatch.setattr(roi, "STABLE_KEY_READY", False)
    cmd_backtest_roi(Namespace(anahtar_kilidini_gec=False))
    out = capsys.readouterr().out
    assert "KILIT (Y-04)" in out


def test_y04_asim_kalici_kayda_yazilir(tmp_path):
    # 2. tur karsi-degerlendirmesi: bayragin varligi degil, KULLANIMININ
    # denetlenebilir kaydi — asim append-only deftere run_id ile yazilir
    from odds_sim import roi

    roi.kilit_asim_kaydi("2026-07-24T09:00:00Z", log_dir=tmp_path)
    roi.kilit_asim_kaydi("2026-07-25T09:00:00Z", log_dir=tmp_path)
    icerik = (tmp_path / "roi_kilit_asim.log").read_text(encoding="utf-8")
    satirlar = icerik.strip().split("\n")
    assert len(satirlar) == 2                       # append-only
    assert "run_id=2026-07-24T09:00:00Z" in satirlar[0]
    assert "Y-04" in satirlar[0]


# --- cmd_daily opsiyonel katman dallari: ROLLBACK ZORUNLU -----------------
# 7. bagimsiz inceleme (2026-08-18) P-08. Rapor "uzlastirmadaki ara commit"i
# suclamisti; 2x2 nedensellik testi onu ZARARSIZ gosterdi (ara commit yalniz
# TAMAMLANMIS lig-grubu kararlarini kalici kilar). Yirtik durumu URETEN sey,
# reconcile dalinin rollback'siz olmasiydi — uc kardesinde vardi, onda yoktu.


def test_commitsiz_yarim_yazim_SONRAKI_commite_takilir(tmp_path):
    """Rollback'in NEDEN gerekli oldugunun mekanizma kaniti.

    sqlite ertelenmis transaction'da calisir: yakalanan bir istisnadan
    sonra geride kalan COMMIT EDILMEMIS yazim, ayni baglantidaki BIR
    SONRAKI commit'e takilip kalicilasir. cmd_daily'de o sonraki commit
    ~5 satir asagidaki run_settlement'tir.
    """
    import sqlite3

    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.commit()

    def yarim_kalan_is(rollback: bool):
        try:
            conn.execute("INSERT INTO t VALUES (1)")   # grubun ilk yarisi
            raise RuntimeError("saglayici koptu")      # ikinci yarisina gelinmedi
        except RuntimeError:
            if rollback:
                conn.rollback()

    # (a) rollback YOK -> yarim yazim sonraki commit'e takilir ve KALIR
    yarim_kalan_is(rollback=False)
    conn.execute("INSERT INTO t VALUES (99)")          # run_settlement benzeri
    conn.commit()
    assert conn.execute("SELECT count(*) FROM t WHERE x = 1").fetchone()[0] == 1, (
        "rollback'siz dalda yarim yazim kalicilasmali (mekanizmanin kaniti)")

    conn.execute("DELETE FROM t")
    conn.commit()

    # (b) rollback VAR -> yarim yazim DUSER, sonraki commit onu tasimaz
    yarim_kalan_is(rollback=True)
    conn.execute("INSERT INTO t VALUES (99)")
    conn.commit()
    assert conn.execute("SELECT count(*) FROM t WHERE x = 1").fetchone()[0] == 0, (
        "rollback'li dalda yarim yazim kalicilasmamali")
    conn.close()


def test_cmd_daily_OPSIYONEL_KATMAN_dallarinin_HEPSI_rollback_tasir():
    """Circir: yeni bir opsiyonel saglayici katmani rollback'siz eklenemez.

    cmd_daily'de "... atlandi: {e}" ile biten her except dali bir OPSIYONEL
    KATMANDIR (kirilmasi rutini kesmez) ve geride COMMIT EDILMEMIS yarim
    yazim birakabilir. O yarim yazim, akistaki BIR SONRAKI commit'e takilip
    kalicilasir; cmd_daily'de iki ayri "sonraki commit" vardir ve IKISI DE
    olculdu (2026-08-18): run_settlement (uzlastirmadan ~5 satir sonra) ve
    monitor.print_monitor (void_played_audit -> db.log_status YAZAR VE
    COMMIT EDER — ampirik olarak dogrulandi). Yani hicbir dal muaf degil.

    Kaynak taramasi, cunku cmd_daily'nin kosulabilir bir test tezgahi yok
    (test_korner_akisi.py ayni kalibi kullanir).
    """
    import ast
    import inspect
    import textwrap

    from odds_sim import cli

    agac = ast.parse(textwrap.dedent(inspect.getsource(cli.cmd_daily)))

    def _atlayan_mi(dal: ast.ExceptHandler) -> bool:
        return "atlandi: {e}" in ast.unparse(dal)

    def _rollback_var(dal: ast.ExceptHandler) -> bool:
        return any(isinstance(n, ast.Attribute) and n.attr == "rollback"
                   for n in ast.walk(dal))

    dallar = [d for d in ast.walk(agac)
              if isinstance(d, ast.ExceptHandler) and _atlayan_mi(d)]
    # 2026-08-24: 6 -> 7. Yedincisi BIRINCIL katmandir (odds_api.fetch_odds);
    # ayni mesaj kalibini kullandigi icin bu aileye girer ve ayni rollback
    # zorunlulugunu tasir. Alt sinir circirdir: sessizce kucultulemez.
    assert len(dallar) >= 7, (
        f"opsiyonel katman dali beklenenden az bulundu ({len(dallar)}) — "
        "kalip degismis olabilir ve kilit KORLESIR")
    eksik = [ast.unparse(d.body[-1])[:60] for d in dallar
             if not _rollback_var(d)]
    assert not eksik, (
        "cmd_daily'de rollback'siz opsiyonel katman dali var — yarim yazim "
        "sonraki commit'e takilip kalicilasir:\n  " + "\n  ".join(eksik))


def test_monitor_YAZAR_VE_COMMIT_EDER(tmp_path):
    """Yukaridaki kilidin dayanagi: monitor salt-okur DEGILDIR.

    Bu olculmezse "nesine/xG dallarindan sonra commit yok, rollback
    gereksiz" diye yanlis bir sonuca varilir. void_played_audit varsayilan
    log=True ile status_log'a yazar ve commit eder; panel v2 bu yuzden
    log=False ile cagirir (query_only altinda ARALIKLI 500 dersi).
    """
    import contextlib
    import io as _io
    import sqlite3

    from odds_sim import db, monitor

    yol = str(tmp_path / "m.db")
    c = db.connect(yol)
    db.init_db(c)
    c.execute("INSERT INTO meta (key, value) VALUES ('SONDA', '1')")  # commit YOK
    with contextlib.redirect_stdout(_io.StringIO()):
        monitor.print_monitor(c)
    gorunur = sqlite3.connect(yol).execute(
        "SELECT count(*) FROM meta WHERE key = 'SONDA'").fetchone()[0]
    assert gorunur == 1, (
        "monitor.print_monitor commit ETMIYORSA opsiyonel katman kilidinin "
        "gerekcesi degismistir — kilidi yeniden gerekcelendirin")
    c.close()


def test_cmd_daily_BIRINCIL_oran_cekimi_de_SARILI():
    """Circir: `odds_api.fetch_odds` bir daha CIPLAK birakilamaz.

    Yukaridaki jenerik circir "except dali VARSA rollback tasisin" der;
    bu test "dal OLMAK ZORUNDA" der — ikisi farkli sey ve fetch_odds tam
    da ikincisinden kacmisti (2026-08-24 tanisi): alti opsiyonel katman
    sarilmisken BIRINCIL katman ciplakti, yani rutini gercekten olduren
    tek cagri korumasizdi.

    NEDEN BU KADAR ONEMLI: fetch_odds'un gercekcei kirilma sebebi The Odds
    API kota bitisidir. Ciplak halde cmd_daily ilk adimda olur ve ARDINDAN
    GELEN skor cekimi hic kosmaz; sonucu yazilmayan acik kuponlu mac
    settle.VOID_AFTER_HOURS'ta void olur ve void ayak N>=300 sayacina
    GIRMEZ — yani kota bitisi, kanit defterinde KALICI kayba cevriliyordu.

    SINIR (durustce): bu bir YAPI kilididir, davranis kaniti degil.
    cmd_daily'nin kosulabilir bir test tezgahi yok (kardes circirin
    docstring'i de bunu soyler); "kirilinca skor cekimi yine kosar"
    iddiasinin mekanizma kaniti test_commitsiz_yarim_yazim_* ve
    Python'un try semantigidir.
    """
    import ast
    import inspect
    import textwrap

    from odds_sim import cli

    agac = ast.parse(textwrap.dedent(inspect.getsource(cli.cmd_daily)))

    saran = [t for t in ast.walk(agac) if isinstance(t, ast.Try)
             and "odds_api.fetch_odds" in ast.unparse(t.body)]
    assert saran, (
        "cmd_daily'de odds_api.fetch_odds bir try blogunun ICINDE degil — "
        "kota bitisi (401/429) tum rutini, ozellikle skor cekimini oldurur")

    dal = [h for t in saran for h in t.handlers]
    assert dal, "fetch_odds'u saran try'in except dali yok"
    assert any(any(isinstance(n, ast.Attribute) and n.attr == "rollback"
                   for n in ast.walk(h)) for h in dal), (
        "fetch_odds dali rollback tasimiyor — yarim lig yazimi sonraki "
        "commit'e takilip kalicilasir")
    # Sessiz yutma yasak: kullanici hem sebebi hem SONUCU gormeli.
    metin = " ".join(ast.unparse(h) for h in dal)
    assert "atlandi: {e}" in metin, (
        "fetch_odds dali istisnayi basmiyor — sessiz degradasyon")
    assert "VOID_AFTER_HOURS" in metin and "MAX_ODDS_AGE_H" in metin, (
        "fetch_odds dali SONUCU (void riski + tazelik kapisi) yazmiyor; "
        "operator 'oran gelmedi'yi zararsiz sanir")
