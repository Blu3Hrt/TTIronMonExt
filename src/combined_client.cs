using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using Newtonsoft.Json;
public class CPHInline
{
#if STANDALONE
	public Dictionary<string, object> args = new Dictionary<string, object>();
#endif
	// Internal Streamerbot Properties
	private const string VERSION = "1.0.8"; // Used to compare against known version # in Tracker code, to check if this code needs updating
	private const bool DEBUG_LOG_EVENTS = false; // acceptance tracing finished; keep logs readable
	private const string GVAR_ConnectionDataFolder = "connectionDataFolder"; // "data" folder override global variable; define is Streamerbot
	private const string DATA_FOLDER = @"data"; // Located at ~/Streamer.bot/data/
	private const string INBOUND_FILENAME = @"Tracker-Responses.json"; // Located inside the DATA_FOLDER
	private const string OUTBOUND_FILENAME = @"Tracker-Requests.json"; // Located inside the DATA_FOLDER
	private const int TEXT_UPDATE_FREQUENCY = 1; // # of seconds
	private const string COMMAND_ACTION_ID = "0f58bcaf-4a93-442b-b66d-774ee5ba954d";
	private const char COMMAND_PREFIX = '!';
	private const string INVISIBLE_CHAR = "󠀀"; // U+E0000 (this is *not* an empty string)
	private const string SOURCE_STREAMERBOT = "Streamerbot";
	private const string REQUEST_COMPLETE = "Complete";
	private const string PLATFORM_YOUTUBE = "youtube";
	private const string PLATFORM_TIKTOK = "tiktok";
	private const int TIKTOK_MESSAGE_CAP = 140;
	private const int TWITCH_MESSAGE_CAP = 499;
	private const int YOUTUBE_MESSAGE_CAP = 200;
	private const string POKEDEX_PAGES_URL = "https://blu3hrt.github.io/TTIronMonExt/";
	private const int POKEDEX_CMD_COOLDOWN_SECONDS = 5;
	private static readonly Regex _pokedexCmdRegex = new Regex(@"^!(team|dex|myteam|mydex)(?:\s+(.+))?$", RegexOptions.IgnoreCase | RegexOptions.Compiled);
	private string _pokedexApiBase = "http://127.0.0.1:8765";
	private readonly object _pokedexCmdGate = new object();
	private readonly Dictionary<string, long> _pokedexCmdCooldowns = new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);
	// Internal Streamerbot Data Variables
	private volatile bool _isConnected;
	private volatile bool _initialized;
	private long _disconnectedAt;
	private long _lastHandshakeAttempt;
	private int _outboundDirty;
	private int _pushedDirty;
	private int _consecutiveReadErrors;
	private long _lastReadWarnAt;
	private long _lastInboundWriteTicks;
	private long _lastInboundLength = -1;
	private string _lastInboundContent;
	private string _commandRegex { get; set; }
	private string _inboundFile { get; set; }
	private string _outboundFile { get; set; }
	private Dictionary<string,bool> _allowedEvents { get; set; }
	private Dictionary<string,bool> _commandRoles { get; set; }
	private List<Request> _requests { get; set; }
	private Dictionary<string,int> _receivedResponses { get; set; }
	// Requests the tracker has ever acknowledged. A request with no ack after a few
	// minutes is a dead letter: nothing will remove it, and a live tracker keeps
	// re-processing it (that is how a cancelled reward kept coming back).
	private Dictionary<string,long> _ackedGuids { get; set; }
	// A tracker response is posted to chat at most once, ever — across restarts.
	// The old guard expired after 10 minutes, so responses the tracker still holds
	// were re-processed and re-posted on a loop.
	private List<string> _pushedResponses { get; set; }
	// Failsafe for the case the GUID guard cannot see: if the tracker mints a fresh
	// GUID per emission, every response looks new while the TEXT repeats. These cap
	// duplicates by content and by volume, so a loop cannot flood chat however it
	// is caused.
	private Dictionary<string,long> _recentChatPushes { get; set; }
	private List<long> _pushTimeline { get; set; }
	private const int DUPLICATE_MESSAGE_COOLDOWN_SECONDS = 90;
	private const int MAX_PUSHES_PER_MINUTE = 12;
	private const int UNANSWERED_REQUEST_TIMEOUT_SECONDS = 300;
	private const int ACKED_REQUEST_CEILING_SECONDS = 7200; // 2 hours max for orphaned 102s
	private const int MAX_RESTAMP_AGE_SECONDS = 600;
	private const int SEED_RESET_GRACE_SECONDS = 30;
	private const int HANDSHAKE_COOLDOWN_SECONDS = 5;
	private const int DEDUPE_TTL_SECONDS = 86400; // 24 hours for static redemption/gift dedupe maps
	// Monotonic tiebreakers for GUIDs composed from a 1-second clock.
	private static long _giftSeq = 0;
	private static long _chatSeq = 0;
	// A redelivered redemption event must not mint a second reward or a second completion.
	// TTL-pruned dictionaries prevent unbounded growth across multi-week Streamer.bot uptime.
	private static readonly object _redemptionGate = new object();
	private static readonly Dictionary<string, long> _seenRedemptions
		= new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);
	private static readonly Dictionary<string, long> _completedRedemptions
		= new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);
	// Redemptions seen on a real event path; synthetic probes never enter this map.
	private static readonly Dictionary<string, long> _liveRedemptions
		= new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);
	private static readonly Dictionary<string, long> _tiktokSeenGiftGuids
		= new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);
	// Lock hierarchy (strictly ordered to prevent deadlocks):
	//   0. _initGate       - one-time startup serialization before _initialized becomes true
	//   1. _pollGate       - serializes ReadResponsesFromInbound
	//   2. _writeGate      - serializes atomic disk writes so newer snapshots are never overwritten by older ones
	//   3. _gate           - guards all in-memory mutable collections (never held across disk I/O or sleeps)
	//   4. _pollerGate     - leaf lock guarding _reoccuringTokenSrc / poller start-stop
	//   5. _redemptionGate - leaf lock for static redemption/gift dedupe maps
	private readonly object _initGate = new object();
	private readonly object _pollGate = new object();
	private readonly object _writeGate = new object();
	private readonly object _gate = new object();
	private readonly object _pollerGate = new object();
	private CancellationTokenSource _reoccuringTokenSrc;

	private bool IsTestMode()   // CPH is an instance member inside Streamer.bot
	{
		// Fail CLOSED. This used to return false on a read failure, i.e. "not test
		// mode", which would let a test session fire a real Twitch fulfil/cancel.
		try { return CPH.GetGlobalVar<bool>("TrackerConnect.TestMode", true); }
		catch (Exception e) { CPH.LogWarn($"TrackerConnect: TestMode unreadable ({e.GetType().Name}); assuming test mode and skipping Twitch calls."); return true; }
	}
	// Required Streamerbot Method: Run when application starts up
	public void Init()
	{
		try
		{
			bool didInit = false;
			lock (_initGate)
			{
				if (!_initialized)
				{
					lock (_gate)
					{
						_isConnected = false;
						_disconnectedAt = 0;
						_lastHandshakeAttempt = 0;
						_outboundDirty = 0;
						_pushedDirty = 0;
						_consecutiveReadErrors = 0;
						_lastInboundWriteTicks = 0;
						_lastInboundLength = -1;
						_lastInboundContent = null;
						_commandRegex = "^" + COMMAND_PREFIX + @"([A-Za-z0-9\-\.]+)\s*(.*)";
						_allowedEvents = new Dictionary<string,bool>(StringComparer.OrdinalIgnoreCase);
						_commandRoles = new Dictionary<string,bool>()
						{
							{ "Broadcaster", true }, // For now, this is always available
							{ "Everyone", true },
							{ "Moderator", false },
							{ "Vip", false },
							{ "Subscriber", false }
						};
						_requests = new List<Request>();
						_receivedResponses = new Dictionary<string,int>();
						_ackedGuids = new Dictionary<string,long>();
						_pushedResponses = new List<string>();
						_recentChatPushes = new Dictionary<string,long>();
						_pushTimeline = new List<long>();
					}
					VerifyOrCreateDataFiles();
					var loadedPushes = LoadPushedResponses();
					var recovered = RecoverPendingRequestsFromDisk();
					lock (_gate)
					{
						if (loadedPushes != null && loadedPushes.Count > 0)
							_pushedResponses = loadedPushes;
						if (recovered != null && recovered.Count > 0)
							_requests.AddRange(recovered);
					}
					if (recovered != null && recovered.Count > 0)
						CPH.LogInfo($"TrackerConnect: recovered {recovered.Count} pending request(s) from disk on startup.");
					_initialized = true;
					didInit = true;
				}
			}
			if (!didInit)
			{
				EnsurePollerStarted();
				return;
			}
			// Start the background poller before any optional API calls so an exception
			// in EnableCommand / TwitchGetRewards can never leave the poller unstarted.
			EnsurePollerStarted();
			// By default, newly imported commands are disabled; this force enables them for convenience
			try { CPH.EnableCommand(COMMAND_ACTION_ID); }
			catch (Exception e) { CPH.LogWarn($"TrackerConnect: EnableCommand failed ({e.GetType().Name}: {e.Message})"); }
			Interlocked.Exchange(ref _lastHandshakeAttempt, GetTime());
			SendStreamerbotStart();
			SendRewardsList();
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: Init failed ({e.GetType().Name}: {e.Message})");
			if (_initialized) EnsurePollerStarted();
		}
	}
	// Required Streamerbot Method: Run when the application shuts down
	public void Dispose()
	{
		try
		{
			CancelReoccuringFileReader();
			if (_initialized && !string.IsNullOrEmpty(_outboundFile))
				SendStreamerbotStop();
			_isConnected = false;
			_initialized = false;
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: Dispose failed ({e.GetType().Name}: {e.Message})");
		}
	}
	private void EnsureInitialized()
	{
		if (!_initialized)
			Init();
		else
			EnsurePollerStarted();
	}
	private void TryTriggerReconnectHandshake()
	{
		long now = GetTime();
		long last = Interlocked.Read(ref _lastHandshakeAttempt);
		if (now - last < HANDSHAKE_COOLDOWN_SECONDS)
			return;
		if (Interlocked.CompareExchange(ref _lastHandshakeAttempt, now, last) != last)
			return;
		SendStreamerbotStart();
	}
	// Wait briefly for the tracker's TS_Start (and optionally TS_UpdateEvents) reply
	// without ever re-running Init() or leaking additional background pollers.
	private bool WaitForConnection(int timeoutMs = 4000, bool requireAllowedEvents = false)
	{
		if (IsReady(requireAllowedEvents)) return true;
		TryTriggerReconnectHandshake();
		var deadline = DateTime.UtcNow.AddMilliseconds(timeoutMs);
		while (DateTime.UtcNow < deadline && !IsReady(requireAllowedEvents))
		{
			ReadResponsesFromInbound();
			if (IsReady(requireAllowedEvents)) break;
			System.Threading.Thread.Sleep(100);
		}
		if (!IsReady(requireAllowedEvents))
			CPH.LogWarn("TrackerConnect: tracker did not answer the handshake within timeout.");
		return IsReady(requireAllowedEvents);
	}
	private bool IsReady(bool requireAllowedEvents)
	{
		if (!_isConnected) return false;
		if (!requireAllowedEvents) return true;
		lock (_gate) { return _allowedEvents != null && _allowedEvents.Count > 0; }
	}
	private Dictionary<string, object> SnapshotArgs()
	{
		var src = args;
		if (src == null) return new Dictionary<string, object>();
		for (int attempt = 0; attempt < 3; attempt++)
		{
			try
			{
				return new Dictionary<string, object>(src);
			}
			catch (Exception)
			{
				// Rare concurrent mutation of Streamer.bot's args dict; retry briefly.
			}
		}
		var fallback = new Dictionary<string, object>();
		try
		{
			foreach (var kv in src.ToArray())
				fallback[kv.Key] = kv.Value;
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: could not snapshot action args ({e.GetType().Name}: {e.Message})");
		}
		return fallback;
	}

	public bool Execute()
	{
		EnsureInitialized();
		try
		{
			var localArgs = SnapshotArgs();
			var vars = new Vars(localArgs);
			// TikTok events arrive from TikFinity through this same action: they carry a
			// gift name or chat text, and no Twitch/YouTube UserType, CommandId, or RewardId.
			bool platformless = string.IsNullOrEmpty(vars.UserType) && string.IsNullOrEmpty(vars.CommandId)
				&& string.IsNullOrEmpty(vars.RewardId);
			bool hasGift = platformless && ArgOf(localArgs, "giftName", "gift_name", "gift") != null;
			bool hasText = platformless && ArgOf(localArgs, "commandParams", "message", "chatMessage", "text", "comment") != null;

			if (hasGift)
			{
				// Paid TikTok gift: never drop during a seed reset. Trigger a reconnect if
				// offline, and still persist the gift into Tracker-Requests.json.
				if (!_isConnected) TryTriggerReconnectHandshake();
				HandleTikFinity(localArgs);
				return true;
			}
			if (hasText)
			{
				// Handle !team / !dex directly via local Pokedex DB (works even when BizHawk is closed)
				string ttRawText = ArgOf(localArgs, "commandParams", "message", "chatMessage", "text", "comment");
				string ttUserId = ArgOf(localArgs, "userId", "user_id", "tiktokUserId", "uniqueId");
				string ttNick = ArgOf(localArgs, "nickname", "userName", "user", "displayName");
				if (TryHandlePokedexCommand(ttRawText, string.IsNullOrEmpty(ttNick) ? ttUserId : ttNick, ttUserId, PLATFORM_TIKTOK))
					return true;

				// TikTok chat: allow through when connected or within a brief seed-reset
				// grace window measured from TS_Stop so viewers answering a gift prompt
				// aren't dropped mid-reset.
				if (!_isConnected)
				{
					TryTriggerReconnectHandshake();
					long disc = Interlocked.Read(ref _disconnectedAt);
					if (disc == 0 || (GetTime() - disc) > SEED_RESET_GRACE_SECONDS)
						return true;
				}
				HandleTikFinity(localArgs);
				return true;
			}
			// Twitch/YouTube events
			if (!string.IsNullOrEmpty(vars.RewardId))
			{
				ProcessChannelRedeemEvent(vars);
			}
			else if (!string.IsNullOrEmpty(vars.CommandId))
			{
				ProcessCommandEvent(vars);
			}
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: event handling failed ({e.GetType().Name}: {e.Message})");
		}
		return true; // Required
	}
	// https://wiki.streamer.bot/en/Commands
	public void ProcessCommandEvent(Vars vars)
	{
		if (vars == null) return;
		if (TryHandlePokedexCommand(vars.RawInput, vars.User, vars.UserId, vars.UserType))
			return;
		Match matchesCommand = Regex.Match(vars.RawInput, _commandRegex, RegexOptions.IgnoreCase);
		if (!matchesCommand.Success)
			return;
		// Only process allowed commands (allowed list received on server startup)
		var command = matchesCommand.Groups[1].Value.ToLowerInvariant();
		if (!_isConnected)
		{
			if (!WaitForConnection(2000, requireAllowedEvents: true))
				return;
		}
		bool commandAllowed;
		bool roleAllowed;
		lock (_gate)
		{
			commandAllowed = _allowedEvents != null && _allowedEvents.ContainsKey(command);
			roleAllowed = _commandRoles != null && _commandRoles["Everyone"];
			if (commandAllowed && !roleAllowed)
			{
				bool allowBroadcaster = _commandRoles["Broadcaster"]
					&& !string.IsNullOrEmpty(vars.BroadcastUserId)
					&& vars.BroadcastUserId.Equals(vars.UserId, StringComparison.Ordinal);
				bool allowModerator = _commandRoles["Moderator"] && vars.IsModerator;
				bool allowVip = _commandRoles["Vip"] && vars.IsVip;
				bool allowSubscriber = _commandRoles["Subscriber"] && vars.IsSubscribed;
				roleAllowed = allowBroadcaster || allowModerator || allowVip || allowSubscriber;
			}
		}
		if (!commandAllowed || !roleAllowed)
			return;
		var input = matchesCommand.Groups[2].Value ?? string.Empty;
		// Fix to stop 7TV spam prevention character
		input = Regex.Replace(input, INVISIBLE_CHAR, string.Empty);
		int now = GetTime();
		var request = new Request()
		{
			GUID = Guid.NewGuid().ToString(),
			EventKey = string.Empty, // Lazily ask the server to automatically figure out which command event is triggering
			CreatedAt = now,
			OriginalCreatedAt = now,
			Username = vars.User,
			Platform = vars.UserType, // 'twitch' or 'youtube'
			Args = new Dictionary<string, object>()
		};
		request.Args.Add("Command", command);
		request.Args.Add("Input", input);
		request.Args.Add("Counter", vars.Counter);
		AddNewRequestAndSend(request);
	}
	// https://wiki.streamer.bot/en/Platforms/Twitch/Channel-Point-Rewards
	public void ProcessChannelRedeemEvent(Vars vars)
	{
		if (vars == null) return;
		var rewardId = vars.RewardId ?? string.Empty;
		if (string.IsNullOrEmpty(rewardId))
			return;

		bool allowed;
		int allowedCount;
		lock (_gate)
		{
			allowedCount = _allowedEvents == null ? 0 : _allowedEvents.Count;
			allowed = _allowedEvents != null && _allowedEvents.ContainsKey(rewardId);
		}
		// If we haven't received AllowedEvents from the tracker yet, wait briefly for
		// both TS_Start and TS_UpdateEvents so we don't drop a valid redemption on boot.
		if (!allowed && allowedCount == 0)
		{
			WaitForConnection(4000, requireAllowedEvents: true);
			lock (_gate)
			{
				allowedCount = _allowedEvents == null ? 0 : _allowedEvents.Count;
				allowed = _allowedEvents != null && _allowedEvents.ContainsKey(rewardId);
			}
			if (allowedCount == 0)
			{
				CPH.LogWarn($"TrackerConnect: allowed events list is empty (tracker offline); cannot verify Twitch reward '{vars.RewardName}' ({rewardId}).");
				return;
			}
		}
		if (!allowed)
			return;

		// Paid IronMon reward: if the tracker is mid-seed-reset, trigger reconnect and
		// STILL persist the request to Tracker-Requests.json so it is never lost.
		if (!_isConnected)
			TryTriggerReconnectHandshake();

		// Streamer.bot can deliver the same redemption twice; one redemption is one reward.
		var redemptionKey = vars.RedemptionId ?? string.Empty;
		int now = GetTime();
		if (!string.IsNullOrEmpty(redemptionKey))
		{
			bool testMode = IsTestMode();
			bool isNew;
			lock (_redemptionGate)
			{
				if (!testMode) _liveRedemptions[redemptionKey] = now;
				isNew = !_seenRedemptions.ContainsKey(redemptionKey);
				if (isNew) _seenRedemptions[redemptionKey] = now;
			}
			if (!isNew)
			{
				CPH.LogInfo($"TrackerConnect: duplicate redemption {redemptionKey} ignored.");
				return;
			}
		}
		var request = new Request()
		{
			GUID = Guid.NewGuid().ToString(),
			EventKey = string.Empty, // Lazily ask the server to automatically figure out which channel reward is triggering
			CreatedAt = now,
			OriginalCreatedAt = now,
			Username = vars.User,
			Platform = vars.UserType, // 'twitch' or 'youtube'
			Args = new Dictionary<string, object>()
		};
		request.Args.Add("RewardName", vars.RewardName);
		request.Args.Add("RewardId", rewardId);
		request.Args.Add("RedemptionId", vars.RedemptionId); // Required for fulfilling/cancelling the twitch reward later
		request.Args.Add("Input", vars.RawInput);
		request.Args.Add("Counter", vars.Counter);
		AddNewRequestAndSend(request);
		CPH.LogInfo($"TrackerConnect: Twitch reward '{vars.RewardName}' queued for {vars.User} (redemption {redemptionKey}).");
	}
	private void SetOptionalGlobalVariables(Response response)
	{
		if (response == null || response.GlobalVars == null)
			return;
		try
		{
			foreach(var globalVar in response.GlobalVars)
			{
				if (string.IsNullOrEmpty(globalVar.Key)) continue;
				CPH.SetGlobalVar(globalVar.Key, globalVar.Value == null ? string.Empty : globalVar.Value.ToString());
			}
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: SetOptionalGlobalVariables failed ({e.GetType().Name}: {e.Message})");
		}
	}
	private static bool ParseAutoComplete(Dictionary<string, object> info)
	{
		if (info == null || !info.ContainsKey("AutoComplete") || info["AutoComplete"] == null)
			return true;
		object val = info["AutoComplete"];
		if (val is bool b) return b;
		if (val is long l) return l != 0;
		if (val is int i) return i != 0;
		var s = val.ToString().Trim();
		if (s.Equals("false", StringComparison.OrdinalIgnoreCase) || s == "0") return false;
		if (s.Equals("true", StringComparison.OrdinalIgnoreCase) || s == "1") return true;
		return true;
	}
	private void CompleteIfChannelRedeem(Response response, bool cancelInstead = false)
	{
		if (response == null || response.AdditionalInfo == null || !response.AdditionalInfo.ContainsKey("RewardId") || !response.AdditionalInfo.ContainsKey("RedemptionId"))
		{
			// Distinguishes "no call attempted" from "call attempted and refused".
			// Only meaningful for a platform that has redemptions to complete: logging
			// it for every TikTok chat acknowledgement produced ~5,900 lines a day.
			if (response != null && !string.IsNullOrEmpty(response.Platform)
				&& response.Platform.IndexOf("twitch", StringComparison.OrdinalIgnoreCase) >= 0)
				CPH.LogInfo($"TrackerConnect: response {response.StatusCode} carries no redemption metadata; no Twitch status call attempted.");
			return;
		}
		var rewardId = response.AdditionalInfo["RewardId"]?.ToString() ?? string.Empty;
		var redemptionId = response.AdditionalInfo["RedemptionId"]?.ToString() ?? string.Empty;
		if (string.IsNullOrEmpty(rewardId) || string.IsNullOrEmpty(redemptionId))
			return;

		// Check AutoComplete BEFORE claiming _completedRedemptions: a 200 with
		// AutoComplete = false (e.g. invalid Pokemon typo) leaves the redemption open.
		if (!cancelInstead && !ParseAutoComplete(response.AdditionalInfo))
			return;

		// Test mode and unknown redemptions must not touch Twitch. A naming prefix is not a
		// boundary; the only redemptions allowed through are ones a live event produced.
		if (IsTestMode())
		{
			CPH.LogWarn($"TrackerConnect: test mode - suppressed {(cancelInstead ? "cancel" : "fulfill")} for {redemptionId}.");
			return;
		}
		bool seenLive;
		bool firstCompletion = false;
		long now = GetTime();
		lock (_redemptionGate)
		{
			seenLive = _liveRedemptions.ContainsKey(redemptionId);
			if (seenLive && !_completedRedemptions.ContainsKey(redemptionId))
			{
				_completedRedemptions[redemptionId] = now;
				firstCompletion = true;
			}
		}
		if (!seenLive)
		{
			CPH.LogWarn($"TrackerConnect: {redemptionId} was not seen on a live redemption; not {(cancelInstead ? "cancelling" : "fulfilling")}.");
			return;
		}
		// Keyed on the redemption alone: a replayed or conflicting response must not
		// complete and cancel the same redemption.
		if (!firstCompletion)
		{
			CPH.LogInfo($"TrackerConnect: redemption {redemptionId} already finalised; ignoring this {(cancelInstead ? "cancel" : "complete")}.");
			return;
		}
		try
		{
			if (cancelInstead)
			{
				var cancelAccepted = CPH.TwitchRedemptionCancel(rewardId, redemptionId);
				CPH.LogInfo($"TrackerConnect: Twitch cancel attempted for redemption {redemptionId} on reward {rewardId}; CPH returned {cancelAccepted}. Confirmed state needs the Twitch redemption queue.");
			}
			else
			{
				var fulfilAccepted = CPH.TwitchRedemptionFulfill(rewardId, redemptionId);
				CPH.LogInfo($"TrackerConnect: Twitch fulfil attempted for redemption {redemptionId} on reward {rewardId}; CPH returned {fulfilAccepted}. Confirmed state needs the Twitch redemption queue.");
			}
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: Twitch {(cancelInstead ? "cancel" : "fulfil")} failed for {redemptionId} ({e.GetType().Name}: {e.Message})");
		}
	}
	private void AddNewRequestAndSend(Request request)
	{
		// The file IS the transport: writing it works whether or not the tracker is
		// listening this second, and the tracker picks it up when it resumes. Never gate
		// persistence on a handshake state.
		lock (_gate) { _requests.Add(request); }
		Interlocked.Exchange(ref _outboundDirty, 1);
		WriteRequestsToOutbound();
	}
	public void WriteRequestsToOutbound()
	{
		if (string.IsNullOrEmpty(_outboundFile)) return;
		// Serialize disk writes on _writeGate and snapshot _requests inside it so two
		// concurrent writers can never overwrite a newer list with an older snapshot,
		// while keeping _gate strictly memory-only (never held across disk I/O).
		lock (_writeGate)
		{
			// Clear dirty BEFORE snapshotting so any mutation arriving while we write
			// flips _outboundDirty back to 1 and triggers a follow-up write on the next tick.
			Interlocked.Exchange(ref _outboundDirty, 0);
			string json;
			int count;
			lock (_gate)
			{
				var list = _requests ?? new List<Request>();
				count = list.Count;
				json = JsonConvert.SerializeObject(list);
			}
			try
			{
				// The tracker polls this file about once a second. File.CreateText truncates
				// first, so a read landing in that window sees an empty or half-written file
				// and the cycle's messages are lost. Write beside it, then swap.
				if (!WriteFileAtomic(_outboundFile, json))
				{
					Interlocked.Exchange(ref _outboundDirty, 1);
					CPH.LogWarn($"TrackerConnect: '{Path.GetFileName(_outboundFile)}' is open by a reader; write deferred (will retry), {count} request(s) retained in memory.");
				}
			}
			catch (Exception e)
			{
				Interlocked.Exchange(ref _outboundDirty, 1);
				// Keep the requests in memory so the next write can retry them.
				CPH.LogWarn($"TrackerConnect: could not write '{_outboundFile}' ({e.GetType().Name}: {e.Message}). {count} request(s) retained for retry.");
			}
		}
	}
	// Readers (the tracker, and our own push history) never take a lock, so a partial
	// file is indistinguishable from an empty one. Write to a sibling temp file and
	// rename over the target: a reader sees either the old file or the new one.
	// Returns false when the swap could not happen yet (target pinned by a reader).
	private static bool WriteFileAtomic(string path, string content)
	{
		string tmp = path + "." + Guid.NewGuid().ToString("N").Substring(0, 8) + ".tmp";
		File.WriteAllText(tmp, content);
		// File.Replace is the atomic path, but it fails while a reader holds the target
		// open without delete sharing — Lua's io.open is exactly that. Retry briefly
		// rather than escalating to something that truncates.
		for (int attempt = 0; attempt < 3; attempt++)
		{
			try
			{
				if (File.Exists(path)) { File.Replace(tmp, path, null); return true; }
				File.Move(tmp, path);
				return true;
			}
			catch (IOException) { System.Threading.Thread.Sleep(10); }
			catch (UnauthorizedAccessException) { System.Threading.Thread.Sleep(10); }
		}
		// Still pinned: leave the existing (valid) file alone and keep the content for
		// the next attempt. Copying over it here would truncate in place — the exact
		// window this method exists to close. Callers retain state in memory.
		try { File.Delete(tmp); } catch (Exception) { }
		return false;
	}
	private void LogReadWarn(string context, Exception e)
	{
		long now = GetTime();
		long last = Interlocked.Read(ref _lastReadWarnAt);
		if (now - last >= 60 && Interlocked.CompareExchange(ref _lastReadWarnAt, now, last) == last)
			CPH.LogWarn($"TrackerConnect: {context} error ({e.GetType().Name}: {e.Message})");
	}
	// https://wiki.streamer.bot/en/Settings/File-Folder-Watcher
	public void ReadResponsesFromInbound()
	{
		if (!Monitor.TryEnter(_pollGate))
			return;
		try
		{
			if (string.IsNullOrEmpty(_inboundFile) || !File.Exists(_inboundFile))
				return;

			// Skip unchanged stale files so a 10-minute CleanupOldResponses cycle never
			// replays old TS_Start / TS_GetRewardsList / GlobalVars while BizHawk is closed.
			var fi = new FileInfo(_inboundFile);
			long writeTicks = fi.LastWriteTimeUtc.Ticks;
			long fileLen = fi.Length;
			if (writeTicks == _lastInboundWriteTicks && fileLen == _lastInboundLength && _lastInboundContent != null)
			{
				PruneUnansweredRequests(null);
				CleanupOldResponses();
				return;
			}

			string json;
			// FileShare.ReadWrite | FileShare.Delete prevents blocking Lua's io.open(path, "w"),
			// which previously caused Network.lua to drop entire response batches on failure.
			using (var fs = new FileStream(_inboundFile, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
			using (var file = new StreamReader(fs))
			{
				json = file.ReadToEnd();
			}

			if (json == _lastInboundContent)
			{
				_lastInboundWriteTicks = writeTicks;
				_lastInboundLength = fileLen;
				PruneUnansweredRequests(null);
				CleanupOldResponses();
				return;
			}

			List<Response> responses = null;
			if (!string.IsNullOrWhiteSpace(json))
				responses = JsonConvert.DeserializeObject<List<Response>>(json);
			_consecutiveReadErrors = 0;
			_lastInboundWriteTicks = writeTicks;
			_lastInboundLength = fileLen;
			_lastInboundContent = json;

			if (responses == null)
				responses = new List<Response>();
			ProcessResponses(responses);
			CleanupOldResponses();
		}
		catch (IOException e)
		{
			// Brief file contention with Lua writer is normal; only warn if persistent.
			if (++_consecutiveReadErrors >= 5)
				LogReadWarn("inbound read", e);
		}
		catch (JsonException e)
		{
			// Partial file read mid-write by Lua; only warn if persistent.
			if (++_consecutiveReadErrors >= 5)
				LogReadWarn("inbound json", e);
		}
		catch (Exception e)
		{
			LogReadWarn("ReadResponsesFromInbound", e);
		}
		finally
		{
			Monitor.Exit(_pollGate);
		}
	}
	public void ProcessResponses(List<Response> batch)
	{
		if (batch == null || batch.Count == 0)
		{
			// Pruning must not depend on responses arriving. With the tracker down the
			// response file stays empty, so gating the prune behind this return let the
			// outbound file grow to hundreds of never-answered requests (and then the
			// whole backlog was re-processed on restart).
			PruneUnansweredRequests(batch);
			return;
		}
		int timeNow = GetTime();
		bool updatedRequests = false;
		foreach (var response in batch)
		{
			if (response == null) continue;
			string guid = response.GUID ?? string.Empty;
			// Drain first, dedupe second. A request that the tracker already answered
			// must be removed even when its response has been seen before; otherwise
			// it stays in the outbound file forever and the tracker re-answers the
			// whole backlog every cycle.
			// A 102 means the tracker accepted the request and is still working on it.
			// Dropping it there loses the reward if the tracker dies before its 200
			// arrives, so processing acks never drain a request.
			if (response.StatusCode != 102 && !string.IsNullOrEmpty(guid))
			{
				int removed;
				lock (_gate) { removed = _requests.RemoveAll(r => r.GUID != null && r.GUID.Equals(guid)); }
				if (removed > 0)
					updatedRequests = true;
			}
			string responseKey = guid + "|" + response.StatusCode;
			bool alreadySeen;
			lock (_gate) { alreadySeen = _receivedResponses.ContainsKey(responseKey); }
			if (alreadySeen)
				continue;
			// After the dedupe check: otherwise a re-offered 102 re-runs the handshake
			// every cycle, and a null EventKey/Message here used to throw and drop the
			// whole batch for that cycle.
			bool specialResponse = CheckSpecialServerEvent(response);
			switch(response.StatusCode)
			{
				// PROCESSING = 102, -- The server (Tracker) has received and is processing the request, but no response is available yet
				case 102:
					break;
				// SUCCESS = 200, -- The request succeeded and a response message is available
				case 200:
					if (!specialResponse)
					{
						SetOptionalGlobalVariables(response);
						CompleteIfChannelRedeem(response);
						if (!string.IsNullOrEmpty(response.Message))
						{
							// Post once per response, permanently. Anything already posted is
							// skipped even if the tracker keeps re-offering the same response.
							string pushKey = guid + "|" + response.StatusCode + "|" + response.Message;
							bool alreadyPushed;
							lock (_gate)
							{
								if (_pushedResponses == null) _pushedResponses = new List<string>();
								alreadyPushed = _pushedResponses.Contains(pushKey);
							}
							if (!alreadyPushed && SendChatMessage(response.Message, response.Platform))
							{
								lock (_gate)
								{
									if (!_pushedResponses.Contains(pushKey))
										_pushedResponses.Add(pushKey);
								}
								Interlocked.Exchange(ref _pushedDirty, 1);
								SavePushedResponses();
							}
						}
					}
					break;
				// ALREADY_REPORTED = 208, -- The request is a duplicate of another recent request, no additional response message will be sent
				case 208:
					break;
				// FAIL = 400, -- The server (Tracker) won't process, likely due to a client error with formatting the request
				case 400:
				// NOT_FOUND = 404, -- The server (Tracker) cannot find the requested resource or event
				case 404:
				// UNAVAILABLE = 503, -- The server (Tracker) is not able to handle the request, usually because its event hook disabled
				case 503:
				default:
					CompleteIfChannelRedeem(response, true); // Don't cancel non-tracker rewards
					break;
			}
			lock (_gate)
			{
				_receivedResponses[responseKey] = timeNow;
				if (_ackedGuids != null && !string.IsNullOrEmpty(guid))
					_ackedGuids[guid] = timeNow;
			}
			if (DEBUG_LOG_EVENTS && !string.IsNullOrEmpty(response.EventKey))
				CPH.LogInfo($"Tracker Event: {response.EventKey} [{response.StatusCode}] GUID:{guid}, Message:'{response.Message}'");
		}
		if (updatedRequests)
		{
			Interlocked.Exchange(ref _outboundDirty, 1);
			WriteRequestsToOutbound();
		}
		PruneUnansweredRequests(batch);
	}

	// A request that arrives while the tracker is paused or resetting waits in the file
	// instead of dying in memory. Restart its clock when the connection comes up, but
	// cap strictly by OriginalCreatedAt so repeated seed resets can never revive ancient rows.
	private void RefreshQueuedTimestamps()
	{
		int refreshed = 0;
		lock (_gate)
		{
			if (_requests == null) return;
			int now = GetTime();
			foreach (var r in _requests)
			{
				if (r == null) continue;
				if (!string.IsNullOrEmpty(r.EventKey) && r.EventKey.StartsWith("TS_", StringComparison.Ordinal))
					continue;
				int origin = r.OriginalCreatedAt > 0 ? r.OriginalCreatedAt : r.CreatedAt;
				if (r.OriginalCreatedAt <= 0) r.OriginalCreatedAt = origin;
				if (now - origin <= MAX_RESTAMP_AGE_SECONDS)
				{
					r.CreatedAt = now;
					refreshed++;
				}
			}
		}
		if (refreshed > 0)
		{
			CPH.LogInfo($"TrackerConnect: restamped {refreshed} queued request(s) on reconnect so they are not pruned on arrival.");
			Interlocked.Exchange(ref _outboundDirty, 1);
			WriteRequestsToOutbound();
		}
	}
	private void PruneUnansweredRequests(List<Response> currentResponses)
	{
		List<string> warnings = null;
		bool changed = false;
		lock (_gate)
		{
			if (_requests == null || _requests.Count == 0 || _ackedGuids == null) return;
			long now = GetTime();
			var doomed = _requests.FindAll(r =>
			{
				if (r == null) return true;
				long created = r.CreatedAt;
				long age = now - created;
				if (currentResponses != null && currentResponses.Exists(x => x != null && x.GUID == r.GUID)) return false;
				if (r.GUID != null && _ackedGuids.ContainsKey(r.GUID))
				{
					// Even a 102-acked request gets an upper ceiling (2h) so orphaned
					// 102s from a cancelled/crashed tracker don't stick forever.
					long origin = r.OriginalCreatedAt > 0 ? r.OriginalCreatedAt : created;
					return (now - origin) >= ACKED_REQUEST_CEILING_SECONDS;
				}
				return age >= UNANSWERED_REQUEST_TIMEOUT_SECONDS;
			});
			if (doomed.Count > 0)
			{
				warnings = new List<string>(doomed.Count);
				foreach (var req in doomed)
				{
					_requests.Remove(req);
					if (req == null) continue;
					string label = req.EventKey;
					if (string.IsNullOrEmpty(label) && req.Args != null && req.Args.ContainsKey("RewardName"))
						label = "redeem:" + req.Args["RewardName"];
					warnings.Add($"TrackerConnect: dropping unanswered request {req.GUID} ({label}) after timeout with no tracker response; it will not be re-sent.");
				}
				changed = true;
			}
		}
		if (warnings != null)
		{
			foreach (var w in warnings)
				CPH.LogWarn(w);
		}
		if (changed)
		{
			Interlocked.Exchange(ref _outboundDirty, 1);
			WriteRequestsToOutbound();
		}
	}
	private bool CheckSpecialServerEvent(Response response)
	{
		if (response == null) return false;
		// Null-safe: one response with a missing EventKey or Message used to throw
		// NullReferenceException into the batch-wide catch, silently dropping every
		// other response in that cycle.
		string eventKey = response.EventKey ?? string.Empty;
		string message = response.Message ?? string.Empty;
		if (eventKey.Equals("TS_Start", StringComparison.Ordinal))
		{
			if (response.StatusCode != 102 && response.StatusCode != 200)
				return true;
			bool wasConnected = _isConnected;
			_isConnected = true;
			Interlocked.Exchange(ref _disconnectedAt, 0);
			if (!wasConnected)
			{
				CPH.LogInfo($"START: Successfully connected to the Tracker!");
				RefreshQueuedTimestamps();
			}
			if (!message.Contains(REQUEST_COMPLETE))
			{
				if (wasConnected)
					RefreshQueuedTimestamps();
				SendStreamerbotStart(response.GUID);
			}
			return true;
		}
		else if (eventKey.Equals("TS_Stop", StringComparison.Ordinal))
		{
			if (_isConnected)
			{
				_isConnected = false;
				Interlocked.Exchange(ref _disconnectedAt, GetTime());
				CPH.LogInfo($"STOP: Disconnected from the Tracker.");
			}
			return true;
		}
		else if (eventKey.Equals("TS_GetRewardsList", StringComparison.Ordinal))
		{
			if ((response.StatusCode == 102 || response.StatusCode == 200) && !message.Contains(REQUEST_COMPLETE))
			{
				try { SendRewardsList(response.GUID); }
				catch (Exception e) { CPH.LogWarn($"TrackerConnect: SendRewardsList failed ({e.GetType().Name}: {e.Message})"); }
			}
			return true;
		}
		else if (eventKey.Equals("TS_UpdateEvents", StringComparison.Ordinal))
		{
			if (response.StatusCode == 200)
				ReceiveAllowedEvents(response);
			return true;
		}
		return false;
	}
	private string PushedResponsesPath()
	{
		try
		{
			string dir = Path.GetDirectoryName(_outboundFile);
			if (string.IsNullOrEmpty(dir)) dir = ".";
			return Path.Combine(dir, "TikTok-Pushed.json");
		}
		catch (Exception) { return "TikTok-Pushed.json"; }
	}
	private List<string> LoadPushedResponses()
	{
		try
		{
			string path = PushedResponsesPath();
			if (File.Exists(path))
			{
				var list = JsonConvert.DeserializeObject<List<string>>(File.ReadAllText(path));
				if (list != null) return list;
			}
		}
		catch (Exception e) { CPH.LogWarn($"TrackerConnect: could not read push history ({e.GetType().Name}); starting fresh."); }
		return new List<string>();
	}
	private List<Request> RecoverPendingRequestsFromDisk()
	{
		var recovered = new List<Request>();
		try
		{
			if (string.IsNullOrEmpty(_outboundFile) || !File.Exists(_outboundFile))
				return recovered;
			string json;
			using (var fs = new FileStream(_outboundFile, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
			using (var sr = new StreamReader(fs))
			{
				json = sr.ReadToEnd();
			}
			if (string.IsNullOrWhiteSpace(json)) return recovered;
			var existing = JsonConvert.DeserializeObject<List<Request>>(json);
			if (existing == null) return recovered;
			int now = GetTime();
			foreach (var r in existing)
			{
				if (r == null || string.IsNullOrEmpty(r.GUID)) continue;
				if (!string.IsNullOrEmpty(r.EventKey) && r.EventKey.StartsWith("TS_", StringComparison.Ordinal))
					continue;
				if (now - r.CreatedAt >= UNANSWERED_REQUEST_TIMEOUT_SECONDS)
					continue;
				r.OriginalCreatedAt = r.CreatedAt;
				recovered.Add(r);
			}
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: could not inspect existing outbound requests on startup ({e.GetType().Name}); starting fresh.");
		}
		return recovered;
	}
	private void SavePushedResponses()
	{
		lock (_writeGate)
		{
			Interlocked.Exchange(ref _pushedDirty, 0);
			try
			{
				string json;
				lock (_gate)
				{
					if (_pushedResponses == null) return;
					if (_pushedResponses.Count > 800)
						_pushedResponses.RemoveRange(0, _pushedResponses.Count - 500);
					json = JsonConvert.SerializeObject(_pushedResponses);
				}
				if (!WriteFileAtomic(PushedResponsesPath(), json))
					Interlocked.Exchange(ref _pushedDirty, 1);
			}
			catch (Exception e)
			{
				Interlocked.Exchange(ref _pushedDirty, 1);
				CPH.LogWarn($"TrackerConnect: could not save push history ({e.GetType().Name}: {e.Message})");
			}
		}
	}
	// Returns false when this message must not go out. Two independent limits:
	//   * the same text to the same platform within 90s is a duplicate, whatever GUID
	//     it arrived under — this is what catches a fresh-GUID loop;
	//   * more than 12 messages in 60s is a runaway, so the whole chat path closes
	//     for a few seconds rather than flooding the room.
	private bool ChatFailsafeAllows(string msg, string platform)
	{
		string warning = null;
		bool allowed = true;
		lock (_gate)
		{
			if (_recentChatPushes == null) _recentChatPushes = new Dictionary<string,long>();
			if (_pushTimeline == null) _pushTimeline = new List<long>();
			long now = GetTime();
			string key = (platform ?? "").ToLowerInvariant() + "|" + (msg ?? "").Trim();
			long last;
			if (_recentChatPushes.TryGetValue(key, out last))
			{
				long age = now - last;
				if (age < DUPLICATE_MESSAGE_COOLDOWN_SECONDS)
				{
					warning = $"TrackerConnect: suppressed duplicate chat message ({age}s since identical post): {Short(msg)}";
					allowed = false;
				}
			}
			if (allowed)
			{
				_pushTimeline.RemoveAll(t => now - t > 60);
				if (_pushTimeline.Count >= MAX_PUSHES_PER_MINUTE)
				{
					warning = $"TrackerConnect: chat rate limit hit ({_pushTimeline.Count} in 60s); suppressing '{Short(msg)}'. Something is looping — inspect Tracker-Responses.json.";
					allowed = false;
				}
			}
			if (allowed)
			{
				_recentChatPushes[key] = now;
				_pushTimeline.Add(now);
				if (_recentChatPushes.Count > 300)
				{
					foreach (var k in _recentChatPushes.Where(kv => now - kv.Value >= DUPLICATE_MESSAGE_COOLDOWN_SECONDS).Select(kv => kv.Key).ToList())
						_recentChatPushes.Remove(k);
				}
			}
		}
		if (warning != null)
			CPH.LogWarn(warning);
		return allowed;
	}
	private static string Short(string s)
	{
		if (string.IsNullOrEmpty(s)) return "";
		return s.Length <= 60 ? s : TruncateSafe(s, 57) + "...";
	}
	private static string TruncateSafe(string s, int maxChars)
	{
		if (string.IsNullOrEmpty(s) || s.Length <= maxChars) return s ?? string.Empty;
		int len = maxChars;
		if (len > 0 && char.IsHighSurrogate(s[len - 1]))
			len--;
		return s.Substring(0, len);
	}
	private bool SendChatMessage(string msg, string platform)
	{
		if (string.IsNullOrWhiteSpace(msg)) return false;
		// Strip leading '!' once from the overall message (never from continuation chunks
		// where a command like '!ball left' might land at the start of chunk 2).
		string cleaned = msg.TrimStart(COMMAND_PREFIX).Trim();
		if (string.IsNullOrEmpty(cleaned)) return false;
		if (!ChatFailsafeAllows(cleaned, platform)) return false;

		// TikTok chat is not sent by Streamer.bot: the only path back is TikFinity's
		// chatbot push. Without this branch a TikTok reply would land in Twitch chat.
		if (!string.IsNullOrEmpty(platform) && platform.Equals(PLATFORM_TIKTOK, StringComparison.OrdinalIgnoreCase))
		{
			bool anySent = false;
			foreach (string msgChunk in SplitMessageIntoChunks(cleaned, TIKTOK_MESSAGE_CAP))
			{
				if (TikFinityPush(msgChunk))
					anySent = true;
				else
					CPH.LogWarn($"TrackerConnect: TikTok push failed for '{msgChunk}'");
			}
			return anySent;
		}
		if (!string.IsNullOrEmpty(platform) && platform.Equals(PLATFORM_YOUTUBE, StringComparison.OrdinalIgnoreCase))
		{
			try
			{
				foreach (string msgChunk in SplitMessageIntoChunks(cleaned, YOUTUBE_MESSAGE_CAP))
					CPH.SendYouTubeMessage(msgChunk, true);
				return true;
			}
			catch (Exception e)
			{
				CPH.LogWarn($"TrackerConnect: YouTube chat send failed ({e.GetType().Name}: {e.Message})");
				return false;
			}
		}
		else
		{
			try
			{
				foreach (string msgChunk in SplitMessageIntoChunks(cleaned, TWITCH_MESSAGE_CAP))
					CPH.SendMessage(msgChunk, true);
				return true;
			}
			catch (Exception e)
			{
				CPH.LogWarn($"TrackerConnect: Twitch chat send failed ({e.GetType().Name}: {e.Message})");
				return false;
			}
		}
	}
	private void SendStreamerbotStart(string guid = "")
	{
		int now = GetTime();
		var requestStart = new Request()
		{
			GUID = string.IsNullOrEmpty(guid) ? Guid.NewGuid().ToString() : guid,
			EventKey = "TS_Start",
			CreatedAt = now - 1, // Prioritize resolving this request before any others made at this point in time
			OriginalCreatedAt = now - 1,
			Username = "Streamer.bot Internal",
			Platform = "None",
			Args = new Dictionary<string, object>()
		};
		requestStart.Args.Add("Source", SOURCE_STREAMERBOT);
		requestStart.Args.Add("Version", VERSION);
		var requestEvents = new Request()
		{
			GUID = Guid.NewGuid().ToString(),
			EventKey = "TS_UpdateEvents",
			CreatedAt = now,
			OriginalCreatedAt = now,
			Username = "Streamer.bot Internal",
			Platform = "None",
			Args = new Dictionary<string, object>()
		};
		requestEvents.Args.Add("Source", SOURCE_STREAMERBOT);
		lock (_gate)
		{
			// Don't send if already sent for this request/response(guid)
			if (!string.IsNullOrEmpty(guid) && _requests.Any(r => r.GUID != null && r.GUID.Equals(guid)))
				return;
			_requests.Add(requestStart);
			_requests.Add(requestEvents);
		}
		CPH.LogInfo($"START: Starting Tracker communication. Connecting...");
		Interlocked.Exchange(ref _outboundDirty, 1);
		WriteRequestsToOutbound();
	}
	private void SendStreamerbotStop(string guid = "")
	{
		int now = GetTime();
		var request = new Request()
		{
			GUID = string.IsNullOrEmpty(guid) ? Guid.NewGuid().ToString() : guid,
			EventKey = "TS_Stop",
			CreatedAt = now + 1, // Delay to resolve this request after any others made at this point in time
			OriginalCreatedAt = now + 1,
			Username = "Streamer.bot Internal",
			Platform = "None",
			Args = new Dictionary<string, object>()
		};
		request.Args.Add("Source", SOURCE_STREAMERBOT);
		lock (_gate)
		{
			if (_requests == null) return;
			// Don't send if already sent for this request/response(guid)
			if (!string.IsNullOrEmpty(guid) && _requests.Any(r => r.GUID != null && r.GUID.Equals(guid)))
				return;
			_requests.Add(request);
		}
		CPH.LogInfo($"STOP: Stopping Tracker communication. Disconnected.");
		Interlocked.Exchange(ref _outboundDirty, 1);
		WriteRequestsToOutbound();
	}
	private void SendRewardsList(string guid = "")
	{
		if (!string.IsNullOrEmpty(guid))
		{
			lock (_gate)
			{
				if (_requests.Any(r => r.GUID != null && r.GUID.Equals(guid)))
					return;
			}
		}
		// Get the current list of rewards from Twitch (outside _gate, exception-safe!)
		var rewards = new List<TwitchReward>();
		try
		{
			var rewardsInternal = CPH.TwitchGetRewards();
			if (rewardsInternal != null)
			{
				foreach(var reward in rewardsInternal)
				{
					string rid = reward.Id;
					string title = reward.Title;
					if (!string.IsNullOrEmpty(rid))
					{
						rewards.Add(new TwitchReward(){ Id = rid, Title = title ?? string.Empty });
						CPH.LogInfo($"TrackerConnect: twitch reward {rid} = {title}");
					}
				}
			}
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: TwitchGetRewards failed ({e.GetType().Name}: {e.Message}); skipping TS_GetRewardsList.");
			return;
		}
		// Sending an empty list causes EventHandler.updateRewardList in Lua to disable
		// every Twitch reward in memory until restart. Wait for Twitch to be ready.
		if (rewards.Count == 0)
		{
			CPH.LogWarn("TrackerConnect: TwitchGetRewards returned 0 rewards; skipping TS_GetRewardsList so tracker does not disable rewards.");
			return;
		}
		int now = GetTime();
		var request = new Request()
		{
			GUID = string.IsNullOrEmpty(guid) ? Guid.NewGuid().ToString() : guid,
			EventKey = "TS_GetRewardsList",
			CreatedAt = now,
			OriginalCreatedAt = now,
			Username = "Streamer.bot Internal",
			Platform = "None",
			Args = new Dictionary<string, object>()
		};
		request.Args.Add("Source", SOURCE_STREAMERBOT);
		request.Args.Add("Rewards", rewards);
		lock (_gate)
		{
			if (!string.IsNullOrEmpty(guid) && _requests.Any(r => r.GUID != null && r.GUID.Equals(guid)))
				return;
			_requests.Add(request);
		}
		Interlocked.Exchange(ref _outboundDirty, 1);
		WriteRequestsToOutbound();
	}
	private void ReceiveAllowedEvents(Response response)
	{
		if (response == null || response.AdditionalInfo == null)
			return;
		Dictionary<string, bool> updatedEvents = null;
		if (response.AdditionalInfo.ContainsKey("AllowedEvents"))
		{
			updatedEvents = new Dictionary<string, bool>(StringComparer.OrdinalIgnoreCase);
			var commaSeparatedEvents = response.AdditionalInfo["AllowedEvents"]?.ToString() ?? string.Empty;
			if (!string.IsNullOrEmpty(commaSeparatedEvents))
			{
				foreach (var eventKey in commaSeparatedEvents.Split(','))
				{
					var key = eventKey.Trim();
					if (!string.IsNullOrEmpty(key) && !updatedEvents.ContainsKey(key))
						updatedEvents.Add(key, true);
				}
			}
		}
		Dictionary<string, bool> updatedRoles = null;
		if (response.AdditionalInfo.ContainsKey("CommandRoles"))
		{
			updatedRoles = new Dictionary<string, bool>()
			{
				{ "Broadcaster", true },
				{ "Everyone", true },
				{ "Moderator", false },
				{ "Vip", false },
				{ "Subscriber", false }
			};
			var commaSeparatedRoles = response.AdditionalInfo["CommandRoles"]?.ToString() ?? string.Empty;
			if (!string.IsNullOrEmpty(commaSeparatedRoles) && !commaSeparatedRoles.Contains("Everyone"))
			{
				updatedRoles["Everyone"] = false;
				foreach (var roleKey in commaSeparatedRoles.Split(','))
				{
					var role = roleKey.Trim();
					if (updatedRoles.ContainsKey(role))
						updatedRoles[role] = true;
				}
			}
		}
		lock (_gate)
		{
			if (updatedEvents != null) _allowedEvents = updatedEvents;
			if (updatedRoles != null) _commandRoles = updatedRoles;
		}
	}
	private void VerifyOrCreateDataFiles()
	{
		try
		{
			string dataDirectory = System.IO.Directory.GetCurrentDirectory();
			// Workaround if running as administrator
			if (dataDirectory.IndexOf("windows", StringComparison.OrdinalIgnoreCase) >= 0
				&& dataDirectory.IndexOf("system32", StringComparison.OrdinalIgnoreCase) >= 0)
				dataDirectory = System.AppDomain.CurrentDomain.BaseDirectory;
			// Check first if the user has defined alternative data folder
			string directoryOverride = null;
			try { directoryOverride = CPH.GetGlobalVar<string>(GVAR_ConnectionDataFolder, true); }
			catch (Exception e) { CPH.LogWarn($"TrackerConnect: could not read {GVAR_ConnectionDataFolder} ({e.GetType().Name}); using default data folder."); }

			string targetDir;
			if (!string.IsNullOrEmpty(directoryOverride) && !directoryOverride.Equals("NONE", StringComparison.OrdinalIgnoreCase) && Directory.Exists(directoryOverride))
				targetDir = directoryOverride;
			else
				targetDir = Path.Combine(dataDirectory, DATA_FOLDER);

			if (!Directory.Exists(targetDir))
				Directory.CreateDirectory(targetDir);

			_inboundFile = Path.Combine(targetDir, INBOUND_FILENAME); // Responses (incoming)
			_outboundFile = Path.Combine(targetDir, OUTBOUND_FILENAME); // Requests (outgoing)
			if (!File.Exists(_inboundFile)) File.WriteAllText(_inboundFile, "[]");
			if (!File.Exists(_outboundFile)) File.WriteAllText(_outboundFile, "[]");
			CPH.LogInfo($"TrackerConnect: transport folder '{targetDir}'.");
		}
		catch (Exception e)
		{
			CPH.LogWarn($"TrackerConnect: VerifyOrCreateDataFiles failed ({e.GetType().Name}: {e.Message})");
		}
	}
	private static void PruneTtlMap(Dictionary<string, long> map, long cutoff)
	{
		if (map.Count == 0) return;
		List<string> expired = null;
		foreach (var kv in map)
		{
			if (kv.Value <= cutoff)
			{
				if (expired == null) expired = new List<string>();
				expired.Add(kv.Key);
			}
		}
		if (expired != null)
		{
			foreach (var k in expired) map.Remove(k);
		}
	}
	private void CleanupOldResponses()
	{
		const int EXPIRE_TIME = 10 * 60; // recorded responses are kept for 10 minutes max
		int timeNow = GetTime();
		// MUST hold _gate: mutating a .NET Dictionary concurrently with ProcessResponses
		// corrupts the hash bucket chain into a 100% CPU infinite loop holding _gate.
		lock (_gate)
		{
			if (_receivedResponses != null && _receivedResponses.Count > 0)
			{
				List<string> expired = null;
				foreach (var kvp in _receivedResponses)
				{
					if ((timeNow - kvp.Value) >= EXPIRE_TIME)
					{
						if (expired == null) expired = new List<string>();
						expired.Add(kvp.Key);
					}
				}
				if (expired != null)
				{
					foreach (var k in expired) _receivedResponses.Remove(k);
				}
			}
			if (_ackedGuids != null && _ackedGuids.Count > 0)
			{
				PruneTtlMap(_ackedGuids, timeNow - ACKED_REQUEST_CEILING_SECONDS);
			}
		}
		// Bound static dedupe maps across multi-week Streamer.bot uptime.
		long dedupeCutoff = timeNow - DEDUPE_TTL_SECONDS;
		lock (_redemptionGate)
		{
			PruneTtlMap(_seenRedemptions, dedupeCutoff);
			PruneTtlMap(_completedRedemptions, dedupeCutoff);
			PruneTtlMap(_liveRedemptions, dedupeCutoff);
			PruneTtlMap(_tiktokSeenGiftGuids, dedupeCutoff);
		}
	}
	private int GetTime()
	{
		TimeSpan t = (DateTime.UtcNow - new DateTime(1970, 1, 1));
		return (int)t.TotalSeconds;
	}
	public static List<string> SplitMessageIntoChunks(string msg, int chunkSize)
	{
		var result = new List<string>();
		if (string.IsNullOrEmpty(msg) || chunkSize < 1)
			return result;
		var words = msg.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
		var current = new StringBuilder();
		foreach (var rawWord in words)
		{
			// Split any single word longer than chunkSize without bisecting surrogate pairs.
			int offset = 0;
			while (offset < rawWord.Length)
			{
				int remaining = rawWord.Length - offset;
				int take = Math.Min(remaining, chunkSize);
				if (take < remaining && take > 1 && char.IsHighSurrogate(rawWord[offset + take - 1]))
					take--;
				string piece = rawWord.Substring(offset, take);
				offset += take;

				if (current.Length == 0)
				{
					current.Append(piece);
				}
				else if (current.Length + 1 + piece.Length <= chunkSize)
				{
					current.Append(' ').Append(piece);
				}
				else
				{
					result.Add(current.ToString());
					current.Clear();
					current.Append(piece);
				}
			}
		}
		if (current.Length > 0)
			result.Add(current.ToString());
		return result;
	}
	private void EnsurePollerStarted()
	{
		CancellationTokenSource cts;
		lock (_pollerGate)
		{
			if (_reoccuringTokenSrc != null && !_reoccuringTokenSrc.IsCancellationRequested)
				return;
			cts = new CancellationTokenSource();
			_reoccuringTokenSrc = cts;
		}
		CreateReoccuringFileReader(cts);
	}
	private void CreateReoccuringFileReader(CancellationTokenSource cts)
	{
		Task.Run(async () => {
			try
			{
				while (!cts.Token.IsCancellationRequested)
				{
					try
					{
						ReadResponsesFromInbound();
						if (Volatile.Read(ref _outboundDirty) != 0)
							WriteRequestsToOutbound();
						if (Volatile.Read(ref _pushedDirty) != 0)
							SavePushedResponses();
					}
					catch (Exception e)
					{
						LogReadWarn("poller", e);
					}
					await Task.Delay(TimeSpan.FromSeconds(TEXT_UPDATE_FREQUENCY), cts.Token);
				}
			}
			catch (OperationCanceledException)
			{
				// Normal shutdown.
			}
			catch (Exception e)
			{
				LogReadWarn("poller-fatal", e);
			}
			finally
			{
				lock (_pollerGate)
				{
					if (ReferenceEquals(_reoccuringTokenSrc, cts))
						_reoccuringTokenSrc = null;
				}
				try { cts.Dispose(); } catch (Exception) { }
			}
		});
	}
	private void CancelReoccuringFileReader()
	{
		CancellationTokenSource cts;
		lock (_pollerGate)
		{
			cts = _reoccuringTokenSrc;
			_reoccuringTokenSrc = null;
		}
		if (cts != null)
		{
			try { cts.Cancel(); } catch (ObjectDisposedException) { }
		}
	}
	public class Request
	{
		public string GUID { get; set; }
		public string EventKey { get; set; }
		public int CreatedAt { get; set; }
		[JsonIgnore]
		public int OriginalCreatedAt { get; set; }
		public string Username { get; set; }
		public string Platform { get; set; }
		public Dictionary<string,object> Args { get; set; }
	}
	public class Response
	{
		public string GUID { get; set; }
		public string EventKey { get; set; }
		public int CreatedAt { get; set; }
		public int StatusCode { get; set; }
		public string Message { get; set; }
		public string Platform { get; set; }
		public Dictionary<string,object> AdditionalInfo { get; set; }
		public Dictionary<string,object> GlobalVars { get; set; }
	}
	public class TwitchReward
	{
		public string Id { get; set; }
		public string Title { get; set; }
	}
	public class Vars
	{
		private const string TRUE_VALUE = "true";
		public Vars(Dictionary<string,object> args)
		{
			this.Args = args ?? new Dictionary<string, object>();
		}
		private Dictionary<string,object> Args
		{
			get; set;
		}
		private string getValue(string key)
		{
			object val;
			if (!string.IsNullOrEmpty(key) && Args.TryGetValue(key, out val) && val != null)
				return val.ToString();
			return string.Empty;
		}
		private bool getBool(string key)
		{
			return getValue(key).Equals(TRUE_VALUE, StringComparison.OrdinalIgnoreCase);
		}
		// Broadcaster Variables
		public string BroadcastUser { get { return getValue("broadcastUser"); } }
		public string BroadcastUserName { get { return getValue("broadcastUserName"); } }
		public string BroadcastUserId { get { return getValue("broadcastUserId"); } }
		public bool BroadcastIsAffiliate { get { return getBool("broadcastIsAffiliate"); } }
		public bool BroadcastIsPartner { get { return getBool("broadcastIsPartner"); } }
		// Commands - https://wiki.streamer.bot/en/Triggers/Core/Commands/Command-Triggered
		public string Command { get { return getValue("command"); } }
		public string CommandId { get { return getValue("commandId"); } }
		public string RawInput { get { return getValue("rawInput"); } }
		public string RawInputEscaped { get { return getValue("rawInputEscaped"); } }
		public string RawInputUrlEncoded { get { return getValue("rawInputUrlEncoded"); } }
		// Channel Point Rewards
		public string RedemptionId { get { return getValue("redemptionId"); } }
		public string RewardId { get { return getValue("rewardId"); } }
		public string RewardName { get { return getValue("rewardName"); } }
		public string RewardPrompt { get { return getValue("rewardPrompt"); } }
		public string RewardCost { get { return getValue("rewardCost"); } }
		public string User { get { return getValue("user"); } }
		public string UserName { get { return getValue("userName"); } }
		public string UserId { get { return getValue("userId"); } }
		public string UserType { get { return getValue("userType"); } }
		public bool IsSubscribed { get { return getBool("isSubscribed"); } }
		public bool IsModerator { get { return getBool("isModerator"); } }
		public bool IsVip { get { return getBool("isVip"); } }
		public string Counter { get { return getValue("counter"); } }
		public string UserCounter { get { return getValue("userCounter"); } }
	}

	// ---- TikTok ingest ---------------------------------------------------
	// The adapter hands gift/chat events here so a single writer owns both the
	// request file and every reply. Twitch redemptions never take this path.
	public bool IngestTikTokGift(string guid, string accountId, string displayName, string giftName, string rewardKey)
	{
		if (string.IsNullOrEmpty(guid) || string.IsNullOrEmpty(accountId) || string.IsNullOrEmpty(giftName))
		{
			CPH.LogWarn("TrackerConnect: TikTok gift missing guid/account/gift; ignored.");
			return false;
		}
		int now = GetTime();
		lock (_redemptionGate)
		{
			if (_tiktokSeenGiftGuids.ContainsKey(guid))
			{
				CPH.LogInfo($"TrackerConnect: duplicate TikTok gift {guid} ignored.");
				return true;
			}
			_tiktokSeenGiftGuids[guid] = now;
		}
		var request = new Request
		{
			GUID = guid,
			EventKey = rewardKey,
			Username = string.IsNullOrEmpty(displayName) ? accountId : displayName,
			Platform = PLATFORM_TIKTOK,
			CreatedAt = now,
			OriginalCreatedAt = now,
			Args = new Dictionary<string, object>(),
		};
		request.Args["GiftName"] = giftName;
		request.Args["UserId"] = accountId;
		request.Args["IsTikTok"] = true;
		AddNewRequestAndSend(request);
		CPH.LogInfo($"TrackerConnect: TikTok gift queued as {rewardKey}.");
		return true;
	}

	public bool IngestTikTokChat(string guid, string accountId, string displayName, string message,
		string eventKey = "CR_TikTokChat")
	{
		if (string.IsNullOrEmpty(guid) || string.IsNullOrEmpty(accountId) || string.IsNullOrEmpty(message))
			return false;
		int now = GetTime();
		var request = new Request
		{
			GUID = guid,
			EventKey = eventKey,
			Username = string.IsNullOrEmpty(displayName) ? accountId : displayName,
			Platform = PLATFORM_TIKTOK,
			CreatedAt = now,
			OriginalCreatedAt = now,
			Args = new Dictionary<string, object>(),
		};
		request.Args["UserId"] = accountId;
		request.Args["Input"] = message;
		request.Args["Command"] = message;
		request.Args["IsTikTok"] = true;
		AddNewRequestAndSend(request);
		CPH.LogInfo($"TrackerConnect: TikTok chat queued as {eventKey}.");
		return true;
	}


	// ---- TikFinity adapter ----------------------------------------------
	// TikFinity calls this action directly; nothing writes the request file except
	// this client, so the adapter only translates args and hands them over.
	private static string ArgOf(Dictionary<string, object> localArgs, params string[] names)
	{
		if (localArgs == null) return null;
		foreach (var n in names)
		{
			object val;
			if (localArgs.TryGetValue(n, out val) && val != null)
			{
				var v = val.ToString();
				if (!string.IsNullOrEmpty(v)) return v;
			}
		}
		return null;
	}

	public bool HandleTikFinity(Dictionary<string, object> localArgs)
	{
		var giftName = ArgOf(localArgs, "giftName", "gift_name", "gift");
		// TikFinity sends the chat text as commandParams; the older names stay supported.
		var message = ArgOf(localArgs, "commandParams", "message", "chatMessage", "text", "comment");
		var userId = ArgOf(localArgs, "userId", "user_id", "tiktokUserId", "uniqueId");
		var nickname = ArgOf(localArgs, "nickname", "userName", "user", "displayName");
		if (string.IsNullOrEmpty(userId)) userId = nickname;
		if (string.IsNullOrEmpty(userId))
		{
			CPH.LogWarn("TrackerConnect: TikFinity event had no user id; ignored.");
			return false;
		}

		// Prefer a stable event id so redelivery dedupes; fall back to a composed key.
		var eventId = ArgOf(localArgs, "eventId", "event_id", "msgId", "messageId", "id");
		var stamp = ArgOf(localArgs, "timestamp", "createdAt", "created_at");

		if (!string.IsNullOrEmpty(giftName))
		{
			if (string.IsNullOrEmpty(eventId))
			{
				// Combo gifts arrive inside the same second (with or without timestamp).
				// Always include combo + monotonic sequence when no explicit eventId exists.
				var combo = ArgOf(localArgs, "repeatCount", "comboCount", "giftCount") ?? "1";
				long giftSeq = Interlocked.Increment(ref _giftSeq);
				string ts = string.IsNullOrEmpty(stamp) ? GetTime().ToString() : stamp;
				eventId = "TT-" + userId + "-" + giftName + "-" + combo + "-" + giftSeq + "-" + ts;
			}
			// EventKey must be the extension's registered handler, not the gift name.
			return IngestTikTokGift(eventId, userId, nickname, giftName, "CR_TikTokGift");
		}

		if (string.IsNullOrEmpty(message))
			return false;
		message = TruncateSafe(message, 120);
		if (string.IsNullOrEmpty(eventId))
		{
			long chatSeq = Interlocked.Increment(ref _chatSeq);
			string ts = string.IsNullOrEmpty(stamp) ? GetTime().ToString() : stamp;
			eventId = "TT-" + userId + "-" + ts + "-" + chatSeq;
		}
		return IngestTikTokChat(eventId, userId, nickname, message, "CR_TikTokChat");
	}
	private bool TryHandlePokedexCommand(string rawInput, string senderName, string senderId, string platform)
	{
		if (string.IsNullOrWhiteSpace(rawInput)) return false;
		string cleaned = Regex.Replace(rawInput, INVISIBLE_CHAR, string.Empty).Trim();
		Match m = _pokedexCmdRegex.Match(cleaned);
		if (!m.Success) return false;

		string whoKey = (!string.IsNullOrEmpty(platform) ? platform : "twitch") + "|" +
			(!string.IsNullOrEmpty(senderId) ? senderId : (senderName ?? "viewer"));
		long now = GetTime();
		lock (_pokedexCmdGate)
		{
			long lastAt;
			if (_pokedexCmdCooldowns.TryGetValue(whoKey, out lastAt) && (now - lastAt) < POKEDEX_CMD_COOLDOWN_SECONDS)
				return true;
			_pokedexCmdCooldowns[whoKey] = now;
			if (_pokedexCmdCooldowns.Count > 250)
			{
				foreach (var k in _pokedexCmdCooldowns.Where(kv => (now - kv.Value) >= 60).Select(kv => kv.Key).ToList())
					_pokedexCmdCooldowns.Remove(k);
			}
		}

		string target = null;
		if (m.Groups.Count > 2 && !string.IsNullOrWhiteSpace(m.Groups[2].Value))
		{
			string argPart = m.Groups[2].Value.Trim();
			int sp = argPart.IndexOf(' ');
			target = (sp > 0 ? argPart.Substring(0, sp) : argPart).TrimStart('@').Trim();
		}
		if (string.IsNullOrEmpty(target))
			target = (senderName ?? senderId ?? "Viewer").Trim().TrimStart('@');
		if (string.IsNullOrEmpty(target))
			return true;

		string apiBase = (_pokedexApiBase ?? "http://127.0.0.1:8765").TrimEnd('/');
		string url = apiBase + "/api/trainer/" + Uri.EscapeDataString(target) + "?format=chat";
		string replyText = null;
		try
		{
			var req = (HttpWebRequest)WebRequest.Create(url);
			req.Method = "GET";
			req.Timeout = 1500;
			req.ReadWriteTimeout = 1500;
			req.KeepAlive = false;
			using (var resp = (HttpWebResponse)req.GetResponse())
			using (var stream = resp.GetResponseStream())
			using (var reader = new StreamReader(stream, Encoding.UTF8))
			{
				replyText = (reader.ReadToEnd() ?? string.Empty).Trim();
			}
		}
		catch (Exception ex)
		{
			CPH.LogWarn($"TrackerConnect: Pokedex lookup failed ({ex.GetType().Name}: {ex.Message})");
			return true;
		}

		if (string.IsNullOrEmpty(replyText))
			return true;

		bool isTikTok = !string.IsNullOrEmpty(platform) && platform.Equals(PLATFORM_TIKTOK, StringComparison.OrdinalIgnoreCase);
		// Include direct clickable GitHub Pages URL on Twitch/YouTube; never post URLs in TikTok chat.
		if (!isTikTok)
		{
			bool hasTeam = replyText.IndexOf("hasn't caught any", StringComparison.OrdinalIgnoreCase) < 0;
			string link = hasTeam
				? (POKEDEX_PAGES_URL + "?trainer=" + Uri.EscapeDataString(target))
				: POKEDEX_PAGES_URL;
			replyText = replyText + " — " + link;
		}
		else
		{
			replyText = replyText + " | Full Dex in bio!";
		}

		if (IsTestMode())
		{
			CPH.LogInfo($"TrackerConnect: TEST MODE suppressed !team/!dex reply ({platform}): {replyText}");
			return true;
		}

		SendChatMessage(replyText, platform);
		return true;
	}
#if STANDALONE
	public void SetPokedexApiBaseForTest(string url) { _pokedexApiBase = url; }
#endif
	private bool TikFinityPush(string msg)
	{
		try
		{
			string payload = JsonConvert.SerializeObject(new
			{
				action = "sendChatbotMessage",
				args = new Dictionary<string, object> { ["message"] = msg }
			});
			CPH.WebsocketBroadcastJson(payload);
			CPH.LogInfo($"TrackerConnect: pushed to TikTok chat: {msg}");
			return true;
		}
		catch (Exception ex)
		{
			CPH.LogWarn($"TrackerConnect: TikFinity push failed ({ex.Message})");
			return false;
		}
	}
}
