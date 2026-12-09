@echo off
chcp 65001 >nul
setlocal
set "RUNTIME=%~dp0runtime"
set "APP=%RUNTIME%"
if exist "%RUNTIME%\app\backend\src\eidolon" set "APP=%RUNTIME%\app"
set "PY=%RUNTIME%\tools\python311\python.exe"
set "NODE=%RUNTIME%\tools\node\node.exe"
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
popd

if not exist "%RUNTIME%\frontend\node_modules\playwright\cli.js" goto skip_thumbnails
if not exist "%LOCALAPPDATA%\ms-playwright" (
  echo 首次需要下载渲染器，约 120 MB，只下这一次……
  pushd "%RUNTIME%\frontend"
  "%NODE%" node_modules\playwright\cli.js install chromium
  popd
)
echo 正在渲染衣装缩略图（约 2000 张，十分钟左右）……
pushd "%RUNTIME%\frontend"
"%NODE%" scripts\stand-thumbnails.mts --build "%BUILD%"
popd
goto thumbnails_done
:skip_thumbnails
echo 缺少 Playwright，跳过缩略图，启动画面会没有头像。
:thumbnails_done

echo 正在裁剪头像……
"%PY%" "%APP%\scripts\share\derive_assets.py" derive --corpus "%BUILD%" --faces "%RUNTIME%\desktop\faces" --manifest "%RUNTIME%\assets-manifest.json"
if errorlevel 1 goto fail
echo 衣装索引和头像已生成，可启动游戏。
pause
exit /b 0
:fail_pop
popd
:fail
echo 操作未完成，请查看上方错误。重新运行可以续传。
pause
exit /b 1
