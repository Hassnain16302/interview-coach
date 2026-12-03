@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem ============================================================
rem  Local Interview Coach - Windows launcher (safe to re-run)
rem  This window is SUPPOSED to stay open - it is the server.
rem  Every failure path pauses so you can read the message.
rem ============================================================

set "LOG=%~dp0setup-log.txt"
set "APP_URL=http://127.0.0.1:8756"
echo ==== Local Interview Coach setup ====  %date% %time% > "%LOG%"

echo ============================================
echo   Local Interview Coach - first run setup
echo   Keep this window open while practising.
echo ============================================
echo.

rem ---------- 0. files complete? ----------
set "MISSING="
if not exist "app\main.py" set "MISSING=%MISSING% app\main.py"
if not exist ".env.example" set "MISSING=%MISSING% .env.example"
if not exist "static\index.html" set "MISSING=%MISSING% static\index.html"
if not exist "data\seed_questions.json" set "MISSING=%MISSING% data\seed_questions.json"
if defined MISSING goto :files_missing

rem ---------- 1. find a REAL Python 3 ----------
set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto :have_py
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
:have_py
if not defined PY goto :no_python

rem The Microsoft Store placeholder also answers "where python" but cannot run
rem anything - the next line catches it.
%PY% -c "import sys" >nul 2>nul
if errorlevel 1 goto :python_stub

rem Require Python 3.9+
%PY% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if errorlevel 1 goto :python_old

for /f "tokens=1" %%v in ('%PY% -c "import sys; print(sys.version)"') do set "PYVER=%%v"
echo [ok] Python %PYVER% found
echo [ok] Python %PYVER% (%PY%) at %time% >> "%LOG%"

rem ---------- 2. virtual environment ----------
if exist ".venv\Scripts\python.exe" goto :venv_ready
echo Creating virtual environment - first run only...
%PY% -m venv .venv
if errorlevel 1 goto :venv_fail
:venv_ready
if not exist ".venv\Scripts\python.exe" goto :venv_fail
set "VPY=%~dp0.venv\Scripts\python.exe"
echo [ok] Virtual environment ready
echo [ok] venv ready at %time% >> "%LOG%"

rem ---------- 3. install packages (first run only) ----------
if exist ".venv\.deps-installed" goto :deps_ready

rem If the split requirements files are missing (older folder copy), rebuild them.
if exist "requirements-core.txt" goto :reqs_ok
echo Re-creating missing requirements files (normal after an older copy)...
echo fastapi^>=0.110 > requirements-core.txt
echo uvicorn^>=0.29 >> requirements-core.txt
echo pydantic^>=2.6 >> requirements-core.txt
echo python-multipart^>=0.0.9 >> requirements-core.txt
echo python-dotenv^>=1.0 >> requirements-core.txt
echo pytest^>=8.0 >> requirements-core.txt
echo httpx^>=0.27 >> requirements-core.txt
echo [info] requirements-core.txt re-created >> "%LOG%"
:reqs_ok
if exist "requirements-voice.txt" goto :voice_file_ok
echo faster-whisper^>=1.0.0 > requirements-voice.txt
echo [info] requirements-voice.txt re-created >> "%LOG%"
:voice_file_ok

echo.
echo Installing core packages - first run only (small download)...
set /a TRY=0
:core_try
set /a TRY+=1
"%VPY%" -m pip install --retries 20 --timeout 120 -r requirements-core.txt --log "%~dp0pip-install.log"
if not errorlevel 1 goto :core_ok
if %TRY% GEQ 5 goto :pip_fail
echo.
echo Download interrupted - retrying in 10 seconds  [attempt %TRY% of 5]
echo Already-downloaded packages are kept, so this resumes quickly.
ping 127.0.0.1 -n 11 >nul
goto :core_try
:core_ok
echo [ok] Core packages installed at %time% >> "%LOG%"

echo.
echo Installing voice packages - first run only.
echo This is a LARGE download (about 100 MB). On a slow connection
echo it can take a while - retries are automatic, leave this open.
set /a TRY=0
:voice_try
set /a TRY+=1
"%VPY%" -m pip install --retries 20 --timeout 120 -r requirements-voice.txt --log "%~dp0pip-install-voice.log"
if not errorlevel 1 goto :voice_ok
if %TRY% GEQ 5 goto :voice_fail
echo.
echo Download interrupted - retrying in 15 seconds  [attempt %TRY% of 5]
ping 127.0.0.1 -n 16 >nul
goto :voice_try
:voice_ok
echo ok> ".venv\.deps-installed"
echo [ok] Voice packages installed at %time% >> "%LOG%"
goto :deps_ready

:voice_fail
echo.
echo ============================================
echo  VOICE packages could not be installed yet
echo  (network problem - see the error above).
echo  The CORE app is ready: you can practise with
echo  TYPED answers right now. Re-run run.bat later
echo  to finish the voice download and then speak.
echo ============================================
echo [WARN] voice packages failed at %time% >> "%LOG%"
choice /c YN /m "Start the app anyway in typed mode"
if errorlevel 2 goto :done
if errorlevel 1 goto :deps_ready

:deps_ready
echo [ok] Packages ready at %time% >> "%LOG%"

rem ---------- 4. create .env ----------
if exist ".env" goto :env_ready
echo Creating .env from .env.example ...
copy /y ".env.example" ".env" >nul
:env_ready
echo [ok] .env present at %time% >> "%LOG%"

