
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
| Optional Mongo
