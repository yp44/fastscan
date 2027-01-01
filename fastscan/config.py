"""Réglages persistants (~/.config/fastscan/config.json)."""
import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def demo_mode():
    return bool(os.environ.get("FASTSCAN_DEMO"))


def config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "fastscan" / ("demo.json" if demo_mode() else "config.json")


def default_folder():
    documents = Path.home() / "Documents"
    folder = documents if documents.is_dir() else Path.home()
    return str(folder / "FastScan-demo" if demo_mode() else folder)


@dataclass
class Config:
    device: str = ""
    device_label: str = ""
    caps: dict = field(default_factory=dict)  # capacités du scanner, mises en cache
    resolution: int = 300
    mode: str = "color"
    file_format: str = "pdf"
    date_format: str = "%d/%m/%Y"
    template: str = "Document_%Y-%m-%d"
    folder: str = field(default_factory=default_folder)
    doc_zone: list = None  # [x, y, largeur, hauteur] en mm
    date_zone: list = None

    @classmethod
    def load(cls):
        config = cls()
        try:
            data = json.loads(config_path().read_text("utf-8"))
        except (OSError, ValueError):
            return config
        if not isinstance(data, dict):
            return config
        for f in fields(cls):
            value = data.get(f.name)
            if value is None:
                continue
            if f.name in ("doc_zone", "date_zone"):
                valid = (isinstance(value, list) and len(value) == 4
                         and all(isinstance(v, (int, float)) for v in value))
            else:
                valid = isinstance(value, type(getattr(config, f.name)))
            if valid:
                setattr(config, f.name, value)
        return config

    def save(self):
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), "utf-8")
        tmp.replace(path)
