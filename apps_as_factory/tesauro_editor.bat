@echo off
REM ===========================================================================
REM  Thesaurus editor (local only) - edits data\tesauro.xml in this repo.
REM  Opens http://127.0.0.1:5001 in the browser. Close this window to stop.
REM  Afterwards commit data\tesauro.xml with GitHub Desktop.
REM ===========================================================================
cd /d "%~dp0"
py -3.9 transform\tesauro_editor.py
echo.
echo  Editor stopped (exit code %ERRORLEVEL%).
pause
