param(
    [string]$Target = 'D:\work\Python\Solvable-Minesweeper\user_plugins\desktop_pet'
)

$ErrorActionPreference = 'Stop'

$source = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\desktop_pet')).Path
$targetFull = [System.IO.Path]::GetFullPath($Target)
$allowedRoot = [System.IO.Path]::GetFullPath(
    'D:\work\Python\Solvable-Minesweeper\user_plugins'
)
$allowedPrefix = $allowedRoot + [System.IO.Path]::DirectorySeparatorChar

if (-not $targetFull.StartsWith($allowedPrefix)) {
    throw "Target must stay inside $allowedRoot"
}

New-Item -ItemType Directory -Force -Path $targetFull | Out-Null

& robocopy $source $targetFull /MIR /XD '__pycache__' '.pytest_cache' `
    /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) {
    throw "robocopy failed with exit code $LASTEXITCODE"
}

Write-Host "Synced: $source -> $targetFull"
