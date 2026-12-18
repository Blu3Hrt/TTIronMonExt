"""Comprehensive lupa unit & integration test suite for src/TikTokConnect.lua.

Loads the entire TikTokConnect.lua file directly (no brittle regex extraction)
against a lightweight mock of the IronMon Tracker Lua environment. Exits non-zero
on any failed assertion.
"""
import json
import sys
import tempfile
from pathlib import Path
from lupa import LuaRuntime

DEFAULT_LUA = Path(__file__).resolve().parents[2] / "src" / "TikTokConnect.lua"


def run_suite(lua_path: Path) -> int:
    src = lua_path.read_text(encoding="utf-8-sig")
    lua = LuaRuntime(unpack_returned_tuples=True)

    # 1. Syntax / compile check
    lua.compile(src)
    print(f"PASS: Lua syntax compiled cleanly ({len(src)} chars)")

    with tempfile.TemporaryDirectory(prefix="tiktok_lua_test_") as tmp:
        data_folder = tmp.replace("\\", "/")

        # Provide Python JSON encode/decode bridge matching Tracker's FileManager.JsonLibrary
        def py_json_encode(tbl):
            def to_py(v):
                if v is None or isinstance(v, (bool, int, float, str)):
                    return v
                # Lua table -> list if 1..n contiguous int keys, else dict
                items = list(v.items())
                if not items:
                    return []
                keys = [k for k, _ in items]
                if all(isinstance(k, int) for k in keys):
                    keys_sorted = sorted(keys)
                    if keys_sorted == list(range(1, len(keys_sorted) + 1)):
                        return [to_py(v[i]) for i in keys_sorted]
                return {str(k): to_py(val) for k, val in items}
            return json.dumps(to_py(tbl))

        def py_json_decode(s):
            obj = json.loads(s)
            def to_lua(v):
                if isinstance(v, list):
                    return lua.table_from([to_lua(x) for x in v])
                if isinstance(v, dict):
                    return lua.table_from({k: to_lua(val) for k, val in v.items()})
                return v
            return to_lua(obj)

        lua.globals()._py_encode = py_json_encode
        lua.globals()._py_decode = py_json_decode
        lua.globals()._TEST_DATA_FOLDER = data_folder

        harness = r"""
        -- Minimal faithful IronMon Tracker environment mock
        _G.TikTokPendingRewards = {}
        _G.TikTokProcessedGUIDs = {}
        _G.TikTokPromptedGUIDs = {}
        _G.TikTokSeq = 0

        Utils = {
            toLowerUTF8 = function(s) return tostring(s or ""):lower() end,
            split = function(s, sep)
                local out = {}
                for part in tostring(s or ""):gmatch("[^" .. sep .. "]+") do
                    table.insert(out, part)
                end
                return out
            end,
            calcShadowColor = function(c) return 0 end,
            getCenteredTextX = function() return 0 end,
        }
        Constants = {
            SCREEN = { WIDTH = 240, HEIGHT = 160, RIGHT_GAP = 148, MARGIN = 5, LINESPACING = 10 },
            ButtonTypes = { FULL_BORDER = 1, ICON_BORDER = 2, CHECKBOX = 3 },
            PixelImages = { MAGNIFYING_GLASS = 1, CHECKMARK = 2, CLOCK = 3, CROSS = 4 },
        }
        Theme = { COLORS = setmetatable({}, { __index = function() return 0 end }) }
        Drawing = {
            Colors = { CYAN = 1, BLACK = 2, YELLOW = 3, RED = 4 },
            drawText = function() end,
            drawButton = function(btn)
                if btn and btn.isVisible and not btn:isVisible() then return end
                if btn and btn.getText then btn:getText() end
            end,
            drawBackgroundAndMargins = function() end,
            createUIElementBackButton = function(fn) return { box = { 342, 140, 36, 11 }, onClick = fn } end,
        }
        Program = {
            currentScreen = "TrackerScreen",
            redraw = function() end,
            changeScreenView = function() end,
        }
        TrackerScreen = "TrackerScreen"
        Main = { currentSeed = 1, IsOnBizhawk = function() return true end }
        gui = { defaultTextBackground = function() end, drawRectangle = function() end }

        _G._mockForms = {}
        ExternalUI = {
            BizForms = {
                _texts = {},
                _checked = {},
                getText = function(id) return ExternalUI.BizForms._texts[id] or "" end,
                isChecked = function(id) return ExternalUI.BizForms._checked[id] == true end,
                createForm = function(title, w, h, x, y, onClose)
                    local f = { title = title, buttons = {}, dropdowns = {}, checkboxes = {}, textboxes = {}, destroyed = false, onClose = onClose }
                    local nextId = 1
                    function f:createLabel(...) nextId = nextId + 1; return nextId end
                    function f:createTextBox(txt, ...) nextId = nextId + 1; ExternalUI.BizForms._texts[nextId] = txt; table.insert(self.textboxes, nextId); return nextId end
                    function f:createCheckbox(txt, x, y, fn, checked) nextId = nextId + 1; ExternalUI.BizForms._checked[nextId] = (checked == true); table.insert(self.checkboxes, nextId); return nextId end
                    function f:createDropdown(items, x, y, w, h, startItem) nextId = nextId + 1; ExternalUI.BizForms._texts[nextId] = startItem or (items and items[1]) or ""; table.insert(self.dropdowns, { id = nextId, items = items }); return nextId end
                    function f:createButton(label, x, y, fn) nextId = nextId + 1; self.buttons[label] = fn; return nextId end
                    function f:destroy() self.destroyed = true end
                    table.insert(_G._mockForms, f)
                    return f
                end,
            },
        }

        PokemonData = {
            Pokemon = {
                [1] = { name = "Bulbasaur" },
                [25] = { name = "Pikachu" },
                [94] = { name = "Gengar" },
                [126] = { name = "Magmar" },
                [151] = { name = "Mew" },
            },
            isValid = function(id) return id ~= nil and PokemonData.Pokemon[id] ~= nil end,
        }
        DataHelper = {
            findPokemonId = function(name)
                local l = tostring(name or ""):lower()
                if l == "bulbasaur" then return 1 end
                if l == "pikachu" then return 25 end
                if l == "gengar" then return 94 end
                if l == "magmar" then return 126 end
                -- Simulate fuzzy match for "hi" -> Mew (distance <= 3) to verify !fav guard protects Money Gun!
                if l == "mew" or l == "hi" or l == "lol" or l == "gg" then return 151 end
                return 0
            end
        }
        StreamerScreen = {
            initialize = function() end,
            Buttons = {
                PokemonFavorite1 = { pokemonID = 94 }, -- Gengar already in slot 1
                PokemonFavorite2 = { pokemonID = 1 },
                PokemonFavorite3 = { pokemonID = 126 },
                AttemptsCountEdit = { box = { 0, 10, 10, 10 } },
                StreamConnectOpen = { box = { 0, 0, 10, 10 } },
                Back = { box = { 0, 0, 10, 10 } },
            },
        }

        _G._savedSettings = {}
        TrackerAPI = {
            getExtensionSetting = function(k, key) return _G._savedSettings[k .. "_" .. key] end,
            saveExtensionSetting = function(k, key, val) _G._savedSettings[k .. "_" .. key] = val end,
        }
        FileManager = {
            slash = "/",
            fileExists = function() return true end,
            JsonLibrary = { encode = _py_encode, decode = _py_decode },
        }
        Network = {
            Options = { DataFolder = _TEST_DATA_FOLDER },
            TEXT_INBOUND_FILE = "Tracker-Requests.json",
        }

        _G._queuedResponses = {}
        _G._savedRequestsCalls = 0
        _G._forwardedCmds = {}
        RequestHandler = {
            StatusCodes = { PROCESSING = 102, SUCCESS = 200, ALREADY_REPORTED = 208, FAIL = 400, NOT_FOUND = 404, UNAVAILABLE = 503 },
            Requests = {},
            Responses = {},
            IRequest = {
                new = function(self, o)
                    o = o or {}
                    o.GUID = o.GUID or ("REQ-" .. tostring(math.random(100000)))
                    o.Args = o.Args or {}
                    return o
                end
            },
            IResponse = {
                new = function(self, o)
                    o = o or {}
                    o.StatusCode = o.StatusCode or 404 -- Faithful to real RequestHandler.lua!
                    return o
                end
            },
            sanitizeInput = function(req)
                req.SanitizedInput = tostring((req.Args and req.Args.Input) or ""):match("^%s*(.-)%s*$") or ""
                return req.SanitizedInput
            end,
            addUpdateRequest = function(req)
                RequestHandler.Requests[req.GUID] = req
                return true
            end,
            removeRequest = function(guid)
                RequestHandler.Requests[guid] = nil
                return true
            end,
            addUpdateResponse = function(resp)
                RequestHandler.Responses[resp.GUID] = resp
                table.insert(_G._queuedResponses, resp)
                return true
            end,
            saveRequestsData = function()
                _G._savedRequestsCalls = _G._savedRequestsCalls + 1
                return true
            end,
        }

        EventHandler = {
            EventTypes = { None = "None", Command = "Command", Reward = "Reward", Tracker = "Tracker", Game = "Game" },
            Queues = { BallRedeems = { Requests = {} } },
            Events = {},
            IEvent = { new = function(self, o) return o end },
            addNewEvent = function(ev) EventHandler.Events[ev.Key] = ev end,
            removeEvent = function(key) EventHandler.Events[key] = nil end,
            getEventsForCommand = function(cmd)
                if cmd:lower() == "!ballqueue" then
                    return { { Key = "CMD_BallQueue" } }
                end
                return {}
            end,
            triggerEvent = function() end,
        }

        -- Register core mock rewards matching EventHandler.lua
        EventHandler.Events.CR_PickBallOnce = {
            Key = "CR_PickBallOnce", Type = "Reward", IsEnabled = true, Name = "Pick Starter Ball (Once)",
            Process = function(self, req)
                EventHandler.Queues.BallRedeems.Requests[req.GUID] = req
                return false -- parked until starter chosen in lab
            end,
        }
        EventHandler.Events.CR_PickBallUntilOut = {
            Key = "CR_PickBallUntilOut", Type = "Reward", IsEnabled = true, Name = "Pick Starter Ball (Until Out)",
            Process = function(self, req)
                EventHandler.Queues.BallRedeems.Requests[req.GUID] = req
                return false
            end,
        }
        for idx, word in ipairs({ "One", "Two", "Three" }) do
            local slotIdx = idx
            EventHandler.Events["CR_ChangeFavorite" .. word] = {
                Key = "CR_ChangeFavorite" .. word, Type = "Reward", IsEnabled = true, Name = "Change Favorite #" .. slotIdx,
                Fulfill = function(self, req)
                    StreamerScreen.Buttons["PokemonFavorite" .. slotIdx].pokemonID = DataHelper.findPokemonId(req.SanitizedInput)
                    return { Message = string.format("Tracker Favorite #%d changed to %s.", slotIdx, req.SanitizedInput) }
                end,
            }
        end
        """
        lua.execute(harness)

        # Load and instantiate TikTokConnect.lua
        factory = lua.eval("function(code) return assert(load(code))() end")(src)
        ext = factory()
        ext.startup()
        lua.globals().ext = ext

        test_script = r"""
        local passed, failed = 0, 0
        local function check(cond, label)
            if cond then
                passed = passed + 1
                print("  PASS: " .. label)
            else
                failed = failed + 1
                print("  FAIL: " .. label)
            end
        end

        -- 1. Event registration (no EventTypes.Command, Exclude = true)
        check(ext.tikTokGiftEvent.Type == "Tracker" and ext.tikTokGiftEvent.Exclude == true,
            "CR_TikTokGift registered as Tracker with Exclude=true")
        check(ext.tikTokChatEvent.Type == "Tracker" and ext.tikTokChatEvent.Exclude == true and ext.tikTokChatEvent.Command == nil,
            "CR_TikTokChat registered as Tracker with Exclude=true and no Command (avoids 6s dup-drop & !help leak)")
        local avail = ext.getAvailableRewards()
        local hasInternal = false
        for _, k in ipairs(avail) do if k == "CR_TikTokGift" then hasInternal = true end end
        check(not hasInternal, "getAvailableRewards excludes CR_TikTokGift")

        -- 2. Money Gun gift -> requires !fav prefix; casual chat ("hi", "lol", "gg", "pikachu") MUST NOT burn gift!
        local gift1 = {
            GUID = "G-FAV-1", Platform = "tiktok", Username = "@CoolUser", CreatedAt = os.time(),
            Args = { GiftName = "Money Gun", UserId = "1001", DisplayName = "@CoolUser", IsTikTok = true }
        }
        ext.tikTokGiftEvent:Process(gift1)
        local g1Resp = ext.tikTokGiftEvent:Fulfill(gift1)
        check(type(g1Resp) == "table" and g1Resp.Message:find("!fav <Pokemon>", 1, true) ~= nil,
            "Money Gun prompt instructs viewer to type !fav <Pokemon>")
        check(#_G._queuedResponses == 0, "Fulfill returns message once without also calling queueResponse (no double reply)")

        -- Casual chat "hi" (which fuzzy-matches Mew in mock DataHelper!) must be ignored
        for idx, word in ipairs({ "hi", "lol", "gg", "pikachu" }) do
            local c = { GUID = "C-CASUAL-" .. idx, Platform = "tiktok", Username = "CoolUser", SanitizedInput = word, Args = { UserId = "1001" } }
            ext.tikTokChatEvent:Process(c)
            local r = ext.tikTokChatEvent:Fulfill(c)
            check(r == "" or (type(r) == "table" and (r.Message == nil or r.Message == "")),
                "bare casual chat '" .. word .. "' does NOT burn Money Gun")
        end
        check(_G.TikTokPendingRewards["1001"] ~= nil, "Money Gun still pending after casual chat")

        -- !fav Gengar (already favourite #1) -> rejected without burning gift
        local cDup = { GUID = "C-DUP-FAV", Platform = "tiktok", Username = "CoolUser", SanitizedInput = "!fav Gengar", Args = { UserId = "1001" } }
        ext.tikTokChatEvent:Process(cDup)
        local rDup = ext.tikTokChatEvent:Fulfill(cDup)
        check(type(rDup) == "table" and rDup.Message:find("already favourite #1", 1, true) ~= nil,
            "!fav Gengar rejected because Gengar is already favourite #1")
        check(_G.TikTokPendingRewards["1001"] ~= nil, "Money Gun preserved after duplicate-slot rejection")

        -- !fav Pikachu -> succeeds, clears pending, AND sanitizes banned word "Tracker" out of core reply!
        local cOk = { GUID = "C-OK-FAV", Platform = "tiktok", Username = "CoolUser", SanitizedInput = "!fav Pikachu", Args = { UserId = "1001" } }
        ext.tikTokChatEvent:Process(cOk)
        local rOk = ext.tikTokChatEvent:Fulfill(cOk)
        check(type(rOk) == "table" and rOk.Message:find("Pikachu", 1, true) ~= nil, "!fav Pikachu applied")
        check(not rOk.Message:lower():find("tracker", 1, true), "banned word 'Tracker' sanitized from chat reply: " .. tostring(rOk.Message))
        check(_G.TikTokPendingRewards["1001"] == nil, "Money Gun cleared from pending after apply")

        -- 3. Queued 2nd gift acknowledgement + !ball persistence in RequestHandler.Requests + !ballqueue non-hijack
        local gBall1 = {
            GUID = "G-BALL-1", Platform = "tiktok", Username = "Viewer2", CreatedAt = os.time(),
            Args = { GiftName = "Game Controller", UserId = "2002", DisplayName = "Viewer2", IsTikTok = true }
        }
        local gBall2 = {
            GUID = "G-BALL-2", Platform = "tiktok", Username = "Viewer2", CreatedAt = os.time(),
            Args = { GiftName = "Boxing Gloves", UserId = "2002", DisplayName = "Viewer2", IsTikTok = true }
        }
        ext.tikTokGiftEvent:Process(gBall1)
        local rB1 = ext.tikTokGiftEvent:Fulfill(gBall1)
        check(type(rB1) == "table" and rB1.Message:find("!ball left", 1, true) ~= nil, "1st ball gift prompted")

        ext.tikTokGiftEvent:Process(gBall2)
        local rB2 = ext.tikTokGiftEvent:Fulfill(gBall2)
        check(type(rB2) == "table" and rB2.Message:find("waiting behind", 1, true) ~= nil,
            "2nd queued gift receives waiting acknowledgement (fixes dead branch)")

        -- !ballqueue while pending must forward to CMD_BallQueue, NOT hijack with !ball error!
        local cBq = { GUID = "C-BQ-1", Platform = "tiktok", Username = "Viewer2", SanitizedInput = "!ballqueue", Args = { UserId = "2002" } }
        ext.tikTokChatEvent:Process(cBq)
        local rBq = ext.tikTokChatEvent:Fulfill(cBq)
        check(rBq == "", "!ballqueue while pending is NOT hijacked by Fulfill")
        check(RequestHandler.Requests["TT-CMD-C-BQ-1-CMD_BallQueue"] ~= nil, "!ballqueue forwarded to RequestHandler.Requests")

        -- !refresh returns ONCE (not triple-sent)
        _G._queuedResponses = {}
        local cRef = { GUID = "C-REF-1", Platform = "tiktok", Username = "Viewer2", SanitizedInput = "!refresh", Args = { UserId = "2002" } }
        ext.tikTokChatEvent:Process(cRef)
        local rRef = ext.tikTokChatEvent:Fulfill(cRef)
        check(type(rRef) == "table" and rRef.Message:find("timer restarted", 1, true) ~= nil and #_G._queuedResponses == 0,
            "!refresh emits exactly once (no triple-send)")

        -- !ball left -> registers in RequestHandler.Requests AND persists via saveRequestsData() AND promotes 2nd gift with StatusCode=200!
        local savesBefore = _G._savedRequestsCalls
        _G._queuedResponses = {}
        local cBall = { GUID = "C-BALL-1", Platform = "tiktok", Username = "Viewer2", SanitizedInput = "!ball left", Args = { UserId = "2002" } }
        ext.tikTokChatEvent:Process(cBall)
        local rBall = ext.tikTokChatEvent:Fulfill(cBall)
        check(type(rBall) == "table" and rBall.Message:find("Left is queued", 1, true) ~= nil, "!ball left accepted")
        local foundPersisted = false
        for guid, req in pairs(RequestHandler.Requests) do
            if guid:sub(1, 8) == "FULFILL-" and req.EventKey == "CR_PickBallOnce" and req.Args.Input == "Left" then
                foundPersisted = true
            end
        end
        check(foundPersisted, "ball pick registered in RequestHandler.Requests (survives Quickload!)")
        check(_G._savedRequestsCalls > savesBefore, "RequestHandler.saveRequestsData() called to persist ball pick")
        check(#_G._queuedResponses == 1 and _G._queuedResponses[1].StatusCode == 200,
            "promoted 2nd gift emits async prompt with StatusCode=200 (not 404!)")

        -- 4. submitManual on queued ("2002|G-BALL-2") gift: no nil-key crash & targets exact record
        local queuedRec = _G.TikTokPendingRewards["2002|G-BALL-2"]
        check(queuedRec ~= nil and queuedRec.Active == true, "2nd gift promoted and active under '2002|G-BALL-2'")
        _G._queuedResponses = {}
        local okManual, errManual = pcall(function() return ext.submitManual(queuedRec, "right") end)
        check(okManual, "submitManual on 'accountId|guid' key succeeds without table-index-nil crash: " .. tostring(errManual))
        check(_G.TikTokPendingRewards["2002|G-BALL-2"] == nil, "submitManual cleared queued gift after handoff")
        check(#_G._queuedResponses == 1 and _G._queuedResponses[1].StatusCode == 200,
            "submitManual queued single StatusCode=200 chat confirmation")

        -- 5. afterRedraw preserves Twitch IsCancelled requests (does NOT break Twitch refunds)
        RequestHandler.Requests["TWITCH-CANCEL-1"] = { GUID = "TWITCH-CANCEL-1", IsCancelled = true, Platform = "twitch" }
        ext.afterRedraw()
        check(RequestHandler.Requests["TWITCH-CANCEL-1"] ~= nil,
            "afterRedraw leaves IsCancelled Twitch request intact for RequestHandler to emit 400 FAIL refund")

        -- 6. Timeout without next queued gift omits "Your next queued gift..." & records owed 'timed_out' state
        local gTimeout = {
            GUID = "G-TO-1", Platform = "tiktok", Username = "SlowUser", CreatedAt = os.time(),
            Args = { GiftName = "Money Gun", UserId = "3003", DisplayName = "SlowUser", IsTikTok = true }
        }
        ext.tikTokGiftEvent:Process(gTimeout)
        _G.TikTokPendingRewards["3003"].Timestamp = os.time() - 999
        _G._queuedResponses = {}
        ext.afterRedraw()
        check(#_G._queuedResponses == 1 and _G._queuedResponses[1].StatusCode == 200, "timeout emits StatusCode=200 notice")
        check(not _G._queuedResponses[1].Message:find("next queued gift", 1, true),
            "timeout message omits 'next queued gift' when no 2nd gift is queued")
        local toState = nil
        for _, r in ipairs(ext.ledger.records) do if r.guid == "G-TO-1" then toState = r.state end end
        check(toState == "timed_out", "timed-out gift recorded as owed 'timed_out' (not terminal 'expired')")

        -- 7. Ledger newest-400 LRU + 24h stale + 7d drop
        local baseTs = os.time() + 100
        for i = 1, 410 do
            _G.TikTokProcessedGUIDs["GUID-" .. string.format("%04d", i)] = baseTs + i
        end
        ext.processedDirty = true
        ext.ledgerFlushProcessed(true)
        local hasOldest = false
        for _, g in ipairs(ext.ledger.processed) do if g == "GUID-0001" then hasOldest = true end end
        check(#ext.ledger.processed == 400 and ext.ledger.processed[1] == "GUID-0410" and not hasOldest,
            "ledgerFlushProcessed retains the 400 NEWEST GUIDs and evicts oldest (newest=" .. tostring(ext.ledger.processed[1]) .. ")")

        local now = os.time()
        ext.ledger.records = {
            { guid = "R-FRESH", username = "A", gift = "Money Gun", state = "timed_out", created = now - 3600 },
            { guid = "R-2DAY",  username = "B", gift = "Money Gun", state = "pending",   created = now - (2 * 86400) },
            { guid = "R-8DAY",  username = "C", gift = "Boxing Gloves", state = "stale", created = now - (8 * 86400) },
        }
        ext.ledgerReconcile()
        local byG = {}
        for _, r in ipairs(ext.ledger.records) do byG[r.guid] = r.state end
        check(byG["R-FRESH"] == "timed_out", "fresh timed_out stays owed")
        check(byG["R-2DAY"] == "stale", "2-day-old pending ages to stale")
        check(byG["R-8DAY"] == nil, "8-day-old stale record dropped")

        -- 8. ShowStatusIcon case-insensitive "True" / "False"
        _G._savedSettings["TikTokConnect_ShowStatusIcon"] = "True"
        ext.Settings.ShowStatusIcon:load()
        check(ext.Settings.ShowStatusIcon:get() == "true", "ShowStatusIcon normalizes WinForms 'True' -> 'true'")

        -- 9. DashboardScreen all 3 tabs + StreamerScreen dynamic badge
        _G.TikTokPendingRewards = {}
        check(StreamerScreen.Buttons.TikTokDashboard:getText() == "TikTok Dashboard",
            "StreamerScreen button shows 'TikTok Dashboard' when queue is empty")
        for _, tab in ipairs({ "Queue", "Map", "Status" }) do
            ext.currentTab = tab
            local okDraw, errDraw = pcall(ext.DashboardScreen.drawScreen)
            check(okDraw, "DashboardScreen renders cleanly on '" .. tab .. "' tab (empty): " .. tostring(errDraw))
        end

        -- 10. Native ExternalUI.BizForms 1-click Ball popup + Favorite dropdown popup + Settings popup
        local gUiBall = {
            GUID = "G-UI-BALL", Platform = "tiktok", Username = "UiViewer", CreatedAt = os.time(),
            Args = { GiftName = "Game Controller", UserId = "4004", DisplayName = "UiViewer", IsTikTok = true }
        }
        ext.tikTokGiftEvent:Process(gUiBall)
        check(StreamerScreen.Buttons.TikTokDashboard:getText() == "TikTok (1 pending)",
            "StreamerScreen button updates badge to 'TikTok (1 pending)'")
        ext.currentTab = "Queue"
        local okPopDraw, errPopDraw = pcall(ext.DashboardScreen.drawScreen)
        check(okPopDraw, "DashboardScreen renders populated Queue card cleanly: " .. tostring(errPopDraw))

        _G._mockForms = {}
        ext.openManageRewardWindow("4004")
        local ballForm = _G._mockForms[#_G._mockForms]
        check(ballForm ~= nil and ballForm.buttons["Left"] ~= nil and ballForm.buttons["Random"] ~= nil,
            "Manage Reward popup renders 1-click Left/Mid/Right/Random buttons for ball gifts")
        ballForm.buttons["Mid"]()
        check(_G.TikTokPendingRewards["4004"] == nil and ballForm.destroyed == true,
            "1-click 'Mid' button resolves ball gift and closes form cleanly")

        local gUiFav = {
            GUID = "G-UI-FAV", Platform = "tiktok", Username = "FavViewer", CreatedAt = os.time(),
            Args = { GiftName = "Money Gun", UserId = "5005", DisplayName = "FavViewer", IsTikTok = true }
        }
        ext.tikTokGiftEvent:Process(gUiFav)
        _G._mockForms = {}
        ext.openManageRewardWindow("5005")
        local favForm = _G._mockForms[#_G._mockForms]
        check(favForm ~= nil and #favForm.dropdowns == 1 and favForm.buttons["Set Favorite"] ~= nil,
            "Manage Reward popup renders auto-complete Pokemon dropdown for favorite gifts")
        ExternalUI.BizForms._texts[favForm.dropdowns[1].id] = "Mew"
        favForm.buttons["Set Favorite"]()
        check(_G.TikTokPendingRewards["5005"] == nil and favForm.destroyed == true,
            "Favorite dropdown 'Set Favorite' resolves Money Gun and closes form cleanly")

        _G._mockForms = {}
        ext.openSettingsPopup()
        local cfgForm = _G._mockForms[#_G._mockForms]
        check(cfgForm ~= nil and cfgForm.buttons["Save Settings"] ~= nil and type(cfgForm.onClose) == "function",
            "Settings popup uses ExternalUI.BizForms with onClose callback")
        cfgForm.onClose()
        check(ext.settingsPopupOpen == false, "Settings popup onClose resets settingsPopupOpen flag")

        -- 11. Interactive _G.TT console toolkit
        local gCmd = {
            GUID = "G-TT-CMD", Platform = "tiktok", Username = "ConsoleUser", CreatedAt = os.time(),
            Args = { GiftName = "Boxing Gloves", UserId = "6006", DisplayName = "ConsoleUser", IsTikTok = true }
        }
        ext.tikTokGiftEvent:Process(gCmd)
        local okTT = pcall(function()
            TT.status()
            TT.queue()
            TT.ledger()
            TT.help()
        end)
        check(okTT, "TT.status/queue/ledger/help console helpers execute cleanly")
        check(TT.restart(1) == true, "TT.restart(1) restarts timer from Lua console")
        check(TT.apply(1, "right") == true and _G.TikTokPendingRewards["6006"] == nil,
            "TT.apply(1, 'right') resolves gift from Lua console")

        -- 12. OBS overlay menu-data.js auto-sync (writes mappings + preserves showSeconds/waitSeconds)
        local overlayFile = Network.Options["DataFolder"] .. "/menu-data.js"
        local pf = io.open(overlayFile, "w")
        pf:write('window.TIKTOK_GIFT_MENU = { "timing": { "showSeconds": 18, "waitSeconds": 42 } };\n')
        pf:close()
        check(ext.syncOverlayMenu(overlayFile) == true, "syncOverlayMenu writes OBS menu-data.js")
        local rf = io.open(overlayFile, "r")
        local menuJs = rf and rf:read("*a") or ""
        if rf then rf:close() end
        check(menuJs:find("window.TIKTOK_GIFT_MENU", 1, true) ~= nil
            and menuJs:find('"gift": "Money Gun"', 1, true) ~= nil
            and menuJs:find('"showSeconds": 18', 1, true) ~= nil
            and menuJs:find('"waitSeconds": 42', 1, true) ~= nil,
            "syncOverlayMenu exports active mappings and preserves existing showSeconds/waitSeconds")

        return passed, failed
        """
        passed, failed = lua.execute(test_script)
        print(f"\nLua suite summary: {passed} passed, {failed} failed")
        return 0 if failed == 0 else 1


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_LUA
    sys.exit(run_suite(target))
