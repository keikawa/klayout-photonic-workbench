# SPDX-License-Identifier: MPL-2.0
param([switch]$Check, [switch]$Packaged)
$ErrorActionPreference = 'Stop'
if ($Packaged -and -not $Check) { throw '-Packaged requires -Check.' }
$pwbRoot = $PSScriptRoot
$pwbExe = $env:PWB_KLAYOUT_EXE
if (-not $pwbExe) { $pwbExe = Join-Path $env:APPDATA 'KLayout\klayout_app.exe' }
if (-not (Test-Path -LiteralPath $pwbExe -PathType Leaf)) { throw "KLayout not found: $pwbExe" }
$pwbHome = Join-Path $pwbRoot '.dev\klayout-home'
$pwbPackage = Join-Path $pwbRoot 'package'
if ($Check) {
    $pwbKind = if ($Packaged) { 'packaged' } else { 'source' }
    $pwbHome = Join-Path $pwbRoot ('.dev\checks\' + $pwbKind + '-' + [guid]::NewGuid().ToString('N'))
}
New-Item -ItemType Directory -Path $pwbHome -Force | Out-Null
if ($Packaged) {
    $pwbSalt = Join-Path $pwbHome 'salt'
    New-Item -ItemType Directory -Path $pwbSalt -Force | Out-Null
    $pwbPackage = Join-Path $pwbSalt 'KLayout-Photonic-Workbench'
    # Package source files only: stale bytecode can contain removed recipes.
    $pwbSource = Join-Path $pwbRoot 'package'
    foreach ($pwbFile in Get-ChildItem -LiteralPath $pwbSource -Recurse -File) {
        $pwbRelative = $pwbFile.FullName.Substring($pwbSource.Length + 1)
        if ($pwbRelative -match '(^|[\\/])__pycache__([\\/]|$)' -or $pwbFile.Extension -in @('.pyc', '.pyo')) { continue }
        $pwbTarget = Join-Path $pwbPackage $pwbRelative
        New-Item -ItemType Directory -Path (Split-Path -Parent $pwbTarget) -Force | Out-Null
        Copy-Item -LiteralPath $pwbFile.FullName -Destination $pwbTarget
    }
}
$pwbVariables = @('KLAYOUT_HOME','KLAYOUT_PATH','KLAYOUT_PYTHONPATH','PWB_EXPECT_PACKAGE','PWB_CHECK_REPORT')
$pwbPrevious = @{}
foreach ($pwbName in $pwbVariables) {
    $pwbPrevious[$pwbName] = [Environment]::GetEnvironmentVariable($pwbName,'Process')
}
try {
    $env:KLAYOUT_HOME = $pwbHome
    $env:KLAYOUT_PATH = $pwbHome
    if (-not $Packaged) { $env:KLAYOUT_PATH += ';' + $pwbPackage }
    # A real empty directory prevents inherited PYTHONPATH from injecting project code.
    $pwbEmpty = Join-Path $pwbHome 'empty-pythonpath'
    New-Item -ItemType Directory -Path $pwbEmpty -Force | Out-Null
    $env:KLAYOUT_PYTHONPATH = $pwbEmpty
    if ($Check) {
        $env:PWB_EXPECT_PACKAGE = $pwbPackage
        $env:PWB_CHECK_REPORT = Join-Path $pwbHome 'report.json'
        $pwbTest = Join-Path $pwbRoot 'tests\check_environment.py'
        $pwbArguments = '-z -e -r "' + $pwbTest + '"'
        $pwbProcess = Start-Process -FilePath $pwbExe -ArgumentList $pwbArguments -WorkingDirectory $pwbRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $pwbHome 'stdout.log') -RedirectStandardError (Join-Path $pwbHome 'stderr.log')
        if (-not $pwbProcess.WaitForExit(120000)) {
            Stop-Process -Id $pwbProcess.Id
            throw "Development check timed out. Logs: $pwbHome"
        }
        $pwbProcess.Refresh()
        $pwbErrors = Get-Content -LiteralPath (Join-Path $pwbHome 'stderr.log') -Raw
        if ($pwbErrors -match '(?m)^ERROR:') { throw "KLayout startup/runtime error. Logs: $pwbHome" }
        if ($null -ne $pwbProcess.ExitCode -and $pwbProcess.ExitCode -ne 0) { throw "KLayout exited with code $($pwbProcess.ExitCode). Logs: $pwbHome" }
        if (-not (Test-Path -LiteralPath $env:PWB_CHECK_REPORT)) { throw "No check report. Logs: $pwbHome" }
        $pwbReport = Get-Content -LiteralPath $env:PWB_CHECK_REPORT -Raw | ConvertFrom-Json
        if ($pwbReport.status -ne 'passed') { throw "Check failed: $($pwbReport.error). Logs: $pwbHome" }
        [xml]$pwbConfig = Get-Content -LiteralPath (Join-Path $pwbHome 'klayoutrc') -Raw
        if ($pwbConfig.config.'photonic-workbench-environment-check' -ne 'passed') { throw 'Isolated configuration did not persist.' }
        $pwbRestart = Join-Path $pwbRoot 'tests\check_restart.py'
        $pwbRestartArgs = '-z -e -r "' + $pwbRestart + '" -rd "report_path=' + $env:PWB_CHECK_REPORT + '"'
        $pwbRestartProc = Start-Process -FilePath $pwbExe -ArgumentList $pwbRestartArgs -WorkingDirectory $pwbRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $pwbHome 'restart.stdout.log') -RedirectStandardError (Join-Path $pwbHome 'restart.stderr.log')
        if (-not $pwbRestartProc.WaitForExit(30000)) {
            Stop-Process -Id $pwbRestartProc.Id
            throw "Restart check timed out. Logs: $pwbHome"
        }
        $pwbRestartProc.Refresh()
        $pwbRestartErrors = Get-Content -LiteralPath (Join-Path $pwbHome 'restart.stderr.log') -Raw
        if (($null -ne $pwbRestartProc.ExitCode -and $pwbRestartProc.ExitCode -ne 0) -or $pwbRestartErrors -match '(?m)^ERROR:') { throw "Restart failed. Logs: $pwbHome" }
        $pwbRestartResult = Get-Content -LiteralPath (Join-Path $pwbHome 'restart.json') -Raw | ConvertFrom-Json
        if ($pwbRestartResult.status -ne 'passed') { throw "Restart check failed. Logs: $pwbHome" }
        $pwbReadback = Join-Path $pwbRoot 'tests\check_port_readback.py'
        $pwbReadbackArgs = '-z -e -rx -t -r "' + $pwbReadback + '" -rd "report_path=' + $env:PWB_CHECK_REPORT + '"'
        $pwbReadbackProc = Start-Process -FilePath $pwbExe -ArgumentList $pwbReadbackArgs -WorkingDirectory $pwbRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $pwbHome 'readback.stdout.log') -RedirectStandardError (Join-Path $pwbHome 'readback.stderr.log')
        if (-not $pwbReadbackProc.WaitForExit(30000)) {
            Stop-Process -Id $pwbReadbackProc.Id
            throw "Port readback timed out. Logs: $pwbHome"
        }
        $pwbReadbackProc.Refresh()
        $pwbReadbackErrors = Get-Content -LiteralPath (Join-Path $pwbHome 'readback.stderr.log') -Raw
        if (($null -ne $pwbReadbackProc.ExitCode -and $pwbReadbackProc.ExitCode -ne 0) -or $pwbReadbackErrors -match '(?m)^ERROR:') { throw "Port readback failed. Logs: $pwbHome" }
        $pwbReadbackResult = Get-Content -LiteralPath (Join-Path $pwbHome 'native-port-readback.json') -Raw | ConvertFrom-Json
        if ($pwbReadbackResult.status -ne 'passed') { throw "Port readback failed: $($pwbReadbackResult.error)" }
        Write-Output ([pscustomobject]@{Status="PASS"; Mode=$pwbKind; Report=$env:PWB_CHECK_REPORT})
    } else {
        # Interactive application explicitly launched by the developer.
        Start-Process -FilePath $pwbExe -ArgumentList '-e' -WorkingDirectory $pwbRoot | Out-Null
        Write-Output "Started KLayout Photonic Workbench. Settings: $pwbHome"
    }
} finally {
    foreach ($pwbName in $pwbVariables) {
        [Environment]::SetEnvironmentVariable($pwbName,$pwbPrevious[$pwbName],'Process')
    }
}
