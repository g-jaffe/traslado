"""Start Traslado. This is the file the packaged app runs; from source, `python traslado.py` does the same."""
import sys

from app.main import main

if __name__ == "__main__":
    sys.exit(main())
