$ErrorActionPreference='Stop'
$projectRoot=$PSScriptRoot
$pythonCandidates=@(
    (Join-Path $projectRoot '.venv/Scripts/python.exe'),
    (Join-Path $projectRoot '.build-venv/Scripts/python.exe')
)
$pythonPath=$pythonCandidates | Where-Object {Test-Path -LiteralPath $_} | Select-Object -First 1
if(-not $pythonPath){
    $pythonPath=(Get-Command python.exe -ErrorAction Stop).Source
    & $pythonPath -c 'import tkinter, requests, websocket'
    if($LASTEXITCODE -ne 0){throw 'Please install the dependencies in bridge/requirements.txt first.'}
}
$application=Join-Path $projectRoot 'desktop/app.py'
Start-Process -FilePath $pythonPath -ArgumentList @(('"'+$application+'"')) -WorkingDirectory $projectRoot -WindowStyle Hidden
