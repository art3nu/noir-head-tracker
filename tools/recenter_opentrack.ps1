# Clear opentrack's own centre by cycling its tracking: Stop, then Start.
#
# opentrack adopts whatever pose it sees when tracking starts as its zero. If
# that happened while the phone was badly placed, every later correction on our
# side is added to a wrong origin - measured on 2026-08-04: an exact zero from
# us still came out as yaw -14, pitch -43, roll -21 at the game. Stop+Start
# brought all three to 0.0.
#
# Buttons are driven with UIA InvokePattern, which works. Combo boxes are not:
# SelectionItemPattern.Select() only highlights and reverts on collapse, so
# every other opentrack setting in this project goes through its ini instead.
#
# Deliberately does NOT restart opentrack.exe - a running game holds its
# TrackIR client, and dropping that costs a game restart too.

Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$p = Get-Process opentrack -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $p) {
    Write-Output "      opentrack is not running - skipped"
    exit 0
}

$root = [System.Windows.Automation.AutomationElement]::RootElement
$main = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, (New-Object System.Windows.Automation.AndCondition(
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $p.Id)),
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'QMainWindow')))))
if (-not $main) {
    Write-Output "      opentrack window not reachable - skipped"
    exit 0
}

$btns = $main.FindAll([System.Windows.Automation.TreeScope]::Descendants,
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)))

function Invoke-Btn([string]$needle) {
    for ($i = 0; $i -lt $btns.Count; $i++) {
        $b = $btns.Item($i)
        if ($b.Current.AutomationId -like "*$needle*" -and $b.Current.IsEnabled) {
            $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
            return $true
        }
    }
    return $false
}

if (Invoke-Btn "btnStopTracker") { Start-Sleep -Seconds 2 }
if (Invoke-Btn "btnStartTracker") {
    Start-Sleep -Seconds 3
    Write-Output "      opentrack re-centred"
} else {
    Write-Output "      could not press Start in opentrack - do it by hand"
}
