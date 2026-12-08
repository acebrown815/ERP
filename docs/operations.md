# Operations runbook

For whoever runs the ERP server. The stack is one VM with Docker Compose (`infra/docker-compose.yml`):

| Service | What it does |
|---|---|
| `postgres` | PostgreSQL 16, data in the `pgdata` volume |
| `migrate` | Runs database migrations and the seed on every start, then exits |
| `api` | FastAPI on port 8000 (internal) |
| `worker` | Outbox events; calendar reminders every minute; nightly consistency checks |
| `web` | Next.js on port 3000 (internal) |
| `caddy` | HTTPS for `ERP_DOMAIN`; `/api/*` to the API, everything else to the web app |
| `backup` | Daily `pg_dump` into the `backups` volume, kept `BACKUP_KEEP_DAYS` days |

## Server

One VPS runs everything, and the images are built on it.

| | Minimum | Recommended |
|---|---|---|
| CPU | 2 vCPU | 2 vCPU |
| RAM | 2 GB + 4 GB swap | 4 GB (+ swap) |
| Disk | 30 GB SSD | 50 GB+ SSD |

The stack uses about 1 GB of RAM when running; the Next.js build briefly needs another 1.5–2 GB, which is why a 2 GB server needs swap. Ubuntu 22.04 or 24.04 (20.04 also works but is out of standard support).

The ERP is served at **https://chonryong.com**; `www.chonryong.com` redirects to it. Before the first install, add two DNS A records pointing at the server's IP (Caddy needs both to get the certificates):

| Name | Type | Value |
|---|---|---|
| `@` (chonryong.com) | A | VPS IPv4 |
| `www` | A | VPS IPv4 |

Then as root:

```bash
apt update && apt upgrade -y
adduser deploy && usermod -aG sudo deploy
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw enable

fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

curl -fsSL https://get.docker.com | sh
usermod -aG docker deploy
cat > /etc/docker/daemon.json <<'EOF'
{ "log-driver": "json-file", "log-opts": { "max-size": "20m", "max-file": "5" } }
EOF
systemctl restart docker
```

Only Caddy publishes ports (80, 443); PostgreSQL, the API and the web app are reachable only on Docker's internal network.

## First install

