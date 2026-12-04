# Zurvan

A rig that measures Quest 3 display latency (frame submit → photon at the lens) and compares
connection setups.

## Writing style

Use the stylebook skill that matches what you are writing:

| Writing | Skill | Audience |
|---|---|---|
| Documentation: README, design doc, guides, code comments, docstrings, CLI `--help` text | `agent-stylebooks:google-developer-docs` | Intermediate-level developer |
| User interfaces: on-screen text in the test app, CLI prompts, status and error messages | `agent-stylebooks:apple-interface-writing` | Non-technical end user |
| Reports: measurement results, test write-ups, setup comparisons | `agent-stylebooks:nasa-technical-writing` | Technical reader |

Document only what exists. Don't add docs, README sections, or folder descriptions for code,
hardware, or tools that aren't built yet.

For reports, also:

- Preserve units, precision, configuration, and test conditions exactly as recorded.
- Separate observations from interpretation.
- Trace each conclusion to the run data or other supplied evidence.

## Environment

- Install nothing globally except `uv`. Declare every Python dependency in `pyproject.toml` and
  install it into the project `.venv` with `uv sync`.
- Keep the firmware toolchain inside the repo (`core_dir = .pio-core` in `platformio.ini`).
- Don't add a dependency without listing it in a manifest that a clean checkout can install from.
