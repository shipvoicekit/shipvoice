# Contributing

Thanks for helping ShipVoice reach one more vendor. This guide covers adding a plugin, changing one, and what review looks for.

## Before you start

- Python 3.11 and [uv](https://docs.astral.sh/uv/).
- For a new vendor, open an issue first with the "New plugin" form. It saves you building something another person is already on.
- One plugin per pull request.

## Add a plugin

```bash
uv sync --package shipvoice-sdk
uv run shipvoice-sdk new provider acme        # or: memory, knowledge, tool
uv sync --package shipvoice-sdk --package shipvoice-plugins-acme
uv run shipvoice-sdk check shipvoice-plugins-acme
uv run --with pytest==9.1.1 pytest plugins/providers/shipvoice-plugins-acme/tests
```

`new` writes a package that installs, loads and passes its first test. Fill it in from there.

### Where things go

| | |
| --- | --- |
| Folder | `plugins/<group>/shipvoice-plugins-<id>/` |
| PyPI name | `shipvoice-plugins-<id>` |
| Code | `shipvoice_plugins/<group>/<id>/__init__.py` |
| Import | `from shipvoice_plugins.<group> import <id>` |
| Entry point | `"<slot>.<id>" = "shipvoice_plugins.<group>.<id>:plugin"` in the `shipvoice.plugins` group |

Never add an `__init__.py` to `shipvoice_plugins/` or to the group folder. Every package shares that import path.

### What a plugin must do

- **Depend on `shipvoice-sdk` alone, on its contract line** (`shipvoice-sdk>=0.1.0,<0.2`), and on the vendor's own library pinned exactly (`==`). Nothing else from ShipVoice. A plugin never imports ShipVoice Pro.
- **Fit its slot's Protocol** in `shipvoice_sdk.contracts`, or the feature's contract in `shipvoice_sdk.features`. Don't subclass anything of ShipVoice's.
- **Name credentials by environment variable**, never hold a key in code. `check` verifies this.
- **Import the vendor's library lazily** where it is heavy, so ShipVoice loads fast when the plugin is installed but unused.
- **Carry a licence ShipVoice can ship.** MIT, BSD and Apache-2.0 are fine. We can't take a dependency under AGPL, LGPL or the Elastic licence.

### Tests

- Test what a caller would notice: the request the plugin sends, the answer it maps back, the error it raises when the vendor says no.
- Mock the vendor's network calls only, never the SDK. Tests must pass with no network and no keys.
- `shipvoice_sdk.testing` has `load()` and `settings()` to build your plugin the way ShipVoice will.
- No snapshot tests.

### Before you open the pull request

```bash
uv run --with ruff==0.16.4 ruff check . && uv run --with ruff==0.16.4 ruff format --check .
uv run --with mypy==2.3.1 mypy
uv run shipvoice-sdk check shipvoice-plugins-acme
```

CI runs the same checks on every plugin, each with only the SDK beside it.

## Change a plugin

- Keep the slot and id. Agent configs pick a plugin by them.
- Bump the vendor pin deliberately, one at a time, with `uv lock`, and say in the pull request what changed upstream.
- Don't change `version` in `pyproject.toml` or `version.py`. Maintainers set it when they release.

## How a plugin reaches PyPI

A maintainer tags `shipvoice-plugins-<id>-v<version>` on `main`, and the publish workflow builds and uploads it. Contributors don't publish. The npm package `@shipvoice/sdk-ui` is tagged the same way, as `npm/sdk-ui-v<version>`.

## Review

A maintainer reviews every pull request. We look for:

- `check` passes, CI is green.
- The tests above, and that they would fail if the plugin broke.
- The plugin's README says what it does, which keys it needs and where to get them.
- No new dependency beyond the vendor's own library.

## Licence

By contributing you agree your work is released under this repository's [MIT licence](LICENSE).
