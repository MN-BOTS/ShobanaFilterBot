
<h1 align="center">
  <b>Shobana Filter Bot</b>
</h1>

<p align="center">
  A powerful and versatile Telegram bot designed for filtering, automation, and much more!
</p>
<div align="center">
  <a href="https://github.com/mn-bots/ShobanaFilterBot/stargazers">
    <img src="https://img.shields.io/github/stars/mn-bots/ShobanaFilterBot?color=black&logo=github&logoColor=black&style=for-the-badge" alt="Stars" />
  </a>
  <a href="https://github.com/mn-bots/ShobanaFilterBot/network/members">
    <img src="https://img.shields.io/github/forks/mn-bots/ShobanaFilterBot?color=black&logo=github&logoColor=black&style=for-the-badge" alt="Forks" />
  </a>
  <a href="https://github.com/mn-bots/ShobanaFilterBot">
    <img src="https://img.shields.io/github/repo-size/mn-bots/ShobanaFilterBot?color=skyblue&logo=github&logoColor=blue&style=for-the-badge" alt="Repo Size" />
  </a>
  <a href="https://github.com/mn-bots/ShobanaFilterBot/commits/main">
    <img src="https://img.shields.io/github/last-commit/mn-bots/ShobanaFilterBot?color=black&logo=github&logoColor=black&style=for-the-badge" alt="Last Commit" />
  </a>
  <a href="https://github.com/mn-bots/ShobanaFilterBot">
    <img src="https://img.shields.io/github/contributors/mn-bots/ShobanaFilterBot?color=skyblue&logo=github&logoColor=blue&style=for-the-badge" alt="Contributors" />
  </a>
  <a href="https://github.com/mn-bots/ShobanaFilterBot/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/License-GPL%202.0%20license-blueviolet?style=for-the-badge" alt="License" />
  </a>
  <a href="https://www.python.org/">
    <img src="https://img.shields.io/badge/Written%20in-Python-skyblue?style=for-the-badge&logo=python" alt="Python" />
  </a>
  <a href="https://pypi.org/project/Pyrogram/">
    <img src="https://img.shields.io/pypi/v/pyrogram?color=white&label=pyrogram&logo=python&logoColor=blue&style=for-the-badge" alt="Pyrogram" />
  </a>
</div>


