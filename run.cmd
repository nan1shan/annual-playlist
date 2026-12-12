@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" goto deps
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3 -m venv .venv
if errorlevel 1 goto fail
goto deps
:use_python
python -m venv .venv
if errorlevel 1 goto fail
:deps
".venv\Scripts\python.exe" -c "from PIL import Image, ImageOps, ImageFont; assert hasattr(ImageFont.FreeTypeFont, 'getlength') and hasattr(Image, 'Resampling')" >nul 2>nul
if not errorlevel 1 goto start
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
:start
".venv\Scripts\python.exe" playlist.py %*
if errorlevel 1 goto fail
popd
pause
exit /b 0
:fail
echo Please check the message above and README.md.
popd
pause
exit /b 1
