"""Subscription usage pace for coding agents."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("agent-usage-pace")
except PackageNotFoundError:  # Run from a source folder without an installed package.
    __version__ = "0+unknown"
