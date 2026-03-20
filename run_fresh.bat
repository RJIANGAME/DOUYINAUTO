@echo off
setlocal

cd /d "%~dp0"

echo [1/6] Keeping processed state...
if not exist "state" mkdir "state"
if not exist "state\processed_videos.json" > "state\processed_videos.json" echo {}

echo [2/6] Cleaning logs...
if not exist "logs" mkdir "logs"
del /q "logs\*.log" 2>nul
del /q "logs\*.json" 2>nul
if not exist "logs\.gitkeep" type nul > "logs\.gitkeep"

echo [3/6] Cleaning downloaded videos and generated files...
if not exist "output\videos" mkdir "output\videos"
if not exist "output\metadata" mkdir "output\metadata"
if not exist "output\rendered" mkdir "output\rendered"
del /q "output\videos\*" 2>nul
del /q "output\metadata\*" 2>nul
del /q "output\rendered\*" 2>nul
if not exist "output\videos\.gitkeep" type nul > "output\videos\.gitkeep"
if not exist "output\metadata\.gitkeep" type nul > "output\metadata\.gitkeep"
if not exist "output\rendered\.gitkeep" type nul > "output\rendered\.gitkeep"

echo [4/6] Cleaning old debug snapshots...
del /q "state\browser-profile\debug-*.html" 2>nul
del /q "state\browser-profile\debug-*.png" 2>nul
del /q "state\instagram-profile\debug-*.html" 2>nul
del /q "state\instagram-profile\debug-*.png" 2>nul

echo [5/6] Preserving saved browser sessions...
echo Douyin and Instagram login profiles are kept.
echo processed_videos.json is also kept.

echo [6/6] Starting fresh run...
python -m douyinauto run
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if "%EXIT_CODE%"=="0" (
    echo Run finished successfully.
) else (
    echo Run finished with error code %EXIT_CODE%.
)

exit /b %EXIT_CODE%
