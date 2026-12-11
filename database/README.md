# MongoDB storage and indexed title search

## What the bot stores

With `DATABASE_URI` set, the primary database stores bot state and participates in the media catalog. Up to four additional connections (`DATABASE_URI2`–`DATABASE_URI5`) hold media records only. When `DATABASE_URI` is unset and `POSTGRES_URI` is configured, the bot uses PostgreSQL instead.

| Collection | What it contains | Location |
| --- | --- | --- |
| `COLLECTION_NAME` (`mn_files` by default) | Telegram file ID (`_id`), normalized file name, file size, Telegram media type (`file_type`), MIME type (`mime_type`), optional HTML caption, and when it was indexed (`created_at`). The actual audio/video/document bytes stay on Telegram. | Primary plus any configured media shards; the bot distributes new records by file ID. |
| `users` | Telegram user ID, name, and ban status/reason. | Primary |
| `groups` | Telegram chat ID/title, enable/disable status/reason, and per-group settings. | Primary |
| `CONNECTION` | The groups a user has linked to their private chat with the bot and their currently selected group. | Primary |
| Collection named for a group's ID | Manual filter trigger text, reply text, buttons, alert text, and optional Telegram file reference. | Primary |
| `mongo_send_jobs` | Checkpoint for the admin `/mongo` distribution job: owner ID, destination IDs and limits, counters, last processed file ID, and collection identities. | Primary |
| `global_filters` | Bot-admin rules shared across chats: trigger, reply text, buttons, alerts, and optional Telegram file ID. PostgreSQL stores these in the existing `filters` table under the reserved scope `group_id = 0`. | Primary |
| `config` | Force-subscribe channel IDs, update channel IDs and on/off state, announcement deduplication keys, daily added titles, and the last daily summary marker. | Primary |
| `invite_links`, `join_users` | Saved invite links by chat/purpose, and tracked join requests by user/chat (including the recorded name and update time). | Primary |
| `random_fsub_state`, `random_fsub_requests` (opt-in) | Rotating force-subscribe settings, per-user channel progress and a fingerprint of the most recently unlocked file, and distinct rotating join requests used for quotas. | Primary |

`file_type` distinguishes Telegram documents, videos, and audio for inline result labels and type filters. `mime_type` (such as `video/mp4`) is used by the admin `/delete` fallback when there is no exact file ID match, to distinguish files with the same name and size. The bot no longer writes a separate `file_ref`: delivery already uses the existing catalog ID. Old MongoDB records and PostgreSQL columns are left in place; there is no automatic bulk cleanup or ID migration.

The bot does not persist a general search history to MongoDB. Its short-lived search-result cache is in memory. Do not share database dumps publicly: they can contain user IDs, invite links, and captions.

## Search cache lifetimes

Searches are cached in memory, per page. `SEARCH_CACHE_TTL` (default 60 s) is how long a page with results stays cached; inserts no longer clear those pages — only deletes do — so indexing does not turn every search into a miss. `EMPTY_SEARCH_TTL` (default 300 s) applies to pages that found nothing, which are the costly case for a rare or misspelled title: they are re-scanned on every keystroke otherwise. Empty pages are dropped on the next insert, so a file indexed a second after a failed search is found by the next search. Both settings are seconds; `0` disables caching entirely for that kind of page.

## Optional: enable MongoDB Search for the media catalog

This is optional. The default remains the existing MongoDB regex search (using the Rust worker when available), and PostgreSQL is unchanged. No migration or bot-managed index creation runs on startup.

1. Check that every configured MongoDB media shard supports **MongoDB Search** (`$search` and `$listSearchIndexes`). In the Atlas **Search Indexes** screen (not ordinary collection indexes), create an index named `media_titles` on the configured media collection in **each** shard. Paste the [index definition](media_titles.search-index.json) into the JSON editor. A MongoDB `{file_name: 1}` or `{file_name: "text"}` index is not a MongoDB Search index.
2. Wait for every index to be ready/queryable. Allow time and storage for the initial indexing of large catalogs. The bot needs permission to list Search indexes and read the media collection, but it does not need index-management permission for this feature.
3. In a test deployment, set `MONGO_INDEXED_SEARCH=true`. The optional `MONGO_SEARCH_INDEX` defaults to `media_titles`; if you change the name, use the same one on every shard. Leave `USE_CAPTION_FILTER` **unset** for title-only testing. If caption matching is enabled, the bot intentionally retains the existing regex path rather than dropping caption matches.
4. Search for common and rare titles, Malayalam titles, and a title with no matches. Compare the first page and pagination against the default mode using the same data. Check for `Indexed title search verified on … MongoDB media shard(s)` in the service logs. Measure uncached search time separately from cache hits; this feature targets the work MongoDB does to find matches, not Telegram delivery latency.
5. To return to the old behavior, set `MONGO_INDEXED_SEARCH=false` or remove it and redeploy. You do not need to drop the index to roll back.

