@echo off
cd /d "%~dp0"
title StockX
where py >nul 2>nul && (py -3 run.py %* & goto end)
where python >nul 2>nul && (python run.py %* & goto end)
echo StockX needs Python. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
:end
pause
