<#
  End-to-end check of the theme library using the real commands:
  start it the way the hub will (standard-library entry point), push the
  starter themes from one "bench", pull them onto a second, record a build,
  and confirm a push without the token is refused. Stops the server it started.
#>
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$py = Join-Path $repo '.venv\Scripts\python.exe'
$work = Join-Path $repo '.devhome\smoke'
if (Test-Path $work) { Remove-Item $work -Recurse -Force }
New-Item -ItemType Directory -Force "$work\benchA", "$work\benchB" | Out-Null
$port = 8797
$env:RIGTHEME_HUB_TOKEN = 'smoke-token'
$server = Start-Process -FilePath $py -ArgumentList '-m', 'rigtheme.hub', '--data', "$work\hub", '--host', '127.0.0.1', '--port', $port `
    -WorkingDirectory $repo -PassThru -WindowStyle Hidden
Remove-Item Env:RIGTHEME_HUB_TOKEN
try {
    Start-Sleep -Seconds 2
    $url = "http://127.0.0.1:$port"
    Set-Location $repo

    $env:RIGTHEME_HOME = "$work\benchA"
    '{"hub_url":"' + $url + '","hub_token":"smoke-token"}' | Out-File "$work\benchA\config.json" -Encoding ascii
    $pushed = (& $py -m rigtheme hub push --all | Measure-Object -Line).Lines
    & $py -m rigtheme use sakura-drift | Out-Null
    $rec = & $py -m rigtheme hub record --serial GAMINGPC-0001 | Out-String

    $env:RIGTHEME_HOME = "$work\benchB"
    '{"hub_url":"' + $url + '","hub_token":""}' | Out-File "$work\benchB\config.json" -Encoding ascii
    $pulled = (& $py -m rigtheme hub pull --all | Measure-Object -Line).Lines
    $same = (Get-FileHash "$work\benchB\themes\sakura-drift\theme.json").Hash -eq (Get-FileHash "$repo\themes\sakura-drift\theme.json").Hash
    $ErrorActionPreference = 'Continue'
    & $py -m rigtheme hub push glacier-frost 2>$null | Out-Null
    $refused = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    $health = Invoke-RestMethod "$url/api/health"

    "pushed from bench A:        $pushed themes"
    "pulled onto bench B:        $pulled themes"
    "pulled copy byte-identical: $same"
    "build record stored:        $($rec -match 'GAMINGPC-0001' -and $rec -match 'sakura-drift')"
    "push without token refused: $($refused -eq 2)"
    "library health:             ok=$($health.ok) themes=$($health.themes)"
} finally {
    Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
    Remove-Item Env:RIGTHEME_HOME -ErrorAction SilentlyContinue
}
