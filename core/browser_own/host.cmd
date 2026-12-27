@echo off
rem Coherent Turtle Native Messaging host launcher on Windows (Chrome and Edge start hosts through cmd.exe; see host.py).
rem The toolkit's own Python (it loads lib\win at start); UTF-8 mode as everywhere in the toolkit.
"%~dp0..\..\.tools\python\python.exe" -I -B -X utf8 "%~dp0host.py" %*
