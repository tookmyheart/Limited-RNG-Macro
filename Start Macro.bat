@echo off
setlocal
cd /d "%~dp0"
title Rebirth Macro
set "VENV=%~dp0.venv"
set "PY=%VENV%\Scripts\python.exe"

rem ---- first start: make a private Python environment for the macro (.venv)
if exist "%PY%" goto check
echo First start - setting up the macro. This only happens once and takes a few minutes.
echo.
call :findpython
if not defined BASEPY (
    echo Python 3.12 isn't installed - installing it now with winget...
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    call :findpython
)
if not defined BASEPY (
    echo.
    echo Couldn't install Python by itself. Install Python 3.12 from https://www.python.org/downloads/
    echo then double-click this file again.
    goto fail
)
echo Using Python: %BASEPY%
"%BASEPY%" -m venv "%VENV%" || goto fail

rem ---- get the newest version from GitHub (keeps your settings and your own pictures).
rem      Everything is inside one ( ) block: cmd reads a block whole, so the update may replace
rem      this file - if it did, start the new copy and stop this one.
:check
if not defined MACRO_UPDATED if exist "%~dp0updater.py" (
    "%PY%" "%~dp0updater.py"
    if errorlevel 10 (
        set "MACRO_UPDATED=1"
        start "Rebirth Macro" cmd /c ""%~f0""
        exit /b 0
    )
)

rem ---- install the packages (again only when requirements.txt changed, e.g. after an update)
fc /b "%~dp0requirements.txt" "%VENV%\installed.txt" >nul 2>&1 && goto run
echo Installing the packages the macro needs...
"%PY%" -m pip install --upgrade pip --disable-pip-version-check -q
"%PY%" -m pip install -r "%~dp0requirements.txt" --disable-pip-version-check || goto fail
copy /y "%~dp0requirements.txt" "%VENV%\installed.txt" >nul
echo.
echo Done - opening the macro.

rem ---- open the glass UI (no console window)
:run
start "" "%VENV%\Scripts\pythonw.exe" "%~dp0glass_ui.py"
exit /b 0

:findpython
set "BASEPY="
for %%v in (3.12 3.13 3.11) do if not defined BASEPY for /f "delims=" %%p in ('py -%%v -c "import sys; print(sys.executable)" 2^>nul') do set "BASEPY=%%p"
if not defined BASEPY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "BASEPY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
exit /b 0

:fail
echo.
echo Setup didn't finish - see the messages above.
pause
exit /b 1