rem ---------- 4b. guided model setup (asks before any download) ----------
echo.
echo Checking the two local models this app uses:
echo   - the faster-whisper speech model (for speaking your answers)
echo   - Ollama + the language model (for instant feedback)
echo Each download asks you first - nothing downloads silently.
echo Typed practice works even if you skip both.
echo [info] guided model setup started at %time% >> "%LOG%"
"%VPY%" -m app.setup_models
echo [info] guided model setup finished at %time% >> "%LOG%"

rem ---------- 5. health checks ----------
echo.
echo Running health checks...
"%VPY%" -m app.health > "%~dp0health-tmp.txt" 2>&1
type "%~dp0health-tmp.txt"
type "%~dp0health-tmp.txt" >> "%LOG%"
del "%~dp0health-tmp.txt" >nul 2>nul
echo.
echo Health results were saved to setup-log.txt.

rem ---------- 6. start the server ----------
echo.
echo ============================================
echo   Starting the app!
echo   1. Open  %APP_URL%  in your browser
echo   2. Keep THIS window open while practising
echo   3. Press Ctrl+C here when you want to stop
echo ============================================
echo.
echo Server starting at %time% >> "%LOG%"
"%VPY%" -m app.main
set "APPEXIT=%errorlevel%"
echo Server exited with code %APPEXIT% at %time% >> "%LOG%"
if not "%APPEXIT%"=="0" goto :app_fail
echo.
echo App stopped normally. See you next time!
goto :done

rem ============================================================
rem  Error messages (each one pauses - the window will not close)
rem ============================================================

:files_missing
echo.
echo ERROR: Some application files are missing:%MISSING%
echo.
echo Make sure the WHOLE interview-coach folder was copied, and that
echo run.bat sits INSIDE it, next to the "app" folder.
echo The easiest fix: download interview-coach.zip and extract it
echo OVER this folder (choose "replace the files in the destination"),
echo then run run.bat again.
echo [FAIL] missing:%MISSING% at %time% >> "%LOG%"
goto :done

:no_python
echo.
echo ERROR: Python was not found on this computer.
echo.
echo FIX: Install Python 3.10 or newer from:
echo      https://www.python.org/downloads/
echo      IMPORTANT: tick the box "Add python.exe to PATH",
echo      then run this file again.
echo [FAIL] python not found at %time% >> "%LOG%"
goto :done

:python_stub
echo.
echo ERROR: The "python" command on this PC cannot actually run
echo Python. This is usually the Microsoft Store placeholder
echo (or a Python launcher without Python 3 installed).
echo.
echo FIX - either:
echo   a) Install Python from https://www.python.org/downloads/
echo      (tick "Add python.exe to PATH"), or
echo   b) Settings - Apps - Advanced app settings - App execution
echo      aliases - turn OFF the "python.exe" and "python3.exe"
echo      aliases, then run this file again.
echo [FAIL] placeholder python at %time% >> "%LOG%"
goto :done

:python_old
echo.
echo ERROR: This Python version is too old. Python 3.9 or newer
echo is required.
echo FIX: Install the latest Python from python.org
echo      and tick the box "Add python.exe to PATH",
echo      then run this file again.
echo [FAIL] python too old at %time% >> "%LOG%"
goto :done

:venv_fail
echo.
echo ERROR: Could not create the virtual environment.
echo.
echo FIX: Reinstall Python from https://www.python.org/downloads/
echo      with default options (this includes the venv and pip
echo      modules), then run this file again.
echo      Details are in setup-log.txt.
echo [FAIL] venv at %time% >> "%LOG%"
goto :done

:pip_fail
echo.
echo ERROR: Installing the core packages failed after 5 attempts.
echo The exact error is a few lines ABOVE this box.
echo Full details: pip-install.log  (in this folder)
echo.
echo If the error mentions SSL or RECORD_LAYER_FAILURE: your
echo network or antivirus is breaking secure downloads halfway
echo through. That is a network problem, not an app problem.
echo Try, in this order:
echo   1. Run run.bat again. It retries 5 times automatically and
echo      KEEPS every package already downloaded, so each run gets
echo      further.
echo   2. Temporarily pause "HTTPS / SSL scanning" in your antivirus
echo      (Avast, Kaspersky, Bitdefender, ESET...), re-run, then
echo      turn scanning back on afterwards.
echo   3. Switch to a different network (e.g. mobile hotspot).
echo   4. Try a package mirror - open Command Prompt in this folder:
echo      .venv\Scripts\python -m pip install -r requirements.txt
echo      -i https://pypi.tuna.tsinghua.edu.cn/simple
echo   5. Check if a VPN or proxy is filtering your traffic.
echo [FAIL] pip at %time% >> "%LOG%"
goto :done

:app_fail
echo.
echo ERROR: The app exited with an error. The message is ABOVE
echo this box. Also saved to setup-log.txt.
echo.
echo Common fixes: see README.md - Troubleshooting
echo   - Port busy? Change APP_PORT in .env
echo   - Missing module? Run run.bat again (it reinstalls)
echo [FAIL] app.main exit %APPEXIT% at %time% >> "%LOG%"
goto :done

:done
echo.
echo (This window stays open on purpose. Close it when finished.)
echo Setup finished at %time% >> "%LOG%"
pause
endlocal
exit /b 0
