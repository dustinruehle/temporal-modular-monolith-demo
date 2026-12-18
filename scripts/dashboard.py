"""Scenario dashboard: http://localhost:8097"""

import _path  # noqa: F401
import uvicorn

from infra import config

if __name__ == "__main__":
    uvicorn.run(
        "dashboard.app:app", host="127.0.0.1", port=config.DASHBOARD_PORT, log_level="warning"
    )
