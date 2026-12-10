if ($PSVersionTable.PSEdition -eq 'Desktop') {
    $env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $env:PSModulePath
}
function Read-ChildFixCatalog([string]$Envelope, [string]$PublicKey) {
    $signed = $Envelope | ConvertFrom-Json
    $pub = $PublicKey | ConvertFrom-Json
    $rsa = New-Object Security.Cryptography.RSACryptoServiceProvider
    $rsa.PersistKeyInCsp = $false
    try {
        $parameters = New-Object Security.Cryptography.RSAParameters
        $parameters.Modulus = [Convert]::FromBase64String($pub.modulus)
        $parameters.Exponent = [Convert]::FromBase64String($pub.exponent)
        $rsa.ImportParameters($parameters)
        $bytes = [Convert]::FromBase64String($signed.payload)
        if (!$rsa.VerifyData($bytes, 'SHA256', [Convert]::FromBase64String($signed.signature))) {
            throw 'Invalid ChildFix catalog signature.'
        }
        $catalog = [Text.Encoding]::UTF8.GetString($bytes).TrimStart([char]0xfeff) | ConvertFrom-Json
        if ($catalog.schema -ne 1 -or [long]$catalog.revision -lt 1) { throw 'Unknown catalog format.' }
        return $catalog
    } finally { $rsa.Dispose() }
}

function Find-ChildFixEntry($Catalog, $DesktopVersion, $Architecture, $BackendHash, $HostHash) {
    $matchesFound = @($Catalog.entries | Where-Object {
        $_.platform -eq $Architecture -and $_.backendSha256 -eq $BackendHash -and $_.hostSha256 -eq $HostHash -and
        ([version]$DesktopVersion -ge [version]$_.desktopMin) -and
        (!$_.desktopMax -or [version]$DesktopVersion -le [version]$_.desktopMax)
    })
    if ($matchesFound.Count -gt 1) { throw 'Ambiguous catalog entries.' }
    if ($matchesFound.Count -eq 1) { return $matchesFound[0] }
}

function Get-ChildFixUpdateCommit($Catalog, [int]$InstalledGeneration) {
    if ([int]$Catalog.pluginGeneration -le $InstalledGeneration) { return }
    if ([string]$Catalog.pluginCommit -cnotmatch '\A[0-9a-f]{40}\z') {
        throw 'Plugin update requires a full Git commit in the signed catalog.'
    }
    return [string]$Catalog.pluginCommit
}

function Get-ChildFixPackage {
    $package = Get-AppxPackage -Name OpenAI.Codex | Where-Object PackageFamilyName -eq 'OpenAI.Codex_2p2nqsd0c76g0' |
        Sort-Object Version -Descending | Select-Object -First 1
    if (!$package) { throw 'Could not locate the registered Codex Desktop package.' }
    return $package
}

function Get-ChildFixCli {
    $cli = Get-Command codex.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cli) { return $cli.Source }
    $backend = Join-Path (Get-ChildFixPackage).InstallLocation 'app\resources\codex.exe'
    if (!(Test-Path -LiteralPath $backend -PathType Leaf)) { throw 'Could not locate the Codex Desktop backend.' }
    return $backend
}

function Get-ChildFixSnapshot {
    $package = Get-ChildFixPackage
    $app = Join-Path $package.InstallLocation 'app'
    $resources = Join-Path $app 'resources'
    $backend = Join-Path $resources 'codex.exe'
    $hostPath = Join-Path $resources 'codex-code-mode-host.exe'
    [pscustomobject]@{
        Version = [string]$package.Version
        Architecture = 'windows-' + ([string]$package.Architecture).ToLowerInvariant()
        StockPath = $backend
        App = $app
        BackendHash = (Get-FileHash -LiteralPath $backend).Hash
        HostHash = if (Test-Path -LiteralPath $hostPath) { (Get-FileHash -LiteralPath $hostPath).Hash } else { '' }
    }
}

function Sync-ChildFixPlugin([string]$Cli, [string]$Commit) {
    $repo = 'https://github.com/ggrande/oedipus.git'
    if ($Commit -cnotmatch '\A[0-9a-f]{40}\z') { throw 'Invalid release commit.' }
    $sources = & $Cli plugin marketplace list --json
    if ($LASTEXITCODE) { throw 'Could not identify the marketplace.' }
    $source = @(($sources | Out-String | ConvertFrom-Json).marketplaces | Where-Object {
        $_.name -ceq 'oedipus' -and $_.marketplaceSource.sourceType -eq 'git' -and $_.marketplaceSource.source -ceq $repo
    })
    if ($source.Count -ne 1) { throw 'Automatic updates require the official Git marketplace.' }
    $head = & git -c credential.interactive=never ls-remote --exit-code $repo refs/heads/main
    if ($LASTEXITCODE -or ($head -split '\s+')[0] -cne $Commit) { throw 'Waiting for the signed release commit on main.' }
    & $Cli plugin marketplace upgrade oedipus --json | Out-Null
    if ($LASTEXITCODE) { throw 'Marketplace refresh failed.' }
    $root = $source[0].root
    $actual = & git -C $root rev-parse HEAD
    if ($LASTEXITCODE -or $actual -cne $Commit) { throw 'Marketplace checkout does not match the signed commit.' }
    $dirty = & git -C $root status --porcelain --untracked-files=all --ignored -- .agents/plugins plugins/childfix
    if ($LASTEXITCODE -or $dirty) { throw 'Marketplace plugin files differ from the signed revision.' }
    & $Cli plugin add 'childfix@oedipus' --json | Out-Null
    if ($LASTEXITCODE) { throw 'Codex could not install the verified plugin.' }
}

function Get-ChildFixLiveBackend($Snapshot, [string]$VerifiedLegacyPath) {
    try {
        $processes = @(Get-CimInstance Win32_Process -Filter "Name='codex.exe' OR Name='ChatGPT.exe'" -ErrorAction Stop)
        $parents = @($processes | Where-Object { $_.ExecutablePath -in @((Join-Path $Snapshot.App 'ChatGPT.exe'), (Join-Path $Snapshot.App 'Codex.exe')) })
        $live = @($processes | Where-Object { $_.ParentProcessId -in $parents.ProcessId -and $_.CommandLine -match '(?:^|\s)app-server(?:\s|$)' })
        if ($live.Count -ne 1) { return 'unconfirmed' }
        if ($live[0].ExecutablePath -eq $Snapshot.StockPath) { return 'stock' }
        if ($VerifiedLegacyPath -and $live[0].ExecutablePath -eq $VerifiedLegacyPath) { return 'verified-legacy-binary' }
        return 'other'
    } catch { return 'unconfirmed' }
}
