@echo off
title Pengunduh Video - JANGAN DITUTUP selama dipakai
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto pasang
set PY=py
%PY% -c "" >nul 2>&1 && goto buat
set PY=python
%PY% -c "" >nul 2>&1 && goto buat
set PY="%LocalAppData%\Programs\Python\Python313\python.exe"
%PY% -c "" >nul 2>&1 && goto buat

echo Python belum ada. Memasang otomatis, mohon tunggu...
winget install -e --id Python.Python.3.13 --scope user --accept-package-agreements --accept-source-agreements
%PY% -c "" >nul 2>&1 && goto buat
echo Pemasangan otomatis gagal. Pasang Python dari halaman yang terbuka,
echo lalu klik dua kali file ini lagi.
start https://www.python.org/downloads/
pause
exit /b

:buat
echo Persiapan pertama kali, butuh internet dan beberapa menit...
%PY% -m venv .venv || goto gagal

:pasang
echo Memeriksa pembaruan...
".venv\Scripts\python.exe" -m pip install -q -U -r requirements.txt
".venv\Scripts\python.exe" -c "import flask, yt_dlp, imageio_ffmpeg" || goto gagal
set "BAT=%~f0"
set "APPDIR=%~dp0"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\UnduhCepat.lnk'); $s.TargetPath=$env:BAT; $s.WorkingDirectory=$env:APPDIR; $s.IconLocation=$env:APPDIR+'ikon.ico'; $s.Save()" || echo Ikon Desktop gagal dibuat.
echo Aplikasi berjalan. Browser akan terbuka sendiri.
".venv\Scripts\python.exe" app.py
pause
exit /b

:gagal
echo Persiapan gagal. Periksa internet, lalu coba lagi.
pause
