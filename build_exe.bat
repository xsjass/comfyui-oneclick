@echo off
setlocal
if not exist build-venv (
  echo Creating build venv...
  python -m venv build-venv || goto :error
)
echo Installing PyInstaller...
build-venv\Scripts\python -m pip install --quiet pyinstaller || goto :error
echo.
echo Building ComfyUI-OneClick-Setup.exe ...
build-venv\Scripts\pyinstaller --onefile --windowed --name ComfyUI-OneClick-Setup --icon assets/icon.ico --add-data "assets;assets" --clean --noconfirm app.py || goto :error
echo.
echo Built: dist\ComfyUI-OneClick-Setup.exe
exit /b 0

:error
echo Build failed.
exit /b 1
