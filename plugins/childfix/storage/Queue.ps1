[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ProfilePath,
    [Parameter(Mandatory)][string]$Store,
    [Parameter(Mandatory,ParameterSetName='All')][switch]$ReclaimVerified,
    [Parameter(Mandatory,ParameterSetName='New')][switch]$NewChatsOnly,
    [string]$PythonPath,
    [string]$Dependencies,
    [string]$ReopenAppId,
    [switch]$NoWait
)
$ErrorActionPreference = 'Stop'
if (!$ReclaimVerified -and !$NewChatsOnly) { throw 'Choose the storage mode before queuing setup.' }
$profileDir = (Resolve-Path -LiteralPath $ProfilePath).ProviderPath
$storeDir = (Resolve-Path -LiteralPath $Store).ProviderPath
$control = Join-Path $profileDir '.childfix-cutover'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
. (Join-Path $PSScriptRoot 'TaskNames.ps1')
$taskName = "Oedipus verified rollout migration $sid$(Get-ChildFixProfileSuffix $profileDir)"
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing -and $existing.State -eq 'Running') { throw 'Migration task is already running.' }
$python = if ($PythonPath) { (Resolve-Path -LiteralPath $PythonPath).ProviderPath } else { (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source }
$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (!(Test-Path -LiteralPath $pythonw -PathType Leaf)) { throw 'Windows CPython with pythonw.exe is required.' }
& $python (Join-Path $PSScriptRoot 'cutover.py') links $profileDir $storeDir
if ($LASTEXITCODE -ne 0) { throw 'Check the provider and provision the directory links first.' }
& icacls.exe $storeDir /inheritance:r /grant:r ("*{0}:(OI)(CI)F" -f $sid) '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not restrict the store to its owner and Windows administrators.' }
$files = @('job.py','cutover.py','history.py','migrate.py','store.py','retained.py','Provider.ps1','TaskNames.ps1')
$hashes = foreach ($file in $files) { (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $file)).Hash }
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $bytes = $sha.ComputeHash([Text.Encoding]::ASCII.GetBytes(($hashes -join '')))
    $version = ([BitConverter]::ToString($bytes)).Replace('-','').Substring(0,24)
} finally { $sha.Dispose() }
$runtime = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) "Oedipus\ChildFix\migration\$version"
[void][IO.Directory]::CreateDirectory($runtime)
for ($i=0; $i -lt $files.Count; $i++) {
    $dest = Join-Path $runtime $files[$i]
    if (!(Test-Path -LiteralPath $dest)) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $files[$i]) -Destination $dest }
    if ((Get-FileHash -LiteralPath $dest).Hash -cne $hashes[$i]) { throw 'Migration copy failed verification.' }
}
$argsText = '"{0}" "{1}" "{2}"' -f (Join-Path $runtime 'job.py'),$profileDir,$storeDir
if ($NewChatsOnly) { $argsText += ' --mode new' }
if ($Dependencies) {
    $deps = (Resolve-Path -LiteralPath $Dependencies).ProviderPath
    $argsText += ' --deps "{0}"' -f $deps
}
if ($ReopenAppId) {
    if ($ReopenAppId -notmatch '^OpenAI\.Codex_[a-z0-9]+!App$') { throw 'Unexpected Desktop app ID.' }
    $argsText += ' --reopen "{0}"' -f $ReopenAppId
}
$run = New-ScheduledTaskAction -Execute $pythonw -Argument $argsText
$principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $sid
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
[void](Register-ScheduledTask -TaskName $taskName -Action $run -Principal $principal -Settings $settings -Trigger $trigger -Force)
$started = [DateTimeOffset]::UtcNow
Start-ScheduledTask -TaskName $taskName
Write-Output (Join-Path $control 'status.json')
if (!$NoWait -and [Environment]::UserInteractive -and ![Console]::IsOutputRedirected) {
    Write-Host 'Following migration progress. Ctrl+C closes the display and the worker continues.'
    & (Join-Path $PSScriptRoot 'Watch-Migration.ps1') -ProfilePath $profileDir -StartedAfter $started
}
