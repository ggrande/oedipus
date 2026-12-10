[CmdletBinding()]
param([Parameter(Position=0)][ValidateSet('Install','Status','Refresh','Uninstall')][string]$Action='Status')
$ErrorActionPreference = 'Stop'
$cli = (Get-Command codex.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$raw = & $cli plugin list --json
if ($LASTEXITCODE -ne 0) { throw 'Could not read the installed Codex plugins.' }
$installed = @(($raw | Out-String | ConvertFrom-Json).installed | Where-Object pluginId -eq 'childfix@oedipus')
if ($Action -eq 'Install') {
    if ($installed.Count -and $installed[0].enabled) { Write-Output 'ChildFix is already enabled.'; return }
    & $cli plugin marketplace add ggrande/oedipus --ref v0.2.0-preview.1
    if ($LASTEXITCODE -ne 0) { throw 'Marketplace installation failed.' }
    & $cli plugin add childfix@oedipus
    if ($LASTEXITCODE -ne 0) { throw 'Plugin installation failed.' }
    Write-Output 'Open Settings > Hooks in Codex Desktop and review the ChildFix hook to enable periodic repair.'
    return
}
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
if (!(Test-Path -LiteralPath $runner)) { throw 'ChildFix is not installed in this Codex profile.' }
& $runner -Action $Action
