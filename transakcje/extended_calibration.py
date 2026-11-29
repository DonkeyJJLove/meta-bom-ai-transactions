"""Compatibility import for the published v1 synthetic calibration corpus."""
import sys
from types import ModuleType

from .archive_v1 import extended_calibration as archived


def _published_module(module, published_name):
    # Existing experiment manifests use the original import name and hash __file__.
    # The public alias exposes the archived byte-identical source at its new path.
    alias = ModuleType(published_name)
    alias.__dict__.update(vars(module))
    alias.__name__ = published_name
    return alias


if __name__ == "__main__":
    archived.main()
else:
    reference = _published_module(archived,__name__)
    reference.witness = _published_module(archived.witness,"transakcje.witness")
    sys.modules[__name__] = reference
