@echo off
chcp 65001 >nul
setlocal
set "PROJECT_ROOT=%~dp0"
set "VENV_PYTHON=%PROJECT_ROOT%.venv\Scripts\python.exe"
set "STREAMLIT_BROWSER_GATHER_USAGE_STATS=false"
set "STREAMLIT_SERVER_SHOW_EMAIL_PROMPT=false"
if not exist "%VENV_PYTHON%" (
  echo 未找到 .venv。请先执行 scripts\setup.ps1。
  exit /b 1
)
cd /d "%PROJECT_ROOT%"
"%VENV_PYTHON%" -c "from job_workbench.config import get_paths, initialize_data_directories; from job_workbench.database import initialize_database; paths=get_paths(); initialize_data_directories(paths); initialize_database(paths.database_path)"
if errorlevel 1 (
  echo 数据目录或数据库初始化失败。
  exit /b 1
)
echo 正在启动智能职业机会与求职工作台……
"%VENV_PYTHON%" -m streamlit run src/job_workbench/app.py --server.showEmailPrompt false --browser.gatherUsageStats false
endlocal
