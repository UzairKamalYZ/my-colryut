# Deployment

colruyt-intel runs natively on len-srv with `uv` and `bun`; no Docker. `deploy.sh` runs it
and keeps it on the latest `main`, the same way my-stats' and uk-agents' `deployment/deploy.sh`
do. It needs `git`, `uv`, `bun` and `curl`.

It starts the app (`uv run --no-sync python -m colruyt_intel.main`, on `127.0.0.1:8097`), then
every minute it:

1. restarts the app if it has died;
2. asks GitHub whether `main` has moved. If it has, it fast-forwards the checkout, runs
   `uv sync --locked`, builds the web UI (`cd web && bun install --frozen-lockfile && bun run build`),
   runs the tests (`uv run --no-sync python -m pytest -q`, then `cd web && bun run test`),
   restarts the app on the new code and waits for `/healthz` to answer.

If the sync, the build or the tests fail, the checkout is rolled back and the app keeps
running the last good version. If the new version doesn't answer `/healthz` within
`DEPLOY_HEALTH_TIMEOUT` seconds, the checkout is rolled back and the previous version is
started again. Either way, that commit is skipped until `main` moves again.

`~/apps/colruyt-intel` may also be where the app is worked on, so the script only updates it
while it is on `main` with no uncommitted changes to tracked files; otherwise it logs why and
waits. It never touches local changes.

The nightly price crawl is not a separate job: it runs inside the app process at
`COLRUYT_RUN_AT` (default `03:00`, `Europe/Brussels`), and catches up after a restart.

## Where it listens

