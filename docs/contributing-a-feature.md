# Contributing a feature to the engine

Parent: [architecture](architecture.md). Related: [modules](modules.md) · [configuration](configuration.md) ·
[CONTRIBUTING](../CONTRIBUTING.md).

You built something for your own installation and think everyone could use it. This page says what the engine
accepts and how to bring it in. The maintainer reviews every pull request and decides every merge.

## Where a feature lives in your installation

| Mechanism | Where | Typical use |
|---|---|---|
| Instance module | `$MAESTRO_INSTANCE/modules/<id>/` with a `module.json` ([modules](modules.md)) | New desk route, window or button, new event atom |
| Prompt override | `$MAESTRO_INSTANCE/producer.md`, `prompts/worker/<lang>.md`, `prompts/worker.d/*.md` ([configuration](configuration.md#instance-folder)) | Different rules or tone for the Producer or the workers |
| Setting | `config.json` of the instance, or a `MAESTRO_*` variable ([configuration](configuration.md)) | Behaviour you tuned |
| Registry data | `~/.dispatch/config.json` (machines, projects, twins, accounts) | Your own machines and projects |

## What the engine accepts

A change is accepted when it is:

1. **Generic.** It works for any installation: no machine, address, account, person, company or project of yours,
   no assumption about your network or your habits. What is specific stays configurable (a setting, a file in the
   instance) and ships with a neutral default.
2. **Free of personal data.** Code, docs, tests and test data use placeholders (`alice`, `host`, `proj-a`).
3. **Tested.** A test for each behaviour, runnable by `tests/run.sh` without a real PC or account, using the fakes
   of `tests/`. Desk changes have a browser test when they change what the user sees.
4. **Documented.** The English docs say what it does, where it is configured and how it can be turned off.
5. **Translated.** Every user-visible text is in `i18n/fr.json` and `i18n/en.json`.
6. **Contained.** An optional feature is a module, off by default unless it is part of the core experience; it
   does not touch the core beyond the module API. A change to the core needs a reason that a module cannot serve.
7. **Safe.** It does not weaken a default of [SECURITY](../SECURITY.md) (loopback bind, authentication, request
   checks, permissions of workers) and adds no network call from the desk to a third party.

## What stays in your instance

- Prompts and rules that encode your own way of working, your names, your projects, your tone.
- Machines, projects, accounts, places, schedules, thresholds tuned to your subscriptions.
- Integrations with services only you use (your ticket tracker, your chat, your wiki), unless they can be offered as a
  generic module with a documented, configurable connection and no built-in address.
- Anything you cannot share without exposing data of other people.

You can still publish such a module in your own repository: the module API is stable for that.

## Steps

1. **Open an "Idea" issue** describing the problem, the proposal and what you already run. The maintainer replies
   with whether it fits the engine and how to cut it.
2. **Generalise.** Move everything specific into settings or into instance files. Replace literal names with
   configuration and neutral defaults. Remove personal data, including from tests and screenshots.
3. **Place it.** A module goes to `modules/<id>/` in the repository: `module.json` (`id` equal to the folder name,
   `requires_engine`, `default_enabled`), entry points (`web.py`, `events.py`), `static/` for desk assets, and a
   `README.md` named by the manifest's `docs` key. Core changes stay as small as possible.
4. **Test.** Add `tests/test_<id>.py`. Run `tests/run.sh rapide` while you work and the full suite
   (`tests/run.sh`, with Chromium) before the pull request.
5. **Document and translate.** Update [modules](modules.md) (list of shipped modules), [configuration](configuration.md)
   (new settings), and the other pages your change touches; add the texts to both catalogues.
6. **Open the pull request** from a branch of your fork, with the template filled in and the issue linked.
7. **Review.** The maintainer reviews and may ask for changes; they land it by hand on their decision, once
   the `quick` check is green ([CONTRIBUTING](../CONTRIBUTING.md#pull-requests-from-a-fork-maintainer)).

If the module on your installation moves into the engine, remove your private copy from
`$MAESTRO_INSTANCE/modules/` once you run the engine's version: a module with the same `id` found later in the
search path replaces the earlier one, so the private copy would otherwise win.
