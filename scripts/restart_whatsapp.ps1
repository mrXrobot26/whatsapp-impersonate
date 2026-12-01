<#
Restart WhatsApp Desktop (Microsoft Store version).
  -Mode cdp     close it, reopen it with a local DevTools port (default 9333) for the skill's scripts
  -Mode normal  close it, reopen it the normal way (debug port closed) - always finish with this
  -Mode status  only report
Run: powershell -NoProfile -ExecutionPolicy Bypass -File restart_whatsapp.ps1 -Mode cdp
#>
param([ValidateSet('cdp', 'normal', 'status')][string]$Mode = 'status', [int]$Port = 9333)

$pkg = Get-AppxPackage -Name 5319275A.WhatsAppDesktop | Select-Object -First 1
if (-not $pkg) { 'WhatsApp Desktop (Microsoft Store) is not installed'; exit 1 }
$family = $pkg.PackageFamilyName
$exe = Join-Path $pkg.InstallLocation 'WhatsApp.Root.exe'

function Test-DebugPort { [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) }
function Test-Running { [bool](Get-Process WhatsApp.Root -ErrorAction SilentlyContinue) }

function Stop-WhatsApp {
    $p = Get-Process WhatsApp.Root -ErrorAction SilentlyContinue
    if (-not $p) { return }
    $p | ForEach-Object { [void]$_.CloseMainWindow() }
    try { $p | Wait-Process -Timeout 8 -ErrorAction Stop } catch { }
    $p = Get-Process WhatsApp.Root -ErrorAction SilentlyContinue
    if ($p) {
        $p | Stop-Process -Force -Confirm:$false
        try { $p | Wait-Process -Timeout 10 -ErrorAction Stop } catch { }
    }
    for ($i = 0; $i -lt 20 -and (Test-Running); $i++) { Start-Sleep -Milliseconds 500 }
}

if ($Mode -eq 'status') {
    "running: $(Test-Running) | debug port $Port open: $(Test-DebugPort)"
    exit 0
}

Stop-WhatsApp
"closed: $(-not (Test-Running))"

if ($Mode -eq 'cdp') {
    Invoke-CommandInDesktopPackage -PackageFamilyName $family -AppId App -Command cmd.exe `
        -Args "/c set WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=$Port&& start `"`" `"$exe`""
    $ok = $false
    for ($i = 0; $i -lt 60; $i++) {
        try {
            $null = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://127.0.0.1:$Port/json/version"
            $ok = $true
            break
        } catch { Start-Sleep -Milliseconds 500 }
    }
    "debug port up: $ok"
} else {
    Start-Process explorer.exe "shell:AppsFolder\$family!App"
    for ($i = 0; $i -lt 30 -and -not (Test-Running); $i++) { Start-Sleep -Milliseconds 500 }
    Start-Sleep -Seconds 2
    "running: $(Test-Running) | debug port $Port open: $(Test-DebugPort)"
}
