// Compile-only stub for Streamer.bot's CPH API surface.
using System;
using System.Collections.Generic;
using System.Threading.Tasks;

public static class CPH
{
    public static void LogInfo(string msg) { }
    public static void LogWarn(string msg) { }
    public static void LogDebug(string msg) { }
    public static void SendMessage(string msg, bool bot) { }
    public static void SendYouTubeMessage(string msg, bool bot) { }
    public static void SetGlobalVar(string name, object value) { }
    public static T GetGlobalVar<T>(string name, bool persisted) { return default(T); }
    public static void WebsocketBroadcastJson(string payload) { }
    public static bool TwitchRedemptionCancel(string rewardId, string redemptionId) { return true; }
    public static bool TwitchRedemptionFulfill(string rewardId, string redemptionId) { return true; }
    public static void EnableCommand(string commandId) { }
    public static List<dynamic> TwitchGetRewards() { return new List<dynamic>(); }
}
