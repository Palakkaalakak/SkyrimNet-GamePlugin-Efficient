@echo off
setlocal
"%~dp0EfficientPrompts-Tools\runtime\python.exe" -B "%~dp0EfficientPrompts-Tools\setup_multiproxy.py" %*
set "setup_status=%errorlevel%"
pause
exit /b %setup_status%
