using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace LocalServer;

internal static class ClientCredentialStore
{
    // The PC SDK's V5 session uses the stable legacy UID, independently of the selected save.
    private static readonly Regex V5Token = new(
        @"\A[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}\.2174928301\z",
        RegexOptions.CultureInvariant);

    internal sealed record CleanupResult(int RemovedAccounts, bool ClearedSdkToken, bool ClearedMixToken, string? BackupDirectory);

    private sealed record Edit(string FileName, FileStream Stream, byte[] Original, byte[] Updated);

    internal static CleanupResult ClearCurrentUser()
    {
        var profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
            "AppData", "LocalLow", "yongshi", "AetherGazer");
        var backupRoot = Path.Combine(AppConfigManager.LocalAppDataDir, "archive", "sdk-credentials");
        return ClearV5(profile, backupRoot, EnsureClientStopped);
    }

    internal static CleanupResult ClearV5(string profile, string backupRoot, Action ensureClientStopped)
    {
        ensureClientStopped();
        using var sdk = OpenCache(profile, "ys_prefs.json");
        using var mix = OpenCache(profile, "ys_mix_prefs.json");
        var edits = new List<Edit>();
        int removedAccounts = 0;
        bool clearedSdkToken = false;
        bool clearedMixToken = false;

        if (sdk is not null)
        {
            byte[] original = Read(sdk);
            var preferences = Parse(original);
            if (preferences["YS_SDK_ACCOUNT"] is JsonNode accountList)
            {
                if (accountList is not JsonValue value || !value.TryGetValue(out string? encoded) ||
                    ParseJson(encoded) is not JsonArray accounts)
                    throw new InvalidDataException("游戏 SDK 账号列表格式无法识别。");

                for (int index = accounts.Count - 1; index >= 0; index--)
                {
                    if (accounts[index] is JsonObject account && IsV5(account["token"]))
                    {
                        accounts.RemoveAt(index);
                        removedAccounts++;
                    }
                }
                if (removedAccounts > 0)
                    preferences["YS_SDK_ACCOUNT"] = accounts.ToJsonString();
            }
            clearedSdkToken = ClearToken(preferences, "YS_SDK_TOKEN_KEY");
            if (removedAccounts > 0 || clearedSdkToken)
                edits.Add(new("ys_prefs.json", sdk, original, Encode(preferences, original)));
        }

        if (mix is not null)
        {
            byte[] original = Read(mix);
            var preferences = Parse(original);
            clearedMixToken = ClearToken(preferences, "MIX_TOKEN");
            if (clearedMixToken)
                edits.Add(new("ys_mix_prefs.json", mix, original, Encode(preferences, original)));
        }

        if (edits.Count == 0)
            return new(0, false, false, null);

        string backup = Path.Combine(backupRoot, $"{DateTime.UtcNow:yyyyMMdd_HHmmss}_{Guid.NewGuid():N}");
        Directory.CreateDirectory(backup);
        foreach (var edit in edits)
        {
            byte[] protectedBytes = Protect(edit.Original);
            string path = Path.Combine(backup, edit.FileName + ".dpapi");
            using (var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                file.Write(protectedBytes);
                file.Flush(flushToDisk: true);
            }
            if (!File.ReadAllBytes(path).AsSpan().SequenceEqual(protectedBytes))
                throw new IOException("凭据加密备份校验失败。");
        }

        ensureClientStopped();
        var attempted = new List<Edit>();
        try
        {
            foreach (var edit in edits)
            {
                attempted.Add(edit);
                Write(edit.Stream, edit.Updated);
                if (!Read(edit.Stream).AsSpan().SequenceEqual(edit.Updated))
                    throw new IOException("凭据清理后的文件校验失败。");
            }
        }
        catch (Exception failure)
        {
            bool restored = true;
            foreach (var edit in attempted)
            {
                try { Write(edit.Stream, edit.Original); }
                catch (IOException) { restored = false; }
            }
            if (!restored)
                throw new IOException($"凭据清理失败，部分文件未能恢复。加密备份位于 {backup}", failure);
            throw;
        }
        return new(removedAccounts, clearedSdkToken, clearedMixToken, backup);
    }

    private static void EnsureClientStopped()
    {
        var processes = System.Diagnostics.Process.GetProcessesByName("AetherGazer");
        foreach (var process in processes) process.Dispose();
        if (processes.Length > 0)
            throw new InvalidOperationException("请先关闭游戏，再清理本地登录凭据。");
    }

    private static FileStream? OpenCache(string directory, string name)
    {
        try { return new(Path.Combine(directory, name), FileMode.Open, FileAccess.ReadWrite, FileShare.Read); }
        catch (FileNotFoundException) { return null; }
        catch (DirectoryNotFoundException) { return null; }
    }

    private static byte[] Read(FileStream file)
    {
        file.Position = 0;
        var bytes = new byte[checked((int)file.Length)];
        file.ReadExactly(bytes);
        return bytes;
    }

    private static void Write(FileStream file, byte[] bytes)
    {
        file.Position = 0;
        file.Write(bytes);
        file.SetLength(bytes.Length);
        file.Flush(flushToDisk: true);
    }

    private static readonly byte[] Utf8Bom = [0xef, 0xbb, 0xbf];

    private static JsonObject Parse(byte[] bytes)
    {
        try
        {
            var data = bytes.AsSpan();
            return JsonNode.Parse(data.StartsWith(Utf8Bom) ? data[Utf8Bom.Length..] : data) as JsonObject
                ?? throw new InvalidDataException("游戏登录缓存格式无法识别。");
        }
        catch (System.Text.Json.JsonException)
        {
            throw new InvalidDataException("游戏登录缓存 JSON 无法解析。");
        }
    }

    private static JsonNode? ParseJson(string? value)
    {
        if (value is null) return null;
        try { return JsonNode.Parse(value); }
        catch (System.Text.Json.JsonException)
        {
            throw new InvalidDataException("游戏 SDK 账号列表无法解析。");
        }
    }

    private static byte[] Encode(JsonObject value, byte[] original)
    {
        byte[] bytes = System.Text.Encoding.UTF8.GetBytes(value.ToJsonString());
        return original.AsSpan().StartsWith(Utf8Bom) ? [.. Utf8Bom, .. bytes] : bytes;
    }

    private static bool IsV5(JsonNode? node) =>
        node is JsonValue value && value.TryGetValue(out string? text) && text is not null && V5Token.IsMatch(text);

    private static bool ClearToken(JsonObject preferences, string key)
    {
        if (!IsV5(preferences[key])) return false;
        preferences[key] = "";
        return true;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct DataBlob
    {
        public int Length;
        public IntPtr Bytes;
    }

    [DllImport("crypt32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CryptProtectData(in DataBlob input, IntPtr description, IntPtr entropy,
        IntPtr reserved, IntPtr prompt, int flags, out DataBlob output);

    [DllImport("kernel32.dll")]
    private static extern IntPtr LocalFree(IntPtr memory);

    private static byte[] Protect(byte[] bytes)
    {
        var input = new DataBlob { Length = bytes.Length, Bytes = Marshal.AllocHGlobal(bytes.Length) };
        try
        {
            Marshal.Copy(bytes, 0, input.Bytes, bytes.Length);
            const int UiForbidden = 1;
            if (!CryptProtectData(in input, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, UiForbidden, out var output))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "无法加密备份游戏登录凭据。");
            try
            {
                var result = new byte[output.Length];
                Marshal.Copy(output.Bytes, result, 0, result.Length);
                return result;
            }
            finally { _ = LocalFree(output.Bytes); }
        }
        finally { Marshal.FreeHGlobal(input.Bytes); }
    }
}
