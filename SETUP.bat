@echo off
title MarineGuard - Installation
cd /d "%~dp0"

echo ========================================
echo       MARINEGUARD INSTALLATION
echo ========================================

docker info >nul 2>&1
if errorlevel 1 (
    echo Please install and start Docker Desktop.
    pause
    exit /b 1
)

if not exist "deployment_bundle\portable\outputs\sentinel1_model\marineguard_segformer_b0_strong.pt" (
    if not exist "MarineGuard_Data.zip" (
        echo MarineGuard_Data.zip is missing.
        pause
        exit /b 1
    )

    echo Extracting AI models and satellite data...
    powershell -NoProfile -Command "Expand-Archive -LiteralPath 'MarineGuard_Data.zip' -DestinationPath 'deployment_bundle\portable' -Force"
    if errorlevel 1 goto failed
)

if not exist "deployment_bundle\portable\outputs\sentinel1_model\marineguard_segformer_b0_strong.pt" goto failed
if not exist "deployment_bundle\portable\data\environmental" goto failed

echo Building MarineGuard Docker containers...
docker compose -f compose.marineguard.yml up -d --build
if errorlevel 1 goto failed

echo Waiting for backend...
powershell -NoProfile -Command "for ($i=0; $i -lt 120; $i++) { $s = curl.exe -s -o NUL -w '%%{http_code}' http://localhost:5174/api/auth/me; if ($s -eq '401' -or $s -eq '200') { exit 0 }; Start-Sleep -Seconds 2 }; exit 1"
if errorlevel 1 goto failed

echo Installation completed successfully.
start http://localhost:5174
pause
exit /b 0

:failed
echo Installation failed. Check Docker logs.
docker compose -f compose.marineguard.yml logs --tail 30
pause
exit /b 1
