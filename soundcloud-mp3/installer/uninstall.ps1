# Removes SoundCloud MP3 (app, shortcuts and build files). Your downloaded MP3s are not touched.
$ErrorActionPreference = 'SilentlyContinue'
$AppName = 'SoundCloud MP3'
Get-Process -Name $AppName | Stop-Process -Force
Start-Sleep -Milliseconds 500
foreach ($dir in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) {
    Remove-Item -Force (Join-Path $dir "$AppName.lnk")
}
Remove-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA 'SoundCloudMP3-build')
Remove-Item -Recurse -Force (Join-Path $env:LOCALAPPDATA 'Programs\SoundCloud MP3')
Write-Host 'SoundCloud MP3 has been removed.'
