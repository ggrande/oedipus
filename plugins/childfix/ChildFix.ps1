[CmdletBinding()]
param([ValidateSet('Status','Hook','Scheduled','Launch','RemoveIntegration','Refresh')][string]$Action = 'Status')
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Compatibility.ps1')
$version = '0.4.0'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$taskName = "Oedipus ChildFix $sid"
$data = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Oedipus\ChildFix'
$cache = Join-Path $data 'catalog.signed.json'
$lastAttempt = Join-Path $data 'last-check.txt'
$uri = 'https://raw.githubusercontent.com/ggrande/oedipus/codex/childfix-plugin/plugins/childfix/catalog.signed.json'
$powerShell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$shortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Oedipus ChildFix.lnk'
$legacyDir = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'OpenAI\Codex\steward-native\childfix-0171-alpha13'
$legacy = Join-Path $legacyDir 'codex.exe'
$publisher = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'publisher.json')
$catalog = Read-ChildFixCatalog (Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'catalog.signed.json')) $publisher
$lock = New-Object Threading.Mutex $false, "Local\OedipusChildFix-$sid"
try { $held = $lock.WaitOne(8000) } catch [Threading.AbandonedMutexException] { $held = $true }
if (!$held) { $lock.Dispose(); if ($Action -eq 'Hook') { return }; throw 'Another ChildFix check is active.' }
try {
    $launchArgs = '-NoLogo -NoProfile -NonInteractive -File "' + $PSCommandPath + '" -Action Launch'
    function Remove-OwnedShortcut {
        if (Test-Path -LiteralPath $shortcut) {
            $link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
            if ($link.Description -ceq 'Oedipus verified ChildFix launcher' -and $link.TargetPath -ieq $powerShell) {
                Remove-Item -LiteralPath $shortcut
            }
        }
    }
    if ($Action -eq 'RemoveIntegration') {
        $profileDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
        [IO.File]::Delete((Join-Path $profileDir '.childfix-handoffs'))
        $scheduler = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
        if ($scheduler) { Unregister-ScheduledTask -TaskName $taskName -Confirm:$false }
        Remove-OwnedShortcut
        if (Test-Path -LiteralPath $cache) { Remove-Item -LiteralPath $cache }
        if (Test-Path -LiteralPath $lastAttempt) { Remove-Item -LiteralPath $lastAttempt }
        return
    }
    if ($Action -eq 'Scheduled') {
        $cli = Get-ChildFixCli
        $raw = & $cli plugin list --marketplace oedipus --json
        if ($LASTEXITCODE -ne 0) { throw 'Could not verify the installed plugin.' }
        $entry = @(($raw | Out-String | ConvertFrom-Json).installed | Where-Object {
            $_.pluginId -eq 'childfix@oedipus' -and $_.enabled
        })
        if (!$entry.Count) {
            Remove-OwnedShortcut
            $disabledTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
            if ($disabledTask) { Unregister-ScheduledTask -TaskName $taskName -Confirm:$false }
            return
        }
        if ($entry[0].version -cne $version) { return }
    }
    $invalidCache = $false
    if (Test-Path -LiteralPath $cache) {
        try {
            $previous = Read-ChildFixCatalog (Get-Content -Raw -LiteralPath $cache) $publisher
            if ($previous.revision -gt $catalog.revision) { $catalog = $previous }
        } catch {
            $invalidCache = $true
            if ($Action -in 'Status','Launch') { throw }
        }
    }
    $snapshot = Get-ChildFixSnapshot
    $due = !(Test-Path -LiteralPath $lastAttempt) -or
        (Get-Item -LiteralPath $lastAttempt).LastWriteTimeUtc -lt [DateTime]::UtcNow.AddDays(-2) -or
        (Get-Content -LiteralPath $lastAttempt -Raw) -cne $snapshot.Version
    $refreshError = $null
    if ($Action -in 'Refresh','Scheduled' -or ($Action -eq 'Hook' -and $due)) {
        try {
            [void][IO.Directory]::CreateDirectory($data)
            [IO.File]::WriteAllText($lastAttempt,$snapshot.Version)
            $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 8 -Uri $uri
            $text = [string]$response.Content
            $new = Read-ChildFixCatalog $text $publisher
            if ($new.revision -lt $catalog.revision) { throw 'Catalog revision went backwards.' }
            if ($new.revision -eq $catalog.revision -and ($new | ConvertTo-Json -Depth 8 -Compress) -cne ($catalog | ConvertTo-Json -Depth 8 -Compress)) {
                throw 'Publisher reused an existing revision.'
            }
            [void][IO.Directory]::CreateDirectory($data)
            $tmp = Join-Path $data ([Guid]::NewGuid().ToString('N') + '.tmp')
            try {
                [IO.File]::WriteAllText($tmp,$text)
                if ([IO.File]::Exists($cache)) { [IO.File]::Replace($tmp,$cache,(Join-Path $data 'previous.tmp')); [IO.File]::Delete((Join-Path $data 'previous.tmp')) }
                else { [IO.File]::Move($tmp,$cache) }
            } finally { if ([IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) } }
            $catalog = $new
        } catch { $refreshError = $_.Exception.Message }
    }
    if ($invalidCache -and ($refreshError -or !$due) -and $Action -eq 'Hook') { return }
    $nextCommit = Get-ChildFixUpdateCommit $catalog 7
    if ($nextCommit -and !$refreshError -and $Action -in 'Hook','Scheduled') {
        # Codex installs the pinned package and enforces its normal hook review.
        Sync-ChildFixPlugin $snapshot.StockPath $nextCommit
        return
    }
    $match = Find-ChildFixEntry $catalog $snapshot.Version $snapshot.Architecture $snapshot.BackendHash $snapshot.HostHash
    $ready = $false
    $state = 'unsupported'
    if ($match -and $match.adapter -ceq 'existing-native-0171') {
        $state = 'legacy-files-missing-or-mismatched'
        $hostFile = Join-Path $legacyDir 'codex-code-mode-host.exe'
        $ready = (Test-Path -LiteralPath $legacy -PathType Leaf) -and (Test-Path -LiteralPath $hostFile -PathType Leaf) -and
            $snapshot.BackendHash -eq '4069acdd8d101830f63ea5e2775883bfecf8a152ae87ee1b0ef9f14204f850f9' -and
            $snapshot.HostHash -eq '753d65baafa0cafa62eb7f0a43f934421fc2eb67cc100c6ff0d8f9749a1ac5f6' -and
            (Get-FileHash -LiteralPath $legacy).Hash -eq 'e15852fa509411978be6a0dbd5a7dcf242aaaad390966bda4d3bd2ab7f7b545a' -and
            (Get-FileHash -LiteralPath $hostFile).Hash -eq $snapshot.HostHash
        if ($ready) { $state = 'legacy-available' }
    }
    if ($Action -eq 'Launch') {
        if (!$ready) { throw "No compatible ChildFix adapter ($state)." }
        if (Get-Process -Name 'ChatGPT' -ErrorAction SilentlyContinue) { throw 'Quit Codex Desktop before using the ChildFix launcher.' }
        & $legacy --steward-storage-self-test
        if ($LASTEXITCODE -ne 0) { throw 'Storage self-test failed.' }
        $env:CODEX_CLI_PATH = $legacy
        $env:CODEX_STEWARD_CAS = '1'
        Start-Process -FilePath (Get-Command chatgpt-desktop.exe -CommandType Application -ErrorAction Stop).Source -WindowStyle Normal
        return
    }
    if ($Action -in 'Hook','Scheduled') {
        if ($ready) {
            $link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
            if (!(Test-Path -LiteralPath $shortcut) -or $link.Description -ceq 'Oedipus verified ChildFix launcher') {
                $link.TargetPath = $powerShell
                $link.Arguments = $launchArgs
                $link.Description = 'Oedipus verified ChildFix launcher'
                $link.Save()
            }
        } else { Remove-OwnedShortcut }
    }
    if ($Action -eq 'Hook') {
        $literal = "'" + $PSCommandPath.Replace("'","''") + "'"
        $integrity = foreach ($file in 'ChildFix.ps1','Compatibility.ps1','publisher.json') {
            $dependency = Join-Path $PSScriptRoot $file
            $quoted = "'" + $dependency.Replace("'","''") + "'"
            $hash = (Get-FileHash -LiteralPath $dependency).Hash
            "((Get-FileHash -LiteralPath $quoted -ErrorAction Stop).Hash -eq '$hash')"
        }
        $dispatch = "if (Test-Path -LiteralPath $literal) { if (" + ($integrity -join ' -and ') + ") { & $literal -Action Scheduled } } else { Unregister-ScheduledTask -TaskName '$taskName' -Confirm:" + '$false }'
        $arguments = '-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -Command "' + $dispatch + '"'
        $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
        if (!$task -or $task.Actions[0].Arguments -cne $arguments -or $task.Actions[0].Execute -ine $powerShell) {
            $job = New-ScheduledTaskAction -Execute $powerShell -Argument $arguments
            $trigger = New-ScheduledTaskTrigger -Daily -DaysInterval 2 -At ((Get-Date).AddDays(2))
            $principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
            $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 3)
            Register-ScheduledTask -TaskName $taskName -Action $job -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
        }
        $profileDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
        $notice = Join-Path $profileDir '.childfix-setup-notice'
        if (!(Test-Path -LiteralPath (Join-Path $profileDir '.childfix-cutover\selection.json')) -and
            !(Test-Path -LiteralPath (Join-Path $profileDir '.childfix-cutover\plan.json')) -and !(Test-Path -LiteralPath $notice)) {
            [IO.File]::WriteAllText($notice,$version)
            @{systemMessage='ChildFix is ready for setup. Open the plugin and choose Set up to select Only new chats or All chats.'} | ConvertTo-Json -Compress
        }
        if ($refreshError) { [Console]::Error.WriteLine("ChildFix catalog refresh: $refreshError") }
        return
    }
    $verifiedPath = if ($ready) { $legacy }
    $storageState = if ($Action -eq 'Status') { (& (Join-Path $PSScriptRoot 'Setup-Storage.ps1') -Mode Inspect | Out-String | ConvertFrom-Json).state }
    [ordered]@{
        desktop = $snapshot.Version; backendSha256 = $snapshot.BackendHash; hostSha256 = $snapshot.HostHash
        catalogRevision = $catalog.revision; pendingPluginCommit = $nextCommit; entry = $match.id; compatibility = $state
        liveBackend = Get-ChildFixLiveBackend $snapshot $verifiedPath; sharedStorage = $storageState; refreshError = $refreshError
    } | ConvertTo-Json
    if ($refreshError) { throw "Catalog refresh failed: $refreshError" }
} finally { $lock.ReleaseMutex(); $lock.Dispose() }
