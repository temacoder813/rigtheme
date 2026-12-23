"""Entry point for the standalone build (PyInstaller)."""
import os
import sys

# numpy's math library starts a thread per CPU core and reserves memory for each (about 350 MB per process on
# the Trofeo); RigTheme's arrays are small, so one thread does the same work. Set before numpy is first imported.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from rigtheme.cli import main

if __name__ == "__main__":
    sys.exit(main())
