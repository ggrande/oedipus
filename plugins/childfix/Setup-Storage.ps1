[CmdletBinding()]
param(
    [ValidateSet('Inspect','New','All','Repair')][string]$Mode = 'Inspect',
    [string]$ProfilePath = $(if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }),
    [string]$Store,
    [string]$PythonPath,
    [ValidatePattern('^[D-Zd-z]:$')][string]$Drive,
    [switch]$NoWait
)
$ErrorActionPreference = 'Stop'
$storage = Join-Path $PSScriptRoot 'storage'
. (Join-Path $storage 'TaskNames.ps1')
$profileDir = (Get-Item -LiteralPath $ProfilePath).FullName
$suffix = Get-ChildFixProfileSuffix $profileDir
$data = Join-Path $env:LOCALAPPDATA 'Oedipus\ChildFix'
$control = Join-Path $profileDir '.childfix-cutover'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$providerName = "Oedipus rollout storage $sid$suffix"
$workerName = "Oedipus verified rollout migration $sid$suffix"
$provider = Get-ScheduledTask -TaskName $providerName -ErrorAction SilentlyContinue
$worker = Get-ScheduledTask -TaskName $workerName -ErrorAction SilentlyContinue
function Read-State($name) {
    $path = Join-Path $control $name
    if ([IO.File]::Exists($path)) {
        $file = [IO.File]::Open($path,'Open','Read',[IO.FileShare]'ReadWrite, Delete')
        try {
            $reader = [IO.StreamReader]::new($file)
            try { $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        } finally { $file.Dispose() }
    }
}
$status = Read-State 'status.json'
$selection = Read-State 'selection.json'
if (!$selection) { $selection = Read-State 'plan.json' }
$selectedMode = if ($selection) { if ($selection.mode) { $selection.mode } else { 'all' } }
if ($selection -and $selection.home -ine $profileDir) { throw 'The saved ChildFix selection belongs to another profile.' }
if ($Store -and $selection -and [IO.Path]::GetFullPath($Store) -ine $selection.store) { throw 'Use the store already selected for this profile.' }
$storeDir = if ($Store) { [IO.Path]::GetFullPath($Store) } elseif ($selection) { $selection.store } else { Join-Path $data "rollout-store-v1$suffix" }
if ($provider -and $provider.Actions[0].Arguments.IndexOf(('"' + $storeDir + '"'),[StringComparison]::OrdinalIgnoreCase) -lt 0) {
    throw 'A provider registered for this profile uses another store. Inspect its task before continuing.'
}

function Find-Python {
    $candidates = @()
    if ($PythonPath) { $candidates += $PythonPath } else {
        foreach ($version in '3.14','3.13') {
            foreach ($registry in 'HKCU:','HKLM:') {
                $key = "$registry\Software\Python\PythonCore\$version\InstallPath"
                if (Test-Path -LiteralPath $key) {
                    $dir = (Get-Item -LiteralPath $key).GetValue('')
                    if ($dir) { $candidates += Join-Path $dir 'python.exe' }
                }
            }
        }
        $candidates += @(Get-Command python.exe -All -CommandType Application -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
        $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($launcher -and $launcher.Source -notlike '*\Microsoft\WindowsApps\*') {
            try {
                $found = & $launcher.Source -3 -c 'import sys; print(sys.executable)' 2>$null
                if ($LASTEXITCODE -eq 0 -and $found) { $candidates += $found }
            } catch { Write-Verbose 'The Python launcher has no usable default interpreter.' }
        }
    }
    foreach ($exe in ($candidates | Select-Object -Unique)) {
        if ($exe -and $exe -notlike '*\Microsoft\WindowsApps\python.exe' -and (Test-Path -LiteralPath $exe -PathType Leaf)) {
            $exe = (Resolve-Path -LiteralPath $exe).ProviderPath
            if (!(Test-Path -LiteralPath (Join-Path (Split-Path -Parent $exe) 'pythonw.exe'))) { continue }
            & $exe -I -c "import struct,sys; sys.exit(not (sys.version_info >= (3,13) and struct.calcsize('P')==8 and sys.implementation.name=='cpython'))"
            if ($LASTEXITCODE -eq 0) { return $exe }
        }
    }
}
function Has-WinFsp {
    foreach ($key in 'HKLM:\SOFTWARE\WinFsp','HKLM:\SOFTWARE\WOW6432Node\WinFsp') {
        $dir = (Get-ItemProperty -LiteralPath $key -ErrorAction SilentlyContinue).InstallDir
        if ($dir -and (Test-Path -LiteralPath (Join-Path $dir 'bin\winfsp-x64.dll'))) { return $true }
    }
    return $false
}
function Install-PackageFromWinget($id, [switch]$PerUser) {
    $cli = (Get-Command winget.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $options = @('install','--id',$id,'--exact','--source','winget','--accept-package-agreements','--accept-source-agreements')
    if ($PerUser) { $options += @('--scope','user') }
    & $cli @options | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "WinGet could not install $id (exit $LASTEXITCODE). Resolve its reported error and rerun setup." }
}
function Run-Python {
    & $script:python -B @args | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "ChildFix setup stopped in $($args[0]) (exit $LASTEXITCODE)." }
}
$python = Find-Python
function Set-StorageAppearance {
    try {
        $package = Get-AppxPackage -Name OpenAI.Codex | Where-Object PackageFamilyName -eq 'OpenAI.Codex_2p2nqsd0c76g0' | Select-Object -First 1
        $options = @()
        if ($package) {
            foreach ($name in 'chatgpt-app-dark.ico','chatgpt-tray-dark.ico','icon-chatgpt.ico') {
                $icon = Join-Path $package.InstallLocation "app\resources\$name"
                if (Test-Path -LiteralPath $icon -PathType Leaf) { $options = @('--icon',$icon); break }
            }
        }
        & $python -B (Join-Path $storage 'explorer.py') $storeDir @options
        if ($LASTEXITCODE) { throw "Explorer update exited with $LASTEXITCODE." }
    } catch { Write-Warning "Could not customize the Explorer drive. $($_.Exception.Message)" }
}
$winfsp = Has-WinFsp
$platform = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
$state = if ($status.phase -eq 'complete') { 'needs-repair' }
    elseif ($worker.State -in 'Running','Queued') { 'queued' }
    elseif ($status.phase -eq 'stopped') { 'stopped' }
    elseif ($selection) { 'interrupted' } else { 'not-configured' }
if ($state -eq 'needs-repair' -and $python -and $provider.State -eq 'Running') {
    try {
        $live = & $python -B (Join-Path $storage 'cutover.py') verify-live $profileDir $storeDir 2>$null
        if ($LASTEXITCODE -eq 0 -and ($live | ConvertFrom-Json).state -eq 'active') { $state = 'active' }
    } catch { Write-Verbose 'The registered provider could not confirm the live directory identities.' }
}
if ($Mode -eq 'Inspect') {
    [ordered]@{state=$state;mode=$selectedMode;profile=$profileDir;store=$storeDir;phase=$status.phase;error=$status.error;
        platform=$platform;python=$python;winfsp=$winfsp;provider=[string]$provider.State} | ConvertTo-Json
    return
}
if ($Mode -ne 'Repair' -and $selectedMode -and $Mode -ine $selectedMode) { throw "This profile already selected $selectedMode. Setup will not switch its storage policy." }
if ($state -eq 'active' -or $state -eq 'queued') {
    if ($state -eq 'active') { Set-StorageAppearance }
    Write-Output "ChildFix is $state for this profile ($selectedMode)."
    return
}
if ($Mode -eq 'Repair' -and $state -ne 'needs-repair') { throw 'Repair applies to a previously completed installation.' }
if ($platform -ine 'AMD64') { throw 'ChildFix supports Windows x64.' }
if (!$Store -and !$selection -and !$provider -and $Mode -eq 'All') {
    $defaultDisk = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($storeDir))
    if ($defaultDisk.DriveFormat -ne 'NTFS' -or $defaultDisk.AvailableFreeSpace -lt 272MB) {
        $alternative = [IO.DriveInfo]::GetDrives() | Where-Object { $_.IsReady -and $_.DriveType -eq 'Fixed' -and $_.DriveFormat -eq 'NTFS' -and $_.AvailableFreeSpace -ge 272MB } |
            Sort-Object AvailableFreeSpace -Descending | Select-Object -First 1
        if ($alternative) { $storeDir = Join-Path $alternative.RootDirectory "Oedipus\$sid\rollout-store-v1$suffix" }
    }
}
foreach ($location in @($profileDir,$storeDir)) {
    $disk = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($location))
    if ($disk.DriveType -ne 'Fixed' -or $disk.DriveFormat -ne 'NTFS') { throw "Choose a private location on local NTFS for $location." }
}
if ($Mode -eq 'All' -and [IO.DriveInfo]::new([IO.Path]::GetPathRoot($storeDir)).AvailableFreeSpace -lt 272MB) { throw 'The selected drive is below the 272 MiB migration reserve. Choose a private store on another local NTFS drive.' }
if (!$python) {
    if ($PythonPath) { throw 'The specified interpreter must be 64-bit CPython 3.13 or newer with pythonw.exe.' }
    Install-PackageFromWinget 'Python.Python.3.14' -PerUser
    $python = Find-Python
    if (!$python) { throw 'Windows installed Python but its interpreter could not be located. Retry with -PythonPath.' }
}
if (!$winfsp) {
    Install-PackageFromWinget 'WinFsp.WinFsp'
    if (!(Has-WinFsp)) { throw 'The WinFsp driver is unavailable. Complete the Windows installer and retry.' }
}
$providerScript = Join-Path $storage 'Provider.ps1'
if ($state -ne 'needs-repair') {
    Write-Host 'Testing the installed Codex backend with disposable chats.'
    Run-Python (Join-Path $storage 'trial.py')
}
$pyTag = & $python -I -c 'import sys; print(sys.implementation.cache_tag)'
$deps = Join-Path $data "migration-deps\$pyTag"
if ($state -ne 'needs-repair') {
    & $python -I -c "import sys,importlib.util as u;sys.path.insert(0,sys.argv[1]);sys.exit(0 if sys.version_info >= (3,14) or (u.find_spec('backports') and u.find_spec('backports.zstd')) else 1)" $deps
    if ($LASTEXITCODE -ne 0) { Run-Python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --no-deps --target $deps backports.zstd==1.8.1 }
    if (Test-Path -LiteralPath $deps) { $env:PYTHONPATH = $deps }
    Run-Python (Join-Path $storage 'cutover.py') select --mode $Mode.ToLowerInvariant() $profileDir $storeDir
}
if (!$provider -or ($state -eq 'needs-repair' -and $provider.State -ne 'Running')) {
    if (!$Drive) {
        $used = [IO.DriveInfo]::GetDrives().Name
        $Drive = 90..68 | ForEach-Object { '{0}:' -f [char]$_ } | Where-Object { "$_\" -notin $used } | Select-Object -First 1
        if (!$Drive) { throw 'No unused drive letter is available.' }
    }
    if (($Drive + '\') -in [IO.DriveInfo]::GetDrives().Name) { throw "$Drive is already in use." }
    if ($state -ne 'needs-repair') { Run-Python (Join-Path $storage 'migrate.py') init $profileDir $storeDir }
    & $providerScript Register -Store $storeDir -Drive $Drive -PythonPath $python -ProfilePath $profileDir
}
& $providerScript Start -ProfilePath $profileDir
Run-Python (Join-Path $storage 'cutover.py') links --request-uac $profileDir $storeDir
Set-StorageAppearance
if ($state -eq 'needs-repair') {
    Run-Python (Join-Path $storage 'cutover.py') verify-live $profileDir $storeDir
    return
}
$queue = @{ProfilePath=$profileDir;Store=$storeDir;PythonPath=$python;NoWait=$NoWait}
if ($Mode -eq 'All') { $queue.ReclaimVerified = $true } else { $queue.NewChatsOnly = $true }
if (Test-Path -LiteralPath $deps) { $queue.Dependencies = $deps }
try {
    $desktop = Get-StartApps | Where-Object AppID -Match '^OpenAI\.Codex_[a-z0-9]+!App$' | Select-Object -First 1
} catch { Write-Verbose 'The Start menu could not provide a Desktop shortcut.' }
if ($desktop) { $queue.ReopenAppId = $desktop.AppID }
else { Write-Host 'Reopen Codex Desktop manually when the worker reports completion.' }
& (Join-Path $storage 'Queue.ps1') @queue
