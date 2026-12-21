# ShipVoice Pro's versions

One folder per ShipVoice Pro release, each holding 'constraints.txt': every
package that release runs, pinned, exported from its lock with
'uv export --frozen --no-dev --no-hashes --no-emit-project'. 'latest' is the
newest release.

A community plugin is installed beside Pro and held to these versions, so
'shipvoice-sdk check --pro latest' (or '--pro 0.37.12') tells a plugin's
author before an agency adds it whether it fits. Add the new folder, and
refresh 'latest', when a Pro release is cut.
