param(
    [string]$ToolsScript = 'D:\Codex\applianceloop-tools\Enable-ApplianceLoop.ps1'
)

$ErrorActionPreference = 'Stop'
$repository = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$engineering = Join-Path $repository 'desktop-appliance-loop'
if (Test-Path -LiteralPath $ToolsScript) {
    & $ToolsScript -IsolateCache
}
$appliancePort = 8000
$portFile = Join-Path $engineering 'port.local'
if ($env:IIINNOW_APPLIANCE_PORT) { $appliancePort = [int]$env:IIINNOW_APPLIANCE_PORT }
elseif (Test-Path -LiteralPath $portFile) { $appliancePort = [int](Get-Content -LiteralPath $portFile -Raw) }
$env:IIINNOW_APPLIANCE_PORT = [string]$appliancePort
$python = Join-Path $engineering '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) {
    $python = Get-Command python -CommandType Application | Select-Object -First 1 -ExpandProperty Source
}
if (!$env:PLATFORM_TOKEN) { $env:PLATFORM_TOKEN = $env:IIINNOW_APPLIANCE_TOKEN }
if (!$env:PLATFORM_TOKEN) { throw 'Set PLATFORM_TOKEN before starting the workbench. Use it in the engineering token dialog.' }
if (!$env:PLATFORM_DATA) {
    $env:PLATFORM_DATA = Join-Path $engineering 'server\data'
}
$logs = Join-Path $env:PLATFORM_DATA 'service-logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null

function Start-WorkbenchService {
    param(
        [string]$Name,
        [int]$Port,
        [string]$Marker,
        [string]$Directory,
        [string[]]$ProcessArguments
    )

    $url = "http://127.0.0.1:$Port/"
    & $python -c 'import socket, sys; socket.create_connection(("127.0.0.1", int(sys.argv[1])), 0.5).close()' $Port 2>$null
    if ($LASTEXITCODE -eq 0) {
        $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 4 -Uri $url
        if (!$response.Content.Contains($Marker)) {
            throw "Port $Port is already serving a different application."
        }
        return
    }

    $stderr = Join-Path $logs "$Name.err.log"
    $process = Start-Process -FilePath $python -ArgumentList $ProcessArguments -WorkingDirectory $Directory -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logs "$Name.log") -RedirectStandardError $stderr
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri $url
            if ($response.Content.Contains($Marker)) { return }
        } catch {
            if ($process.HasExited) { break }
        }
        Start-Sleep -Milliseconds 350
    }
    throw "$Name did not start. See $stderr"
}

Start-WorkbenchService -Name engineering -Port $appliancePort -Marker 'id="projects"' -Directory $engineering `
    -ProcessArguments @('-m', 'uvicorn', 'server.app:app', '--host', '127.0.0.1', '--port', [string]$appliancePort)
Start-WorkbenchService -Name web -Port 8020 -Marker 'id="workspace-nav"' -Directory $repository `
    -ProcessArguments @('web/server.py')

Write-Output 'http://127.0.0.1:8020/'
