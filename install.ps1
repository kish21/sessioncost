# SessionCost installer for Windows (PowerShell):
# Recommended (no remote script execution):
#   python -m pip install sessioncost==1.2.12 && python -m sessioncost setup
#   uv tool install sessioncost==1.2.12 --link-mode copy && sessioncost setup
# Corporate / zero-network mode: add `--offline` to `setup` (or set `$env:SESSIONCOST_OFFLINE = '1'`).
# First-time install only. To update an existing install, run `sessioncost update` (or `/sessioncost update` in a chat) — do not re-run the installer.
$ErrorActionPreference = 'Stop'
$ver = if ($env:SESSIONCOST_VERSION) { $env:SESSIONCOST_VERSION } else { '1.2.12' }
$src = if ($env:SESSIONCOST_SOURCE) { $env:SESSIONCOST_SOURCE } else { "sessioncost==$ver" }
$offline = ($args -contains '--offline') -or ($env:SESSIONCOST_OFFLINE -match '^(1|true|yes|on)$')
$setupArgs = if ($offline) { @('setup', '--offline') } else { @('setup') }
$uvOffline = @(if ($offline) { '--offline' })
$pipOffline = @(if ($offline) { '--no-index'; '--disable-pip-version-check' })

if (-not $offline -and -not (Get-Command uv -ErrorAction SilentlyContinue)) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host 'Installing uv via winget...'
        winget install --id=astral-sh.uv -e --accept-source-agreements --accept-package-agreements
        $env:Path = "$HOME\.local\bin;$env:LOCALAPPDATA\Microsoft\WinGet\Links;$env:Path"
    }
}

if (Get-Command uv -ErrorAction SilentlyContinue) {
    Write-Host "Installing SessionCost ($src) with uv..."
    # copies, not links into uv's cache: Codex's sandbox cannot read linked files
    uv tool install --quiet @uvOffline --link-mode=copy --reinstall --python '>=3.10' $src
    if ($LASTEXITCODE -ne 0) { throw 'SessionCost could not be installed (see the message above).' }
    & (Join-Path (uv tool dir --bin) 'sessioncost.exe') @setupArgs
    exit $LASTEXITCODE
}

# A python that really runs and is 3.10 or newer: without Python, Windows puts a "python" on the PATH that only
# points to the Microsoft Store, and using it would fail with a confusing message.
$py = $null
foreach ($name in 'python', 'py') {
    $c = Get-Command $name -ErrorAction SilentlyContinue
    if (-not $c) { continue }
    try {
        $ok = & $c.Source -c 'import sys; print(int(sys.version_info >= (3, 10)))' 2>$null
        if ($LASTEXITCODE -eq 0 -and "$ok".Trim() -eq '1') { $py = $c; break }
    } catch { }
}
if ($py) {
    Write-Host "Installing SessionCost ($src) with pip..."
    & $py.Source -m pip install --user @pipOffline $src
    if ($LASTEXITCODE -ne 0) { throw 'SessionCost could not be installed (see the message above).' }
    & $py.Source -m sessioncost @setupArgs
    exit $LASTEXITCODE
}

throw 'SessionCost was not installed: neither uv nor a working Python 3.10+ was found (the "python" Windows offers from the Microsoft Store does not count until it is installed). Install uv (e.g. `winget install astral-sh.uv`) or Python 3.10+, then run `pip install sessioncost==1.2.12` and `python -m sessioncost setup`.'
