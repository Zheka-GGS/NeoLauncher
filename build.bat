@echo off
setlocal
cd /d "%~dp0"

echo [NeoLauncher] Preparing PyInstaller build environment...

set "PYTHON_CMD="

where python >nul 2>&1
if not errorlevel 1 (
    python --version >nul 2>&1
    if not errorlevel 1 set "PYTHON_CMD=python"
)

if not defined PYTHON_CMD (
    where python3 >nul 2>&1
    if not errorlevel 1 (
        python3 --version >nul 2>&1
        if not errorlevel 1 set "PYTHON_CMD=python3"
    )
)

if not defined PYTHON_CMD (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3 --version >nul 2>&1
        if not errorlevel 1 set "PYTHON_CMD=py -3"
    )
)

if not defined PYTHON_CMD (
    echo [ERROR] Python 3 was not found. Install Python 3.12 or newer and add it to PATH.
    pause
    exit /b 1
)

echo [NeoLauncher] Using: %PYTHON_CMD%
%PYTHON_CMD% --version

if not exist ".venv-build" (
    %PYTHON_CMD% -m venv .venv-build
    if errorlevel 1 (
        echo [ERROR] Failed to create the build virtual environment.
        pause
        exit /b 1
    )
)

call ".venv-build\Scripts\activate.bat"
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
python -m pip install "pyinstaller>=6.11,<7"
python -m pip check
if errorlevel 1 (
    echo [ERROR] Python dependencies are not valid.
    pause
    exit /b 1
)

python -m compileall -q .
python -m unittest discover -s tests -p "test_*.py"
if errorlevel 1 (
    echo [ERROR] Tests failed. The build was stopped.
    pause
    exit /b 1
)

if not exist "dist" mkdir "dist"

echo [NeoLauncher] Building standalone EXE with PyInstaller...
python -m PyInstaller ^
    --clean ^
    --noconfirm ^
    --onefile ^
    --windowed ^
    --name NeoLauncher ^
    --icon "icons\program_icon\sga_n.ico" ^
    --add-data "icons;icons" ^
    --add-data "music;music" ^
    --hidden-import httpx ^
    --hidden-import minecraft_launcher_lib ^
    main.py

if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)

if not exist "dist\NeoLauncher.exe" (
    echo [ERROR] dist\NeoLauncher.exe was not created.
    pause
    exit /b 1
)

for /f "delims=" %%H in ('powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 'dist\NeoLauncher.exe').Hash.ToLower()"') do (
    echo %%H  NeoLauncher.exe> "dist\SHA256SUMS.txt"
)

echo [OK] Built: dist\NeoLauncher.exe
echo [OK] SHA256: dist\SHA256SUMS.txt
endlocal
