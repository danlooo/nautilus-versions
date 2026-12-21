"""Core of the nautilus-versions extension.

Only ``menu`` and the Nautilus loader import ``gi.repository.Nautilus``;
``actions`` imports ``gi`` lazily. Everything else is plain Python so it can be
tested without Nautilus.
"""

import logging
import os

log = logging.getLogger("nautilus-versions")

if os.environ.get("NAUTILUS_VERSIONS_DEBUG"):
    logging.basicConfig(format="%(name)s: %(message)s")
    log.setLevel(logging.DEBUG)
