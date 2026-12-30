# SessionCost guard launcher for Windows hooks (plugin installs without bash on PATH).
# Turned off: exits before starting Python on a tool step. On (the default): finds Python 3.10+ once (preferring pythonw.exe so no
# console window flashes), caches it, and streams raw UTF-8 stdin/stdout to guard.py with CreateNoWindow = $true.
$ErrorActionPreference = "SilentlyContinue"
$homeDir = if ($env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
$mine = Join-Path $homeDir ".sessioncost\guard"
$here = (Get-Location).ProviderPath.TrimEnd('\', '/') + '\'
function Get-RealPath([string]$p) {
    # the path with every link or junction on the way replaced by the folder it points to
    $full = [System.IO.Path]::GetFullPath($p)
    for ($i = 0; $i -lt 20; $i++) {
        $at = [System.IO.Path]::GetPathRoot($full)
        $parts = @($full.Substring($at.Length).Split('\') | Where-Object { $_ })
        $next = $null
        for ($n = 0; $n -lt $parts.Count; $n++) {
            $up = $at
            $at = [System.IO.Path]::Combine($at, $parts[$n])
            $it = Get-Item -LiteralPath $at -Force     # a hard link has a Target too, but is no other place
            $to = if ($it -and ($it.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) { @($it.Target)[0] } else { $null }
            if ($to) {
                $next = [System.IO.Path]::Combine($up, $to)
                for ($k = $n + 1; $k -lt $parts.Count; $k++) { $next = [System.IO.Path]::Combine($next, $parts[$k]) }
                break
            }
        }
        if (-not $next) { return $full }
        $full = [System.IO.Path]::GetFullPath($next)
    }
    return $full
}
$hereReal = (Get-RealPath $here).TrimEnd('\', '/') + '\'
function Test-Inside([string]$p) {
    # inside the folder the hook runs in (the project), by either name: a project could plant a config or a program there
    try {
        $full = [System.IO.Path]::GetFullPath($p).TrimEnd('\', '/') + '\'
        $real = (Get-RealPath $p).TrimEnd('\', '/') + '\'
    } catch { return $true }
    return $full.StartsWith($here, [System.StringComparison]::OrdinalIgnoreCase) -or
           $real.StartsWith($hereReal, [System.StringComparison]::OrdinalIgnoreCase)
}
$G = $mine
if ($env:SESSIONCOST_GUARD_DIR -and [System.IO.Path]::IsPathRooted($env:SESSIONCOST_GUARD_DIR) -and
    -not (Test-Inside $env:SESSIONCOST_GUARD_DIR)) { $G = $env:SESSIONCOST_GUARD_DIR }
$cfgPath = Join-Path $G "config.json"
$cfg = if (Test-Path -LiteralPath $cfgPath) { Get-Content -LiteralPath $cfgPath -Raw } else { "" }
$ev = if ($args.Count -gt 0) { [string]$args[0] } else { "" }

$need = (Test-Path -LiteralPath (Join-Path $G "pending.json")) -or
        (@(Get-ChildItem -LiteralPath $G -Filter "*.state.json").Count -gt 0) -or
        ($cfg -notmatch '"on"\s*:\s*false') -or
        ($ev -eq "stop" -and $cfg -notmatch '"auto"\s*:\s*false') -or
        ($ev -in @("session-start", "prompt")) -or    # "turn the guard on" and the settings are answered there
        (($ev -in @("pre", "post", "stop")) -and $cfg -notmatch '"fix_auto"\s*:\s*false')
if (-not $need) { exit 0 }

$ROOT = Split-Path -Parent $PSScriptRoot
$cachePath = Join-Path $G "python.win"
$PY = $null
$fromCache = $false
if (Test-Path -LiteralPath $cachePath) {
    $cand = (Get-Content -LiteralPath $cachePath -Raw)
    if ($cand) {
        $cand = $cand.Trim()
        if ($cand -and -not (Test-Inside $cand) -and (Get-Command $cand)) {
            $PY = $cand
            $fromCache = $true
        }
    }
}

function Test-Py([string]$exe) {
    foreach ($cmd in @(Get-Command $exe -All -CommandType Application)) {
        # never one inside the project (its own .venv, or a planted one): the next on the PATH
        if ($cmd -and -not (Test-Inside $cmd.Source)) {
            $ok = Test-PyFile $cmd.Source
            if ($ok) { return $ok }
        }
    }
    return $null
}
function Test-PyFile([string]$path) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $path
    $psi.Arguments = '-E -S -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"'
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    try {
        $p = [System.Diagnostics.Process]::Start($psi)
        $p.WaitForExit(5000) | Out-Null
        if ($p.HasExited -and $p.ExitCode -eq 0) {
            $quiet = Join-Path (Split-Path -Parent $path) "pythonw.exe"
            if (([System.IO.Path]::GetFileName($path) -ieq "python.exe") -and (Test-Path -LiteralPath $quiet)) {
                return $quiet
            }
            return $path
        }
    } catch {}
    return $null
}

if (-not $PY) {
    foreach ($p in @("python", "python3", "py")) {
        $PY = Test-Py $p
        if ($PY) { break }
    }
}
if (-not $PY) {
    $lb = Join-Path $homeDir ".local\bin"
    foreach ($f in @(Get-ChildItem -LiteralPath $lb -Filter "python3*.exe")) {
        $PY = Test-Py $f.FullName
        if ($PY) { break }
    }
}
if (-not $PY) {
    # as for Python: never a uv inside the project, the next one on the PATH instead
    foreach ($ucmd in @(@("uv", (Join-Path $homeDir ".local\bin\uv.exe")) | ForEach-Object { Get-Command $_ -All -CommandType Application })) {
        if (-not $ucmd -or (Test-Inside $ucmd.Source)) { continue }
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $ucmd.Source
        $psi.Arguments = 'python find --no-project ">=3.10"'
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        try {
            $p = [System.Diagnostics.Process]::Start($psi)
            $out = $p.StandardOutput.ReadToEnd().Trim()
            $p.WaitForExit(5000) | Out-Null
            if ($p.HasExited -and $p.ExitCode -eq 0 -and $out) {
                $PY = Test-Py $out
                if ($PY) { break }
            }
        } catch {}
    }
}
if (-not $PY) {
    [Console]::Error.WriteLine("SessionCost guard: no Python 3.10+ found, so it cannot check this step")
    if ($ev -eq "pre" -and $cfg -match '"fail_closed"\s*:\s*true') {
        [Console]::Out.Write('{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "SessionCost guard found no Python 3.10 or newer, so it could not check this step, and fail-closed is on. Tell the user."}}')
    }
    exit 0
}
if (-not $fromCache) {
    if (-not (Test-Path -LiteralPath $G)) {
        New-Item -ItemType Directory -Path $G -Force | Out-Null
    }
    [System.IO.File]::WriteAllText($cachePath, $PY)
}

function Quote-Arg([string]$a) {
    if ($a -match '[\s"]') { '"' + ($a -replace '"', '\"') + '"' } else { $a }
}
$argList = @("-E", "-S", (Quote-Arg (Join-Path $ROOT "guard.py")), "hook") + ($args | ForEach-Object { Quote-Arg ([string]$_) })

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $PY
$psi.Arguments = $argList -join " "
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true
$psi.RedirectStandardInput = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $false

$proc = $null
try { $proc = [System.Diagnostics.Process]::Start($psi) } catch {}
if (-not $proc) {
    Remove-Item -LiteralPath $cachePath -Force       # look for another Python at the next step
    [Console]::Error.WriteLine("SessionCost guard: Python did not start, so it cannot check this step")
    if ($ev -eq "pre" -and $cfg -match '"fail_closed"\s*:\s*true') {
        [Console]::Out.Write('{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "SessionCost guard could not start Python, so it could not check this step, and fail-closed is on. Tell the user."}}')
    }
    exit 0
}
try {
    $inStream = [Console]::OpenStandardInput()
    $inStream.CopyTo($proc.StandardInput.BaseStream)
} catch {}
$proc.StandardInput.BaseStream.Close()
$answer = New-Object System.IO.MemoryStream
$proc.StandardOutput.BaseStream.CopyTo($answer)
$proc.WaitForExit()
if ($proc.ExitCode -ne 0) {
    # the guard itself always ends with 0: this Python is broken (an upgrade took it away). Look for another at the next step
    Remove-Item -LiteralPath $cachePath -Force
    [Console]::Error.WriteLine("SessionCost guard: Python did not work, so it cannot check this step")
    if ($ev -eq "pre" -and $cfg -match '"fail_closed"\s*:\s*true') {
        [Console]::Out.Write('{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "SessionCost guard could not run Python, so it could not check this step, and fail-closed is on. Tell the user."}}')
    }
    exit 0
}
$outStream = [Console]::OpenStandardOutput()
$answer.WriteTo($outStream)
$outStream.Flush()
exit 0
