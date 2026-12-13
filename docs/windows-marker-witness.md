# Native Windows dependency-marker witness (issue #6)

Use native Windows x64 and CPython 3.12 in a fresh environment, from the project root.
Do not substitute WSL, a generated target profile, or a cross-platform pip run.
The generated wheels contain synthetic Python code and no private metadata.
The independent comparison is pip's native no-index resolver, not pip with
cross-platform target flags. The dependency wheel is deliberately pure Python:
this test isolates the Windows marker rather than the ABI/tag selection.

```powershell
py -3.12 -m venv .venv-marker
$python = Join-Path $PWD '.venv-marker\Scripts\python.exe'
& $python -c "import sys, platform; assert sys.platform == 'win32' and sys.version_info[:2] == (3, 12) and sys.implementation.name == 'cpython' and platform.machine().upper() == 'AMD64'"
if ($LASTEXITCODE -ne 0) { throw 'Use native Windows x64 CPython 3.12.' }
& $python -m pip install 'wheel-relay==0.3.2'
if ($LASTEXITCODE -ne 0) { throw 'Tool setup failed.' }
$version = & $python -m wheel_relay --version
if ($LASTEXITCODE -ne 0 -or $version -ne '0.3.2') { throw 'Expected Wheel Relay 0.3.2.' }
Write-Host "Wheel Relay $version"
& $python -m pip --version
& $python tools/wheel-relay/examples/windows_marker_witness.py marker-run
if ($LASTEXITCODE -ne 0) { throw 'Fixture generation failed. Use a fresh directory.' }
& $python -m wheel_relay target --output marker-run/target.json
if ($LASTEXITCODE -ne 0) { throw 'Target capture failed.' }
& $python -m wheel_relay marker-env --output marker-run/markers.json
if ($LASTEXITCODE -ne 0) { throw 'Marker capture failed.' }

foreach ($case in 'complete', 'missing') {
    $dir = "marker-run/$case"
    & $python -m pip --isolated install --disable-pip-version-check --dry-run --ignore-installed --no-index --only-binary=:all: --find-links "$dir/wheels" 'relay-marker-app==1.0'
    $pipCode = $LASTEXITCODE
    & $python -m wheel_relay bundle --wheelhouse "$dir/wheels" --lock "$dir/lock.json" --target marker-run/target.json --output "$dir/bundle"
    if ($LASTEXITCODE -ne 0) { throw "Bundle setup failed for $case; not a marker result." }
    & $python -m wheel_relay verify --bundle "$dir/bundle" --trusted-lock "$dir/lock.json" --trusted-target marker-run/target.json
    if ($LASTEXITCODE -ne 0) { throw "Transfer verification failed for $case; not a marker result." }
    & $python -m wheel_relay check-deps --bundle "$dir/bundle" --trusted-lock "$dir/lock.json" --marker-env marker-run/markers.json
    $relayCode = $LASTEXITCODE
    Write-Host "$case pip=$pipCode relay=$relayCode"
    $expected = if ($case -eq 'complete') { 0 } else { 1 }
    if ($pipCode -ne $expected -or $relayCode -ne $expected) {
        throw "Unexpected marker result for $case; report the observed codes, not a pass."
    }
}
```

Expected on native Windows: `complete pip=0 relay=0`, with pip planning
both packages and Relay reporting one active dependency edge;
`missing pip=1 relay=1`, with both diagnostics naming `relay-marker-win`.
The missing case has a valid app-only transfer bundle: the marker audit,
not a replaced wheel/hash or a broken manifest, should identify the gap.
Pip receives only the app as a root, so it must discover the dependency
through metadata. This dry run does not install or prove an application works.

For the issue, report the CPython, pip and Wheel Relay versions; the four
exit codes; and only these target values: `sys_platform`, `platform_machine`,
`implementation_name`, and `python_version` from the `environment` object in
`markers.json`. Copy only the required-package diagnostic with local paths
removed. Do not attach raw logs, wheel files, full target/profile files,
environment dumps, host or account names, or local paths.
