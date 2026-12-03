using System;
using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace LocalServer;

public enum CloseActionPreference
{
    Ask,
    KillServer,
    KeepServer
}

public static class AppConfigManager
{
    private static CloseActionPreference _closeAction = CloseActionPreference.Ask;
    public static CloseActionPreference CloseAction
    {
        get => _closeAction;
        set => _closeAction = value;
    }

    private static bool _hasCompletedInitialSplash = false;
    public static bool HasCompletedInitialSplash
    {
        get => _hasCompletedInitialSplash;
        set => _hasCompletedInitialSplash = value;
    }

    private static bool _alwaysPlaySplash = false;
    public static bool AlwaysPlaySplash
    {
        get => _alwaysPlaySplash;
        set => _alwaysPlaySplash = value;
    }

    private static string _themeMode = "system";
    public static string ThemeMode
    {
        get => _themeMode;
        set => _themeMode = NormalizeThemeMode(value);
    }

    public static string NormalizeThemeMode(string? raw)
    {
        string val = (raw ?? "").Trim().ToLowerInvariant();
        return val is "light" or "dark" or "system" ? val : "system";
    }

    public static bool ResolveIsDarkTheme()
    {
        if (_themeMode == "dark") return true;
        if (_themeMode == "light") return false;
        try
        {
            object? val = Microsoft.Win32.Registry.GetValue(
                @"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                "AppsUseLightTheme",
                1);
            if (val is int intVal) return intVal == 0;
        }
        catch { }
        return false;
    }

    public static string? CustomServerDir { get; set; }

