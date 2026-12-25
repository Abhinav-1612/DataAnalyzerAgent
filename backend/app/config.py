"""Expose settings from the backend root configuration module."""

from config import Settings, get_settings, settings

__all__ = ["Settings", "get_settings", "settings"]
