@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set "PYTHONPATH=%CD%\.builddeps;%PYTHONPATH%"
python -m pip install -r requirements.txt || exit /b 1
python -m PyInstaller --version >nul 2>&1 || python -m pip install --target .builddeps "pyinstaller>=6.16,<7" || exit /b 1
python -m unittest discover || exit /b 1
python generate_icon.py || exit /b 1
python -m PyInstaller --noconfirm --distpath build\stage loltext.spec || exit /b 1
xcopy /E /I /Y /Q build\stage\loltext dist >nul || exit /b 1
copy /Y window.bat dist\window.bat >nul || exit /b 1
python package_release.py || exit /b 1
echo Built dist\loltext.exe



