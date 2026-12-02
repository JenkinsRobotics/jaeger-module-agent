# Jaeger Agent 1.6.1 — built-in packaged updates

Settings → Updates shows the running version, newest stable release, install
progress, errors, and a **Restart now** action. Automatic checks run at startup
when the last attempt is at least a day old, then at most daily. Disable them on
this page. No automatic installation or restart occurs.

## Installation transaction

The server looks up the newest stable tag again after the click and installs its
immutable Git object, never an arbitrary page-supplied URL, branch or commit.
A full separate copy of the environment is prepared next to the current virtual
environment. Pip runs only in that copy. Dependency and import/version validation
must pass before the release is marked prepared. A failed install leaves current
code untouched and records the error. Extra disk space for another environment
is required; a copy/disk failure is also reported without replacing the app.

The old version stays loaded until restart. Desktop restart preserves its title,
port, state folder and runtime interpreter; browser/server restart preserves the
bound port, model options and state folder. A small independent helper waits for
the owned processes to exit, activates the replacement, relaunches, and checks the
version and state identity. Failed startup restores the previous environment and
relaunches the old app. The previous environment is retained alongside the
original path for recovery; it is not private state and is never published.

The updater neither copies nor migrates the state directory. Settings, chats,
memory, credentials and avatar choices stay where they were. Normal application
startup still performs its existing migrations. Updating/restarting is refused
while work is active or queued, helpers or dictation are active, or a microphone
session is open. New queued/automatic work is paused during preparation and
restart admission. No active work is silently cancelled.

## Extras and repair

New updates persist the exact confirmed extras in
`<venv>/.jaeger-update-profile.json`. Pip resolves those extras against the **new**
release metadata, including newly added requirements such as desktop's Discord
SDK. Old pip installations do not preserve their originally requested extras.
For those installations the UI asks for a one-time review of suggestions derived
from installed distribution requirements; it does not infer from importable
module names or claim those suggestions reconstruct historical intent.

**Repair installation → Reinstall this release** is explicit. It removes the
product only from the staging copy before refetching the latest tagged version,
so pip cannot silently skip same-version code. It validates dependencies before
activation. Installation profiles and update preferences survive restart.

## Update ownership

| Installation | Update route |
| --- | --- |
| Standalone packaged Agent in its own macOS/Linux virtual environment, including Lilith's `.agent-venv` launcher | Settings → Updates → Install → Restart now, after the bootstrap below. Existing title, port and personal state are retained. |
| Source/editable checkout | Check tags and compare the current branch; owner updates with Git, rebuilds `ui`, and relaunches. The app never checks out, resets or overwrites a branch. |
| `~/Applications/Jaeger Agent.app` created by `scripts/install_desktop.py` | Managed development bundle. Explicitly update its source/runtime, then rerun `python scripts/install_desktop.py --help` and the same installation options. In-app updates do not replace its launcher or silently modify its runtime. |
| Mochi, Jaeger Avatar, Jaeger AI or another app pinning Agent | Update the owning product and its tested dependency pin. Project launches and installed dependent distributions refuse independent Agent installation. |
| System Python, shared-system-package environment, Windows | Use the owning installer; atomic in-app environment replacement is qualified for dedicated macOS/Linux virtual environments. |

The shared `jaeger_agent.updates` service accepts a host-defined product identity.
Hosts must supply their own lifecycle and packaging ownership; merely importing
the Agent UI does not authorize replacing that product or its dependencies.

## Bootstrap from released 1.6.0 and earlier

Published v1.6.0 has no install route/button. The first draft of that button was
commit `3d7cf91`, after the release. An untouched v1.6.0 therefore **cannot** install
1.6.1 through a button it does not have. Close that app and perform this one-time
bootstrap with **its own environment's interpreter** and the extras from its
installation requirements, then reopen its existing launcher:

```sh
/path/to/its/venv/bin/python -m pip install \
  'jaeger-agent[desktop,mcp] @ git+https://github.com/JenkinsRobotics/jaeger-module-agent.git@v1.6.1'
```

The displayed extras are an example: retain all extras selected by that install.
Lilith's owner-maintained `./run.sh update` is another explicit bootstrap path.
Never run that against a different product's pinned environment. There is no
silent modification of Lilith, Mochi, Jaeger Avatar, or the Applications bundle
as part of this release.

## Verification

Qualification results are recorded here before the release tag is published.
The scratch UI transaction uses a packaged public v1.6.0 with only the new updater
and its UI backported, because the untouched release lacks the feature. It uses a
local tagged candidate repository, real pip, the native desktop and Playwright.
This is explicitly a backported-updater test, not a claim that old release assets
already contained the button. No personal Lilith state is used.

Executed on macOS / Python 3.11:

- `python -m pytest tests -q`: full suite passed (1,096 tests), including the
  real-Operator update-admission tests.
- `npm --prefix ui test`: 71 tests passed.
- `npm --prefix ui run build`: TypeScript and production Vite build passed.
- Changed updater Python modules/tests passed Ruff; `git diff --check` passed.
- Playwright `tests/settings-navigation.spec.ts tests/legacy-upgrade.spec.ts`:
  four workflows passed using installed Chromium 1243. The first attempt found
  no browser matching the newer Playwright cache revision; the rerun explicitly
  selected the installed browser executable.
- Scratch preparation cloned a development dependency environment outside all
  repositories, removed its unrelated Omni package, installed the public
  `v1.6.0` tag with `pip --force-reinstall --no-deps`, and passed `pip check`.
- `/tmp/prepare-jaeger-update-candidate.py` built a private local Git candidate
  tagged v1.6.1 and backported the updater into the scratch 1.6.0 install.
  `/tmp/start-jaeger-update-scratch.py` launched the **native desktop** titled
  `Updater Verification` on a randomly bound localhost port, with fresh synthetic
  settings, a saved conversation and a saved memory fact.
- `node /tmp/jaeger-update-browser.cjs` used Playwright to click **Install v1.6.1**,
  wait for validation, verify the “still running 1.6.0” text, and click
  **Restart now**. The old desktop exited with code 0. Its replacement used the
  same port and state directory and showed **1.6.1 / Up to date**. Complete
  `/api/settings`, `/api/history`, `/api/memory` results were identical before
  and after. The extras profile retained `desktop,mcp`.
- The first scratch install intentionally encountered an invalid local fixture
  URL. The real page reported pip's error, 1.6.0 stayed usable, and retry succeeded
  after correcting only the fixture repository URI. Unit tests additionally
  cover dropped-network/dependency errors and failed-start rollback.

No model inference was needed: the scratch instance used an intentionally
missing model path. The UI's model warning was separate from the successful
update/startup checks. No live messaging, physical hardware, or personal-instance
migration was performed. Existing duplicate-ZIP fixture, MCP deprecation,
pywhispercpp destructor and Vite bundle-size advisories remain unrelated to the
updater qualification.

Post-publication verification also passed: the scratch instance was pointed back
to the normal GitHub repository, **Check for updates** discovered annotated tag
`v1.6.1` at release commit `0bcdea137ffae8166531c63e59c592adb6585b62`, and
`node /tmp/jaeger-update-public-browser.cjs` explicitly selected **Reinstall this
release**. Real pip refetched the published release, validation passed, the native
desktop restarted, and it again showed **1.6.1 / Up to date**. Settings, chat
history and memory matched before/after. This verifies the public tag/download
path as well as the pre-publication candidate transaction.
