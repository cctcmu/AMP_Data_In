@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title MIC BioActivity Intelligence

set "PORT=8766"
if not "%~1"=="" set "PORT=%~1"

echo.
echo  ==========================================================
echo   MIC BioActivity Intelligence
echo   生物活性資料整合與視覺化分析平台
echo  ==========================================================
echo.

rem ---- 尋找 Python ----
set "PY="
set "PY=%USERPROFILE%\.venv-html-to-docx\Scripts\python.exe"
if exist "%PY%" goto py_found
where python >nul 2>nul && set "PY=python" && goto py_found
where py >nul 2>nul && set "PY=py -3" && goto py_found
if not defined PY (
    echo  [X] 找不到 Python，請先安裝 Python 3.9 以上版本。
    echo      https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)
:py_found

if not exist "data\amp.db" (
    echo  [X] 找不到資料庫 data\amp.db
    echo      請先執行： python build_index.py
    echo.
    pause
    exit /b 1
)

rem ---- 若埠號被占用，自動往後找一個空的 ----
:find_port
netstat -ano | findstr /c:"LISTENING" | findstr /c:":%PORT% " >nul
if errorlevel 1 goto port_ok
if %PORT% GEQ 8775 goto port_busy
set /a PORT=%PORT%+1
goto find_port

:port_busy
echo  [X] 連接埠 8766-8775 均被占用，請關閉其他伺服器，或指定其他埠號：
echo      start.bat 8888
echo.
pause
exit /b 1

:port_ok
echo  本機：http://127.0.0.1:%PORT%/
echo  區域網路裝置請用下方列出的本機 IP 連線。
echo  關閉本視窗或按 Ctrl+C 即可停止。
echo.

rem ---- 等伺服器就緒後才開瀏覽器，避免開出「無法連上」的空白頁 ----
start "" powershell -NoProfile -WindowStyle Hidden -Command "$c=New-Object Net.Sockets.TcpClient; for($i=0;$i -lt 80;$i++){try{$c.Connect('127.0.0.1',%PORT%); if($c.Connected){Start-Process ('http://127.0.0.1:%PORT%/'); break} }catch{}; Start-Sleep -Milliseconds 500}; $c.Close()"

rem ---- 並行啟動 ML 服務（Phase 1~3，port 8768；若 ml_venv 存在）----
if exist "ml_venv\Scripts\python.exe" (
  start "AMP-ML" /min "%~dp0ml_venv\Scripts\python.exe" -B "%~dp0ml\ml_server.py" --host 127.0.0.1 --port 8768
  echo  [ml] ML 服務啟動中：http://127.0.0.1:8768/  （05 分頁 ML 預測）
) else (
  echo  [ml] 未偵測到 ml_venv；05 分頁 ML 功能將顯示「ML 服務未回應」。
)

%PY% -u server.py --host 0.0.0.0 --port %PORT%
set "RC=%ERRORLEVEL%"

echo.
echo  伺服器已停止（代碼 %RC%）。
pause
endlocal
