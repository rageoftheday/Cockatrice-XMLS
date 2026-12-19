$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
py -3.13 -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
py -3.13 -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name Cockatrice-Universal-Importer --collect-all ijson --collect-all certifi importer.pyw
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
Compress-Archive -Path dist\Cockatrice-Universal-Importer -DestinationPath Cockatrice-Universal-Importer-Windows.zip -Force
Get-FileHash Cockatrice-Universal-Importer-Windows.zip -Algorithm SHA256
