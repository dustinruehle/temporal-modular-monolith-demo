"""Start Workers. --domain all (default) runs every domain in this one process."""

import _path  # noqa: F401

from infra.workers import main

if __name__ == "__main__":
    main()
