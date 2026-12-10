"""Run the packaged Codex storage fixture."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).parent/"plugins/childfix/storage/smoke_storage.py"),run_name="__main__")
