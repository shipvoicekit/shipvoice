"""A plugin's third-party packages come with its extra, 'shipvoice[<extra>]'.

'require' runs before a plugin imports one of them, so a missing extra reads
as one clear sentence instead of a bare ModuleNotFoundError:

    Slack needs its extra: pip install "shipvoice[slack]"
"""

from __future__ import annotations

from importlib.util import find_spec


class MissingExtra(ModuleNotFoundError):
    """A plugin was used without the extra that installs its packages."""


def require(extra: str, label: str, *modules: str) -> None:
    """Raise MissingExtra unless every top-level module is importable."""
    for module in modules:
        if find_spec(module.partition(".")[0]) is None:
            raise MissingExtra(
                f'{label} needs its extra: pip install "shipvoice[{extra}]"',
                name=module,
            )
