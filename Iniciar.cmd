@echo off
cd /d "%~dp0"
if exist "dados\paperclip-token.txt" set /p CORTE_PAPERCLIP_TOKEN=<"dados\paperclip-token.txt"
where py >nul 2>nul
if errorlevel 1 goto python
py -3 server.py --open
goto end
:python
python server.py --open
:end
if errorlevel 1 pause

