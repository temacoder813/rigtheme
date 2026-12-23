# RigTheme regression check, run ON a PC that has the real parts (as administrator).
#
#   .\bench_check.ps1            looks only: case/cooler screen, lights, and the cooler maker's program (AIO screen)
#   .\bench_check.ps1 -Disturb   also does what broke things before and checks that everything comes back:
#                                  1. the lighting server restarts (what happens on every wake from sleep)
#                                  2. the AIO screen's USB device restarts (2026-12-12: a mouse driver install did this
#                                     and the maker's program never found its screen again)
#                                  3. the RigTheme screen's USB device restarts
#                                  4. RigTheme itself is stopped and started (every update does this)
# Exit code 0 = every check passed. Run it after every change to the agent, the installer or the image step.
param([switch]$Disturb)
$ErrorActionPreference = 'Continue'
$app = "$env:ProgramFiles\RigTheme"; $data = "$env:ProgramData\RigTheme"; $log = "$data\rigtheme.log"
$script:failed = 0; $script:passed = 0
function Check([string]$What, [bool]$Ok, [string]$Detail = '') {
    if ($Ok) { $script:passed++; "  PASS  $What  $Detail" } else { $script:failed++; "  FAIL  $What  $Detail" }
}
function Wait-For([scriptblock]$Test, [int]$Seconds) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) { if (& $Test) { return $true }; Start-Sleep -Seconds 2 }
    return [bool](& $Test)
}
function Stamp { Get-Date -Format 'yyyy-MM-dd HH:mm:ss' }
function Log-Since([string]$Mark, [string]$Pattern) { @(Get-Content $log -Tail 3000 | Where-Object { $_ -ge $Mark -and $_ -match $Pattern }) }
function Status { try { Get-Content "$data\status.json" -Raw | ConvertFrom-Json } catch { $null } }
function Screen-Fed {
    $s = Status; if (-not $s -or -not $s.screens) { return $false }
    $now = [int][double]::Parse((Get-Date -UFormat %s))
    foreach ($x in $s.screens) { if (-not $x.sent -or ($now - [int]$x.sent) -gt 45) { return $false } }
    return $true
}
# The cooler makers' programs RigTheme looks after (the same list as rigtheme\companions.py).
$coolers = @(@{ name = 'Sudokoo MasterCraft'; exe = 'C:\MasterCraft\MasterCraft.exe'; process = 'MasterCraft'; service = 'MasterCraft Helper Service'
               usb = 'VID_381C&PID_0005'; log = "$env:APPDATA\MasterCraft\logs\main.log"; ok = 'HID usb device\[[^\]]*\]: \S+ ok' })
function Cooler-State { $o = & "$app\rigtheme.exe" cooler 2>&1; @{ text = "$($o -join ' | ')"; code = $LASTEXITCODE } }
function Cooler-Ok-Lines($c) { @(Get-Content $c.log -ErrorAction SilentlyContinue | Where-Object { $_ -match $c.ok }).Count }
function Usb-Device([string]$Id) { Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like "USB\$Id*" } | Select-Object -First 1 }

