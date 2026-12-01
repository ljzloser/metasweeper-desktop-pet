# Publishing

This repository follows the Meta-Minesweeper Plugin Market convention. The repository name is `metasweeper-desktop-pet`; GitHub discovery uses the `metasweeper-plugin` topic, and Gitee discovery requires the `metasweeper-` name prefix.

## Release a version

1. Keep the repository root's single installable package directory `desktop_pet/` with `__init__.py`, resources, and `requirements.txt`.
2. Update `desktop_pet/plugin.py`'s `PluginInfo.version` and the release notes together.
3. Push the repository to a public GitHub or Gitee repository and add the `metasweeper-plugin` GitHub topic when publishing there.
4. Create and push a version tag named `metasweeper-v<version>` (for example `metasweeper-v0.1.0`).
5. For a Gitee mirror, retain the same repository name and tag so the market recognizes it as the same plugin identity.

The plugin market index is maintained by the application project; plugin publishers do not need to submit an index pull request.

## Compatibility

Keep the package directory named `desktop_pet` and the stable `PluginInfo` name `desktop_pet`. The class-based data directory identity is `DesktopPetPlugin`; changing either would orphan saved window positions. The host application owns all game events and control commands; this plugin only subscribes to read-only events.
