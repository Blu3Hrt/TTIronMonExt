local function TikTokConnect()
	local self = {
		version = "7.0",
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

	local function choiceInput(request)
		local raw = rawInputOf(request)
		local isBall, ballArg = parseBallCommand(raw)
		if isBall then return ballArg end
		local isFav, favArg = parseFavCommand(raw)
		if isFav then return favArg end
		return raw
	end

	-- A choice only counts when typed with the required command prefix (!ball / !fav).
	local function choiceWasCommand(request)
		local raw = rawInputOf(request)
		return raw:sub(1, 1) == "!"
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
	}

	function self.getMappedReward(giftName)
		local mappingStr = self.Settings.GiftMapping:get() or ""
		for pair in string.gmatch(mappingStr, "([^,\n]+)") do
			local k, v = string.match(pair, "([^:]+):([^:]+)")
			if k and v and toLower(trim(k)) == toLower(trim(giftName)) then return trim(v) end
		end
		return nil
	end

	for key, setting in pairs(self.Settings) do
		setting.key = tostring(key)
		setting.load = function(this)
			local loadedValue = TrackerAPI.getExtensionSetting(self.settingsKey, this.key)
			if loadedValue ~= nil then
				if key == "GiftMapping" then
					this.values = { tostring(loadedValue) }
				elseif key == "ShowStatusIcon" then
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
				if key == "ShowStatusIcon" then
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

	-- --- PAID REWARD LEDGER ------------------------------------------------
	-- Writes paid-reward records to disk BEFORE any handoff so a reload can never
	-- erase the knowledge that a paying viewer is owed something.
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
			print("TikTok: [LEDGER] encode failed; not written")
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
		-- Fallback direct write if rename is unavailable
		local fh2 = io.open(path, "w")
		if not fh2 then
			print("TikTok: [LEDGER] write failed. Path: " .. path)
			return
		end
		fh2:write(out)
		fh2:close()
	end

	-- Upsert by guid. State only changes when fields actually change so the file
	-- never churns unnecessarily.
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
				-- Preserve relative recency of older loaded entries (earlier in array = newer)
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
		if secs < 3600 then return string.format("%dm", math.floor(secs / 60)) end
		if secs < 86400 then return string.format("%dh", math.floor(secs / 3600)) end
		return string.format("%dd", math.floor(secs / 86400))
	end

	-- Bound the file: owed/live records always stay, terminal history is trimmed to
	-- the most recent 200 so a multi-week ledger cannot grow without limit.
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
				local label = string.format("%s/%s (%s old)",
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
			print(string.format("TikTok: [LEDGER] dropped %d stale record(s) older than %d days.",
				dropped, math.floor(LEDGER_DROP_SECONDS / 86400)))
		end
		if #owed > 0 then
			print(string.format("TikTok: [LEDGER] %d reward(s) owed this session: %s", #owed, table.concat(owed, ", ")))
		end
		if #stale > 0 then
			print(string.format("TikTok: [LEDGER] %d stale record(s) from earlier sessions, not counted as owed: %s", #stale, table.concat(stale, ", ")))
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
			print("TikTok: [LEDGER] unreadable; starting a new ledger")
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
		-- Rehydrate current-session pending/timed_out records into the Dashboard queue
		-- so a Lua script reload never hides owed gifts from the operator.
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
	-- stale/unmapped warnings, manual submit). Emits StatusCode = 200 on Tracker-Responses.json
	-- so combined_client.cs delivers them cleanly without a dead sidecar file.
	function self.queueResponse(messageText, userId, platform)
		if self.suppressChat then
			print("TikTok: [TEST] not sent: " .. tostring(messageText))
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
		end
		return true
	end

	-- --- EVENT HANDLERS ---
	-- Registered as EventTypes.Tracker with Exclude = true so:
	--   1. EventHandler.isDuplicateCommandRequest NEVER drops cross-viewer choices in 6s.
	--   2. TS_UpdateEvents NEVER leaks fake command keys into AllowedEvents.
	--   3. !help NEVER advertises internal extension keys.
	--   4. EventHandler.updateRewardList NEVER disables TikTok handlers.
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
				print(string.format("TikTok: [STALE] %s / %s arrived more than %ss late; recorded as late (owed).", who, lateName, tostring(timeout)))
				return true
			end

			local rewardKey = self.getMappedReward(giftName)
			if not rewardKey or rewardKey == "" then
				markProcessedGuid(guid)
				self.ledgerPut({ guid = guid, account = pid or "", username = who, platform = plat, gift = giftName, key = "", state = "unmapped" })
				if pid and pid ~= "" then
					self.queueResponse(string.format("@%s: I received %s but it is not mapped to a reward yet - Blu3Hrt has been told, please do not re-gift.", who, giftName), pid, plat)
				end
				print(string.format("TikTok: [UNMAPPED] gift '%s' from %s has no mapping in Settings; recorded for Blu3Hrt.", giftName, who))
				return true
			end

			if not pid then
				markProcessedGuid(guid)
				self.ledgerPut({ guid = guid, account = "", username = who, platform = plat, gift = giftName, key = rewardKey, state = "missing_id" })
				print(string.format("TikTok: [MISSING_ID] %s gift from '%s' carried no account id; recorded in ledger for Blu3Hrt.", giftName, who))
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
				print(string.format("TikTok: [PENDING] %s (%s) sent %s (%s).", who, pid, giftName, liveRec and "queued behind an active gift" or "active"))
				self.ledgerPut({ guid = guid, account = pid, username = who, platform = plat, gift = giftName, key = rewardKey, state = "pending" })
				return true
			end

			-- Immediate (argumentless) reward: queue via RequestHandler without re-entrant processAllRequests
			markProcessedGuid(guid)
			print(string.format("TikTok: [REWARD] %s sent %s. Triggering: %s", who, giftName, rewardKey))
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
			-- Look up by exact GUID so 2nd+ queued (Active == false) gifts are acknowledged too.
			local _, pending = findPendingByGuid(guid)
			if not pending then return "" end
			-- A redelivered event (same GUID) must not prompt the viewer twice.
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
				-- !refresh, !ball, !fav are handled in Fulfill; unrelated tracker !commands
				-- (e.g. !ballqueue, !pokemon, !help) still forward normally instead of being hijacked.
				if lowerRaw == "!refresh" or isBallCmd or isFavCmd then
					return true
				end
				if raw:sub(1, 1) == "!" then
					markProcessedGuid(guid)
					forwardTrackerCommand(guid, request, raw)
					return true
				end
				-- Bare chat while holding a pending gift: ignore silently (never burn a paid reward).
				markProcessedGuid(guid)
				return true
			end

			-- No pending gift: forward informational !commands to the tracker.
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
			-- Explicit target lookup first (used by submitManual so queued/timed-out gifts
			-- always target the exact record the operator clicked).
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
							print(string.format("TikTok: [REACTIVATED] %s's queued %s can now take a choice.", tostring(pending.Username), tostring(pending.GiftName)))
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
				print(string.format("TikTok: [FAVORITE] %s -> slot %s (%s)", who, tostring(slot), input))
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
					print(string.format("TikTok: [WARN] %s is disabled in Stream Connect; keeping %s's %s pending.", tostring(pending.Key), who, tostring(pending.GiftName)))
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
					-- CRITICAL: register req in RequestHandler.Requests and persist to
					-- network/Requests.json so it survives Quickload/seed reset and gets
					-- polled to completion by RequestHandler.processAllRequests().
					req.SentResponse = true
					if RequestHandler.addUpdateRequest then RequestHandler.addUpdateRequest(req) end
					if RequestHandler.saveRequestsData then RequestHandler.saveRequestsData() end
					applied = true
					handedOff = true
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

	-- --- POPUP WINDOWS ---
	local function openBizhawkForm(title, width, height, onCloseFunc)
		if ExternalUI and ExternalUI.BizForms and ExternalUI.BizForms.createForm then
			return ExternalUI.BizForms.createForm(title, width, height, nil, nil, onCloseFunc)
		end
		return Utils.createBizhawkForm(title, width, height)
	end

	local function closeBizhawkForm(form)
		if not form then return end
		pcall(function()
			if ExternalUI and ExternalUI.BizForms and ExternalUI.BizForms.destroyForm then
				ExternalUI.BizForms.destroyForm(form)
			else
				Utils.closeBizhawkForm(form)
			end
		end)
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

		local function closeSettingsForm(form)
			closeBizhawkForm(form)
			onSettingsClosed()
		end

		local ok, err = pcall(function()
			local form = openBizhawkForm("TikTok Configuration", 380, 490, onSettingsClosed)
			local currentY = 10
			forms.label(form, "Gift Mapping (Format: GiftName:RewardKey)", 10, currentY, 300, 20)
			currentY = currentY + 20
			local mappingText = self.Settings.GiftMapping:get() or ""
			mappingText = mappingText:gsub(",", "\r\n")
			local textboxMapping = forms.textbox(form, mappingText, 340, 100, nil, 10, currentY, true, true, "Vertical")
			currentY = currentY + 110
			forms.label(form, "Reward Key Reference:", 10, currentY, 340, 20)
			currentY = currentY + 20
			local rewards = self.getAvailableRewards()
			local hasRewards = #rewards > 0
			local rewardsPreview = hasRewards and table.concat(rewards, "\r\n") or "<No rewards found>"
			forms.textbox(form, rewardsPreview, 340, 60, nil, 10, currentY, true, true, "Vertical")
			currentY = currentY + 70
			forms.label(form, "Timeout (sec):", 10, currentY, 100, 20)
			local textboxTimeout = forms.textbox(form, tostring(getPendingTimeoutSeconds()), 50, 20, "UNSIGNED", 120, currentY - 2)
			currentY = currentY + 30
			local checkboxStatus = forms.checkbox(form, "Show TikTok Status Icon", 10, currentY)
			forms.setproperty(checkboxStatus, "Checked", isShowStatusIconEnabled())
			currentY = currentY + 35
			forms.label(form, "--- Local Simulation (chat & ledger muted) ---", 10, currentY, 340, 20)
			currentY = currentY + 25
			forms.button(form, "Simulate Gift #1", function()
				local inst = _G.TikTokConnectInstance or self
				local mappingStr = inst.Settings.GiftMapping:get() or ""
				local gift = trim(mappingStr:match("([^:]+)") or "Money Gun")
				inst.suppressChat = true
				inst.suppressLedger = true
				pcall(function()
					inst.tikTokGiftEvent:Process({
						GUID = "TEST-" .. os.time() .. "-" .. math.random(1000),
						Platform = "TikTok",
						Username = "TestUser",
						Args = { GiftName = gift, IsTikTok = true, UserId = "TEST-USER-1", DisplayName = "TestUser" },
						CreatedAt = os.time(),
					})
				end)
				inst.suppressChat = false
				inst.suppressLedger = false
				Program.redraw(true)
			end, 10, currentY, 165, 30)
			forms.button(form, "Simulate !fav Bulbasaur", function()
				local inst = _G.TikTokConnectInstance or self
				inst.suppressChat = true
				inst.suppressLedger = true
				pcall(function()
					local simReq = {
						GUID = "TEST-CHAT-" .. os.time() .. "-" .. math.random(1000),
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
			end, 185, currentY, 165, 30)
			currentY = currentY + 45
			forms.button(form, "Save Settings", function()
				local inst = _G.TikTokConnectInstance or self
				local newMapping = forms.gettext(textboxMapping) or ""
				newMapping = newMapping:gsub("\r\n", ","):gsub("\n", ",")
				inst.Settings.GiftMapping.values = { newMapping }
				inst.Settings.GiftMapping:save()
				local newTimeout = tostring(tonumber(forms.gettext(textboxTimeout)) or 60)
				inst.Settings.PendingTimeout.values = { newTimeout }
				inst.Settings.PendingTimeout:save()
				local checked = tostring(forms.getproperty(checkboxStatus, "Checked")):lower() == "true"
				inst.Settings.ShowStatusIcon.values = { checked and "true" or "false" }
				inst.Settings.ShowStatusIcon:save()
				closeSettingsForm(form)
			end, 10, currentY, 150, 30)
			forms.button(form, "Cancel", function() closeSettingsForm(form) end, 180, currentY, 150, 30)
		end)

		if not ok then
			onSettingsClosed()
			print("TikTok: [ERROR] Failed to open settings popup: " .. tostring(err))
		end
	end

	-- The dashboard's Submit button. Targets the exact record by GUID so it can never
	-- hit a different gift, crash on nil key, or delete an unfulfilled gift.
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

	-- Explicit operator cancellation only: purges by exact TrackerGUID so another
	-- gift from the same viewer is never touched.
	local function purgePersistedRequest(rec)
		if not (rec and RequestHandler and RequestHandler.Requests and RequestHandler.removeRequest) then return 0 end
		local target = rec.TrackerGUID
		if not target or target == "" then return 0 end
		if RequestHandler.Requests[target] then
			RequestHandler.removeRequest(target)
			if RequestHandler.saveRequestsData then RequestHandler.saveRequestsData() end
			print(string.format("TikTok: [PURGE] removed stored request %s for %s / %s.",
				tostring(target), tostring(rec.Username), tostring(rec.GiftName)))
			return 1
		end
		return 0
	end

	function self.openManageRewardWindow(userKey)
		local data = _G.TikTokPendingRewards[userKey]
		if not data then return end
		local rewardName = data.Key
		if EventHandler.Events[data.Key] then rewardName = EventHandler.Events[data.Key].Name or data.Key end
		local form = openBizhawkForm("Manage Reward: " .. tostring(data.Username or userKey), 300, 220)
		forms.label(form, "User: " .. tostring(data.Username or userKey), 10, 10, 250, 20)
		forms.label(form, "Gift: " .. tostring(data.GiftName or ""), 10, 30, 250, 20)
		forms.label(form, "Reward: " .. tostring(rewardName), 10, 50, 250, 20)
		forms.button(form, "Restart Timer", function()
			local stillThere = false
			for _, v in pairs(_G.TikTokPendingRewards) do
				if v == data then stillThere = true break end
			end
			if not stillThere then
				closeBizhawkForm(form); Program.redraw(true); return
			end
			local owner = recOwner(data)
			for _, other in pairs(_G.TikTokPendingRewards) do
				if recOwner(other) == owner then other.Active = false end
			end
			data.Timestamp = os.time()
			data.isTimedOut = false
			data.Active = true
			self.ledgerPut({ guid = data.GUID, account = data.AccountId, username = data.Username, platform = data.Platform, gift = data.GiftName, key = data.Key, state = "pending" })
			promptFor(data)
			closeBizhawkForm(form); Program.redraw(true)
		end, 10, 80, 120, 30)
		forms.button(form, "Cancel Reward", function()
			self.ledgerPut({ guid = data.GUID, account = data.AccountId, username = data.Username, platform = data.Platform, gift = data.GiftName, key = data.Key, state = "cancelled" })
			purgePersistedRequest(data)
			_G.TikTokPendingRewards[userKey] = nil
			for k, v in pairs(_G.TikTokPendingRewards) do
				if v == data then _G.TikTokPendingRewards[k] = nil end
			end
			local _, nextRec = activateNext(recOwner(data))
			if nextRec then promptFor(nextRec) end
			closeBizhawkForm(form); Program.redraw(true)
		end, 140, 80, 120, 30)
		forms.label(form, "Manual Input:", 10, 120, 200, 20)
		local argInput = forms.textbox(form, "", 150, 20, nil, 10, 140)
		forms.button(form, "Submit", function()
			local val = forms.gettext(argInput)
			if val ~= "" then
				local inst = _G.TikTokConnectInstance or self
				inst.submitManual(data, val)
				closeBizhawkForm(form); Program.redraw(true)
			end
		end, 170, 138, 80, 25)
	end

	-- --- NATIVE IN-TRACKER DASHBOARD ---
	self.DashboardScreen = {
		Buttons = {
			TabQueue = { type = Constants.ButtonTypes.FULL_BORDER, getText = function(this) return "Queue" end, box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 4, Constants.SCREEN.MARGIN + 15, 42, 11 }, onClick = function(this) local inst = _G.TikTokConnectInstance or self; inst.currentTab = "Queue"; Program.redraw(true) end },
			TabConfig = { type = Constants.ButtonTypes.FULL_BORDER, getText = function(this) return "Config" end, box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 50, Constants.SCREEN.MARGIN + 15, 42, 11 }, onClick = function(this) local inst = _G.TikTokConnectInstance or self; inst.openSettingsPopup() end },
			TabTest = { type = Constants.ButtonTypes.FULL_BORDER, getText = function(this) return "Status" end, box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 96, Constants.SCREEN.MARGIN + 15, 42, 11 }, onClick = function(this) local inst = _G.TikTokConnectInstance or self; inst.currentTab = "Test"; Program.redraw(true) end },
			QueuePrev = { type = Constants.ButtonTypes.FULL_BORDER, getText = function(this) return "<" end, box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 96, Constants.SCREEN.MARGIN + 140, 16, 11 }, onClick = function(this) local inst = _G.TikTokConnectInstance or self; inst.queuePage = math.max(1, (inst.queuePage or 1) - 1); Program.redraw(true) end },
			QueueNext = { type = Constants.ButtonTypes.FULL_BORDER, getText = function(this) return ">" end, box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 116, Constants.SCREEN.MARGIN + 140, 16, 11 }, onClick = function(this) local inst = _G.TikTokConnectInstance or self; inst.queuePage = (inst.queuePage or 1) + 1; Program.redraw(true) end },
			Back = Drawing.createUIElementBackButton(function() Program.changeScreenView(StreamerScreen or TrackerScreen) end),
		}
	}

	function self.queueItems()
		local items = {}
		for key, data in pairs(_G.TikTokPendingRewards) do table.insert(items, { key = key, data = data }) end
		table.sort(items, function(a, b) return (a.data.Seq or 0) < (b.data.Seq or 0) end)
		return items
	end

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
		Drawing.drawText(canvas.x + Utils.getCenteredTextX("TIKTOK DASHBOARD", canvas.w), canvas.y + 2, "TIKTOK DASHBOARD", Theme.COLORS["Header text"], canvas.shadow)
		for _, btn in pairs(inst.DashboardScreen.Buttons) do Drawing.drawButton(btn, canvas.shadow) end

		local listY = canvas.y + 35
		if inst.currentTab == "Queue" then
			local pageItems, page, totalPages, totalCount = inst.queuePageItems(inst.queuePage)
			inst.queuePage = page
			local header = string.format("Rewards (%d total, page %d/%d):", totalCount, page, totalPages)
			Drawing.drawText(canvas.x + 5, listY, header, canvas.text, canvas.shadow)
			listY = listY + 12
			local count = 0
			local timeoutSecs = getPendingTimeoutSeconds()

			for i = 1, #pageItems do
				local user, data = pageItems[i].key, pageItems[i].data
				count = count + 1
				local timeLeft = math.max(0, timeoutSecs - (os.time() - (tonumber(data.Timestamp) or os.time())))
				local color = data.isTimedOut and Theme.COLORS["Negative text"] or Theme.COLORS["Positive text"]
				local status
				if data.Active == false and not data.isTimedOut then
					status = "queued"
					color = Theme.COLORS["Intermediate text"]
				elseif data.isTimedOut then
					status = "TIMEOUT"
				else
					status = timeLeft .. "s"
				end
				local rewardName = data.Key
				if EventHandler.Events[data.Key] then rewardName = EventHandler.Events[data.Key].Name or data.Key end
				rewardName = rewardName:gsub("%[EXT%] ", "")
				rewardName = truncateUtf8(rewardName, 22)

				gui.drawRectangle(canvas.x + 5, listY - 1, 132, 28, 0x00000000, Theme.COLORS["Upper box border"] - 0xEE000000)
				Drawing.drawText(canvas.x + 8, listY, data.Username or tostring(user), color, canvas.shadow)
				Drawing.drawText(canvas.x + 8, listY + 9, rewardName, canvas.text, canvas.shadow)
				Drawing.drawText(canvas.x + 8, listY + 18, "Status: " .. status, Theme.COLORS["Intermediate text"], canvas.shadow)

				listY = listY + 30
			end
			if count == 0 then Drawing.drawText(canvas.x + 10, listY, "Queue is empty.", Theme.COLORS["Intermediate text"], canvas.shadow) end
		elseif inst.currentTab == "Test" then
			Drawing.drawText(canvas.x + 5, listY, "Connection Check:", canvas.text, canvas.shadow)
			local folder = (Network and Network.Options and Network.Options["DataFolder"]) or ""
			local status = folder == "" and "No Path" or (FileManager.fileExists(folder .. (FileManager.slash or "/") .. Network.TEXT_INBOUND_FILE) and "Connected" or "File Missing")
			Drawing.drawText(canvas.x + 10, listY + 12, "Status: " .. status, canvas.text, canvas.shadow)

			listY = listY + 30
			Drawing.drawText(canvas.x + 5, listY, "Extension Version:", canvas.text, canvas.shadow)
			Drawing.drawText(canvas.x + 10, listY + 12, "v" .. tostring(inst.version), canvas.text, canvas.shadow)

			listY = listY + 30
			Drawing.drawText(canvas.x + 5, listY, "Bridge Path:", canvas.text, canvas.shadow)
			Drawing.drawText(canvas.x + 10, listY + 12, folder:sub(-30), canvas.text, canvas.shadow, 10)
		end
	end

	function self.DashboardScreen.checkInput(x, y)
		local inst = _G.TikTokConnectInstance or self
		Input.checkButtonsClicked(x, y, inst.DashboardScreen.Buttons)
		if inst.currentTab == "Queue" then
			local startX = Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 5
			local startY = Constants.SCREEN.MARGIN + 47
			local count = 0
			local pageItems = inst.queuePageItems(inst.queuePage)
			for i = 1, #pageItems do
				local user = pageItems[i].key
				local itemY = startY + (count * 30)
				if Input.isMouseInArea(x, y, startX, itemY, 132, 28) then
					inst.openManageRewardWindow(user)
					break
				end
				count = count + 1
			end
		end
	end

	-- Tracker Lifecycle
	function self.startup()
		for _, setting in pairs(self.Settings) do setting:load() end
		EventHandler.addNewEvent(self.tikTokGiftEvent)
		EventHandler.addNewEvent(self.tikTokChatEvent)

		if StreamerScreen and StreamerScreen.Buttons and StreamerScreen.Buttons.AttemptsCountEdit then
			local baseTopY = StreamerScreen.Buttons.AttemptsCountEdit.box[2]
			StreamerScreen.Buttons.StreamConnectOpen.box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 10, baseTopY + 91, 132, 14 }
			StreamerScreen.Buttons.TikTokDashboard = {
				type = Constants.ButtonTypes.ICON_BORDER,
				image = Constants.PixelImages.MAGNIFYING_GLASS,
				getText = function(this) return "TikTok Dashboard" end,
				box = { Constants.SCREEN.WIDTH + Constants.SCREEN.MARGIN + 10, baseTopY + 108, 132, 14 },
				onClick = function(this) Program.changeScreenView(self.DashboardScreen) end
			}
			if StreamerScreen.Buttons.Back then StreamerScreen.Buttons.Back.box[2] = baseTopY + 126 end
		end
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

		-- Persist the processed-GUID cache on a slow clock only when dirty.
		if not inst.lastLedgerFlush or now - inst.lastLedgerFlush > 30 then
			inst.lastLedgerFlush = now
			inst.ledgerFlushProcessed(false)
		end

		-- Reset BallRedeems per-seed flags when Main.currentSeed changes in-place.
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
			-- Flush before clearing so recent GUIDs are saved newest-first, then re-seed.
			inst.ledgerFlushProcessed(false)
			_G.TikTokProcessedGUIDs = {}
			local persisted = (inst.ledger and inst.ledger.processed) or {}
			local nPersisted = #persisted
			for idx, g in ipairs(persisted) do
				if type(g) == "string" then _G.TikTokProcessedGUIDs[g] = nPersisted - idx + 1 end
			end
			-- Bound _G.TikTokPromptedGUIDs as well (keep last 24h)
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
			if timedOutCount > 0 then Drawing.drawText(x, y + (activeCount > 0 and 24 or 12), "Timed Out: " .. timedOutCount, Drawing.Colors.RED, Drawing.Colors.BLACK, 10) end
		end
	end

	_G.TikTokConnectInstance = self
	return self
end
return TikTokConnect
