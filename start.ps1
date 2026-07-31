$ErrorActionPreference = 'Stop'
$utf8Encoding = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $utf8Encoding
[Console]::OutputEncoding = $utf8Encoding
$OutputEncoding = $utf8Encoding
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:STREAMLIT_BROWSER_GATHER_USAGE_STATS = 'false'
$env:STREAMLIT_SERVER_SHOW_EMAIL_PROMPT = 'false'
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) { throw '未找到 .venv。请先执行 .\scripts\setup.ps1。' }

Set-Location $projectRoot
& $venvPython -c "from job_workbench.config import get_paths, initialize_data_directories; from job_workbench.database import initialize_database; paths=get_paths(); initialize_data_directories(paths); initialize_database(paths.database_path)"
if ($LASTEXITCODE -ne 0) { throw '初始化数据目录或 SQLite 数据库失败。' }
Write-Host '正在启动智能职业机会与求职工作台……'
& $venvPython -m streamlit run src/job_workbench/app.py --server.showEmailPrompt false --browser.gatherUsageStats false
