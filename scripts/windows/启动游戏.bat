@echo off
setlocal
set "RUNTIME=%~dp0runtime"
set "ELECTRON=%RUNTIME%\desktop\node_modules\electron\dist\electron.exe"
if not exist "%ELECTRON%" (
  echo Missing Electron. Extract the complete runtime ZIP and try again.
  pause
  exit /b 1
)
start "" "%ELECTRON%" "%RUNTIME%\desktop"
exit /b %errorlevel%
