<#
.SYNOPSIS
  Installs RigTheme on this PC from the payload folder this script sits in.
  Run elevated. Safe to run again: it replaces the earlier install.

.DESCRIPTION
  - program  -> C:\Program Files\RigTheme
  - themes and settings -> C:\ProgramData\RigTheme (users may change the active theme)
  - a logon task starts the agent with no window
  - Start menu shortcut "RigTheme - Change theme"
  - if the payload carries OpenRGB, a logon task starts its lighting server
  - unless -NoRecovery: a copy goes to C:\Recovery\OEM so "Reset this PC" can put it back
    (the reset path is written to Microsoft's documented hooks and is NOT yet tested)
  - -OnlyWithScreen: for an install image that serves every PC. Installs nothing and exits with 2 when this PC has
    no screen RigTheme can drive, unless a light map made for PCs without a screen fits it ("screen": "none"), in
    which case RigTheme runs the lights only.
  - if the payload carries RigTheme\builds, the light map whose "match" fits this PC is used. "match" may hold
    "board" (part of the board's name), "maker" (part of the board maker's name) and "screen" (a screen's USB id,
    or "none" for PCs without a screen).
  - -LightsOnlyWithMap: for an install image. On a board nobody has mapped yet RigTheme runs the screen only and
    the lighting server is not installed, so the board maker's own RGB program can have the lights.

  - -Update: for a PC already with its owner (apply_update.ps1 runs it from an update file). $Source may then
    hold only some of the parts. The program is replaced if a new one came. Themes that came are added or
    replaced, except that a theme the owner changed keeps their version (the new one becomes what "back to
    original" gives) and a theme the owner made is left alone. A light map is replaced only when one that
    fits this PC came. The owner's settings, their own themes and the lighting server are not touched.
  - a task (RigTheme-Update) that installs update files, and the .rtupdate file type that opens them in RigTheme.
  - -AutoLights: on a PC with no light map made for it, find out what lights it has. The lighting server in
    the payload is started for a minute and asked (rigtheme.exe hardware). If it finds lights inside the case
    (motherboard, memory, graphics card, cooler, hubs), RigTheme is installed to run them as found, with or
    without a screen; if it finds none, the lights are left to the board maker's program as before. Without
    this switch nothing changes for PCs that have no light map.
  - -AppDir, -DataDir, -NoSystem: for the bench and the tests only. -NoSystem copies files and does nothing to
    Windows (no tasks, shortcuts, permissions, registry, recovery copy, and no program is stopped or started).
  - -RepairPermissions: does only one thing: everything in the data folder takes that folder's permissions again,
    so the owner's app can change it. For a PC that had files put into its data folder by hand (over SSH, say).
    Every install and every update does this too.

  Exit codes: 0 installed, 2 no screen and no lights-only map (with -OnlyWithScreen), anything else failed.
#>
param([string]$Source = $PSScriptRoot, [switch]$NoRecovery, [switch]$OnlyWithScreen, [switch]$LightsOnlyWithMap, [switch]$AutoLights,
      [switch]$Update, [string]$AppDir = 'C:\Program Files\RigTheme', [string]$DataDir = (Join-Path $env:ProgramData 'RigTheme'),
      [switch]$NoSystem, [switch]$RepairPermissions)
$ErrorActionPreference = 'Stop'
$app = $AppDir
$data = $DataDir

function Repair-DataPermissions([string]$root) {
    # BUILTIN\Users (S-1-5-32-545) may modify RigTheme's data folder: the owner's app saves themes and settings there
    # as the owner. Everything in it takes the folder's permissions, as a fresh copy does. A file or folder MOVED in
    # from elsewhere on the drive keeps the permissions it had there; one moved in from a staging folder in
    # ProgramData can be read by the owner but not changed (the Trofeo, 2026-12-21: "i get an error when trying to
    # save a theme"). So each one is set to inherit again. One folder at a time and never through a link: the
    # folder is the owner's to write, and this runs as Windows itself.
    # A file with more than one name on disk (a hard link) is left alone: its other name can be anywhere on the
    # drive, a Windows file among them, and giving it this folder's permissions would let any user change that
    # file (security review 2026-12-21, fixed 2026-12-22 for 0.3.1). Each file is held open while it is checked
    # and reset, so nobody can swap it for such a link in between. Only what does not inherit already is reset.
    $users = New-Object Security.Principal.SecurityIdentifier 'S-1-5-32-545'
    $rootAcl = Get-Acl -LiteralPath $root
    $has = @($rootAcl.Access | Where-Object { -not $_.IsInherited -and $_.AccessControlType -eq 'Allow' -and
        $_.IdentityReference.Translate([Security.Principal.SecurityIdentifier]) -eq $users -and
        ($_.FileSystemRights -band [Security.AccessControl.FileSystemRights]::Modify) -eq [Security.AccessControl.FileSystemRights]::Modify -and
        $_.InheritanceFlags -eq ([Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit') })
    if (-not $has) { & icacls $root /grant '*S-1-5-32-545:(OI)(CI)M' /Q | Out-Null }
    if (-not ('RigThemeLinks' -as [type])) {
        Add-Type -TypeDefinition @'
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class RigThemeLinks {
    [StructLayout(LayoutKind.Sequential)]
    struct Info { public uint Attr, C1, C2, A1, A2, W1, W2, Vol, SizeHi, SizeLo, Links, IdxHi, IdxLo; }
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle h, out Info i);
    // How many names the open file has on disk; 0 when it cannot be told.
    public static uint Names(FileStream f) { Info i; return GetFileInformationByHandle(f.SafeFileHandle, out i) ? i.Links : 0; }
}
'@
    }
    $skipped = 0
    $todo = New-Object System.Collections.Generic.Queue[string]
    $todo.Enqueue($root)
    while ($todo.Count) {
        $dir = $todo.Dequeue()
        foreach ($i in @(Get-ChildItem -LiteralPath $dir -Force -ErrorAction SilentlyContinue)) {
            $link = [bool]($i.Attributes -band [IO.FileAttributes]::ReparsePoint)
            if ($i.PSIsContainer -and -not $link) { $todo.Enqueue($i.FullName) }
            try {
                $acl = Get-Acl -LiteralPath $i.FullName
                if (-not $acl.AreAccessRulesProtected -and -not @($acl.Access | Where-Object { -not $_.IsInherited })) { continue }
            } catch { }                                  # unreadable: checked and reset below like any other
            if ($i.PSIsContainer -or $link) {
                # /L: a link has its own permissions reset, never those of what it points at.
                & icacls $i.FullName /reset /L /C /Q | Out-Null
                continue
            }
            $held = $null
            try {
                $held = [IO.File]::Open($i.FullName, 'Open', 'Read', 'Read')     # no one may move or replace it now
                if ([RigThemeLinks]::Names($held) -eq 1) { & icacls $i.FullName /reset /L /C /Q | Out-Null }
                else { $skipped++ }
            } catch { $skipped++ }                       # in use or unreadable: left as it is, tried at the next update
            finally { if ($held) { $held.Dispose() } }
        }
    }
    if ($skipped) { Write-Warning "permissions: $skipped file(s) left as they were (in use, or with more than one name on disk)" }
}
if ($RepairPermissions) {
    if (-not (Test-Path -LiteralPath $data -PathType Container)) { throw "no RigTheme data folder at $data" }
    if ((Get-Item -LiteralPath $data -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "$data is a link to somewhere else; left alone" }
    Repair-DataPermissions $data
    Write-Host "permissions: everything in $data takes its permissions again"
    exit 0
}

$src = Join-Path $Source 'RigTheme'
$hasApp = Test-Path (Join-Path $src 'app\rigthemew.exe')
if (-not $Update -and -not $hasApp) { throw "no RigTheme payload in $Source" }
if ($Update -and -not $hasApp -and -not $NoSystem -and -not (Test-Path (Join-Path $app 'rigthemew.exe'))) { throw 'RigTheme is not installed on this PC, so there is nothing to update' }

function Copy-Tree($from, $to, [switch]$Mirror) {
    # /A-:R: files that came off an ISO or DVD are marked read-only, and RigTheme could never save its settings.
    $flags = @('/E', '/A-:R', '/NFL', '/NDL', '/NJH', '/NJS', '/NC', '/NS', '/NP', '/R:2', '/W:1')
    if ($Mirror) { $flags += '/MIR' }
    & robocopy $from $to @flags | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copy $from -> $to failed (robocopy exit $LASTEXITCODE)" }
}

# Which screens does this PC have? Asked of the program in the payload, so nothing is installed yet.
$probe = if ($hasApp) { Join-Path $src 'app\rigtheme.exe' } else { Join-Path $app 'rigtheme.exe' }
$screens = @()
if (Test-Path $probe) {
    $ErrorActionPreference = 'Continue'
    $screens = @(& $probe detect 2>$null | Where-Object { "$_" -match '\(driver \w+\)' })
    $ErrorActionPreference = 'Stop'
}
foreach ($s in $screens) { Write-Host "screen: $s" }

# The light map (and owner settings) for this PC: one payload serves several PC types.
$bb = Get-CimInstance Win32_BaseBoard
$board = "$($bb.Product)".Trim()
$maker = "$($bb.Manufacturer)".Trim()
$builds = Join-Path $src 'builds'
$picked = $null
if (Test-Path $builds) {
    foreach ($f in Get-ChildItem $builds -Filter *.json | Where-Object { $_.Name -notlike '*.state.json' } | Sort-Object Name) {
        $m = (Get-Content $f.FullName -Raw | ConvertFrom-Json).match
        if (-not $m -or -not ($m.board -or $m.maker)) { continue }
        if ($m.board -and $board -notmatch [regex]::Escape("$($m.board)")) { continue }
        if ($m.maker -and $maker -notmatch [regex]::Escape("$($m.maker)")) { continue }
        if ("$($m.screen)" -eq 'none') { if ($screens) { continue } }
        elseif ($m.screen -and -not ($screens | Where-Object { "$_" -match [regex]::Escape("$($m.screen)") })) { continue }
        $picked = $f
        break
    }
}
# -AutoLights, on a PC no light map was made for: what lights does it have? The lighting server in the payload
# is started just to be asked, and stopped again; nothing is installed yet and no light is changed.
$foundLights = @()
$orgbExe = Join-Path $src 'OpenRGB\OpenRGB.exe'
if ($AutoLights -and -not $picked -and -not $Update -and -not $NoSystem -and $hasApp -and (Test-Path $orgbExe)) {
    $asker = $null
    if (-not (Get-NetTCPConnection -LocalPort 6742 -State Listen -ErrorAction SilentlyContinue)) {
        $asker = Start-Process $orgbExe -ArgumentList '--server' -WorkingDirectory (Split-Path $orgbExe) -WindowStyle Hidden -PassThru
    }
    try {
        $ErrorActionPreference = 'Continue'
        $answer = & $probe hardware --json --wait 75 2>$null | Out-String
        $ErrorActionPreference = 'Stop'
        $foundLights = @(($answer | ConvertFrom-Json).lights.devices | Where-Object { $_.inside } | ForEach-Object { "$($_.device) ($($_.kind))" })
    }
    catch { $ErrorActionPreference = 'Stop'; Write-Warning "could not ask what lights this PC has ($_)" }
    finally { if ($asker) { Stop-Process -Id $asker.Id -Force -ErrorAction SilentlyContinue } }
    if ($foundLights) { foreach ($l in $foundLights) { Write-Host "lights found: $l" } }
    else { Write-Host 'lights found: none' }
}
if ($OnlyWithScreen -and -not $Update -and -not $screens -and -not $picked -and -not $foundLights) {
    Write-Host 'No RigTheme screen on this PC. Nothing was installed.'
    exit 2
}
if (-not $screens -and -not $Update) { Write-Host "mode: lights only (no screen; $maker $board)" }

# ==== CPU temperature helper (added 2026-12-21), part 1 of 2 ========================================================
# Stop the helper (rigtheme-temp.exe, running as Windows itself) before the program folder is replaced: while it
# runs, its files and the Python library it shares with RigTheme are in use and the copy below would fail.
if (-not $NoSystem) {
    Stop-ScheduledTask -TaskName 'RigTheme-Temp' -ErrorAction SilentlyContinue
    Get-Process rigtheme-temp -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}
# ==== end CPU temperature helper, part 1 ============================================================================

# Stop an earlier copy so its files can be replaced.
if (-not $NoSystem) {
    Stop-ScheduledTask -TaskName 'RigTheme' -ErrorAction SilentlyContinue
    Get-Process rigthemew -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}
$orgb = Join-Path $src 'OpenRGB'
$hasOrgb = (Test-Path (Join-Path $orgb 'OpenRGB.exe')) -and -not $NoSystem
if ($hasOrgb) {
    Stop-ScheduledTask -TaskName 'RigTheme-OpenRGB' -ErrorAction SilentlyContinue
    Get-Process OpenRGB -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$app\*" } | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
}

# The app folder is mirrored, so the lighting server inside it is left out here and copied on its own below.
# release.json and update-result.json are this PC's own record of its updates: they are not in any payload and stay.
if ($hasApp) {
    $stay = @('release.json', 'update-result.json')
    # An update brings no lighting server, so the script this installer wrote for it (wake_lights.ps1) is not
    # written again below and must survive the mirror, or the lights would freeze after the next sleep.
    if ($Update) { $stay += 'wake_lights.ps1' }
    & robocopy (Join-Path $src 'app') $app /MIR /A-:R /XD (Join-Path $app 'OpenRGB') /XF $stay /NFL /NDL /NJH /NJS /NC /NS /NP /R:2 /W:1 | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copy of the program failed (robocopy exit $LASTEXITCODE)" }
}
if (-not $Update) { Copy-Tree (Join-Path $src 'data') $data }
else {
    # An update never copies the data folder whole: state.json and config.json in it are the owner's by now.
    $newThemes = Join-Path $src 'data\themes'
    if (Test-Path $newThemes) {
        foreach ($t in Get-ChildItem $newThemes -Directory) {
            $dst = Join-Path $data "themes\$($t.Name)"
            # The data folder is the owner's to write and an update runs as Windows itself: never copy through a link.
            $linked = @($data, (Join-Path $data 'themes'), $dst) | Where-Object { (Test-Path -LiteralPath $_) -and ((Get-Item -LiteralPath $_ -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) }
            if ($linked) { Write-Host "theme $($t.Name): its folder is a link to somewhere else; it was left alone"; continue }
            $mine = Join-Path $dst 'theme.json'
            if ((Test-Path $mine) -and ((Get-Content $mine -Raw -Encoding UTF8 | ConvertFrom-Json).tags -contains 'custom')) {
                Write-Host "theme $($t.Name): the owner made a theme of this name; it was left alone"
                continue
            }
            if (Test-Path (Join-Path $dst 'theme.orig.json')) {
                # The owner changed this theme. Their version stays on the screen; "back to original" now gives the new one.
                & robocopy $t.FullName $dst /E /A-:R /XF theme.json /NFL /NDL /NJH /NJS /NC /NS /NP /R:2 /W:1 | Out-Null
                if ($LASTEXITCODE -ge 8) { throw "copy of theme $($t.Name) failed (robocopy exit $LASTEXITCODE)" }
                Copy-Item (Join-Path $t.FullName 'theme.json') (Join-Path $dst 'theme.orig.json') -Force
                Write-Host "theme $($t.Name): updated behind the owner's own version"
            }
            else {
                Copy-Tree $t.FullName $dst
                Write-Host "theme $($t.Name): updated"
            }
        }
    }
    $newBin = Join-Path $src 'data\bin'
    if (Test-Path $newBin) { Copy-Tree $newBin (Join-Path $data 'bin') }
    $newQuirks = Join-Path $src 'data\devices.json'
    if (Test-Path $newQuirks) { Copy-Item $newQuirks (Join-Path $data 'devices.json') -Force }
}
# Themes this PC should not have: the ones RigTheme no longer ships (retired_themes.json, beside this script; the
# owner, 2026-12-21: "remove all of them", the made-here themes), and on a PC with a screen the lights-only ones
# (their background is never meant to be seen). A theme the owner made or changed stays.
$themesDir = Join-Path $data 'themes'
$drop = @()
$retiredList = Join-Path $PSScriptRoot 'retired_themes.json'
if (Test-Path $retiredList) { $drop += @((Get-Content $retiredList -Raw -Encoding UTF8 | ConvertFrom-Json).themes) }
if ((Test-Path $themesDir) -and -not ((Get-Item -LiteralPath $themesDir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    foreach ($t in Get-ChildItem $themesDir -Directory) {
        $tj = Join-Path $t.FullName 'theme.json'
        $tags = @()
        if (Test-Path $tj) { try { $tags = @((Get-Content $tj -Raw -Encoding UTF8 | ConvertFrom-Json).tags) } catch { continue } }
        $why = if ($drop -contains $t.Name) { 'no longer shipped' } elseif ($screens -and ($tags -contains 'lights-only')) { 'for PCs without a screen' } else { $null }
        if (-not $why) { continue }
        if ($tags -contains 'custom' -or (Test-Path (Join-Path $t.FullName 'theme.orig.json')) -or ($t.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            Write-Host "theme $($t.Name): $why, but the owner made or changed it; it stays"
            continue
        }
        Remove-Item -LiteralPath $t.FullName -Recurse -Force
        Write-Host "theme $($t.Name): removed ($why)"
    }
}
# One payload serves several PC types: put the light map (and owner settings) picked above in place.
if (Test-Path $builds) {
    if ($picked) {
        Copy-Item $picked.FullName (Join-Path $data 'build.json') -Force
        $own = Join-Path $builds ($picked.BaseName + '.state.json')
        if ((Test-Path $own) -and -not $Update) {
            $st = Get-Content (Join-Path $data 'state.json') -Raw | ConvertFrom-Json
            (Get-Content $own -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $st | Add-Member -NotePropertyName $_.Name -NotePropertyValue $_.Value -Force }
            $st | ConvertTo-Json -Depth 8 | Out-File (Join-Path $data 'state.json') -Encoding ascii
        }
        Write-Host "light map: $($picked.BaseName) (board $board)"
    }
    elseif ($Update) { Write-Host "light map: none in this update fits board '$board'; this PC's own was kept" }
    elseif ($foundLights) { Write-Host "light map: found by RigTheme itself ($($foundLights.Count) light device(s)); run as found until a map is made for board '$board'" }
    elseif ($LightsOnlyWithMap -or $AutoLights) {
        $hasOrgb = $false
        Unregister-ScheduledTask -TaskName 'RigTheme-OpenRGB' -Confirm:$false -ErrorAction SilentlyContinue
        $stale = Join-Path $app 'OpenRGB'                  # from an earlier install of ours on this PC
        if (Test-Path $stale) { Remove-Item -LiteralPath $stale -Recurse -Force -ErrorAction SilentlyContinue }
        Write-Host "light map: none made for board '$board' yet; RigTheme runs the screen only"
    }
    else { Write-Host "light map: none made for board '$board' yet; the lights run unmapped" }
}
# A PC with no screen: say so in the agent's own note, so the owner's app shows the lights only from its first
# start. The agent corrects it by itself the moment a screen is found.
if (-not $screens -and -not $Update -and -not (Test-Path (Join-Path $data 'hardware.json'))) {
    [IO.File]::WriteAllText((Join-Path $data 'hardware.json'), '{"screen_seen": false}', (New-Object Text.UTF8Encoding $false))
}
# ==== PawnIO (added 2026-12-22) =====================================================================================
# The signed driver through which RigTheme reads the CPU temperature (task RigTheme-Temp) and its lighting server
# reaches lights on the board's SMBus (RGB memory, some boards' own lights). The owner, 2026-12-22: "pawnio should
# come with rigtheme", and of how: download it. It is never shipped in RigTheme's own files: PawnIO's setup comes with
# no licence to hand it on, so a PC that lacks it fetches the official setup from namazso's own GitHub releases
# (HTTPS only), and runs it only if Windows says it is validly signed by namazso.eu and is at least 2.2.0.0, the
# version the CustomBuild image installs. Any failure installs nothing and leaves one line in the log.
$PawnIOSetupUrl = 'https://github.com/namazso/PawnIO.Setup/releases/latest/download/PawnIO_setup.exe'
function Get-PawnIOSetup([string]$Url, [string]$Dest, [string]$From = '') {
    # The checked setup's path, or an error saying in a few words why not. $From: a file already here (the tests).
    if (-not $From) {
        $u = [Uri]$Url
        if ($u.Scheme -ne 'https' -or $u.Host -ne 'github.com' -or -not $u.AbsolutePath.StartsWith('/namazso/PawnIO.Setup/releases/')) {
            throw 'not namazso''s PawnIO release page'
        }
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        try { Invoke-WebRequest -Uri $Url -OutFile $Dest -UseBasicParsing -TimeoutSec 120 -MaximumRedirection 5 }
        catch { throw 'download failed (no internet?)' }
        $From = $Dest
    }
    $sig = Get-AuthenticodeSignature -LiteralPath $From
    if ($sig.Status -ne 'Valid') { throw "signature not valid ($($sig.Status))" }
    if ($sig.SignerCertificate.Subject -notmatch '(^|, )CN=namazso\.eu(,|$)') { throw 'not signed by namazso.eu' }
    $v = (Get-Item -LiteralPath $From).VersionInfo.FileVersion
    if (-not ($v -as [version]) -or [version]$v -lt [version]'2.2.0.0') { throw "version $v is older than 2.2.0.0" }
    return $From
}
$pawnNew = $false
if (-not $NoSystem) {
    # The same check as the CustomBuild image: the PawnIO service is there or it is not. A PC that has it keeps it.
    if (Get-Service PawnIO -ErrorAction SilentlyContinue) { Write-Host 'PawnIO: already installed' }
    else {
        $pawnDir = Join-Path $app '_pawnio'               # under Program Files: only administrators may change it
        New-Item -ItemType Directory -Force $pawnDir | Out-Null
        try {
            $setup = Get-PawnIOSetup $PawnIOSetupUrl (Join-Path $pawnDir 'PawnIO_setup.exe')
            $p = Start-Process -FilePath $setup -ArgumentList '-install', '-silent' -Wait -PassThru
            if (Get-Service PawnIO -ErrorAction SilentlyContinue) { Write-Host 'PawnIO: installed'; $pawnNew = $true }
            else { Write-Host "PawnIO: not installed (setup exit code $($p.ExitCode))" }
        }
        catch { Write-Host "PawnIO: not installed ($($_.Exception.Message))" }
        finally { Remove-Item -LiteralPath $pawnDir -Recurse -Force -ErrorAction SilentlyContinue }
    }
}
# ==== end PawnIO ====================================================================================================
if (-not $NoSystem) {
    # BUILTIN\Users may modify, everything in the folder included: the owner's app saves themes and settings here.
    if (-not ((Get-Item -LiteralPath $data -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { Repair-DataPermissions $data }
    else { Write-Warning "$data is a link to somewhere else; its permissions were left alone" }
    # Robocopy skips files that are already the same, so an earlier install from an ISO can still have read-only ones.
    & attrib -R (Join-Path $data '*') /S /D | Out-Null
    & attrib -R (Join-Path $app '*') /S /D | Out-Null

    $users = New-ScheduledTaskPrincipal -GroupId 'S-1-5-32-545' -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
        -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName 'RigTheme' -Force -Principal $users -Settings $settings `
        -Trigger (New-ScheduledTaskTrigger -AtLogOn) `
        -Action (New-ScheduledTaskAction -Execute (Join-Path $app 'rigthemew.exe') -Argument 'run') | Out-Null

    if ($hasOrgb) {
        $orgbDst = Join-Path $app 'OpenRGB'
        Copy-Tree $orgb $orgbDst -Mirror
        $admins = New-ScheduledTaskPrincipal -GroupId 'S-1-5-32-545' -RunLevel Highest
        Register-ScheduledTask -TaskName 'RigTheme-OpenRGB' -Force -Principal $admins -Settings $settings `
            -Trigger (New-ScheduledTaskTrigger -AtLogOn) `
            -Action (New-ScheduledTaskAction -Execute (Join-Path $orgbDst 'OpenRGB.exe') -Argument '--server' -WorkingDirectory $orgbDst) | Out-Null
        Start-ScheduledTask -TaskName 'RigTheme-OpenRGB' -ErrorAction SilentlyContinue

        # After sleep or hibernate the light controller has started afresh and the lighting server still talks to it
        # as it was, so the lights freeze. Windows restarts the server on every wake; the agent finds it again by itself.
        # The same restart runs 30 s after every sign-in: on an ASRock B860 (2026-12-12) the server that starts with
        # Windows left the board showing red and green exchanged (green looks came out pink) after every restart of
        # the PC, and one restart of the server later in the session put the colours right.
        $wake = Join-Path $app 'wake_lights.ps1'
        @(
            '# Windows runs this when the PC wakes from sleep and 30 s after sign-in (task RigTheme-Wake). It restarts RigTheme''s lighting server.'
            'Start-Sleep -Seconds 5'
            "Stop-ScheduledTask -TaskName 'RigTheme-OpenRGB' -ErrorAction SilentlyContinue"
            'Get-Process OpenRGB -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$PSScriptRoot\*" } | Stop-Process -Force -ErrorAction SilentlyContinue'
            'Start-Sleep -Seconds 3'
            "Start-ScheduledTask -TaskName 'RigTheme-OpenRGB'"
        ) | Out-File $wake -Encoding ascii
        $onWake = New-CimInstance -ClientOnly -CimClass (Get-CimClass -Namespace Root/Microsoft/Windows/TaskScheduler -ClassName MSFT_TaskEventTrigger)
        $onWake.Enabled = $true
        $onWake.Subscription = '<QueryList><Query Id="0" Path="System"><Select Path="System">*[System[Provider[@Name=''Microsoft-Windows-Power-Troubleshooter''] and EventID=1]]</Select></Query></QueryList>'
        $afterSignIn = New-ScheduledTaskTrigger -AtLogOn
        $afterSignIn.Delay = 'PT30S'
        Register-ScheduledTask -TaskName 'RigTheme-Wake' -Force -Trigger @($onWake, $afterSignIn) `
            -Principal (New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -RunLevel Highest) `
            -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)) `
            -Action (New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$wake`"") | Out-Null
        # ...and once more, 40 s from now. The Windows image installs RigTheme AFTER the first sign-in, so the sign-in
        # restart has already been missed and the server started above, seconds after the PC came up, would show red
        # and green exchanged until the next sign-in (the Cougar fresh from the image, 2026-12-14: "the colors flipped").
        # The agent shows plain white until that restart (boot_settle), so the wrong colours are never seen.
        $afterInstall = New-ScheduledTaskTrigger -Once -At (Get-Date).AddSeconds(40)
        Set-ScheduledTask -TaskName 'RigTheme-Wake' -Trigger @($onWake, $afterSignIn, $afterInstall) | Out-Null
    }
    elseif (-not $Update) { Unregister-ScheduledTask -TaskName 'RigTheme-Wake' -Confirm:$false -ErrorAction SilentlyContinue }
    # PawnIO came with this run and the lighting server was not started above (an update leaves it alone): it looks
    # for lights only when it starts, so RigTheme's own is started again to find the memory and other SMBus lights.
    if ($pawnNew -and -not $hasOrgb -and (Get-ScheduledTask -TaskName 'RigTheme-OpenRGB' -ErrorAction SilentlyContinue)) {
        Stop-ScheduledTask -TaskName 'RigTheme-OpenRGB' -ErrorAction SilentlyContinue
        Get-Process OpenRGB -ErrorAction SilentlyContinue | Where-Object { $_.Path -like (Join-Path $app 'OpenRGB\*') } | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
        Start-ScheduledTask -TaskName 'RigTheme-OpenRGB' -ErrorAction SilentlyContinue
        Write-Host 'PawnIO: lighting server started again, to find the lights PawnIO reaches'
    }

    # Updates. The owner opens an update file in the app; this task installs it as Windows itself, because the
    # program folder is not the owner's to write. apply_update.ps1 installs nothing the program has not checked
    # against the builder's signature. An update in progress is this very task: it is not registered over itself.
    $apply = Join-Path $app 'apply_update.ps1'
    $known = Get-ScheduledTask -TaskName 'RigTheme-Update' -ErrorAction SilentlyContinue
    if ((Test-Path $apply) -and -not ($Update -and $known)) {
        Register-ScheduledTask -TaskName 'RigTheme-Update' -Force `
            -Principal (New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -RunLevel Highest) `
            -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30)) `
            -Action (New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$apply`"") | Out-Null
        try {
            # Anyone signed in may START the task and read it (BUILTIN\Users: read and run), nothing more. If this
            # fails the app asks Windows for permission each time instead.
            $svc = New-Object -ComObject Schedule.Service
            $svc.Connect()
            $task = $svc.GetFolder('\').GetTask('RigTheme-Update')
            $sd = $task.GetSecurityDescriptor(4)
            if ($sd -notmatch 'GRGX;;;BU') { $task.SetSecurityDescriptor($sd + '(A;;GRGX;;;BU)', 0) }
        } catch { Write-Warning "the owner's account could not be allowed to start RigTheme-Update ($_); the app will ask Windows for permission instead" }
    }
    try {
        # An update file opens in RigTheme when it is double-clicked.
        $cls = 'HKLM:\Software\Classes'
        $open = "`"$(Join-Path $app 'rigthemew.exe')`" home --update `"%1`""
        New-Item "$cls\.rtupdate" -Force | Out-Null
        Set-ItemProperty "$cls\.rtupdate" -Name '(default)' -Value 'RigTheme.Update'
        New-Item "$cls\RigTheme.Update\shell\open\command" -Force | Out-Null
        Set-ItemProperty "$cls\RigTheme.Update" -Name '(default)' -Value 'RigTheme update'
        Set-ItemProperty "$cls\RigTheme.Update\shell\open\command" -Name '(default)' -Value $open
        New-Item "$cls\RigTheme.Update\DefaultIcon" -Force | Out-Null
        Set-ItemProperty "$cls\RigTheme.Update\DefaultIcon" -Name '(default)' -Value "`"$(Join-Path $app 'rigthemew.exe')`",0"
    } catch { Write-Warning "update files will not open by double-click ($_); the app's own update button still takes them" }

    # The owner's app: in the Start menu and on the desktop, for every account on this PC.
    $menu = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs'
    foreach ($folder in $menu, [Environment]::GetFolderPath('CommonDesktopDirectory')) {
        $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $folder 'RigTheme.lnk'))
        $lnk.TargetPath = Join-Path $app 'rigthemew.exe'
        $lnk.Arguments = 'home'
        $lnk.WorkingDirectory = $app
        $lnk.Description = 'Pick the look of your screen and lights'
        $lnk.Save()
    }

    $oemCopy = 'C:\Recovery\OEM\RigTheme\RigTheme'
    if ($Update) {
        # "Reset this PC" should bring back what the PC has now, not what it left the bench with.
        if (Test-Path $oemCopy) {
            if ($hasApp) { Copy-Tree (Join-Path $src 'app') (Join-Path $oemCopy 'app') -Mirror }
            if (Test-Path (Join-Path $src 'data\themes')) { Copy-Tree (Join-Path $src 'data\themes') (Join-Path $oemCopy 'data\themes') }
            if (Test-Path $builds) { Copy-Tree $builds (Join-Path $oemCopy 'builds') }
            Copy-Item (Join-Path $Source 'install_rigtheme.ps1') 'C:\Recovery\OEM\RigTheme\install_rigtheme.ps1' -Force
        }
    }
    elseif (-not $NoRecovery) {
        $oem = 'C:\Recovery\OEM'
        New-Item -ItemType Directory -Force $oem | Out-Null
        Copy-Tree $src (Join-Path $oem 'RigTheme\RigTheme') -Mirror
        Copy-Item (Join-Path $Source 'install_rigtheme.ps1') (Join-Path $oem 'RigTheme\install_rigtheme.ps1') -Force
        Copy-Item (Join-Path $Source 'reset_hook.cmd') (Join-Path $oem 'rigtheme_reset_hook.cmd') -Force
        $cfg = Join-Path $oem 'ResetConfig.xml'
        if (Test-Path $cfg) {
            Write-Warning "$cfg already exists and was left alone; add rigtheme_reset_hook.cmd to it by hand."
        } else {
            Copy-Item (Join-Path $Source 'ResetConfig.xml') $cfg -Force
        }
    }
}

# This PC's record of the update it now has: the program refuses that one, and any older one, from here on.
$manifest = Join-Path $Source 'manifest.json'
if ($Update -and (Test-Path $manifest)) {
    $m = Get-Content $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
    $rel = [ordered]@{ version = "$($m.version)"; serial = [long]$m.serial; notes = "$($m.notes)"
                       installed = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') } | ConvertTo-Json
    $enc = New-Object Text.UTF8Encoding $false
    [IO.File]::WriteAllText((Join-Path $app 'release.json'), $rel, $enc)
    if (-not $NoSystem -and (Test-Path (Join-Path $oemCopy 'app'))) { [IO.File]::WriteAllText((Join-Path $oemCopy 'app\release.json'), $rel, $enc) }
}

# ==== CPU temperature helper (added 2026-12-21), part 2 of 2 ========================================================
# rigtheme-temp.exe runs as Windows itself from boot. It reads the CPU temperature through the PawnIO driver and
# shares it with the agent (which runs with the owner's ordinary rights) in memory everyone signed in may read and
# only Windows itself and administrators may write (rigtheme\cputemp.py). It reads no files but its own and takes
# no input. Without PawnIO (the image installs it after this script) it waits and looks again; the agent then
# simply has no CPU temperature, as before.
if (-not $NoSystem) {
    $tempExe = Join-Path $app 'rigtheme-temp.exe'
    if (Test-Path $tempExe) {
        Register-ScheduledTask -TaskName 'RigTheme-Temp' -Force `
            -Principal (New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -RunLevel Highest) `
            -Trigger (New-ScheduledTaskTrigger -AtStartup) `
            -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
                -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
                -MultipleInstances IgnoreNew) `
            -Action (New-ScheduledTaskAction -Execute $tempExe -WorkingDirectory $app) | Out-Null
        Start-ScheduledTask -TaskName 'RigTheme-Temp' -ErrorAction SilentlyContinue
        Write-Host 'CPU temperature helper: task RigTheme-Temp registered and started'
    }
    else { Unregister-ScheduledTask -TaskName 'RigTheme-Temp' -Confirm:$false -ErrorAction SilentlyContinue }
}
# ==== end CPU temperature helper, part 2 ============================================================================

if (-not $NoSystem) { Start-ScheduledTask -TaskName 'RigTheme' -ErrorAction SilentlyContinue }
Write-Host "RigTheme $(if ($Update) { 'updated' } else { 'installed' }). Program: $app  Data: $data"
exit 0
