"""Postcard — share Obsidian notes and folders as unlisted pages on your own server."""

# The one place the version lives. pyproject.toml, the update check and the Obsidian plugin's manifest
# (written by `cd plugin && npm run build`) all read it from here. To release: bump it, add notes to
# upgrades.py + CHANGELOG.md, rebuild the plugin, push.
__version__ = "0.4.0"