function Look {
    '--- what this PC has (found by RigTheme, not listed by hand)'
    $hw = @(& "$app\rigtheme.exe" hardware 2>&1)
    $hw | ForEach-Object { "  $_" }
    # A PC with no screen is a lights-only PC: nothing to plug in and nothing to feed (found on the Gigabyte PC, 2026-12-14).
    $noScreen = [bool]($hw | Where-Object { "$_" -match 'runs the lights only' })
    '--- screen'
    if ($noScreen) { '  (this PC has no screen: RigTheme runs the lights only)' }
    $det = @(& "$app\rigtheme.exe" detect 2>&1 | Where-Object { "$_" -match '\(driver \w+\)' })
    $short = ($det | ForEach-Object { ("$_" -split '\s+on\s+')[0] }) -join '; '
    if (-not $noScreen) { Check 'a RigTheme screen is plugged in and has a driver' ($det.Count -gt 0) $short }
    Check 'the agent is running' ([bool](Get-Process rigthemew -ErrorAction SilentlyContinue) -and (Get-ScheduledTask RigTheme -ErrorAction SilentlyContinue).State -eq 'Running')
    if (-not $noScreen) { Check 'the screen is being fed' (Wait-For { Screen-Fed } 60) "theme $((Status).theme)" }
    '--- lights'
    if (Test-Path "$app\OpenRGB\OpenRGB.exe") {
        Check 'the lighting server is running and listening' ((Get-ScheduledTask RigTheme-OpenRGB).State -eq 'Running' -and [bool](Get-NetTCPConnection -LocalPort 6742 -State Listen -ErrorAction SilentlyContinue))
        Check 'exactly one lighting server' (@(Get-Process OpenRGB -ErrorAction SilentlyContinue).Count -eq 1)
        $last = Get-Content $log -Tail 3000 | Where-Object { $_ -match 'lighting: connected, (\d+) zone' } | Select-Object -Last 1
        Check 'the agent drives the lights' ((Wait-For { (Status).lighting_connected } 60) -and "$last" -match 'connected, [1-9]') "$("$last" -replace '^.*lighting: ', '')"
        Check 'the wake task is there (lights restart after sleep)' ([bool](Get-ScheduledTask RigTheme-Wake -ErrorAction SilentlyContinue))
        $signIn = @((Get-ScheduledTask RigTheme-Wake -ErrorAction SilentlyContinue).Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' -and $_.Delay })
        Check 'the lighting server also restarts after sign-in (colours right after a PC restart)' ($signIn.Count -gt 0) "delay $($signIn[0].Delay)"
    }
    else { '  (this PC has no light map: RigTheme runs the screen only)' }
    '--- updates (a file the builder sends later)'
    $can = $false
    try { $can = [bool]((& "$app\rigtheme.exe" update status 2>$null | Out-String | ConvertFrom-Json).can) } catch { }
    Check 'the program can take an update file' ($can -and (Test-Path "$app\apply_update.ps1"))
    $sd = ''
    try { $svc = New-Object -ComObject Schedule.Service; $svc.Connect(); $sd = $svc.GetFolder('\').GetTask('RigTheme-Update').GetSecurityDescriptor(4) } catch { }
    $may = '\(A;[^;]*;(GRGX|FRFX|0x1200a9);;;BU\)'      # "read and run" for Users: Windows spells the same right three ways
    Check 'the update task is there and the owner may start it' ($sd -match $may) $(if (-not $sd) { 'no task RigTheme-Update' } elseif ($sd -notmatch $may) { 'the app will ask Windows for permission each time' } else { '' })
    $opens = (Get-ItemProperty 'HKLM:\Software\Classes\RigTheme.Update\shell\open\command' -ErrorAction SilentlyContinue).'(default)'
    Check 'an update file opens in RigTheme when double-clicked' ("$opens" -like "*rigthemew.exe*--update*")
    '--- cooler maker''s program (AIO screen and ring light)'
    $any = $false
    foreach ($c in $coolers) {
        if (-not (Test-Path $c.exe)) { continue }
        $any = $true
        Check "$($c.name): its screen is plugged in" ([bool](Usb-Device $c.usb))
        Check "$($c.name): the program is running" ([bool](Get-Process $c.process -ErrorAction SilentlyContinue))
        if ($c.service) { Check "$($c.name): its sensor service is running" ((Get-Service $c.service -ErrorAction SilentlyContinue).Status -eq 'Running') }
        $st = $null
        Check "$($c.name): it is running its screen" (Wait-For { $script:cs = Cooler-State; $script:cs.code -eq 0 -and $script:cs.text -match 'ok, running its screen' } 150) $script:cs.text
        Check "$($c.name): the agent is watching it" (@((Status).coolers | Where-Object { $_.name -eq $c.name -and $_.state -eq 'ok' }).Count -eq 1)
    }
    if (-not $any) { '  (no cooler maker''s program on this PC)' }
}

"RigTheme bench check on $env:COMPUTERNAME, $(Stamp)"
Look
if ($Disturb) {
    ''
    '=== 1. the lighting server restarts (as on every wake from sleep)'
    if (Get-ScheduledTask RigTheme-Wake -ErrorAction SilentlyContinue) {
        $mark = Stamp; Start-ScheduledTask RigTheme-Wake
        Check 'the agent found the lighting server again' (Wait-For { (Log-Since $mark 'lighting: connected, [1-9]').Count -gt 0 } 90) "$((Log-Since $mark 'lighting: connected') | Select-Object -Last 1)"
    }
    else { '  (no wake task on this PC)' }
    '=== 2. the AIO screen''s USB device restarts (what the mouse driver install did)'
    foreach ($c in $coolers) {
        $dev = Usb-Device $c.usb
        if (-not (Test-Path $c.exe) -or -not $dev) { continue }
        $mark = Stamp; $before = Cooler-Ok-Lines $c
        # Gone for 10 seconds, as on 2026-12-12 (8 s). A quick restart is not enough: the maker's program tries once
        # after a second and finds a screen that is back already.
        try {
            Disable-PnpDevice -InstanceId $dev.InstanceId -Confirm:$false -ErrorAction Stop
            Start-Sleep -Seconds 10
            Enable-PnpDevice -InstanceId $dev.InstanceId -Confirm:$false -ErrorAction Stop
            '  the screen was unplugged (in Windows) for 10 seconds'
        }
        catch {
            Enable-PnpDevice -InstanceId $dev.InstanceId -Confirm:$false -ErrorAction SilentlyContinue
            $out = & pnputil /restart-device "$($dev.InstanceId)" 2>&1
            "  could not switch the device off ($($_.Exception.Message)); restarted it instead: $(($out | Where-Object { "$_".Trim() } | Select-Object -Last 1))"
        }
        Check "$($c.name): its screen is plugged in again" (Wait-For { [bool](Usb-Device $c.usb) -and (Usb-Device $c.usb).Status -eq 'OK' } 30)
        $back = Wait-For { (Cooler-Ok-Lines $c) -gt $before -and (Cooler-State).code -eq 0 } 180
        $by = if ((Log-Since $mark 'cooler: .* restarting it').Count) { 'RigTheme restarted the program' } elseif ($back) { 'the program found it by itself' } else { 'nobody' }
        Check "$($c.name): the screen is run again after its USB device restarted" $back "brought back by: $by, $([int]((Get-Date) - [datetime]$mark).TotalSeconds) s"
    }
    '=== 3. the RigTheme screen''s USB device restarts'
    $det = & "$app\rigtheme.exe" detect 2>&1 | Where-Object { "$_" -match 'USB ([0-9A-F]{4}):([0-9A-F]{4}).*\(driver \w+\)' } | Select-Object -First 1
    if ("$det" -match 'USB ([0-9A-F]{4}):([0-9A-F]{4})') {
        $dev = Usb-Device "VID_$($Matches[1])&PID_$($Matches[2])"
        if ($dev) {
            $out = & pnputil /restart-device "$($dev.InstanceId)" 2>&1
            "  pnputil: $(($out | Where-Object { "$_".Trim() } | Select-Object -Last 1))"
            Start-Sleep -Seconds 50
            Check 'the screen is being fed again' (Wait-For { Screen-Fed } 120)
        }
        else { '  (the screen is not a USB device Windows can restart: skipped)' }
    }
    '=== 4. RigTheme is stopped and started (as at every update)'
    Stop-ScheduledTask RigTheme; Start-Sleep -Seconds 6
    foreach ($c in $coolers) { if (Test-Path $c.exe) { Check "$($c.name): still running while RigTheme is stopped" ([bool](Get-Process $c.process -ErrorAction SilentlyContinue)) } }
    Start-ScheduledTask RigTheme; Start-Sleep -Seconds 20
    ''
    '=== everything again, after the disturbances'
    Look
}
''
"RESULT: $script:passed passed, $script:failed failed"
exit ([int]($script:failed -gt 0))
