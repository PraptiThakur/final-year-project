@echo off
title MarineGuard - Startup
cd /d "%~dp0"

docker info >nul 2>&1
if errorlevel 1 (
    echo Please start Docker Desktop first.
    pause
    exit /b 1
)

docker compose -f compose.marineguard.yml up -d
if errorlevel 1 (
    echo MarineGuard failed to start.
    pause
    exit /b 1
)

timeout /t 10 /nobreak >nul
start http://localhost:5174
