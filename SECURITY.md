# Security policy

## Supported versions

Security fixes land on the latest commit of the default branch; update as described in [docs/install.md](docs/install.md#24-updating). Tagged releases (from `v0.1.0`) are not patched separately.

## Reporting a vulnerability

Do not open a public issue for a security problem.

Report it privately through GitHub's private vulnerability reporting: the **Security** tab of the repository,
then **Report a vulnerability**. Include:

- the affected version or commit;
- the steps to reproduce, or a proof of concept;
- the impact you expect (for example: access to another user's workers, code execution, leak of credentials
  or tokens).

Reports are handled on a best-effort basis; no response time is guaranteed. Once a fix is ready, the advisory is
published with credit to the reporter, unless the reporter asks to stay anonymous.

Out of scope: vulnerabilities in Claude Code, in Anthropic's services, or in third-party components. Report those
to their maintainers.

## Threat model

MaestroDesk runs Claude Code on your PCs over SSH. Whoever controls the host, or the desk, can run arbitrary
commands on every registered PC. Protect the host and the desk like an SSH key to all your machines.

## Defaults

| Area | Default | Notes |
|---|---|---|
| Desk listen address | `127.0.0.1` (`MAESTRO_WEB_BIND`) | The desk **refuses to start** on a non-loopback address without authentication (`web_auth`). An explicit override exists (`MAESTRO_WEB_INSECURE_NO_AUTH=1` or `--insecure-no-auth`); do not use it outside a closed test network. |
| Desk authentication | `none` (loopback only) | `token` (a shared secret, as a plain value or a `pbkdf2_sha256` hash; signed `HttpOnly; Secure; SameSite=Strict` cookie; constant-time check; attempt limit), `cloudflare-access` (JWT signature, audience, issuer and expiry verified, not just the header), `tailscale` (`tailscale whois`, plus an optional allow-list). Modes can be combined. |
| Cross-site requests | refused | `Host` allow-list (DNS rebinding), `X-Maestro: 1` header and `Origin` check on every POST, `Sec-Fetch-Site` check on file downloads, strict Content Security Policy without inline scripts, `frame-ancestors 'none'`. Files of the PCs are served with their own CSP; HTML is downloaded, except the board preview (`&view=1`) served under CSP `sandbox` without any `allow-*` (no script, no cookie, opaque origin). |
| Third-party requests from the desk | none | Fonts are embedded (OFL); no CDN. |
| Outbound requests of the host | update check every 12 h | The desk server (not the browser) asks `api.github.com` whether the branch it follows has new commits: `GET /repos/<owner>/<name>/compare/<installed commit>...<branch>`, no token, no cookie. Sent: the installed commit id, the repository name and the branch (plus the host's address, seen by GitHub). Only when the clone's upstream is on `github.com`. Off with `update_check_hours` = `0` ([update-check](docs/update-check.md)). With `ci_watch` set (off by default), `maestro-events` also asks it for the runs of the branch you chose, no token, every 10 min ([ci-watch](docs/ci-watch.md)). Web Push, when set up, also goes out to the browsers' push services. |
| Worker SSH key | none built in | `setup-worker.ps1 -MaestroKey <host .pub>` is required (it refuses to run without it). The key gets an administrator shell on the PC. SSH is limited to the tailnet (`100.64.0.0/10`) by a firewall rule. |
| Run a command from the desk (module `run`) | off | When on, a confirmed click runs a Producer block marked `run:<machine>` over SSH on that PC, without Claude Code's permission checks. The server reads the command from the Producer's transcript (never from the page), accepts only a Cloudflare Access identity from a browser page (never the host, a script token, the tailnet address or mode `none`), limits to 10 runs per 10 min, stops after 60 s, and logs every run. Risks and checks: [run](docs/run.md). |
| Shut down a Windows PC from the desk (module `power`) | off | When on, a confirmed click shuts down a Windows PC of the registry over SSH; one fixed command, applications never forced, never the host. Same callers as the module `run` (Cloudflare Access identity from a browser page), 15 s to cancel, logged. Not a tool of the agents. [README](modules/power/README.md). |
| Screen of a PC (module `screen`) | off | A sandboxed frame in the desk, on an address you set in `screen_urls` (empty by default): the exact origins of these addresses are added to the desk's `frame-src`, never the desk's own origin, a wildcard, nor plain http outside loopback; the frame cannot navigate the desk (only a click on "Sign in again" opens the configured address in place of the desk), and its one accepted message (keyboard capture in full screen) is checked for source and origin. Whoever controls that page sees and receives what you type in it. The desk neither checks nor protects the page behind it: access to the screen depends on the tool you chose. The addresses are readable by anyone who can open the desk ([module `screen`](modules/screen/README.md)). |
| Clipboard of a displayed PC (module `screen`, setting `screen_clipboard`) | off | Text only, on Ctrl+C, Ctrl+X or Ctrl+V in the screen card that has the focus; no watching. Accepted only from a browser page signed in through Cloudflare Access. In memory on the host, never logged nor written; seen in clear by the proxy that ends https. Copies marked as confidential stay on the PC, but not every program marks them. Checks and limits: [clipboard](modules/screen/clip.md#path-and-protection). |
| Worker permissions | `default_permission_mode` = `auto` | Unattended `claude -p` cannot answer prompts. `auto` lets Claude Code's classifier accept safe actions and refuse others. Stricter modes (`acceptEdits`, `default`) are safer, but tasks may stop. Narrow `allowed_tools` per project. |
| Outside texts (pages, tickets, repositories, documents) | guarded, not blocked | Tasks do not get the MCP tools that launch tasks, their file tools cannot read keys and credentials (built-in list + `secret_paths`), the desk never serves such files, outside texts reach the Producer framed, and a change of its instructions, settings or hooks outside an update is reported. Partial by nature: a shell command of a task runs with the rights of its account. Limits of each: [guards](docs/guards.md). |

Settings are described in [configuration](docs/configuration.md).

## Recommendations

- Keep the host's SSH private key in the service account's home (mode 700), never copied to a PC.
- Prefer a dedicated host account. On the PCs, prefer a dedicated Windows account: it limits what a compromised
  host can reach. The setup script targets an administrator account.
- Put the desk behind https. The session cookie is `Secure` and is not sent over plain http (except on localhost).
- Token mode: store a hash (`python3 ~/web/auth.py hash`) in `<instance>/web-token` (mode 600) rather than the
  plain secret. Changing the secret logs out every browser.
- Cloudflare Access: set both `cf_access_team` and `cf_access_aud`. A request that merely carries the header is
  not trusted.
- Tailscale mode trusts what the local `tailscaled` reports. With an empty `tailscale_users`, any user of your
  tailnet, and any node shared with you, is accepted. Set the list.
- Keep the instance folder and the registry out of public repositories. They contain paths, host names,
  addresses and account settings.

## Known limits

- One shared secret for the desk: no user accounts and no roles.
- Internal callers (the presence poll of the events service, the state check of `deploy.sh`) do not send
  credentials yet. They work in `tailscale` mode; in `token` mode they need an `Authorization: Bearer` header
  (follow-up). The Producer's desk tools ([desk-tools](docs/desk-tools.md)) do send it (`MAESTRO_WEB_TOKEN` or the
  plain `web-token` file); their command route accepts only the host itself (no `Origin`, local source address).
- Workers are Windows-only (OpenSSH and a `cmd` shell).
- `tools/app-launch` limits where the launched `.exe` lives (a project folder), not what it does: a task that
  builds an `.exe` in a project can open it on the user's desktop with the user's rights. Keep the PC's `Tools`
  folder and its `projects.json` out of the tasks' reach ([tools/app-launch](tools/app-launch/README.md)).
