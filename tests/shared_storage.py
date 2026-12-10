"""Run the compatibility trial included in the installed plugin."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"plugins/childfix/storage"))
from trial import main, mounted, smoke

if __name__ == "__main__":
    main()
