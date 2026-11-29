param([switch]$WithVector, [switch]$WithPostgis, [switch]$PostgisBundleOnly)
$ErrorActionPreference = 'Stop'
# Townlight's own exact copy comes first; the PostGIS project's server is the fallback.
$postgisSources = @(
  @{ Name = 'Townlight mirror'; Url = 'https://github.com/townlight/third-party/releases/download/postgis-bundle-pg17-3.6.2/postgis-bundle-pg17-3.6.2x64.zip'; Attempts = 3 },
  @{ Name = 'download.osgeo.org'; Url = 'https://download.osgeo.org/postgis/windows/pg17/archive/postgis-bundle-pg17-3.6.2x64.zip'; Attempts = 6 }
)
$postgisSha256 = '7ba180ee2a352987b9a2f194673652c59483b55852295ccf401dceccd8765425'
function Get-PostgisBundle([string]$Destination) {
  # Use a cached copy when its hash matches; otherwise download with retries.
  if ((Test-Path -LiteralPath $Destination) -and ((Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash.ToLowerInvariant() -eq $postgisSha256)) {
    Write-Output 'PostGIS bundle restored from the CI cache.'
    return
  }
  $folder = Split-Path -Parent $Destination
  if ($folder) { New-Item -ItemType Directory -Force -Path $folder | Out-Null }
  foreach ($source in $postgisSources) {
    # Never resume a partial file from a different source.
    Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
    $attempts = $source.Attempts
    for ($attempt = 1; $attempt -le $attempts; $attempt++) {
      # --continue-at - resumes a partial file, so a dropped connection does not restart the download.
      # --speed-limit/--speed-time end a stalled transfer (under 1 KB/s for 60 s) so the next attempt can resume.
      & curl.exe --fail --location --silent --show-error --connect-timeout 30 --speed-limit 1024 --speed-time 60 --continue-at - --output $Destination $source.Url
      $curlExit = $LASTEXITCODE
      if ($curlExit -eq 0) {
        if ((Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash.ToLowerInvariant() -eq $postgisSha256) {
          Write-Output "PostGIS bundle downloaded from $($source.Name) on attempt $attempt."
          return
        }
        Write-Warning "PostGIS download from $($source.Name), attempt ${attempt}: hash mismatch; starting over."
        Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
      } elseif ($curlExit -eq 33) {
        Write-Warning "PostGIS download from $($source.Name), attempt ${attempt}: server refused to resume; starting over."
        Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
      } else {
        Write-Warning "PostGIS download from $($source.Name), attempt ${attempt} failed (curl exit $curlExit); the next attempt resumes."
      }
      if ($attempt -lt $attempts) { Start-Sleep -Seconds ([Math]::Min(120, 15 * [Math]::Pow(2, $attempt - 1))) }
    }
    Write-Warning "PostGIS download from $($source.Name) failed; trying the next source."
  }
  Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
  throw 'PostGIS download failed from every source (download or hash mismatch).'
}
function Get-PostgisArchivePath {
  if ($env:POSTGIS_BUNDLE_PATH) { return $env:POSTGIS_BUNDLE_PATH }
  return (Join-Path $env:RUNNER_TEMP 'postgis.zip')
}
if ($PostgisBundleOnly) {
  Get-PostgisBundle (Get-PostgisArchivePath)
  return
}
$pgroot = $env:PGROOT
if (-not $pgroot) { $pgroot = 'C:\Program Files\PostgreSQL\17' }
$pgbin = Join-Path $pgroot 'bin'
if (-not (Test-Path (Join-Path $pgbin 'initdb.exe'))) { throw 'Hosted Windows PostgreSQL 17 tools are missing.' }
if ($WithVector) {
  $vector = Join-Path $env:RUNNER_TEMP 'townlight-test-pgvector'
  git clone --depth 1 --branch v0.8.2 https://github.com/pgvector/pgvector.git $vector
  if ($LASTEXITCODE -ne 0) { throw 'pgvector source checkout failed.' }
  $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
  $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
  $devcmd = Join-Path $vs 'Common7\Tools\VsDevCmd.bat'
  if (-not (Test-Path $devcmd)) { throw 'Hosted MSVC build tools are missing.' }
  Push-Location $vector
  try {
    $command = 'call "' + $devcmd + '" -arch=x64 -host_arch=x64 >nul && set "PGROOT=' + $pgroot + '" && nmake /F Makefile.win && nmake /F Makefile.win install'
    & cmd.exe /d /s /c $command
    if ($LASTEXITCODE -ne 0) { throw 'Windows pgvector build/install failed.' }
  } finally { Pop-Location }
}
if ($WithPostgis) {
  $archive = Get-PostgisArchivePath
  Get-PostgisBundle $archive
  $unpack = Join-Path $env:RUNNER_TEMP 'postgis'
  Expand-Archive -LiteralPath $archive -DestinationPath $unpack
  $bundle = Join-Path $unpack 'postgis-bundle-pg17-3.6.2x64'
  foreach ($name in @('bin','lib','share')) {
    Get-ChildItem -LiteralPath (Join-Path $bundle $name) -Force | Copy-Item -Destination (Join-Path $pgroot $name) -Recurse -Force
  }
}
"PGBIN=$pgbin" | Out-File $env:GITHUB_ENV -Append -Encoding utf8
$cluster = Join-Path $env:RUNNER_TEMP 'townlight-test-pg'
$password = [Guid]::NewGuid().ToString('N')
Write-Output "::add-mask::$password"
$pwfile = Join-Path $env:RUNNER_TEMP 'townlight-test-pg-password'
[IO.File]::WriteAllText($pwfile, $password)
try {
  & "$pgbin\initdb.exe" -D $cluster -U postgres --auth=scram-sha-256 --pwfile=$pwfile --encoding=UTF8
  if ($LASTEXITCODE -ne 0) { throw 'Private test cluster initialization failed.' }
} finally { Remove-Item -LiteralPath $pwfile -Force }
& "$pgbin\pg_ctl.exe" -D $cluster -l (Join-Path $env:RUNNER_TEMP 'townlight-test-pg.log') -o '-h 127.0.0.1 -p 55439' -w start
if ($LASTEXITCODE -ne 0) { throw 'Private loopback test cluster failed to start.' }
$env:PGPASSWORD = $password
& "$pgbin\createdb.exe" -h 127.0.0.1 -p 55439 -U postgres planning_p1p2_test
if ($LASTEXITCODE -ne 0) { throw 'Private test database creation failed.' }
"DATABASE_URL=postgresql+asyncpg://postgres:$password@127.0.0.1:55439/postgres" | Out-File $env:GITHUB_ENV -Append -Encoding utf8
"PLANNING_TEST_DATABASE_URL=postgresql+psycopg2://postgres:$password@127.0.0.1:55439/planning_p1p2_test" | Out-File $env:GITHUB_ENV -Append -Encoding utf8

foreach ($name in @('townlight_meetings_windows_test','townlight_zoning_test')) {
  & "$pgbin/createdb.exe" -h 127.0.0.1 -p 55439 -U postgres $name
  if ($LASTEXITCODE -ne 0) { throw "Could not create $name" }
}
"TOWNLIGHT_MEETINGS_TEST_DATABASE_URL=postgresql+psycopg2://postgres:$password@127.0.0.1:55439/townlight_meetings_windows_test" | Out-File $env:GITHUB_ENV -Append -Encoding utf8
"TOWNLIGHT_ZONING_TEST_DATABASE_URL=postgresql+psycopg2://postgres:$password@127.0.0.1:55439/townlight_zoning_test" | Out-File $env:GITHUB_ENV -Append -Encoding utf8
