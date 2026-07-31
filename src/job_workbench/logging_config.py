"""基础日志配置。"""

from __future__ import annotations

import logging
from pathlib import Path


def configure_logging(logs_dir: Path, level_name: str = "INFO") -> logging.Logger:
    """配置控制台和文件日志；避免重复添加处理器。"""
    logs_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("job_workbench")
    logger.setLevel(getattr(logging, level_name.upper(), logging.INFO))
    logger.propagate = False
    if logger.handlers:
        return logger

    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    for handler in (logging.StreamHandler(), logging.FileHandler(logs_dir / "app.log", encoding="utf-8")):
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger
