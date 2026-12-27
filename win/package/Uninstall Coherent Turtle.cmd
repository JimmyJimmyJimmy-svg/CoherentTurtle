@echo off
rem Removes Coherent Turtle from this PC (setup\turtle_setup.py uninstall: read the top of that file). Your Turtle
rem folder is never deleted unless you type DELETE when asked. --yes (tests): remove, keep the Turtle folder and models.
setlocal
set "TT_DIR=%~dp0"
if "%TT_DIR:~-1%"=="\" set "TT_DIR=%TT_DIR:~0,-1%"
set "TT_PY=%TT_DIR%\kit\.tools\python\python.exe"
set "TT_PAUSE=1"
echo %* | find /i "--yes" >nul && set "TT_PAUSE="
if not exist "%TT_PY%" (
  echo Coherent Turtle's own programs are missing from this folder: %TT_DIR%
  echo Install the test build again ^(Install Coherent Turtle from the zip^), then run Uninstall Coherent Turtle again.
  if defined TT_PAUSE pause
  exit /b 1
)
"%TT_PY%" -I -X utf8 -B "%TT_DIR%\setup\turtle_setup.py" uninstall "%TT_DIR%" %*
set "TT_RC=%ERRORLEVEL%"
rem Not 0: nothing more is removed and the install folder is KEPT (2 cancelled; 1 not the installed copy, e.g. the
rem unzipped download; 3 Turtle's access settings could not all be removed: its toolkit must stay to try again).
if not "%TT_RC%"=="0" (
  if defined TT_PAUSE pause
  exit /b %TT_RC%
)
rem The install folder (this file's own folder) is deleted last: leave it, then remove it on the same line, which
rem cmd has already read (a running batch file cannot otherwise delete its own folder).
cd /d "%TEMP%"
(goto) 2>nul & rmdir /s /q "%TT_DIR%" & (if exist "%TT_DIR%" (echo Some files could not be deleted. Restart Windows, then delete the folder "%TT_DIR%".) else (echo The install folder is deleted.)) & (if "%TT_PAUSE%"=="1" pause)
