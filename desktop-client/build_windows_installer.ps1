<#
.SYNOPSIS
Builds a standalone HeyChatbot.exe for distribution to any Windows 10/11 laptop.
#>
$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

pyinstaller --noconfirm --clean --onefile --windowed --name HeyChatbot `
  --hidden-import=keyring.backends.Windows `
  --hidden-import=pystray._win32 `
  main.py

Write-Host ""
Write-Host "Build complete: $PSScriptRoot\dist\HeyChatbot.exe"
Write-Host "Copy HeyChatbot.exe to any Windows laptop. On first run it opens the Email & Calendar setup UI."
