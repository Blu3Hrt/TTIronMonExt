using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Newtonsoft.Json;

public static class CPH
{
    public static readonly object LogLock = new object();
    public static readonly List<string> Warnings = new List<string>();
    public static readonly List<string> TwitchMessages = new List<string>();
    public static readonly List<string> YouTubeMessages = new List<string>();
    public static readonly List<string> TikTokPushes = new List<string>();
    public static readonly List<string> FulfilledRedemptions = new List<string>();
    public static readonly List<string> CancelledRedemptions = new List<string>();
    public static readonly Dictionary<string, string> GlobalVarsSet = new Dictionary<string, string>();
    public static string DataFolderOverride = "";
    public static bool TestMode = false;
    public static bool ThrowOnTestMode = false;
    public static bool FailTikTokPush = false;
    public static List<dynamic> RewardsToReturn = new List<dynamic>();

    public static void ResetCaptures()
    {
        lock (LogLock)
        {
            Warnings.Clear();
            TwitchMessages.Clear();
            YouTubeMessages.Clear();
            TikTokPushes.Clear();
            FulfilledRedemptions.Clear();
            CancelledRedemptions.Clear();
            GlobalVarsSet.Clear();
        }
    }

    public static void LogInfo(string msg) { }
    public static void LogWarn(string msg) { lock (LogLock) { Warnings.Add(msg); } }
    public static void LogDebug(string msg) { }
    public static void SendMessage(string msg, bool bot) { lock (LogLock) { TwitchMessages.Add(msg); } }
    public static void SendYouTubeMessage(string msg, bool bot) { lock (LogLock) { YouTubeMessages.Add(msg); } }
    public static void SetGlobalVar(string name, object value) { lock (LogLock) { GlobalVarsSet[name] = value?.ToString() ?? ""; } }
    public static T GetGlobalVar<T>(string name, bool persisted)
    {
        if (name == "connectionDataFolder" && typeof(T) == typeof(string))
            return (T)(object)DataFolderOverride;
        if (name == "TrackerConnect.TestMode" && typeof(T) == typeof(bool))
        {
            if (ThrowOnTestMode) throw new InvalidOperationException("simulated db error");
            return (T)(object)TestMode;
        }
        return default(T);
    }
    public static void WebsocketBroadcastJson(string payload)
    {
        if (FailTikTokPush) throw new IOException("simulated tikfinity disconnect");
        lock (LogLock) { TikTokPushes.Add(payload); }
    }
    public static bool TwitchRedemptionCancel(string rewardId, string redemptionId)
    {
        lock (LogLock) { CancelledRedemptions.Add(rewardId + "|" + redemptionId); }
        return true;
    }
    public static bool TwitchRedemptionFulfill(string rewardId, string redemptionId)
    {
        lock (LogLock) { FulfilledRedemptions.Add(rewardId + "|" + redemptionId); }
        return true;
    }
    public static void EnableCommand(string commandId) { }
    public static List<dynamic> TwitchGetRewards() { return RewardsToReturn; }
}

public class DummyReward
{
    public string Id { get; set; }
    public string Title { get; set; }
}

public class ClientStressTest
{
    private const string FAV1 = "c7170e45-f380-41da-9627-207a699965cd";
    private const string FAV2 = "0a00ed31-5c31-4466-bbfe-08d85016a148";
    private const string FAV3 = "69b26567-80ef-41f1-bfc7-18557c3539a2";
    private const string BALL_UNTIL = "a33bb633-131a-4cf1-b484-e930ccf8af2d";
    private const string BALL_ONCE = "03b28eaa-20f1-4850-bd7f-7fd13bd92582";

    static void Assert(bool cond, string msg)
    {
        if (!cond) throw new Exception("ASSERT FAILED: " + msg);
        Console.WriteLine("  PASS: " + msg);
    }

