# Keep ordinary $args: advanced parameters can consume Docker's -d as -Debug.
$composeArgs = $args
$ErrorActionPreference = 'Stop'
if ($env:PROJECT_JOBS_ENV_SCRIPT) {
    if (-not (Test-Path -LiteralPath $env:PROJECT_JOBS_ENV_SCRIPT -PathType Leaf)) {
        throw 'PROJECT_JOBS_ENV_SCRIPT does not exist'
    }
    . $env:PROJECT_JOBS_ENV_SCRIPT
}
if ($composeArgs.Count -eq 0) { throw 'Provide a Compose command, for example: ps' }
if ($composeArgs[0].StartsWith('-')) {
    throw 'Provide the command first; configure deployment variables through PROJECT_JOBS_ENV_SCRIPT.'
}
if ($composeArgs[0] -in @('up', 'start', 'restart', 'run')) {
    $nativeJobs = Get-CimInstance Win32_Process | Where-Object {
        $_.Name -eq 'python.exe' -and $_.CommandLine -match '-m celery -A erp_server (worker|beat)'
    }
    if ($nativeJobs) { throw 'Native Celery processes exist; verify and stop them before cutover.' }
    $stateFile = Join-Path $env:PROJECT_JOBS_STATE_DIR 'celerybeat-schedule'
    if (-not (Test-Path -LiteralPath $stateFile -PathType Leaf)) {
        throw 'Missing imported Beat state. Refusing to silently create a new schedule.'
    }
}
# Both Celery service commands run the combined IAM/project preflight supervisor before
# Celery, including automatic restarts of recreated containers. Keep that command;
# a shell-side env check cannot detect custom Django settings overrides.
& docker compose -f "$PSScriptRoot/compose.yaml" @composeArgs
exit $LASTEXITCODE
