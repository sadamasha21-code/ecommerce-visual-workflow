$ErrorActionPreference = 'Stop'
# PowerShell passes bare comma-separated tokens to .ps1 files as arrays.
# Only the options documented as lists may be joined into a single CLI argument.
$studioArguments = [System.Collections.Generic.List[string]]::new()
foreach ($item in $args) {
    if ($item -is [Array]) {
        if ($studioArguments.Count -eq 0 -or $studioArguments[-1] -notin @('--roles', '--platforms', '--categories')) {
            throw "需要单个参数。带逗号的文本或路径请加引号。"
        }
        $studioArguments.Add(($item -join ','))
    } else {
        $studioArguments.Add([string]$item)
    }
}
$bundledPython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
$interpreters = @($env:STUDIO_PYTHON, $bundledPython)
$interpreters += @(Get-Command python -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source })
$probe = "from PIL import Image; assert hasattr(Image, 'Resampling')"
$detailOnly = $args.Count -gt 0 -and $args[0] -in @('detail-draft', 'detail-render', 'detail-batch')
$basicProbe = $probe
if ($detailOnly -or ($args.Count -gt 0 -and $args[0] -in @('batch', 'deliver'))) {
    $probe += "; import sys, numpy; assert sys.version_info >= (3,9)"
}
foreach ($interpreter in $interpreters) {
    if ($interpreter -and (Test-Path -LiteralPath $interpreter)) {
        & $interpreter -B -c $probe 2>$null
        if ($LASTEXITCODE -eq 0) {
            & $interpreter -B -X utf8 (Join-Path $PSScriptRoot 'studio.py') @studioArguments
            exit $LASTEXITCODE
        }
    }
}
# A standalone gallery can still run on Pillow without NumPy.
if ($detailOnly) {
    foreach ($interpreter in $interpreters) {
        if ($interpreter -and (Test-Path -LiteralPath $interpreter)) {
            & $interpreter -B -c $basicProbe 2>$null
            if ($LASTEXITCODE -eq 0) {
                & $interpreter -B -X utf8 (Join-Path $PSScriptRoot 'studio.py') @studioArguments
                exit $LASTEXITCODE
            }
        }
    }
}
throw '需要 Python 和 Pillow。batch、deliver 和完整交付的详情页还需要 Python 3.9+ 与 NumPy。可用 STUDIO_PYTHON 指定解释器。'
