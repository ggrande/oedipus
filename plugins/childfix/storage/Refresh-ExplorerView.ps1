param([ValidatePattern('^[D-Z]$')][string]$Letter, [string]$Share)
$ErrorActionPreference = 'Stop'
$root = "${Letter}:\"
$mounts = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\MountPoints2'
$label = 'Codex Oedipus Storage'
$current = Get-Item -LiteralPath (Join-Path $mounts $Share.Replace('\','#'))
if ($current.GetValue('_LabelFromReg') -cne $label) { return }
$shell = New-Object -ComObject Shell.Application
foreach ($window in $shell.Windows()) {
    if ($window.Document.Folder.Self.Path -ine '::{20D04FE0-3AEA-1069-A2D8-08002B30309D}') { continue }
    $item = $window.Document.Folder.Items() | Where-Object Path -eq $root | Select-Object -First 1
    if (!$item) { continue }
    # The open Explorer process can retain the old UNC even when WNet and a
    # fresh shell namespace already resolve the current share on this letter.
    if ($item.Name -match '^([0-9a-f]{24}) \(\\\\childfix-local\) \([A-Z]:\)$') {
        $key = Get-Item -LiteralPath (Join-Path $mounts ('##childfix-local#' + $Matches[1])) -ErrorAction SilentlyContinue
        if ($key -and !$key.GetValue('_LabelFromReg') -and $key.GetValue('OedipusLabelOwner',$Share) -ieq $Share) {
            $key | New-ItemProperty -Name OedipusLabelOwner -Value $Share -PropertyType String -Force | Out-Null
            $item.Name = $label
        }
    } elseif ($item.Name -ieq (($Share.Split('\')[-1]) + " (\\localhost) (${Letter}:)")) {
        $item.Name = $label
    }
    $window.Refresh()
}
