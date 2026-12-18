local function TikTokConnect()
	local self = {
		version = "7.2",
		name = "TikTok Connect",
		author = "Blu3Hrt",
		description = "Integrates TikTok Gifts and Chat with the IronMon overlay. Replicates channel point rewards using TikTok gifts.",
		github = "Blu3Hrt/TikTok-Ironmon-Extension",
		lastCacheClear = os.time(),
		currentTab = "Queue",
		settingsPopupOpen = false,
		settingsPopupDebounceUntil = 0,
		processedDirty = false,
	}

	-- GLOBAL DATA SYNC
	_G.TikTokPendingRewards = _G.TikTokPendingRewards or {}
	_G.TikTokProcessedGUIDs = _G.TikTokProcessedGUIDs or {}
	_G.TikTokPromptedGUIDs = _G.TikTokPromptedGUIDs or {}

	local function trim(s)
		if type(s) ~= "string" then return "" end
		return s:match("^%s*(.-)%s*$") or ""
	end

	local function toLower(s)
		if Utils and Utils.toLowerUTF8 then
			return Utils.toLowerUTF8(tostring(s or ""))
		end
		return tostring(s or ""):lower()
	end

	-- Structured, scannable BizHawk Lua console logger:
	--   [HH:MM:SS] [TT] TAG    message
	local function isVerboseLogsEnabled()
		local raw = self.Settings and self.Settings.VerboseLogs and self.Settings.VerboseLogs.values and self.Settings.VerboseLogs.values[1]
		return tostring(raw or ""):lower() == "true"
	end

	local function log(tag, fmt, ...)
		local t = tostring(tag or "INFO"):upper()
		if t == "DBG" and not isVerboseLogsEnabled() then return end
		local ok, msg = pcall(string.format, tostring(fmt or ""), ...)
		if not ok then msg = tostring(fmt or "") end
		print(string.format("[%s] [TT] %-6s %s", os.date("%H:%M:%S"), t:sub(1, 6), msg))
	end

	-- Stable pairing key. The bridge forwards the TikTok account id in Args.UserId;
	-- a display name is cosmetic and can change mid-stream, so it is never the key.
	local function accountId(request)
		local a = (request and request.Args) or {}
		local id = trim(tostring(a.UserId or ""))
		if id ~= "" then return id end
		local id2 = trim(tostring(a.UserIdAlt or ""))
		if id2 ~= "" then return id2 end
		return nil
	end

	-- #s counts BYTES. Cutting at a byte offset can land inside an emoji and emit a
	-- broken glyph. Walk forward on character boundaries and keep only what fits.
	local function truncateUtf8(text, maxBytes)
		if #text <= maxBytes then return text end
		local i, lastComplete = 1, 0
		while i <= #text do
			local b = string.byte(text, i)
			local n = 1
			if b >= 0xF0 then n = 4
			elseif b >= 0xE0 then n = 3
			elseif b >= 0xC2 then n = 2 end
			if i + n - 1 > maxBytes or i + n - 1 > #text then break end
			i = i + n
			lastComplete = i - 1
		end
		return text:sub(1, lastComplete)
	end

	-- A display name can carry '@', emoji, brackets and control characters.
	-- Chat lines already open with '@', so scrub whatever field supplied the name.
	local function sanitizeName(text)
		local s = tostring(text or "")
		s = s:gsub("@", "")
		s = s:gsub("[%c]", "")
		s = trim(s)
		s = truncateUtf8(s, 24)
		if s == "" then s = "viewer" end
		return s
	end

	-- Anything a viewer typed and we quote back is stripped of '@' and control chars,
	-- and only gets '...' when actually truncated.
	local function safeEcho(text)
		local s = tostring(text or ""):gsub("@", ""):gsub("[%c]", "")
		s = trim(s)
		if #s > 24 then
			return truncateUtf8(s, 24) .. "..."
		end
		return s
	end

	-- Chat vocabulary policy: never expose internal words ("tracker", "ticket",
	-- "ledger", "needs review", "reason code") to viewer chat — including when
	-- forwarding core IronMon EventHandler / EventData responses.
	local function sanitizeChatReply(text)
		local s = tostring(text or "")
		if s == "" then return "" end
		local function gsubCI(str, word, repl)
			local pat = word:gsub("%a", function(c)
				return "[" .. c:lower() .. c:upper() .. "]"
			end)
			return (str:gsub(pat, repl))
		end
		s = gsubCI(s, "ironmon tracker", "Ironmon")
		s = gsubCI(s, "tracker favorite", "Favorite")
		s = gsubCI(s, "tracker theme", "Theme")
		s = gsubCI(s, "tracker language", "Language")
		s = gsubCI(s, "tracker commands", "Commands")
		s = gsubCI(s, "tracker", "overlay")
		s = gsubCI(s, "needs review", "held for Blu3Hrt")
		s = gsubCI(s, "reason code", "status")
		s = gsubCI(s, "ledger", "queue")
		s = gsubCI(s, "ticket", "request")
		return trim(s)
	end

	local function displayName(request)
		local a = (request and request.Args) or {}
		local n = sanitizeName(a.DisplayName)
		if n ~= "viewer" then return n end
		return sanitizeName(request and request.Username or "")
	end

	local function normalizePlatform(platform)
		local p = trim(tostring(platform or ""))
		if p == "" then return "TikTok" end
		if p:lower() == "tiktok" then return "TikTok" end
		if p:lower() == "twitch" then return "Twitch" end
		if p:lower() == "youtube" then return "YouTube" end
		return p:sub(1, 1):upper() .. p:sub(2):lower()
	end

	-- Short human-friendly reward labels for the compact tracker UI and console.
	local function shortRewardLabel(key)
		local k = tostring(key or "")
		local l = k:lower()
		if l == "cr_pickballonce" then return "Ball (Once)" end
		if l == "cr_pickballuntilout" then return "Ball (Out)" end
		if l == "cr_changefavorite" then return "Fav (Rand)" end
		if l == "cr_changefavoriteone" then return "Fav #1" end
		if l == "cr_changefavoritetwo" then return "Fav #2" end
		if l == "cr_changefavoritethree" then return "Fav #3" end
		if EventHandler and EventHandler.Events and EventHandler.Events[k] and EventHandler.Events[k].Name then
			return truncateUtf8(tostring(EventHandler.Events[k].Name):gsub("%[EXT%] ", ""), 16)
		end
		return truncateUtf8(k, 16)
	end

	-- Platform and account id are separate namespaces: TikTok ids and Twitch ids can
	-- collide, so ownership is always the pair, never the account id alone.
	local function ownerKey(platform, pid)
		return normalizePlatform(platform) .. "|" .. tostring(pid or "")
	end

	local function recOwner(rec)
		if not rec then return "" end
		return rec.OwnerKey or ownerKey(rec.Platform, rec.AccountId)
	end

	local function accountRecords(owner)
		local list = {}
		for key, rec in pairs(_G.TikTokPendingRewards) do
			if recOwner(rec) == tostring(owner or "") then
				table.insert(list, { key = key, rec = rec })
			end
		end
		table.sort(list, function(a, b) return (a.rec.Seq or 0) < (b.rec.Seq or 0) end)
		return list
	end

	local function activeRecord(owner)
		for _, item in ipairs(accountRecords(owner)) do
			if item.rec.Active then return item.key, item.rec end
		end
		return nil, nil
	end

	local function activateNext(owner)
		local key, rec = activeRecord(owner)
		if rec then return key, rec end
		for _, item in ipairs(accountRecords(owner)) do
			if not item.rec.isTimedOut then
				item.rec.Active = true
				item.rec.Timestamp = os.time()
				item.rec.isTimedOut = false
				return item.key, item.rec
			end
		end
		return nil, nil
	end

	local function findPending(owner)
		if owner == nil then return nil, nil end
		local key, rec = activeRecord(owner)
		if rec then return key, rec end
		return nil, nil
	end

	local function findPendingByGuid(guid)
		if not guid or guid == "" then return nil, nil end
		local target = tostring(guid)
		for k, v in pairs(_G.TikTokPendingRewards) do
			if v and tostring(v.GUID or "") == target then
				return k, v
			end
		end
		return nil, nil
	end

	local function getPendingTimeoutSeconds()
		local raw = self.Settings and self.Settings.PendingTimeout and self.Settings.PendingTimeout.values and self.Settings.PendingTimeout.values[1]
		local n = tonumber(raw)
		if not n or n < 5 then return 60 end
		return n
	end

	local function isShowStatusIconEnabled()
		local raw = self.Settings and self.Settings.ShowStatusIcon and self.Settings.ShowStatusIcon.values and self.Settings.ShowStatusIcon.values[1]
		return tostring(raw or ""):lower() == "true"
	end

	-- Explicit favorite slot helper: returns 1/2/3 when mapped to CR_ChangeFavoriteOne/Two/Three,
	-- or nil when mapped to random-slot CR_ChangeFavorite.
	local function explicitFavoriteSlot(rewardKey)
		local k = tostring(rewardKey or ""):lower()
		if k == "cr_changefavoriteone" then return 1 end
		if k == "cr_changefavoritetwo" then return 2 end
		if k == "cr_changefavoritethree" then return 3 end
		return nil
	end

	-- Single source of truth for the viewer prompt so initial receipt and queued-gift
	-- promotion always match the exact command syntax the parser requires.
	local function promptTextFor(rec)
		if not rec then return "" end
		local seconds = getPendingTimeoutSeconds()
		if tostring(rec.Key or ""):lower():find("favorite") then
			local slot = explicitFavoriteSlot(rec.Key)
			if slot then
				return string.format("@%s: thank you! %s received. Type !fav <Pokemon> in chat within %ss to set favourite #%d.", rec.Username, rec.GiftName, tostring(seconds), slot)
			end
			return string.format("@%s: thank you! %s received. Type !fav <Pokemon> in chat within %ss. It will replace a randomly chosen favourite slot.", rec.Username, rec.GiftName, tostring(seconds))
		end
		return string.format("@%s: thank you! %s received. Type !ball left, !ball mid, !ball right or !ball random in chat within %ss.", rec.Username, rec.GiftName, tostring(seconds))
	end

	local function promptFor(rec)
		if not rec then return end
		local txt = promptTextFor(rec)
		if txt ~= "" then
			self.queueResponse(txt, rec.AccountId, rec.Platform)
		end
	end

	local function rawInputOf(request)
		local raw = trim(tostring((request and request.SanitizedInput) or ""))
		if raw == "" then
			local a = (request and request.Args) or {}
			raw = trim(tostring(a.Input or a.CommandInput or a.message or ""))
		end
		return raw
	end

	-- Parse "!ball <dir>" (separator required so "!ballqueue" is never eaten).
	local function parseBallCommand(raw)
		local lower = toLower(raw)
		if lower:sub(1, 5) == "!ball" then
			local rest = raw:sub(6)
			if rest == "" then
				return true, ""
			elseif rest:match("^%s+") then
				return true, trim(rest)
			end
		end
		return false, raw
	end

	-- Parse "!fav <pokemon>" or "!favorite <pokemon>" (separator required so casual chat
	-- like "hi", "lol", "gg" can never burn a paid Money Gun via fuzzy Levenshtein matching).
	local function parseFavCommand(raw)
		local lower = toLower(raw)
		if lower:sub(1, 9) == "!favorite" then
			local rest = raw:sub(10)
			if rest == "" then
				return true, ""
			elseif rest:match("^%s+") then
				return true, trim(rest)
			end
		elseif lower:sub(1, 4) == "!fav" then
			local rest = raw:sub(5)
			if rest == "" then
				return true, ""
			elseif rest:match("^%s+") then
				return true, trim(rest)
			end
		end
		return false, raw
	end

	-- Current favourite slots. Returns a map of pokemonID -> slotIndex.
	local function favoriteIds()
		local ids = {}
		local buttons = StreamerScreen and StreamerScreen.Buttons or nil
		if not buttons then return ids end
		for i = 1, 3 do
			local btn = buttons["PokemonFavorite" .. i]
			if btn and btn.pokemonID then
				ids[tonumber(btn.pokemonID) or 0] = i
			end
		end
		return ids
	end

	local function requiresArgument(eventKey)
		if not eventKey then return false end
		local key = tostring(eventKey):lower()
		local forcePending = {
			["cr_pickballonce"] = true, ["cr_pickballuntilout"] = true,
			["cr_changefavorite"] = true, ["cr_changefavoriteone"] = true,
			["cr_changefavoritetwo"] = true, ["cr_changefavoritethree"] = true,
		}
		return forcePending[key] == true
	end

	self.settingsKey = "TikTokConnect"
	self.Settings = {
		["GiftMapping"] = { values = { "Game Controller:CR_PickBallOnce,Boxing Gloves:CR_PickBallUntilOut,Money Gun:CR_ChangeFavorite" } },
		["PendingTimeout"] = { values = { "60" } },
		["ShowStatusIcon"] = { values = { "true" } },
		["VerboseLogs"] = { values = { "false" } },
		["OverlayMenuPath"] = { values = { "" } },
	}

	function self.getParsedMappings()
		local list = {}
		local mappingStr = self.Settings.GiftMapping:get() or ""
		for pair in string.gmatch(mappingStr, "([^,\n]+)") do
			local k, v = string.match(pair, "([^:]+):([^:]+)")
			if k and v then
				table.insert(list, { gift = trim(k), reward = trim(v) })
			end
		end
		return list
	end

	function self.getMappedReward(giftName)
		local target = toLower(trim(giftName))
		for _, m in ipairs(self.getParsedMappings()) do
			if toLower(m.gift) == target then return m.reward end
		end
		return nil
	end

	-- Export live GiftMapping + PendingTimeout to the OBS HTML overlay (menu-data.js)
	-- when OverlayMenuPath is configured. Preserves existing showSeconds/waitSeconds if present.
	function self.syncOverlayMenu(customPath)
		local targetPath = trim(customPath or (self.Settings.OverlayMenuPath and self.Settings.OverlayMenuPath:get()) or "")
		if targetPath == "" then return false end

		local showSec, waitSec = 15, 45
		local rf = io.open(targetPath, "r")
		if rf then
			local existing = rf:read("*a") or ""
			rf:close()
			local s = tonumber(existing:match('"showSeconds"%s*:%s*(%d+%.?%d*)'))
			local w = tonumber(existing:match('"waitSeconds"%s*:%s*(%d+%.?%d*)'))
			if s and s > 0 then showSec = s end
			if w and w > 0 then waitSec = w end
		end

		local function esc(s)
			s = tostring(s or "")
			s = s:gsub("\\", "\\\\"):gsub('"', '\\"'):gsub("\r", ""):gsub("\n", "\\n")
			return '"' .. s .. '"'
		end

		local mappings = self.getParsedMappings()
		local itemLines = {}
		for _, m in ipairs(mappings) do
			table.insert(itemLines, string.format('    { "gift": %s, "rewardKey": %s }', esc(m.gift), esc(m.reward)))
		end
		table.insert(itemLines, '    { "gift": "Any Gift / Ko-fi", "rewardKey": "CR_PokemonCryAlert" }')

		local payload = table.concat({
			"// Auto-synced by TikTokConnect.lua v" .. tostring(self.version),
			"window.TIKTOK_GIFT_MENU = {",
			'  "title": "TikTok Gift Rewards",',
			'  "subtitle": "Send a gift, then type the command in chat!",',
			string.format('  "timeoutSeconds": %d,', tonumber(self.Settings.PendingTimeout and self.Settings.PendingTimeout:get()) or 60),
			'  "imageBase": "../TTGifts/gifts/",',
			string.format('  "timing": { "showSeconds": %g, "waitSeconds": %g, "staggerMs": 140 },', showSec, waitSec),
			string.format('  "updatedAt": %s,', esc(os.date("!%Y-%m-%dT%H:%M:%SZ"))),
			'  "items": [',
			table.concat(itemLines, ",\n"),
			"  ]",
			"};",
			"",
		}, "\n")

		local tmpPath = targetPath .. ".tmp"
		local f = io.open(tmpPath, "w")
		if f then
			f:write(payload)
			f:close()
			os.remove(targetPath)
			if os.rename(tmpPath, targetPath) then
				log("DBG", "Synced OBS gift menu (%d gift(s)) -> %s", #mappings, targetPath)
				return true
			end
		end
		local direct = io.open(targetPath, "w")
		if not direct then
			log("WARN", "Could not write OBS overlay menu file: %s", targetPath)
			return false
		end
		direct:write(payload)
		direct:close()
		log("DBG", "Synced OBS gift menu (%d gift(s)) -> %s", #mappings, targetPath)
		return true
	end

	for key, setting in pairs(self.Settings) do
		setting.key = tostring(key)
		setting.load = function(this)
			local loadedValue = TrackerAPI.getExtensionSetting(self.settingsKey, this.key)
			if loadedValue ~= nil then
				if key == "GiftMapping" or key == "OverlayMenuPath" then
					this.values = { tostring(loadedValue) }
				elseif key == "ShowStatusIcon" or key == "VerboseLogs" then
					this.values = { tostring(loadedValue):lower() == "true" and "true" or "false" }
				else
					this.values = Utils.split(tostring(loadedValue), ",", true)
				end
			end
			return this.values
		end
		setting.save = function(this)
			if this.values ~= nil then
				local savedValue = table.concat(this.values, ",") or ""
				if key == "ShowStatusIcon" or key == "VerboseLogs" then
					savedValue = savedValue:lower() == "true" and "true" or "false"
				end
				TrackerAPI.saveExtensionSetting(self.settingsKey, this.key, tostring(savedValue))
			end
		end
		setting.get = function(this)
			if this.values ~= nil and #this.values > 0 then return tostring(table.concat(this.values, ","))
			else return "" end
		end
	end

	function self.getAvailableRewards()
		local rewards = {}
		local rewardType = EventHandler and EventHandler.EventTypes and EventHandler.EventTypes.Reward
		for key, event in pairs(EventHandler.Events or {}) do
			if event and not event.Exclude and event.Type == rewardType then
				table.insert(rewards, key)
			end
		end
		table.sort(rewards)
		return rewards
	end

	local function markProcessedGuid(guid)
		if not guid or guid == "" then return end
		local g = tostring(guid)
		if not _G.TikTokProcessedGUIDs[g] then
			self.processedDirty = true
		end
		_G.TikTokProcessedGUIDs[g] = os.time()
	end

	-- Live count snapshot used by StreamerScreen badge, DashboardScreen, and TT.status().
	function self.getQueueStats()
		local active, waiting, timedOut = 0, 0, 0
		for _, data in pairs(_G.TikTokPendingRewards) do
			if data.isTimedOut then
				timedOut = timedOut + 1
			elseif data.Active then
				active = active + 1
			else
				waiting = waiting + 1
			end
		end
		local ballQueue = 0
		local bq = EventHandler and EventHandler.Queues and EventHandler.Queues.BallRedeems and EventHandler.Queues.BallRedeems.Requests
		if type(bq) == "table" then
			for _ in pairs(bq) do ballQueue = ballQueue + 1 end
		end
		local owed = 0
		if self.ledger and type(self.ledger.records) == "table" then
			for _, r in ipairs(self.ledger.records) do
				if r.state == "pending" or r.state == "timed_out" or r.state == "late" or r.state == "missing_id" or r.state == "unmapped" then
					owed = owed + 1
				end
			end
		end
		return {
			active = active,
			waiting = waiting,
			timedOut = timedOut,
			totalPending = active + waiting + timedOut,
			ballQueue = ballQueue,
			owed = owed,
		}
	end

	local function getBridgeStateInfo()
		if Network and Network.CurrentConnection and Network.ConnectionState then
			local st = Network.CurrentConnection.State
			if st == Network.ConnectionState.Established then
				return "Connected", "Positive text"
			elseif st == Network.ConnectionState.Listen then
				return "Listening...", "Intermediate text"
			end
			return "Offline", "Negative text"
		end
		local folder = (Network and Network.Options and Network.Options["DataFolder"]) or ""
		if folder ~= "" and FileManager and FileManager.fileExists and FileManager.fileExists(folder .. (FileManager.slash or "/") .. (Network.TEXT_INBOUND_FILE or "Tracker-Requests.json")) then
			return "Ready", "Positive text"
		end
		return "No Path", "Negative text"
	end

	-- --- PAID REWARD LEDGER ------------------------------------------------
	local LEDGER_FILE = "TikTokLedger.json"
	local LEDGER_VERSION = 1
	local LEDGER_STALE_SECONDS = 24 * 3600
	local LEDGER_DROP_SECONDS = 7 * 86400
	local LEDGER_PROCESSED_CAP = 400

	local function ledgerPath()
		local folder = tostring((Network and Network.Options and Network.Options["DataFolder"]) or "")
		if folder == "" then return nil end
		return folder .. (FileManager.slash or "/") .. LEDGER_FILE
	end

	local function isOwedState(state)
		return state == "pending"
			or state == "timed_out"
			or state == "late"
			or state == "missing_id"
			or state == "unmapped"
	end

	function self.ledgerSave()
		if not self.ledger or self.suppressLedger then return end
		local path = ledgerPath()
		if not path or not FileManager.JsonLibrary then return end
		local ok, out = pcall(function() return FileManager.JsonLibrary.encode(self.ledger) end)
		if not ok or not out then
			log("ERR", "Ledger encode failed; not written")
			return
		end
		local tmp = path .. ".tmp"
		local fh = io.open(tmp, "w")
		if fh then
			fh:write(out)
			fh:close()
			os.remove(path)
			local renamed = os.rename(tmp, path)
			if renamed then return end
			os.remove(tmp)
		end
		local fh2 = io.open(path, "w")
		if not fh2 then
			log("ERR", "Ledger write failed: %s", path)
			return
		end
		fh2:write(out)
		fh2:close()
	end

	function self.ledgerPut(fields)
		if not self.ledger or self.suppressLedger or not fields or not fields.guid then return end
		local guid = tostring(fields.guid)
		local rec
		for _, r in ipairs(self.ledger.records) do
			if r.guid == guid then rec = r break end
		end
		if rec and fields.state and rec.state == fields.state and fields.trackerGuid == nil then return end
		if not rec then
			rec = { guid = guid, created = os.time() }
			table.insert(self.ledger.records, rec)
		end
		for k, v in pairs(fields) do
			if k ~= "guid" and v ~= nil then rec[k] = v end
		end
		rec.updated = os.time()
		self.ledger.updated = rec.updated
		self.ledgerSave()
	end

	-- Persist the 400 MOST RECENT processed GUIDs (newest-first, never freezing once
	-- 400 accumulate) and only write to disk when new GUIDs were actually added.
	function self.ledgerFlushProcessed(force)
		if not self.ledger or self.suppressLedger then return end
		if not force and not self.processedDirty then return end
		local byGuid = {}
		local existing = self.ledger.processed or {}
		local nExisting = #existing
		for idx, g in ipairs(existing) do
			if type(g) == "string" then
				byGuid[g] = nExisting - idx + 1
			end
		end
		for k, ts in pairs(_G.TikTokProcessedGUIDs or {}) do
			if type(k) == "string" then
				local stamp = type(ts) == "number" and ts or os.time()
				if not byGuid[k] or stamp > byGuid[k] then
					byGuid[k] = stamp
				end
			end
		end
		local items = {}
		for g, stamp in pairs(byGuid) do
			table.insert(items, { g = g, ts = stamp })
		end
		table.sort(items, function(a, b)
			if a.ts ~= b.ts then return a.ts > b.ts end
			return a.g < b.g
		end)
		local keys = {}
		for i = 1, math.min(#items, LEDGER_PROCESSED_CAP) do
			keys[i] = items[i].g
		end
		self.ledger.processed = keys
		self.processedDirty = false
		self.ledgerSave()
	end

	local function ledgerAgeText(secs)
		secs = tonumber(secs) or 0
		if secs < 60 then return string.format("%ds", math.floor(secs)) end
		if secs < 3600 then return string.format("%dm", math.floor(secs / 60)) end
		if secs < 86400 then return string.format("%dh", math.floor(secs / 3600)) end
		return string.format("%dd", math.floor(secs / 86400))
	end

	function self.ledgerTrim()
		if not self.ledger then return end
		local live, terminal = {}, {}
		for _, r in ipairs(self.ledger.records) do
			if isOwedState(r.state) then
				table.insert(live, r)
			else
				table.insert(terminal, r)
			end
		end
		table.sort(terminal, function(a, b) return (tonumber(a.updated) or 0) > (tonumber(b.updated) or 0) end)
		local kept = {}
		for _, r in ipairs(live) do table.insert(kept, r) end
		for i = 1, math.min(#terminal, 200) do table.insert(kept, terminal[i]) end
		self.ledger.records = kept
	end

	function self.ledgerReconcile()
		if not self.ledger then return end
		local now = os.time()
		local owed, stale, reclassified, dropped = {}, {}, 0, 0
		local kept = {}
		for _, r in ipairs(self.ledger.records) do
			local age = now - (tonumber(r.created) or now)
			local live = isOwedState(r.state)
			if live and age > LEDGER_STALE_SECONDS then
				r.state = "stale"
				r.updated = now
				live = false
				reclassified = reclassified + 1
			end

			if r.state == "stale" and age > LEDGER_DROP_SECONDS then
				dropped = dropped + 1
			else
				table.insert(kept, r)
				local label = string.format("%s/%s (%s)",
					tostring(r.username or "?"), tostring(r.gift or "?"), ledgerAgeText(age))
				if live then
					if r.state ~= "pending" then label = label .. " [" .. tostring(r.state) .. "]" end
					table.insert(owed, label)
				elseif r.state == "stale" then
					table.insert(stale, label)
				end
			end
		end
		self.ledger.records = kept
		self.ledgerTrim()
		if reclassified > 0 or dropped > 0 then self.ledgerSave() end
		if dropped > 0 then
			log("LEDGER", "Dropped %d stale record(s) >%dd old.", dropped, math.floor(LEDGER_DROP_SECONDS / 86400))
		end
		if #owed > 0 then
			log("LEDGER", "%d OWED this session: %s", #owed, table.concat(owed, ", "))
		end
		if #stale > 0 then
			log("DBG", "%d stale record(s) from prior sessions (not owed): %s", #stale, table.concat(stale, ", "))
		end
	end

	function self.ledgerRestore()
		self.ledger = {
			version = LEDGER_VERSION,
			session = os.time(),
			updated = os.time(),
			records = {},
			processed = {},
		}
		local path = ledgerPath()
		if not path or not FileManager.JsonLibrary then return end
		local fh = io.open(path, "r")
		if not fh then return end
		local raw = fh:read("*a") or ""
		fh:close()
		if raw == "" then return end
		local ok, data = pcall(function() return FileManager.JsonLibrary.decode(raw) end)
		if not ok or type(data) ~= "table" then
			log("WARN", "Ledger unreadable; starting a new ledger")
			return
		end
		self.ledger.records = type(data.records) == "table" and data.records or {}
		self.ledger.processed = type(data.processed) == "table" and data.processed or {}
		local nProc = #self.ledger.processed
		for idx, g in ipairs(self.ledger.processed) do
			if type(g) == "string" and not _G.TikTokProcessedGUIDs[g] then
				_G.TikTokProcessedGUIDs[g] = nProc - idx + 1
			end
		end
		self.ledgerReconcile()
		local now = os.time()
		for _, r in ipairs(self.ledger.records) do
			if (r.state == "pending" or r.state == "timed_out") and r.guid and r.account and r.account ~= "" and r.key and r.key ~= "" then
				local _, existing = findPendingByGuid(r.guid)
				if not existing then
					local plat = normalizePlatform(r.platform or "TikTok")
					local owner = ownerKey(plat, r.account)
					local _, liveRec = activeRecord(owner)
					_G.TikTokSeq = (_G.TikTokSeq or 0) + 1
					local qKey = tostring(r.account) .. "|" .. tostring(r.guid)
					local timedOut = (r.state == "timed_out")
					_G.TikTokPendingRewards[qKey] = {
						Key = r.key,
						GiftName = tostring(r.gift or ""),
						Timestamp = tonumber(r.updated) or now,
						GUID = tostring(r.guid),
						Username = sanitizeName(r.username or r.account),
						AccountId = tostring(r.account),
						Platform = plat,
						OwnerKey = owner,
						Seq = _G.TikTokSeq,
						Active = (not timedOut) and (liveRec == nil),
						isTimedOut = timedOut,
					}
				end
			end
		end
	end

	self.ledgerRestore()

	-- Single outbound path for async / out-of-band messages (timeouts, promoted gifts,
	-- stale/unmapped warnings, manual submit). Emits StatusCode = 200 on Tracker-Responses.json.
	function self.queueResponse(messageText, userId, platform)
		if self.suppressChat then
			log("SIM", "(chat muted) %s", tostring(messageText))
			return
		end
		local msg = sanitizeChatReply(messageText)
		if msg == "" then return end
		local plat = normalizePlatform(platform or "TikTok")
		self.replySeq = (self.replySeq or 0) + 1
		if RequestHandler and RequestHandler.addUpdateResponse and RequestHandler.IResponse then
			local okCode = (RequestHandler.StatusCodes and RequestHandler.StatusCodes.SUCCESS) or 200
			RequestHandler.addUpdateResponse(RequestHandler.IResponse:new({
				GUID = string.format("EXT-REPLY-%d-%d", os.time(), self.replySeq),
				EventKey = "CR_TikTokReply",
				StatusCode = okCode,
				Platform = plat,
				Message = msg,
				UserId = tostring(userId or ""),
			}))
		end
	end

	-- Forward a viewer's unrelated !command (e.g. !pokemon, !ballqueue) without
	-- calling processAllRequests() re-entrantly.
	local function forwardTrackerCommand(guid, request, raw)
		if raw:sub(1, 1) ~= "!" then return false end
		local command = raw:match("^(!%S+)")
		if not command then return false end
		local commandInput = trim(raw:gsub("^!%S+", "", 1))
		local commandEvents = EventHandler.getEventsForCommand(command)
		if not commandEvents or #commandEvents == 0 then return false end
		if RequestHandler and RequestHandler.addUpdateRequest and RequestHandler.IRequest then
			local plat = normalizePlatform(request.Platform or "TikTok")
			for _, ev in ipairs(commandEvents) do
				local req = RequestHandler.IRequest:new({
					GUID = string.format("TT-CMD-%s-%s", guid, tostring(ev.Key or "UNKNOWN")),
					EventKey = tostring(ev.Key or ""),
					Username = displayName(request),
					Platform = plat,
					Args = { Input = tostring(commandInput), IsTikTok = true }
				})
				if RequestHandler.sanitizeInput then RequestHandler.sanitizeInput(req) end
				RequestHandler.addUpdateRequest(req)
			end
			log("DBG", "Forwarded %s from %s", command, displayName(request))
		end
		return true
	end

	-- --- EVENT HANDLERS ---
	self.tikTokGiftEvent = EventHandler.IEvent:new({
		Key = "CR_TikTokGift",
		Type = EventHandler.EventTypes.Tracker,
		Exclude = true,
		Name = "[EXT] TikTok Gift Handler",
		IsEnabled = true,
		Process = function(this, request)
			local guid = tostring(request.GUID or ("GIFT-" .. os.time()))
			if _G.TikTokProcessedGUIDs[guid] then return true end

			local platLower = tostring(request.Platform or ""):lower()
			local isTikTok = (platLower == "tiktok") or ((request.Args or {}).IsTikTok == true)
			if not isTikTok then return false end

			local plat = normalizePlatform(request.Platform or "TikTok")
			local giftName = tostring((request.Args or {}).GiftName or "")
			local pid = accountId(request)
			local who = displayName(request)

			local now = os.time()
			local timeout = getPendingTimeoutSeconds()
			if request.CreatedAt and (now - request.CreatedAt > timeout) then
				markProcessedGuid(guid)
				local lateName = giftName ~= "" and giftName or "gift"
				self.ledgerPut({ guid = guid, account = pid or "", username = who, platform = plat, gift = lateName, key = "", state = "late" })
				if pid and pid ~= "" then
					self.queueResponse(string.format("@%s: your %s arrived after the window closed, so nothing was applied - Blu3Hrt has been told, please do not re-gift.", who, lateName), pid, plat)
				end
				log("LATE", "%s -> %s arrived >%ss late (recorded as owed)", who, lateName, tostring(timeout))
				return true
			end

			local rewardKey = self.getMappedReward(giftName)
			if not rewardKey or rewardKey == "" then
				markProcessedGuid(guid)
				self.ledgerPut({ guid = guid, account = pid or "", username = who, platform = plat, gift = giftName, key = "", state = "unmapped" })
				if pid and pid ~= "" then
					self.queueResponse(string.format("@%s: I received %s but it is not mapped to a reward yet - Blu3Hrt has been told, please do not re-gift.", who, giftName), pid, plat)
				end
				log("WARN", "Unmapped gift '%s' from %s (recorded as owed)", giftName, who)
				return true
			end

			if not pid then
				markProcessedGuid(guid)
				self.ledgerPut({ guid = guid, account = "", username = who, platform = plat, gift = giftName, key = rewardKey, state = "missing_id" })
				log("WARN", "%s sent %s without accountId (recorded as owed)", who, giftName)
				return true
			end

			local owner = ownerKey(plat, pid)
			if requiresArgument(rewardKey) then
				local _, liveRec = activeRecord(owner)
				_G.TikTokSeq = (_G.TikTokSeq or 0) + 1
				local baseKey = tostring(pid)
				if _G.TikTokPendingRewards[baseKey] ~= nil and not liveRec then baseKey = baseKey .. "|" .. guid end
				local queueKey = liveRec and (tostring(pid) .. "|" .. guid) or baseKey
				_G.TikTokPendingRewards[queueKey] = {
					Key = rewardKey,
					GiftName = giftName,
					Timestamp = liveRec and 0 or now,
					GUID = guid,
					Username = who,
					AccountId = pid,
					Platform = plat,
					OwnerKey = owner,
					Seq = _G.TikTokSeq,
					Active = (liveRec == nil),
					isTimedOut = false,
				}
				markProcessedGuid(guid)
				log("GIFT", "%s -> %s (%s) [%s]", who, giftName, shortRewardLabel(rewardKey), liveRec and "QUEUED" or "ACTIVE")
				self.ledgerPut({ guid = guid, account = pid, username = who, platform = plat, gift = giftName, key = rewardKey, state = "pending" })
				return true
			end

			markProcessedGuid(guid)
			log("GIFT", "%s -> %s -> immediate %s", who, giftName, shortRewardLabel(rewardKey))
			if RequestHandler and RequestHandler.addUpdateRequest and RequestHandler.IRequest then
				local req = RequestHandler.IRequest:new({
					GUID = "TT-IMM-" .. guid,
					EventKey = rewardKey,
					Username = who,
					Platform = plat,
					Args = request.Args or {},
				})
				if RequestHandler.sanitizeInput then RequestHandler.sanitizeInput(req) end
				RequestHandler.addUpdateRequest(req)
			else
				EventHandler.triggerEvent(rewardKey, "")
			end
			return true
		end,
		Fulfill = function(this, request)
			local guid = tostring((request and request.GUID) or "")
			local _, pending = findPendingByGuid(guid)
			if not pending then return "" end
			if _G.TikTokPromptedGUIDs[guid] then return "" end
			_G.TikTokPromptedGUIDs[guid] = os.time()
			if not pending.Active then
				local waiting = string.format("@%s: %s is logged and waiting behind the gift you are choosing for now.", pending.Username, pending.GiftName)
				return { Message = sanitizeChatReply(waiting) }
			end
			return { Message = sanitizeChatReply(promptTextFor(pending)) }
		end,
	})

	self.tikTokChatEvent = EventHandler.IEvent:new({
		Key = "CR_TikTokChat",
		Type = EventHandler.EventTypes.Tracker,
		Exclude = true,
		Name = "[EXT] TikTok Chat Handler",
		IsEnabled = true,
		Process = function(this, request)
			local guid = tostring((request and request.GUID) or ("CHAT-" .. os.time()))
			if _G.TikTokProcessedGUIDs[guid] then return true end

			local pid = accountId(request)
			local raw = rawInputOf(request)
			if not pid then
				markProcessedGuid(guid)
				return true
			end

			local plat = normalizePlatform(request.Platform or "TikTok")
			local owner = ownerKey(plat, pid)
			local _, pending = findPending(owner)
			local lowerRaw = toLower(raw)
			local isBallCmd = parseBallCommand(raw)
			local isFavCmd = parseFavCommand(raw)

			if not pending and (lowerRaw == "!refresh" or isBallCmd or isFavCmd) then
				_, pending = activateNext(owner)
			end

			if pending then
				if lowerRaw == "!refresh" or isBallCmd or isFavCmd then
					return true
				end
				if raw:sub(1, 1) == "!" then
					markProcessedGuid(guid)
					forwardTrackerCommand(guid, request, raw)
					return true
				end
				markProcessedGuid(guid)
				return true
			end

			markProcessedGuid(guid)
			if raw:sub(1, 1) == "!" then
				forwardTrackerCommand(guid, request, raw)
			end
			return true
		end,
		Fulfill = function(this, request)
			local guid = tostring((request and request.GUID) or "")
			local manualEntry = guid:sub(1, 7) == "MANUAL-"
			if not manualEntry and _G.TikTokProcessedGUIDs[guid] then return "" end

			local realKey, pending = nil, nil
			if request and request.TargetGUID then
				realKey, pending = findPendingByGuid(request.TargetGUID)
			end
			if not pending then
				local pid = accountId(request)
				if pid then
					local owner = ownerKey(request.Platform or "TikTok", pid)
					realKey, pending = findPending(owner)
					if not pending then
						realKey, pending = activateNext(owner)
						if pending then
							log("DBG", "Activated queued %s for %s", tostring(pending.GiftName), tostring(pending.Username))
						end
					end
				end
			end
			if not pending then return "" end

			local who = pending.Username
			local plat = pending.Platform or normalizePlatform(request.Platform or "TikTok")
			local raw = rawInputOf(request)
			local lowerRaw = toLower(raw)

			if lowerRaw == "!refresh" then
				pending.Timestamp = os.time()
				pending.isTimedOut = false
				pending.Active = true
				self.ledgerPut({ guid = pending.GUID, account = pending.AccountId, username = who, platform = plat, gift = pending.GiftName, key = pending.Key, state = "pending" })
				markProcessedGuid(guid)
				local timeout = getPendingTimeoutSeconds()
				log("TIME", "%s restarted timer (%ss) for %s", who, tostring(timeout), pending.GiftName)
				return { Message = sanitizeChatReply(string.format("@%s: timer restarted, %ss left.", who, tostring(timeout))) }
			end

			if raw == "" then
				markProcessedGuid(guid)
				return { Message = sanitizeChatReply(string.format("@%s: I didn't catch a choice. Type it in chat while the timer runs, or '!refresh'.", who)) }
			end

			local input = ""
			local isFavorite = tostring(pending.Key or ""):lower():find("favorite") ~= nil

			if isFavorite then
				local isFavCmd, favArg = parseFavCommand(raw)
				if not manualEntry and not isFavCmd then
					markProcessedGuid(guid)
					return ""
				end
				input = favArg
				if input == "" then
					markProcessedGuid(guid)
					return { Message = sanitizeChatReply(string.format("@%s: type !fav <Pokemon> in chat.", who)) }
				end
				local pokemonID = DataHelper.findPokemonId(input)
				if not (PokemonData and PokemonData.isValid(pokemonID)) then
					markProcessedGuid(guid)
					return { Message = sanitizeChatReply(string.format("@%s: I couldn't find a Pokemon called '%s'. Type !fav <Pokemon name>.", who, safeEcho(input))) }
				end
				local taken = favoriteIds()
				if taken[pokemonID] then
					markProcessedGuid(guid)
					return { Message = sanitizeChatReply(string.format("@%s: %s is already favourite #%s. Choose another Pokemon - no extra gift needed.", who, tostring(PokemonData.Pokemon[pokemonID].name), tostring(taken[pokemonID]))) }
				end
				local slot = explicitFavoriteSlot(pending.Key) or math.random(3)
				local slotWords = { "One", "Two", "Three" }
				pending.Key = "CR_ChangeFavorite" .. slotWords[slot]
				input = tostring(PokemonData.Pokemon[pokemonID].name)
				log("FAV", "%s -> Slot #%s = %s%s", who, tostring(slot), input, manualEntry and " (manual)" or "")
			else
				local isBallCmd, ballArg = parseBallCommand(raw)
				if not manualEntry and not isBallCmd then
					markProcessedGuid(guid)
					return ""
				end
				local words = {
					left = "Left", mid = "Mid", middle = "Mid", right = "Right",
					random = "Random", rand = "Random", r = "Random", l = "Left", m = "Mid",
				}
				local mapped = words[toLower(ballArg)]
				if not mapped then
					markProcessedGuid(guid)
					return { Message = sanitizeChatReply(string.format("@%s: type !ball left, !ball mid, !ball right or !ball random in chat.", who)) }
				end
				input = mapped
			end

			local event = EventHandler.Events[pending.Key]
			local applied = false
			local handedOff = false
			local resultMessage = nil
			local trackerGuid = nil

			if event and RequestHandler and RequestHandler.IRequest then
				if not event.IsEnabled then
					log("WARN", "%s is disabled in Stream Connect; keeping %s's %s pending", tostring(pending.Key), who, tostring(pending.GiftName))
					markProcessedGuid(guid)
					return { Message = sanitizeChatReply(string.format("@%s: that can't be applied right now. Your %s is still logged for Blu3Hrt.", who, pending.GiftName)) }
				end

				trackerGuid = "FULFILL-" .. tostring(os.time()) .. "-" .. tostring(math.random(100000))
				local req = RequestHandler.IRequest:new({
					GUID = trackerGuid,
					EventKey = pending.Key,
					Username = who,
					Platform = plat,
					Args = { Input = input, RewardName = pending.GiftName, IsTikTok = true },
				})
				if RequestHandler.sanitizeInput then RequestHandler.sanitizeInput(req) end

				local function queuedInTracker(r)
					if not r then return false end
					for _, q in pairs(EventHandler.Queues or {}) do
						if type(q) == "table" and type(q.Requests) == "table" and q.Requests[r.GUID] then
							return true
						end
					end
					return false
				end

				local readyNow = true
				if event.Process then readyNow = event:Process(req) end
				local queued = (not readyNow) and queuedInTracker(req)
				if queued then
					req.SentResponse = true
					if RequestHandler.addUpdateRequest then RequestHandler.addUpdateRequest(req) end
					if RequestHandler.saveRequestsData then RequestHandler.saveRequestsData() end
					applied = true
					handedOff = true
					log("BALL", "%s -> %s (%s) queued for run%s", who, input, shortRewardLabel(pending.Key), manualEntry and " (manual)" or "")
					resultMessage = string.format("@%s: choice received - %s is queued for your run. No deadline on it now; it applies when the run takes it.", who, input)
				elseif readyNow and event.Fulfill then
					local res = event:Fulfill(req)
					applied = true
					if type(res) == "table" and res.Message then
						resultMessage = res.Message
					elseif type(res) == "string" and res ~= "" then
						resultMessage = res
					end
				end
			else
				EventHandler.triggerEvent(pending.Key, input)
				applied = true
			end

			if not applied then
				markProcessedGuid(guid)
				return { Message = sanitizeChatReply(string.format("@%s: that can't be applied right now. Your %s is still logged for Blu3Hrt.", who, pending.GiftName)) }
			end

			pending.TrackerGUID = trackerGuid
			self.ledgerPut({
				guid = pending.GUID,
				account = pending.AccountId,
				username = who,
				platform = plat,
				gift = pending.GiftName,
				key = pending.Key,
				trackerGuid = trackerGuid,
				state = handedOff and "handed_off" or "applied",
			})
			if realKey ~= nil then
				_G.TikTokPendingRewards[realKey] = nil
			end
			for k, v in pairs(_G.TikTokPendingRewards) do
				if v == pending then _G.TikTokPendingRewards[k] = nil end
			end
			markProcessedGuid(guid)

			if isFavorite then
				if StreamerScreen and StreamerScreen.initialize then StreamerScreen.initialize() end
				Program.redraw(true)
			end

			local _, nextRec = activateNext(recOwner(pending))
			if nextRec then promptFor(nextRec) end

			local txt = sanitizeChatReply(resultMessage or string.format("@%s: done - %s.", who, input))
			return { Message = txt }
		end,
	})

	-- --- MANUAL / CONSOLE RESOLUTION HELPERS ---
	function self.submitManual(data, val)
		if not data then return false end
		local text = trim(tostring(val or ""))
		if text == "" then return false end
		local stillPending = false
		for _, v in pairs(_G.TikTokPendingRewards) do
			if v == data then stillPending = true break end
		end
		if not stillPending then return false end

		local submitGuid = "MANUAL-" .. tostring(os.time()) .. "-" .. tostring(math.random(10000))
		local res = self.tikTokChatEvent:Fulfill({
			TargetGUID = data.GUID,
			Username = tostring(data.Username or ""),
			Platform = data.Platform or "TikTok",
			SanitizedInput = text,
			GUID = submitGuid,
			Args = {
				UserId = tostring(data.AccountId or ""),
				DisplayName = tostring(data.Username or ""),
				IsTikTok = true,
			},
		})
		if type(res) == "table" and res.Message and res.Message ~= "" then
			self.queueResponse(res.Message, data.AccountId, data.Platform)
		end
		return true
	end

	local function purgePersistedRequest(rec)
		if not (rec and RequestHandler and RequestHandler.Requests and RequestHandler.removeRequest) then return 0 end
		local target = rec.TrackerGUID
		if not target or target == "" then return 0 end
		if RequestHandler.Requests[target] then
			RequestHandler.removeRequest(target)
			if RequestHandler.saveRequestsData then RequestHandler.saveRequestsData() end
			log("CANCEL", "Removed stored request %s for %s / %s", tostring(target), tostring(rec.Username), tostring(rec.GiftName))
			return 1
		end
		return 0
	end

	function self.restartPending(data)
		if not data then return false end
		local stillThere = false
		for _, v in pairs(_G.TikTokPendingRewards) do
			if v == data then stillThere = true break end
		end
		if not stillThere then return false end
		local owner = recOwner(data)
		for _, other in pairs(_G.TikTokPendingRewards) do
			if recOwner(other) == owner then other.Active = false end
		end
		data.Timestamp = os.time()
		data.isTimedOut = false
		data.Active = true
		self.ledgerPut({ guid = data.GUID, account = data.AccountId, username = data.Username, platform = data.Platform, gift = data.GiftName, key = data.Key, state = "pending" })
		promptFor(data)
		log("TIME", "Operator restarted timer for %s (%s)", tostring(data.Username), tostring(data.GiftName))
		return true
	end

	function self.cancelPending(data, userKey)
		if not data then return false end
		self.ledgerPut({ guid = data.GUID, account = data.AccountId, username = data.Username, platform = data.Platform, gift = data.GiftName, key = data.Key, state = "cancelled" })
		purgePersistedRequest(data)
		if userKey ~= nil then _G.TikTokPendingRewards[userKey] = nil end
		for k, v in pairs(_G.TikTokPendingRewards) do
			if v == data then _G.TikTokPendingRewards[k] = nil end
		end
		log("CANCEL", "Cancelled %s's %s (%s)", tostring(data.Username), tostring(data.GiftName), shortRewardLabel(data.Key))
		local _, nextRec = activateNext(recOwner(data))
		if nextRec then promptFor(nextRec) end
		return true
	end

	-- --- NATIVE BIZFORMS POPUP WINDOWS ---
	local function getAllPokemonNames()
		local names = {}
		if PokemonData and type(PokemonData.Pokemon) == "table" then
			for id, mon in pairs(PokemonData.Pokemon) do
				if PokemonData.isValid(id) and mon and mon.name and mon.name ~= "" then
					table.insert(names, tostring(mon.name))
				end
			end
		end
		table.sort(names)
		return names
	end

	function self.openSettingsPopup()
		if not Main.IsOnBizhawk() then return end

		local now = os.clock()
		if self.settingsPopupOpen then return end
		if now < (self.settingsPopupDebounceUntil or 0) then return end
		self.settingsPopupOpen = true
		self.settingsPopupDebounceUntil = now + 0.50

		local function onSettingsClosed()
			self.settingsPopupOpen = false
			self.settingsPopupDebounceUntil = os.clock() + 0.35
			Program.redraw(true)
		end

		local ok, err = pcall(function()
			local form = ExternalUI.BizForms.createForm("TikTok Connect — Settings", 400, 495, nil, nil, onSettingsClosed)
			local y = 10

			form:createLabel("Gift Mapping (one per line — GiftName:RewardKey):", 12, y, 360, 18)
			y = y + 20
			local mappingText = (self.Settings.GiftMapping:get() or ""):gsub(",", "\r\n")
			local tbMap = form:createTextBox(mappingText, 12, y, 360, 96, "", true, true, "Vertical")
			y = y + 104

			form:createLabel("Available Reward Keys:", 12, y, 360, 18)
			y = y + 20
			local rewards = self.getAvailableRewards()
			local preview = (#rewards > 0) and table.concat(rewards, "\r\n") or "<No rewards found>"
			form:createTextBox(preview, 12, y, 360, 62, "", true, true, "Vertical")
			y = y + 70

			form:createLabel("Choice Timeout (sec):", 12, y + 3, 130, 18)
			local tbTimeout = form:createTextBox(tostring(getPendingTimeoutSeconds()), 145, y, 60, 22, "UNSIGNED", false, false)
			y = y + 30

			local cbHud = form:createCheckbox("Show HUD status overlay on Tracker", 12, y, nil, isShowStatusIconEnabled())
			y = y + 24
			local cbVerbose = form:createCheckbox("Verbose Lua console logging (debug)", 12, y, nil, isVerboseLogsEnabled())
			y = y + 32

			form:createLabel("Local Simulation (chat & ledger muted):", 12, y, 360, 18)
			y = y + 22
			form:createButton("Sim Gift #1", 12, y, function()
				local inst = _G.TikTokConnectInstance or self
				local maps = inst.getParsedMappings()
				local gift = (maps[1] and maps[1].gift) or "Money Gun"
				inst.suppressChat = true
				inst.suppressLedger = true
				pcall(function()
					inst.tikTokGiftEvent:Process({
						GUID = "TEST-" .. os.time() .. "-" .. math.random(10000),
						Platform = "TikTok",
						Username = "TestUser",
						Args = { GiftName = gift, IsTikTok = true, UserId = "TEST-USER-1", DisplayName = "TestUser" },
						CreatedAt = os.time(),
					})
				end)
				inst.suppressChat = false
				inst.suppressLedger = false
				Program.redraw(true)
			end, 114, 28)

			form:createButton("Sim !fav", 135, y, function()
				local inst = _G.TikTokConnectInstance or self
				inst.suppressChat = true
				inst.suppressLedger = true
				pcall(function()
					local simReq = {
						GUID = "TEST-CHAT-" .. os.time() .. "-" .. math.random(10000),
						Platform = "TikTok",
						Username = "TestUser",
						SanitizedInput = "!fav Bulbasaur",
						Args = { UserId = "TEST-USER-1", DisplayName = "TestUser", IsTikTok = true },
						CreatedAt = os.time(),
					}
					inst.tikTokChatEvent:Process(simReq)
					inst.tikTokChatEvent:Fulfill(simReq)
				end)
				inst.suppressChat = false
				inst.suppressLedger = false
				Program.redraw(true)
			end, 114, 28)

			form:createButton("Sim !ball left", 258, y, function()
				local inst = _G.TikTokConnectInstance or self
				inst.suppressChat = true
				inst.suppressLedger = true
				pcall(function()
					local simReq = {
						GUID = "TEST-CHAT-" .. os.time() .. "-" .. math.random(10000),
						Platform = "TikTok",
						Username = "TestUser",
						SanitizedInput = "!ball left",
						Args = { UserId = "TEST-USER-1", DisplayName = "TestUser", IsTikTok = true },
						CreatedAt = os.time(),
					}
					inst.tikTokChatEvent:Process(simReq)
					inst.tikTokChatEvent:Fulfill(simReq)
				end)
				inst.suppressChat = false
				inst.suppressLedger = false
				Program.redraw(true)
			end, 114, 28)
			y = y + 40

			form:createButton("Save Settings", 70, y, function()
				local inst = _G.TikTokConnectInstance or self
				local newMap = ExternalUI.BizForms.getText(tbMap) or ""
				newMap = newMap:gsub("\r\n", ","):gsub("\n", ",")
				inst.Settings.GiftMapping.values = { newMap }
				inst.Settings.GiftMapping:save()
				local newTimeout = tostring(math.max(5, tonumber(ExternalUI.BizForms.getText(tbTimeout)) or 60))
				inst.Settings.PendingTimeout.values = { newTimeout }
				inst.Settings.PendingTimeout:save()
				inst.Settings.ShowStatusIcon.values = { ExternalUI.BizForms.isChecked(cbHud) and "true" or "false" }
				inst.Settings.ShowStatusIcon:save()
				inst.Settings.VerboseLogs.values = { ExternalUI.BizForms.isChecked(cbVerbose) and "true" or "false" }
				inst.Settings.VerboseLogs:save()
				inst.syncOverlayMenu()
				log("INIT", "Settings saved (timeout=%ss, maps=%d, hud=%s)", newTimeout, #inst.getParsedMappings(), isShowStatusIconEnabled() and "on" or "off")
				form:destroy()
				onSettingsClosed()
			end, 120, 30)

			form:createButton("Cancel", 205, y, function()
				form:destroy()
				onSettingsClosed()
			end, 120, 30)
		end)

		if not ok then
			onSettingsClosed()
			log("ERR", "Failed to open Settings popup: %s", tostring(err))
		end
	end

	-- Context-aware 1-click Manage Reward popup:
	--   Ball Picks -> 1-click [Left] [Mid] [Right] [Random] buttons
	--   Favorites  -> auto-completing Pokemon dropdown + [Set Favorite]
	function self.openManageRewardWindow(userKey)
		if not Main.IsOnBizhawk() then return end
		local data = _G.TikTokPendingRewards[userKey]
		if not data then return end
		local isFav = tostring(data.Key or ""):lower():find("favorite") ~= nil
		local timeoutSecs = getPendingTimeoutSeconds()
		local statusLine
		if data.isTimedOut then
			statusLine = "TIMED OUT (owed)"
		elseif data.Active then
			local left = math.max(0, timeoutSecs - (os.time() - (tonumber(data.Timestamp) or os.time())))
			statusLine = string.format("Active (%ds left)", left)
		else
			statusLine = "Queued (waiting)"
		end

		local ok, err = pcall(function()
			local form = ExternalUI.BizForms.createForm("Resolve: " .. tostring(data.Username or userKey), 340, 250)
			local y = 10
			form:createLabel("Viewer:  " .. tostring(data.Username or userKey), 12, y, 305, 18)
			y = y + 18
			form:createLabel("Gift:    " .. tostring(data.GiftName or "") .. "  ->  " .. shortRewardLabel(data.Key), 12, y, 305, 18)
			y = y + 18
			form:createLabel("Status:  " .. statusLine, 12, y, 305, 18)
			y = y + 26

			if isFav then
				form:createLabel("Pick Favorite Pokemon (type to filter):", 12, y, 305, 18)
				y = y + 20
				local allMons = getAllPokemonNames()
				local dd = form:createDropdown(allMons, 12, y, 185, 24, allMons[1] or "", true)
				form:createButton("Set Favorite", 206, y - 1, function()
					local chosen = ExternalUI.BizForms.getText(dd)
					if chosen ~= "" then
						local inst = _G.TikTokConnectInstance or self
						inst.submitManual(data, chosen)
						form:destroy()
						Program.redraw(true)
					end
				end, 108, 25)
				y = y + 38
			else
				form:createLabel("Quick Ball Pick (1-click apply):", 12, y, 305, 18)
				y = y + 20
				local choices = {
					{ label = "Left",   val = "left",   x = 12  },
					{ label = "Mid",    val = "mid",    x = 90  },
					{ label = "Right",  val = "right",  x = 168 },
					{ label = "Random", val = "random", x = 246 },
				}
				for _, c in ipairs(choices) do
					local dir = c.val
					form:createButton(c.label, c.x, y, function()
						local inst = _G.TikTokConnectInstance or self
						inst.submitManual(data, dir)
						form:destroy()
						Program.redraw(true)
					end, 70, 28)
				end
				y = y + 38
			end

			form:createButton("Restart Timer", 12, y, function()
				local inst = _G.TikTokConnectInstance or self
				inst.restartPending(data)
				form:destroy()
				Program.redraw(true)
			end, 145, 28)

			form:createButton("Cancel Reward", 169, y, function()
				local inst = _G.TikTokConnectInstance or self
				inst.cancelPending(data, userKey)
				form:destroy()
				Program.redraw(true)
			end, 145, 28)
			y = y + 36

			form:createButton("Close", 110, y, function()
				form:destroy()
			end, 105, 24)
		end)

		if not ok then
			log("ERR", "Failed to open Manage Reward window: %s", tostring(err))
		end
	end

	-- --- INTERACTIVE LUA CONSOLE TOOLKIT (_G.TT) ---
	function self.queueItems()
		local items = {}
		for key, data in pairs(_G.TikTokPendingRewards) do table.insert(items, { key = key, data = data }) end
		table.sort(items, function(a, b) return (a.data.Seq or 0) < (b.data.Seq or 0) end)
		return items
	end

	local function resolveConsoleTarget(indexOrName)
		local items = self.queueItems()
		local idx = tonumber(indexOrName)
		if idx and items[idx] then
			return items[idx].key, items[idx].data
		end
		local needle = toLower(trim(tostring(indexOrName or "")))
		if needle ~= "" then
			for _, it in ipairs(items) do
				if toLower(it.data.Username or "") == needle or toLower(it.key) == needle then
					return it.key, it.data
				end
			end
		end
		return nil, nil
	end

	function self.printConsoleStatus()
		local st = self.getQueueStats()
		local bridgeText = getBridgeStateInfo()
		local maps = self.getParsedMappings()
		local mapParts = {}
		for _, m in ipairs(maps) do
			table.insert(mapParts, m.gift .. "->" .. shortRewardLabel(m.reward))
		end
		print("------------------------------------------------------------")
		print(string.format("[TT] TikTok Connect v%s | Bridge: %s | Timeout: %ds | HUD: %s",
			tostring(self.version), bridgeText, getPendingTimeoutSeconds(), isShowStatusIconEnabled() and "ON" or "OFF"))
		print(string.format("[TT] Queue: %d active, %d waiting, %d timed out | Run BallQueue: %d | Owed: %d",
			st.active, st.waiting, st.timedOut, st.ballQueue, st.owed))
		print("[TT] Maps:  " .. (#mapParts > 0 and table.concat(mapParts, " | ") or "(none)"))
		print("[TT] Cmds:  TT.status()  TT.queue()  TT.ledger()  TT.apply(i, val)  TT.restart(i)  TT.cancel(i)")
		print("------------------------------------------------------------")
	end

	function self.printConsoleQueue()
		local items = self.queueItems()
		local timeoutSecs = getPendingTimeoutSeconds()
		print(string.format("[TT] Pending TikTok Gifts (%d):", #items))
		if #items == 0 then
			print("  (empty)")
		else
			for i, it in ipairs(items) do
				local d = it.data
				local stateStr
				if d.isTimedOut then
					stateStr = "TIMEOUT"
				elseif d.Active then
					local left = math.max(0, timeoutSecs - (os.time() - (tonumber(d.Timestamp) or os.time())))
					stateStr = string.format("ACTIVE %ds", left)
				else
					stateStr = "QUEUED"
				end
				print(string.format("  #%d  %-16s  %-14s  %-11s  [%s]",
					i, truncateUtf8(tostring(d.Username or "?"), 16), truncateUtf8(tostring(d.GiftName or "?"), 14),
					shortRewardLabel(d.Key), stateStr))
			end
		end
		local bq = EventHandler and EventHandler.Queues and EventHandler.Queues.BallRedeems and EventHandler.Queues.BallRedeems.Requests
		if type(bq) == "table" then
			local bList = {}
			for _, r in pairs(bq) do table.insert(bList, r) end
			if #bList > 0 then
				print(string.format("[TT] Active Run BallQueue (%d):", #bList))
				for i, r in ipairs(bList) do
					print(string.format("  #%d  %-16s  %-11s  choice=%s (%s)",
						i, tostring(r.Username or "?"), shortRewardLabel(r.EventKey),
						tostring(r.SanitizedInput or (r.Args and r.Args.Input) or "?"), tostring(r.Platform or "?")))
				end
			end
		end
	end

	function self.printConsoleLedger()
		local recs = (self.ledger and self.ledger.records) or {}
		local now = os.time()
		local owedList, recentList = {}, {}
		for _, r in ipairs(recs) do
			if isOwedState(r.state) then
				table.insert(owedList, r)
			else
				table.insert(recentList, r)
			end
		end
		table.sort(recentList, function(a, b) return (tonumber(a.updated) or 0) > (tonumber(b.updated) or 0) end)
		print(string.format("[TT] Ledger Owed (%d):", #owedList))
		if #owedList == 0 then
			print("  (none)")
		else
			for _, r in ipairs(owedList) do
				print(string.format("  %-10s %-16s %-14s (%s ago)",
					tostring(r.state), tostring(r.username or "?"), tostring(r.gift or "?"),
					ledgerAgeText(now - (tonumber(r.created) or now))))
			end
		end
		local showN = math.min(#recentList, 8)
		if showN > 0 then
			print(string.format("[TT] Recent History (last %d):", showN))
			for i = 1, showN do
				local r = recentList[i]
				print(string.format("  %-10s %-16s %-14s (%s ago)",
					tostring(r.state), tostring(r.username or "?"), tostring(r.gift or "?"),
					ledgerAgeText(now - (tonumber(r.updated) or now))))
			end
		end
	end

	_G.TT = {
		status = function() local inst = _G.TikTokConnectInstance or self; inst.printConsoleStatus() end,
		queue = function() local inst = _G.TikTokConnectInstance or self; inst.printConsoleQueue() end,
		ledger = function() local inst = _G.TikTokConnectInstance or self; inst.printConsoleLedger() end,
		apply = function(idxOrUser, choice)
			local inst = _G.TikTokConnectInstance or self
			local _, data = resolveConsoleTarget(idxOrUser)
			if not data then
				log("WARN", "No pending gift matching '%s'. Run TT.queue() to list items.", tostring(idxOrUser))
				return false
			end
			local ok = inst.submitManual(data, choice)
			if ok then Program.redraw(true) end
			return ok
		end,
		restart = function(idxOrUser)
			local inst = _G.TikTokConnectInstance or self
			local _, data = resolveConsoleTarget(idxOrUser)
			if not data then
				log("WARN", "No pending gift matching '%s'.", tostring(idxOrUser))
				return false
			end
			local ok = inst.restartPending(data)
			if ok then Program.redraw(true) end
			return ok
		end,
		cancel = function(idxOrUser)
			local inst = _G.TikTokConnectInstance or self
			local key, data = resolveConsoleTarget(idxOrUser)
			if not data then
				log("WARN", "No pending gift matching '%s'.", tostring(idxOrUser))
				return false
			end
			local ok = inst.cancelPending(data, key)
			if ok then Program.redraw(true) end
			return ok
		end,
		verbose = function(enabled)
			local inst = _G.TikTokConnectInstance or self
			local flag = (enabled == true)
			inst.Settings.VerboseLogs.values = { flag and "true" or "false" }
			inst.Settings.VerboseLogs:save()
			log("INIT", "Verbose console logs %s", flag and "ENABLED" or "DISABLED")
		end,
		help = function()
			print("[TT] Console commands: TT.status(), TT.queue(), TT.ledger(), TT.apply(1, 'left'|'Pikachu'), TT.restart(1), TT.cancel(1), TT.verbose(true|false)")
		end,
	}

	-- --- NATIVE IN-TRACKER DASHBOARD ---
	local CX = Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN
	local CY = Constants.SCREEN.MARGIN

	local function tabColors(tabName)
		local inst = _G.TikTokConnectInstance or self
		if inst.currentTab == tabName then
			return "Header text", { "Header text", "Upper box background" }
		end
		return "Default text", { "Upper box border", "Upper box background" }
	end

	self.DashboardScreen = {
		Buttons = {
			TabQueue = {
				type = Constants.ButtonTypes.FULL_BORDER,
				getText = function(this)
					local inst = _G.TikTokConnectInstance or self
					local n = inst.getQueueStats().totalPending
					return n > 0 and string.format("Queue(%d)", n) or "Queue"
				end,
				box = { CX + 4, CY + 14, 43, 11 },
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					inst.currentTab = "Queue"
					Program.redraw(true)
				end,
			},
			TabMap = {
				type = Constants.ButtonTypes.FULL_BORDER,
				getText = function(this) return "Map" end,
				box = { CX + 49, CY + 14, 40, 11 },
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					inst.currentTab = "Map"
					Program.redraw(true)
				end,
			},
			TabStatus = {
				type = Constants.ButtonTypes.FULL_BORDER,
				getText = function(this) return "Status" end,
				box = { CX + 91, CY + 14, 43, 11 },
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					inst.currentTab = "Status"
					Program.redraw(true)
				end,
			},
			QueuePrev = {
				type = Constants.ButtonTypes.FULL_BORDER,
				getText = function(this) return "<" end,
				box = { CX + 4, CY + 135, 14, 11 },
				isVisible = function(this)
					local inst = _G.TikTokConnectInstance or self
					if inst.currentTab ~= "Queue" then return false end
					local _, _, totalPages = inst.queuePageItems(inst.queuePage)
					return totalPages > 1
				end,
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					inst.queuePage = math.max(1, (inst.queuePage or 1) - 1)
					Program.redraw(true)
				end,
			},
			QueueNext = {
				type = Constants.ButtonTypes.FULL_BORDER,
				getText = function(this) return ">" end,
				box = { CX + 46, CY + 135, 14, 11 },
				isVisible = function(this)
					local inst = _G.TikTokConnectInstance or self
					if inst.currentTab ~= "Queue" then return false end
					local _, _, totalPages = inst.queuePageItems(inst.queuePage)
					return totalPages > 1
				end,
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					inst.queuePage = (inst.queuePage or 1) + 1
					Program.redraw(true)
				end,
			},
			BtnEditConfig = {
				type = Constants.ButtonTypes.FULL_BORDER,
				getText = function(this) return "Edit Config" end,
				box = { CX + 4, CY + 135, 56, 11 },
				isVisible = function(this)
					local inst = _G.TikTokConnectInstance or self
					return inst.currentTab == "Map"
				end,
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					inst.openSettingsPopup()
				end,
			},
			ToggleHud = {
				type = Constants.ButtonTypes.CHECKBOX,
				getText = function(this) return "Show HUD Status" end,
				box = { CX + 6, CY + 96, 8, 8 },
				clickableArea = { CX + 6, CY + 95, 124, 11 },
				toggleState = false,
				isVisible = function(this)
					local inst = _G.TikTokConnectInstance or self
					return inst.currentTab == "Status"
				end,
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					local nextVal = not isShowStatusIconEnabled()
					inst.Settings.ShowStatusIcon.values = { nextVal and "true" or "false" }
					inst.Settings.ShowStatusIcon:save()
					this.toggleState = nextVal
					Program.redraw(true)
				end,
			},
			ToggleVerbose = {
				type = Constants.ButtonTypes.CHECKBOX,
				getText = function(this) return "Verbose Console" end,
				box = { CX + 6, CY + 110, 8, 8 },
				clickableArea = { CX + 6, CY + 109, 124, 11 },
				toggleState = false,
				isVisible = function(this)
					local inst = _G.TikTokConnectInstance or self
					return inst.currentTab == "Status"
				end,
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					local nextVal = not isVerboseLogsEnabled()
					inst.Settings.VerboseLogs.values = { nextVal and "true" or "false" }
					inst.Settings.VerboseLogs:save()
					this.toggleState = nextVal
					Program.redraw(true)
				end,
			},
			BtnConsoleLog = {
				type = Constants.ButtonTypes.FULL_BORDER,
				getText = function(this) return "Log Info" end,
				box = { CX + 4, CY + 135, 44, 11 },
				isVisible = function(this)
					local inst = _G.TikTokConnectInstance or self
					return inst.currentTab == "Status"
				end,
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					inst.printConsoleStatus()
					inst.printConsoleQueue()
				end,
			},
			BtnOpenConfig = {
				type = Constants.ButtonTypes.FULL_BORDER,
				getText = function(this) return "Config" end,
				box = { CX + 51, CY + 135, 36, 11 },
				isVisible = function(this)
					local inst = _G.TikTokConnectInstance or self
					return inst.currentTab == "Status"
				end,
				onClick = function(this)
					local inst = _G.TikTokConnectInstance or self
					inst.openSettingsPopup()
				end,
			},
			Back = Drawing.createUIElementBackButton(function() Program.changeScreenView(StreamerScreen or TrackerScreen) end),
		}
	}

	function self.queuePageItems(page)
		local items = self.queueItems()
		local per = 3
		local totalPages = math.max(1, math.ceil(#items / per))
		page = math.min(math.max(1, tonumber(page) or 1), totalPages)
		local out = {}
		for i = (page - 1) * per + 1, math.min(page * per, #items) do out[#out + 1] = items[i] end
		return out, page, totalPages, #items
	end

	function self.DashboardScreen.drawScreen()
		local inst = _G.TikTokConnectInstance or self
		local canvas = {
			x = Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN,
			y = Constants.SCREEN.MARGIN,
			w = Constants.SCREEN.RIGHT_GAP - (Constants.SCREEN.MARGIN * 2),
			h = Constants.SCREEN.HEIGHT - (Constants.SCREEN.MARGIN * 2),
			text = Theme.COLORS["Default text"],
			border = Theme.COLORS["Upper box border"],
			fill = Theme.COLORS["Upper box background"],
			shadow = Utils.calcShadowColor(Theme.COLORS["Upper box background"]),
		}
		Drawing.drawBackgroundAndMargins()
		gui.defaultTextBackground(canvas.fill)
		gui.drawRectangle(canvas.x, canvas.y, canvas.w, canvas.h, canvas.border, canvas.fill)
		Drawing.drawText(canvas.x + Utils.getCenteredTextX("TIKTOK CONNECT", canvas.w), canvas.y + 2, "TIKTOK CONNECT", Theme.COLORS["Header text"], canvas.shadow)

		-- Sync dynamic tab highlight & checkbox states before drawing buttons
		local btns = inst.DashboardScreen.Buttons
		btns.TabQueue.textColor, btns.TabQueue.boxColors = tabColors("Queue")
		btns.TabMap.textColor, btns.TabMap.boxColors = tabColors("Map")
		btns.TabStatus.textColor, btns.TabStatus.boxColors = tabColors("Status")
		btns.ToggleHud.toggleState = isShowStatusIconEnabled()
		btns.ToggleVerbose.toggleState = isVerboseLogsEnabled()

		for _, btn in pairs(btns) do Drawing.drawButton(btn, canvas.shadow) end

		local bodyY = canvas.y + 29
		if inst.currentTab == "Queue" then
			local pageItems, page, totalPages, totalCount = inst.queuePageItems(inst.queuePage)
			inst.queuePage = page
			local st = inst.getQueueStats()

			if totalCount == 0 then
				Drawing.drawText(canvas.x + 5, bodyY + 4, "No pending gifts.", Theme.COLORS["Positive text"], canvas.shadow)
				Drawing.drawText(canvas.x + 5, bodyY + 20, "TikTok Chat Commands:", Theme.COLORS["Header text"], canvas.shadow)
				Drawing.drawText(canvas.x + 5, bodyY + 32, "!ball left|mid|right|rand", canvas.text, canvas.shadow)
				Drawing.drawText(canvas.x + 5, bodyY + 44, "!fav <Pokemon>", canvas.text, canvas.shadow)
				Drawing.drawText(canvas.x + 5, bodyY + 56, "!refresh (reset timer)", canvas.text, canvas.shadow)
				local bridgeText, bridgeCol = getBridgeStateInfo()
				Drawing.drawText(canvas.x + 5, bodyY + 74, "Bridge: " .. bridgeText, Theme.COLORS[bridgeCol], canvas.shadow)
				Drawing.drawText(canvas.x + 5, bodyY + 86, "Console: TT.status()", Theme.COLORS["Intermediate text"], canvas.shadow)
			else
				local summary = string.format("Act:%d  Wait:%d  Late:%d", st.active, st.waiting, st.timedOut)
				local sumCol = st.timedOut > 0 and Theme.COLORS["Negative text"] or Theme.COLORS["Intermediate text"]
				Drawing.drawText(canvas.x + 5, bodyY, summary, sumCol, canvas.shadow)

				local cardY = bodyY + 11
				local timeoutSecs = getPendingTimeoutSeconds()
				for i = 1, #pageItems do
					local data = pageItems[i].data
					local isFav = tostring(data.Key or ""):lower():find("favorite") ~= nil
					local badge, stripeCol, nameCol
					if data.isTimedOut then
						badge = "LATE!"
						stripeCol = Theme.COLORS["Negative text"]
						nameCol = Theme.COLORS["Negative text"]
					elseif data.Active then
						local left = math.max(0, timeoutSecs - (os.time() - (tonumber(data.Timestamp) or os.time())))
						badge = left .. "s"
						stripeCol = Theme.COLORS["Positive text"]
						nameCol = Theme.COLORS["Positive text"]
					else
						badge = "WAIT"
						stripeCol = Theme.COLORS["Intermediate text"]
						nameCol = Theme.COLORS["Intermediate text"]
					end

					gui.drawRectangle(canvas.x + 4, cardY, 130, 28, canvas.border, canvas.fill)
					gui.drawRectangle(canvas.x + 4, cardY, 3, 28, stripeCol, stripeCol)
					Drawing.drawText(canvas.x + 9, cardY + 1, truncateUtf8(tostring(data.Username or "?"), 14), nameCol, canvas.shadow)
					Drawing.drawText(canvas.x + 104, cardY + 1, badge, stripeCol, canvas.shadow)
					local line2 = shortRewardLabel(data.Key) .. " - " .. tostring(data.GiftName or "")
					Drawing.drawText(canvas.x + 9, cardY + 10, truncateUtf8(line2, 22), canvas.text, canvas.shadow)
					local hint = data.isTimedOut and "Click to resolve" or (isFav and "Wait: !fav <Pokemon>" or "Wait: !ball l/m/r/rand")
					Drawing.drawText(canvas.x + 9, cardY + 19, hint, Theme.COLORS["Intermediate text"], canvas.shadow)
					cardY = cardY + 31
				end

				if totalPages > 1 then
					Drawing.drawText(canvas.x + 21, canvas.y + 136, string.format("%d/%d", page, totalPages), canvas.text, canvas.shadow)
				end
			end
		elseif inst.currentTab == "Map" then
			Drawing.drawText(canvas.x + 5, bodyY, "Gift -> Reward Maps:", Theme.COLORS["Header text"], canvas.shadow)
			local maps = inst.getParsedMappings()
			local rowY = bodyY + 13
			if #maps == 0 then
				Drawing.drawText(canvas.x + 5, rowY, "(no mappings configured)", Theme.COLORS["Negative text"], canvas.shadow)
			else
				for i = 1, math.min(#maps, 6) do
					local m = maps[i]
					local line = truncateUtf8(m.gift, 11) .. " -> " .. shortRewardLabel(m.reward)
					Drawing.drawText(canvas.x + 5, rowY, truncateUtf8(line, 24), canvas.text, canvas.shadow)
					rowY = rowY + 12
				end
			end
			Drawing.drawText(canvas.x + 5, bodyY + 90, string.format("Choice Timeout: %ds", getPendingTimeoutSeconds()), Theme.COLORS["Intermediate text"], canvas.shadow)
		elseif inst.currentTab == "Status" then
			local st = inst.getQueueStats()
			local bridgeText, bridgeCol = getBridgeStateInfo()
			Drawing.drawText(canvas.x + 5, bodyY + 1,  "Bridge: " .. bridgeText, Theme.COLORS[bridgeCol], canvas.shadow)
			Drawing.drawText(canvas.x + 5, bodyY + 13, string.format("Queue:  %d act / %d wait", st.active, st.waiting), canvas.text, canvas.shadow)
			local lateCol = (st.timedOut > 0 or st.owed > 0) and Theme.COLORS["Negative text"] or canvas.text
			Drawing.drawText(canvas.x + 5, bodyY + 25, string.format("Late:   %d | Owed: %d", st.timedOut, st.owed), lateCol, canvas.shadow)
			Drawing.drawText(canvas.x + 5, bodyY + 37, string.format("Balls:  %d in run queue", st.ballQueue), canvas.text, canvas.shadow)
			Drawing.drawText(canvas.x + 5, bodyY + 49, string.format("Ext:    v%s (T/O: %ds)", tostring(inst.version), getPendingTimeoutSeconds()), Theme.COLORS["Intermediate text"], canvas.shadow)
		end
	end

	function self.DashboardScreen.checkInput(x, y)
		local inst = _G.TikTokConnectInstance or self
		Input.checkButtonsClicked(x, y, inst.DashboardScreen.Buttons)
		if inst.currentTab == "Queue" then
			local startX = Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 4
			local startY = Constants.SCREEN.MARGIN + 40
			local pageItems = inst.queuePageItems(inst.queuePage)
			for i = 1, #pageItems do
				local itemY = startY + ((i - 1) * 31)
				if Input.isMouseInArea(x, y, startX, itemY, 130, 28) then
					inst.openManageRewardWindow(pageItems[i].key)
					break
				end
			end
		end
	end

	-- Tracker Lifecycle
	function self.startup()
		for _, setting in pairs(self.Settings) do setting:load() end
		self.syncOverlayMenu()
		EventHandler.addNewEvent(self.tikTokGiftEvent)
		EventHandler.addNewEvent(self.tikTokChatEvent)

		if StreamerScreen and StreamerScreen.Buttons and StreamerScreen.Buttons.AttemptsCountEdit then
			local baseTopY = StreamerScreen.Buttons.AttemptsCountEdit.box[2]
			StreamerScreen.Buttons.StreamConnectOpen.box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 10, baseTopY + 91, 132, 14 }
			StreamerScreen.Buttons.TikTokDashboard = {
				type = Constants.ButtonTypes.ICON_BORDER,
				image = Constants.PixelImages.CHECKMARK,
				iconColors = { "Positive text" },
				getText = function(this)
					local inst = _G.TikTokConnectInstance or self
					local st = inst.getQueueStats()
					if st.timedOut > 0 then
						this.image = Constants.PixelImages.CROSS
						this.iconColors = { "Negative text" }
						return string.format("TikTok (%d LATE!)", st.timedOut)
					elseif st.totalPending > 0 then
						this.image = Constants.PixelImages.CLOCK
						this.iconColors = { "Intermediate text" }
						return string.format("TikTok (%d pending)", st.totalPending)
					else
						local _, col = getBridgeStateInfo()
						this.image = (col == "Positive text" and Constants.PixelImages.CHECKMARK)
							or (col == "Intermediate text" and Constants.PixelImages.CLOCK)
							or Constants.PixelImages.CROSS
						this.iconColors = { col }
						return "TikTok Dashboard"
					end
				end,
				box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 10, baseTopY + 108, 132, 14 },
				onClick = function(this) Program.changeScreenView(self.DashboardScreen) end
			}
			if StreamerScreen.Buttons.Back then StreamerScreen.Buttons.Back.box[2] = baseTopY + 126 end
		end

		log("INIT", "TikTok Connect v%s ready | Timeout: %ds | Maps: %d | HUD: %s (type TT.help() for console cmds)",
			tostring(self.version), getPendingTimeoutSeconds(), #self.getParsedMappings(), isShowStatusIconEnabled() and "on" or "off")
	end

	function self.unload()
		self.ledgerFlushProcessed(false)
		EventHandler.removeEvent(self.tikTokGiftEvent.Key)
		EventHandler.removeEvent(self.tikTokChatEvent.Key)
		if StreamerScreen and StreamerScreen.Buttons then
			StreamerScreen.Buttons.TikTokDashboard = nil
			if StreamerScreen.Buttons.StreamConnectOpen then StreamerScreen.Buttons.StreamConnectOpen.box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 10, Constants.SCREEN.MARGIN + 115, 132, 16 } end
			if StreamerScreen.Buttons.Back then StreamerScreen.Buttons.Back.box[2] = Constants.SCREEN.MARGIN + 137 end
		end
	end

	function self.configureOptions() self.openSettingsPopup() end

	function self.afterRedraw()
		local inst = _G.TikTokConnectInstance or self
		if not inst or not inst.lastCacheClear then return end

		local now = os.time()
		local timeout = getPendingTimeoutSeconds()
		local activeCount, timedOutCount = 0, 0

		if not inst.lastLedgerFlush or now - inst.lastLedgerFlush > 30 then
			inst.lastLedgerFlush = now
			inst.ledgerFlushProcessed(false)
		end

		local seed = tonumber(Main and Main.currentSeed) or 0
		if inst.lastSeed == nil then
			inst.lastSeed = seed
		elseif seed ~= inst.lastSeed then
			inst.lastSeed = seed
			local br = EventHandler and EventHandler.Queues and EventHandler.Queues.BallRedeems
			if br then
				br.HasPickedBall = false
				br.CannotRedeemThisSeed = false
				br.ActiveRequest = nil
				br.ChosenUsername = nil
				br.ChosenDirection = nil
			end
		end

		if now - inst.lastCacheClear > 3600 then
			inst.ledgerFlushProcessed(false)
			_G.TikTokProcessedGUIDs = {}
			local persisted = (inst.ledger and inst.ledger.processed) or {}
			local nPersisted = #persisted
			for idx, g in ipairs(persisted) do
				if type(g) == "string" then _G.TikTokProcessedGUIDs[g] = nPersisted - idx + 1 end
			end
			for g, ts in pairs(_G.TikTokPromptedGUIDs or {}) do
				if type(ts) ~= "number" or (now - ts) > 86400 then
					_G.TikTokPromptedGUIDs[g] = nil
				end
			end
			inst.lastCacheClear = now
		end

		for user, data in pairs(_G.TikTokPendingRewards) do
			if data.Active and not data.isTimedOut and (now - (tonumber(data.Timestamp) or now) > timeout) then
				data.isTimedOut = true
				data.Active = false
				inst.ledgerPut({ guid = data.GUID, account = data.AccountId, username = data.Username, platform = data.Platform, gift = data.GiftName, key = data.Key, state = "timed_out" })
				local _, promoted = activateNext(recOwner(data))
				local msg = string.format("@%s: time ran out for your %s. It stays queued for Blu3Hrt - no new gift needed.", data.Username or user, data.GiftName)
				if promoted then
					msg = msg .. " Your next queued gift now takes the choice."
				end
				log("TIME", "%s's %s timed out (recorded as owed)%s", tostring(data.Username or user), tostring(data.GiftName), promoted and " — promoted next gift" or "")
				inst.queueResponse(msg, data.AccountId or user, data.Platform)
				if promoted then promptFor(promoted) end
			end
			if data.isTimedOut then
				timedOutCount = timedOutCount + 1
			else
				activeCount = activeCount + 1
			end
		end

		if isShowStatusIconEnabled() and Program.currentScreen == TrackerScreen then
			local x, y = 2, 2
			Drawing.drawText(x, y, "TikTok Live", Drawing.Colors.CYAN, Drawing.Colors.BLACK, 10)
			if activeCount > 0 then Drawing.drawText(x, y + 12, "Pending: " .. activeCount, Drawing.Colors.YELLOW, Drawing.Colors.BLACK, 10) end
			if timedOutCount > 0 then Drawing.drawText(x, y + (activeCount > 0 and 24 or 12), "Late: " .. timedOutCount, Drawing.Colors.RED, Drawing.Colors.BLACK, 10) end
		end
	end

	_G.TikTokConnectInstance = self
	return self
end
return TikTokConnect
