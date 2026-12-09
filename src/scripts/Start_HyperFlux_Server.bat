@echo off
title HyperFlux model server
rem Starts the model chosen in the HyperFlux desktop app, with the same settings, for the terminal app.
rem Keep this window open while you use HyperFlux; closing it stops the model.
cd /d "%~dp0.."

if not exist "python_embed\python.exe" (
    echo Python runtime is missing. Run scripts\setup_assets.ps1 first.
    pause
    exit /b 1
)

python_embed\python.exe -u -m hyperflux.desktop.start_server
if errorlevel 1 pause
