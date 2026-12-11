[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Compatibility.ps1')
$cli = Get-ChildFixCli
$process = New-Object Diagnostics.Process
$process.StartInfo = New-Object Diagnostics.ProcessStartInfo $cli, 'app-server'
$process.StartInfo.UseShellExecute = $false
$process.StartInfo.CreateNoWindow = $true
$process.StartInfo.RedirectStandardInput = $true
$process.StartInfo.RedirectStandardOutput = $true
$process.StartInfo.RedirectStandardError = $true
$process.StartInfo.StandardOutputEncoding = [Text.Encoding]::UTF8
$cwd = (Get-Location -PSProvider FileSystem).ProviderPath
$process.StartInfo.WorkingDirectory = $cwd
$clock = [Diagnostics.Stopwatch]::StartNew()

function Send-Message($message) {
    $bytes = [Text.Encoding]::UTF8.GetBytes(($message | ConvertTo-Json -Depth 6 -Compress) + [char]10)
    $stream = $process.StandardInput.BaseStream
    $stream.Write($bytes, 0, $bytes.Length)
    $stream.Flush()
}
function Read-Reply([int]$id) {
    while ($clock.Elapsed.TotalSeconds -lt 20) {
        $read = $process.StandardOutput.ReadLineAsync()
        if (!$read.Wait([Math]::Max(1, 20000 - [int]$clock.ElapsedMilliseconds))) { break }
        if ($null -eq $read.Result) { throw 'Codex closed its hook inventory.' }
        $message = $read.Result | ConvertFrom-Json
        if ($message.id -eq $id) {
            if ($message.error) { throw "Codex hook inventory failed: $($message.error.message)" }
            return $message.result
        }
    }
    throw 'Codex hook inventory timed out.'
}

$started = $false
try {
    $started = $process.Start()
    $process.BeginErrorReadLine()
    Send-Message @{id=1;method='initialize';params=@{clientInfo=@{name='oedipus_setup';version='1'};capabilities=@{experimentalApi=$true}}}
    [void](Read-Reply 1)
    Send-Message @{method='initialized';params=@{}}
    Send-Message @{id=2;method='hooks/list';params=@{cwds=@($cwd)}}
    $inventory = Read-Reply 2
} finally {
    if ($started -and !$process.HasExited) {
        $process.StandardInput.Close()
        if (!$process.WaitForExit(2000)) { $process.Kill(); $process.WaitForExit() }
    }
    $process.Dispose()
}

$pluginHooks = @($inventory.data | ForEach-Object { $_.hooks } | Where-Object {
    $_.pluginId -ceq 'childfix@oedipus' -and $_.source -ceq 'plugin'
})
$hooks = @($pluginHooks | Where-Object { $_.eventName -ceq 'sessionStart' -and $_.command -like "*'ChildFix.ps1'*" })
$state = if ($hooks.Count -ne 1) { 'unconfirmed' } elseif (!$hooks[0].enabled) { 'disabled' } else { $hooks[0].trustStatus }
$handoffs = @($pluginHooks | Where-Object { $_.command -like "*'Handoffs.ps1'*" })
$handoffState = if (@($handoffs | Where-Object eventName -eq sessionStart).Count -ne 1 -or
    @($handoffs | Where-Object eventName -eq subagentStart).Count -ne 1) { 'unconfirmed' }
    elseif (@($handoffs | Where-Object { !$_.enabled }).Count) { 'disabled' }
    elseif (@($handoffs | Where-Object { $_.trustStatus -notin 'trusted','managed' }).Count) { 'needs-review' }
    else { 'trusted' }

$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$runner = Join-Path $PSScriptRoot 'ChildFix.ps1'
try {
    $task = Get-ScheduledTask -TaskPath '\' -TaskName "Oedipus ChildFix $sid" -ErrorAction Stop
    $currentRunner = @($task.Actions | Where-Object {
        $_.Arguments -and $_.Arguments.IndexOf($runner.Replace("'","''"), [StringComparison]::OrdinalIgnoreCase) -ge 0
    }).Count -eq 1
    $schedule = if (!$currentRunner) { 'previous-install' }
        elseif ($task.State -eq 'Disabled') { 'disabled' }
        elseif ($task.Triggers.Count -eq 1 -and $task.Triggers[0].DaysInterval -eq 2 -and $task.Triggers[0].Enabled) { 'every-two-days' }
        else { 'unconfirmed' }
} catch {
    $schedule = if ($_.CategoryInfo.Category -eq 'ObjectNotFound') { 'not-registered' } else { 'unconfirmed' }
}
$next = switch ($state) {
    { $_ -in 'untrusted','modified' } { 'Review ChildFix in Codex Settings > Hooks or in /hooks in the Codex CLI. Then start or resume a chat.'; break }
    'disabled' { 'Open Codex Settings > Hooks to enable the ChildFix session-start hook.'; break }
    { $_ -in 'trusted','managed' } {
        switch ($schedule) {
            'every-two-days' { 'Hook setup is complete.' }
            'disabled' { 'The scheduled task is disabled in Windows Task Scheduler.' }
            'unconfirmed' { 'Codex trusts the hook. Check the ChildFix task in Windows Task Scheduler.' }
            default { 'Start or resume a chat so the trusted hook can register the two-day task.' }
        }
        break
    }
    default { 'Codex could not confirm this plugin hook. Check that ChildFix and plugin hooks are enabled in this workspace.' }
}
[pscustomobject]@{hook=$state; handoffHooks=$handoffState; schedule=$schedule; next=$next} | ConvertTo-Json