For the text index the switch is `MONGO_TEXT_SEARCH=false`, which removes no data either: the index simply stops being used, and can be dropped later from the collection's index list if the storage is wanted back.

Indexed mode searches **analyzed filename tokens** with all query terms required, then sorts by newest catalog entry. It is not a substring/regex search, so punctuation, token order, and partial titles can produce different results. Search indexes also update asynchronously; recently indexed files can take time to appear. Unsupported requests (including caption searches and very deep pages), index readiness failures, and query errors fall back to the existing path across all shards. A successful indexed query with **zero matches** does not fall back to a costly regex scan.

## The MongoDB text index (on by default, no migration)

Matching `file_name` with an unanchored, case-insensitive regex is the slow path: no ordinary MongoDB index can serve it, so each uncached search scans the collection on every shard — seconds on a catalogue of millions of files, and **always** for a rare title, because a scan can only stop early when many files match.

`MONGO_TEXT_SEARCH` (default `true`) lets MongoDB build and maintain a `text` index on `file_name` (`MONGO_TEXT_INDEX`, default `file_name_text`) on every media collection, and use it to find candidate documents instead of scanning.

1. Nothing to set: on startup the bot *starts building* the index on every configured media collection in the background, and startup is not delayed by the build. The log shows `Building text index … on <collection> (N documents)` and, once it is usable, `Text index verified on N MongoDB media shard(s)`.
2. Wait for every shard to report the index; until then searches keep using the regex path. Failures log `Text-index search unavailable` (or `… needs a text index named …`) at most once a minute.
3. The admin profile line shows `backend text` with a `text Nms` span when the index answered, and `backend mongo` when the regex did.
4. `MONGO_TEXT_SEARCH=false` returns to the regex-only path at once; nothing is deleted. The index can be dropped later from the collection's index list if its storage is wanted back.

**One word at a time, on purpose.** MongoDB's `$text` operator treats a multi-word search as a **logical OR** — `salt n pepper 2011` would match every file that contains `2011`. So the index is only used for single-term searches (`kgf`, `Innale`, `2011`), where OR and AND are the same thing; multi-word searches keep the exact regex path. The bot also attaches its normal `file_name` regex to the indexed query, so the documents returned are exactly the ones the regex search would return — the index only makes finding those candidates cheaper. A query the index cannot answer, an unfinished build, a timeout or any MongoDB error falls back to the regex search.

Practical effect: single-word titles get fast, multi-word searches behave exactly as before. `USE_CAPTION_FILTER` and `MONGO_TEXT_SEARCH` are mutually exclusive — with captions enabled the bot keeps the regex path, so caption matches are never lost. MongoDB text search also matches whole words, not substrings; partial titles are still handled by the regex fallback.

## Search cache lifetimes

Searches are cached in memory, per page. `SEARCH_CACHE_TTL` (default 60 s) is how long a page with results stays cached; inserts no longer clear those pages — only deletes do — so indexing does not turn every search into a miss. `EMPTY_SEARCH_TTL` (default 300 s) applies to pages that found nothing, which are the costly case for a rare or misspelled title: they are re-scanned on every keystroke otherwise. Empty pages are dropped on the next insert, so a file indexed a second after a failed search is found by the next search. Both settings are seconds; `0` disables caching entirely for that kind of page.

## Optional: enable MongoDB Search for the media catalog

This is optional. The default remains the existing MongoDB regex search (using the Rust worker when available), and PostgreSQL is unchanged. No migration or bot-managed index creation runs on startup.

