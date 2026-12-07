@echo off
title MarineGuard - Shutdown
cd /d "%~dp0"

docker compose -f compose.marineguard.yml down
pause
