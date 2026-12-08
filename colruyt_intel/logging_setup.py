"""Logging in the uk-agents format: stderr + rotating file."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

FORMAT = "%(asctime)s - %(process)d - %(name)s - %(levelname)s - %(message)s"


def setup_logging(log_dir: Path, name: str = "colruyt", level: int = logging.INFO) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
    formatter = logging.Formatter(FORMAT)
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    file = RotatingFileHandler(log_dir / f"{name}.log", maxBytes=5 * 1024 * 1024, backupCount=5)
    file.setFormatter(formatter)
    root.addHandler(stream)
    root.addHandler(file)
    logging.getLogger("pdfminer").setLevel(logging.WARNING)
