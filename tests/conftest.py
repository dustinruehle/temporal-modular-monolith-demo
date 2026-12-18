import os
import tempfile
from pathlib import Path

# Each test session gets its own demo store, set before infra.config is imported.
os.environ["DEMO_STORE"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ["MODEL_MODE"] = "mock"
