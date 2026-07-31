$ErrorActionPreference = 'Stop'
$utf8Encoding = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $utf8Encoding
[Console]::OutputEncoding = $utf8Encoding
$OutputEncoding = $utf8Encoding
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$projectRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) { throw '未找到 .venv。请先执行 .\scripts\setup.ps1。' }

Set-Location $projectRoot
& $venvPython -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'pytest 验证失败。' }
& $venvPython -c "from job_workbench.config import get_paths, initialize_data_directories; from job_workbench.database import initialize_database; import job_workbench.app; paths=get_paths(); initialize_data_directories(paths); initialize_database(paths.database_path); print(f'SQLite 验证通过：{paths.database_path}')"
if ($LASTEXITCODE -ne 0) { throw 'SQLite 或 Streamlit 入口验证失败。' }
Write-Host '全部验证成功。'