`127.0.0.1:8097`: only on the server itself, not on the LAN. The public entry point is the
Cloudflare Tunnel hostname `colruyt.kamtechsolutions.eu`, behind Zero Trust Access (see
[below](#public-hostname-cloudflare-tunnel--zero-trust-access)). The app serves both the API
and the built UI (`web/dist`) on that port.

## One-time setup (len-srv)

1. Install uv and bun, if they are not there yet. uv goes to `~/.local/bin`, bun to
   `~/.bun/bin`; the unit puts both on `PATH`.

   ```bash
   command -v uv  || curl -LsSf https://astral.sh/uv/install.sh | sh
   command -v bun || curl -fsSL https://bun.sh/install | bash
   ```

   Install Tesseract with French and Dutch, for photos of paper receipts (OCR):

   ```bash
   sudo apt install -y tesseract-ocr tesseract-ocr-fra tesseract-ocr-nld
   tesseract --list-langs   # must list fra and nld
   ```

   Without it the app still runs; only photo uploads fail, with "tesseract is not installed".

2. Clone the repository and leave it on `main`:

   ```bash
   mkdir -p ~/apps
   git clone https://github.com/UzairKamalYZ/my-colryut.git ~/apps/colruyt-intel
   ```

   The clone must be able to `git fetch` without asking for a password. For a private
   repository, use an SSH URL with a
   [deploy key](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys),
   or run `gh auth login` once.

3. Create `.env` from the template and adjust it (every setting has a default; the main
   README lists them all):

   ```bash
   cd ~/apps/colruyt-intel
   cp .env-template .env
   ```

4. Install the unit and let it start at boot, without anyone logging in:

   ```bash
   mkdir -p ~/.config/systemd/user
   cp ~/apps/colruyt-intel/deployment/colruyt-intel.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now colruyt-intel
   sudo loginctl enable-linger "$USER"     # once per machine; already done for uk-agents
   ```

   The first start runs `uv sync` and builds the UI, so give it a minute. Check it with
   `curl -s http://127.0.0.1:8097/healthz` (→ `{"ok": true}`).

5. Add the public hostname and the Access application (next section), then the my-stats tile
   (branch `colruyt-tile` in `~/work/my-stats`) once the hostname works.

| To | Run |
|---|---|
| See whether it is running | `systemctl --user status colruyt-intel` |
| Follow the deploy log | `journalctl --user -u colruyt-intel -f` |
| Follow the app's output | `tail -f ~/apps/colruyt-intel/deployment/.logs/app.log` |
| Check it answers | `curl -s http://127.0.0.1:8097/healthz` |
| Restart (e.g. after changing `.env` or the unit) | `systemctl --user restart colruyt-intel` |
| Stop the app | `systemctl --user stop colruyt-intel` |

Or run it in the foreground: `./deployment/deploy.sh` (Ctrl-C stops it and the app).

## Public hostname (Cloudflare Tunnel + Zero Trust Access)

There is no tunnel config in any repository; this is done once in the Cloudflare dashboard,
the same way as `med.kamtechsolutions.eu` for my-medicines. len-srv's tunnel (`cloudflared`)
is already running.

**Step 1: public hostname.** Cloudflare dashboard → Zero Trust → Networks → Tunnels → your
tunnel → **Public Hostname** → Add a public hostname:
- Subdomain: `colruyt` · Domain: `kamtechsolutions.eu`
- Service: `HTTP` · URL: `127.0.0.1:8097`

**Step 2: protect it with Access** (do this before using it: there is no login in the app,
and it holds your shopping history). Zero Trust → Access → Applications → Add an
application → **Self-hosted**:
- Application name: `Colruyt` · Session duration: e.g. `1 month`
- Public hostname: subdomain `colruyt`, domain `kamtechsolutions.eu`
- Policy: name `Me`, action **Allow**, include **Emails** → your email address only
- Save. Identity: the default one-time PIN by email is enough.

**Step 3: check it.** Open `https://colruyt.kamtechsolutions.eu/` in a private window: you
should get the Cloudflare Access login first, then the app after entering the PIN.

The app additionally rejects `POST` requests without the `X-Requested-With: colruyt-intel`
header (the my-stats CSRF convention), so other sites can't post to it through your Access
session.

## Logs

| File | What is in it |
|---|---|
| `journalctl --user -u colruyt-intel` | The deploy log: starts, new commits, deploys, rollbacks |
| `deployment/.logs/app.log` | The app's output since it last started — look here when it won't start |
| `deployment/.logs/web-build.log` | The last web build (`bun install` + `bun run build`) |
| `deployment/.logs/tests.log` | The last test run (pytest, then the web tests) — look here when a commit was not deployed |
| `logs/` (`COLRUYT_LOG_DIR`) | The app's own rotating log: crawl runs, backoffs, imports |

## Settings

App settings (`COLRUYT_*`) go in `~/apps/colruyt-intel/.env`; see `.env-template` and the
main README. `deploy.sh` reads `COLRUYT_HOST` and `COLRUYT_PORT` from the environment or
`.env` too, so its health check follows them.

Deploy settings are environment variables, all optional (in the unit:
`Environment=DEPLOY_POLL_SECONDS=30`).

| Variable | Default | Meaning |
|---|---|---|
| `COLRUYT_HOST` | `127.0.0.1` | Address the app binds to (keep it local; the tunnel reaches it there) |
| `COLRUYT_PORT` | `8097` | Port the app listens on (the tunnel's service URL must match) |
| `DEPLOY_BRANCH` | `main` | Branch to follow |
| `DEPLOY_REMOTE` | `origin` | Git remote to fetch from |
| `DEPLOY_POLL_SECONDS` | `60` | How often to check GitHub and the app |
| `DEPLOY_RUN_TESTS` | `true` | `false` deploys without running the tests (the web build and health check still run) |
| `DEPLOY_HEALTH_TIMEOUT` | `30` | Seconds a new version gets to answer `/healthz` |
| `DEPLOY_STOP_TIMEOUT` | `20` | Seconds the app gets to shut down before it is killed |

## Backup and restore

Everything worth keeping is in the data folder, `~/.local/share/colruyt-intel/`
(`COLRUYT_DATA_DIR`):

| Path | What | Backed up by |
|---|---|---|
| `colruyt.db` | The SQLite DB: receipts, products, mapping, price history | The app, nightly, into `backups/` |
| `backups/colruyt-YYYY-MM-DD.db` | Daily consistent copies (SQLite backup API), the last 14 kept | — copy off the box |
| `receipts/` | The original receipt PDFs | Nothing — copy off the box |

The nightly backups protect against a bad import or a bug, not against losing the disk. Copy
the backups and the receipts to another machine now and then, e.g. from your laptop:

```bash
rsync -a len-srv:.local/share/colruyt-intel/backups/  ~/Backups/colruyt-intel/backups/
rsync -a len-srv:.local/share/colruyt-intel/receipts/ ~/Backups/colruyt-intel/receipts/
```

(Leave out `--delete` on `backups/`, so the copy keeps older days the server has pruned.)
For a copy of this very moment, outside the nightly schedule:

```bash
sqlite3 ~/.local/share/colruyt-intel/colruyt.db ".backup '/tmp/colruyt-now.db'"
```

Don't copy `colruyt.db` itself with `cp` while the app runs; use the backup files or
`.backup`.

**Restore** a backup:

```bash
systemctl --user stop colruyt-intel
cd ~/.local/share/colruyt-intel
mv colruyt.db colruyt.db.broken                      # keep it until you're sure
rm -f colruyt.db-wal colruyt.db-shm
cp backups/colruyt-2026-12-07.db colruyt.db          # the day you want
systemctl --user start colruyt-intel
```

Receipts imported after that backup are missing from the DB but their PDFs are still in
`receipts/`; import them again (the importer skips duplicates). If the whole server is lost:
do the one-time setup, copy the off-box `receipts/` and the newest backup (as `colruyt.db`)
into `~/.local/share/colruyt-intel/`, then start the unit.

## Good to know

- **Only merges to `main` are deployed.** The script fast-forwards and never touches local
  changes; if the checkout has commits of its own that `main` doesn't, it stops updating and
  keeps running what it has.
- **A restart starts on the newest `main` without testing it.** When the checkout is behind
  at start-up, `deploy.sh` fast-forwards first and only runs the sync, the build and the health
  check, not the tests; a commit skipped earlier is forgotten. Restart the unit only when
  `main` is good.
- **A deploy restarts the app**, so it is unavailable for a few seconds. The UI is rebuilt
  just before, so a page opened during the build may miss its assets; reload it. The UI is
  only rebuilt when something under `web/` changed.
- **A crawl in progress is interrupted** by a deploy or a restart. The scheduler catches up
  after the restart, and the price history keeps one snapshot per product per day, so a second
  run that night doesn't double anything. Deploys are rare at 03:00 anyway.
- **Colruyt blocking the crawl** is not a deploy problem: the app backs off by itself (60 min,
  doubling, up to 24 h) and predictions fall back to receipt prices. See the app's log in
  `logs/`.
- **Changes to the unit file are not picked up automatically**, since the unit lives outside
  the repository: after a commit changes `deployment/colruyt-intel.service`, copy it again and
  run `systemctl --user daemon-reload && systemctl --user restart colruyt-intel`.
- **Changing `.env`** needs a restart: `systemctl --user restart colruyt-intel`.
- **Don't `kill -9` `deploy.sh`**; that leaves the app running without it. Stop the unit
  instead.
