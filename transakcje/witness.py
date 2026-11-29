"""Current passive witness. Archived v1 scoring is available under transakcje.archive_v1."""
from .archive_v1.witness import (
    FIELDS, ZERO, baseline, canonical, differences, digest, has_read_anchor, incomplete,
    snapshot_message, valid_leg, valid_movements, valid_terms, verify_snapshot,
)
from .checkpoint_store import verify_and_pin
from .witness_v2 import cyclometer, main


def assess(evidence, check_legs=True, **trust):
    """Current full assessment or the explicitly requested header-only baseline."""
    return cyclometer(evidence,**trust) if check_legs else baseline(evidence)


if __name__ == "__main__":
    main()