As `deploy` (the GitHub deploy key is set up in [Continuous deployment](#continuous-deployment)):

```bash
git clone git@github.com:acebrown815/ERP.git ~/erp && cd ~/erp
cp .env.example .env            # set POSTGRES_PASSWORD (openssl rand -hex 32; hex, as it goes into the database URL); ERP_DOMAIN is chonryong.com
chmod 600 .env
bash infra/deploy.sh
docker compose -f infra/docker-compose.yml --env-file .env exec api python -m app.cli seed --company "ChonRyong Inc"

openssl rand -base64 24         # the administrator password: save it in a password manager now
docker compose -f infra/docker-compose.yml --env-file .env exec api python -m app.cli create-admin --email admin@chonryong.com --name "Administrator"
```

`create-admin` asks for the password at a hidden prompt; paste the generated one. Don't pass it with `-e ERP_ADMIN_PASSWORD=…` on the server, where it would stay in the shell history.

Always pass `--env-file .env`: Compose otherwise looks for `.env` next to the compose file (`infra/`), and warns that `POSTGRES_PASSWORD` is not set. A shortcut for the server:

```bash
echo "alias dc='docker compose -f infra/docker-compose.yml --env-file .env'" >> ~/.bashrc   # then: dc ps, dc logs -f api
```

Then sign in at https://chonryong.com, and follow the [admin guide](admin-guide.md) to set up the company.

## Upgrading

Pushes to `main` deploy automatically (next section). By hand, on the server:

```bash
bash infra/deploy.sh             # latest origin/main; or: bash infra/deploy.sh <commit sha>
```

[`infra/deploy.sh`](../infra/deploy.sh) fetches the commit and resets the checkout to it (do not edit tracked files on the server; `.env` and the volumes are not touched), builds the images, takes a backup, restarts the stack, waits until the API is healthy and the other services are running, then prunes old images. If the build fails, the running version stays up. `migrate` applies new migrations and then the seed before `api` and `worker` start; if either fails, the API does not start, the deploy fails and prints `docker compose logs migrate`.

The seed adds what a release introduced, such as a new role, payment purpose or account, and leaves existing rows alone, including ones administrators renamed or disabled. Its log line shows what it added (`seeded: categories +1, accounts +1, payment_accounts +0`). On a first install it is skipped until you run `seed --company` by hand, because that command names the company.

To roll back, deploy the previous commit: `bash infra/deploy.sh <older sha>`. Migrations are not reversed, so if the bad release changed the schema, restore the pre-deploy backup instead (see [Restoring production](#restoring-production-after-data-loss)).

## Continuous deployment

`.github/workflows/ci.yml` runs the API checks, web checks and browser tests on every push and pull request. On a push to `main` where all of them pass, the `deploy` job connects to the server over SSH and runs `infra/deploy.sh <sha>`. Deploys run one at a time.

One-time setup:

1. **Server → GitHub (to fetch the code).** On the server, as `deploy`:
   ```bash
   ssh-keygen -t ed25519 -N '' -f ~/.ssh/id_ed25519 -C erp-server
   cat ~/.ssh/id_ed25519.pub
   ```
   In GitHub: [acebrown815/ERP → Settings → Deploy keys](https://github.com/acebrown815/ERP/settings/keys) → **Add deploy key**, paste it, leave "Allow write access" off. Then `ssh -T git@github.com` on the server to accept GitHub's host key, and clone (First install).
2. **GitHub → server (to run the deploy).** On your own machine:
   ```bash
   ssh-keygen -t ed25519 -N '' -f erp-actions -C github-actions
   ```
   Append `erp-actions.pub` to `/home/deploy/.ssh/authorized_keys` on the server, restricted to deploying:
   ```
   restrict,command="bash /home/deploy/erp/infra/deploy.sh" ssh-ed25519 AAAA… github-actions
   ```
   The forced command is required: the workflow sends only the commit sha, which arrives in the script as `SSH_ORIGINAL_COMMAND`, and the key can do nothing but deploy. Adjust the path if you cloned elsewhere.
3. **Host key.** On your machine: `ssh-keyscan -p 22 <server>` and keep the output.
4. **GitHub settings.** [acebrown815/ERP → Settings → Environments](https://github.com/acebrown815/ERP/settings/environments) → **New environment** `production` (optionally add required reviewers so each deploy waits for approval). In that environment add:

   | Kind | Name | Value |
   |---|---|---|
   | Secret | `DEPLOY_SSH_KEY` | Contents of the private key `erp-actions` |
   | Secret | `DEPLOY_KNOWN_HOSTS` | Output of `ssh-keyscan` |
   | Variable | `DEPLOY_HOST` | Server IP or host name |
   | Variable | `DEPLOY_USER` | `deploy` |
   | Variable | `DEPLOY_PORT` | SSH port (optional, default 22) |

   Then delete `erp-actions` from your machine.

Deploy output is in the Actions run log. A failed deploy marks the run red and leaves the old containers running if the build failed, or prints the failing service's log if start-up failed.

## Bidding sheets

The Bidding pages (My Bidding, Team Overview, Daily Report, All Bids, Job List) read two Google Sheets **live** through the Apps Script web apps that already write them. No bid or job data is stored in the database. Only jobs applied to are counted: a row with nothing but a Link, queued for Auto-Bid, is ignored. The API keeps what it read in memory and reads the sheets again in the background at startup and whenever the data reaches its age limit (Bidding → Bidding Sheets, default 5 minutes), so pages answer from memory and don't wait for Google; only a page opened before the first read finishes waits. This reads both sheets around the clock: raise the age limit to read them less often. The pages also have a Refresh button. Plan and design: [bidding-analytics-plan.md](bidding-analytics-plan.md).

**Connect them in the app: Bidding → Bidding Sheets → Connections** (administrators). For each sheet, paste the web app's `/exec` URL and its secret, click **Test**, then **Save connections**. Changes apply on the next page load, with no restart.

| Sheet | URL and secret |
|---|---|
| Bids (BidExtension) | The `BidExtension/docs/sheets-sync/Code.gs` deployment and its `SHARED_SECRET`. The deployed script must include the read-only `listTabs` / `readTabs` actions: paste the current `Code.gs`, then **Deploy → Manage deployments → Edit → New version** (same URL). |
| Job list (job-scraper) | The `job-scraper/apps_script/Code.gs` deployment and its `TOKEN` script property, plus the tab names to read (default: the eight `US/EU - Software/ML/AI/Data/DevOps/SRE` tabs). Only those tabs are requested, because that script creates a tab it is asked for that doesn't exist. |

Only `https://script.google.com/…/exec` URLs are accepted, since the API server fetches them. Secrets are write-only: the page shows whether one is saved and its last four characters, and the audit log records only that it changed. They are stored in the `bidding_settings` table, so app backups include them; keep backups private.

The app is the only place these are set; there are no environment variables for them. After a fresh install with no restored backup, enter them again. When a URL changes (a new deployment, for example), enter its secret again too: the saved secret is only ever sent to the URL it was saved with, and the API follows redirects only within Google's script hosts.

Each of an employee's *bidding profile names* must match a *Sheet Tab Name* in their extension. One employee can have several, a tab can belong to only one employee, and employees can set their own on My Bidding → Profile. The Status part of the same settings page lists tabs nobody has claimed.

If a sheet can't be read (wrong URL or secret, old deployment, Google outage), the pages keep showing the last data that loaded with a warning, and Bidding → Bidding Sheets shows the error. The job list only goes back as far as the scraper keeps rows (`prune_after_days`, default 30).

## Job scraper

**Bidding → Job Scraper** (administrators: `bidding.manage`) runs job-scraper inside the ERP: it crawls the boards of Greenhouse, Lever, Ashby, BambooHR, Workday, iCIMS and Paylocity company by company (the lists in `apps/api/app/modules/job_scrape/data/`), keeps the developer jobs by region and role (the filters, roles and twelve tabs in `job_scrape/default_config.toml`, copied from job-scraper's `config.example.toml`; Indeed and Glassdoor are left out), saves them in the database and writes them to the job-list sheet too (the one under Bidding → Bidding Sheets). **Run now** starts one; **Start a new scrape every N hours** (1 to 168) schedules them, counted from when the last scrape started (by hand or by the schedule); one still going at that time is left to finish and the next starts right after it, so the job-list sheet keeps getting the newest jobs. The page shows when the next one starts. One runs at a time.

- It's the `scraper` service (`python -m app.job_scraper`), apart from the API and the worker: a full crawl of every site takes hours. A deploy restarts it; the scrape it was on is then started again by itself (jobs already saved aren't added twice).
- Requests go through every proxy saved under **GitHub → Proxies**, taking turns. When a site refuses one (HTTP 403 / 429) or the proxy can't carry a request, that proxy rests for that site only (2 minutes, doubling each time it happens again, up to 30) and the request goes through the next one. No proxies saved: the server's own address is used (and can be added next to the proxies in the settings).
- Jobs are kept per tab, each job once (by its link, or company + title), and removed 30 days after they're first seen, in the database and the sheet alike. On a tab's first run, the jobs already in the sheet are copied into the database with their first-seen date. Columns people add to the sheet by hand are never touched.
- Bidding → Jobs reads the job list from the database once a scrape has got as far as crawling; until then it reads the sheet. **Download** there gives the list (with the page's filters) as Excel or CSV.
- If the sheet can't be written, the scrape carries on with the database and says so in its activity log. Each scrape's page shows each site's progress, each tab's counts, each proxy's requests and refusals, and an activity log (Problems only, Copy) with what went wrong: the server's own logs aren't needed.
- Companies whose board is gone (HTTP 404 / 410) are skipped by the scrapes of the next 12 hours, then checked again by themselves, so a board that comes back is found the same day (one that answers again leaves the list; one still gone is skipped another 12 hours). **Check … gone companies again** in the settings clears the list, so the next scrape checks them all at once.

## Mail

Mail shows each person their own company mailbox (Namecheap Private Email at `mail.privateemail.com`, read over IMAP and sent over SMTP). The mail server stays the source of truth: the ERP keeps a copy to list and search quickly, and the worker brings it up to date every 2 minutes. Nobody can open anyone else's mailbox, administrators included.

DNS for `chonryong.com` (Namecheap BasicDNS) has the MX, SPF (`include:spf.privateemail.com`), DKIM (`privateemail._domainkey`) and DMARC (`_dmarc`) records already.

**Nothing to set up on the server.** It works with what the install already has:

- **Signing in.** Staff whose ERP email is at the site's domain (`ERP_DOMAIN`, `chonryong.com`) sign in with their mailbox password, checked by the mail server, and their mailbox connects at that moment. Someone without a mailbox yet keeps signing in with their ERP password; once their mailbox exists, their first sign-in with its password links it, and from then on only the mailbox password works. A password is changed in Namecheap webmail: the new one works at the next sign-in and the old one stops. While the mail server can't be reached, the last password that worked still signs in. So each person's ERP email must be their `@chonryong.com` address. To use another domain, or turn this off, set `ERP_MAIL_LOGIN_DOMAIN` in `.env` (empty: off).
- **The saved passwords** are encrypted with a key derived from the server's own (see Security notes: `ERP_SECRETS_KEY`, or the key the server made in the `erp_secrets` volume). It is not in the backups. If it is lost (a new server, the volume removed), nothing is lost on the mail server: each person's saved password is saved again the next time they sign in. `ERP_MAIL_SECRET_KEY` sets a key of your own instead.
- **The copied mail is not in the backups** either, so administrators who download a backup can't read anyone's email. The mail server keeps it all; after a restore, the next sync copies each mailbox again.
- **People who are deactivated**: their mailbox is no longer copied or watched, and their copied mail is removed from the ERP (it stays on the mail server). If they're reactivated, it's copied again.

Someone already signed in when Mail is first deployed sees "Connect your mailbox" until they sign out and in again.

## Health and monitoring

| Check | Use |
|---|---|
| `GET /api/health` | Liveness: the API answers and reaches the database |
| `GET /api/health/ready` | Readiness: also checks that the schema is at the latest migration (HTTP 503 if not). Docker's health check uses this |
| **Settings → System Checks** | Ledger debits = credits, balance sheet balances, revenue splits match receipts, salary records match salary payments and employee expenses, audit log untampered, worker keeping up, a backup made here in the last 36 hours |
| Nightly checks | The worker runs the same checks after 02:00 company time, then the nightly backup. A failure of either notifies administrators in the app (bell icon) and is logged (`check.result ok=false`, `worker.backup_failed`). Nothing is sent outside the app yet, so someone has to look: an administrator who doesn't sign in won't see it, and a server that is down can't report anything |
| Logs | `docker compose -f infra/docker-compose.yml --env-file .env logs -f api worker`. With `ERP_LOG_JSON=true` (the default in compose) lines are JSON with a request id, so they can be shipped to any log service |

External monitoring: point an uptime checker at `https://chonryong.com/api/health/ready` (expect 200), and alert on `check.result` warnings in the worker log.

## Backups

There are two independent kinds of backup:

| | App backups (Settings → Data & Backups) | Database dumps (`backup` service) |
|---|---|---|
| Made by | The worker every night, or **Back up now** | The `backup` container daily at `BACKUP_HOUR` |
| Contains | All business data and attachment files (not sign-in sessions) | The whole database |
| Format | `.zip` (`apps/api/app/modules/backups/archive.py`) | PostgreSQL custom format `.dump` |
| Restore | In the app, by an Administrator | By hand with `restore.sh` (below) |
| Volume | `app_backups` | `backups` |

Both keep nightly copies `BACKUP_KEEP_DAYS` days.

### App backups

**Settings → Data & Backups → Backups** (Administrators, permission `backups.manage`) lists every backup and can make one now, download one, upload one from another installation, delete one, and restore one.

Restoring asks for your password, then runs in the background:

1. The current data is saved as a "Before restore" backup.
2. The file is loaded into a scratch database `erp_incoming`, built at the backup's schema version and then migrated to the current one.
3. The consistency checks run on it (as in Settings → System Checks). If any fails, the restore stops and nothing is changed.
4. The scratch database replaces `erp`. The site is unavailable for a few seconds and everyone is signed out.

The restore is recorded in the audit log of the restored data (`backup.restored`), as are backups started, uploaded, downloaded and deleted. A backup from a newer app version (a schema this version doesn't know) is refused: upgrade first. Uploads are limited to 2 GB (`infra/Caddyfile`). Restore needs the database user to be a superuser, which the `erp` user in the compose stack is.

**Moving data to another installation** (for example from a local copy to production): on the source, **Back up now** and **Download**; on the target, **Upload backup** and **Restore**. Both should run the same app version, or the target a newer one.

### Database dumps

The `backup` service writes `erp_<UTC timestamp>.dump` (PostgreSQL custom format) daily at `BACKUP_HOUR` (UTC) and once at start-up, checks that each dump is readable, and deletes dumps older than `BACKUP_KEEP_DAYS`.

Take one now:

```bash
docker compose -f infra/docker-compose.yml --env-file .env exec backup sh /backup.sh
```

**Copy backups off the server.** The volume is on the same disk as the database. For example, every night:

```bash
docker run --rm -v erp_backups:/b -v /mnt/offsite:/o alpine sh -c 'cp -n /b/*.dump /o/'
```

(or `rclone`/`aws s3 sync` from the volume path). Uploaded files (attachments) live in the `attachments` volume; back that up the same way. App backups are in the `erp_app_backups` volume and already include attachments.

## Restore drill (do it monthly)

Restore the latest dump into a scratch database and look at the counts. Production is not touched:

```bash
docker compose -f infra/docker-compose.yml --env-file .env exec backup sh -c 'ls -1t /backups | head -3'
docker compose -f infra/docker-compose.yml --env-file .env exec backup sh /restore.sh /backups/erp_<stamp>.dump      # into "erp_restore"
```

It prints the schema version and the number of journal lines and payments. Compare with the live system (Trial Balance, Payment Entries). Then drop the scratch database:

```bash
docker compose -f infra/docker-compose.yml --env-file .env exec backup psql -d postgres -c 'DROP DATABASE erp_restore;'
```

## Restoring production (after data loss)

1. `docker compose -f infra/docker-compose.yml --env-file .env stop api worker web`
2. `docker compose -f infra/docker-compose.yml --env-file .env exec backup sh /restore.sh /backups/erp_<stamp>.dump erp`
3. `docker compose -f infra/docker-compose.yml --env-file .env start api worker web`
4. Sign in, open **Settings → System Checks**, and confirm everything passes.

Anything entered after the dump's time must be re-entered.

## Security notes

- Secrets live only in `.env` (never committed). Rotate `POSTGRES_PASSWORD` by changing it in `.env` and in PostgreSQL (`ALTER USER erp PASSWORD '…'`), then restarting.
- GitHub proxies (Sourcing → Keys & Proxies) are kept encrypted like the GitHub tokens below (their address holds a password). An administrator adds and removes proxies; anyone with GitHub access can check them. Each GitHub token is given its own proxy (the usable one carrying the fewest tokens) and keeps it, so GitHub always sees an account at one address and the accounts are spread over all the proxies; with no proxy saved, requests go direct. A token moves to another proxy by itself (the Tokens page shows its proxy and why it last moved; the search's activity log says so too) when: its proxy couldn't carry 3 requests in a row (unreachable, plan expired) or GitHub refused its address (HTTP 451) — that proxy then rests, given to no token, for 5 minutes, twice as long each time in a row up to 6 hours, and a check that works ends the rest; its proxy's last check failed; its proxy was removed; or its proxy carried 600+ requests in the last 10 minutes and another carried less than half as much (at most once every 30 minutes per token). A token at GitHub's rate limit never moves: limits are per account, so another address can't help, and an account hopping addresses is what GitHub's abuse detection looks for. While no proxy can be used (all resting or failing their check), searches wait rather than go direct; a proxy that can't be decrypted (the key changed) is skipped the same way: add it again. The list shows, per proxy, the tokens on it, whether it's resting, and how GitHub answered through it over the last 24 hours (requests, rate-limited, refused, failed), judged Healthy, Often limited, Blocked or Failing. New searches are limited per day for everyone together (Sourcing → Developers → GitHub search → Daily limit, default 3, or No limit; anyone with GitHub access can change it, and each change is in the audit log), counted from midnight in the company time zone; resuming a stopped search does not count.
- Each GitHub search keeps an activity log (Searches page → **Activity**, or **See what happened** on a paused search): start, each location × skill finished, every pause with GitHub's answer (the request, HTTP status, `x-github-request-id`, the start of the reply; never the token or a proxy's password), errors with their traceback, stop/resume and who did it. The same message in a row is counted rather than repeated; the newest 300 entries are kept. **Copy** puts it on the clipboard to send on. The same lines go to the API's own log (`dev_search.run_log`, `dev_search.github_error`). When GitHub answers HTTP 5xx for one developer's commit list twice in a row (a huge repository timing out on GitHub's side), their commit email is given up on and the search moves on instead of pausing on them for ever.
- ContactOut (Sourcing → Developers → ContactOut search): one company API key, set by an administrator under Sourcing → Keys & Proxies and kept encrypted like the GitHub tokens (only its last 4 characters are shown). Anyone with GitHub access can count matches (free), search (up to 25 people a page, without contact details: 1 search credit per person shown) and reveal the emails of the people they tick (1 email credit per email found). Revealed people are saved to the same developer list as GitHub's (email source "From ContactOut"); someone already in the list (same LinkedIn profile or same email) is never revealed or saved twice. Phones are never asked for. Each search and reveal is in the audit log (github.contactout.search / .reveal) with who did it and how many profiles. The credits left (search, email, phone) come from ContactOut's /v1/stats and show on the page; when they run out, searches say so and stop.
- GitHub tokens (Sourcing → Keys & Proxies) are stored encrypted. The key is `ERP_SECRETS_KEY` from `.env` if set; otherwise the server makes a random one on first use and keeps it in the `erp_secrets` volume (`secrets.key`). That volume is deliberately not in any backup, so a leaked dump or app backup holds no usable token. If the key is lost or changed (the volume removed, a move to a new server without copying it), the stored tokens can't be read: everyone adds theirs again under Sourcing → Keys & Proxies. To move servers without that, copy `secrets.key` across with the database.
- Passwords are hashed with Argon2id. Failed sign-ins are limited over a 15-minute window: 5 for one email from one address, and 20 from one address across all accounts. Someone guessing a user's password from elsewhere doesn't lock that user out. 50 failures on one account from any addresses, since its last successful sign-in, lock it for 15 minutes. Re-entering a password while signed in (changing it, restoring a backup) is limited to 5 failures too. The address counters are in memory, so a restart clears them; the account lock is in the database. Sessions are server-side, cookies are `HttpOnly`, `Secure` (prod) and `SameSite=Lax`, and changes need a CSRF token.
- HTTPS and security headers come from Caddy (HSTS, `nosniff`, `X-Frame-Options: DENY`, referrer and permissions policies). The API and web app send them too, and the web app sets a same-origin Content-Security-Policy.
- Every change to money, salary, categories and settings is in the audit log (Settings → Audit Log). The log is hash-chained and verified nightly.
- Dependencies: `npm audit --omit=dev` (web) and `pip-audit` (API) were clean on 2026-10-29. Re-run them before each upgrade.
- Only Administrators can reopen closed salary periods, change the salary cycle, manage formulas and roles.

## Performance

`python tools/loadtest/loadtest.py --base https://chonryong.com --email … --password …` signs in and reads the busiest pages concurrently (read-only). On the development machine (300 requests, 10 at a time): p50 132 ms, p95 905 ms. The company dashboard is the slowest page (~0.9 s) because it recalculates every open salary period. Everything else is ~100–450 ms.

## Troubleshooting

| Symptom | Look at |
|---|---|
| "Background worker" check fails | `docker compose … ps worker` / `logs worker`. Reminders and checks stop while it is down; nothing is lost, it catches up |
| API unhealthy after an upgrade | `docker compose … logs migrate` |
| A receipt can't be cancelled ("salary period … is closed") | Intended: an administrator reopens the salary period first (Salary board) |
| Balance sheet check fails | Do not edit data by hand. The ledger refuses unbalanced entries, so this points to a data import or manual SQL; restore or contact the developer |