[Jump to the deployment guide](#deploy-shobana-filter-bot)

## ✨ Features

- ✅ Auto Filter  
- ✅ Manual filters per group, plus bot-admin global filters that need no group connection.
- ✅ IMDB Search and Info  
- ✅ Admin Commands  
- ✅ Broadcast Messages  
- ✅ File Indexing  
- ✅ Inline Search
- ✅ Private chat search: send a title directly to the bot. `AUTH_USERS` (if configured) and force-subscribe apply. Set `PM_SEARCH_ENABLED=false` to restore the group redirect configured by `PM_SEARCH_GROUP_LINK` and `PM_SEARCH_REDIRECT_TEXT`.
- ✅ Random Pics Generator  
- ✅ User and Chat Stats  
- ✅ Ban, Unban, Enable, Disable Commands  
- ✅ File Storage  
- ✅ Auto-Approval for Requests  
- ✅ Auto Delete: Automatically removes user messages after processing, so you don't need a separate auto-delete bot
- ✅ Auto Restart
- ✅ Keep-alive requests to the configured `KEEP_ALIVE_URL`; hosting limits still apply.
- ✅ `/movies` and `/series` commands list recently added titles.
- ✅ Hyperlink Mode: When enabled, search results are shown as text links instead of file buttons.
- ✅ Multiple Request FSub support: You can add multiple channels. Easily update the required channels with the /fsub command, e.g., /fsub (channel1 id) (channel2 id) (channel3 id).
- ✅ Delete Files by Query: Use the /deletefiles <keyword> command to delete all files containing a specific word in their name. For example, /deletefiles predvd removes all files with 'predvd' in their filename.
- ✅ Auto delete for files.
- ✅ Channel file sending mode with multiple channel support.
- ✅ Auto command sync: bot updates BotFather command menu at startup.
- ✅ Auto update system: announce new movie/series uploads to update channels with admin controls (`/setupchat`, `/movieupdates`, `/getdlink`, `/sendupnow`, `/getlist`).
- ✅ PostgreSQL support.
- ✅ Up to five MongoDB media databases.



## Commands
```
start - Start the bot
movies - Latest added movies
series - Latest added series
connect - Connect group to PM
disconnect - Disconnect active chat
connections - Show your connections
settings - Open group settings
filter - Create manual filter
add - Create manual filter (alias)
filters - List filters
viewfilters - List filters (alias)
gfilter - Create or update a global filter (bot admin)
gfilters - List global filters (bot admin)
delgfilter - Delete one global filter (bot admin)
del - Delete filter
delall - Delete all filters
imdb - Search movie/series info
mnsearch - Search movie/series info (alias)
id - Show user / chat ID
info - Show user information
search - Search from external sources
stats - Show bot database statistics
invite - Generate group invite link
ban - Ban user from using the bot
unban - Unban user
leave - Make bot leave a chat
disable - Disable a chat
enable - Enable a disabled chat
deletefiles - Bulk delete indexed files
dedup - Clean exact duplicates or review possible matches (bot admin)
mongo - Distribute MongoDB catalog files to channels (bot admin)
deleteall - Delete all indexed files
users - List bot users
chats - List connected chats/groups
channel - List indexed channels
broadcast - Broadcast message to users
grpbroadcast - Broadcast message to groups
logs - Get recent bot logs
delete - Delete one indexed file
fsub - Update force-subscribe channels
randomfsub - Manage rotating force-subscribe (bot admin)
restart - Restart the bot
ping - Check bot ping
usage - Show resource usage
set_template - Set custom template
setskip - Set skip settings
clear_join_users - Clear join users data
setupchat - Configure update channel IDs (admin)
movieupdates - Enable/disable auto updater (admin)
getdlink - Build and preview update post (admin)
sendupnow - Flush grouped updates immediately (admin)
getlist - Show today's added-title summary (admin)
admin - used to manage fsub and movie updates (admin)

Note: Commands are automatically synced to Telegram (BotFather menu) when the bot starts.
```


## Optional: Rotating force-subscribe

Set `RANDOM_FSUB=true` and restart to opt in. It defaults to `false`, so the existing `/fsub` behavior stays unchanged unless you turn it on. Manage rotation from the bot's private chat as a bot admin:

| Command | Purpose |
| --- | --- |
| `/randomfsub fixed -1001234567890` | Set the fixed channel. `/randomfsub fixed legacy` uses the existing `/fsub` channels instead. |
| `/randomfsub add -1009876543210 10k` | Add a rotating channel with a 10,000-request limit. Add more channels for the rotation to continue across different files. |
| `/randomfsub limit -1009876543210 15000` | Change the limit without resetting the count. Raising it above the count reopens a retired channel. |
| `/randomfsub remove -1009876543210` | Remove the channel from rotation without erasing its previous count. |
| `/randomfsub status` | Show fixed settings and counts, limits, and status for each rotating channel. |

### Distribute catalog files with /mongo

Send this in the bot's private chat as a bot admin:

```text
/mongo -1001234567890 -1009876543210
```


## Deploy Shobana Filter Bot

This is **one Telegram bot**. The root [`Dockerfile`](Dockerfile) includes Python and its Rust search worker. Docker is the easiest option because it installs both for you. Only run **one live instance per bot token**, including any copy running on your computer. Use a separate BotFather bot for testing while your main bot is live.

**Choose where to run it:** [Local Docker](#local-docker-windows-macos-or-linux) · [Local without Docker](#local-without-docker) · [Linux VPS](#linux-vps-or-home-server) · [Koyeb](#koyeb) · [Railway](#railway) · [Render](#render) · [Fly.io](#flyio) · [Heroku](#heroku) · [Other Docker hosts](#other-docker-hosts)

### Deploy without GitHub Actions

You do **not** need GitHub Actions, workflow minutes, or a GHCR image to run the bot. Build the included Dockerfile on your computer/VPS with Docker Compose, or have a hosting provider build it from the repository. The build uses the host's resources and provider limits, not GitHub Actions minutes. See [Local Docker](#local-docker-windows-macos-or-linux), [Linux VPS](#linux-vps-or-home-server), or [Koyeb](#koyeb) below. Downloading or cloning the repository itself does not run a workflow.

Existing workflows can still run on pushes, pull requests, schedules, and issues. To stop them consuming Actions minutes, disable Actions in your repository's **Settings → Actions → General**, or disable individual workflows in the **Actions** tab. This is a repository setting; deploying by another method does not disable workflows automatically. Disabling Actions also stops the existing CI, security checks, and GHCR publishing; previously published images will not update. Re-enable the workflows if you want those features later.

### 1. Get your Telegram settings

1. Open [@BotFather](https://t.me/BotFather) in Telegram, run `/newbot`, and save the bot token. Get `API_ID` and `API_HASH` from [my.telegram.org/apps](https://my.telegram.org/apps). These are separate from the bot token.
2. Set `ADMINS` to your **numeric Telegram user ID**. For multiple admins, separate IDs with spaces.
3. Set `CHANNELS` to the numeric ID(s) of your source channels, separated by spaces, and add the bot as an admin there. Set `LOG_CHANNEL` to a channel where the bot can post; it sends startup messages there. You can use the same test channel for both while setting up. For a private channel message link like `https://t.me/c/1234567890/42`, the channel ID is `-1001234567890`. Don't paste invite links into these fields.
4. Start with `FILE_CHANNEL_SENDING_MODE=false` to deliver files in the bot chat. If you later turn that mode on, set `FILE_CHANNELS` to your own destination channel IDs and grant the bot permission to post and delete messages there.

### 2. Choose one database

| Backend | Setup |
| --- | --- |
| **MongoDB Atlas** | Create a cluster and a database user. In **Network Access**, allow the IP of the machine or service running the bot. Under **Connect → Drivers**, copy the connection URI, replace the password placeholder, and set `DATABASE_URI`. Give the database user read/write access to the database named by `DATABASE_NAME` (for example, `shobana_bot`). |
| **PostgreSQL** | Create or provision a database and copy its connection URL. Use `postgresql+psycopg2://USER:PASSWORD@HOST:5432/DB_NAME`, keeping any TLS options your provider requires (for example, `?sslmode=require`). Set `POSTGRES_URI` and leave `DATABASE_URI` empty or unset. The bot creates its tables, so the account must be allowed to create tables in the target schema. |

Percent-encode special characters in a database password when putting it in a URI. MongoDB takes precedence if both URIs are set; PostgreSQL is **not** a backup used automatically. Start with one MongoDB database. The [MongoDB guide](database/README.md) covers extra media shards, stored data, and optional indexed search.

For an existing local database with a **native** bot run, you can use `127.0.0.1` as the database host. Inside Docker, `127.0.0.1` means the bot container itself, not your computer. If the DB is in another container on the same Docker network, use that container's service name. A managed database is the simplest option if you're new to Docker networking.

### 3. Save the settings safely

For local or VPS use, install [Git](https://git-scm.com/downloads) and run:

```sh
git clone --branch Test https://github.com/MNTGXO/Shobanafilterbot-v2.git
cd Shobanafilterbot-v2
```

Copy [`.env.example`](.env.example) to `.env` using `cp .env.example .env` on macOS/Linux or `Copy-Item .env.example .env` in PowerShell. Open `.env` in a text editor and replace the example values. For Docker compatibility, use plain `NAME=value` lines (without `export` or surrounding quotes). Do not publish your `.env`, session files, or database connection URLs. On a hosting dashboard, enter the same names and values in **Environment Variables** or **Secrets**; leave blank database fields unset.

### Local Docker (Windows, macOS, or Linux)

1. Install and start [Docker Desktop](https://docs.docker.com/desktop/) on Windows/macOS (use Linux containers), or install [Docker Engine](https://docs.docker.com/engine/install/) on Linux.
2. From the cloned repository with `.env` filled in, run:

   ```sh
   docker build -t shobana-bot .
   docker run --name shobana-bot --env-file .env -p 127.0.0.1:8000:8000 shobana-bot
   ```

   The initial build can take several minutes. Leave this terminal open. To check health, open `http://127.0.0.1:8000/healthz` in your browser; expect `{"ok": true}`. Then send `/start` to the bot in **Telegram**. The local URL is a health check, not a browser chat interface.
3. Stop the container with `Ctrl+C` or `docker stop shobana-bot` from another terminal. Use `docker start -a shobana-bot` to run the same container again. After editing `.env` or rebuilding the image, stop and remove the old container before rerunning `docker run`; an existing container does not pick up new settings.

#### Docker Compose (local or VPS)

With Docker Compose installed and `.env` configured as above, run from the repository root:

```sh
docker compose up -d --build
docker compose logs -f worker
```

Compose passes **all** settings from `.env` to the bot, including `POSTGRES_URI` and optional settings. It restarts the container unless stopped, and binds the health endpoint only to the host's loopback address. Check `http://127.0.0.1:8000/healthz` on that machine (use the value of `PORT` if changed). Compose interprets `$` in unquoted and double-quoted `.env` values; use single quotes around values containing `$` (such as database passwords) or escape `$` as `$$`. Percent-encode special characters in database URLs as described above. Keep `.env` private.

For an update, pull or download the desired version, then run `docker compose up -d --build` again. This recreates the container with current settings. `docker compose down` stops it; it does not delete your external database. Do not run this container simultaneously with another copy using the same bot token.

### Local without Docker

Install [Python 3.11](https://www.python.org/downloads/) and Git. From the cloned repository with `.env` filled in:

**macOS/Linux**

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt "python-dotenv[cli]"
.venv/bin/python -m dotenv -f .env run -- .venv/bin/python bot.py
```

**Windows (PowerShell)**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt "python-dotenv[cli]"
.\.venv\Scripts\python.exe -m dotenv -f .env run -- .\.venv\Scripts\python.exe bot.py
```

`python-dotenv` loads `.env` for these commands; `python bot.py` by itself does not. Using the example `PORT=8000`, verify `http://127.0.0.1:8000/healthz` and send `/start` in Telegram. The bot stops when the process exits or your computer sleeps. Native Python runs without Rust by default; to enable the worker, install Rust 1.88 or newer, run `cargo build --locked --release --manifest-path rust-bot/Cargo.toml`, and add `RUST_SEARCH_WORKER` with the absolute path to `rust-bot/target/release/shobana-rust` (`shobana-rust.exe` on Windows) to `.env`. If the native build or Python dependencies are unavailable on your system, use Docker or WSL2.

### Linux VPS or home server

Use this for a Linux machine from a provider such as Hetzner, DigitalOcean, Oracle Cloud, AWS EC2, Azure VM, or Google Compute Engine.

1. SSH into the machine, install Git and Docker Engine, then clone the repo and fill in `.env` there. Use `chmod 600 .env` to restrict access. Authorize the **VPS's** outbound IP in your database firewall, not your laptop's.
2. Build and run the bot in the background:

   ```sh
   docker build -t shobana-bot .
   docker run -d --name shobana-bot --restart unless-stopped --env-file .env -p 127.0.0.1:8000:8000 shobana-bot
   docker logs -f shobana-bot
   ```

   Run `curl http://127.0.0.1:8000/healthz` **on the VPS**. You don't need a public HTTP port or domain for Telegram. To update, `git pull`, rebuild the image, then `docker stop shobana-bot` and `docker rm shobana-bot` before starting it with the same `docker run` command. The remote database is not removed with the container.

### Cloud hosting basics

Use **one replica** on a plan that keeps the process running and permits outbound Telegram and database connections. Static hosting (including GitHub Pages) and short-lived serverless functions can't run this bot continuously. Free plans may sleep or block Telegram; a health check or keep-alive request does not override provider rules. For `KEEP_ALIVE_URL`, use **your own** service's health URL, not the sample project's URL. On Docker hosts, use the root `Dockerfile` or the published image and leave the image's start command in place.

#### Koyeb

**No GitHub Actions:** Create a Koyeb Web Service using your GitHub repository as the source, select the desired branch (for example `Test`), and configure a Dockerfile build from the repository root (`Dockerfile`). Koyeb builds the image itself; connecting a GitHub repository is not the same as running a GitHub Actions workflow. Add your settings as environment variables, leave command and entrypoint overrides empty, configure HTTP port `8000` and health check path `/healthz`, and deploy. Check Koyeb's logs and ensure only one bot instance is running. Provider build limits and charges may apply.

Alternatively, if you cannot connect a Git repository, build and push the image yourself to a container registry, then create a Koyeb service with **Docker** as its source. For example, after creating a Docker Hub repository and logging in with `docker login`, replace `YOUR_DOCKERHUB_USER` with your username:

```sh
docker build --platform linux/amd64 -t YOUR_DOCKERHUB_USER/shobana-bot:latest .
docker push YOUR_DOCKERHUB_USER/shobana-bot:latest
```

Use `YOUR_DOCKERHUB_USER/shobana-bot:latest` as the Koyeb image path; configure a registry pull credential if it is private. Rebuild and push after changes, then redeploy the service so it pulls the updated image. Never put bot credentials in the image or registry; set them in Koyeb. An existing GHCR image remains usable, but will not receive updates when its publishing workflow is disabled. See the [hybrid runbook](rust-bot/README.md#deploy-the-combined-image-on-koyeb) for optional Actions-based deployment.

#### Railway

1. Fork this repository to your GitHub account and make the `Test` branch available in the fork. In Railway, create a service from that GitHub repo and select `Test` in the source settings.
2. Build from the root `Dockerfile`. Add the settings under **Variables**, including `PORT=8000`. Leave the start command unset.
3. Set **Healthcheck Path** to `/healthz`. Optionally generate a public domain in **Networking** if you want to open the endpoint in a browser. Deploy and check the service logs.

#### Render

1. Create a **Web Service** from your GitHub fork. Select the `Test` branch and **Docker** runtime; leave the root directory at the repository root and use `./Dockerfile`.
2. Add your environment variables, including `PORT=8000`. Set the health check path to `/healthz`. Use an always-on instance if the bot must reply continuously.
3. Deploy, check the logs, and open `/healthz` on your Render service URL.

#### Fly.io

1. Install [flyctl](https://fly.io/docs/flyctl/install/), sign in, and run `fly launch --no-deploy` from the cloned repo. Choose an app name and region and keep the root Dockerfile.
2. In the generated `fly.toml`, use `internal_port = 8000` under `[http_service]` and set `auto_stop_machines = "off"`. If you enable an HTTP check, use `/healthz`. Add your bot settings as Fly secrets (for example, `fly secrets import < .env` from Bash), then run `fly deploy`.
3. Confirm only one Machine is running the bot (`fly scale count 1` if needed), then check `fly logs` and the app's `/healthz` URL.

#### Heroku

Use the container registry with a **web** process so Heroku can route HTTP health requests. Run the following from the repo with Docker running and the [Heroku CLI](https://devcenter.heroku.com/articles/heroku-cli) installed. Replace `YOUR_APP` with your actual app name in each command:

```sh
heroku login
heroku create YOUR_APP --stack container
heroku container:login
docker build --platform linux/amd64 -t registry.heroku.com/YOUR_APP/web .
docker push registry.heroku.com/YOUR_APP/web
```

In the app's **Settings → Config Vars**, add the bot and database settings **without setting `PORT`**; Heroku supplies it. Set `KEEP_ALIVE_URL` to your app's health URL instead of the local example. Then run:

```sh
heroku container:release web --app YOUR_APP
heroku ps:scale web=1 --app YOUR_APP
heroku logs --tail --app YOUR_APP
```

#### Other Docker hosts

On services such as Coolify, Dokploy, or DigitalOcean App Platform, create a Docker service from the root `Dockerfile`, or choose a registry image source and paste the published GHCR tag. The published image is **Linux/amd64**; on other architectures, build from source when supported. Set the secrets, keep the default command, use port `8000` unless the host assigns `PORT`, and configure an HTTP check at `/healthz` when available. Use one replica and disable scale-to-zero if you want the bot online continuously.

### 4. Verify your setup

1. Check the service logs and open `/healthz` on the service URL—or use the local address if you're running locally.
2. Send `/start` to your bot. Post a test file you have permission to share in one of the configured source channels. Search for its title in the bot's private chat, then tap the file result to verify delivery. A new database has no catalog entries until you index files.
3. If startup fails, check `BOT_TOKEN`, `API_ID`, `API_HASH`, and permission to post in `LOG_CHANNEL`. If you see a DB timeout or auth error, check the database URI, TLS settings, credentials, and the **runner's** outbound IP. If health checks fail, make sure the configured HTTP port matches `PORT` and look for startup errors before the web server opens. If you see a duplicate Telegram session error, stop other instances using the same bot token before restarting.

See [`info.py`](info.py) for optional settings, such as `POSTGRES_STORAGE_LIMIT_BYTES` if you want `/stats` to reflect your PostgreSQL storage quota, and the [hybrid runbook](rust-bot/README.md) for worker diagnostics.

---

💬 Support
<p> <a href="https://telegram.dog/mnbots_support" target="_blank"> <img src="https://img.shields.io/badge/Telegram-Group-30302f?style=flat&logo=telegram" alt="Telegram Group"> </a> <a href="https://telegram.dog/MrMNTG" target="_blank"> <img src="https://img.shields.io/badge/Telegram-Channel-30302f?style=flat&logo=telegram" alt="Telegram Channel"> </a> </p> <hr>
🙏 Credits
<ul> <li><a href="https://github.com/pyrogram/pyrogram" target="_blank">Dan</a> for the Pyrogram Library</li> <li><a href="https://github.com/Mahesh0253/Media-Search-bot" target="_blank">Mahesh</a> for the Media Search Bot</li> <li><a href="https://github.com/EvamariaTG/EvaMaria" target="_blank">EvamariaTG</a> for the EvaMaria Bot</li> <li><a href="https://github.com/trojanzhex/Unlimited-Filter-Bot" target="_blank">Trojanz</a> for Unlimited Filter Bot</li></ul>

## Author & Maintainer
**Musammil N** (`@musammiln` / `@mntgxo`) — profile [MNtgxo](https://github.com/Mntgxo)
<hr>
📜 Disclaimer
<p> <a href="https://www.gnu.org/licenses/agpl-3.0.en.html" target="_blank"> <img src="https://www.gnu.org/graphics/agplv3-155x51.png" alt="GNU AGPLv3"> </a> </p> <p> This project is licensed under the <a href="https://github.com/mn-bots/ShobanaFilterBot/blob/main/LICENSE" target="_blank">GNU AGPL 3.0</a>. <strong>Selling this code for monetary gain is strictly prohibited.</strong> </p> <hr> 
