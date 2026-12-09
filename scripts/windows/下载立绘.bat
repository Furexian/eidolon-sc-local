@echo off
chcp 65001 >nul
setlocal
set "RUNTIME=%~dp0runtime"
set "APP=%RUNTIME%"
if exist "%RUNTIME%\app\backend\src\eidolon" set "APP=%RUNTIME%\app"
set "PY=%RUNTIME%\tools\python311\python.exe"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONPATH=%APP%\backend\src;%APP%\backend\.venv\Lib\site-packages"
set "EIDOLON_CHARACTERS_PATH=%APP%\characters\characters.toml"
set "BUILD=%RUNTIME%\app\corpus\stand"
if not exist "%PY%" goto fail
echo 即将从 ShinyColorsDB 下载约 2 GB 的立绘，可中断后续传。素材仅供个人使用。
echo 下载时会显示进度条：已完成套数 / 总套数、百分比、已下载大小、当前衣装。
pause
if not exist "%BUILD%" mkdir "%BUILD%"
pushd "%APP%\backend" || goto fail
"%PY%" -m eidolon stand fetch --build "%BUILD%"
if errorlevel 1 goto fail_pop
"%PY%" "%APP%\scripts\share\derive_assets.py" derive --corpus "%BUILD%" --faces "%RUNTIME%\desktop\faces" --manifest "%RUNTIME%\assets-manifest.json"
if errorlevel 1 goto fail_pop
popd
echo 衣装索引和头像已生成，可启动游戏。
pause
exit /b 0
:fail_pop
popd
:fail
echo 操作未完成，请查看上方错误。重新运行可以续传。
pause
exit /b 1
