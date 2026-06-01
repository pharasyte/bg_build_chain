param(
    [string]$ProjectRoot = $(if ($env:PROJECT_ROOT) { $env:PROJECT_ROOT } else { (Get-Location).Path }),
    [string]$SourcePath = $(if ($env:SFSE_SOURCE_PATH) { $env:SFSE_SOURCE_PATH } else { "SFSE" }),
    [string]$OutputPath = $(if ($env:SFSE_OUTPUT_PATH) { $env:SFSE_OUTPUT_PATH } else { "dist/SFSE" }),
    [string]$Configuration = $(if ($env:BUILD_CONFIGURATION) { $env:BUILD_CONFIGURATION } elseif ($env:BUILD_MODE) { $env:BUILD_MODE } else { "Release" }),
    [string]$Platform = $(if ($env:BUILD_PLATFORM) { $env:BUILD_PLATFORM } else { "x64" }),
    [string]$SolutionPath,
    [string]$ProjectPath,
    [string]$CMakeSourcePath,
    [string]$CMakeBuildPath,
    [string]$BuildCommand,
    [switch]$SkipBuild,
    [switch]$Clean,
    [switch]$RequireBuild,
    [switch]$RequireArtifacts
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-ProjectPath {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PathValue
    )

    if ([System.IO.Path]::IsPathRooted($PathValue)) {
        return [System.IO.Path]::GetFullPath($PathValue)
    }

    return [System.IO.Path]::GetFullPath((Join-Path $ProjectRoot $PathValue))
}

function Find-FirstFile {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Patterns
    )

    $ignoredRoots = @(".git", ".vs", "build", "dist", "out")
    foreach ($pattern in $Patterns) {
        $file = Get-ChildItem -Path $ProjectRoot -Filter $pattern -File -Recurse -ErrorAction SilentlyContinue |
            Where-Object {
                $relative = [System.IO.Path]::GetRelativePath($ProjectRoot, $_.FullName)
                $parts = $relative -split '[\\/]'
                -not ($parts | Where-Object { $ignoredRoots -contains $_ })
            } |
            Select-Object -First 1

        if ($file) {
            return $file.FullName
        }
    }

    return $null
}

function Get-MSBuildPath {
    $msbuild = Get-Command msbuild.exe -ErrorAction SilentlyContinue
    if ($msbuild) {
        return $msbuild.Source
    }

    $programFilesX86 = ${env:ProgramFiles(x86)}
    if (-not $programFilesX86) {
        return $null
    }

    $vswhere = Join-Path $programFilesX86 "Microsoft Visual Studio/Installer/vswhere.exe"
    if (Test-Path $vswhere) {
        $resolved = & $vswhere -latest -products * -requires Microsoft.Component.MSBuild -find "MSBuild/**/Bin/MSBuild.exe" | Select-Object -First 1
        if ($resolved) {
            return $resolved
        }
    }

    return $null
}

function Invoke-NativeBuild {
    if ($SkipBuild) {
        Write-Host "Skipping native build."
        return $false
    }

    if ($BuildCommand) {
        Write-Host "Running build command: $BuildCommand"
        Invoke-Expression $BuildCommand
        if ($LASTEXITCODE -ne 0) {
            throw "Build command failed with exit code $LASTEXITCODE."
        }
        return $true
    }

    $resolvedProjectPath = $null
    if ($ProjectPath) {
        $resolvedProjectPath = Resolve-ProjectPath $ProjectPath
    }

    $resolvedSolutionPath = $null
    if ($SolutionPath) {
        $resolvedSolutionPath = Resolve-ProjectPath $SolutionPath
    }

    if (-not $resolvedSolutionPath -and -not $resolvedProjectPath) {
        $resolvedSolutionPath = Find-FirstFile @("*.sln")
    }

    if (-not $resolvedProjectPath -and -not $resolvedSolutionPath) {
        $resolvedProjectPath = Find-FirstFile @("*.vcxproj")
    }

    if ($resolvedSolutionPath -or $resolvedProjectPath) {
        $buildTarget = if ($resolvedSolutionPath) { $resolvedSolutionPath } else { $resolvedProjectPath }
        $msbuild = Get-MSBuildPath
        if (-not $msbuild) {
            throw "MSBuild was not found. Install Visual Studio Build Tools, add msbuild.exe to PATH, or pass -BuildCommand."
        }

        Write-Host "Building $buildTarget with MSBuild ($Configuration|$Platform)."
        & $msbuild $buildTarget "/p:Configuration=$Configuration" "/p:Platform=$Platform" /m
        if ($LASTEXITCODE -ne 0) {
            throw "MSBuild failed with exit code $LASTEXITCODE."
        }
        return $true
    }

    $resolvedCMakeSourcePath = $null
    if ($CMakeSourcePath) {
        $resolvedCMakeSourcePath = Resolve-ProjectPath $CMakeSourcePath
    } elseif (Test-Path (Join-Path $ProjectRoot "CMakeLists.txt")) {
        $resolvedCMakeSourcePath = $ProjectRoot
    }

    if ($resolvedCMakeSourcePath) {
        $cmake = Get-Command cmake.exe -ErrorAction SilentlyContinue
        if (-not $cmake) {
            throw "CMake was not found. Install CMake, add cmake.exe to PATH, or pass -BuildCommand."
        }

        $resolvedCMakeBuildPath = if ($CMakeBuildPath) {
            Resolve-ProjectPath $CMakeBuildPath
        } else {
            Resolve-ProjectPath (Join-Path "build" "native")
        }

        if (-not (Test-Path (Join-Path $resolvedCMakeBuildPath "CMakeCache.txt"))) {
            New-Item -ItemType Directory -Path $resolvedCMakeBuildPath -Force | Out-Null
            Write-Host "Configuring CMake project at $resolvedCMakeSourcePath."
            & $cmake.Source -S $resolvedCMakeSourcePath -B $resolvedCMakeBuildPath -A $Platform
            if ($LASTEXITCODE -ne 0) {
                throw "CMake configure failed with exit code $LASTEXITCODE."
            }
        }

        Write-Host "Building CMake project ($Configuration)."
        & $cmake.Source --build $resolvedCMakeBuildPath --config $Configuration --parallel
        if ($LASTEXITCODE -ne 0) {
            throw "CMake build failed with exit code $LASTEXITCODE."
        }
        return $true
    }

    if ($RequireBuild) {
        throw "No native build target was found. Pass -SolutionPath, -ProjectPath, -CMakeSourcePath, or -BuildCommand."
    }

    Write-Host "No native build target found; staging SFSE artifacts only."
    return $false
}

function Copy-ArtifactTree {
    $source = Resolve-ProjectPath $SourcePath
    $destination = Resolve-ProjectPath $OutputPath

    if (-not (Test-Path $source)) {
        if ($RequireArtifacts) {
            throw "Artifact source does not exist: $source"
        }
        Write-Host "Artifact source does not exist; nothing to stage: $source"
        return
    }

    if ($Clean -and (Test-Path $destination)) {
        Remove-Item -LiteralPath $destination -Recurse -Force
    }

    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    Copy-Item -Path (Join-Path $source "*") -Destination $destination -Recurse -Force
    Write-Host "Staged SFSE artifacts from $source to $destination."
}

$ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)
if (-not (Test-Path $ProjectRoot)) {
    throw "Project root does not exist: $ProjectRoot"
}

Invoke-NativeBuild | Out-Null
Copy-ArtifactTree
