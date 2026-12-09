@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.13 -m venv .venv
  if errorlevel 1 (
    echo Install 64-bit Python 3.13 with the Windows Python launcher, then run this file again.
    goto :failed
  )
)
".venv\Scripts\python.exe" -c "import hashlib, pathlib, sys; config=pathlib.Path('requirements.txt'); stamp=pathlib.Path('.venv/requirements.sha256'); sys.exit(not (stamp.is_file() and stamp.read_text()==hashlib.sha256(config.read_bytes()).hexdigest()))"
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 (
    echo Could not install dependencies. Verify that the configured Python package index is reachable.
    goto :failed
  )
  ".venv\Scripts\python.exe" -c "import hashlib, pathlib; config=pathlib.Path('requirements.txt'); pathlib.Path('.venv/requirements.sha256').write_text(hashlib.sha256(config.read_bytes()).hexdigest())"
  if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" app.py --browser %*
if errorlevel 1 goto :failed
exit /b 0

:failed
echo Migration Check could not start. Review the messages above.
pause
exit /b 1
