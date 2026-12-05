import os
import sys
from pathlib import Path

os.environ.setdefault("SANDBOX", "local")
os.environ["OPENAI_API_KEY"] = ""  # tests never call the real API
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
