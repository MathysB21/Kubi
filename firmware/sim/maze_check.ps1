# Build the maze board checker against the real MazeGame/MazeBoards sources
# and run it. See the header of sim/src/maze_check.cpp for what it checks.
# It runs from a temp directory: the Preferences mock writes kubi_sim_prefs.txt
# in the working directory, and the sim's own prefs must not be touched.
# Checking every board is shared out over the PC's cores; only failures and
# totals are printed (-Verbose shows every board). --show N prints board N.
$ErrorActionPreference = "Stop"
$verbose = $args -contains "-Verbose"
$pass = @($args | Where-Object { $_ -ne "-Verbose" })
$sim = Split-Path -Parent $MyInvocation.MyCommand.Definition
$fw = Split-Path -Parent $sim
$work = Join-Path $env:TEMP "kubi_maze_check"
New-Item -ItemType Directory -Force $work | Out-Null
$exe = Join-Path $work "maze_check.exe"
& clang++ -std=c++17 -O2 -I "$sim\include" -I "$fw\include" -I "$fw\src" "$sim\src\maze_check.cpp" "$fw\src\MazeGame.cpp" "$fw\src\MazeBoards.cpp" "$fw\src\MazePack.cpp" "$sim\src\TFT_eSPI_Mock.cpp" -static -lws2_32 -o $exe
if ($LASTEXITCODE -ne 0) { throw "maze_check build failed" }
if ($pass.Count) {
    Push-Location $work
    try { & $exe @pass; $code = $LASTEXITCODE } finally { Pop-Location }
    exit $code
}
# What the player has: best times from the old format, trophies, the gold skin
$bad = 0; $ok = 0
foreach ($mode in "--progress", "--progress-gold") {
    $dir = Join-Path $work $mode.TrimStart("-")
    New-Item -ItemType Directory -Force $dir | Out-Null
    Remove-Item -ErrorAction SilentlyContinue (Join-Path $dir "kubi_sim_prefs.txt")
    Push-Location $dir
    try { & $exe $mode; if ($LASTEXITCODE -ne 0) { $bad++ } } finally { Pop-Location }
}
$parts = [Math]::Max(1, [Math]::Min(12, [Environment]::ProcessorCount - 4))
$runs = 0..($parts - 1) | ForEach-Object {
    $dir = Join-Path $work "part$_"
    New-Item -ItemType Directory -Force $dir | Out-Null
    Remove-Item -ErrorAction SilentlyContinue (Join-Path $dir "kubi_sim_prefs.txt")
    $p = Start-Process $exe -ArgumentList "--part", $_, $parts -WorkingDirectory $dir -NoNewWindow -PassThru -RedirectStandardOutput (Join-Path $dir "out.txt")
    $null = $p.Handle   # keeps ExitCode readable after it ends
    [pscustomobject]@{ P = $p; Out = Join-Path $dir "out.txt" }
}
foreach ($r in $runs) {
    $r.P.WaitForExit()
    if ($r.P.ExitCode -ne 0) { $bad++ }
    foreach ($line in Get-Content $r.Out) {
        if ($line -cmatch ' PASS$') { $ok++; if ($verbose) { $line } }
        elseif ($line -cmatch 'FAIL|WRONG') { $line }
    }
}
if ($bad) { "FAIL: $ok boards pass, see the lines above"; exit 1 }
"PASS: all $ok boards pass, progress too"