    public static string LocalAppDataDir
    {
        get
        {
            string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "LocalServer");
            Directory.CreateDirectory(dir);
            return dir;
        }
    }

    public static string ConfigFilePath => Path.Combine(LocalAppDataDir, "server_config.json");
    public static string StateFilePath => Path.Combine(LocalAppDataDir, "server_state.json");

    public static void LoadLifecycleConfig()
    {
        try
        {
            string? srvDir = ServerSupervisor.Instance.FindServerDir();
            string legacyConfig = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TwilightStation", "server_config.json");
            string[] candidates = [
                ConfigFilePath,
                legacyConfig,
                !string.IsNullOrEmpty(srvDir) ? Path.Combine(srvDir, "server_config.json") : ""
            ];

            foreach (var path in candidates)
            {
                if (string.IsNullOrEmpty(path) || !File.Exists(path)) continue;
                string json = File.ReadAllText(path);
                using var doc = JsonDocument.Parse(json);
                if (doc.RootElement.TryGetProperty("lifecycle", out var lcElem) &&
                    lcElem.TryGetProperty("on_close_action", out var actionElem))
                {
                    string action = actionElem.GetString()?.ToLowerInvariant() ?? "";
                    if (action == "kill") _closeAction = CloseActionPreference.KillServer;
                    else if (action == "keep") _closeAction = CloseActionPreference.KeepServer;
                    else _closeAction = CloseActionPreference.Ask;
                    return;
                }
            }
        }
        catch { }
    }

    public static void SaveCloseAction(CloseActionPreference action)
    {
        _closeAction = action;
        try
        {
            string path = ConfigFilePath;
            JsonObject root;
            if (File.Exists(path))
            {
                try
                {
                    string existingJson = File.ReadAllText(path);
                    root = JsonNode.Parse(existingJson)?.AsObject() ?? new JsonObject();
                }
                catch
                {
                    root = new JsonObject();
                }
            }
            else
            {
                root = new JsonObject();
            }

            string actionStr = action switch
            {
                CloseActionPreference.KillServer => "kill",
                CloseActionPreference.KeepServer => "keep",
                _ => "ask"
            };

            var lifecycle = root["lifecycle"] as JsonObject ?? new JsonObject();
            lifecycle["on_close_action"] = actionStr;
            root["lifecycle"] = lifecycle;

            File.WriteAllText(path, root.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
        }
        catch { }
    }

    public static void LoadPresentationConfig()
    {
        try
        {
            string? srvDir = ServerSupervisor.Instance.FindServerDir();
            string legacyConfig = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TwilightStation", "server_config.json");
            string[] candidates = [
                ConfigFilePath,
                legacyConfig,
                !string.IsNullOrEmpty(srvDir) ? Path.Combine(srvDir, "server_config.json") : ""
            ];

            foreach (var path in candidates)
            {
                if (string.IsNullOrEmpty(path) || !File.Exists(path)) continue;
                string json = File.ReadAllText(path);
                using var doc = JsonDocument.Parse(json);
                if (doc.RootElement.TryGetProperty("presentation", out var presElem))
                {
                    if (presElem.TryGetProperty("has_completed_initial_splash", out var hasElem))
                    {
                        _hasCompletedInitialSplash = hasElem.GetBoolean();
                    }
                    if (presElem.TryGetProperty("always_play_splash", out var alwaysElem))
                    {
                        _alwaysPlaySplash = alwaysElem.GetBoolean();
                    }
                    if (presElem.TryGetProperty("theme_mode", out var themeElem))
                    {
                        _themeMode = NormalizeThemeMode(themeElem.GetString());
                    }
                    return;
                }
            }
        }
        catch { }
    }

    public static void SavePresentationConfig(bool hasCompleted, bool alwaysPlay, string? themeMode = null)
    {
        _hasCompletedInitialSplash = hasCompleted;
        _alwaysPlaySplash = alwaysPlay;
        if (!string.IsNullOrWhiteSpace(themeMode))
        {
            _themeMode = NormalizeThemeMode(themeMode);
        }
        try
        {
            string path = ConfigFilePath;
            JsonObject root;
            if (File.Exists(path))
            {
                try
                {
                    string existingJson = File.ReadAllText(path);
                    root = JsonNode.Parse(existingJson)?.AsObject() ?? new JsonObject();
                }
                catch
                {
                    root = new JsonObject();
                }
            }
            else
            {
                root = new JsonObject();
            }

            var presentation = root["presentation"] as JsonObject ?? new JsonObject();
            presentation["has_completed_initial_splash"] = hasCompleted;
            presentation["always_play_splash"] = alwaysPlay;
            presentation["theme_mode"] = _themeMode;
            root["presentation"] = presentation;

            File.WriteAllText(path, root.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
        }
        catch { }
    }

    public static string? LoadCustomServerDir()
    {
        try
        {
            if (File.Exists(ConfigFilePath))
            {
                string json = File.ReadAllText(ConfigFilePath);
                using var doc = JsonDocument.Parse(json);
                if (doc.RootElement.TryGetProperty("paths", out var pathsElem) &&
                    pathsElem.TryGetProperty("server_dir", out var dirElem))
                {
                    string? dir = dirElem.GetString();
                    if (!string.IsNullOrWhiteSpace(dir))
                    {
                        CustomServerDir = dir;
                        return dir;
                    }
                }
            }
        }
        catch { }
        return null;
    }

    public static void SaveCustomServerDir(string? dir)
    {
        CustomServerDir = dir;
        try
        {
            string path = ConfigFilePath;
            JsonObject root = new();
            if (File.Exists(path))
            {
                try { root = JsonNode.Parse(File.ReadAllText(path))?.AsObject() ?? new JsonObject(); }
                catch { root = new JsonObject(); }
            }
            var paths = root["paths"] as JsonObject ?? new JsonObject();
            if (string.IsNullOrWhiteSpace(dir)) paths.Remove("server_dir");
            else paths["server_dir"] = dir;
            root["paths"] = paths;
            File.WriteAllText(path, root.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
        }
        catch { }
    }

    public static void SaveServerState(int pid, string serverDir, DateTime processStartTime)
    {
        try
        {
            var node = new JsonObject
            {
                ["pid"] = pid,
                ["server_dir"] = serverDir,
                ["process_start_time"] = processStartTime.ToUniversalTime().ToString("o")
            };
            File.WriteAllText(StateFilePath, node.ToJsonString());
        }
        catch { }
    }

    public static (int? pid, string? serverDir, DateTimeOffset? processStartTime) LoadServerState()
    {
        try
        {
            string[] paths = [
                StateFilePath,
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TwilightStation", "server_state.json")
            ];
            foreach (var statePath in paths)
            {
                if (File.Exists(statePath))
                {
                    string json = File.ReadAllText(statePath);
                    using var doc = JsonDocument.Parse(json);
                    int? pid = doc.RootElement.TryGetProperty("pid", out var pe) ? pe.GetInt32() : null;
                    string? srvDir = doc.RootElement.TryGetProperty("server_dir", out var se) ? se.GetString() : null;
                    DateTimeOffset? processStartTime = doc.RootElement.TryGetProperty("process_start_time", out var time)
                        && time.ValueKind == JsonValueKind.String && time.TryGetDateTimeOffset(out var timestamp) ? timestamp : null;
                    if (pid.HasValue && processStartTime.HasValue) return (pid, srvDir, processStartTime);
                }
            }
        }
        catch { }
        return (null, null, null);
    }

    public static void ClearServerState()
    {
        try
        {
            if (File.Exists(StateFilePath))
            {
                File.Delete(StateFilePath);
            }
            string legacyState = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TwilightStation", "server_state.json");
            if (File.Exists(legacyState))
            {
                File.Delete(legacyState);
            }
        }
        catch { }
    }
}
