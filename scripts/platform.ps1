<#
.SYNOPSIS
    One-click launcher and surgical stopper for AI Delivery Platform (Windows).
.DESCRIPTION
    Manages Backend (127.0.0.1:18900) and Frontend (127.0.0.1:18901).
    Runtime PID metadata and logs are isolated under:
      %LOCALAPPDATA%\AIDeliveryPlatform\launcher\
    Stopping only terminates verified recorded launcher PIDs and processes
    actively LISTENING on TCP ports 18900 or 18901.
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet("start", "stop", "restart", "status")]
    [string]$Action = "start",
    [switch]$NoBrowser,
    [switch]$NoWait,
    [int]$WaitSeconds = 30
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"

$BackendHost = "127.0.0.1"
$BackendPort = 18900
$FrontendHost = "127.0.0.1"
$FrontendPort = 18901

$BackendHealthUrl = "http://${BackendHost}:${BackendPort}/api/v1/health"
$FrontendUrl = "http://${FrontendHost}:${FrontendPort}/"
$FrontendProxyHealthUrl = "http://${FrontendHost}:${FrontendPort}/api/v1/health"
$BackendDocsUrl = "http://${BackendHost}:${BackendPort}/docs"

function Get-LauncherStateDir {
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $dir = Join-Path $env:LOCALAPPDATA "AIDeliveryPlatform\launcher"
    } else {
        $dir = Join-Path $HOME ".ai-delivery-platform\launcher"
    }
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    return $dir
}

$StateDir = Get-LauncherStateDir
$PidsFile = Join-Path $StateDir "pids.json"
$BackendOutLog = Join-Path $StateDir "backend.out.log"
$BackendErrLog = Join-Path $StateDir "backend.err.log"
$FrontendOutLog = Join-Path $StateDir "frontend.out.log"
$FrontendErrLog = Join-Path $StateDir "frontend.err.log"

function Get-PortListenerPids {
    param([int[]]$Ports)

    $pids = New-Object 'System.Collections.Generic.HashSet[int]'
    $usedNetTcp = $false

    try {
        if (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue) {
            $conns = Get-NetTCPConnection -State Listen -ErrorAction Stop |
                Where-Object { $Ports -contains [int]$_.LocalPort }
            foreach ($c in $conns) {
                $owning = [int]$c.OwningProcess
                if ($owning -gt 4) {
                    [void]$pids.Add($owning)
                }
            }
            $usedNetTcp = $true
        }
    } catch {
        $usedNetTcp = $false
    }

    if (-not $usedNetTcp) {
        $lines = & netstat.exe -ano -p tcp 2>$null
        foreach ($line in $lines) {
            if ($line -match '^\s*TCP\s+\S+:(\d+)\s+\S+\s+LISTENING\s+(\d+)\s*$') {
                $portNum = [int]$Matches[1]
                $owning = [int]$Matches[2]
                if (($Ports -contains $portNum) -and ($owning -gt 4)) {
                    [void]$pids.Add($owning)
                }
            }
        }
    }

    return @($pids | Sort-Object)
}

function Test-HttpEndpoint {
    param(
        [string]$Url,
        [string]$MustContain = ""
    )

    $resp = $null
    $reader = $null
    try {
        $req = [System.Net.HttpWebRequest]::Create($Url)
        $req.Method = "GET"
        $req.Proxy = $null
        $req.Timeout = 2000
        $req.ReadWriteTimeout = 2000
        $req.AllowAutoRedirect = $true

        $resp = [System.Net.HttpWebResponse]$req.GetResponse()
        $code = [int]$resp.StatusCode
        if ($code -lt 200 -or $code -ge 400) {
            return $false
        }
        if (-not [string]::IsNullOrEmpty($MustContain)) {
            $stream = $resp.GetResponseStream()
            $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::UTF8)
            $body = $reader.ReadToEnd()
            return $body.Contains($MustContain)
        }
        return $true
    } catch {
        return $false
    } finally {
        if ($null -ne $reader) { $reader.Close() }
        if ($null -ne $resp) { $resp.Close() }
    }
}

