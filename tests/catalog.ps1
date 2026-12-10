$ErrorActionPreference = 'Stop'
$plugin = Join-Path (Split-Path $PSScriptRoot) 'plugins\childfix'
. (Join-Path $plugin 'Compatibility.ps1')
$envelope = Get-Content -LiteralPath (Join-Path $plugin 'catalog.signed.json') -Raw
$key = Get-Content -LiteralPath (Join-Path $plugin 'publisher.json') -Raw
$catalog = Read-ChildFixCatalog $envelope $key
$source = [IO.File]::ReadAllBytes((Join-Path (Split-Path $PSScriptRoot) 'catalog.json'))
if ([Convert]::ToBase64String($source) -cne ($envelope | ConvertFrom-Json).payload) { throw 'Unsigned catalog edits.' }
$bad = $envelope | ConvertFrom-Json
$bad.payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('{"schema":1,"revision":100}'))
try { Read-ChildFixCatalog ($bad | ConvertTo-Json) $key; throw 'Tampered catalog accepted.' }
catch { if ($_.Exception.Message -notmatch 'Invalid ChildFix catalog signature') { throw } }

$known = $catalog.entries[0]
function Find($version, $arch, $backend, $companion) { Find-ChildFixEntry $catalog $version $arch $backend $companion }
if ((Find '27.1.0.0' 'windows-x64' $known.backendSha256 $known.hostSha256).id -ne $known.id) { throw 'Compatible update missed.' }
if (Find '26.1' 'windows-x64' $known.backendSha256 $known.hostSha256) { throw 'Version below range.' }
if (Find '27.1' 'windows-arm64' $known.backendSha256 $known.hostSha256) { throw 'Architecture mismatch.' }
if (Find '27.1' 'windows-x64' ('0'*64) $known.hostSha256) { throw 'Changed backend.' }
if (Find '27.1' 'windows-x64' $known.backendSha256 ('0'*64)) { throw 'Changed companion.' }
if (Get-ChildFixUpdateCommit $catalog $catalog.pluginGeneration) { throw 'Unnecessary update.' }
$future = @{ pluginGeneration=2; pluginCommit=('a'*40) }
if ((Get-ChildFixUpdateCommit $future 1) -cne $future.pluginCommit) { throw 'Missed pinned update.' }
$future.pluginCommit = 'main'
try { Get-ChildFixUpdateCommit $future 1; throw 'Mutable ref accepted.' }
catch { if ($_.Exception.Message -notmatch 'full Git commit') { throw } }
Write-Output 'Catalog signature, source bytes, platform, version bounds, compatibility pairs and pinned updates passed.'
