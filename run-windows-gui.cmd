@echo off
setlocal
where pyw.exe >nul 2>nul
if %errorlevel%==0 (
  start "ppstool" pyw.exe -3 "%~dp0ppstool-windows.pyw"
  exit /b 0
)
where pythonw.exe >nul 2>nul
if %errorlevel%==0 (
  start "ppstool" pythonw.exe "%~dp0ppstool-windows.pyw"
  exit /b 0
)
echo ppstool requires Python 3 with Tkinter.
echo Install Python from https://www.python.org/downloads/windows/ and try again.
pause
exit /b 1
