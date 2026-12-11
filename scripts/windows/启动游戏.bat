@echo off
setlocal
rem /quiet: run hidden by the vbs launcher, so never wait for a key nobody can press;
rem the exit code tells the launcher something went wrong.
set "QUIET="
if /i "%~1"=="/quiet" set "QUIET=1"
set "RUNTIME=%~dp0runtime"
set "ELECTRON=%RUNTIME%\desktop\node_modules\electron\dist\electron.exe"
if not exist "%ELECTRON%" (
  echo Missing Electron. Extract the complete runtime ZIP and try again.
  if not defined QUIET pause
  exit /b 1
)
start "" "%ELECTRON%" "%RUNTIME%\desktop"
exit /b %errorlevel%
