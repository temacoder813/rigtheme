<#
.SYNOPSIS
  Builds the folder that goes onto a customer PC (or into the install image).

.DESCRIPTION
  Output: dist\payload\
    install_rigtheme.ps1, reset_hook.cmd, ResetConfig.xml
    RigTheme\app\    the standalone program (no Python needed on the PC)
    RigTheme\data\   themes, the chosen active theme, optional build profile, ffmpeg

  The customer PC never contacts the theme library: everything it needs is in
  this folder.

.EXAMPLE
  .\phase2\build_payload.ps1 -Theme glacier-frost
  .\phase2\build_payload.ps1 -Theme sakura-drift -AllThemes -BuildProfile C:\ProgramData\RigTheme\build.json
  .\phase2\build_payload.ps1 -Theme dragon-oath -AllThemes -OpenRgbFolder vendor\OpenRGB `
      -BuildProfile deploy\builds\cougar-cfv235-asrock-b860.json -State deploy\builds\cougar-cfv235-asrock-b860.state.json

  For the Windows image, which serves every PC type: no -BuildProfile, and -Builds instead. The installer then
  picks the light map (and owner settings) whose "match" fits the PC it runs on:
  .\phase2\build_payload.ps1 -Theme dragon-oath -AllThemes -OpenRgbFolder vendor\OpenRGB -Builds deploy\builds
#>
param(
    [Parameter(Mandatory)] [string]$Theme,          # the theme the customer sees first
    [string[]]$ExtraThemes = @(),                   # more themes offered in the picker
    [switch]$AllThemes,                             # include every starter theme
    [string]$BuildProfile = '',                     # build.json from the bench (which lights are fans, cables, bars)
    [string]$State = '',                            # owner settings to ship (rotation, weather, brightness)
    [string]$Builds = '',                           # folder of build profiles; the installer picks one per PC by its "match"
    [string]$Ffmpeg = 'C:\Claudes\gaming-pc-image\QaTools\ffmpeg.exe',
    [string]$OpenRgbFolder = '',                    # optional: a portable OpenRGB folder to ship
    [switch]$SkipCompile                            # reuse dist\RigThemeApp from an earlier run
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$py = Join-Path $repo '.venv\Scripts\python.exe'
$dist = Join-Path $repo 'dist'
$payload = Join-Path $dist 'payload'

if (-not $SkipCompile) {
    # PyInstaller reports progress on the error stream. Under 'Stop' Windows PowerShell 5.1 would
    # treat that as a failure, so judge these two commands by their exit code instead.
    $ErrorActionPreference = 'Continue'
    & $py -m pip install --quiet --disable-pip-version-check pyinstaller
    & $py -m PyInstaller (Join-Path $PSScriptRoot 'rigtheme.spec') --noconfirm --distpath $dist --workpath (Join-Path $repo 'build') --log-level ERROR
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "PyInstaller failed (exit $code)" }
}
$appSrc = Join-Path $dist 'RigThemeApp'
if (-not (Test-Path (Join-Path $appSrc 'rigthemew.exe'))) { throw "standalone program not found in $appSrc" }

if (Test-Path $payload) { Remove-Item $payload -Recurse -Force }
$app = Join-Path $payload 'RigTheme\app'
$data = Join-Path $payload 'RigTheme\data'
New-Item -ItemType Directory -Force $app, (Join-Path $data 'themes'), (Join-Path $data 'bin') | Out-Null
Copy-Item (Join-Path $appSrc '*') $app -Recurse -Force
# The regression check goes onto every PC, next to the program: C:\Program Files\RigTheme\bench_check.ps1
Copy-Item (Join-Path $repo 'tools\bench_check.ps1') $app -Force
# So does the script that installs an update file later on (the installer sets up the task that runs it).
Copy-Item (Join-Path $PSScriptRoot 'apply_update.ps1') $app -Force
# When this payload was made. A PC built from it refuses any update file made before this moment, so an old
# update cannot put an older program back on a newer PC.
$builtAt = (Get-Date).ToUniversalTime()
[IO.File]::WriteAllText((Join-Path $app 'built.json'),
    ([ordered]@{ serial = [long]$builtAt.ToString('yyyyMMddHHmmss'); made = $builtAt.ToString('yyyy-MM-dd') } | ConvertTo-Json),
    (New-Object Text.UTF8Encoding $false))

# Themes come from this PC's RigTheme folder first (your edited ones), then the starter set.
$themeHome = if ($env:RIGTHEME_HOME) { $env:RIGTHEME_HOME } else { Join-Path $env:ProgramData 'RigTheme' }
$ids = @($Theme) + $ExtraThemes
if ($AllThemes) { $ids += (Get-ChildItem (Join-Path $repo 'themes') -Directory).Name }
$ids = $ids | Select-Object -Unique
foreach ($id in $ids) {
    $src = @((Join-Path $themeHome "themes\$id"), (Join-Path $repo "themes\$id")) |
        Where-Object { Test-Path (Join-Path $_ 'theme.json') } | Select-Object -First 1
    if (-not $src) { throw "theme '$id' not found (installed themes or the starter set)" }
    & $py -m rigtheme validate $src | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "theme '$id' is not valid" }
    Copy-Item $src (Join-Path $data "themes\$id") -Recurse -Force
}
$st = [ordered]@{}
if ($State) { (Get-Content $State -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $st[$_.Name] = $_.Value } }
$st['active_theme'] = $Theme
$st | ConvertTo-Json -Depth 8 | Out-File (Join-Path $data 'state.json') -Encoding ascii
# A customer PC has no theme library to reach, so the shipped settings name none.
@{ hub_url = ''; hub_token = '' } | ConvertTo-Json | Out-File (Join-Path $data 'config.json') -Encoding ascii
if ($BuildProfile) {
    Get-Content $BuildProfile -Raw | ConvertFrom-Json | Out-Null      # a broken profile stops the build here
    Copy-Item $BuildProfile (Join-Path $data 'build.json') -Force
}
if (Test-Path $Ffmpeg) { Copy-Item $Ffmpeg (Join-Path $data 'bin\ffmpeg.exe') -Force }
else { Write-Warning "ffmpeg not found at ${Ffmpeg}: video-file themes will not play (generated themes still work)" }
if ($OpenRgbFolder) {
    if (-not (Test-Path (Join-Path $OpenRgbFolder 'OpenRGB.exe'))) { throw "no OpenRGB.exe in $OpenRgbFolder" }
    Copy-Item $OpenRgbFolder (Join-Path $payload 'RigTheme\OpenRGB') -Recurse -Force
    # A fresh Windows has no Visual C++ runtime, and OpenRGB will not start without it: ship it in the folder.
    $missing = @('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll') | Where-Object { -not (Test-Path (Join-Path $OpenRgbFolder $_)) }
    if ($missing) { Write-Warning "OpenRGB folder lacks $($missing -join ', '): it will not start on a fresh Windows" }
}
if ($Builds) {
    $bd = Join-Path $payload 'RigTheme\builds'
    New-Item -ItemType Directory -Force $bd | Out-Null
    foreach ($f in Get-ChildItem $Builds -Filter *.json) {
        $j = Get-Content $f.FullName -Raw | ConvertFrom-Json          # a broken profile stops the build here
        if ($f.Name -notlike '*.state.json' -and -not ($j.match.board -or $j.match.maker)) { throw "$($f.Name) has neither match.board nor match.maker, so no PC would ever get it" }
        Copy-Item $f.FullName $bd -Force
    }
}
Copy-Item (Join-Path $PSScriptRoot 'install_rigtheme.ps1'), (Join-Path $PSScriptRoot 'reset_hook.cmd'),
          (Join-Path $PSScriptRoot 'ResetConfig.xml'), (Join-Path $PSScriptRoot 'retired_themes.json') $payload -Force
# None of these programs is signed. The list lets whoever ships the payload (the Windows image build) check that
# every program in it is the one built here.
$lines = foreach ($f in Get-ChildItem $payload -Recurse -Filter *.exe | Sort-Object FullName) {
    '{0}  {1}' -f (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash, $f.FullName.Substring($payload.Length + 1)
}
[IO.File]::WriteAllLines((Join-Path $payload 'programs.sha256'), [string[]]$lines, (New-Object Text.ASCIIEncoding))

$size = [math]::Round(((Get-ChildItem $payload -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "payload ready: $payload  ($size MB, active theme $Theme, $($ids.Count) theme(s), light map: $([bool]$BuildProfile), OpenRGB: $([bool]$OpenRgbFolder))"
exit 0
