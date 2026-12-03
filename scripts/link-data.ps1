# Make data\ and work\ in the repo point at the folders that hold the data (directory symlinks, ignored by git).
#   powershell -ExecutionPolicy Bypass -File scripts\link-data.ps1                     # default D:\House-Price-Project
#   powershell -ExecutionPolicy Bypass -File scripts\link-data.ps1 -Root E:\hpx-data   # somewhere else
# Needs Windows Developer Mode (or an admin prompt) for symlinks. Dropbox syncs a symlink as a link, not the files
# behind it. Remove a link with `cmd /c rmdir data`, never Remove-Item -Recurse (Windows PowerShell 5.1 follows the
# link and deletes the data itself).
param([string]$Root = "D:\House-Price-Project")

$repo = Split-Path -Parent $PSScriptRoot
foreach ($name in "data", "work") {
    $link = Join-Path $repo $name
    $target = Join-Path $Root $name
    if (-not (Test-Path $target)) { New-Item -ItemType Directory -Force $target | Out-Null }
    $item = Get-Item $link -Force -ErrorAction SilentlyContinue
    if ($item -and $item.LinkType) {
        if ("$($item.Target)" -eq $target) { Write-Output "$name -> $target (already)"; continue }
        cmd /c rmdir "$link"                          # removes the link only
    } elseif ($item) {
        Write-Error "$link is a real folder, not a link: move its contents to $target first"; exit 1
    }
    cmd /c mklink /D "$link" "$target" | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Error "Could not make $link (turn on Developer Mode or run as admin)"; exit 1 }
    Write-Output "$name -> $target"
}
