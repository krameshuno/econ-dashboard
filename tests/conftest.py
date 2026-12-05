"""Point the pipeline at a temporary data folder before any project module loads."""

import os
import sys
import tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="econ-test-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
