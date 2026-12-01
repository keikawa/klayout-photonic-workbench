# SPDX-License-Identifier: MPL-2.0
param([string[]]$Reports)
$ErrorActionPreference = 'Stop'
$pwbRoot = Split-Path -Parent $PSScriptRoot
if (-not $Reports) {
    $pwbReference = & (Join-Path $pwbRoot 'launch-dev.ps1') -Check -Reference
    $pwbSource = & (Join-Path $pwbRoot 'launch-dev.ps1') -Check
    $pwbPackaged = & (Join-Path $pwbRoot 'launch-dev.ps1') -Check -Packaged
    $Reports = @($pwbReference.Report, $pwbSource.Report, $pwbPackaged.Report)
}
if ($Reports.Count -ne 3) { throw 'Supply reference, source and packaged reports, in that order.' }
$pwbResults = @($Reports | ForEach-Object { Get-Content -LiteralPath $_ -Raw | ConvertFrom-Json })
foreach ($pwbResult in $pwbResults) {
    if ($pwbResult.status -ne 'passed') { throw 'Input check failed.' }
}
$pwbExpected = $pwbResults[0].inheritance | ConvertTo-Json -Depth 100 -Compress
foreach ($pwbResult in $pwbResults | Select-Object -Skip 1) {
    if (($pwbResult.inheritance | ConvertTo-Json -Depth 100 -Compress) -cne $pwbExpected) {
        $pwbDifferent = @()
        foreach ($pwbField in $pwbResults[0].inheritance.PSObject.Properties.Name) {
            if (($pwbResult.inheritance.$pwbField | ConvertTo-Json -Depth 100 -Compress) -cne
                ($pwbResults[0].inheritance.$pwbField | ConvertTo-Json -Depth 100 -Compress)) {
                $pwbDifferent += $pwbField
            }
        }
        throw ("Inheritance mismatch: " + ($pwbDifferent -join ', '))
    }
}
$pwbSummary = [ordered]@{
    status = 'passed'
    reports = $Reports
    klayout = $pwbResults[0].klayout_version
    pcells = $pwbResults[0].inheritance.pcell_names.Count
    geometry_cases = @($pwbResults[0].inheritance.cases.PSObject.Properties).Count
    process_json_source = $pwbResults[1].process_json
    process_json_packaged = $pwbResults[2].process_json
    pdk_json_source = $pwbResults[1].pdk_json
    pdk_json_packaged = $pwbResults[2].pdk_json
    port_persistence_source = $pwbResults[1].port_persistence.status
    port_persistence_packaged = $pwbResults[2].port_persistence.status
    component_api_source = $pwbResults[1].component_api
    component_api_packaged = $pwbResults[2].component_api
    technology_source = $pwbResults[1].technology
    technology_packaged = $pwbResults[2].technology
    process_isolation_source = $pwbResults[1].process_isolation
    process_isolation_packaged = $pwbResults[2].process_isolation
    intentional_layer_change = 'Elec_Resistor: contact 18/5 -> 16/0; geometry compared after explicit layer mapping'
    intentional_port_change = 'Port directions are outward; helper geometry is compared without endpoint order; signed directions are tested separately'
    intentional_arc_fix = 'One radius-warning case: zero-length straight caps repaired; core checked against analytic quarter-circle, other shapes compared to reference'
    routing_source = $pwbResults[1].routing
    routing_packaged = $pwbResults[2].routing
    compared = @('parameters','geometry including port helpers/text','extraction cross sections','GDS roundtrip','automatic path conversion','trench output')
}
$pwbSummaryPath = Join-Path $pwbRoot '.dev/inheritance-comparison.json'
$pwbSummary | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $pwbSummaryPath -Encoding utf8
Write-Output ("PASS: inheritance comparison. Report: " + $pwbSummaryPath)