function Show-LogTail {
    param(
        [string]$Label,
        [string]$Path,
        [int]$Lines = 25
    )

    if ((Test-Path -LiteralPath $Path) -and ((Get-Item -LiteralPath $Path).Length -gt 0)) {
        Write-Host "--- ${Label} (${Path}) ---" -ForegroundColor Yellow
        Get-Content -LiteralPath $Path -Tail $Lines -ErrorAction SilentlyContinue | ForEach-Object {
            Write-Host $_
        }
    }
}

function Stop-PidTreeSafe {
    param(
        [int]$TargetPid,
        [bool]$RequireKnownName = $false
    )

    if ($TargetPid -le 4) {
        return $false
    }
    $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if ($null -eq $proc) {
        return $false
    }
    if ($RequireKnownName) {
        if ($proc.ProcessName -notmatch '^(python|node|cmd|uvicorn)') {
            Write-Host "[SKIP] PID $TargetPid is '$($proc.ProcessName)', not a launcher-managed runtime." -ForegroundColor DarkYellow
            return $false
        }
    }
    & taskkill.exe /PID $TargetPid /T /F 2>$null | Out-Null
    return $true
}

function Test-PlatformHealthy {
    $beOk = Test-HttpEndpoint -Url $BackendHealthUrl -MustContain '"ok"'
    $feOk = Test-HttpEndpoint -Url $FrontendUrl
    $pxOk = Test-HttpEndpoint -Url $FrontendProxyHealthUrl -MustContain '"ok"'
    return ($beOk -and $feOk -and $pxOk)
}

function Stop-PlatformServices {
    $killed = New-Object 'System.Collections.Generic.HashSet[int]'

    if (Test-Path -LiteralPath $PidsFile) {
        try {
            $meta = Get-Content -LiteralPath $PidsFile -Raw -Encoding UTF8 | ConvertFrom-Json
            foreach ($prop in @("backend_pid", "frontend_pid")) {
                $val = $meta.$prop
                if ($null -ne $val) {
                    $pidInt = [int]$val
                    if ($pidInt -gt 4 -and (-not $killed.Contains($pidInt))) {
                        if (Stop-PidTreeSafe -TargetPid $pidInt -RequireKnownName $true) {
                            [void]$killed.Add($pidInt)
                            Write-Host "[STOP] Terminated recorded $prop tree (PID $pidInt)."
                        }
                    }
                }
            }
        } catch {
            Write-Host "[WARN] Could not parse $PidsFile; falling back to port inspection." -ForegroundColor Yellow
        }
    }

    $portPids = Get-PortListenerPids -Ports @($BackendPort, $FrontendPort)
    foreach ($pidInt in $portPids) {
        if (-not $killed.Contains($pidInt)) {
            if (Stop-PidTreeSafe -TargetPid $pidInt -RequireKnownName $false) {
                [void]$killed.Add($pidInt)
                Write-Host "[STOP] Terminated port listener tree (PID $pidInt)."
            }
        }
    }

    $deadline = (Get-Date).AddSeconds(5)
    while ((Get-Date) -lt $deadline) {
        $remaining = Get-PortListenerPids -Ports @($BackendPort, $FrontendPort)
        if ($remaining.Count -eq 0) {
            break
        }
        Start-Sleep -Milliseconds 250
    }

    $stillOpen = Get-PortListenerPids -Ports @($BackendPort, $FrontendPort)
    if (Test-Path -LiteralPath $PidsFile) {
        Remove-Item -LiteralPath $PidsFile -Force -ErrorAction SilentlyContinue
    }

    if ($stillOpen.Count -gt 0) {
        Write-Host "[ERROR] Ports $BackendPort/$FrontendPort are still occupied by PID(s): $($stillOpen -join ', ')." -ForegroundColor Red
        return 1
    }

    if ($killed.Count -eq 0) {
        Write-Host "[OK] AI Delivery Platform was not running (ports $BackendPort & $FrontendPort are free)." -ForegroundColor Green
    } else {
        Write-Host "[OK] AI Delivery Platform stopped (ports $BackendPort & $FrontendPort are free)." -ForegroundColor Green
    }
    return 0
}

