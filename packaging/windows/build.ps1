# Build the Windows app (UNTESTED until it runs on Windows / GitHub Actions).
# Run from the project folder, with Python 3.12 from python.org installed:
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Output: dist\Emu_Tracker-<version>-windows-x64.zip (unzip anywhere, run emu-tracker.exe)
$ErrorActionPreference = "Stop"
$version = (Select-String -Path emu_gui.py -Pattern '^__version__ = "(.+)"').Matches[0].Groups[1].Value
py -3.12 -m venv build\venv
build\venv\Scripts\python -m pip install --upgrade pip
build\venv\Scripts\pip install -r packaging\pyinstaller\requirements.txt
build\venv\Scripts\pyinstaller --noconfirm --distpath build\dist --workpath build\work packaging\pyinstaller\emu-tracker.spec
Copy-Item LICENSE build\dist\emu-tracker\LICENSE.txt
New-Item -ItemType Directory -Force dist | Out-Null
Compress-Archive -Path build\dist\emu-tracker -DestinationPath "dist\Emu_Tracker-$version-windows-x64.zip" -Force
Write-Host "Built dist\Emu_Tracker-$version-windows-x64.zip"
