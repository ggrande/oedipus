[CmdletBinding()]
param(
    [string]$ProfilePath = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }),
    [switch]$Once,
    [DateTimeOffset]$StartedAfter = [DateTimeOffset]::MinValue
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'TaskNames.ps1')
$path = Join-Path $ProfilePath '.childfix-cutover\status.json'
$labels = @{
    waiting_for_desktop_exit = 'Waiting for Codex Desktop and CLI to close'
    verifying_originals = 'Checking original histories'
    stopping_provider_for_import = 'Stopping the storage provider for migration'
    migrating_verified_files = 'Migrating and verifying histories'
    retaining_existing_files = 'Registering existing NTFS histories'
    starting_provider = 'Starting the storage provider'
    verifying_mounted_histories = 'Verifying histories through the mounted store'
}
$previous = $null
$taskEnded = $false
$nextTaskCheck = [DateTime]::UtcNow.AddSeconds(10)
while ($true) {
    $state = $null
    if ([IO.File]::Exists($path)) {
        # Allow the worker to replace its status atomically while this reader is open.
        $stream = [IO.File]::Open($path, 'Open', 'Read', [IO.FileShare]'ReadWrite, Delete')
        try {
            $reader = [IO.StreamReader]::new($stream)
            try { $state = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        } finally { $stream.Dispose() }
    }
    if ($state -and ($state.phase -eq 'complete' -or [DateTimeOffset]$state.utc -ge $StartedAfter)) {
        if ($state.phase -eq 'complete') { Write-Output "Migration complete. Verified $($state.files) histories."; return }
        if ($state.phase -eq 'stopped') { throw "Migration stopped during $($state.step). $($state.error)" }
        $line = $labels[$state.phase]
        if (!$line) { $line = [string]$state.phase }
        if ($null -ne $state.completed -and $state.total -gt 0) {
            $percent = [math]::Floor(100.0 * $state.completed / $state.total)
            $line += "  $($state.completed)/$($state.total) files ($percent%)"
        }
    } else {
        $line = 'Waiting for the migration worker to report progress'
    }
    if ($line -ne $previous) { Write-Output $line; $previous = $line }
    if ($Once) { return }
    if ($taskEnded) { throw "No running migration task. Check Task Scheduler and $path." }
    if ([DateTime]::UtcNow -ge $nextTaskCheck) {
        $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        $task = Get-ScheduledTask -TaskName "Oedipus verified rollout migration $sid$(Get-ChildFixProfileSuffix $ProfilePath)" -ErrorAction SilentlyContinue
        if (!$task -or $task.State -notin 'Running','Queued') {
            # The task may have published its final result since the previous read.
            $taskEnded = $true
            continue
        }
        $nextTaskCheck = [DateTime]::UtcNow.AddSeconds(10)
    }
    Start-Sleep -Seconds 1
}