function Show-PlatformStatus {
    $bePids = Get-PortListenerPids -Ports @($BackendPort)
    $fePids = Get-PortListenerPids -Ports @($FrontendPort)
    $beOk = Test-HttpEndpoint -Url $BackendHealthUrl -MustContain '"ok"'
    $feOk = Test-HttpEndpoint -Url $FrontendUrl
    $pxOk = Test-HttpEndpoint -Url $FrontendProxyHealthUrl -MustContain '"ok"'

    $beState = if ($beOk) { "HEALTHY" } elseif ($bePids.Count -gt 0) { "UNHEALTHY" } else { "STOPPED" }
    $feState = if ($feOk) { "HEALTHY" } elseif ($fePids.Count -gt 0) { "UNHEALTHY" } else { "STOPPED" }
    $pxState = if ($pxOk) { "OK" } else { "FAIL" }

    Write-Host "=== AI Delivery Platform Status ==="
    Write-Host ("Backend  ({0}) : {1} | PIDs: {2} | {3}" -f $BackendPort, $beState, ($(if ($bePids.Count -gt 0) { $bePids -join ',' } else { '-' })), $BackendHealthUrl)
    Write-Host ("Frontend ({0}) : {1} | PIDs: {2} | {3}" -f $FrontendPort, $feState, ($(if ($fePids.Count -gt 0) { $fePids -join ',' } else { '-' })), $FrontendUrl)
    Write-Host ("Vite /api Proxy  : {0}" -f $pxState)
    Write-Host ("Logs & PIDs Dir  : {0}" -f $StateDir)

    if ($beOk -and $feOk -and $pxOk) {
        return 0
    }
    return 1
}

