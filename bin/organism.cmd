@echo off
rem organism for Windows: the toolkit's own Python runs bin\organism.py (its command table is read from bin\organism).
"%~dp0..\.tools\python\python.exe" -B "%~dp0organism.py" %*
exit /b %ERRORLEVEL%
