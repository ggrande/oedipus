[CmdletBinding()]
param([switch]$Initialize)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot
$plugin = Join-Path $repo 'plugins\childfix'
$publicFile = Join-Path $plugin 'publisher.json'
$parameters = New-Object Security.Cryptography.CspParameters 24
$parameters.KeyContainerName = 'ggrande-oedipus-catalog-v1'
if ($Initialize) {
    if (Test-Path -LiteralPath $publicFile) { throw 'Publisher already initialized.' }
} else {
    $parameters.Flags = [Security.Cryptography.CspProviderFlags]::UseExistingKey
}
$key = New-Object Security.Cryptography.RSACryptoServiceProvider 3072, $parameters
try {
    $public = $key.ExportParameters($false)
    $identity = [ordered]@{ modulus = [Convert]::ToBase64String($public.Modulus); exponent = [Convert]::ToBase64String($public.Exponent) }
    if ($Initialize) {
        [IO.File]::WriteAllText($publicFile, ($identity | ConvertTo-Json))
    } elseif ((Get-Content -LiteralPath $publicFile -Raw | ConvertFrom-Json).modulus -cne $identity.modulus) {
        throw 'Signing key and pinned publisher differ.'
    }
    $bytes = [IO.File]::ReadAllBytes((Join-Path $repo 'catalog.json'))
    $envelope = [ordered]@{ payload = [Convert]::ToBase64String($bytes); signature = [Convert]::ToBase64String($key.SignData($bytes, 'SHA256')) }
    [IO.File]::WriteAllText((Join-Path $plugin 'catalog.signed.json'), ($envelope | ConvertTo-Json))
} finally { $key.Dispose() }
