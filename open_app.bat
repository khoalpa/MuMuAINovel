@echo off
rem Keep this file in plain ASCII: cmd misreads lines after accented characters.
setlocal
title AI Novel
cd /d "%~dp0"

rem Already running: only open the browser, so that no container restarts while a chapter is being written.
curl.exe -fs -m 4 -o nul http://127.0.0.1:8000/health && (
    start "" http://localhost:8000
    exit /b 0
)

if not exist .env (
    echo Ung dung chua duoc cai dat. Hay chay lenh sau mot lan khi co Internet:
    echo     powershell -NoProfile -File .\scripts\install-windows.ps1
    pause
    exit /b 1
)

docker info >nul 2>&1 || (
    echo Dang mo Docker Desktop, co the mat vai phut...
    docker desktop start --timeout 180
)
docker info >nul 2>&1 || (
    echo Docker chua san sang. Hay mo Docker Desktop, cho chay xong roi mo lai tep nay.
    pause
    exit /b 1
)

rem Without these flags Compose would create Ollama without the GPU and leave out the cover server.
rem The volume exists only after a setup with -Cover.
set "FLAGS="
nvidia-smi >nul 2>&1 && set "FLAGS=-Gpu"
docker volume inspect mumuainovel_sd_models >nul 2>&1 && set "FLAGS=-Gpu -Cover"

echo Dang khoi dong AI Novel, trinh duyet se tu mo khi san sang...
powershell -NoProfile -File scripts\install-windows.ps1 -Offline %FLAGS% || (
    echo Khong mo duoc ung dung. Xem thong bao loi o tren.
    pause
    exit /b 1
)
