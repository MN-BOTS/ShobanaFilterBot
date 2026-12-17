
<h1 align="center">
  <b>Shobana Filter Bot</b>
</h1>

<p align="center">
  <b>ShobanaFilterBot</b> — an actively maintained, open-source Telegram <b>auto filter bot</b>, <b>media file search bot</b>, and <b>movie/series distribution bot</b> for groups and private chats.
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
    <img src="https://img.shields.io/github/last-commit/mn-bots/ShobanaFilterBot?color=black&logo=github&logoColor=black&style=for-the-badge" alt="Last Commit — actively maintained" />
  </a>
  <a href="https://github.com/mn-bots/ShobanaFilterBot">
    <img src="https://img.shields.io/github/contributors/mn-bots/ShobanaFilterBot?color=skyblue&logo=github&logoColor=blue&style=for-the-badge" alt="Contributors" />
  </a>
  <a href="https://github.com/mn-bots/ShobanaFilterBot/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/License-GPL%202.0%20license-blueviolet?style=for-the-badge" alt="License" />
  </a>
  <a href="https://www.python.org/">
    <img src="https://img.shields.io/badge/Written%20in-Python%20%2B%20Rust-skyblue?style=for-the-badge&logo=python" alt="Python with optional Rust search worker" />
  </a>
  <a href="https://pypi.org/project/Pyrogram/">
    <img src="https://img.shields.io/pypi/v/pyrogram?color=white&label=pyrogram&logo=python&logoColor=blue&style=for-the-badge" alt="Pyrogram" />
  </a>
</div>

<br>

**Shobana Filter Bot (`ShobanaFilterBot`)** is a free, self-hosted **Telegram auto-filter bot** built with **Python (Pyrogram)** and an optional **Rust catalog search worker**. Add it to your group, index your channel files, and members get instant file search results — with **IMDb metadata**, **spell-check suggestions**, **manual filters**, **global filters**, **force-subscribe**, **inline search**, **auto movie/series update posts**, **broadcasts**, and much more. It runs on **MongoDB (up to 5 media shards)** or **PostgreSQL**, deploys with **Docker** on Koyeb, Railway, Render, Fly.io, Heroku, any VPS, or your own PC, and ships with an **automated test suite**, **CodeQL security scanning**, and a **hybrid Python + Rust architecture** you won't find in older, unmaintained forks.

> **Actively maintained** · feature-rich · tested · self-hosted · privacy-friendly (your files stay on Telegram; only metadata is stored)

