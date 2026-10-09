param([int]$Port = 4317)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
python -m reviewlab --port $Port
