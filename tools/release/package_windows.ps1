# The ROM Builder's package, on Windows with Python 3.14: this folder's
# requirements.txt installed, tools/n64/package_rombuilder.py run with what
# the Linux steps made, the packaged tools tried, and the packaged program
# opened once.
#
#     tools/release/package_windows.ps1 <programs folder> <tools folder> <output folder> [<sight tables folder>]
#
# (the last one: what sight_tables.py fetched; no such folder, no tables)
param([Parameter(Mandatory)] $Programs, [Parameter(Mandatory)] $Tools, [Parameter(Mandatory)] $Out, $Tables)
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot/../.."

python -m pip install --disable-pip-version-check --only-binary :all: --require-hashes -r tools/release/requirements.txt
if ($LASTEXITCODE) { throw "pip failed" }
$sight = @(if ($Tables -and (Test-Path $Tables)) { "--sight-tables", $Tables })
python tools/n64/package_rombuilder.py --out $Out --tools "$Tools/tools" --elf $Programs --invader "$Tools/invader" `
	--custom-elf "$Programs/custom" --pc-expansion-elf "$Programs/pc-expansion" --map-packs-elf "$Programs/map-packs" --ce-tools "$Tools/ce-tools" --online-kit "$Tools/online-kit" @sight
if ($LASTEXITCODE) { throw "package_rombuilder.py failed" }
python tools/release/check_tools.py "$Out/Halo64RomBuilder/_internal/payload/bin"
if ($LASTEXITCODE) { throw "the package's tools cannot be used by everybody" }

# its window opens, with this version in its title
$version = python -c "from tools.n64.version import VERSION; print(VERSION)"
$program = Start-Process "$Out/Halo64RomBuilder/Halo64RomBuilder.exe" -PassThru
foreach ($second in 1..90) {
	Start-Sleep 1
	$program.Refresh()
	if ($program.HasExited) { throw "Halo64RomBuilder.exe ended with code $($program.ExitCode)" }
	if ($program.MainWindowTitle -eq "Halo 64 ROM Builder v$version") { break }
}
$title = $program.MainWindowTitle
Stop-Process $program
if ($title -ne "Halo 64 ROM Builder v$version") { throw "no window of version $version after 90 seconds ('$title')" }
"opened: $title"
