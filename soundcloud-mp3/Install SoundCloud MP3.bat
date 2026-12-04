@echo off
rem SoundCloud MP3 - one-time setup. Double-click this file.
chcp 65001 >nul
title SoundCloud MP3 - Setup
echo.
echo   Setting up SoundCloud MP3. This takes about 3-6 minutes the first time.
echo   Please keep this window open.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath %~dp0 -Recurse | Unblock-File" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" %*
if errorlevel 1 (
  echo.
  echo   Setup did not finish. See the message above.
  pause
  exit /b 1
)
exit /b 0
