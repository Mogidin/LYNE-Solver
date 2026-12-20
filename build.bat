@echo off
setlocal
cd /d "%~dp0"
if exist dist rmdir /s /q dist
if not exist .venv\Scripts\pyinstaller.exe (
  echo Missing .venv. Create it with:
  echo   py -3 -m venv .venv
  echo   .venv\Scripts\pip install -r requirements.txt pyinstaller
  exit /b 1
)
.venv\Scripts\pyinstaller.exe --clean --noconfirm LYNE.spec || exit /b 1
echo Built: dist\LYNE Solver.exe
endlocal
