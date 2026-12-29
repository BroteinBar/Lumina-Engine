<#
.SYNOPSIS
Build Lumina's patched Effekseer for Godot 4 (1.70e.10 + lumina-manual-update.patch)
for Windows x86_64 using MSVC (or MinGW) and install libeffekseer.x86_64.dll into
project/addons/effekseer/bin/windows/.

.DESCRIPTION
Run from a Visual Studio x64 Native Tools Developer PowerShell (or with cl.exe / python / git on PATH):
  .\scripts\build_effekseer_windows.ps1
#>
param(
    [string]$WorkDir = "",
    [string]$OutputDir = "",
    [switch]$UseMingw
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ([string]::IsNullOrWhiteSpace($WorkDir)) {
    $WorkDir = Join-Path $Root ".work\efk_build_win"
}
$WorkDir = [IO.Path]::GetFullPath($WorkDir)
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $Root "project\addons\effekseer\bin\windows"
}
$OutputDir = [IO.Path]::GetFullPath($OutputDir)
function Assert-NativeSuccess([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed with exit code $LASTEXITCODE" }
}
$Tag = "1.70e.10"
$Patch = Join-Path $Root "third_party\effekseer_godot4\lumina-manual-update.patch"

New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
Push-Location $WorkDir
try {
    $Repo = Join-Path $WorkDir "EffekseerForGodot4"
    if (-not (Test-Path $Repo)) {
        git clone -q --depth 1 --branch $Tag --recurse-submodules --shallow-submodules `
            https://github.com/effekseer/EffekseerForGodot4.git
        Assert-NativeSuccess "Clone"
        git -C $Repo apply $Patch
        Assert-NativeSuccess "Patch"
    }
    git -C $Repo apply --reverse --check $Patch
    Assert-NativeSuccess "Verify manual update patch"

    $VenvPy = Join-Path $WorkDir "sconsenv\Scripts\python.exe"
    $Scons = Join-Path $WorkDir "sconsenv\Scripts\scons.exe"
    if (-not (Test-Path $Scons)) {
        python -m venv (Join-Path $WorkDir "sconsenv")
        Assert-NativeSuccess "Create venv"
        & $VenvPy -m pip install -q scons
        Assert-NativeSuccess "Install SCons"
    }

    $CppDir = Join-Path $Repo "Dev\Cpp"
    Push-Location $CppDir
    try {
        & $VenvPy -c "import os, sys; sys.path.insert(0, os.getcwd()); bg = __import__('godot-cpp.binding_generator').binding_generator; os.chdir('godot-cpp'); bg.generate_bindings('gdextension/extension_api.json', False, bits='64')"
        Assert-NativeSuccess "Generate bindings"

        $Jobs = [Math]::Max(1, [int]([Environment]::ProcessorCount / 2))
        $SconsArgs = @("-j$Jobs", "platform=windows", "arch=x86_64", "target=template_release")
        if ($UseMingw) {
            $SconsArgs += "use_mingw=yes"
        }
        & $Scons @SconsArgs
        Assert-NativeSuccess "Build"

        $BuiltDll = Join-Path $Repo "Dev\Godot\addons\effekseer\bin\windows\libeffekseer.x86_64.dll"
        $Bytes = [IO.File]::ReadAllBytes($BuiltDll)
        $Offset = [BitConverter]::ToInt32($Bytes, 60)
        if ([BitConverter]::ToUInt16($Bytes, 0) -ne 0x5A4D -or
            [BitConverter]::ToUInt32($Bytes, $Offset) -ne 0x4550 -or
            [BitConverter]::ToUInt16($Bytes, ($Offset + 4)) -ne 0x8664 -or
            ([BitConverter]::ToUInt16($Bytes, ($Offset + 22)) -band 0x2000) -eq 0) {
            throw "Expected a Windows x64 DLL at $BuiltDll"
        }
        New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
        $DestDll = Join-Path $OutputDir "libeffekseer.x86_64.dll"
        Copy-Item -Force $BuiltDll $DestDll
        Write-Host "Installed $DestDll"
    } finally {
        Pop-Location
    }
} finally {
    Pop-Location
}
