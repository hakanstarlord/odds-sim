[CmdletBinding()]
param(
    [ValidateSet("deploy", "rollback")]
    [string]$Mode = "deploy"
)

$ErrorActionPreference = "Stop"
# BOM'suz UTF-8: PS 5.1 boruya BOM one-ekler ve bash betigin 1. satirini
# "﻿#!/usr/bin/env: No such file" gurultusuyle dusurur (zararsizdi, kirletiyordu).
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Remote = if ($env:ODDS_DEPLOY_TARGET) { $env:ODDS_DEPLOY_TARGET } else { throw "ODDS_DEPLOY_TARGET ayarlanmadi (ornek: deploy@sunucu.example.com)" }
$Python = if ($env:ODDS_DEPLOY_PYTHON) { $env:ODDS_DEPLOY_PYTHON } else { "python" }
$ServerScript = Join-Path $ProjectRoot "deploy_uzak.sh"
$Artifact = $null
$RemoteArtifact = $null

function Invoke-NativeChecked {
    param([scriptblock]$Command, [string]$Failure)
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Failure (exit=$LASTEXITCODE)"
    }
}

try {
    if ($Mode -eq "rollback") {
        $scriptText = Get-Content -Raw -LiteralPath $ServerScript
        $scriptText | & ssh $Remote "tr -d '\r' | bash -s -- rollback"
        if ($LASTEXITCODE -ne 0) { throw "Rollback basarisiz (exit=$LASTEXITCODE)" }
        return
    }

    # Panel v2 SPA'si (ADR-001): uretime giden baytlar BURADA uretilir —
    # sunucuda Node yoktur. Artefakt ureteci ayrica damgayi dogrular ve
    # bayat/eksik dist'te dagitimi reddeder; bu satir "npm run build'i
    # unuttum" vakasini bastan imkansiz kilar.
    $webuiBuilder = Join-Path $ProjectRoot "scripts\build_webui.py"
    if (Test-Path (Join-Path $ProjectRoot "webui\package.json")) {
        & $Python $webuiBuilder
        if ($LASTEXITCODE -ne 0) { throw "webui build basarisiz (exit=$LASTEXITCODE)" }
    }

    $Artifact = Join-Path ([IO.Path]::GetTempPath()) ("odds-deploy-{0}.tgz" -f [guid]::NewGuid().ToString("N"))
    $builder = Join-Path $ProjectRoot "scripts\build_deploy_artifact.py"
    $metadataJson = & $Python $builder --output $Artifact
    if ($LASTEXITCODE -ne 0) { throw "Guvenli artefakt olusturulamadi (exit=$LASTEXITCODE)" }
    $metadata = $metadataJson | ConvertFrom-Json
    if ($metadata.commit -notmatch '^[0-9a-f]{40}$' -or $metadata.sha256 -notmatch '^[0-9a-f]{64}$') {
        throw "Artefakt uretecisi gecersiz metadata dondurdu"
    }

    # ARALIKLI HATA VE COZUMU (2026-08-14). Eskiden butun cikti .Trim()
    # edilip TEK dize gibi dogrulaniyordu; sunucunun SSH banner'i ("Bu
    # sisteme yetkisiz erisim yasaktir") stderr'a gider ve normalde
    # karismaz, AMA dagitim yakalanan bir konsoldan kosunca (bat -> cmd ->
    # yakalayan ana surec) iki akis ayni boruda bulusabiliyor: yakalanan
    # deger cok satirli oluyor, regex tutmuyor ve dagitim ILK adimda
    # oluyordu. Ayni komut elle kosuldugunda TEMIZ donuyor — tuzagin
    # kendisi bu: "bir kere calisti" kanit degil (bugun 3 kez gecti,
    # sonra 2 kez ust uste dustu).
    #
    # DOGRULAMA GEVSEMEDI: kabul kapisi hala AYNI regex ve TEK satir
    # eslesmeli. Degisen tek sey, alakasiz bir banner satirinin gecerli
    # yaniti yok etmemesi. Hata mesaji artik NE geldigini de soyler —
    # sessiz "olusturulamadi" tanisi imkansiz kiliyordu (staging pytest
    # ciktisinin `tail -1` ile kirpilmasi dersinin aynisi).
    # 2026-08-21 KOK NEDEN DARALTMASI (hex teshisi ilk ateslemesinde):
    # dusen kosumda deger BAYT DUZEYINDE KUSURSUZDU — "String len=31
    # [/tmp/odds-deploy.pm4I8W07JB.tgz] hex=2F-74-6D-70-..." (saf ASCII,
    # tek oge) — yani onceki "banner karisiyor / deger bozuk" siniflari
    # KESIN elendi; eleyen sey pipeline'in kendisiydi (ayni deger, ayni
    # regex, izole taklitte 4/4 kabul; gercek kosumda araliklu red — ayni
    # gece 3 basari + 3 dusus). Dogrulama pipeline/Where-Object/-match
    # zincirinden DUZ DONGU + statik [regex]::IsMatch'e tasindi: AYNI
    # regex, ayni Trim, ayni son-eslesen kabulu — kapi GEVSEMEDI, yalniz
    # mekanizma degisti. Bir daha duserse hex dokumu yine kesin veriyi
    # basar.
    $mktempCikti = & ssh $Remote "umask 077 && mktemp /tmp/odds-deploy.XXXXXXXXXX.tgz"
    $mktempKod = $LASTEXITCODE
    $RemoteArtifact = $null
    foreach ($mktempSatir in @($mktempCikti)) {
        $mktempAday = "$mktempSatir".Trim()
        if ([regex]::IsMatch($mktempAday,
                             '^/tmp/odds-deploy\.[A-Za-z0-9]+\.tgz$')) {
            $RemoteArtifact = $mktempAday
        }
    }
    if ($mktempKod -ne 0 -or -not $RemoteArtifact) {
        # 2026-08-21: duz "alinan: [deger]" dokumu yetersiz kaldi — deger
        # GORUNUSTE regex'e uyarken red yasandi ve metin dokumu gorunmez
        # farki (tip? kodlama? gizli karakter?) gosteremedi. Teshis ancak
        # bayt duzeyinde kesindir: her ogenin tipi + uzunlugu + UTF-8 hex'i.
        $ham = (@($mktempCikti) | ForEach-Object {
            $s = "$_"
            $hex = [System.BitConverter]::ToString(
                [System.Text.Encoding]::UTF8.GetBytes($s))
            "{0} len={1} [{2}] hex={3}" -f $_.GetType().Name, $s.Length, $s, $hex
        }) -join ' || '
        if ($ham.Length -gt 900) { $ham = $ham.Substring(0, 900) + "…" }
        throw ("Sunucuda guvenli gecici dosya olusturulamadi " +
               "(exit=$mktempKod, alinan: [$ham])")
    }

    & scp -q -- $Artifact ("{0}:{1}" -f $Remote, $RemoteArtifact)
    if ($LASTEXITCODE -ne 0) { throw "Artefakt aktarimi basarisiz (exit=$LASTEXITCODE)" }

    $scriptText = Get-Content -Raw -LiteralPath $ServerScript
    $remoteCommand = "tr -d '\r' | bash -s -- deploy '$RemoteArtifact' '$($metadata.sha256)' '$($metadata.commit)'"
    $scriptText | & ssh $Remote $remoteCommand
    if ($LASTEXITCODE -ne 0) { throw "Sunucu dagitimi basarisiz (exit=$LASTEXITCODE)" }
}
finally {
    if ($Artifact -and (Test-Path -LiteralPath $Artifact)) {
        [IO.File]::Delete($Artifact)
    }
    if ($RemoteArtifact -and $RemoteArtifact -match '^/tmp/odds-deploy\.[A-Za-z0-9]+\.tgz$') {
        # PS 5.1: native stderr'i yonlendirmek (2>$null) SSH banner'ini
        # ErrorRecord'a cevirir ve EAP=Stop altinda finally icinde firlatir —
        # BASARILI dagitim exit=1 gorunuyordu (2026-08-08, 3. kosum "SAGLIK OK"
        # + "SUNUCU GUNCELLENDI" basip BASARISIZ dondu). Yonlendirme yok;
        # banner ssh tarafinda susturulur, best-effort temizlik hatasi yutulur.
        try { & ssh -o LogLevel=QUIET $Remote "rm -f -- '$RemoteArtifact'" | Out-Null } catch {}
    }
}