    static List<CPHInline.Request> ReadReqs(string path)
    {
        using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
        using (var sr = new StreamReader(fs))
        {
            var text = sr.ReadToEnd();
            return JsonConvert.DeserializeObject<List<CPHInline.Request>>(text) ?? new List<CPHInline.Request>();
        }
    }

    static void WriteResps(string path, List<CPHInline.Response> resps)
    {
        File.WriteAllText(path, JsonConvert.SerializeObject(resps));
    }

    static int Now() => (int)(DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds;

    public static int Main()
    {
        string tmpDir = Path.Combine(Path.GetTempPath(), "ttironmon_test_" + Guid.NewGuid().ToString("N").Substring(0, 8));
        Directory.CreateDirectory(tmpDir);
        string reqPath = Path.Combine(tmpDir, "Tracker-Requests.json");
        string respPath = Path.Combine(tmpDir, "Tracker-Responses.json");
        CPH.DataFolderOverride = tmpDir;
        CPH.TestMode = false;
        CPH.ThrowOnTestMode = false;
        CPH.FailTikTokPush = false;

        // Pre-seed a fresh pending gift AND a stale 10-minute-old request on disk to test startup recovery
        int t0 = Now();
        File.WriteAllText(reqPath, JsonConvert.SerializeObject(new List<CPHInline.Request>
        {
            new CPHInline.Request { GUID = "RECOVER-FRESH", EventKey = "CR_TikTokGift", CreatedAt = t0 - 10, Username = "EarlyViewer", Platform = "tiktok", Args = new Dictionary<string, object> { ["GiftName"] = "Money Gun" } },
            new CPHInline.Request { GUID = "RECOVER-STALE", EventKey = "CR_TikTokChat", CreatedAt = t0 - 900, Username = "OldViewer", Platform = "tiktok", Args = new Dictionary<string, object> { ["Input"] = "old" } },
            new CPHInline.Request { GUID = "RECOVER-TS", EventKey = "TS_Start", CreatedAt = t0 - 5, Username = "Internal", Platform = "None", Args = new Dictionary<string, object>() }
        }));

        // Empty TwitchGetRewards at startup should NOT emit TS_GetRewardsList
        CPH.RewardsToReturn = new List<dynamic>();

        var client = new CPHInline();
        try
        {
            Console.WriteLine("1. Startup recovery, empty-rewards guard & concurrent Init():");
            Parallel.For(0, 16, i => client.Init());
            var initReqs = ReadReqs(reqPath);
            Assert(initReqs.Count(r => r.EventKey == "TS_Start") == 1, "exactly 1 TS_Start across 16 concurrent Init() calls");
            Assert(initReqs.Count(r => r.EventKey == "TS_GetRewardsList") == 0, "empty TwitchGetRewards skips TS_GetRewardsList");
            Assert(initReqs.Any(r => r.GUID == "RECOVER-FRESH"), "fresh pending request recovered on startup");
            Assert(!initReqs.Any(r => r.GUID == "RECOVER-STALE"), "stale (>300s) request NOT recovered on startup");
            Assert(!initReqs.Any(r => r.GUID == "RECOVER-TS"), "old TS_* request NOT recovered on startup");

            Console.WriteLine("2. Handshake TS_Start + TS_UpdateEvents + non-empty TS_GetRewardsList:");
            CPH.RewardsToReturn = new List<dynamic> { new DummyReward { Id = FAV1, Title = "Fav #1" } };
            string startGuid = initReqs.First(r => r.EventKey == "TS_Start").GUID;
            string updGuid = initReqs.First(r => r.EventKey == "TS_UpdateEvents").GUID;
            WriteResps(respPath, new List<CPHInline.Response>
            {
                new CPHInline.Response { GUID = startGuid, EventKey = "TS_Start", StatusCode = 200, Message = "Complete", Platform = "" },
                new CPHInline.Response { GUID = "RECOVER-FRESH", EventKey = "CR_TikTokGift", StatusCode = 208, Message = "", Platform = "tiktok" },
                new CPHInline.Response
                {
                    GUID = updGuid, EventKey = "TS_UpdateEvents", StatusCode = 200, Message = "", Platform = "",
                    AdditionalInfo = new Dictionary<string, object>
                    {
                        ["AllowedEvents"] = string.Join(",", FAV1, FAV2, FAV3, BALL_UNTIL, BALL_ONCE, "pokemon", "bst"),
                        ["CommandRoles"] = "Broadcaster,Moderator"
                    }
                }
            });
            client.ReadResponsesFromInbound();
            Assert(ReadReqs(reqPath).Count == 0, "all handshake + recovered requests drained");

            Console.WriteLine("3. Execute() routing, Twitch command roles, 7TV strip & platformless gift guard:");
            // Twitch event that happens to carry a 'giftName' arg MUST NOT hijack to TikTok!
            client.args = new Dictionary<string, object>
            {
                ["userType"] = "twitch",
                ["user"] = "RStarphoenix",
                ["rewardId"] = FAV1,
                ["rewardName"] = "Ironmon: Change Starter Favorite #1",
                ["redemptionId"] = "redemp-fav1-001",
                ["rawInput"] = "Magmar",
                ["giftName"] = "ShouldBeIgnoredBecauseTwitch",
                ["counter"] = "1"
            };
            client.Execute();
            client.Execute(); // duplicate redemption ignored

            // Command with empty BroadcastUserId & UserId MUST NOT match Broadcaster role
            client.args = new Dictionary<string, object>
            {
                ["userType"] = "twitch",
                ["user"] = "Anon",
                ["userId"] = "",
                ["broadcastUserId"] = "",
                ["commandId"] = "cmd-1",
                ["rawInput"] = "!pokemon pikachu",
                ["isModerator"] = "False"
            };
            client.Execute();

            // Command from Moderator with 7TV invisible char succeeds
            client.args = new Dictionary<string, object>
            {
                ["userType"] = "twitch",
                ["user"] = "ModUser",
                ["userId"] = "42",
                ["broadcastUserId"] = "1",
                ["commandId"] = "cmd-1",
                ["rawInput"] = "!pokemon Gengar \U000E0000",
                ["isModerator"] = "true"
            };
            client.Execute();

            // TikTok combo gifts WITH identical timestamp should get distinct GUIDs (no collapse!)
            client.args = new Dictionary<string, object>
            {
                ["userId"] = "6874038957639320582",
                ["nickname"] = "TikTokViewer",
                ["giftName"] = "Money Gun",
                ["timestamp"] = "1797000000",
                ["repeatCount"] = "1"
            };
            client.Execute();
            client.args = new Dictionary<string, object>
            {
                ["userId"] = "6874038957639320582",
                ["nickname"] = "TikTokViewer",
                ["giftName"] = "Money Gun",
                ["timestamp"] = "1797000000",
                ["repeatCount"] = "2"
            };
            client.Execute();

            // TikTok chat with emoji near 120-char boundary (UTF-16 surrogate safety)
            client.args = new Dictionary<string, object>
            {
                ["userId"] = "6874038957639320582",
                ["nickname"] = "TikTokViewer",
                ["commandParams"] = new string('a', 119) + "\U0001F525"
            };
            client.Execute();

            var queued = ReadReqs(reqPath);
            Assert(queued.Count == 5, $"expected 5 requests (Fav1, Mod !pokemon, 2x combo Money Gun, TT chat), got {queued.Count}");
            var qFav1 = queued.First(r => r.Args.ContainsKey("RewardId"));
            var qCmd = queued.First(r => r.Args.ContainsKey("Command") && r.Platform == "twitch");
            var qGifts = queued.Where(r => r.EventKey == "CR_TikTokGift").ToList();
            var qChat = queued.First(r => r.EventKey == "CR_TikTokChat");
            Assert(qFav1.Args["Input"].ToString() == "Magmar", "Fav1 routed via Execute() despite stray giftName arg");
            Assert(qCmd.Args["Input"].ToString().Trim() == "Gengar", "Moderator command accepted and 7TV invisible char stripped");
            Assert(qGifts.Count == 2 && qGifts[0].GUID != qGifts[1].GUID, "same-timestamp combo gifts receive unique GUIDs");
            Assert(qChat.Args["Input"].ToString().Length == 119, "UTF-16 surrogate pair not bisected at 120-char cap");

            Console.WriteLine("4. AutoComplete=false, GlobalVars null safety, Cancel, IsTestMode & live guard:");
            CPH.ResetCaptures();
            // First: 200 with AutoComplete = "false" (string!) must NOT fulfill or lock out redemption
            WriteResps(respPath, new List<CPHInline.Response>
            {
                new CPHInline.Response
                {
                    GUID = qFav1.GUID, EventKey = "CR_ChangeFavoriteOne", StatusCode = 200, Platform = "twitch",
                    Message = "Invalid pokemon typo.",
                    AdditionalInfo = new Dictionary<string, object> { ["RewardId"] = FAV1, ["RedemptionId"] = "redemp-fav1-001", ["AutoComplete"] = "false" },
                    GlobalVars = new Dictionary<string, object> { ["NullKey"] = null, ["OkKey"] = "okVal" }
                }
            });
            client.ReadResponsesFromInbound();
            Assert(CPH.FulfilledRedemptions.Count == 0, "AutoComplete='false' does NOT fulfill redemption");
            Assert(CPH.GlobalVarsSet.ContainsKey("OkKey") && CPH.GlobalVarsSet["OkKey"] == "okVal", "null GlobalVars value does not abort loop");

            // Now a 400 cancel for the SAME redemption MUST still succeed (wasn't locked out by AutoComplete=false!)
            WriteResps(respPath, new List<CPHInline.Response>
            {
                new CPHInline.Response
                {
                    GUID = Guid.NewGuid().ToString(), EventKey = "CR_ChangeFavoriteOne", StatusCode = 400, Platform = "twitch",
                    Message = "",
                    AdditionalInfo = new Dictionary<string, object> { ["RewardId"] = FAV1, ["RedemptionId"] = "redemp-fav1-001" }
                },
                // Synthetic unknown redemption must be rejected by _liveRedemptions
                new CPHInline.Response
                {
                    GUID = Guid.NewGuid().ToString(), EventKey = "CR_ChangeFavoriteTwo", StatusCode = 200, Platform = "twitch",
                    Message = "",
                    AdditionalInfo = new Dictionary<string, object> { ["RewardId"] = FAV2, ["RedemptionId"] = "synthetic-never-seen" }
                }
            });
            client.ReadResponsesFromInbound();
            Assert(CPH.CancelledRedemptions.Count == 1, "redemption cancelled cleanly after prior AutoComplete=false");
            Assert(CPH.FulfilledRedemptions.Count == 0, "synthetic redemption rejected by _liveRedemptions guard");

            // IsTestMode fail-closed test (exception from GetGlobalVar => suppressed)
            client.args = new Dictionary<string, object>
            {
                ["userType"] = "twitch", ["user"] = "Tester", ["rewardId"] = FAV2,
                ["rewardName"] = "Fav2", ["redemptionId"] = "redemp-testmode-1", ["rawInput"] = "Eevee"
            };
            client.Execute();
            var qTestMode = ReadReqs(reqPath).First(r => r.Args.ContainsKey("RedemptionId") && r.Args["RedemptionId"].ToString() == "redemp-testmode-1");
            CPH.ThrowOnTestMode = true;
            WriteResps(respPath, new List<CPHInline.Response>
            {
                new CPHInline.Response
                {
                    GUID = qTestMode.GUID, EventKey = "CR_ChangeFavoriteTwo", StatusCode = 200, Platform = "twitch",
                    Message = "Favorite #2 changed to Eevee.",
                    AdditionalInfo = new Dictionary<string, object> { ["RewardId"] = FAV2, ["RedemptionId"] = "redemp-testmode-1", ["AutoComplete"] = true }
                }
            });
            client.ReadResponsesFromInbound();
            Assert(CPH.FulfilledRedemptions.Count == 0, "IsTestMode fails closed when GetGlobalVar throws");
            CPH.ThrowOnTestMode = false;

            Console.WriteLine("5. SplitMessageIntoChunks exact boundaries, !ball preservation & push-key failure safety:");
            var chunks1 = CPHInline.SplitMessageIntoChunks("123456789 a", 10);
            Assert(chunks1.All(c => c.Length <= 10) && chunks1.Count == 2, "chunk boundary never overflows chunkSize");
            var chunks2 = CPHInline.SplitMessageIntoChunks(new string('x', 25), 10);
            Assert(chunks2.All(c => c.Length <= 10) && chunks2.Count == 3, "oversized single word splits cleanly");

            // Continuation chunk starting with '!ball' must NOT lose its '!'
            CPH.ResetCaptures();
            string longPrompt = new string('w', 135) + " !ball left";
            WriteResps(respPath, new List<CPHInline.Response>
            {
                new CPHInline.Response { GUID = "EXT-LONG-1", EventKey = "CR_TikTokReply", StatusCode = 200, Platform = "TikTok", Message = longPrompt }
            });
            client.ReadResponsesFromInbound();
            Assert(CPH.TikTokPushes.Count == 2 && CPH.TikTokPushes[1].Contains("!ball left"), "continuation chunk preserves leading '!ball'");

            // Failed TikTok push must NOT burn pushKey permanently
            CPH.ResetCaptures();
            CPH.FailTikTokPush = true;
            WriteResps(respPath, new List<CPHInline.Response>
            {
                new CPHInline.Response { GUID = "EXT-RETRY-1", EventKey = "CR_TikTokReply", StatusCode = 200, Platform = "TikTok", Message = "Retryable message" }
            });
            client.ReadResponsesFromInbound();
            Assert(CPH.TikTokPushes.Count == 0, "failed TikTok push emits nothing");
            CPH.FailTikTokPush = false;
            WriteResps(respPath, new List<CPHInline.Response>
            {
                new CPHInline.Response { GUID = "EXT-RETRY-1B", EventKey = "CR_TikTokReply", StatusCode = 200, Platform = "TikTok", Message = "Retryable message 2" }
            });
            client.ReadResponsesFromInbound();
            Assert(CPH.TikTokPushes.Count == 1, "subsequent TikTok push succeeds after transient failure");

            Console.WriteLine("6. Seed reset grace window (measured from TS_Stop) + unchanged stale file skip:");
            WriteResps(respPath, new List<CPHInline.Response>
            {
                new CPHInline.Response { GUID = Guid.NewGuid().ToString(), EventKey = "TS_Stop", StatusCode = 102, Message = "", Platform = "" }
            });
            client.ReadResponsesFromInbound();
            // Right after TS_Stop (within 30s grace), TikTok chat IS accepted
            client.args = new Dictionary<string, object> { ["userId"] = "u1", ["nickname"] = "V1", ["commandParams"] = "!ball left" };
            client.Execute();
            Assert(ReadReqs(reqPath).Any(r => r.EventKey == "CR_TikTokChat" && r.Args["Input"].ToString() == "!ball left"),
                "TikTok chat accepted within 30s grace window after TS_Stop");

            // Drain remaining requests so stress test starts clean
            var drainList = ReadReqs(reqPath).Select(r => new CPHInline.Response { GUID = r.GUID, EventKey = r.EventKey, StatusCode = 208, Platform = r.Platform }).ToList();
            WriteResps(respPath, drainList);
            client.ReadResponsesFromInbound();

            Console.WriteLine("7. Heavy multi-threaded stress test (8 threads x 60 events + concurrent polling & seed resets):");
            var cts = new CancellationTokenSource();
            var pollerTask = Task.Run(() =>
            {
                int tick = 0;
                while (!cts.IsCancellationRequested)
                {
                    tick++;
                    try
                    {
                        var cur = ReadReqs(reqPath);
                        var resps = cur.Select(r => new CPHInline.Response
                        {
                            GUID = r.GUID,
                            EventKey = string.IsNullOrEmpty(r.EventKey) ? "CR_ChangeFavoriteOne" : r.EventKey,
                            StatusCode = r.EventKey == "TS_Start" ? 200 : 208,
                            Message = r.EventKey == "TS_Start" ? "Complete" : "",
                            Platform = r.Platform ?? ""
                        }).ToList();
                        if (tick % 10 == 0)
                            resps.Add(new CPHInline.Response { GUID = Guid.NewGuid().ToString(), EventKey = "TS_Stop", StatusCode = 102, Message = "", Platform = "" });
                        if (tick % 10 == 5)
                            resps.Add(new CPHInline.Response { GUID = Guid.NewGuid().ToString(), EventKey = "TS_Start", StatusCode = 102, Message = "", Platform = "" });
                        WriteResps(respPath, resps);
                    }
                    catch { }
                    client.ReadResponsesFromInbound();
                    Thread.Sleep(5);
                }
            });

            var workers = Enumerable.Range(0, 8).Select(t => Task.Run(() =>
            {
                for (int i = 0; i < 60; i++)
                {
                    if ((t + i) % 3 == 0)
                    {
                        client.ProcessChannelRedeemEvent(new CPHInline.Vars(new Dictionary<string, object>
                        {
                            ["userType"] = "twitch",
                            ["user"] = "User" + t,
                            ["rewardId"] = FAV1,
                            ["rewardName"] = "Fav1",
                            ["redemptionId"] = $"stress-{t}-{i}",
                            ["rawInput"] = "Pikachu"
                        }));
                    }
                    else if ((t + i) % 3 == 1)
                    {
                        client.HandleTikFinity(new Dictionary<string, object>
                        {
                            ["userId"] = "tt" + t,
                            ["nickname"] = "TT" + t,
                            ["giftName"] = "Boxing Gloves",
                            ["repeatCount"] = "1"
                        });
                    }
                    else
                    {
                        client.HandleTikFinity(new Dictionary<string, object>
                        {
                            ["userId"] = "tt" + t,
                            ["nickname"] = "TT" + t,
                            ["commandParams"] = "!ball left"
                        });
                    }
                }
            })).ToArray();

            bool finished = Task.WaitAll(workers, TimeSpan.FromSeconds(20));
            cts.Cancel();
            pollerTask.Wait(TimeSpan.FromSeconds(5));
            Assert(finished, "all 8 stress worker threads finished without hanging or deadlocking");

            Console.WriteLine("8. !team and !dex commands (Twitch with URL, TikTok URL-free, cooldown):");
            var mockHttp = new TcpListener(IPAddress.Loopback, 0);
            mockHttp.Start();
            int mockPort = ((IPEndPoint)mockHttp.LocalEndpoint).Port;
            var mockCts = new CancellationTokenSource();
            var mockTask = Task.Run(() => {
                while (!mockCts.IsCancellationRequested)
                {
                    try
                    {
                        if (!mockHttp.Pending()) { Thread.Sleep(10); continue; }
                        using (var tcp = mockHttp.AcceptTcpClient())
                        using (var ns = tcp.GetStream())
                        using (var reader = new StreamReader(ns, Encoding.UTF8, false, 1024, true))
                        {
                            string reqLine = reader.ReadLine() ?? "";
                            while (!string.IsNullOrEmpty(reader.ReadLine())) { }
                            string trainer = "Viewer";
                            int idx = reqLine.IndexOf("/api/trainer/", StringComparison.Ordinal);
                            if (idx >= 0)
                            {
                                string rest = reqLine.Substring(idx + "/api/trainer/".Length);
                                int q = rest.IndexOf('?');
                                if (q > 0) rest = rest.Substring(0, q);
                                trainer = Uri.UnescapeDataString(rest);
                            }
                            string body = $"@{trainer}'s Team (BST 1200): ★Rayquaza, Gengar | Dex: 2/386 | Shinies: 1";
                            byte[] bodyBytes = Encoding.UTF8.GetBytes(body);
                            string header = "HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: " + bodyBytes.Length + "\r\nConnection: close\r\n\r\n";
                            byte[] hdrBytes = Encoding.ASCII.GetBytes(header);
                            ns.Write(hdrBytes, 0, hdrBytes.Length);
                            ns.Write(bodyBytes, 0, bodyBytes.Length);
                        }
                    }
                    catch { }
                }
            });
            try
            {
                client.SetPokedexApiBaseForTest("http://127.0.0.1:" + mockPort);
                lock (CPH.LogLock) { CPH.TwitchMessages.Clear(); CPH.TikTokPushes.Clear(); }

                // Twitch !team (works even when tracker disconnected!) -> includes GitHub Pages link
                client.args = new Dictionary<string, object>
                {
                    ["commandId"] = "0f58bcaf-4a93-442b-b66d-774ee5ba954d",
                    ["userType"] = "twitch",
                    ["user"] = "AshTwitch",
                    ["userId"] = "tw-ash",
                    ["rawInput"] = "!team"
                };
                client.Execute();
                string twReply;
                int twCountBefore;
                lock (CPH.LogLock)
                {
                    twReply = CPH.TwitchMessages.LastOrDefault() ?? "";
                    twCountBefore = CPH.TwitchMessages.Count;
                }
                Assert(twReply.Contains("@AshTwitch's Team") && twReply.Contains("https://blu3hrt.github.io/TTIronMonExt/?trainer=AshTwitch"),
                    "Twitch !team replies with team summary and clickable GitHub Pages link");

                // Immediate repeat by same Twitch user -> blocked by 5s cooldown
                client.Execute();
                int twCountAfter;
                lock (CPH.LogLock) { twCountAfter = CPH.TwitchMessages.Count; }
                Assert(twCountAfter == twCountBefore, "Twitch !team enforces 5s per-user cooldown");

                // TikTok !dex @Misty -> replies via TikFinityPush with NO external URL
                client.args = new Dictionary<string, object>
                {
                    ["userId"] = "tt-brock",
                    ["nickname"] = "BrockTT",
                    ["commandParams"] = "!dex @Misty"
                };
                client.Execute();
                string ttPayload;
                lock (CPH.LogLock) { ttPayload = CPH.TikTokPushes.LastOrDefault() ?? ""; }
                Assert(ttPayload.Contains("@Misty's Team") && ttPayload.Contains("Full Dex in bio!") && !ttPayload.Contains("http://") && !ttPayload.Contains("https://") && !ttPayload.Contains("github.io"),
                    "TikTok !dex @Misty replies via TikFinityPush with 'Full Dex in bio!' and zero external URLs");
            }
            finally
            {
                mockCts.Cancel();
                mockHttp.Stop();
                try { mockTask.Wait(1000); } catch { }
            }

            Console.WriteLine("9. Clean Dispose() without hang:");
            var disposeTask = Task.Run(() => client.Dispose());
            Assert(disposeTask.Wait(TimeSpan.FromSeconds(3)), "Dispose() returned cleanly in < 3s");

            Console.WriteLine("\nALL C# TESTS PASSED!");
            return 0;
        }
        finally
        {
            try { Directory.Delete(tmpDir, true); } catch { }
        }
    }
}
