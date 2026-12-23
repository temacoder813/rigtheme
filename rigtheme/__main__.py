import os
import sys

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # see phase2/entry.py: before numpy loads

from .cli import main  # noqa: E402

sys.exit(main())