function Start-PlatformServices {
    $pythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
    $frontendPkg = Join-Path $FrontendDir "package.json"
    $frontendModules = Join-Path $FrontendDir "node_modules"
    $viteBin = Join-Path $FrontendDir "node_modules\vite\bin\vite.js"

    if (-not (Test-Path -LiteralPath $pythonExe)) {
        Write-Host "[ERROR] Backend virtual environment not found: $pythonExe" -ForegroundColor Red
        Write-Host "        Run backend venv setup before launching." -ForegroundColor Yellow
        return 1
    }
    if (-not (Test-Path -LiteralPath $frontendPkg) -or (-not (Test-Path -LiteralPath $frontendModules))) {
        Write-Host "[ERROR] Frontend dependencies not found in: $frontendModules" -ForegroundColor Red
        Write-Host "        Run npm install in '$FrontendDir' before launching." -ForegroundColor Yellow
        return 1
    }

    $nodeCmd = Get-Command node.exe -ErrorAction SilentlyContinue
    if ($null -eq $nodeCmd) {
        $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    }
    if ($null -eq $nodeCmd) {
        Write-Host "[ERROR] node.exe was not found on PATH." -ForegroundColor Red
        return 1
    }

    if (Test-PlatformHealthy) {
        Write-Host "[OK] AI Delivery Platform is already running." -ForegroundColor Green
        Write-Host "     Frontend : $FrontendUrl"
        Write-Host "     API Docs : $BackendDocsUrl"
        Write-Host "     Logs Dir : $StateDir"
        if (-not $NoBrowser) {
            Start-Process $FrontendUrl | Out-Null
        }
        return 0
    }

    $existingPids = Get-PortListenerPids -Ports @($BackendPort, $FrontendPort)
    if ($existingPids.Count -gt 0) {
        Write-Host "[INFO] Found stale/partial listener(s) on ports $BackendPort/$FrontendPort (PID: $($existingPids -join ', ')). Cleaning up..." -ForegroundColor Yellow
        $cleanupCode = Stop-PlatformServices
        if ($cleanupCode -ne 0) {
            return $cleanupCode
        }
    }

    Write-Host "[INFO] Starting Backend on http://${BackendHost}:${BackendPort} ..."
    $backendArgs = @("-m", "uvicorn", "app.main:app", "--host", $BackendHost, "--port", "$BackendPort")
    $backendProc = Start-Process -FilePath $pythonExe `
        -ArgumentList $backendArgs `
        -WorkingDirectory $BackendDir `
        -WindowStyle Hidden `
        -PassThru `
        -RedirectStandardOutput $BackendOutLog `
        -RedirectStandardError $BackendErrLog

    Write-Host "[INFO] Starting Frontend on http://${FrontendHost}:${FrontendPort} ..."
    if (Test-Path -LiteralPath $viteBin) {
        $frontendArgs = @("`"$viteBin`"", "--host", $FrontendHost, "--port", "$FrontendPort", "--strictPort")
        $frontendProc = Start-Process -FilePath $nodeCmd.Source `
            -ArgumentList $frontendArgs `
            -WorkingDirectory $FrontendDir `
            -WindowStyle Hidden `
            -PassThru `
            -RedirectStandardOutput $FrontendOutLog `
            -RedirectStandardError $FrontendErrLog
    } else {
        $frontendProc = Start-Process -FilePath "cmd.exe" `
            -ArgumentList @("/c", "npm.cmd run dev") `
            -WorkingDirectory $FrontendDir `
            -WindowStyle Hidden `
            -PassThru `
            -RedirectStandardOutput $FrontendOutLog `
            -RedirectStandardError $FrontendErrLog
    }

    $meta = [ordered]@{
        backend_pid  = $backendProc.Id
        frontend_pid = $frontendProc.Id
        started_at   = (Get-Date).ToUniversalTime().ToString("o")
        backend_url  = "http://${BackendHost}:${BackendPort}"
        frontend_url = "http://${FrontendHost}:${FrontendPort}"
        log_dir      = $StateDir
    }
    $metaJson = $meta | ConvertTo-Json -Depth 3
    [System.IO.File]::WriteAllText($PidsFile, $metaJson, (New-Object System.Text.UTF8Encoding($false)))

    Write-Host "[INFO] Waiting for health checks (timeout: ${WaitSeconds}s)..."
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    $ready = $false

    while ((Get-Date) -lt $deadline) {
        $backendProc.Refresh()
        $frontendProc.Refresh()

        if ($backendProc.HasExited) {
            Write-Host "[ERROR] Backend exited unexpectedly (exit code $($backendProc.ExitCode))." -ForegroundColor Red
            Show-LogTail -Label "Backend stderr" -Path $BackendErrLog
            Show-LogTail -Label "Backend stdout" -Path $BackendOutLog
            [void](Stop-PlatformServices)
            return 1
        }
        if ($frontendProc.HasExited) {
            Write-Host "[ERROR] Frontend exited unexpectedly (exit code $($frontendProc.ExitCode))." -ForegroundColor Red
            Show-LogTail -Label "Frontend stderr" -Path $FrontendErrLog
            Show-LogTail -Label "Frontend stdout" -Path $FrontendOutLog
            [void](Stop-PlatformServices)
            return 1
        }

        if (Test-PlatformHealthy) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 350
    }

    if (-not $ready) {
        Write-Host "[ERROR] Timed out waiting for platform health checks after ${WaitSeconds}s." -ForegroundColor Red
        Show-LogTail -Label "Backend stderr" -Path $BackendErrLog
        Show-LogTail -Label "Frontend stderr" -Path $FrontendErrLog
        [void](Stop-PlatformServices)
        return 1
    }

    Write-Host "[OK] AI Delivery Platform started successfully!" -ForegroundColor Green
    Write-Host "     Frontend : $FrontendUrl"
    Write-Host "     API Docs : $BackendDocsUrl"
    Write-Host "     PIDs     : Backend=$($backendProc.Id), Frontend=$($frontendProc.Id)"
    Write-Host "     Logs Dir : $StateDir"

    if (-not $NoBrowser) {
        Start-Process $FrontendUrl | Out-Null
    }
    return 0
}

switch ($Action) {
    "start"   { $code = Start-PlatformServices }
    "stop"    { $code = Stop-PlatformServices }
    "status"  { $code = Show-PlatformStatus }
    "restart" {
        $stopCode = Stop-PlatformServices
        if ($stopCode -ne 0) {
            $code = $stopCode
        } else {
            $code = Start-PlatformServices
        }
    }
}

exit $code
