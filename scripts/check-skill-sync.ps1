$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$paths = @(
    (Join-Path $root 'skills/regression-check/SKILL.md'),
    (Join-Path $root '.codex/skills/regression-check/SKILL.md'),
    (Join-Path $root '.claude/skills/regression-check/SKILL.md')
)

foreach ($path in $paths) {
    if (-not (Test-Path -LiteralPath $path)) {
        Write-Error "Missing skill file: $path"
    }
}

$expected = [System.IO.File]::ReadAllBytes($paths[0])
for ($index = 1; $index -lt $paths.Count; $index++) {
    $actual = [System.IO.File]::ReadAllBytes($paths[$index])
    if (-not [System.Linq.Enumerable]::SequenceEqual($expected, $actual)) {
        Write-Error "Skill copies differ: $($paths[$index])"
    }
}

Write-Output 'regression-check skill copies are synchronized.'
