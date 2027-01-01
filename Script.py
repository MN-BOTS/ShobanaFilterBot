class script(object):
    START_TXT = """ Hᴇʟʟᴏ {}.
𝖨𝗆 𝖺𝗇 𝖺𝗎𝗍𝗈 𝖿𝗂𝗅𝗍𝖾𝗋 𝖻𝗈𝗍 𝗐𝗁𝗂𝖼𝗁 𝖼𝖺𝗇 𝗉𝗋𝗈𝗏𝗂𝖽𝖾 𝗆𝗈𝗏𝗂𝖾𝗌 𝗂𝗇 𝗒𝗈𝗎𝗋 𝗀𝗋𝗈𝗎𝗉𝗌.
+ 𝖠𝖽𝖽 𝖬𝖾 𝖳𝗈 𝖸𝗈𝗎𝗋 𝖦𝗋𝗈𝗎𝗉 +
𝖨 𝗐𝗈𝗋𝗄 𝗐𝗂𝗍𝗁𝗈𝗎𝗍 𝖺𝖽𝗆𝗂𝗇 𝗂𝖿 𝗍𝗁𝖾 𝗈𝗐𝗇𝖾𝗋 𝗍𝗎𝗋𝗇𝗌 𝗈𝖿𝖿 𝖦𝗋𝗈𝗎𝗉 𝖯𝗋𝗂𝗏𝖺𝖼𝗒 𝗂𝗇 𝖡𝗈𝗍𝖥𝖺𝗍𝗁𝖾𝗋.

<blockquote>✨ Just type a movie or series name (e.g. Aot, Kgf 2026) — no command needed, I’ll find files for you.</blockquote>
<blockquote expandable><b>Features</b>
• Auto filter + manual filters
• IMDb poster/details
• Spell-check suggestions
• Inline search + file delivery</blockquote>"""
    HELP_TXT = """
<b>Hey {} 👋</b>

<blockquote>Use the buttons below to browse all features and commands.</blockquote>
<blockquote expandable>Each help page contains a short list for easy reading. Tap a button to open that section.</blockquote>
"""
    HELP_PAGES = [
"""<blockquote expandable><b>📘 Help (1/5): Core Features</b>
• Auto filter and manual filter replies
• IMDB details with poster + metadata
• Spell-check suggestions for wrong queries
• File indexing from linked channels
• Multi-database support (Mongo + SQL)
• Hyperlink result mode support
• Connection manager for PM controls
• File auto-delete and protected delivery
• Multiple force-sub channels support
• Inline search and share support</blockquote>""",
"""<blockquote expandable><b>📘 Help (2/5): Public Commands</b>
• /start - Start the bot
• /movies - Latest added movies
• /series - Latest added series
• /connect - Connect group to PM
• /disconnect - Disconnect active chat
• /connections - Show your connections
• /settings - Open group settings
• /filter or /add - Create manual filter
• /filters or /viewfilters - List filters
• /del and /delall - Delete filters</blockquote>""",
"""<blockquote expandable><b>📘 Help (3/5): Utility Commands</b>
• /imdb and /mnsearch - Search movie info
• /id - Show user/chat id
• /info - Show user information
• Just type a movie/series name in group — results auto-reply, no command needed
• No admin needed: owner turns OFF Group Privacy in BotFather, then re-adds the bot</blockquote>""",
"""<blockquote expandable><b>📘 Help (4/5): Group/Admin Commands</b>
• /stats - Show database bot stats
• /invite - Generate group invite link
• /ban - Ban a user from bot
• /unban - Unban a user
• /leave - Leave a chat
• /disable - Disable a chat
• /enable - Enable a chat
• /deletefiles & /deleteall - Bulk file delete
• Channel send mode + auto-delete file delivery</blockquote>""",
"""<blockquote expandable><b>📘 Help (5/5): Owner/Admin-Only</b>
• /users - List bot users
• /chats - List connected chats
• /channel - List indexed channels
• /broadcast - Broadcast to users
• /grpbroadcast - Broadcast to groups
• /logs - Get recent logs
• /delete - Delete one indexed file
• /fsub - Update force-sub channels
• /restart, /ping, /usage - System tools
• /set_template, /setskip, /clear_join_users
• Bot commands auto-sync on startup
• Auto-update commands: /setupchat /movieupdates /getdlink /sendupnow /getlist</blockquote>"""
    ]
    ABOUT_TXT = """<blockquote><b>👑 Creator:</b> <a href="https://github.com/mntgxo">MN - TG</a>
<b>🧑‍💻 Developer:</b> <a href="https://www.google.com/search?q=musammiln">musammiln</a></blockquote>
<blockquote expandable><b>🤖 Bot:</b> {}
<b>◎ Language:</b> Python + Rust
<b>◎ Database:</b> Mongo DB / PostgreSQL
<b>◎ Bot Server:</b> Koyeb
<b>◎ Features:</b> Auto filter • IMDb • Force-sub • File delivery</blockquote>"""
    SOURCE_TXT = """<blockquote><b>NOTE:</b> Shobana Filter Bot is an open source project.
Source: <a href="https://github.com/mn-bots/ShobanaFilterBot">Click Here to get source code</a></blockquote>
<blockquote expandable><b>DEVS:</b>
• <a href="https://github.com/mntg4u">MN - TG</a>
• <a href="https://www.google.com/search?q=musammiln">musammiln</a></blockquote>"""
    MANUELFILTER_TXT = """<blockquote expandable>Help: <b>Filters</b>
- Filter is the feature were users can set automated replies for a particular keyword and shobana will respond whenever a keyword is found the message
<b>NOTE:</b>
1. This Bot should have admin privillage.
2. only admins can add filters in a chat.
3. alert buttons have a limit of 64 characters.

<b>Commands and Usage:</b>
• /filter - <code>add a filter in chat</code>
• /filters - <code>list all the filters of a chat</code>
• /del - <code>delete a specific filter in chat</code>
• /delall - <code>delete the whole filters in a chat (chat owner only)</code></blockquote>"""
    BUTTON_TXT = """<blockquote expandable>Help: <b>Buttons</b>

- This Bot Supports both url and alert inline buttons.

<b>NOTE:</b>
1. Telegram will not allows you to send buttons without any content, so content is mandatory.
2. This Bot supports buttons with any telegram media type.
3. Buttons should be properly parsed as markdown format

<b>URL buttons:</b>
<code>[Button Text](buttonurl:https://github.com/mn-bots/ShobanaFilterBot)</code>

<b>Alert buttons:</b>
<code>[Button Text](buttonalert:This is an alert message)</code></blockquote>"""
    AUTOFILTER_TXT = """<blockquote expandable>

<b>ɴᴏᴛᴇ: Fɪʟᴇ Iɴᴅᴇx</b>
1. ᴍᴀᴋᴇ ᴍᴇ ᴛʜᴇ ᴀᴅᴍɪɴ ᴏꜰ ʏᴏᴜʀ ᴄʜᴀɴɴᴇʟ ɪꜰ ɪᴛ'ꜱ ᴘʀɪᴠᴀᴛᴇ.
2. ᴍᴀᴋᴇ ꜱᴜʀᴇ ᴛʜᴀᴛ ʏᴏᴜʀ ᴄʜᴀɴɴᴇʟ ᴅᴏᴇꜱ ɴᴏᴛ ᴄᴏɴᴛᴀɪɴꜱ ᴄᴀᴍʀɪᴘꜱ, ᴘᴏʀɴ ᴀɴᴅ ꜰᴀᴋᴇ ꜰɪʟᴇꜱ.
3. ꜰᴏʀᴡᴀʀᴅ ᴛʜᴇ ʟᴀꜱᴛ ᴍᴇꜱꜱᴀɢᴇ ᴛᴏ ᴍᴇ ᴡɪᴛʜ Qᴜᴏᴛᴇꜱ. ɪ'ʟʟ ᴀᴅᴅ ᴀʟʟ ᴛʜᴇ ꜰɪʟᴇꜱ ɪɴ ᴛʜᴀᴛ ᴄʜᴀɴɴᴇʟ ᴛᴏ ᴍʏ ᴅʙ.

<b>Nᴏᴛᴇ: AᴜᴛᴏFɪʟᴛᴇʀ</b>
1. Nᴏ ᴀᴅᴍɪɴ ɴᴇᴇᴅᴇᴅ for plain-text search: bot owner turns OFF Group Privacy in BotFather, then remove + re-add the bot in the group. Users just type the movie name. (Admin is still useful for manual filters / deleting user search messages.)
2. Usᴇ /connect ᴀɴᴅ ᴄᴏɴɴᴇᴄᴛ ʏᴏᴜʀ ɢʀᴏᴜᴘ ᴛᴏ ᴛʜᴇ ʙᴏᴛ.
3. Usᴇ /settings ᴏɴ ʙᴏᴛ's PM ᴀɴᴅ ᴛᴜʀɴ ᴏɴ AᴜᴛᴏFɪʟᴛᴇʀ ᴏɴ ᴛʜᴇ sᴇᴛᴛɪɴɢs ᴍᴇɴᴜ..</blockquote>"""
    CONNECTION_TXT = """<blockquote expandable>Help: <b>Connections</b>

- Used to connect bot to PM for managing filters 
- it helps to avoid spamming in groups.

<b>NOTE:</b>
1. Only admins can add a connection.
2. Send <code>/connect</code> for connecting me to ur PM

<b>Commands and Usage:</b>
• /connect  - <code>connect a particular chat to your PM</code>
• /disconnect  - <code>disconnect from a chat</code>
• /connections - <code>list all your connections</code></blockquote>"""
    EXTRAMOD_TXT = """<blockquote expandable>Help: <b>Extra Modules</b>

<b>NOTE:</b>
these are the extra features of ShobanaFilterBot

<b>Commands and Usage:</b>
• /id - <code>get id of a specified user.</code>
• /info  - <code>get information about a user.</code>
• /imdb  - <code>get the film information from IMDb source.</code>
• Just type a movie name in group/PM (e.g. <code>Kgf 2026</code>) - <code>results auto-reply, no command needed</code>
• /start - <code>Check I'm Alive.</code>
• /ping - <code>check ping.</code>
• /usage - <code>usage of bot.</code>
• /info - <code>User info .</code>
• /id - <code>User id  .</code>
• /broadcast - <code>Broadcast (owner only).</code>
</blockquote>"""
    ADMIN_TXT = """<blockquote expandable>Help: <b>Admin mods</b>

<b>NOTE:</b>
This module only works for my admins

<b>Commands and Usage:</b>
• /logs - <code>to get the rescent errors</code>
• /stats - <code>to get status of files in db.</code>
• /delete - <code>to delete a specific file from db.</code>
• /users - <code>to get list of my users and ids.</code>
• /chats - <code>to get list of the my chats and ids </code>
• /leave  - <code>to leave from a chat.</code>
• /disable  -  <code>do disable a chat.</code>
• /ban  - <code>to ban a user.</code>
• /unban  - <code>to unban a user.</code>
• /channel - <code>to get list of total connected channels</code>
• /broadcast - <code>to broadcast a message to all users</code></blockquote>"""
    STATUS_TXT = """<blockquote>★ 𝚃𝙾𝚃𝙰𝙻 𝙵𝙸𝙻𝙴𝚂: <code>{}</code>
 𝚃𝙾𝚃𝙰𝙻 𝚄𝚂𝙴𝚁𝚂: <code>{}</code>
 𝚃𝙾𝚃𝙰𝙻 𝙲𝙷𝙰𝚃𝚂: <code>{}</code>
 𝚄𝚂𝙴𝙳 𝚂𝚃𝙾𝚁𝙰𝙶𝙴: <code>{}</code> 
 𝙵𝚁𝙴𝙴 𝚂𝚃𝙾𝚁𝙰𝙶𝙴: <code>{}</code> </blockquote>"""
    LOG_TEXT_G = """#NewGroup
Group = {}(<code>{}</code>)
Total Members = <code>{}</code>
Added By - {}
"""
    RESULT_TXT="""Hey {mention} ,     
Jᴜsᴛ Sᴇᴇ Wʜᴀᴛ I Found Fᴏʀ Yᴏᴜʀ Qᴜᴇʀʏ"""

    CUSTOM_FILE_CAPTION = """📂Fɪʟᴇɴᴀᴍᴇ : {file_name}
FɪʟᴇSɪᴢᴇ : {file_size}

<blockquote expandable><b>⚠️ Copyright Note</b>
This file will be deleted from here within 1 minute as it has copyright ... !!!
<b>കോപ്പിറൈറ്റ് ഉള്ളതുകൊണ്ട് ഫയൽ 1 മിനിറ്റിനുള്ളിൽ ഇവിടെനിന്നും ഡിലീറ്റ് ആകുന്നതാണ് അതുകൊണ്ട് ഇവിടെ നിന്നും മറ്റെവിടെക്കെങ്കിലും മാറ്റിയതിന് ശേഷം ഡൗൺലോഡ് ചെയ്യുക!</b></blockquote>
"""

    RESTART_GC_TXT = """<blockquote>
<b>𝖡𝗈𝗍 𝖱𝖾𝗌𝗍𝖺𝗋𝗍𝖾𝖽 !</b>

📅 𝖣𝖺𝗍𝖾 : <code>{}</code>
⏰ 𝖳𝗂𝗆𝖾 : <code>{}</code>
🌐 𝖳𝗂𝗆𝖾𝗓𝗈𝗇𝖾 : <code>Asia/Kolkata</code>
🛠️ 𝖡𝗎𝗂𝗅𝖽 𝖲𝗍𝖺𝗍𝗎𝗌 : <code>𝗏1 [ 𝖲𝗍able ]</code></b></blockquote>"""
    
    LOG_TEXT_P = """#NewUser
ID - <code>{}</code>
Name - {}
"""
    SPOLL_NOT_FND="""
<blockquote><b>😕 No results found for “{query}”</b>
• Check the spelling — try with <b>year</b> or <b>language</b> (e.g. <code>Kgf 2026</code>, <code>Kgf Malayalam</code>)
• Only movies/series that are already released (OTT) are added to the database
• Tap <b>✅ Get Right Spelling</b> below to see similar titles, or <b>🔍 Google Search</b>
• If this title is already released, tap <b>🚨 Report to Admin</b> below — the admins will add it for you</blockquote>
    """
    NO_RESULT_TXT=SPOLL_NOT_FND
    FSUB_PROMPT_TXT = """⚠️ <b><u>READ THIS INSTRUCTION</u></b> ⚠️

<blockquote>Click the “Request to Join” button below to get your movie! 👇🎬</blockquote>
<blockquote>ഹായ് 👋, സിനിമ കിട്ടാൻ താഴെയുള്ള “Request to Join” ബട്ടണിൽ ക്ലിക്ക് ചെയ്ത് ചാനലിലേക്ക് റിക്വസ്റ്റ് ചെയ്യൂ. 👇</blockquote>"""
#SPELL CHECK LANGUAGES TO KNOW callback
    ENG_SPELL="""Please Note Below📓
1️⃣ Ask in Correct Spelling
2️⃣ Don't ask Movies which are not Realased on OTT PLATFORMS
3️⃣ Possible  ASK [movie name langauge] like this or [movie year]
    """
    MAL_SPELL="""ദയവായി താഴെ ശ്രദ്ധിക്കുക📓
1️⃣ ശരിയായ അക്ഷരവിന്യാസത്തിൽ ചോദിക്കുക
2️⃣ OTT പ്ലാറ്റ്‌ഫോമുകളിൽ റിലീസ് ചെയ്യാത്ത സിനിമകൾ ചോദിക്കരുത്
3️⃣ ഇത് പോലെ [സിനിമയുടെ പേര് ഭാഷ] അല്ലെങ്കിൽ [സിനിമ വർഷം] ചോദിക്കാം
    """
    HIN_SPELL="""कृपया नीचे ध्यान दें📓
1️⃣ सही वर्तनी में पूछें
2️⃣ उन फिल्मों के बारे में न पूछें जो ओटीटी प्लेटफॉर्म पर रिलीज नहीं हुई हैं
3️⃣ संभव है पूछें [मूवी का नाम भाषा] इस तरह या [मूवी वर्ष]
    """
    TAM_SPELL="""கீழே கவனிக்கவும்📓
1️⃣ சரியான எழுத்துப்பிழையில் கேளுங்கள்
2️⃣ வெளியாகாத திரைப்படங்களைக் கேட்காதீர்கள்
3️⃣ இந்த வடிவத்தில் கேளுங்கள் [திரைப்படத்தின் பெயர், ஆண்டு]
    """

    CHK_MOV_ALRT="""♻️ ᴄʜᴇᴄᴋɪɴɢ ꜰɪʟᴇ ᴏɴ ᴍʏ ᴅᴀᴛᴀʙᴀꜱᴇ... ♻️"""
    
    OLD_MES=""" 𝐘𝐨𝐮 𝐚𝐫𝐞 𝐮𝐬𝐢𝐧𝐠 𝐨𝐧𝐞 𝐨𝐟 𝐦𝐲 𝐨𝐥𝐝 𝐦𝐞𝐬𝐬𝐚𝐠𝐞𝐬🤔, 𝐩𝐥𝐞𝐚𝐬𝐞 𝐬𝐞𝐧𝐝 𝐭𝐡𝐞 𝐫𝐞𝐪𝐮𝐞𝐬𝐭 𝐚𝐠𝐚𝐢𝐧"""
    
    MOV_NT_FND=SPOLL_NOT_FND
    RESTART_TXT = """
<b><u>𝖡𝗈𝗍 𝖱𝖾𝗌𝗍𝖺𝗋𝗍𝖾𝖽 ✅</u></b>"""
