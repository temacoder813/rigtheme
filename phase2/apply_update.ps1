<#
.SYNOPSIS
  Installs the RigTheme update file the owner chose in the app.

.DESCRIPTION
  Windows runs this as itself (task RigTheme-Update, set up by install_rigtheme.ps1); the owner's app only
  puts the file in C:\ProgramData\RigTheme\updates and starts the task. Nothing here trusts that file:

    1. it is copied into a folder only Windows and administrators can write, so what is checked is what is used
    2. the installed program checks it there: the builder's signature, every file against the signed list,
       and that it is later than the last update this PC took. Only then is it unpacked.
    3. the program folder is kept aside, and the installer that came inside the update runs with -Update
       (the owner's settings and themes stay)
    4. if that installer fails, the program folder is put back as it was

  How it went is written to update-result.json in the program folder, where the owner's account can read it
  and cannot change it.

  The waiting file is left where it is (the app clears it away as the owner): this script never deletes or
  writes anything in a folder the owner's account can write.

  -Sandbox is for the bench and the tests: stand-in folders, no permissions, no tasks.

  Exit codes: 0 installed, 1 not installed (update-result.json says why).
#>
param(
    [string]$App = $PSScriptRoot,
    [string]$Data = (Join-Path $env:ProgramData 'RigTheme'),
    [string]$Exe = '',
    [switch]$Sandbox
)
$ErrorActionPreference = 'Stop'
if (-not $Exe) { $Exe = Join-Path $App 'rigtheme.exe' }
$pending = Join-Path $Data 'updates\pending.rtupdate'
$stage = "$App.update"
$resultFile = Join-Path $App 'update-result.json'
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$script:log = New-Object System.Collections.Generic.List[string]
$script:info = $null

function Say($text) { foreach ($line in @($text)) { if ("$line".Trim()) { $script:log.Add("$line") } } }

function Finish([bool]$ok, [string]$why) {
    $r = [ordered]@{
        ok      = $ok
        error   = $why
        when    = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
        version = if ($script:info) { "$($script:info.version)" } else { '' }
        serial  = if ($script:info) { [long]$script:info.serial } else { 0 }
        notes   = if ($script:info) { "$($script:info.notes)" } else { '' }
        log     = @($script:log | Select-Object -Last 40)
    }
    try { [IO.File]::WriteAllText($resultFile, ($r | ConvertTo-Json -Depth 4), (New-Object Text.UTF8Encoding $false)) } catch { }
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
    if ($ok) { exit 0 } else { exit 1 }
}

function Run($file, [string[]]$arguments) {
    # A program's notes on its error stream must not stop this script: judge it by its exit code.
    $ErrorActionPreference = 'Continue'
    $out = & $file @arguments 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Say $out
    return [pscustomobject]@{ Code = $code; Last = (@($out) | Where-Object { "$_".Trim() } | Select-Object -Last 1) }
}

try {
    if (-not (Test-Path -LiteralPath $pending -PathType Leaf)) { Finish $false 'there is no update file waiting' }
    # The folder the file waits in is the owner's to write. This script runs as Windows itself, so it only ever
    # READS there, and never through a link that could point it somewhere else.
    foreach ($p in @($Data, (Join-Path $Data 'updates'), $pending)) {
        if ((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { Finish $false 'the update file is not where it should be' }
    }
    if ((Get-Item -LiteralPath $pending).Length -gt 3GB) { Finish $false 'the update file is too large' }

    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    New-Item -ItemType Directory -Force $stage | Out-Null
    if (-not $Sandbox) {
        # Windows itself and administrators, nobody else: the owner's account can neither change nor read it.
        & icacls $stage /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' /Q | Out-Null
        if ($LASTEXITCODE -ne 0) { Finish $false 'could not protect the working folder' }
    }
    $file = Join-Path $stage 'update.rtupdate'
    Copy-Item -LiteralPath $pending -Destination $file -Force

    $env:RIGTHEME_APP_DIR = $App                       # read by the program only when it runs from source (the bench)
    $env:RIGTHEME_HOME = $Data
    $x = Join-Path $stage 'x'
    $got = Run $Exe @('update', 'unpack', $file, $x, '--newer')
    if ($got.Code -ne 0) { Finish $false ("$($got.Last)" -replace '^error:\s*', '') }
    $script:info = Get-Content -LiteralPath (Join-Path $x 'manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $installer = Join-Path $x 'install_rigtheme.ps1'
    if (-not (Test-Path -LiteralPath $installer)) { Finish $false 'the update has no installer in it' }

    $keep = Join-Path $stage 'previous'
    $hasApp = Test-Path (Join-Path $x 'RigTheme\app\rigthemew.exe')
    if ($hasApp) {
        & robocopy $App $keep /E /XD (Join-Path $App 'OpenRGB') /NFL /NDL /NJH /NJS /NC /NS /NP /R:2 /W:1 | Out-Null
        if ($LASTEXITCODE -ge 8) { Finish $false 'could not keep a copy of the program before changing it' }
    }

    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $installer, '-Source', $x, '-Update')
    if ($Sandbox) { $arguments += @('-AppDir', $App, '-DataDir', $Data, '-NoSystem') }
    $got = Run $ps $arguments
    if ($got.Code -ne 0) {
        if ($hasApp) {
            Say 'the installer failed: putting the program back as it was'
            if (-not $Sandbox) {
                Stop-ScheduledTask -TaskName 'RigTheme' -ErrorAction SilentlyContinue
                Get-Process rigthemew -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
            }
            & robocopy $keep $App /MIR /XD (Join-Path $App 'OpenRGB') /XF release.json update-result.json /NFL /NDL /NJH /NJS /NC /NS /NP /R:2 /W:1 | Out-Null
            if (-not $Sandbox) { Start-ScheduledTask -TaskName 'RigTheme' -ErrorAction SilentlyContinue }
        }
        Finish $false "the update did not install ($($got.Last))"
    }
    Finish $true ''
}
catch {
    Say "$_"
    Finish $false "$_"
}