**Quick links:** [⭐ Unique features](#-unique-features-you-wont-find-in-most-alternatives) · [✅ Complete feature list](#-complete-feature-list) · [⌨️ Commands](#-commands) · [📊 Comparison](#-how-this-compares-to-other-telegram-auto-filter-bots) · [❓ FAQ](#-frequently-asked-questions) · [🚀 Deployment guide](#deploy-shobana-filter-bot) · [🗄️ Database guide](database/README.md) · [⚙️ Rust worker runbook](rust-bot/README.md)

---

## ⭐ Unique features you won't find in most alternatives

Most older or archived Telegram auto-filter forks stop at basic search and filters. Shobana Filter Bot goes far beyond — these are the standout features, **tap any title to expand the full description**:

<details>
<summary><b>⚡ Hybrid Python + Rust catalog search worker</b> — optional native-accelerated search with automatic fallback</summary>

<br>

A private **Rust worker** (`rust-bot/`) executes MongoDB page and count queries over an internal BSON pipe and merges multi-shard results. Python remains the only Telegram client — the Rust side never sees your bot token, session, or admin settings. If the worker is unavailable, times out, or returns anything invalid, the bot **automatically falls back to the Python search path** and retries later, so search never breaks. One Docker image contains both runtimes; the same image can run Python-only by clearing `RUST_SEARCH_WORKER`. No schema change or new index is required.

</details>

<details>
<summary><b>🔍 Optional MongoDB Atlas Search (indexed title search)</b> — analyzed full-text title search across all media shards</summary>

<br>

Opt in with `MONGO_INDEXED_SEARCH=true` to run **MongoDB Search** (`$search`) on an index you control (`media_titles`), across every configured media shard in parallel. Analyzed-token matching with all terms required, newest entries first, and a **zero-result answer does not fall back to a costly regex scan**. Caption searches, deep pages, and any unsupported request transparently fall back to the existing path. Full setup and rollback steps are in the [database guide](database/README.md). There is no bot-managed migration — your data stays yours.

</details>

<details>
<summary><b>🎲 Rotating force-subscribe (RANDOM_FSUB)</b> — per-user channel rotation with quotas and instant unlock</summary>

<br>

A completely new take on force-subscribe: besides a fixed channel, you add a **pool of up to 24 rotating channels**, each with its own request quota (e.g. `10k` requests). Every user is assigned at most **one rotating channel per file** — requests spread across your channels instead of hammering one. Channels automatically **retire at their limit** and can be reopened by raising the limit. Join-request links are used even for public channels; after tapping **Try Again** the file unlocks **without waiting for approval**. Counts, progress, and settings survive restarts. Full guide: [Optional: rotating force-subscribe](#optional-rotating-force-subscribe).

</details>

<details>
<summary><b>🧹 Catalog duplicate cleanup (/dedup + review)</b> — exact-duplicate job and read-only near-match review across shards</summary>

<br>

`/dedup` scans exact file IDs across **all** configured MongoDB media databases, shows a read-only preview, then deletes duplicate catalog records in verified, bounded batches (keeping the routed shard's copy) with live **Status** and **Stop** controls. `/dedup review` finds different IDs with identical filename + byte size as *suggestions only* — it never deletes, and refuses to run without the documented index rather than launching a huge unindexed sort. Telegram posts are never touched. Full guide: [Catalog maintenance](#catalog-maintenance-bot-admins).

</details>

<details>
<summary><b>📤 /mongo catalog-to-channel distributor</b> — resumable, checkpointed bulk file posting</summary>

<br>

Distribute indexed catalog files to up to 10 channels round-robin, with per-channel success caps and total limits (`/mongo -100…:100 -100…:50 --limit 150`). Sends stored Telegram file IDs (no re-downloads) at a throttled rate, honors FloodWaits, stops after repeated failures, and **saves a checkpoint after every attempt** — if the bot restarts, `/mongo resume` continues where it left off, or `/mongo discard` abandons it. Confirmation, status, and stop are limited to the requesting admin. Full guide: [Catalog maintenance](#catalog-maintenance-bot-admins).

</details>

<details>
<summary><b>🎬 Auto movie/series update announcer + daily summary</b> — automatic IMDb-enriched posts for new uploads</summary>

<br>

When a new file is indexed, the bot queues an update, resolves its **IMDb poster + metadata**, groups related files (episodes/seasons, with individual/grouped/manual modes), and posts to your configured update channels with tunable page size, group size, and send delay. Admin controls: `/setupchat`, `/movieupdates`, `/getdlink` (interactive picker with title + season browsing), `/sendupnow` (flush now), `/getlist` (paginated summary of today's added titles), plus the `/admin` panel buttons.

</details>

<details>
<summary><b>📊 Search profiling + search cache + responsive architecture</b> — measurable, shared, non-blocking search</summary>

<br>

An owner/admin-only **search profiler** logs a per-query timing breakdown (`handler`, `db`, `filter`, `rust`, `mongo`, `atlas`, `sql`, cache hit/miss) so you can tune real performance instead of guessing. Repeat searches hit a **short-TTL in-memory cache**, and identical concurrent searches **share one database read**. Result/spell-check deletions expire in the background instead of blocking handler workers, and PostgreSQL manual-filter reads run off the event loop. Details: [Response performance](#response-performance).

</details>

<details>
<summary><b>🧪 Built-in automated tests + security scanning</b> — rare among Telegram bot repos</summary>

<br>

16 Python test modules (`tests/`) cover search (Atlas, cache, profiling, Rust pipe), catalog dedup and maintenance, filters, IMDb captions, MongoDB clients, broadcasts (`mongo_sender`), force-subscribe rotation, and bot startup — plus `cargo test` for the Rust worker and a Docker build smoke test that runs without connecting to Telegram or MongoDB. GitHub workflows include **CodeQL** security analysis, CI deploy, stale-issue hygiene, and summaries.

</details>

<details>
<summary><b>🗄️ Massive catalog support: 5× MongoDB shards or PostgreSQL</b> — scale storage your way</summary>

<br>

The bot distributes media records across one primary database plus **up to four extra MongoDB media shards** (`DATABASE_URI2`–`DATABASE_URI5`) by file ID, with deduplicated shard reads and per-URI connection pools. Or run the whole bot on **PostgreSQL** (auto-created tables, database-side `COUNT(*)`, streaming admin previews, optional `POSTGRES_STORAGE_LIMIT_BYTES` for accurate `/stats`). Storage layout is documented in the [database guide](database/README.md).

</details>

---

## ✅ Complete feature list

Every feature below is built in — no paid plugins, no extra services. Click any category to expand more detail.

### 🔎 Search & discovery

- ✅ **Auto Filter** — group message queries return matching files with buttons, sizes, and pagination.
- ✅ **Spell check suggestions** — mistyped or unmatched titles get related-title suggestions (multi-language notices: English, Malayalam, Hindi, Tamil), optionally using external title suggestions.
- ✅ **Private chat (PM) search** — search directly in the bot's PM. `AUTH_USERS` (if configured) and force-subscribe apply. Set `PM_SEARCH_ENABLED=false` to restore the group redirect configured by `PM_SEARCH_GROUP_LINK` and `PM_SEARCH_REDIRECT_TEXT`.
- ✅ **Inline search** — search from any chat with inline mode and share results; respects auth users, bans, and force-subscribe.
- ✅ **IMDb search & info** — `/imdb` and `/mnsearch` with posters, ratings, genres, cast, paginated results, customizable `IMDB_TEMPLATE`, and optional long plot (`LONG_IMDB_DESCRIPTION`). IMDb lookups go through the `ayyo_db` package with no third-party HTTP fallback.
- ✅ **Hyperlink Mode** — `HYPER_MODE` shows results as text links instead of file buttons.
- ✅ **Single/double button mode** — `SINGLE_BUTTON` merges or splits file-name/size buttons.
- ✅ **Result auto-expiry** — search results and spell suggestions delete themselves in the background on schedule.
- ✅ **`/movies` and `/series` browsers** — paginated lists of recently added movies and grouped series (with language + quality detection), cached for speed.

<details>
<summary><b>More about search & discovery…</b></summary>

<br>

- Group searches are backed by the shared search cache and (optionally) the Rust worker or MongoDB Search, so popular queries are cheap and rare queries stay bounded.
- `USE_CAPTION_FILTER` extends matching into file captions (keeps the regex path in indexed mode by design).
- `MAX_LIST_ELM` trims long cast/crew lists in IMDb templates.
- `DELETE_USER_SEARCH_MESSAGE` can clean up users' search messages after handling.
- Deep links (`/start` payloads) deliver single files, `batch`/`pbatch` collections, and `DSTORE` store links with `BATCH_FILE_CAPTION` / `CUSTOM_FILE_CAPTION` templating.

</details>

### 🛡️ Force-subscribe & access control

- ✅ **Multiple force-subscribe channels** — `/fsub channel1 channel2 …`; fixed channels with join-request or direct-join links, invite links cached and auto-created.
- ✅ **Rotating force-subscribe** (`RANDOM_FSUB`) — per-user rotation across a quota-limited channel pool. See [⭐ unique features](#-unique-features-you-wont-find-in-most-alternatives).
- ✅ **Join-request friendly delivery** — after sending a join request, **Try Again** unlocks the file instantly; no waiting for channel approval.
- ✅ **`AUTH_USERS` allow-list** — optionally restrict who can use the bot.
- ✅ **Ban / unban** — banned users are answered and blocked everywhere.
- ✅ **Enable / disable chats** — disabled groups get a polite refusal message.
- ✅ **Protect content mode** — `PROTECT_CONTENT` / per-group *File Secure* prevents forwarding of delivered files.
- ✅ **Auto-welcome for new users** with random photos (`PICS`) and optional group welcome toggle.

### 🧰 Filters & automation

- ✅ **Manual filters per group** — `/filter` / `/add`, `/filters` / `/viewfilters`, `/del`, `/delall`; replies support text, media, buttons `[label](buttonurl:URL)`, alert buttons `[label](buttonalert:Text)`.
- ✅ **Global filters** (bot-admin) — `/gfilter`, `/gfilters`, `/delgfilter` work in every chat with **no `/connect` required**. Guide: [Global filters](#global-filters).
- ✅ **Connection manager** — `/connect`, `/disconnect`, `/connections` link a group to your PM so `/settings`, `/set_template` etc. can be managed privately.
- ✅ **Group settings panel** — `/settings` toggles Buttons, Bot PM delivery, File Secure, IMDb, Spell Check, Welcome, and per-group custom templates via `/set_template`.
- ✅ **Auto file delete** — delivered files and user search messages can auto-delete (`FILE_AUTO_DELETE_SECONDS`).
- ✅ **Auto command sync** — the bot pushes the command menu to BotFather on startup.
- ✅ **Auto restart** — the bot restarts itself daily to stay healthy and posts a notice in the log channel.
- ✅ **Keep-alive + health endpoint** — periodic requests to `KEEP_ALIVE_URL` and a `/healthz` web endpoint for host health checks.
- ✅ **File channel sending mode** — deliver files directly in chat or through multiple `FILE_CHANNELS` (`FILE_CHANNEL_SENDING_MODE`).

### 📢 Updates, broadcast & catalog tools

- ✅ **Auto update announcer** — IMDb-enriched movie/series posts to update channels with individual/grouped/manual modes, batching, and send delay.
- ✅ **Daily added-title summary** — `/getlist` with pagination; `/getdlink` interactive picker; `/sendupnow` flush; `/setupchat` and `/movieupdates` control.
- ✅ **Broadcasts** — `/broadcast` (users) and `/grpbroadcast` (groups) with concurrency limits, FloodWait handling, live stats, and automatic retry of failed targets.
- ✅ **File indexing** — forward a channel post link to index up to thousands of files with parallel workers, progress edits, `/setskip`, and cancel.
- ✅ **Delete tools** — `/delete` (one file, with mime-type fallback), `/deletefiles <keyword>` (bulk), `/deleteall` (entire index, with confirmation).
- ✅ **`/dedup` duplicate cleanup + review** — see [⭐ unique features](#-unique-features-you-wont-find-in-most-alternatives).
- ✅ **`/mongo` catalog distributor** — resumable, checkpointed posting to channels. See [⭐ unique features](#-unique-features-you-wont-find-in-most-alternatives).
- ✅ **Mongo sender `/mongo` jobs and `/dedup` jobs** run in the background with bounded memory, live status, and stop buttons.

### 📈 Admin, stats & platform

- ✅ **`/admin` panel** — manage force-subscribe channels and movie-update settings (mode, page size, group size, send delay, getdlink size) from buttons.
- ✅ **Stats & usage** — `/stats` (database counts, PostgreSQL storage quota), `/usage` (resource usage), `/ping`, `/id`, `/info`.
- ✅ **User & chat management** — `/users`, `/chats`, `/channel` (indexed channels), `/invite`, `/leave`, `/logs`, `/clear_join_users`.
- ✅ **Multi-database** — up to **5 MongoDB media databases** or **PostgreSQL**.
- ✅ **MongoDB Atlas Search** (optional) and **Rust search worker** (optional) — see [⭐ unique features](#-unique-features-you-wont-find-in-most-alternatives).
- ✅ **Admin search profiling** — per-query timing breakdown for `ADMINS`.
- ✅ **Automated tests + CodeQL** — 16 Python test modules, Rust tests, Docker smoke test, security scanning.

---

## ⌨️ Commands

<details>
<summary><b>Full command list</b> (click to expand — also auto-synced to the BotFather menu at startup)</summary>

<br>

```
start - Start the bot (deep links deliver batch/store files)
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
stats - Show bot database statistics
invite - Generate group invite link
ban - Ban user from using the bot
unban - Unban user
leave - Make bot leave a chat
disable - Disable a chat
enable - Enable a disabled chat
deletefiles - Bulk delete indexed files by keyword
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

</details>

---

## 📊 How this compares to other Telegram auto-filter bots

Many popular auto-filter bot repos are **archived, rarely updated forks** of older media-search bots with a fixed feature set and no tests. Shobana Filter Bot is **actively maintained** and keeps adding production tooling. If you are choosing a repo to self-host today, here is the difference:

| Capability | Shobana Filter Bot | Typical older / inactive auto-filter bots |
| --- | --- | --- |
| Actively maintained & updated | ✅ Yes | ❌ Often archived or stalled |
| Automated tests (Python + Rust + Docker) | ✅ 16 test modules + cargo tests | ❌ Rarely any |
| Security scanning (CodeQL) | ✅ | ❌ Rarely any |
| Auto Filter + spell check + IMDb | ✅ | ✅ Usually |
| Manual + global filters with buttons/alerts | ✅ | ⚠️ Manual only |
| Rotating force-subscribe with quotas | ✅ Unique | ❌ |
| Duplicate-catalog cleanup + review tooling | ✅ Unique | ❌ |
| Resumable checkpointed `/mongo` distributor | ✅ Unique | ❌ |
| Auto movie/series update announcer + daily summary | ✅ Unique | ❌ / manual |
| Optional Rust search worker with auto-fallback | ✅ Unique | ❌ |
| Optional MongoDB Atlas Search | ✅ Unique | ❌ |
| Search cache + admin search profiling | ✅ | ❌ |
| PostgreSQL **and** 5× MongoDB shards | ✅ Both | ⚠️ Single MongoDB |
| Background jobs with status/stop controls | ✅ | ❌ |
| One-image Docker deploy (Python + Rust) | ✅ | ⚠️ Varies |
| Force-subscribe join-request instant unlock | ✅ | ⚠️ Varies |
| PM search, inline search, connections, templates | ✅ | ⚠️ Varies |

**Bottom line:** if you want the best actively maintained Telegram auto-filter / file-search bot with modern search architecture, real catalog maintenance tools, and deployment flexibility, this repository is the one to pick over dormant, less-featured clones.

---

## ❓ Frequently asked questions

<details>
<summary><b>What is Shobana Filter Bot?</b></summary>

<br>

Shobana Filter Bot (repo name `ShobanaFilterBot`) is a free, open-source, self-hosted **Telegram auto filter bot** and **media file search bot**. Members type a movie or series name in a group (or in the bot's PM) and instantly receive the indexed files, with IMDb details, spell-check suggestions, buttons, pagination, and optional force-subscribe. It also broadcasts messages, announces new uploads, and provides catalog maintenance tools.

</details>

<details>
<summary><b>Which Telegram auto-filter bot should I use in 2026?</b></summary>

<br>

Choose an **actively maintained** project with tests and documentation — not an archived fork of an old media-search bot. Shobana Filter Bot is actively maintained, ships automated tests and CodeQL security scanning, and includes features you won't find elsewhere: rotating force-subscribe, catalog dedup tooling, a resumable file distributor, an auto update announcer, an optional Rust search worker, optional MongoDB Atlas Search, and PostgreSQL support.

</details>

<details>
<summary><b>Is this repository free and safe to self-host?</b></summary>

<br>

Yes. It is free and open-source (see [`LICENSE`](LICENSE)), and you run it yourself with your own bot token and database — there is no third-party service in the middle. Your media files stay on Telegram; the database stores only file IDs and metadata. Never publish your `.env`, session files, or database URIs.

</details>

<details>
<summary><b>What databases does it support?</b></summary>

<br>

MongoDB (one primary database plus up to **4 extra media shards** for a total of 5) or **PostgreSQL**. MongoDB can additionally use optional **MongoDB Search** (Atlas Search) indexes for analyzed title search. See the [database guide](database/README.md).

</details>

<details>
<summary><b>How do I deploy it?</b></summary>

<br>

With Docker on any host (Koyeb, Railway, Render, Fly.io, Heroku, VPS, or your PC) or native Python 3.11. The root `Dockerfile` builds one image containing the Python bot and the Rust search worker. Follow the [deployment guide](#deploy-shobana-filter-bot) below — one live instance per bot token.

</details>

<details>
<summary><b>Do I need Rust or GitHub Actions to run it?</b></summary>

<br>

No. Docker installs both runtimes for you; native Python runs fine without the Rust worker (search simply uses the Python path). You never need GitHub Actions or a published image — the bot can be built and run directly from the repository.

</details>

---

## 📚 Deep dives & guides

Detailed documentation for advanced features — **click each panel to expand**:

### Response performance

<details>
<summary><b>📖 Click to expand</b> — how search stays fast and responsive — cache, background expiry, off-loop reads</summary>

Search results and spelling suggestions expire in the background, so their deletion timers do not hold Telegram handler workers for minutes. PostgreSQL manual-filter reads run off the event loop, keeping other requests responsive while the database is slow. The catalog also caches recent searches and shares identical concurrent reads.

These changes reduce avoidable waiting, but cannot exceed a hosting plan's CPU or memory limits. Speed still depends on Telegram, database latency and catalog size; optional IMDb lookups can add network delay. For a small instance, use a nearby database, turn off IMDb/spell check in group settings if unnecessary, and use the [indexed MongoDB search guide](database/README.md) where supported. Benchmark with your own traffic before changing host size or settings.

</details>

### Global filters

<details>
<summary><b>📖 Click to expand</b> — bot-admin rules that work in every chat, no /connect required</summary>

Only bot admins listed in `ADMINS` can manage global filters, from the bot's private chat or a group. No `/connect` is required. Once saved, anyone who can use the bot in that chat can trigger the rule by typing the matching words.

- `/gfilter help Ask a team member for access.` — create or update a text reply.
- `/gfilter "movie night" Check our pinned message.` — use quotes for a multi-word trigger.
- Reply to a text or supported media message with `/gfilter trailer` to save it as the reply. Global filters also support the same `[label](buttonurl:URL)` and `[label](buttonalert:Text)` syntax as manual filters.
- `/gfilters` lists the triggers. `/delgfilter "movie night"` removes one.

</details>

### Optional: rotating force-subscribe

<details>
<summary><b>📖 Click to expand</b> — per-user channel rotation with quotas and instant unlock (RANDOM_FSUB)</summary>

Set `RANDOM_FSUB=true` and restart to opt in. It defaults to `false`, so the existing `/fsub` behavior stays unchanged unless you turn it on. Manage rotation from the bot's private chat as a bot admin:

| Command | Purpose |
| --- | --- |
| `/randomfsub fixed -1001234567890` | Set the fixed channel. `/randomfsub fixed legacy` uses the existing `/fsub` channels instead. |
| `/randomfsub add -1009876543210 10k` | Add a rotating channel with a 10,000-request limit. Add more channels for the rotation to continue across different files. |
| `/randomfsub limit -1009876543210 15000` | Change the limit without resetting the count. Raising it above the count reopens a retired channel. |
| `/randomfsub remove -1009876543210` | Remove the channel from rotation without erasing its previous count. |
| `/randomfsub status` | Show fixed settings and counts, limits, and status for each rotating channel. |

Give the bot admin access and permission to invite users in every rotating channel. The bot creates a **join-request link** even for a public rotating channel. When someone taps a catalog file, the prompt lists any required fixed channels first and at most one rotating channel. After the user sends the request, **Try Again** can unlock the file without waiting for approval. The next different file can ask for another channel they have not completed. Once the user has exhausted the active pool, only the fixed requirement applies. A retry of the most recently unlocked file does not advance rotation.

Counts include distinct users who requested through the bot's rotating link after being assigned that channel. Already-joined members can pass that channel without increasing its count. At the limit, the channel is automatically retired from new assignments; the bot does **not** remove the channel, revoke its invite link, or kick users. Existing approvals are not required for a rotating request to qualify. Fixed channel checks keep the legacy membership/request rules. PM and inline catalog browsing remain available; in this mode, inline results open the file in the bot so they go through the same gate. Standalone batch/store links retain the fixed check only.

Settings, request counts, and progress survive a restart in MongoDB or PostgreSQL. Run **one live bot instance per token** to keep quota checks serialized. Set `RANDOM_FSUB=false` and restart to return to the old behavior without discarding the saved rotation settings.

</details>

### Catalog maintenance (bot admins)

<details>
<summary><b>📖 Click to expand</b> — /dedup cleanup, read-only possible-match review, and the resumable /mongo distributor</summary>

#### Exact duplicate cleanup

In the bot's private chat, `/dedup` scans exact file IDs across configured MongoDB media databases and shows a read-only preview. **Delete exact duplicates** confirms cleanup across the entire remaining catalog, not just the capped preview. The bot keeps the routed shard's copy when available, otherwise one existing copy. It checks shard identities and verifies the keeper before each small delete batch. It deletes **catalog records only**, never Telegram posts. **Status** shows scanned records, duplicate IDs/copies found, deleted and skipped counts, state and elapsed time; **Stop** stops between batches. The preview expires after 10 minutes. Status is per run and is lost on restart. If interrupted, run `/dedup` again; already removed records stay removed.

This only deletes matching IDs across distinct MongoDB collections. Single collections and PostgreSQL already enforce unique IDs. Different IDs are never auto-deleted, even for identical names and sizes. A scan is not a snapshot: new concurrent imports might need a later scan. Back up first, avoid external deletions/imports during cleanup, and use one bot instance. The bot needs permission to list collection metadata and read/delete on each shard. Indexed, bounded batches and deliberate pauses reduce load, but scanning millions of IDs still consumes database I/O and may slow normal searches. Use quiet hours and monitor your database and host.

#### Review possible matches (read-only)

`/dedup review` looks for different IDs with exactly the same stored filename **and** byte size (within or across MongoDB shards). These are suggestions, not proof: filenames and sizes may collide, and there is no content comparison or deletion. Each page scans at most 100,000 sorted records or reports 20 candidate groups. Use `/dedup review next` to continue until no continuation is offered; `/dedup review` starts over. Progress is held in memory and is lost on restart, and concurrent catalog changes mean this is not a snapshot. Long groups show up to three IDs and a lower-bound count. Status and Stop work here too.

The review requires an existing simple-collation compound index on `file_name`, `file_size`, `_id`, in that order, on **every** media collection. It refuses to run rather than launch a large unindexed sort. An administrator can create it separately, on each database (replace `YOUR_COLLECTION` with `COLLECTION_NAME`):

```javascript
db.getCollection("YOUR_COLLECTION").createIndex(
  { file_name: 1, file_size: 1, _id: 1 },
  { collation: { locale: "simple" } }
)
```

Building an index on a large catalog can consume significant database storage, CPU and I/O, and can affect live searches; check provider limits and schedule it separately. The bot does not create this index automatically. Review currently supports MongoDB, not PostgreSQL.

#### Distribute catalog files with /mongo

Send this in the bot's private chat as a bot admin:

```text
/mongo -1001234567890:100 -1009876543210:50 --limit 150
```

The bot previews the targets before sending; only the requesting admin can confirm, check **Status**, or **Stop**. Files are read in indexed ID order, deduplicated across shards by exact ID, and assigned round-robin: first to channel 1, second to channel 2, and so on. The optional `:100` limits **successful posts to that channel**; when full it is skipped. `--limit 150` limits total **file attempts**, including failures, across channels. Omit either for no such limit. Use 1–10 distinct numeric `-100...` channel/group IDs. The bot must already be a member with permission to post. The bot sends the stored Telegram file ID and uses its stored filename as a plain-text caption; it does not download files or remove existing posts. Test with a small limit first. Invalid/expired file IDs and permission errors count as failures; after five consecutive failures the job stops. Telegram FloodWaits are honored.

The job reads small indexed pages and sends at most one file about every 1.2 seconds, with extra waits imposed by Telegram. It saves a checkpoint in the primary MongoDB `mongo_send_jobs` collection after each attempt. If the bot restarts (including its daily restart), an admin must use `/mongo resume` and confirm to continue, or `/mongo discard` to abandon the checkpoint before starting a new job. Previously sent posts are not removed. A crash after Telegram accepts a post but before the checkpoint is saved can repost that last file on resume; exactly-once delivery is not guaranteed. Deleting/replacing a configured collection blocks resume. The checkpoint is not a catalog snapshot: changes to IDs before the saved position are not picked up. The bot needs read/write permission for this collection. Run only one bot instance per token and avoid external edits to checkpoints.

Both jobs run in the background with bounded memory, but they still share network, database and Telegram limits with searches; **zero lag cannot be guaranteed** on a small instance. Two and a half million files would take at least about 35 days at the default send rate even without FloodWaits or restarts. On Koyeb, plan for daily manual resumes and provider runtime limits, and use a small test job first.

</details>

---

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

## 👤 Author & Maintainer

**Musammil N** (`@musammiln` / `@mntgxo`)

Creator and active maintainer of Shobana Filter Bot.

---

💬 Support
<p> <a href="https://telegram.dog/mnbots_support" target="_blank"> <img src="https://img.shields.io/badge/Telegram-Group-30302f?style=flat&logo=telegram" alt="Telegram Group"> </a> <a href="https://telegram.dog/MrMNTG" target="_blank"> <img src="https://img.shields.io/badge/Telegram-Channel-30302f?style=flat&logo=telegram" alt="Telegram Channel"> </a> </p> <hr>
🙏 Credits
<ul> <li><a href="https://github.com/pyrogram/pyrogram" target="_blank">Dan</a> for the Pyrogram Library</li> <li><a href="https://github.com/Mahesh0253/Media-Search-bot" target="_blank">Mahesh</a> for the Media Search Bot</li> <li><a href="https://github.com/EvamariaTG/EvaMaria" target="_blank">EvamariaTG</a> for the EvaMaria Bot</li> <li><a href="https://github.com/trojanzhex/Unlimited-Filter-Bot" target="_blank">Trojanz</a> for Unlimited Filter Bot</li> <li>Goutham for ping feature</li> <li>MN TG for editing and modifying this repository(Currently It's Me)</li> <li> If your intrested to Collab with us Just fork this repo and create pull request ------<a href="https://github.com/MN-BOTS/ShobanaFilterBot/fork" target="_blank"> Click Here To Fork Repo  </a></li> </ul> <hr>
📜 Disclaimer
<p> <a href="https://www.gnu.org/licenses/agpl-3.0.en.html" target="_blank"> <img src="https://www.gnu.org/graphics/agplv3-155x51.png" alt="GNU AGPLv3"> </a> </p> <p> This project is licensed under the <a href="https://github.com/mn-bots/ShobanaFilterBot/blob/main/LICENSE" target="_blank">GNU AGPL 3.0</a>. <strong>Selling this code for monetary gain is strictly prohibited.</strong> </p> <hr> 