1. Check that every configured MongoDB media shard supports **MongoDB Search** (`$search` and `$listSearchIndexes`). In the Atlas **Search Indexes** screen (not ordinary collection indexes), create an index named `media_titles` on the configured media collection in **each** shard. Paste the [index definition](media_titles.search-index.json) into the JSON editor. A MongoDB `{file_name: 1}` or `{file_name: "text"}` index is not a MongoDB Search index.
2. Wait for every index to be ready/queryable. Allow time and storage for the initial indexing of large catalogs. The bot needs permission to list Search indexes and read the media collection, but it does not need index-management permission for this feature.
3. In a test deployment, set `MONGO_INDEXED_SEARCH=true`. The optional `MONGO_SEARCH_INDEX` defaults to `media_titles`; if you change the name, use the same one on every shard. Leave `USE_CAPTION_FILTER` **unset** for title-only testing. If caption matching is enabled, the bot intentionally retains the existing regex path rather than dropping caption matches.
4. Search for common and rare titles, Malayalam titles, and a title with no matches. Compare the first page and pagination against the default mode using the same data. Check for `Indexed title search verified on … MongoDB media shard(s)` in the service logs. Measure uncached search time separately from cache hits; this feature targets the work MongoDB does to find matches, not Telegram delivery latency.
5. To return to the old behavior, set `MONGO_INDEXED_SEARCH=false` or remove it and redeploy. You do not need to drop the index to roll back.

For the text index the switch is `MONGO_TEXT_SEARCH=false`, which removes no data either: the index simply stops being used, and can be dropped later from the collection's index list if the storage is wanted back.

Indexed mode searches **analyzed filename tokens** with all query terms required, then sorts by newest catalog entry. It is not a substring/regex search, so punctuation, token order, and partial titles can produce different results. Search indexes also update asynchronously; recently indexed files can take time to appear. Unsupported requests (including caption searches and very deep pages), index readiness failures, and query errors fall back to the existing path across all shards. A successful indexed query with **zero matches** does not fall back to a costly regex scan.

## The MongoDB text index (on by default, no migration)

Matching `file_name` with an unanchored, case-insensitive regex is the slow path: no ordinary MongoDB index can serve it, so each uncached search scans the collection on every shard — seconds on a catalogue of millions of files, and **always** for a rare title, because a scan can only stop early when many files match. `MONGO_TEXT_SEARCH` (default `true`) lets MongoDB build and maintain a `text` index on `file_name` and answer searches from it instead.

1. Nothing to set: on startup the bot *starts building* the index (`MONGO_TEXT_INDEX`, default `file_name_text`) on every configured media collection in the background, and startup is not delayed by the build. The log shows `Building text index … on <collection> (N documents)` and, once it is usable, `Text index verified on N MongoDB media shard(s)`.
2. The first build runs in the background and can take a long time on a large catalogue, and it uses extra storage and write throughput afterwards. Do it during quiet hours, and check the shard is healthy during the build. No documents are rewritten and nothing is backfilled: MongoDB indexes the existing names itself.
3. Watch for `Text-index search verified on N MongoDB media shard(s)` in the logs. Until every shard reports the index, searches keep using the regex path. Failures log `Text-index search unavailable` (or `… needs a text index named …`) at most once a minute.
4. The admin profile line then shows `backend text` with a `text Nms` span instead of `backend mongo`. Compare pages and pagination against the regex mode for common titles, Malayalam titles, single words, and partial words.

This path is additive, not a replacement: it only answers when it finds something. A query with no match, or one the text index cannot serve, falls back to the regex search, so partial titles and uncommon spellings keep working exactly as before. MongoDB text search matches **whole words**, not substrings, and one text index per collection is allowed. The `$text` operator therefore also cannot be combined with caption matching; `USE_CAPTION_FILTER` and `MONGO_TEXT_SEARCH` are mutually exclusive, and the bot keeps the regex path when captions are enabled.

If you have MongoDB Search (Atlas Search) available, `MONGO_INDEXED_SEARCH` measures better than the text index; the text index needs no index-definition paste and no per-shard Search set-up, so it is the cheaper option to try first.

## Where more RAM helps (and where it doesn't)

The bot doesn't keep the media catalog in memory. Its Python modules reuse one MongoDB connection pool per configured URI, even if that URI serves multiple databases. The Rust worker still has its own connections. In PostgreSQL mode, exact catalog totals run as a database-side `COUNT(*)`, and filtered admin previews stream results in batches off the Telegram event loop. The database can still need to scan rows; the bot no longer needs RAM for the full catalog to count them.

For **cold title searches**, measure the database path before resizing the bot. Compare p50 and p95 `search_time` for the same common, rare, and no-match queries, both at low load and during a representative burst. Measure warm repeats separately. Check bot memory/CPU and database latency side by side. A larger bot instance helps if the bot itself is saturated; it won't fix a remote MongoDB collection scan. For PostgreSQL substring search, investigate a `pg_trgm` GIN index in staging if the query plan shows sequential scans; index build time, storage, and write overhead should be measured before applying it to production.
