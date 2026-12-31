# Pending changelog entries

Parent: [CONTRIBUTING.md](../CONTRIBUTING.md#changelog).

One file per change, added in the same commit as the change. Do not edit `CHANGELOG.md`: two branches that both add a
line there conflict.

## File

Name: `YYYYMMDD-HHMM-slug.category.md`, for example `20260301-1430-phone-menu.fixed.md`.

| Part | Rule |
|---|---|
| `YYYYMMDD-HHMM` | When the file is written, in UTC (`date -u +%Y%m%d-%H%M`). Sets the order: the newest ends up on top |
| `slug` | Lower-case letters, digits and `-`: the topic or the branch, specific enough that no other branch picks it |
| `category` | `added`, `changed`, `deprecated`, `removed`, `fixed` or `security` |

Content: what goes into `CHANGELOG.md`, as it will read there. UTF-8 without BOM; each entry starts with `- `, its
next lines with two spaces; no heading, no blank line. Links are written from the repository root (`docs/…`), so they
resolve once in `CHANGELOG.md`.

```markdown
- Phone: the menu keeps its place after a report is read. **Upgrading**: deploy `web`, restart `maestro-web`.
  See [docs/phone.md](docs/phone.md).
```

## At a release

```sh
python3 tools/changelog.py --check   # validates only
python3 tools/changelog.py           # inserts under [Unreleased] by category, then deletes the files
```

Then turn `[Unreleased]` into the version by hand (same version in `ENGINE_VERSION` of `dispatch/modules.py`,
`docs/modules.md`, `INTEGRATING.md` and `README.md`), leave a new empty `## [Unreleased]` above it (the script needs it),
commit `CHANGELOG.md` with the deletions. One malformed file and
nothing changes; running it again adds nothing twice. `tests/test_changelog.py` validates the files of every branch.

Until then `maestro update` lists the pending entries of the new commits; `CHANGELOG.md` on GitHub does not show them.
