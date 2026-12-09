@echo off
chcp 65001 >nul
title Fábrica de Clips GTA 6
cd /d "%~dp0"
setlocal
rem Todo lo de la fabrica vive en la carpeta "No tocar - archivos internos".
rem La primera vez se descarga sola lo que necesita dentro de ella (.motor), sin permisos de administrador.
if exist "No tocar - archivos internos\iniciar.py" cd /d "No tocar - archivos internos"
if not exist "iniciar.py" goto sincarpeta
set "MOTOR=%CD%\.motor"
set "PY_URL=https://github.com/astral-sh/python-build-standalone/releases/download/20261124/cpython-3.12.16%%2B20261124-x86_64-pc-windows-msvc-install_only.tar.gz"
set "PY_SHA=8152ff5b6c6c044ddbbaa3531dda59cb9ce5bd6cb670d4c9ac2e3ab91afa8778"
set "PY="

if exist "%MOTOR%\python\python.exe" (
  "%MOTOR%\python\python.exe" -c "import sys, venv, ensurepip" >nul 2>&1 && set PY="%MOTOR%\python\python.exe"
)
if not defined PY (
  py -3 -c "import sys, venv, ensurepip, platform; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 16) and sys.maxsize > 2**32 and platform.machine().upper() in ('AMD64', 'X86_64') else 1)" >nul 2>&1 && set "PY=py -3"
)
if not defined PY (
  python -c "import sys, venv, ensurepip, platform; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 16) and sys.maxsize > 2**32 and platform.machine().upper() in ('AMD64', 'X86_64') else 1)" >nul 2>&1 && set "PY=python"
)
if defined PY goto arrancar

echo.
echo   ¡Hola! Preparando la fábrica (la primera vez puede tardar unos minutos).
echo   No cierres esta ventana.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}; $m=$env:MOTOR; $d=Join-Path $m 'descarga'; if (Test-Path (Join-Path $m 'python')) { Remove-Item -Recurse -Force (Join-Path $m 'python') }; if (Test-Path $d) { Remove-Item -Recurse -Force $d }; New-Item -ItemType Directory -Force -Path $d | Out-Null; $f=Join-Path $d 'python.tar.gz'; try { Invoke-WebRequest -UseBasicParsing -Uri $env:PY_URL -OutFile $f } catch { exit 2 }; if ((Get-FileHash -Algorithm SHA256 $f).Hash.ToLower() -ne $env:PY_SHA) { exit 3 }; Set-Location $d; & tar.exe -xzf python.tar.gz; if ($LASTEXITCODE -ne 0) { exit 4 }; Move-Item (Join-Path $d 'python') (Join-Path $m 'python'); Set-Location $m; Remove-Item -Recurse -Force $d; exit 0"
set "RES=%ERRORLEVEL%"
if "%RES%"=="0" if exist "%MOTOR%\python\python.exe" (
  set PY="%MOTOR%\python\python.exe"
  goto arrancar
)
if exist "%MOTOR%\descarga" rmdir /s /q "%MOTOR%\descarga" >nul 2>&1
echo.
if "%RES%"=="2" (
  echo   No he podido descargar lo que necesita la fábrica.
  echo   Comprueba que tienes internet y vuelve a hacer doble clic en "Abrir fabrica (Windows)".
) else if "%RES%"=="3" (
  echo   La descarga ha llegado incompleta.
  echo   Vuelve a hacer doble clic en "Abrir fabrica (Windows)" para intentarlo otra vez.
) else (
  echo   No he podido preparar la fábrica.
  echo   Comprueba que has descomprimido el zip ^(clic derecho, "Extraer todo"^) y que queda espacio libre,
  echo   y vuelve a hacer doble clic en "Abrir fabrica (Windows)".
)
echo.
pause
exit /b 1

:sincarpeta
echo.
echo   Falta la carpeta "No tocar - archivos internos" junto a este archivo.
echo   Si has abierto el zip sin descomprimirlo: clic derecho en el zip, "Extraer todo",
echo   y abre la carpeta que sale.
echo.
pause
exit /b 1

:arrancar
set "PATH=%MOTOR%\ffmpeg;%PATH%"
%PY% iniciar.py %*
set "ESTADO=%ERRORLEVEL%"
echo.
if "%ESTADO%"=="0" (
  echo   La fábrica se ha cerrado.
) else (
  echo   Si has cerrado la fábrica a propósito, ya está.
  echo   Si no ha llegado a abrirse, lee el mensaje de arriba y vuelve a hacer doble clic en "Abrir fabrica (Windows)".
)
pause
