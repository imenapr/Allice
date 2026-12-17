@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"

if not exist ".venv\Scripts\python.exe" (
  echo [Allice] Creating virtual environment .venv ...
  python -m venv ".venv"
  if errorlevel 1 (
    echo [Allice] Failed to create .venv. Make sure Python 3.11+ is installed.
    pause
    exit /b 1
  )
)

set "PY=%ROOT%\.venv\Scripts\python.exe"

if not exist ".venv\.deps_installed" (
  echo [Allice] Installing dependencies from requirements.txt ...
  "%PY%" -m pip install --upgrade pip
  "%PY%" -m pip install -r "%ROOT%\requirements.txt"
  if errorlevel 1 (
    echo [Allice] Dependency install failed.
    pause
    exit /b 1
  )
  echo ok > ".venv\.deps_installed"
)

for /f "usebackq tokens=1,2,3 delims=|" %%a in (`"%PY%" -c "from config import load_config; h = load_config()['hud']; print(f\"{h['hud_port']}|{h['bridge_port']}|{str(h['fullscreen_second_monitor']).lower()}\")"`) do (
  set "HUD_PORT=%%a"
  set "BRIDGE_PORT=%%b"
  set "SECOND_MON=%%c"
)
if not defined HUD_PORT set "HUD_PORT=3000"
if not defined BRIDGE_PORT set "BRIDGE_PORT=8765"
if not defined SECOND_MON set "SECOND_MON=true"

echo [Allice] Starting HUD server on http://127.0.0.1:%HUD_PORT% ...
if exist "%ROOT%\hud\out\index.html" (
  powershell -NoProfile -Command "Start-Process -FilePath '%PY%' -ArgumentList @('-m', 'http.server', '%HUD_PORT%', '--bind', '127.0.0.1', '--directory', '%ROOT%\hud\out') -WindowStyle Hidden"
) else (
  powershell -NoProfile -Command "Start-Process -FilePath 'cmd.exe' -ArgumentList @('/c', 'npm run dev -- -p %HUD_PORT%') -WorkingDirectory '%ROOT%\hud' -WindowStyle Hidden"
)

set "HUD_URL=http://127.0.0.1:%HUD_PORT%/?bridge=http://127.0.0.1:%BRIDGE_PORT%"

echo [Allice] Waiting for HUD server...
start "" /B powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Add-Type -AssemblyName System.Windows.Forms; " ^
  "$ready = $false; " ^
  "for ($i = 0; $i -lt 150; $i++) { try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:%HUD_PORT%' -UseBasicParsing -TimeoutSec 1; if ($r.StatusCode -eq 200) { $ready = $true; break } } catch { Start-Sleep -Milliseconds 200 } }; " ^
  "if ($ready) { " ^
  "  $sec = $null; " ^
  "  if ('%SECOND_MON%' -eq 'true') { $sec = [System.Windows.Forms.Screen]::AllScreens | Where-Object { -not $_.Primary } | Select-Object -First 1 }; " ^
  "  $browser = @('C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe','C:\Program Files\Microsoft\Edge\Application\msedge.exe','C:\Program Files\Google\Chrome\Application\chrome.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1; " ^
  "  $profile = Join-Path $env:TEMP 'allice-hud-browser'; " ^
  "  if ($sec -and $browser) { " ^
  "    $x = $sec.Bounds.X; $y = $sec.Bounds.Y; $w = $sec.Bounds.Width; $h = $sec.Bounds.Height; " ^
  "    $args = @('--app=%HUD_URL%', '--new-window', ('--user-data-dir=' + $profile), ('--window-position=' + $x + ',' + $y), ('--window-size=' + $w + ',' + $h), '--start-fullscreen'); " ^
  "    Start-Process $browser -ArgumentList $args " ^
  "  } else { Start-Process '%HUD_URL%' } " ^
  "} else { Write-Host '[Allice] HUD server timed out on http://127.0.0.1:%HUD_PORT%' }"

"%PY%" "%ROOT%\main.py"

for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%HUD_PORT% " ^| findstr "LISTENING"') do (
  taskkill /PID %%a /T /F >nul 2>&1
)
