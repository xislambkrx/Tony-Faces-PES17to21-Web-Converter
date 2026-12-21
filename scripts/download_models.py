"""Prepare verified native tools and AI models without opening the desktop UI."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from faceapp.runtime import setup
if __name__=="__main__":
    setup()

