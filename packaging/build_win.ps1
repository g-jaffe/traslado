# Build Traslado for Windows and its installer. Run in PowerShell on a Windows PC, from the project folder:
#
#     .\packaging\build_win.ps1
#
# If PowerShell refuses to run scripts:  powershell -ExecutionPolicy Bypass -File .\packaging\build_win.ps1
#
# It needs Python 3.10 or newer and an internet connection. For the installer it needs Inno Setup 6
# (winget install JRSoftware.InnoSetup); without it the result is a .zip of the program folder instead.
#
# Options:
#     -Python py            the Python to build with
#     -Backend vulkan       which llama.cpp build to ship: vulkan (default: NVIDIA, AMD and Intel graphics),
#                           cuda (NVIDIA only, faster there, several hundred MB bigger) or cpu
#     -LlamaTag b1234       a specific llama.cpp release instead of the newest
#
# Result: packaging\dist\Traslado-<version>-win-x64-Setup.exe
# The program is not signed, so Windows shows "Windows protected your PC" the first time: More info > Run anyway.
param(
  [string]$Python = "python",
  [ValidateSet("vulkan", "cuda", "cpu")][string]$Backend = "vulkan",
  [string]$LlamaTag = ""
)
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"        # the checks print characters a Windows console's default code page does not have
Set-Location (Join-Path $PSScriptRoot "..")

function Run {
  # Run a program and stop the build if it fails. Deliberately a plain function with no declared parameters:
  # everything after the program's name is handed on untouched. (With declared parameters PowerShell tried to
  # read pip's "-r" as one of the function's own, and the build stopped.)
  $Exe = $args[0]
  $Rest = @($args | Select-Object -Skip 1)
  & $Exe @Rest
  if ($LASTEXITCODE -ne 0) { throw "$Exe $($Rest -join ' ') failed (exit $LASTEXITCODE)" }
}

$Version = (& $Python -c "import app; print(app.__version__)").Trim()
if ($LASTEXITCODE -ne 0 -or -not $Version) { throw "Could not run $Python. Install Python 3.10 or newer, or pass -Python." }
$B = "packaging\build"
$Dist = "packaging\dist"
$App = "$Dist\win-x64\Traslado"
Write-Host "== Traslado $Version for Windows (x64, llama.cpp $Backend), built with $(& $Python --version)"

Write-Host "== 1/6  Python environment"
$Venv = "$B\venv-win"
if (-not (Test-Path "$Venv\Scripts\python.exe")) { Run $Python -m venv $Venv }
$Py = "$Venv\Scripts\python.exe"
Run $Py -m pip install --quiet --upgrade pip
Run $Py -m pip install --quiet -r requirements.txt "pyinstaller>=6.6"

Write-Host "== 2/6  Checks (no model needed)"
Run $Py tests\test_core.py

Write-Host "== 3/6  llama.cpp ($Backend)"
$Fetch = @("packaging\fetch_llama.py", "--os", "win", "--arch", "x64", "--backend", $Backend)
if ($LlamaTag) { $Fetch += @("--tag", $LlamaTag) }
$Had = if (Test-Path "$B\llama\win-x64\VERSION") { Get-Content "$B\llama\win-x64\VERSION" -Raw } else { "" }
if ($Had -and ($Had -notmatch "win-$Backend-")) { $Fetch += "--force" }      # another backend was fetched before
Run $Py @Fetch

Write-Host "== 4/6  Icon and program folder"
Run $Py packaging\make_icon.py
if (Test-Path "$Dist\win-x64") { Remove-Item -Recurse -Force "$Dist\win-x64" }
Run $Py packaging\collect_licenses.py      # the licences of everything bundled go inside the program
Run $Py -m PyInstaller packaging\Traslado.spec --noconfirm --distpath "$Dist\win-x64" --workpath "$B\work-win" --log-level WARN

Write-Host "== 5/6  Add llama.cpp and check"
New-Item -ItemType Directory -Force "$App\llama" | Out-Null
Copy-Item -Recurse -Force "$B\llama\win-x64\*" "$App\llama\"
# a windowed program gives PowerShell no exit code unless it is waited for
$env:TRASLADO_SELFCHECK_LOG = Join-Path (Resolve-Path $B) "selfcheck-error.txt"
if (Test-Path $env:TRASLADO_SELFCHECK_LOG) { Remove-Item -Force $env:TRASLADO_SELFCHECK_LOG }
$Check = Start-Process -FilePath "$App\Traslado.exe" -ArgumentList "--selfcheck" -Wait -PassThru
if ($Check.ExitCode -ne 0) {
  if (Test-Path $env:TRASLADO_SELFCHECK_LOG) { Get-Content $env:TRASLADO_SELFCHECK_LOG | Write-Host }
  throw "The built program failed its self-check (exit $($Check.ExitCode))."
}

Write-Host "== 6/6  Installer"
$Iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $Iscc) { $Cmd = Get-Command iscc -ErrorAction SilentlyContinue; if ($Cmd) { $Iscc = $Cmd.Source } }
if ($Iscc) {
  Run $Iscc "/Qp" "/DAppVersion=$Version" "packaging\Traslado.iss"
  $Out = "$Dist\Traslado-$Version-win-x64-Setup.exe"
} else {
  $Out = "$Dist\Traslado-$Version-win-x64.zip"
  if (Test-Path $Out) { Remove-Item -Force $Out }
  Compress-Archive -Path $App -DestinationPath $Out
  Write-Host "   (Inno Setup 6 was not found, so this is a .zip of the program folder, not an installer."
  Write-Host "    winget install JRSoftware.InnoSetup   then run this again for the Setup.exe)"
}
Write-Host ""
Write-Host ("Built: {0}  ({1:N0} MB)" -f $Out, ((Get-Item $Out).Length / 1MB))
Write-Host "Program folder: $App"
