# 智能职业机会与求职工作台

智能职业机会与求职工作台（Career Workbench）是供个人本地使用的职业机会与求职管理工具。项目面向多个岗位族，未来将基于用户真实的工作经历、项目素材、技能证据、职业偏好和岗位 JD，支持职业画像、机会发现、岗位匹配、定制简历、面试训练、能力补强及投递反馈闭环。

软件测试与质量是第一版重点方向之一，但不是系统唯一支持的岗位类型。核心代码、数据目录和基础架构保持岗位无关，便于后续扩展新的岗位族。

## 当前阶段

当前处于第三阶段 B，已在便携式基础骨架上实现职业画像核心功能及本地数据管理：

- SQLite 轻量迁移和迁移文件校验；
- 单职业画像的基本信息与职业偏好；
- 工作经历和项目经历；
- 易填写的技能与真实经历关联；
- 原始材料本地上传、SHA256 索引、归档和安全删除；
- 中文职业画像概览与编辑页面；
- 职业画像 JSON 导入、导出、预览和合并；
- SQLite 与原始材料的完整 ZIP 备份、校验和安全恢复；
- 导入和恢复前自动备份当前数据。

岗位库、JD 结构化、当前激活 JD、岗位匹配、职业机会发现、简历生成、
Word/PDF 简历导出、AI API、面试训练和投递管理尚未实现。

## 后续规划

- 职业画像
- 机会发现
- 岗位库
- 岗位匹配
- 简历工作台
- 面试训练
- 能力补强
- 投递跟踪

第一版未来优先规划以下岗位族：软件测试与质量、自动化测试与测试开发、AI 测试与大模型评测、数据质量、金融与企业软件质量、AI 应用与 FDE、解决方案与实施交付、业务分析与产品质量。本阶段仅记录规划，不实现相关数据、页面或规则。

## 技术栈

Python 3.11+、Streamlit、SQLite（标准库 `sqlite3`）、pytest、pathlib、python-dotenv 和 Git。

## 目录结构

`src/` 为源码，`tests/` 为测试，`docs/` 为项目文档，`scripts/` 为安装和验证脚本；`user_data/` 保存本地数据库、源文件、生成文件和日志，且不会提交到 Git。

## 安装

需要 Python 3.11 或更高版本。在项目根目录使用 PowerShell 7 执行：

```powershell
.\scripts\setup.ps1
```

该脚本会创建 `.venv` 并安装依赖。也可手动执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
```

## 启动与测试

```powershell
.\start.ps1
.\scripts\verify.ps1
```

或使用 `start.bat`。启动命令为 `python -m streamlit run src/job_workbench/app.py`，测试命令为 `python -m pytest -q`。

## 数据、SQLite 与备份

默认数据位于 `user_data/`，数据库为 `user_data/database/job_workbench.db`。可在 `.env` 中通过 `JOB_WORKBENCH_DATA_DIR` 覆盖数据目录；未配置 `.env` 时可正常运行。

工作台“数据管理”页面提供两种数据文件：

- JSON：用于结构化职业画像的迁移、合并和替换，不包含原始材料文件内容；
- ZIP：使用 SQLite backup API 创建一致性数据库副本，并包含原始材料、职业画像 JSON 和 SHA256 校验清单。

完整 ZIP 备份默认保存到 `user_data/backups/`。ZIP 恢复和 JSON 导入前会自动创建当前数据备份。

## 迁移

关闭工作台后，复制或压缩整个项目目录。新电脑安装 Python，删除或忽略旧 `.venv`，重新创建虚拟环境、安装依赖、运行测试并启动。`.venv` 不属于迁移必需内容；`user_data` 中的数据库、附件和生成文件会随目录迁移。

## Git 与个人数据

Git 只保存程序代码与文档，不保存个人数据。`.env`、`user_data/`、SQLite 数据库及其简历、JD、项目材料、面试记录和导出文件均被忽略。

## 常见问题

- 找不到 `.venv`：先运行 `.\scripts\setup.ps1`。
- 启动失败：确认 Python 为 3.11+，然后执行 `.\scripts\verify.ps1`。
- 移动目录后：无需修改代码；重新创建虚拟环境即可。
