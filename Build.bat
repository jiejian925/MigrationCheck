@echo off
setlocal
cd /d "%~dp0"
set "MIGRATION_BUILD_DIST=dist"
if not "%~1"=="" set "MIGRATION_BUILD_DIST=%~1"
if not exist ".venv\Scripts\python.exe" (
  py -3.13 -m venv .venv
  if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-build.txt
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm --windowed --onedir --name MigrationCheck --distpath "%MIGRATION_BUILD_DIST%" ^
  --add-data "migration_check/templates:migration_check/templates" ^
  --add-data "migration_check/static:migration_check/static" ^
  --add-data "migration_check/samples:migration_check/samples" ^
  --collect-data tzdata --collect-submodules sqlglot.dialects app.py
if errorlevel 1 exit /b 1
echo Build ready at "%MIGRATION_BUILD_DIST%\MigrationCheck\MigrationCheck.exe"
