@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>nul
if errorlevel 1 (
  echo Install uv first: python -m pip install uv
  echo Then double-click this file again. See docs\SETUP.md.
  pause
  exit /b 1
)
uv sync --frozen --no-dev
if errorlevel 1 (
  echo Setup failed. See the error above and docs\SETUP.md.
  pause
  exit /b 1
)
uv run --frozen --no-dev python -X utf8 pinelab_local.py %*
if errorlevel 1 pause
