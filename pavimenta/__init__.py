from pathlib import Path
import sys

_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
__version__ = (_root / "VERSION").read_text(encoding="utf-8").strip()
