@echo off
setlocal
cd /d "%~dp0"

rem Guvenlik mantigi deploy_server.ps1 icindedir: temiz Git agaci, izin
rem listeli artefakt, SHA-256 ve uzak mktemp zorunludur. Her yerel/uzak adim
rem basarisiz oldugunda PowerShell zinciri durdurur ve hata kodunu korur.
set "MODE=deploy"
if /I "%~1"=="rollback" set "MODE=rollback"
if not "%~1"=="" if /I not "%~1"=="rollback" (
  echo HATA: kullanim deploy_server.bat [rollback]
  exit /b 2
)

powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0deploy_server.ps1" -Mode "%MODE%"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo DAGITIM BASARISIZ ^(exit=%RC%^)
exit /b %RC%
