@echo off
setlocal EnableExtensions
title Persona - install and run
cd /d "%~dp0"

REM usage: start.bat        asks before each optional model
REM        start.bat all    installs every optional model without asking
set "ALL="
if /i "%~1"=="all" set "ALL=1"

echo ============================================================
echo   PERSONA - digital human engine
echo   double-click launcher: installs what is missing, then runs
echo   run "start.bat all" to also install every optional model
echo ============================================================
echo.

REM ------------------------------------------------------------------
REM 1 - Node.js
REM ------------------------------------------------------------------
where node >nul 2>nul
if errorlevel 1 goto :no_node
for /f "delims=" %%v in ('node -v 2^>nul') do set "NODEVER=%%v"
echo [1/6] node %NODEVER%

REM ------------------------------------------------------------------
REM 2 - Python
REM ------------------------------------------------------------------
REM Prefer 3.12, then 3.13, then 3.11 when several Pythons are installed:
REM the optional ML wheels (torch, ctranslate2) lag the newest CPython, and
REM older pins of pillow / pydantic-core / numpy have no 3.14 wheels at all,
REM so a 3.14-first launcher used to die trying to compile them from source.
REM The pins in backend/requirements.txt now ship 3.14 wheels, so 3.14 - and
REM the py/python defaults below - are accepted as a fallback.
set "PY="
py -3.12 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3.12"
if defined PY goto :python_found
py -3.13 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3.13"
if defined PY goto :python_found
py -3.11 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3.11"
if defined PY goto :python_found
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto :python_found
python -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto :python_found
python3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=python3"
:python_found
if not defined PY goto :no_python
REM --version prints "Python 3.12.10"; tokens=2 gets 3.12.10, then split it
REM into PYVER=3.12 for display/venv comparison and PYMINOR=12 for the range
REM check below. Parsing --version avoids quoting a python -c one-liner.
set "PYFULL="
for /f "tokens=2" %%v in ('%PY% --version 2^>nul') do set "PYFULL=%%v"
for /f "tokens=1,2 delims=." %%a in ("%PYFULL%") do set "PYVER=%%a.%%b"
for /f "tokens=2 delims=." %%a in ("%PYFULL%") do set "PYMINOR=%%a"
if "%PYMINOR%"=="11" goto :python_version_ok
if "%PYMINOR%"=="12" goto :python_version_ok
if "%PYMINOR%"=="13" goto :python_version_ok
if "%PYMINOR%"=="14" goto :python_version_ok
goto :python_unsupported
:python_version_ok
set "VENV=backend\.venv"
set "VPY=%VENV%\Scripts\python.exe"
set "VENVVER="
set "VENVFULL="
if not exist "%VPY%" goto :venv_missing
for /f "tokens=2" %%v in ('"%VPY%" --version 2^>nul') do set "VENVFULL=%%v"
for /f "tokens=1,2 delims=." %%a in ("%VENVFULL%") do set "VENVVER=%%a.%%b"
if "%VENVVER%"=="%PYVER%" goto :venv_ok
echo [2/6] existing environment is Python %VENVVER%, this run uses Python %PYVER% - recreating it ...
rmdir /s /q "%VENV%"
:venv_missing
echo [2/6] creating the Python environment, one time ...
%PY% -m venv "%VENV%"
if errorlevel 1 goto :fail_venv
goto :venv_ok
:python_unsupported
echo.
echo Python %PYVER% was found, but Persona needs Python 3.11 to 3.14.
echo Pillow, pydantic-core and numpy only ship prebuilt wheels up to 3.14,
echo so on a newer interpreter pip would try - and fail - to build them
echo from source. Install Python 3.12 from https://python.org and run this
echo file again. The newer Python can stay installed: this launcher prefers
echo py -3.12 / 3.13 / 3.11 whenever one of them is present.
goto :end
:venv_ok
echo [2/6] python %PYVER% environment ready

REM ------------------------------------------------------------------
REM 3 - server requirements
REM ------------------------------------------------------------------
echo [3/6] installing server requirements ...
"%VPY%" -m pip install --upgrade pip --disable-pip-version-check --quiet
REM --only-binary: fail fast with a clear message instead of silently trying
REM to compile numpy/pillow/pydantic-core from source, which needs zlib, a C
REM compiler and a Rust toolchain most Windows machines do not have.
"%VPY%" -m pip install --only-binary=:all: -r backend\requirements.txt --disable-pip-version-check
if errorlevel 1 goto :fail_pip

