@echo off
rem The tester's machine report (organism machine report): saved on the Desktop as "Coherent Turtle machine
rem report.txt" and opened in Notepad. It holds no names, file names or serial numbers. setup\turtle_setup.py report.
setlocal
set "TT_DIR=%~dp0"
if "%TT_DIR:~-1%"=="\" set "TT_DIR=%TT_DIR:~0,-1%"
echo Making the machine report (this takes up to a few minutes)...
"%TT_DIR%\kit\.tools\python\python.exe" -I -X utf8 -B "%TT_DIR%\setup\turtle_setup.py" report "%TT_DIR%"
pause
