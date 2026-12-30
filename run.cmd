@echo off
rem SessionCost launcher for Windows. It finds a Python 3.10+ (python, py, python3, the one uv manages), fetches one
rem through uv when there is none and uv is installed (into uv's own folder; nothing else changes), then runs SessionCost
rem with the arguments given; "run.cmd guard ..." runs the guard. One command, so an agent never has to hunt for Python.
rem It never downloads an installer and runs it: without Python and uv it says what to install.
setlocal EnableExtensions DisableDelayedExpansion
set "ROOT=%~dp0"
set "LB=%USERPROFILE%\.local\bin"
for %%V in (1 true yes on) do if /i "%SESSIONCOST_OFFLINE%"=="%%V" set "SESSIONCOST_NO_FETCH=1"
set "PY="
for %%P in (python py python3) do if not defined PY call :try "%%P"
if not defined PY for %%F in ("%LB%\python3*.exe") do if not defined PY call :try "%%~fF"
if not defined PY call :uvfind
if not defined PY call :offline
if not defined PY if not defined SESSIONCOST_NO_FETCH call :fetch
if not defined PY goto nopy
rem -S: SessionCost needs only Python's own library; add-ons that load at every start can take seconds
%PY% -S "%ROOT%run.py" %*
exit /b

:try
"%~1" -S -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set PY="%~1"
exit /b 0

:offline
rem offline mode saved with "sessioncost guard offline-on"; SESSIONCOST_OFFLINE, when it is set, decides instead
for %%V in (0 false no off) do if /i "%SESSIONCOST_OFFLINE%"=="%%V" exit /b 0
if defined SESSIONCOST_GUARD_DIR call :saved "%SESSIONCOST_GUARD_DIR%\config.json"
call :saved "%USERPROFILE%\.sessioncost\guard\config.json"
exit /b 0

:saved
if not exist "%~1" exit /b 0
"%SystemRoot%\System32\findstr.exe" /r /c:"\"offline\" *: *true" <"%~1" >nul 2>&1 && set "SESSIONCOST_NO_FETCH=1"
exit /b 0

:uvfind
set "UV="
where uv >nul 2>&1 && set "UV=uv"
if exist "%LB%\uv.exe" set "UV=%LB%\uv.exe"
if not defined UV exit /b 0
rem uv finds its newest Python; :try then checks it is 3.10+ (cmd cannot pass ">=3.10" through for /f)
for /f "usebackq delims=" %%E in (`call "%UV%" python find --no-project 2^>nul`) do if not defined PY call :try "%%E"
exit /b 0

:fetch
rem UV: set by :uvfind when uv is installed
if not defined UV exit /b 0
echo SessionCost: no Python 3.10+ on this computer. Fetching one through uv, into its own folder; nothing else changes.
call "%UV%" python install 3.12 >nul 2>&1
call :uvfind
if defined PY echo SessionCost: fetched Python 3.12 through uv.
exit /b 0

:nopy
echo SessionCost needs Python 3.10 or newer, and none was found here.
if not defined UV goto nouv
echo uv is here but did not fetch one (a sandbox or offline mode may block downloads).
echo Agent: ask the user once to allow this same command outside the sandbox, then run it again. Try nothing else.
echo If it fails again, the user types this once in PowerShell, then asks again:
echo   uv python install 3.12
exit /b 3

:nouv
echo Agent: show the user these lines and stop. Try nothing else, and do not install anything yourself.
echo The user installs one of these once, opens this app again, then asks again:
echo   Python:   winget install --id Python.Python.3.12 -e
echo   With uv:  winget install --id astral-sh.uv -e     and then, in a new window:  uv python install 3.12
echo   Or download it: https://www.python.org/downloads/
exit /b 3
