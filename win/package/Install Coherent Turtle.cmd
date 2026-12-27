@echo off
rem Coherent Turtle for Windows (test build): installs this copy for you only, no admin. In the zip root, next to the
rem "Coherent Turtle" folder. What it does: setup\turtle_setup.py install (read the top of that file).
setlocal
set "TT_PAYLOAD=%~dp0Coherent Turtle"
set "TT_PY=%TT_PAYLOAD%\kit\.tools\python\python.exe"
if not exist "%TT_PY%" (
  echo The "Coherent Turtle" folder is missing next to this file. Extract the whole zip first
  echo ^(right-click the zip ^> Extract All^), then run "Install Coherent Turtle" from the extracted folder.
  pause
  exit /b 1
)
"%TT_PY%" -I -X utf8 -B "%TT_PAYLOAD%\setup\turtle_setup.py" install "%TT_PAYLOAD%" %*
set "TT_RC=%ERRORLEVEL%"
echo.
if "%TT_RC%"=="0" (echo Done. You can delete the zip and the extracted folder now.) else (echo Coherent Turtle was not installed.)
echo %* | find /i "--yes" >nul || pause
exit /b %TT_RC%