REM ------------------------------------------------------------------
REM 4 - web dependencies
REM ------------------------------------------------------------------
echo [4/6] installing web dependencies ...
call npm install --no-audit --no-fund
if errorlevel 1 goto :fail_npm
echo [4/6] web dependencies ready

REM ------------------------------------------------------------------
REM 5 - optional local models
REM ------------------------------------------------------------------
echo.
echo [5/6] optional models. Nothing here is required: the app runs without
echo       them and tells you what is missing in its capability panel.
echo.
set "ANS="
if defined ALL set "ANS=y"
if not defined ANS set /p "ANS=      install local speech-to-text, faster-whisper - 150 MB plus a 500 MB model [y/N] "
if /i "%ANS:~0,1%"=="y" "%VPY%" -m pip install --only-binary=:all: faster-whisper --disable-pip-version-check
echo.
set "ANS="
if defined ALL set "ANS=y"
if not defined ANS set /p "ANS=      install neural embeddings, sentence-transformers - about 2 GB with torch [y/N] "
if /i "%ANS:~0,1%"=="y" "%VPY%" -m pip install --only-binary=:all: sentence-transformers --disable-pip-version-check
echo.
where ollama >nul 2>nul
if errorlevel 1 goto :no_ollama
set "ANS="
if defined ALL set "ANS=y"
if not defined ANS set /p "ANS=      ollama found. download a language model, llama3.2, about 2 GB [y/N] "
if /i "%ANS:~0,1%"=="y" ollama pull llama3.2
goto :after_models
:no_ollama
echo       ollama not installed: replies stay grounded in the uploaded material.
echo       For fluent generation install it from https://ollama.com, then run
echo       ollama pull llama3.2 and start this file again.
:after_models
echo.

REM ------------------------------------------------------------------
REM 6 - run
REM ------------------------------------------------------------------
echo [6/6] starting the engine and the app ...
echo       a demo persona, built from synthetic fixtures, is created if none exists
set "SEEDARGS="
set "ANS="
if defined ALL set "ANS=y"
if not defined ANS set /p "ANS=      build the demo persona on first run? [Y/n] "
if /i "%ANS:~0,1%"=="n" goto :seed_off
set "SEEDARGS=--seed"
:seed_off
echo.
call npm start -- %SEEDARGS%
echo.
echo Persona has stopped. Close this window or press any key.
pause >nul
goto :eof

REM ------------------------------------------------------------------
REM failures, explained
REM ------------------------------------------------------------------
:no_node
echo.
echo Node.js was not found on PATH.
echo Install the LTS build from https://nodejs.org and run this file again.
goto :end
:no_python
echo.
echo Python 3.11 to 3.14 was not found on PATH.
echo Install Python 3.12 from https://python.org - it is the best supported
echo choice here, and this launcher will prefer py -3.12 when it is present.
echo During setup tick "Add python.exe to PATH", then run this file again.
goto :end
:fail_venv
echo.
echo Could not create backend\.venv
echo Try installing Python from python.org instead of the Microsoft Store build.
goto :end
:fail_pip
echo.
echo Installing the server requirements failed. The pip output above says why.
echo Most often it is no internet connection, or a proxy blocking pypi.org.
echo.
echo If pip kept retrying a dead index such as pypi.ngc.nvidia.com, remove it:
echo     pip config list    shows where it is set - usually in pip.ini under
echo                        your AppData\pip folder. Delete its extra-index-url
echo                        line and run this file again. Persona does not need
echo                        it: every package here is published on pypi.org.
echo.
echo If pip said no matching distribution, your Python is probably newer than
echo 3.14 - the pinned native wheels only go up to 3.14. Install Python 3.12
echo from https://python.org and run this file again; this launcher prefers
echo py -3.12 / 3.13 / 3.11 whenever one of them is installed.
goto :end
:fail_npm
echo.
echo Installing the web dependencies failed. The npm output above says why.
echo Most often it is no internet connection, or a proxy blocking registry.npmjs.org.
goto :end
:end
echo.
pause >nul
