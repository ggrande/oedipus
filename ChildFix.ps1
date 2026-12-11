[CmdletBinding()]
param([Parameter(Position=0)][ValidateSet('Install','Setup','Status','Refresh','Uninstall')][string]$Action='Status',
      [ValidateSet('New','All')][string]$StorageMode,
      [ValidateSet('Scoped','Brief','Off')][string]$HandoffMode)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'plugins\childfix\Compatibility.ps1')
$cli = Get-ChildFixCli
if ($Action -eq 'Install') {
    $market = & $cli plugin marketplace add ggrande/oedipus --ref main --json
    if ($LASTEXITCODE -ne 0) { throw 'Marketplace installation failed.' }
    if (($market | Out-String | ConvertFrom-Json).alreadyAdded) {
        & $cli plugin marketplace upgrade oedipus
        if ($LASTEXITCODE -ne 0) { throw 'Marketplace refresh failed.' }
    }
    & $cli plugin add childfix@oedipus
    if ($LASTEXITCODE -ne 0) { throw 'Plugin installation failed.' }
}
$raw = & $cli plugin list --marketplace oedipus --json
if ($LASTEXITCODE -ne 0) { throw 'Could not read the installed ChildFix plugin.' }
$installed = @(($raw | Out-String | ConvertFrom-Json).installed | Where-Object pluginId -eq 'childfix@oedipus')
$runner = Join-Path $PSScriptRoot 'plugins\childfix\ChildFix.ps1'
if ($installed.Count) {
    $v = $installed[0].version
    if ($v -notmatch '\A[A-Za-z0-9][A-Za-z0-9._-]*\z') { throw 'Invalid installed version.' }
    $codexProfile = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
    $runner = Join-Path $codexProfile "plugins\cache\oedipus\childfix\$v\ChildFix.ps1"
}
if ($Action -eq 'Uninstall') {
    if (Test-Path -LiteralPath $runner) { & $runner -Action RemoveIntegration }
    if ($installed.Count) {
        & $cli plugin remove childfix@oedipus
        if ($LASTEXITCODE -ne 0) { throw 'Plugin removal failed.' }
    }
    $sources = & $cli plugin marketplace list --json
    if ($LASTEXITCODE -ne 0) { throw 'Could not check the registered marketplace.' }
    $sourceInfo = $sources | Out-String | ConvertFrom-Json
    if (@($sourceInfo.marketplaces | Where-Object name -eq 'oedipus').Count) {
        & $cli plugin marketplace remove oedipus
        if ($LASTEXITCODE -ne 0) { throw 'Marketplace removal failed.' }
    }
    return
}
if ($Action -in 'Install','Setup') {
    if ($installed.Count -ne 1 -or !$installed[0].enabled) { throw 'Enable ChildFix before running setup.' }
    $root = Split-Path $runner
    $setup = Join-Path $root 'Setup-Storage.ps1'
    if (!(Test-Path -LiteralPath $setup)) { throw 'The selected marketplace is serving the compatibility-only plugin. Install the shared-storage preview ref.' }
    $handoffs = Join-Path $root 'Handoffs.ps1'
    $handoffOnly = $HandoffMode -and !$StorageMode
    if (Test-Path -LiteralPath $handoffs) {
        $saved = & $handoffs -Mode Status
        if (!$HandoffMode -and $saved -eq 'Unconfigured' -and [Environment]::UserInteractive -and ![Console]::IsInputRedirected) {
            $pick = Read-Host 'Choose Scoped for scoped handoffs, Brief for scoped handoffs with terse worker replies, Off for Codex defaults, or Enter to defer'
            if ($pick -in 'Scoped','Brief','Off') { $HandoffMode = $pick }
        }
        if ($HandoffMode) {
            $saved = & $handoffs -Mode $HandoffMode
            Write-Output "ChildFix handoffs: $saved. Review ChildFix in Codex Settings > Hooks if prompted."
        }
    } elseif ($HandoffMode) { throw 'Upgrade ChildFix to a version that supports handoffs.' }
    if ($handoffOnly) { return }
    $current = (& $setup -Mode Inspect | Out-String | ConvertFrom-Json)
    if ($current.state -eq 'needs-repair') { & $setup -Mode Repair; return }
    if (!$StorageMode -and $current.mode) { $StorageMode = $current.mode }
    if (!$StorageMode -and [Environment]::UserInteractive -and ![Console]::IsInputRedirected) {
        $choice = Read-Host 'Choose 1 for only new chats (existing histories stay on NTFS), 2 for all chats (each original is reclaimed after verification), or Enter to defer'
        if ($choice -eq '1') { $StorageMode = 'New' } elseif ($choice -eq '2') { $StorageMode = 'All' }
    }
    if ($StorageMode) { & $setup -Mode $StorageMode }
    else { 'In Codex Desktop, open ChildFix and choose Set up to select which chats to convert.' }
    return
}
if (!(Test-Path -LiteralPath $runner)) { throw 'ChildFix is not installed in this Codex profile.' }
& $runner -Action $Action
