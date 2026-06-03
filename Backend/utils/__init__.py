# Utils package
from pathlib import Path
import importlib.util

from utils.db.database import get_db, Database


def _load_legacy_utils_module():
	legacy_utils_path = Path(__file__).resolve().parent.parent / 'utils.py'
	spec = importlib.util.spec_from_file_location('backend_legacy_utils', legacy_utils_path)
	if spec is None or spec.loader is None:
		raise ImportError(f'Unable to load legacy utils module from {legacy_utils_path}')

	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


_legacy_utils = _load_legacy_utils_module()
detect_fvg = _legacy_utils.detect_fvg
detect_triangles = _legacy_utils.detect_triangles
__all__ = ['get_db', 'Database', 'detect_fvg', 'detect_triangles']
