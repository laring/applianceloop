param(
    [string]$ToolsScript = 'D:\Codex\applianceloop-tools\Enable-ApplianceLoop.ps1'
)

$ErrorActionPreference = 'Stop'
$repository = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$engineering = Join-Path $repository 'desktop-appliance-loop'
if (Test-Path -LiteralPath $ToolsScript) {
    & $ToolsScript -IsolateCache
}
$python = Get-Command python -CommandType Application | Select-Object -First 1 -ExpandProperty Source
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

Start-WorkbenchService -Name engineering -Port 8000 -Marker 'id="projects"' -Directory $engineering `
    -ProcessArguments @('-m', 'uvicorn', 'server.app:app', '--host', '127.0.0.1', '--port', '8000')
Start-WorkbenchService -Name web -Port 8020 -Marker 'id="workspace-nav"' -Directory $repository `
    -ProcessArguments @('web/server.py')

Write-Output 'http://127.0.0.1:8020/'
