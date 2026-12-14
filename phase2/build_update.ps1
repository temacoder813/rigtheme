<#
.SYNOPSIS
  Makes an update file for PCs that are already with their owners.

.DESCRIPTION
  Output: dist\updates\RigTheme-update-<version>-<serial>.rtupdate

  Send that file to the owner (email, a link, a USB stick). They double-click it, or press the update button
  in RigTheme and choose it, and RigTheme installs it. Their settings and their own themes stay.

  It also refreshes dist\updates\site: the same file plus feed.json, a few signed lines naming it. With
  -Upload both go up as a new release of the GitHub repository, which is where PCs look
  (https://github.com/temacoder813/rigtheme/releases/latest/download/feed.json, built into the program), and
  every PC that looks online offers the update to its owner within a day. Without -Upload nothing leaves this PC.

  The file is signed with your key (%USERPROFILE%\.rigtheme\update-signing-key.json, made once with
  "python -m rigtheme update key"). A PC installs only files signed with it. Keep a copy of that key
  somewhere safe and never send it to anyone.

  By default the file carries the program, built fresh from this folder. Add themes and light maps as needed,
  or leave the program out for a small file.

.EXAMPLE
  .\phase2\build_update.ps1 -Notes "Fixes the lights staying off after sleep"
  .\phase2\build_update.ps1 -Notes "Fixes the lights staying off after sleep" -Upload      # and publish it
  .\phase2\build_update.ps1 -NoApp -Themes ufo-city, hyperspace -Notes "Two reworked themes"
  .\phase2\build_update.ps1 -NoApp -LightMaps deploy\builds -Notes "Corrects the fan order on the B860 board"
#>
param(
    [string]$Notes = '',                 # one or two lines the owner reads before installing
    [switch]$NoApp,                      # leave the program out
    [string[]]$Themes = @(),             # themes to add or replace on the PC
    [switch]$AllThemes,                  # every starter theme
    [string]$LightMaps = '',             # folder of build profiles; each PC takes the one whose "match" fits it
    [switch]$SkipCompile,                # reuse dist\RigThemeApp from an earlier run (it must be this version)
    [string]$Out = '',                   # default: dist\updates\RigTheme-update-<version>-<serial>.rtupdate
    [switch]$NoSite,                     # do not refresh dist\updates\site (the folder that goes on the website)
    [switch]$Upload,                     # publish it: a new release on GitHub, which is where PCs look
    [string]$Repo = 'temacoder813/rigtheme'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$py = Join-Path $repo '.venv\Scripts\python.exe'
$dist = Join-Path $repo 'dist'

if (-not $NoApp -and -not $SkipCompile) {
    # PyInstaller reports progress on the error stream; judge it by its exit code (see build_payload.ps1).
    $ErrorActionPreference = 'Continue'
    & $py -m pip install --quiet --disable-pip-version-check pyinstaller
    & $py -m PyInstaller (Join-Path $PSScriptRoot 'rigtheme.spec') --noconfirm --distpath $dist --workpath (Join-Path $repo 'build') --log-level ERROR
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "PyInstaller failed (exit $code)" }
}

$arguments = @('-m', 'rigtheme', 'update', 'pack', '--notes', $Notes)
if ($NoApp) { $arguments += '--no-app' } else { $arguments += @('--app', (Join-Path $dist 'RigThemeApp')) }
if ($AllThemes) { $arguments += '--all-themes' } elseif ($Themes) { $arguments += @('--themes') + $Themes }
if ($LightMaps) { $arguments += @('--light-maps', (Resolve-Path $LightMaps).Path) }
if ($Out) { $arguments += @('--out', $Out) }
# The folder for the website: this update file and feed.json naming it. Nothing is uploaded from here; PCs
# that look online see the update once the folder's contents are at the address set with "rigtheme update host".
if (-not $NoSite) { $arguments += @('--site', (Join-Path $dist 'updates\site')) }
Push-Location $repo
try {
    & $py @arguments
    if ($LASTEXITCODE -ne 0) { throw "the update file was not made (exit $LASTEXITCODE)" }
}
finally { Pop-Location }

# -Upload: PCs ask https://github.com/<repo>/releases/latest/download/feed.json, so the newest release is the
# update on offer. The release appears only once both files are up. Needs the GitHub command line (gh), signed in.
if ($Upload) {
    if ($NoSite) { throw '-Upload needs the website folder: leave -NoSite out' }
    $site = Join-Path $dist 'updates\site'
    $feed = (Get-Content (Join-Path $site 'feed.json') -Raw | ConvertFrom-Json).signed | ConvertFrom-Json
    $text = if ($Notes) { $Notes } else { 'RigTheme update.' }
    & gh release create "update-$($feed.serial)" (Join-Path $site $feed.file) (Join-Path $site 'feed.json') --repo $Repo `
        --title "RigTheme $($feed.version) update, $($feed.made)" --notes $text
    if ($LASTEXITCODE -ne 0) { throw "the release was not published (gh exit $LASTEXITCODE)" }
    Write-Host "published: PCs that look online offer this update to their owners within a day"
}
exit 0
