# nx: threaded
import os
from pathlib import Path
from runpy import run_path

os.environ["NX_MCP_UI_LANG"] = "zh-CN"
project = Path(__file__).resolve().parent
os.environ["NX_MCP_WORKSPACE"] = str(project / "workspace")
os.environ["NX_MCP_UI_DESCRIPTOR"] = str(project / "work" / "interactive-bridge.json")
run_path(str(project / "nx_app" / "journals" / "start.py"), run_name="__main__")
