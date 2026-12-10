# The `set --in` file transport under a real PowerShell (ENG-19, report 12 A1).
#
# NEVER RUN YET: written on a machine without PowerShell. It is the pre-tag
# Windows step of PRD section 5.7, run by the manual `windows-powershell` job in
# .github/workflows/ci.yml under both Windows PowerShell 5.1 and PowerShell 7.
#
# It builds nothing: run `uv run python tools/build_pyz.py` first. It then
# drives the built skill exactly as the skill tells a PowerShell host to:
#   1. start a job on the consulting agreement;
#   2. write a body containing non-Latin text and an 11,000-character value with
#      Set-Content -Encoding UTF8 into output/<job>/inbox/, `set --in` it, and
#      check the values arrived intact and the inbox file was deleted;
#   3. write the same body with Out-File's default encoding (UTF-16 on 5.1,
#      UTF-8 without BOM on 7) and check that 5.1's file is refused whole
#      (exit 5) and 7's is accepted.
# Exit 0 when every check holds; 1 with a message otherwise.

param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$Entry = Join-Path $Repo "coquill/skills/coquill/scripts/coquill.py"
$Project = Join-Path ([System.IO.Path]::GetTempPath()) ("coquill-ps-" + [guid]::NewGuid())
$Pack = Join-Path $Project "templates/consulting_agreement"
New-Item -ItemType Directory -Force -Path $Pack | Out-Null
Copy-Item (Join-Path $Repo "tests/corpus/spike1/pack/consulting_agreement.docx") $Pack
Set-Content -Path (Join-Path $Pack "coquill.yaml") -Encoding UTF8 -Value @(
    "coquill: 3",
    "fields:",
    "  compensation_amount: {type: money, currency: SGD}"
)
$env:COQUILL_NOW = "2026-12-01T09:30:00Z"

function Fail([string]$Message) {
    Write-Host "FAIL: $Message"
    exit 1
}

function Invoke-Coquill([string[]]$Arguments) {
    # Pipe nothing: start and set must not wait on an interactive stdin.
    $out = $null | & $Python $Entry @Arguments --project $Project --json
    return @{ Code = $LASTEXITCODE; Json = ($out -join "`n" | ConvertFrom-Json) }
}

$start = Invoke-Coquill @("start", "consulting_agreement")
if ($start.Code -ne 0) { Fail "start exited $($start.Code)" }
$job = $start.Json.job
$inbox = Join-Path $Project "output/$job/inbox"
New-Item -ItemType Directory -Force -Path $inbox | Out-Null

$long = "x" * 11000
$name = "Société Générale 新加坡 & Co"
$lines = @("!turn 2", "client_name: $name", "services_description: $long", "!end")

# 2. UTF-8 (5.1 writes a BOM, 7 does not; both must arrive intact).
$utf8 = Join-Path $inbox "body_utf8.txt"
Set-Content -Path $utf8 -Encoding UTF8 -Value $lines
$set = Invoke-Coquill @("set", $job, "--in", $utf8)
if ($set.Code -ne 0 -and $set.Code -ne 4) { Fail "UTF-8 body: set exited $($set.Code)" }
if (Test-Path $utf8) { Fail "the ingested inbox file was not deleted" }
$jobFile = Join-Path $Project "output/$job/$job.job.json"
$stored = Get-Content -Raw -Encoding UTF8 $jobFile | ConvertFrom-Json
if ($stored.scalars.client_name.value -ne $name) {
    Fail "client_name arrived as '$($stored.scalars.client_name.value)'"
}
if ($stored.scalars.services_description.value.Length -ne 11000) {
    Fail "the 11,000-character value arrived with length $($stored.scalars.services_description.value.Length)"
}

# 3. Out-File's default encoding.
$lines[0] = "!turn 3"
$default = Join-Path $inbox "body_default.txt"
$lines | Out-File -FilePath $default
$set2 = Invoke-Coquill @("set", $job, "--in", $default)
if ($PSVersionTable.PSVersion.Major -lt 6) {
    if ($set2.Code -ne 5) { Fail "a UTF-16 body on 5.1 should be refused whole (exit 5), got $($set2.Code)" }
} else {
    if ($set2.Code -ne 0 -and $set2.Code -ne 4) { Fail "Out-File body on 7: set exited $($set2.Code)" }
}

Write-Host "OK: PowerShell $($PSVersionTable.PSVersion) file transport"
Remove-Item -Recurse -Force $Project
exit 0
