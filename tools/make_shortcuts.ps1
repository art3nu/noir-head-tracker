# Put the four shortcuts on the Desktop.
#
# Named so the order of use is obvious from the names alone: SETUP first, then
# the two adjustments, then the tracker itself. A folder of .bat files does not
# tell anyone which to double-click, and the wrong one first is how people end
# up tuning numbers to fix a badly placed phone.

param([string]$Root)

if (-not $Root) { $Root = Split-Path -Parent $PSScriptRoot }
# A stray quote, not a stray backslash, is what actually arrives when a caller
# writes "%~dp0": the trailing backslash escapes the closing quote and this
# receives  D:\path"  . TrimEnd('\') alone left it in place and every Test-Path
# below threw "Illegal characters in path". Strip both, and verify rather than
# trust - a wrong root here fails silently as "missing: SETUP.bat".
$Root = $Root.Trim().TrimEnd('\', '"').TrimStart('"')
if (-not (Test-Path -LiteralPath $Root -PathType Container)) {
    Write-Output ("   bad root: " + $Root)
    Write-Output "   falling back to this script's own folder"
    $Root = Split-Path -Parent $PSScriptRoot
}

$desktop = [Environment]::GetFolderPath('Desktop')
$shell = New-Object -ComObject WScript.Shell

$items = @(
    @{ Name = "Head tracking - SETUP";       File = "SETUP.bat";
       Desc = "Run this first, and again whenever you move the phone" },
    @{ Name = "Head tracking - start";       File = "START.bat";
       Desc = "Start tracking" },
    @{ Name = "Head tracking - re-centre";   File = "CENTER.bat";
       Desc = "Sit straight, hold still - resets both zeros" },
    @{ Name = "Head tracking - sensitivity"; File = "SENSITIVITY.bat";
       Desc = "How far the camera swings for a given head turn" }
)

$made = 0
foreach ($i in $items) {
    $target = Join-Path $Root $i.File
    if (-not (Test-Path $target)) {
        Write-Output ("   missing: " + $i.File)
        continue
    }
    $lnk = $shell.CreateShortcut((Join-Path $desktop ($i.Name + ".lnk")))
    $lnk.TargetPath = $target
    $lnk.WorkingDirectory = $Root
    $lnk.Description = $i.Desc
    $lnk.Save()
    Write-Output ("   " + $i.Name)
    $made++
}

if ($made -eq 0) { exit 1 }
exit 0
