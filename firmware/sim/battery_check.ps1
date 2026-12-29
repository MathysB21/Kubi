# Build the flat-battery check against the real Battery.h and run it. See the
# header of sim/src/battery_check.cpp for what it models and checks.
$ErrorActionPreference = "Stop"
$sim = Split-Path -Parent $MyInvocation.MyCommand.Definition
$fw = Split-Path -Parent $sim
$work = Join-Path $env:TEMP "kubi_battery_check"
New-Item -ItemType Directory -Force $work | Out-Null
$exe = Join-Path $work "battery_check.exe"
& clang++ -std=c++17 -O2 -Wall -I "$fw\src" "$sim\src\battery_check.cpp" -static -o $exe
if ($LASTEXITCODE -ne 0) { throw "battery_check build failed" }
& $exe
exit $LASTEXITCODE
