# sync_project.ps1 - copy the Unity project, Blender files and a dataset sample from the Desktop work
# folders into this repo, ready to commit. Safe to run again before every push.
#   powershell -ExecutionPolicy Bypass -File tools\sync_project.ps1
# Optional: -Desktop "D:\Other\Desktop" if the work folders live somewhere else.
param([string]$Desktop = [Environment]::GetFolderPath('Desktop'))

$ErrorActionPreference = 'Stop'
$Repo = Split-Path $PSScriptRoot -Parent
$UnitySrc = Join-Path $Desktop 'Cafe_Unity_Sim\Cafe_Unity_Sim'
$BlendSrc = Join-Path $Desktop 'Cafe_Agent\Blender'
$DataSrc  = Join-Path $Desktop 'Cafe_YOLO_Dataset'

function Copy-Mirror($src, $dst, [string[]]$xd = @()) {
    if (-not (Test-Path $src)) { Write-Warning "missing: $src"; return }
    $a = @($src, $dst, '/MIR', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/R:1', '/W:1')
    if ($xd.Count) { $a += '/XD'; $a += $xd }
    robocopy @a | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed: $src" }
}

# 1) Unity: only the folders Unity needs (Library/Temp/Logs are rebuilt by Unity)
$UnityDst = Join-Path $Repo 'unity\Cafe_Unity_Sim'
foreach ($d in 'Assets', 'Packages', 'ProjectSettings') {
    Copy-Mirror (Join-Path $UnitySrc $d) (Join-Path $UnityDst $d) @('_Recovery')
}
# The Unity<->Claude MCP bridge is a local dev tool (absolute F:\ path): drop it from the repo copy.
foreach ($f in 'Packages\manifest.json', 'Packages\packages-lock.json') {
    $p = Join-Path $UnityDst $f
    if (Test-Path $p) {
        $t = [IO.File]::ReadAllText($p)
        if ($f -like '*manifest*') {
            $t = $t -replace '\s*"com\.coplaydev\.unity-mcp"\s*:\s*"[^"]*",', ''
        } else {
            $t = $t -replace '(?s)\s*"com\.coplaydev\.unity-mcp"\s*:\s*\{.*?\n    \},', ''
        }
        [IO.File]::WriteAllText($p, $t, (New-Object Text.UTF8Encoding $false))
    }
}

# 2) Blender: the working .blend files + every script (no backups, no .blend1)
$BlendDst = Join-Path $Repo 'blender'
New-Item -ItemType Directory -Force $BlendDst | Out-Null
foreach ($b in 'Cafe_v2.blend', 'Charecters.blend', 'Menu_Unified.blend', 'Vehicles.blend') {
    $p = Join-Path $BlendSrc $b
    if (Test-Path $p) { Copy-Item $p $BlendDst -Force } else { Write-Warning "missing: $p" }
}
Get-ChildItem $BlendSrc -Filter *.py | Where-Object { $_.Name -notlike '_*' } | Copy-Item -Destination $BlendDst -Force
foreach ($md in 'cafe_layout.md', 'agent_chores_contract.md') {
    foreach ($dir in (Join-Path $Desktop 'Cafe_Unity_Sim'), (Join-Path $Desktop 'Cafe_Agent')) {
        $p = Join-Path $dir $md
        if (Test-Path $p) { Copy-Item $p (Join-Path $Repo 'docs\contracts') -Force; break }
    }
}

# 3) Dataset: config + 40 sample images with labels (the full set goes to a GitHub Release zip)
$DataDst = Join-Path $Repo 'dataset'
if (Test-Path $DataSrc) {
    New-Item -ItemType Directory -Force "$DataDst\sample\images", "$DataDst\sample\labels" | Out-Null
    Copy-Item "$DataSrc\classes.txt" $DataDst -Force
    (Get-Content "$DataSrc\data.yaml") -replace '^path:.*', 'path: .   # folder that holds images/ and labels/' |
        Set-Content "$DataDst\data.yaml" -Encoding utf8
    $imgs = Get-ChildItem "$DataSrc\images" -Recurse -File -Include *.jpg, *.png | Sort-Object Name | Select-Object -First 40
    foreach ($i in $imgs) {
        Copy-Item $i.FullName "$DataDst\sample\images" -Force
        $lbl = Get-ChildItem "$DataSrc\labels" -Recurse -Filter ($i.BaseName + '.txt') | Select-Object -First 1
        if ($lbl) { Copy-Item $lbl.FullName "$DataDst\sample\labels" -Force }
    }
    $zip = Join-Path $Repo 'release\Cafe_YOLO_Dataset.zip'
    if (-not (Test-Path $zip)) {
        New-Item -ItemType Directory -Force (Split-Path $zip) | Out-Null
        Write-Host "Zipping full dataset for a GitHub Release (one time) ..."
        Compress-Archive -Path "$DataSrc\images", "$DataSrc\labels", "$DataSrc\data.yaml", "$DataSrc\classes.txt" -DestinationPath $zip
    }
}

Write-Host "Done. Repo: $Repo"
Write-Host "Unity  -> unity\Cafe_Unity_Sim   Blender -> blender\   Dataset sample -> dataset\   Full dataset zip -> release\ (not committed)"
