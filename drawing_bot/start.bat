@echo off
setlocal
where py >nul 2>nul
if not errorlevel 1 (
    py main.py
    goto :end
)

where python >nul 2>nul
if not errorlevel 1 (
    python main.py
    goto :end
)

echo Python was not found. Install Python 3.10 or later, then run:
echo python -m pip install -r requirements.txt

:end
pause
