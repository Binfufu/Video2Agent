#requires -Version 7.0
# Offline DSH smoke test using a previously unpacked wheel and npm package.
# Run from the project root. Supply the names printed by the observation and pair checks.
param(
    [Parameter(Mandatory)][string]$Candidate,
    [Parameter(Mandatory)][string]$HostInstall,
    [Parameter(Mandatory)][ValidatePattern('^observation-[\w-]+$')][string]$Observation,
    [Parameter(Mandatory)][ValidatePattern('^pair-[\w-]+$')][string]$Pair,
    [string]$Node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source,
    [string]$Python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$promo = Join-Path $root '.promo'
$sandbox = (Resolve-Path -LiteralPath $HostInstall).Path
$install = (Resolve-Path -LiteralPath (Join-Path $Candidate 'installed')).Path
$plugin = (Resolve-Path -LiteralPath (Join-Path $Candidate 'npm\package')).Path
$fixture = Join-Path $promo "$Observation\library"
$legacy = Join-Path $promo "$Pair\baseline"
foreach ($item in @($sandbox, $install, $plugin, $fixture, $legacy)) {
    if (!(Resolve-Path -LiteralPath $item).Path.StartsWith("$promo\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "Expected an isolated directory under .promo"
    }
}
$package = Get-Content -LiteralPath "$plugin\package.json" -Raw | ConvertFrom-Json
if ($package.name -ne 'dsh-video2agent' -or !(Test-Path -LiteralPath "$install\video2agent-$($package.version).dist-info\METADATA")) {
    throw 'Candidate wheel and plugin versions must match'
}
$baseline = Get-Content -LiteralPath "$promo\$Pair\baseline.json" -Raw | ConvertFrom-Json
if ($baseline.version -ne '0.6.0') { throw 'Expected a 0.6.0 baseline' }
$lookup = @'
from pathlib import Path
import sqlite3, sys
db = sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=ro", uri=True)
[(vid,)] = db.execute("SELECT id FROM videos WHERE status='ready' AND fps=12").fetchall()
print(vid)
'@
$videoId = & $Python -I -B -c $lookup "$legacy\library.db"
if ($LASTEXITCODE -ne 0 -or $videoId -notmatch '^vid_[a-zA-Z0-9_-]+$') { throw 'Missing baseline fixture' }
$harness = Get-Content -LiteralPath "$root\tests\test_plugin_dsh03.mjs" -Raw -Encoding utf8
$guard = Join-Path $promo ('dsh-guard-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $guard
# Fail if the Python worker tries to spawn a decoder or another external program.
@'
import os, sys
from pathlib import Path
def deny_child(event, args):
    if event in ("subprocess.Popen", "os.system", "os.spawn"):
        Path(__file__).with_name("forbidden").touch()
        raise RuntimeError("Unexpected subprocess during DSH index checks")
sys.addaudithook(deny_child)
import video2agent
if Path(video2agent.__file__).resolve().parent.parent != Path(os.environ["V2A_INSTALL"]).resolve():
    os._exit(91)
Path(__file__).with_name(os.environ["V2A_MARKER"]).touch()
'@ | Set-Content -LiteralPath "$guard\sitecustomize.py" -Encoding utf8NoBOM
Write-Output "Testing $($package.name) $($package.version) with $(& $Node -v)"
foreach ($library in @($fixture, $legacy)) {
    $start = [Diagnostics.ProcessStartInfo]::new($Node, '--input-type=module')
    $start.WorkingDirectory = $sandbox
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $true
    $start.StandardInputEncoding = [Text.UTF8Encoding]::new($false)
    $vars = $start.Environment
    foreach ($key in @('VIDEO2AGENT_BIN','VIDEO2AGENT_CLOUD_API_KEY','SILICONFLOW_API_KEY','V2A_OLD_ID','NODE_OPTIONS')) {
        $null = $vars.Remove($key)
    }
    $vars['V2A_DEV_ROOT'] = $root
    $vars['V2A_CANDIDATE_PLUGIN'] = $plugin
    $vars['V2A_INSTALL'] = $install
    $vars['VIDEO2AGENT_PYTHON'] = $Python
    $vars['VIDEO2AGENT_HOME'] = $library
    $vars['VIDEO2AGENT_NO_UPDATE_CHECK'] = '1'
    $vars['PYTHONPATH'] = "$guard;$install"
    $vars['PYTHONDONTWRITEBYTECODE'] = '1'
    $vars['FFMPEG_BIN'] = "$guard\disabled-ffmpeg.exe"
    $vars['FFPROBE_BIN'] = "$guard\disabled-ffprobe.exe"
    foreach ($key in @('TEMP','TMP','TMPDIR','NODE_COMPILE_CACHE')) { $vars[$key] = $guard }
    if ($library -eq $legacy) { $vars['V2A_OLD_ID'] = $videoId }
    $marker = Split-Path -Leaf $library
    $vars['V2A_MARKER'] = $marker
    $child = [Diagnostics.Process]::Start($start)
    try {
        $child.StandardInput.Write($harness)
        $child.StandardInput.Close()
        if (!$child.WaitForExit(90000)) {
            $child.Kill($true)
            throw "DSH $marker timed out"
        }
        if ($child.ExitCode -ne 0 -or !(Test-Path "$guard\$marker") -or (Test-Path "$guard\forbidden")) {
            throw "DSH $marker checks failed"
        }
    } finally { $child.Dispose() }
}
Write-Output 'Passed both fixtures without Python subprocesses'
