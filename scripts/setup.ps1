$ErrorActionPreference = 'Stop'
$utf8Encoding = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $utf8Encoding
[Console]::OutputEncoding = $utf8Encoding
$OutputEncoding = $utf8Encoding
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Get-Command python -ErrorAction Stop
$version = & $python.Source --version
if ($version -notmatch 'Python 3\.(1[1-9]|[2-9][0-9])') { throw "需要 Python 3.11 或更高版本，当前版本：$version" }

Set-Location $projectRoot
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    & $python.Source -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw '创建虚拟环境失败。' }
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw '升级 pip 失败。' }
& .\.venv\Scripts\python.exe -m pip install -e '.[dev]'
if ($LASTEXITCODE -ne 0) { throw '安装项目依赖失败。' }
& .\.venv\Scripts\python.exe -c "from job_workbench.config import get_paths, initialize_data_directories; from job_workbench.database import initialize_database; paths=get_paths(); initialize_data_directories(paths); initialize_database(paths.database_path)"
if ($LASTEXITCODE -ne 0) { throw '初始化数据目录或 SQLite 数据库失败。' }
Write-Host '安装和初始化完成。启动命令：.\start.ps1'
