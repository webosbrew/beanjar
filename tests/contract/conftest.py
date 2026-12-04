# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""tests/contract: the interfaces between two machines' beanjars (docs/dev/architecture/manager.md,
"The protocol between hosts"). This directory goes on the path for its helpers (contract.py,
manifest.py, forwarding.py), and contract.py puts host/core, host/ui, host/web and tests/lib there."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contract  # noqa: E402, F401
