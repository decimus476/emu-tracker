# SPDX-License-Identifier: GPL-3.0-or-later
# Build the Windows app.
# Run from the project folder, with Python 3.10+ installed (python.org, or the py launcher):
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# Output: dist\Emu_Tracker-<version>-windows-x64.zip (unzip anywhere, run emutracker.exe)
# Also used by the GitHub Actions workflow (.github/workflows/build.yml).
$ErrorActionPreference = "Stop"
$version = (Select-String -Path src\emutracker\__init__.py -Pattern '^__version__ = "(.+)"').Matches[0].Groups[1].Value

function Invoke-Checked([string]$exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE) { throw "$exe $($arguments -join ' ') failed (exit code $LASTEXITCODE)" }
}

# Find Python 3.10 or newer: "python" on PATH (python.org installer, GitHub Actions), else
# the py launcher.
$python = $null
foreach ($candidate in @(@("python"), @("py", "-3.12"), @("py", "-3"))) {
    $exe = $candidate[0]
    $pre = @($candidate | Select-Object -Skip 1)
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    $ok = & $exe @pre -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
    if ($ok -eq "True") { $python = $candidate; break }
}
if (-not $python) { throw "Python 3.10 or newer was not found - install it from python.org" }
Write-Host "Using Python: $($python -join ' ')"

Invoke-Checked $python[0] (@($python | Select-Object -Skip 1) + @("-m", "venv", "build\venv"))
Invoke-Checked "build\venv\Scripts\python.exe" @("-m", "pip", "install", "--upgrade", "pip")
Invoke-Checked "build\venv\Scripts\pip.exe" @("install", "-r", "packaging\pyinstaller\requirements.txt")
Invoke-Checked "build\venv\Scripts\pyinstaller.exe" @("--noconfirm", "--distpath", "build\dist", "--workpath",
    "build\work", "packaging\pyinstaller\emutracker.spec")

Copy-Item LICENSE build\dist\emutracker\LICENSE.txt
New-Item -ItemType Directory -Force dist | Out-Null
$zip = "dist\Emu_Tracker-$version-windows-x64.zip"
Compress-Archive -Path build\dist\emutracker -DestinationPath $zip -Force
Write-Host "Built $zip"
