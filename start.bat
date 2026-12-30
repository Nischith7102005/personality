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
set "PY="
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto :python_ok
python -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto :python_ok
python3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=python3"
:python_ok
if not defined PY goto :no_python

set "VENV=backend\.venv"
set "VPY=%VENV%\Scripts\python.exe"
if exist "%VPY%" goto :venv_ok
echo [2/6] creating the Python environment, one time ...
%PY% -m venv "%VENV%"
if errorlevel 1 goto :fail_venv
:venv_ok
echo [2/6] python environment ready

REM ------------------------------------------------------------------
REM 3 - server requirements
REM ------------------------------------------------------------------
echo [3/6] installing server requirements ...
"%VPY%" -m pip install --upgrade pip --disable-pip-version-check --quiet
"%VPY%" -m pip install -r backend\requirements.txt --disable-pip-version-check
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
if /i "%ANS:~0,1%"=="y" "%VPY%" -m pip install faster-whisper --disable-pip-version-check
echo.
set "ANS="
if defined ALL set "ANS=y"
if not defined ANS set /p "ANS=      install neural embeddings, sentence-transformers - about 2 GB with torch [y/N] "
if /i "%ANS:~0,1%"=="y" "%VPY%" -m pip install sentence-transformers --disable-pip-version-check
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
echo Python 3 was not found on PATH.
echo Install Python 3.11 or newer from https://python.org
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
goto :end
:fail_npm
echo.
echo Installing the web dependencies failed. The npm output above says why.
echo Most often it is no internet connection, or a proxy blocking registry.npmjs.org.
goto :end
:end
echo.
pause >nul
