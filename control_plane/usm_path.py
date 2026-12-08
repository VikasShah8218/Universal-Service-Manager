"""Make the sibling `usm_common` package importable when it is not pip-installed.

Repo layout:  <repo>/service_manager (this app)  +  <repo>/usm_common/usm_common
`pip install -e ../usm_common` is preferred; this fallback keeps `py main.py`
working on a node right after `git pull`.
"""

import importlib.util
import sys
from pathlib import Path

if importlib.util.find_spec("usm_common") is None:
    candidate = Path(__file__).resolve().parent.parent / "usm_common"
    if (candidate / "usm_common" / "__init__.py").is_file():
        sys.path.insert(0, str(candidate))
