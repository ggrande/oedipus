[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Register','Start','Stop','Status')][string]$Action,
    [string]$Store,
    [ValidatePattern('^[D-Zd-z]:$')][string]$Drive = 'Z:',
    [string]$PythonPath,
    [string]$ProfilePath = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' })
)
$ErrorActionPreference = 'Stop'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
. (Join-Path $PSScriptRoot 'TaskNames.ps1')
$taskName = "Oedipus rollout storage $sid$(Get-ChildFixProfileSuffix $ProfilePath)"
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($Action -eq 'Register') {
    if (!$Store) { throw 'Specify the initialized private store directory.' }
    $directory = (Resolve-Path -LiteralPath $Store).ProviderPath
    if (!(Test-Path -LiteralPath (Join-Path $directory 'rollouts.sqlite') -PathType Leaf)) {
        throw 'Initialize the store before registering its provider.'
    }
    $python = if ($PythonPath) { (Resolve-Path -LiteralPath $PythonPath).ProviderPath } else { (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source }
    $pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
    if (!(Test-Path -LiteralPath $pythonw -PathType Leaf)) { throw 'Install Windows CPython with pythonw.exe.' }
    $files = @('mount.py','store.py','retained.py','vendor\mfusepy-3.2.0-py3-none-any.whl')
    $hashes = foreach ($file in $files) { (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $file)).Hash }
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $sha.ComputeHash([Text.Encoding]::ASCII.GetBytes(($hashes -join '')))
        $version = ([BitConverter]::ToString($bytes)).Replace('-','').Substring(0,24)
    } finally { $sha.Dispose() }
    $runtime = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) "Oedipus\ChildFix\providers\$version"
    [void][IO.Directory]::CreateDirectory((Join-Path $runtime 'vendor'))
    for ($i=0; $i -lt $files.Count; $i++) {
        $dest = Join-Path $runtime $files[$i]
        if (!(Test-Path -LiteralPath $dest)) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $files[$i]) -Destination $dest }
        if ((Get-FileHash -LiteralPath $dest).Hash -cne $hashes[$i]) { throw 'Provider copy failed verification.' }
    }
    $argsText = '"{0}" --existing "{1}" {2}/' -f (Join-Path $runtime 'mount.py'),$directory,$Drive
    if ($task -and $task.State -eq 'Running') { throw 'Stop the existing provider offline before changing its registration.' }
    $run = New-ScheduledTaskAction -Execute $pythonw -Argument $argsText
    $principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $sid
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    [void](Register-ScheduledTask -TaskName $taskName -Action $run -Principal $principal -Settings $settings -Trigger $trigger -Force)
} elseif (!$task) {
    if ($Action -eq 'Status') { 'unregistered'; return }
    throw 'No rollout provider is registered.'
} elseif ($Action -eq 'Start') {
    Start-ScheduledTask -TaskName $taskName
} elseif ($Action -eq 'Stop') {
    if (Get-Process -Name Codex,ChatGPT -ErrorAction SilentlyContinue) { throw 'Quit Codex Desktop and Codex CLI before stopping the provider.' }
    Stop-ScheduledTask -TaskName $taskName
} else {
    $task | Select-Object TaskName,State,@{Name='LastResult';Expression={(Get-ScheduledTaskInfo -TaskName $taskName).LastTaskResult}},Actions
}
