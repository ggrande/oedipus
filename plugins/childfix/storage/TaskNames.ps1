# A Codex-launched Windows PowerShell can inherit another PowerShell edition's modules.
if ($PSVersionTable.PSEdition -eq 'Desktop') {
    $env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $env:PSModulePath
}
function Get-ChildFixProfileSuffix([string]$ProfilePath) {
    $path = [IO.Path]::GetFullPath($ProfilePath).TrimEnd('\')
    if ($path -ieq (Join-Path $env:USERPROFILE '.codex')) { return '' }
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($path.ToUpperInvariant()))
        return '-' + ([BitConverter]::ToString($bytes)).Replace('-','').Substring(0,16)
    } finally { $sha.Dispose() }
}
