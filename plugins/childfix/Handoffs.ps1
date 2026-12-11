[CmdletBinding()]
param([ValidateSet('Status','Emit','Scoped','Brief','Off')][string]$Mode = 'Status')
$ErrorActionPreference = 'Stop'
$profileDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
$path = Join-Path $profileDir '.childfix-handoffs'

if ($Mode -in 'Scoped','Brief','Off') {
    [void][IO.Directory]::CreateDirectory($profileDir)
    $tmp = Join-Path $profileDir ([Guid]::NewGuid().ToString('N') + '.tmp')
    try {
        [IO.File]::WriteAllText($tmp, [Globalization.CultureInfo]::InvariantCulture.TextInfo.ToTitleCase($Mode.ToLowerInvariant()))
        try { [IO.File]::Move($tmp, $path) }
        catch [IO.IOException] {
            if (![IO.File]::Exists($path)) { throw }
            [IO.File]::Replace($tmp, $path, [System.Management.Automation.Language.NullString]::Value)
        }
    } finally { [IO.File]::Delete($tmp) }
}

$choice = if ([IO.File]::Exists($path)) { [IO.File]::ReadAllText($path) } else { 'Unconfigured' }
if ($Mode -ne 'Emit') {
    if ($choice -cnotin 'Scoped','Brief','Off','Unconfigured') { throw 'Unknown ChildFix handoff preference. Choose a mode again.' }
    $choice
    return
}
if ($choice -cnotin 'Scoped','Brief') { return }
'For authorized delegation, batch related tasks. Prefer fork_turns="none" with the goal, paths, essential decisions and an acceptance check. Use full history when a short handoff would omit essential context or the user requests it. Follow the available spawn tool schema. If it cannot create a fresh worker, keep the task local or explain the need for full history.'
if ($choice -ceq 'Brief') {
    'Keep worker reports to findings, evidence and unresolved questions. Preserve exact identifiers, commands, conditions and uncertainty. Use this style only for internal handoffs.'
}
