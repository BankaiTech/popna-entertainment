# Release the LCO Desk Android app: build the signed APK and put it on lcodesk.in, so the app's
# "Update available" prompt offers it to everyone (and the old TWA app upgrades in place).
#
#   cd D:\React\popna\popna-entertainment
#   .\scripts\release-android.ps1 -Notes "Old dues in Collect. Faster printing."
#
# Before each release: raise versionCode AND versionName in android\app\build.gradle.
# Needs: android\keystore.properties (the old TWA signing key), Android Studio installed, AWS CLI logged in.
#
#   -Notes            shown in the update prompt (keep it short; English)
#   -MinVersionCode   phones below this versionCode MUST update (no "Later"). Leave 0 normally.
#   -SkipBuild        upload an APK you already built (android\app\build\outputs\apk\release\app-release.apk)
param(
  [Parameter(Mandatory = $true)][string]$Notes,
  [int]$MinVersionCode = 0,
  [switch]$SkipBuild,
  [string]$Bucket = "lcodesk.in"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$gradleFile = Join-Path $root "android\app\build.gradle"
$gradle = Get-Content $gradleFile -Raw
$code = [int]([regex]::Match($gradle, 'versionCode\s+(\d+)').Groups[1].Value)
$name = [regex]::Match($gradle, 'versionName\s+"([^"]+)"').Groups[1].Value
if (-not $code -or -not $name) { Write-Host "Could not read versionCode / versionName from $gradleFile" -ForegroundColor Red; exit 1 }
if ($name -notmatch '^[\w.-]+$') { Write-Host "versionName '$name' may only use letters, digits, dots and dashes." -ForegroundColor Red; exit 1 }

if (-not (Test-Path (Join-Path $root "android\keystore.properties"))) {
  Write-Host "android\keystore.properties is missing: the APK would not be signed with the TWA key. See android\README-APP.md." -ForegroundColor Red
  exit 1
}

# Never offer an older or equal version than the one already published.
$current = $null
try { $current = (aws s3 cp "s3://$Bucket/downloads/android-release.json" - 2>$null | Out-String) | ConvertFrom-Json } catch { }
if ($current -and $current.versionCode -ge $code) {
  Write-Host "lcodesk.in already offers versionCode $($current.versionCode) ($($current.versionName)). Raise versionCode in build.gradle (now $code)." -ForegroundColor Red
  exit 1
}

if (-not $SkipBuild) {
  Write-Host "1/4 Building the web app for Android..." -ForegroundColor Cyan
  npm run build:android
  if ($LASTEXITCODE -ne 0) { Write-Host "Web build failed. Nothing uploaded." -ForegroundColor Red; exit 1 }

  Write-Host "2/4 Building the signed APK (Gradle, a few minutes the first time)..." -ForegroundColor Cyan
  if (-not $env:JAVA_HOME) {
    $jbr = "C:\Program Files\Android\Android Studio\jbr"
    if (Test-Path $jbr) { $env:JAVA_HOME = $jbr }
  }
  if (-not $env:ANDROID_HOME -and -not (Test-Path (Join-Path $root "android\local.properties"))) {
    $sdk = Join-Path $env:LOCALAPPDATA "Android\Sdk"
    if (Test-Path $sdk) { $env:ANDROID_HOME = $sdk }
  }
  Push-Location (Join-Path $root "android")
  .\gradlew.bat assembleRelease
  $ok = $LASTEXITCODE -eq 0
  Pop-Location
  if (-not $ok) { Write-Host "APK build failed. Nothing uploaded." -ForegroundColor Red; exit 1 }
}

$apk = Join-Path $root "android\app\build\outputs\apk\release\app-release.apk"
if (-not (Test-Path $apk)) { Write-Host "No signed APK at $apk (an unsigned build is app-release-unsigned.apk: check keystore.properties)." -ForegroundColor Red; exit 1 }

$file = "lcodesk-$name.apk"
Write-Host "3/4 Uploading $file ..." -ForegroundColor Cyan
aws s3 cp $apk "s3://$Bucket/downloads/$file" --content-type "application/vnd.android.package-archive" --cache-control "public, max-age=31536000, immutable"
if ($LASTEXITCODE -ne 0) { Write-Host "Upload failed." -ForegroundColor Red; exit 1 }
# Same file under a fixed name, for a "Download the app" link on the website.
aws s3 cp $apk "s3://$Bucket/downloads/lcodesk.apk" --content-type "application/vnd.android.package-archive" --cache-control "no-cache"
if ($LASTEXITCODE -ne 0) { Write-Host "Upload failed." -ForegroundColor Red; exit 1 }

Write-Host "4/4 Publishing the update (phones see it within a few hours, or on next start)..." -ForegroundColor Cyan
$release = [ordered]@{
  versionCode = $code
  versionName = $name
  apkUrl      = "https://lcodesk.in/downloads/$file"
  notes       = $Notes
}
if ($MinVersionCode -gt 0) { $release.minVersionCode = $MinVersionCode }
$tmp = Join-Path $env:TEMP "android-release.json"
# UTF-8 without BOM (PowerShell 5's -Encoding UTF8 adds a BOM, which breaks JSON readers).
[IO.File]::WriteAllText($tmp, ($release | ConvertTo-Json), (New-Object System.Text.UTF8Encoding($false)))
aws s3 cp $tmp "s3://$Bucket/downloads/android-release.json" --content-type "application/json" --cache-control "no-cache"
if ($LASTEXITCODE -ne 0) { Write-Host "Upload failed." -ForegroundColor Red; exit 1 }

Write-Host "Done: LCO Desk $name ($code) is live at https://lcodesk.in/downloads/$file" -ForegroundColor Green
