using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.Web.WebView2.Core;
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.NetworkInformation;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using Windows.ApplicationModel.DataTransfer;

namespace LocalServer;

/// <summary>
/// 桌面宿主与 WebView2 HeroUI 前端之间的双向通信桥接层。
/// 承载所有必须由本地 C#/Win32 宿主执行的系统级能力（进程托管、端口回收、目录选择器、CA 根证书、HOSTS 与窗口生命周期）。
/// </summary>
public sealed class HostBridge : IDisposable
{
    private readonly DispatcherQueue _dispatcher;
    private readonly Action<bool> _triggerSplash;
    private CoreWebView2? _webView;

    private readonly ConcurrentQueue<string> _pendingLogs = new();
    private readonly List<string> _allRawLogs = new();
    private readonly object _logLock = new();
    private readonly DispatcherTimer _logBatchTimer = new();
    private readonly DispatcherTimer _statusTimer = new();

    private const int MaxLogLines = 2500;
    private static readonly HttpClient _httpClient = CreateLoopbackHttpClient();
    private static readonly JsonSerializerOptions _jsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase
    };

    private static HttpClient CreateLoopbackHttpClient()
    {
        var handler = new HttpClientHandler
        {
            UseProxy = false,
            AllowAutoRedirect = false,
            ServerCertificateCustomValidationCallback = (_, _, _, _) => true
        };
        return new HttpClient(handler) { Timeout = TimeSpan.FromMilliseconds(1200) };
    }

    private static readonly string[] RequiredHostsDomains =
    [
        "open.ys4fun.com",
        "prod-api-activity.ys4fun.com",
        "account.ys4fun.com",
        "skzy.ys4fun.com",
        "download.ys4fun.com",
        "download-eo.ys4fun.com",
        "packaging.ys4fun.com",
        "ta.ys4fun.com",
        "webstatic.ys4fun.com",
        "ys4fun-prod-pub.ys4fun.com"
    ];

    private const string HostsHeaderTag = "# >>> Local Server Hosts Redirect Begin >>>";
    private const string HostsFooterTag = "# <<< Local Server Hosts Redirect End <<<";

    // 宿主当前表单/检测缓存状态
    private string _clientPath = "";
    private string _clientBuild = "";
    private string _clientDetectionNote = "尚未检测";
    private string _cdnDir = "";
    private string _cdnDriveNote = "就绪";
    private string _resVersion = "auto";
    private string _activeLiveVersion = "";
    private string _reportedConsoleUrl = "";
    private int _detectedHttpPort = 80;
    private int _detectedHttpsPort = 443;
    private bool _httpPortSkipped;
    private int? _readyPid;
    private int? _probingPid;
    private Uri _activeBackendUri = new("http://127.0.0.1:80");
    private List<VersionOption> _dynamicVersions = new();

    public Uri? ReadyBackendUri => _readyPid is int pid && ServerSupervisor.Instance.CurrentPid == pid
        ? _activeBackendUri
        : null;

    private HostCertState _certState = new();
    private HostHostsState _hostsState = new();
    private bool _redeployingCertificate;
    private bool _preparingCertificate;
    private bool _isStartingServer;
    private bool _initialized;

    public sealed record VersionOption(string Tag, string Label);

    public sealed class HostCertState
    {
        public bool Ready { get; set; }
        public bool RootTrusted { get; set; }
        public bool InCurrentUser { get; set; }
        public bool InLocalMachine { get; set; }
        public bool ChainValid { get; set; }
        public bool RequiresRootReplacement { get; set; }
        public string Badge { get; set; } = "状态检测中...";
        public string Thumbprint { get; set; } = "";
        public string RootNotAfter { get; set; } = "";
        public string LeafNotAfter { get; set; } = "";
        public List<string> Issues { get; set; } = new();
    }

    public sealed class HostHostsState
    {
        public int MatchedCount { get; set; }
        public int TotalCount { get; set; } = RequiredHostsDomains.Length;
        public string Status { get; set; } = "unknown";
        public string Badge { get; set; } = "未检测";
        public string Detail { get; set; } = "等待检测系统 HOSTS 规则";
        public string OpResult { get; set; } = "";
        public string[] Domains { get; set; } = RequiredHostsDomains;
    }

    public HostBridge(DispatcherQueue dispatcher, Action<bool> triggerSplash)
    {
        _dispatcher = dispatcher;
        _triggerSplash = triggerSplash;

        _logBatchTimer.Interval = TimeSpan.FromMilliseconds(100);
        _logBatchTimer.Tick += OnLogBatchTimerTick;

        _statusTimer.Interval = TimeSpan.FromMilliseconds(1500);
        _statusTimer.Tick += OnStatusTimerTick;

        ServerSupervisor.Instance.LogReceived += OnLogReceived;
        ServerSupervisor.Instance.StateChanged += OnServerStateChanged;
        CaptureSupervisor.Instance.LogReceived += OnLogReceived;
        CaptureSupervisor.Instance.StateChanged += OnCaptureStateChanged;
    }

    public void AttachWebView(CoreWebView2 webView)
    {
        _webView = webView;
        _webView.WebMessageReceived += OnWebMessageReceived;
        if (!_logBatchTimer.IsEnabled) _logBatchTimer.Start();
        if (!_statusTimer.IsEnabled) _statusTimer.Start();
    }

    public async Task InitializeAsync()
    {
        try
        {
            App.TraceBoot("HostBridge.InitializeAsync step1 TryAttachExistingServer");
            ServerSupervisor.Instance.TryAttachExistingServer();
            App.TraceBoot("HostBridge.InitializeAsync step2 LoadDynamicVersions");
            LoadDynamicVersions();

            App.TraceBoot("HostBridge.InitializeAsync step3 LoadConfigFromFile");
            bool loaded = LoadConfigFromFile();
            if (!loaded || string.IsNullOrEmpty(_clientPath))
            {
                App.TraceBoot("HostBridge.InitializeAsync step4 TryQuickDetectEnvironment");
                TryQuickDetectEnvironment();
            }
            else if (string.IsNullOrEmpty(_cdnDir))
            {
                RecommendCdnDrive();
            }

            App.TraceBoot("HostBridge.InitializeAsync step5 CheckHostsStatus");
            CheckHostsStatus();
            App.TraceBoot("HostBridge.InitializeAsync step6 CheckCertificateStatusAsync");
            await CheckCertificateStatusAsync(logToTerminal: true);
            _ = PollHttpReadyAndSyncAsync();
            _initialized = true;
            App.TraceBoot("HostBridge.InitializeAsync step7 PushStateSnapshot");
            PushStateSnapshot();
        }
        catch (Exception ex)
        {
            _initialized = true;
            App.TraceBoot($"HostBridge.InitializeAsync EX: {ex}");
            OnLogReceived($"[HostBridge ERROR] 初始化异常: {ex.Message}");
            PushStateSnapshot();
        }
    }

    public void Dispose()
    {
        _logBatchTimer.Stop();
        _statusTimer.Stop();
        ServerSupervisor.Instance.LogReceived -= OnLogReceived;
        ServerSupervisor.Instance.StateChanged -= OnServerStateChanged;
        CaptureSupervisor.Instance.LogReceived -= OnLogReceived;
        CaptureSupervisor.Instance.StateChanged -= OnCaptureStateChanged;
        if (_webView != null)
        {
            _webView.WebMessageReceived -= OnWebMessageReceived;
        }
    }

    #region 日志缓冲与事件推送

    private void OnLogReceived(string log)
    {
        _pendingLogs.Enqueue(log);
        InspectKernelOutputLine(log);
    }

    private void InspectKernelOutputLine(string log)
    {
        try
        {
            if (log.Contains("HTTPS(SDK) 监听", StringComparison.Ordinal))
            {
                var httpsMatch = System.Text.RegularExpressions.Regex.Match(log, @"HTTPS\(SDK\)\s*监听\s*[^:]+:(\d+)");
                if (httpsMatch.Success && int.TryParse(httpsMatch.Groups[1].Value, out int hp))
                {
                    _detectedHttpsPort = hp;
                }
                var httpMatch = System.Text.RegularExpressions.Regex.Match(log, @"HTTP\s*辅助端口\s*(\d+)");
                if (httpMatch.Success && int.TryParse(httpMatch.Groups[1].Value, out int p))
                {
                    _detectedHttpPort = p;
                    _httpPortSkipped = (p == 0);
                }
                else if (log.Contains("HTTP 辅助端口 关闭", StringComparison.Ordinal))
                {
                    _detectedHttpPort = 0;
                    _httpPortSkipped = true;
                }
            }
            else if (log.Contains("监听跳过", StringComparison.Ordinal) && log.Contains("HTTP:", StringComparison.Ordinal))
            {
                _httpPortSkipped = true;
            }
            else if (log.Contains("GM 运维控制台", StringComparison.Ordinal))
            {
                var urlMatch = System.Text.RegularExpressions.Regex.Match(log, @"https?://\S+");
                if (urlMatch.Success)
                {
                    _reportedConsoleUrl = urlMatch.Value.Trim();
                }
            }
        }
        catch { }
    }

    private void OnLogBatchTimerTick(object? sender, object e)
    {
        if (_pendingLogs.IsEmpty) return;

        var batch = new List<string>();
        while (_pendingLogs.TryDequeue(out string? line))
        {
            batch.Add(line);
        }
        if (batch.Count == 0) return;

        lock (_logLock)
        {
            _allRawLogs.AddRange(batch);
            if (_allRawLogs.Count > MaxLogLines)
            {
                _allRawLogs.RemoveRange(0, _allRawLogs.Count - MaxLogLines);
            }
        }

        PostEvent("logs_append", new { lines = batch });
    }

    private void OnServerStateChanged(bool isRunning)
    {
        _dispatcher.TryEnqueue(() =>
        {
            try
            {
                if (isRunning)
                {
                    _ = PollHttpReadyAndSyncAsync();
                }
                else
                {
                    _activeLiveVersion = "";
                    _reportedConsoleUrl = "";
                    _readyPid = null;
                    _httpPortSkipped = false;
                }
                PushStateSnapshot();
            }
            catch (Exception ex)
            {
                App.TraceBoot($"OnServerStateChanged EX: {ex.Message}");
            }
        });
    }

    private async void OnStatusTimerTick(object? sender, object e)
    {
        try
        {
            if (ReadyBackendUri is Uri backend && string.IsNullOrEmpty(_activeLiveVersion))
            {
                await QueryServerActiveVersionAsync(backend, _readyPid);
            }
            PushStateSnapshot();
        }
        catch (Exception ex)
        {
            App.TraceBoot($"OnStatusTimerTick EX: {ex.Message}");
        }
    }

    private void PostEvent(string eventName, object? payload = null)
    {
        if (_webView == null) return;
        try
        {
            string json = JsonSerializer.Serialize(new { @event = eventName, data = payload }, _jsonOptions);
            _dispatcher.TryEnqueue(() =>
            {
                try
                {
                    _webView?.PostWebMessageAsJson(json);
                }
                catch { }
            });
        }
        catch { }
    }

    private void PostNotice(string tone, string title, string message)
    {
        PostEvent("notice", new { tone, title, message });
    }

    private void PushStateSnapshot()
    {
        PostEvent("state", BuildStateSnapshot(includeLogs: false));
    }

    private void OnCaptureStateChanged(CaptureStateSnapshot _)
    {
        _dispatcher.TryEnqueue(() =>
        {
            PostEvent("capture_state", CaptureSupervisor.Instance.GetSnapshot());
            PushStateSnapshot();
        });
    }

    #endregion

    #region RPC 路由分发

    private static JsonElement ParseWebMessageRoot(string raw, out JsonDocument outerDoc, out JsonDocument? innerDoc)
    {
        outerDoc = JsonDocument.Parse(raw);
        innerDoc = null;
        JsonElement root = outerDoc.RootElement;
        if (root.ValueKind == JsonValueKind.String)
        {
            string? innerJson = root.GetString();
            if (!string.IsNullOrWhiteSpace(innerJson))
            {
                innerDoc = JsonDocument.Parse(innerJson);
                root = innerDoc.RootElement;
            }
        }
        return root;
    }

    private async void OnWebMessageReceived(CoreWebView2 sender, CoreWebView2WebMessageReceivedEventArgs args)
    {
        string? raw = null;
        string id = "";
        string method = "";
        try
        {
            raw = args.WebMessageAsJson;
            JsonElement root = ParseWebMessageRoot(raw, out var outerDoc, out var innerDoc);
            using (outerDoc)
            using (innerDoc)
            {
                if (root.ValueKind != JsonValueKind.Object ||
                    !root.TryGetProperty("id", out var idElem) ||
                    !root.TryGetProperty("method", out var methodElem))
                {
                    return;
                }

                id = idElem.GetString() ?? "";
                method = methodElem.GetString() ?? "";
                if ((method is "credentials.clearV5" or "capture.pickFile" or "capture.import") &&
                    (!Uri.TryCreate(args.Source, UriKind.Absolute, out var source) ||
                     source.GetLeftPart(UriPartial.Authority) != "http://localserver.app"))
                    throw new InvalidOperationException("请在本地桌面控制台执行此操作。");

                JsonElement paramObj = root.TryGetProperty("params", out var p) ? p.Clone() : default;

                object? result = await DispatchMethodAsync(method, paramObj);
                string reply = JsonSerializer.Serialize(new { id, ok = true, data = result }, _jsonOptions);
                _dispatcher.TryEnqueue(() =>
                {
                    try { sender.PostWebMessageAsJson(reply); } catch { }
                });
            }
        }
        catch (Exception ex)
        {
            App.TraceBoot($"RPC error [{method}]: {ex.Message}");
            try
            {
                if (string.IsNullOrEmpty(id) && !string.IsNullOrEmpty(raw))
                {
                    JsonElement root = ParseWebMessageRoot(raw, out var outerDoc, out var innerDoc);
                    using (outerDoc)
                    using (innerDoc)
                    {
                        if (root.ValueKind == JsonValueKind.Object && root.TryGetProperty("id", out var idElem))
                        {
                            id = idElem.GetString() ?? "";
                        }
                    }
                }
                if (!string.IsNullOrEmpty(id))
                {
                    string reply = JsonSerializer.Serialize(new { id, ok = false, error = ex.Message }, _jsonOptions);
                    _dispatcher.TryEnqueue(() =>
                    {
                        try { sender.PostWebMessageAsJson(reply); } catch { }
                    });
                }
            }
            catch { }
        }
    }

    private async Task<object?> DispatchMethodAsync(string method, JsonElement p)
    {
        switch (method)
        {
            case "host.getState":
                return BuildStateSnapshot(includeLogs: true);

            case "logs.getAll":
                lock (_logLock)
                {
                    return new { lines = _allRawLogs.ToArray() };
                }

            case "logs.clear":
                lock (_logLock)
                {
                    _allRawLogs.Clear();
                }
                PostEvent("logs_cleared", null);
                return new { cleared = true };

            case "logs.copy":
                {
                    string text;
                    int count;
                    lock (_logLock)
                    {
                        count = _allRawLogs.Count;
                        text = string.Join(Environment.NewLine, _allRawLogs);
                    }
                    var tcs = new TaskCompletionSource<bool>();
                    _dispatcher.TryEnqueue(() =>
                    {
                        try
                        {
                            var pkg = new DataPackage();
                            pkg.SetText(text);
                            Clipboard.SetContent(pkg);
                            Clipboard.Flush();
                            tcs.TrySetResult(true);
                        }
                        catch (Exception ex)
                        {
                            tcs.TrySetException(ex);
                        }
                    });
                    await tcs.Task;
                    return new { count };
                }

            case "server.start":
                {
                    string? clientPath = TryGetString(p, "clientPath");
                    string? resVersion = TryGetString(p, "resVersion");
                    if (clientPath != null) _clientPath = clientPath.Trim();
                    if (!string.IsNullOrEmpty(resVersion)) _resVersion = resVersion.Trim();
                    return await StartServerInternalAsync();
                }

            case "server.stop":
                if (!await ServerSupervisor.Instance.StopServerAsync())
                    throw new InvalidOperationException("未能确认内核已经退出，请检查运行日志后重试。");
                _activeLiveVersion = "";
                PushStateSnapshot();
                return BuildStateSnapshot(includeLogs: false);

            case "server.scanPorts":
                return new { conflicts = await Task.Run(ServerSupervisor.Instance.ScanPortConflicts) };

            case "server.killPorts":
                {
                    if (p.ValueKind != JsonValueKind.Object || !p.TryGetProperty("pid", out var value) ||
                        value.ValueKind != JsonValueKind.Number || !value.TryGetInt32(out int pid) || pid <= 4 ||
                        TryGetString(p, "startedAt") is not { Length: > 0 } startedAt)
                        throw new InvalidOperationException("请先检查端口并确认要回收的已登记内核。");
                    int killed = await Task.Run(() => ServerSupervisor.Instance.RecoverPortOwner(pid, startedAt));
                    OnLogReceived($"[PortManager] 已确认登记内核 (PID: {pid}) 退出。");
                    PushStateSnapshot();
                    return new { killed };
                }

            case "server.openBrowser":
                {
                    Uri baseUri = !string.IsNullOrEmpty(_reportedConsoleUrl) && Uri.TryCreate(_reportedConsoleUrl, UriKind.Absolute, out var parsed)
                        ? new Uri($"{parsed.Scheme}://{parsed.Authority}")
                        : _activeBackendUri;
                    Uri url = new(baseUri, "/web/gm_console.html");
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = url.ToString(),
                        UseShellExecute = true
                    });
                    return new { url = url.ToString() };
                }

            case "server.browseDir":
                {
                    string? folder = await PickFolderAsync("选择服务端核心目录 (包含 main.py)");
                    if (!string.IsNullOrEmpty(folder) && File.Exists(Path.Combine(folder, "main.py")))
                    {
                        ServerSupervisor.Instance.CustomServerDir = folder;
                        AppConfigManager.SaveCustomServerDir(folder);
                        LoadDynamicVersions();
                        LoadConfigFromFile();
                        await CheckCertificateStatusAsync(logToTerminal: false);
                        PushStateSnapshot();
                        return new { selected = true, serverDir = folder };
                    }
                    if (!string.IsNullOrEmpty(folder))
                    {
                        throw new InvalidOperationException("所选目录中未找到 main.py");
                    }
                    return new { selected = false };
                }

            case "config.detectClient":
                {
                    string? detected = DetectGameClientPath();
                    if (!string.IsNullOrEmpty(detected))
                    {
                        _clientPath = detected;
                        _clientBuild = InspectClientResourceBuild(detected) ?? "";
                        _clientDetectionNote = !string.IsNullOrEmpty(_clientBuild)
                            ? $"自动探测成功，已识别客户端 (资源构建: Build {_clientBuild} · v5.{(int.TryParse(_clientBuild, out int bv) && bv >= 311 ? "3" : "2")})"
                            : "自动探测完成，已识别客户端运行时目录。";
                    }
                    else
                    {
                        _clientDetectionNote = "桌面快捷方式未定位到唯一游戏目录，请使用「浏览」手动指定。";
                    }
                    PushStateSnapshot();
                    return new { clientPath = _clientPath, clientBuild = _clientBuild, note = _clientDetectionNote };
                }

            case "config.browseClient":
                {
                    string? folder = await PickFolderAsync("选择客户端运行时根目录 (包含 AetherGazer_Data)");
                    if (!string.IsNullOrEmpty(folder))
                    {
                        _clientPath = folder;
                        _clientBuild = InspectClientResourceBuild(folder) ?? "";
                        _clientDetectionNote = !string.IsNullOrEmpty(_clientBuild)
                            ? $"已选定路径 (资源构建: Build {_clientBuild} · v5.{(int.TryParse(_clientBuild, out int bv) && bv >= 311 ? "3" : "2")})"
                            : "已选定自定义路径。";
                        PushStateSnapshot();
                        return new { selected = true, clientPath = _clientPath, clientBuild = _clientBuild, note = _clientDetectionNote };
                    }
                    return new { selected = false };
                }

            case "config.recommendCdn":
                RecommendCdnDrive();
                PushStateSnapshot();
                return new { cdnDir = _cdnDir, note = _cdnDriveNote };

            case "config.browseCdn":
                {
                    string? folder = await PickFolderAsync("选择 CDN 缓存存储目录 (建议预留 20GB+ 空间)");
                    if (!string.IsNullOrEmpty(folder))
                    {
                        _cdnDir = folder;
                        _cdnDriveNote = "已选定缓存存储路径。";
                        PushStateSnapshot();
                        return new { selected = true, cdnDir = _cdnDir, note = _cdnDriveNote };
                    }
                    return new { selected = false };
                }

            case "config.setCloseAction":
                {
                    string closeAction = TryGetString(p, "closeAction")?.Trim() ?? "ask";
                    var pref = closeAction switch
                    {
                        "kill" => CloseActionPreference.KillServer,
                        "keep" => CloseActionPreference.KeepServer,
                        _ => CloseActionPreference.Ask
                    };
                    AppConfigManager.SaveCloseAction(pref);
                    OnLogReceived($"[ConfigManager] 宿主关闭策略已更新: {closeAction}");
                    PushStateSnapshot();
                    return new { closeAction };
                }

            case "config.setDraft":
                {
                    string? clientPath = TryGetString(p, "clientPath");
                    string? cdnDir = TryGetString(p, "cdnDir");
                    string? resVersion = TryGetString(p, "resVersion");
                    if (clientPath != null)
                    {
                        _clientPath = clientPath.Trim();
                        _clientBuild = InspectClientResourceBuild(_clientPath) ?? "";
                    }
                    if (cdnDir != null) _cdnDir = cdnDir.Trim();
                    if (!string.IsNullOrEmpty(resVersion)) _resVersion = resVersion.Trim();
                    PushStateSnapshot();
                    return new { ok = true };
                }

            case "config.save":
                return await SaveConfigAsync(p);

            case "cert.check":
                {
                    bool ready = await CheckCertificateStatusAsync(logToTerminal: true);
                    PushStateSnapshot();
                    return new { ready, cert = _certState };
                }

            case "cert.redeploy":
                await RedeployCertificateAsync();
                PushStateSnapshot();
                return new { ready = _certState.Ready, cert = _certState };

            case "hosts.check":
                CheckHostsStatus();
                PushStateSnapshot();
                return _hostsState;

            case "hosts.apply":
                await ApplyHostsAsync();
                PushStateSnapshot();
                return _hostsState;

            case "hosts.remove":
                await RemoveHostsAsync();
                PushStateSnapshot();
                return _hostsState;

            case "credentials.clearV5":
                return await Task.Run(ClientCredentialStore.ClearCurrentUser);

            case "splash.preview":
                _triggerSplash(true);
                return new { ok = true };

            case "splash.setAlwaysPlay":
                {
                    bool alwaysPlay = TryGetBool(p, "alwaysPlay") ?? false;
                    AppConfigManager.SavePresentationConfig(AppConfigManager.HasCompletedInitialSplash, alwaysPlay);
                    OnLogReceived($"[Presentation] 每次启动播放动效已设为: {(alwaysPlay ? "开启" : "关闭")}");
                    PushStateSnapshot();
                    return new { alwaysPlay };
                }

            case "theme.sync":
                {
                    string theme = TryGetString(p, "theme") ?? "light";
                    string? mode = TryGetString(p, "mode");
                    if (!string.IsNullOrWhiteSpace(mode))
                    {
                        string normalizedMode = AppConfigManager.NormalizeThemeMode(mode);
                        if (!string.Equals(AppConfigManager.ThemeMode, normalizedMode, StringComparison.Ordinal))
                        {
                            AppConfigManager.SavePresentationConfig(
                                AppConfigManager.HasCompletedInitialSplash,
                                AppConfigManager.AlwaysPlaySplash,
                                normalizedMode);
                        }
                    }
                    if (App.MainWindowInstance is MainWindow mw)
                    {
                        mw.SyncTheme(string.Equals(theme, "dark", StringComparison.OrdinalIgnoreCase));
                    }
                    return new { mode = AppConfigManager.ThemeMode, theme };
                }

            case "db.list":
                return ListSelectableDatabases();

            case "db.backup":
                return await BackupSelectedDatabasesAsync(p);

            case "capture.start":
                {
                    string upstreamHost = TryGetString(p, "upstreamHost") ?? "";
                    int upstreamPort = TryGetInt32(p, "upstreamPort") ?? 8105;
                    string listenHost = TryGetString(p, "listenHost") ?? "127.0.0.1";
                    int listenPort = TryGetInt32(p, "listenPort") ?? 18105;
                    bool withBackhome = TryGetBool(p, "withBackhome") ?? false;
                    string? name = TryGetString(p, "name");
                    long? uid = TryGetInt64(p, "uid");
                    bool autoTcp = TryGetBool(p, "autoTcp") ?? false;
                    var (started, reason, capture) = CaptureSupervisor.Instance.StartCapture(
                        new CaptureStartOptions(upstreamHost, upstreamPort, listenHost, listenPort, withBackhome, name, uid, autoTcp));
                    PushStateSnapshot();
                    return new { started, reason, capture };
                }

            case "capture.status":
                return CaptureSupervisor.Instance.GetSnapshot();

            case "capture.pickFile":
                return new { path = await ShowNativePickerAsync(FolderPickerHelper.PickCaptureFile) };

            case "capture.import":
                {
                    string path = TryGetString(p, "path") ?? "";
                    string? name = TryGetString(p, "name");
                    long? uid = TryGetInt64(p, "uid");
                    var supervisor = CaptureSupervisor.Instance;
                    var (started, reason, _) = supervisor.StartCapture(
                        new CaptureStartOptions("", 0, "", 0, false, name, uid, ImportPath: path));
                    PushStateSnapshot();
                    return new { started, reason, capture = supervisor.GetSnapshot() };
                }

            case "capture.stop":
                {
                    var (stopped, capture) = await CaptureSupervisor.Instance.StopCaptureAsync();
                    PushStateSnapshot();
                    return new { stopped, capture };
                }

            default:
                throw new InvalidOperationException($"未知的宿主指令: {method}");
        }
    }

    #endregion

    #region 状态快照构造

    private object BuildStateSnapshot(bool includeLogs)
    {
        bool running = ServerSupervisor.Instance.IsRunning;
        int? pid = ServerSupervisor.Instance.CurrentPid;
        string? srvDir = ServerSupervisor.Instance.FindServerDir();
        string pythonPath = ServerSupervisor.Instance.FindPythonPath();

        var portOccupancy = QueryLivePortOccupancy();
        var plan = ServerSupervisor.Instance.GetStatusPortPlan(srvDir);
        bool IsListening(string protocol, IPAddress address, int port) =>
            (protocol == "TCP" ? portOccupancy.Tcp : portOccupancy.Udp)
                .Any(binding => binding.Port == port && ServerPortPlan.Overlaps(binding.Address, address));
        var closeActionStr = AppConfigManager.CloseAction switch
        {
            CloseActionPreference.KillServer => "kill",
            CloseActionPreference.KeepServer => "keep",
            _ => "ask"
        };

        string[]? logsSnapshot = null;
        if (includeLogs)
        {
            lock (_logLock)
            {
                logsSnapshot = _allRawLogs.ToArray();
            }
        }

        return new
        {
            initialized = _initialized,
            serverRunning = running,
            httpReady = running && pid == _readyPid,
            serverAttached = ServerSupervisor.Instance.IsAttached,
            serverStarting = _isStartingServer,
            pid,
            serverDir = srvDir ?? "",
            pythonPath,
            consoleBaseUri = _activeBackendUri.ToString().TrimEnd('/'),
            reportedConsoleUrl = _reportedConsoleUrl,
            activeLiveVersion = _activeLiveVersion,
            busy = new
            {
                redeployingCert = _redeployingCertificate,
                preparingCert = _preparingCertificate,
                startingServer = _isStartingServer
            },
            ports = new
            {
                gw8102 = BuildPortInfo(plan.Gateway, "网关", IsListening("TCP", IPAddress.Any, plan.Gateway), running),
                game8105 = BuildPortInfo(plan.Game, "核心", IsListening("TCP", IPAddress.Any, plan.Game), running),
                https443 = BuildPortInfo(plan.Https, "鉴权", IsListening("TCP", plan.WebBind, plan.Https), running),
                web80 = BuildPortInfo(plan.Http, "运维", IsListening("TCP", plan.WebBind, plan.Http), running),
                battle6105 = BuildPortInfo(plan.Battle, "战斗", IsListening("UDP", IPAddress.Any, plan.Battle), running),
                hasConflict = !running && plan.Endpoints().Any(endpoint =>
                    IsListening(endpoint.Protocol, endpoint.Address, endpoint.Port)),
                cdnReady = running || !string.IsNullOrWhiteSpace(_cdnDir)
            },
            config = new
            {
                clientPath = _clientPath,
                clientBuild = _clientBuild,
                clientDetectionNote = _clientDetectionNote,
                cdnDir = _cdnDir,
                cdnDriveNote = _cdnDriveNote,
                resVersion = _resVersion,
                closeAction = closeActionStr,
                alwaysPlaySplash = AppConfigManager.AlwaysPlaySplash,
                hasCompletedInitialSplash = AppConfigManager.HasCompletedInitialSplash,
                themeMode = AppConfigManager.ThemeMode,
                dynamicVersions = _dynamicVersions
            },
            cert = _certState,
            hosts = _hostsState,
            capture = CaptureSupervisor.Instance.GetSnapshot(),
            captureListenIps = CaptureSupervisor.ListCandidateListenIps(),
            logs = logsSnapshot
        };
    }

    private static object BuildPortInfo(int port, string label, bool listening, bool serverRunning)
    {
        string state = port == 0 ? "disabled" : serverRunning
            ? (listening ? "listening" : "booting")
            : (listening ? "conflict" : "free");
        return new { port, label = port > 0 ? $"{port} {label}" : label, listening, state };
    }

    private static (IPEndPoint[] Tcp, IPEndPoint[] Udp) QueryLivePortOccupancy()
    {
        try
        {
            var ipProps = IPGlobalProperties.GetIPGlobalProperties();
            return (ipProps.GetActiveTcpListeners(), ipProps.GetActiveUdpListeners());
        }
        catch { return ([], []); }
    }

    #endregion

    #region 服务端启停与版本查询

    private async Task<object> StartServerInternalAsync()
    {
        if (_redeployingCertificate || _preparingCertificate || _isStartingServer)
        {
            return new { started = false, reason = "操作进行中，请稍候" };
        }
        if (ServerSupervisor.Instance.IsRunning)
        {
            return new { started = true, alreadyRunning = true };
        }

        _isStartingServer = true;
        _preparingCertificate = true;
        PushStateSnapshot();

        try
        {
            bool certOk = await PrepareCertificateForStartupAsync();
            _preparingCertificate = false;
            if (!certOk)
            {
                PushStateSnapshot();
                return new { started = false, reason = "握手证书未就绪，请点击「重新部署并安装根证书」后重试" };
            }

            var argsList = new List<string>();
            if (!string.IsNullOrWhiteSpace(_clientPath))
            {
                argsList.Add("--client-assets-dir");
                argsList.Add(_clientPath.Trim());
            }
            if (!string.IsNullOrWhiteSpace(_resVersion))
            {
                argsList.Add("--res-version");
                argsList.Add(_resVersion.Trim());
            }

            bool started = await ServerSupervisor.Instance.StartServerAsync(argsList);
            return new { started, pid = ServerSupervisor.Instance.CurrentPid };
        }
        finally
        {
            _preparingCertificate = false;
            _isStartingServer = false;
            PushStateSnapshot();
        }
    }

    private async Task PollHttpReadyAndSyncAsync()
    {
        var supervisor = ServerSupervisor.Instance;
        if (supervisor.CurrentPid is not int pid || _readyPid == pid || _probingPid == pid) return;
        _probingPid = pid;
        var configured = supervisor.ConsoleBaseUri;
        var configuredHttps = supervisor.ConsoleHttpsUri;
        try
        {
            for (int i = 0; i < 40 && supervisor.CurrentPid == pid; i++)
            {
                var candidates = new List<Uri>();
                if (configured.Scheme == Uri.UriSchemeHttps || !_httpPortSkipped)
                    candidates.Add(configured);
                if (!_httpPortSkipped && _detectedHttpPort > 0)
                    candidates.Add(new UriBuilder("http", configured.Host, _detectedHttpPort).Uri);
                candidates.Add(configuredHttps);
                if (_detectedHttpsPort > 0)
                    candidates.Add(new UriBuilder("https", configured.Host, _detectedHttpsPort).Uri);

                foreach (var candidate in candidates.Distinct())
                {
                    if (supervisor.CurrentPid != pid) return;
                    try
                    {
                        using var res = await _httpClient.GetAsync(new Uri(candidate, "/api/gm/saves"));
                        if (!res.IsSuccessStatusCode) continue;
                        using var body = await res.Content.ReadAsStreamAsync();
                        using var json = await JsonDocument.ParseAsync(body);
                        JsonElement root = json.RootElement;
                        if (!root.TryGetProperty("code", out var code) || !code.TryGetInt32(out int result) || result != 0 ||
                            !root.TryGetProperty("data", out var data) ||
                            !data.TryGetProperty("server_pid", out var serverPid) || !serverPid.TryGetInt32(out int actualPid) ||
                            actualPid != pid ||
                            !data.TryGetProperty("saves", out var saves) || saves.ValueKind != JsonValueKind.Array ||
                            !data.TryGetProperty("presets", out var presets) || presets.ValueKind != JsonValueKind.Array)
                            continue;
                        if (supervisor.CurrentPid != pid) return;

                        _activeBackendUri = candidate;
                        _readyPid = pid;
                        OnLogReceived($"[HostBridge] 内核控制面板接口已就绪: {candidate.ToString().TrimEnd('/')}");
                        PushStateSnapshot();
                        PostEvent("server_http_ready", new { consoleBaseUri = candidate.ToString().TrimEnd('/') });
                        return;
                    }
                    catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or JsonException
                                               or InvalidOperationException or IOException) { }
                }
                await Task.Delay(300);
            }
            if (supervisor.CurrentPid == pid)
                OnLogReceived("[HostBridge WARNING] 内核进程已启动，但未取得该进程的 GM 存档列表。请检查端口、管理认证或 Python 内核版本。");
        }
        finally
        {
            if (_probingPid == pid) _probingPid = null;
        }
    }

    private async Task QueryServerActiveVersionAsync(Uri backend, int? pid)
    {
        try
        {
            using var res = await _httpClient.GetAsync(new Uri(backend, "/api/system/res_version"));
            if (res.IsSuccessStatusCode)
            {
                string json = await res.Content.ReadAsStringAsync();
                using var doc = JsonDocument.Parse(json);
                if (doc.RootElement.TryGetProperty("data", out var dataElem) &&
                    dataElem.TryGetProperty("current_version", out var verElem) && pid == _readyPid &&
                    ServerSupervisor.Instance.CurrentPid == pid)
                {
                    _activeLiveVersion = verElem.GetString() ?? "";
                }
            }
        }
        catch { }
    }

    #endregion

    #region 配置读写与环境探测

    private void LoadDynamicVersions()
    {
        var list = new List<VersionOption>
        {
            new("auto", "使用已保存的渠道方案"),
            new("229", "Build 229 (v5.2.1 兼容基线 · Theme 43)"),
            new("311", "Build 311 (v5.3.0 演进基线 · Theme 44)"),
            new("321", "Build 321 (v5.3.1 兼容基线 · Theme 44)")
        };

        try
        {
            string? srvDir = ServerSupervisor.Instance.FindServerDir();
            if (!string.IsNullOrEmpty(srvDir))
            {
                string dynPath = Path.Combine(srvDir, "dynamic_versions.json");
                if (File.Exists(dynPath))
                {
                    string json = File.ReadAllText(dynPath);
                    using var doc = JsonDocument.Parse(json);
                    if (doc.RootElement.ValueKind == JsonValueKind.Object)
                    {
                        var existing = new HashSet<string>(list.Select(x => x.Tag), StringComparer.OrdinalIgnoreCase);
                        foreach (var prop in doc.RootElement.EnumerateObject())
                        {
                            string verKey = prop.Name;
                            if (!existing.Contains(verKey))
                            {
                                string displayName = $"Build {verKey} (动态注册)";
                                if (prop.Value.TryGetProperty("display_name", out var dnElem))
                                {
                                    displayName = dnElem.GetString() ?? displayName;
                                }
                                list.Add(new VersionOption(verKey, displayName));
                                existing.Add(verKey);
                            }
                        }
                    }
                }
            }
        }
        catch { }

        _dynamicVersions = list;
    }

    private bool LoadConfigFromFile()
    {
        bool loadedAny = false;
        try
        {
            string? srvDir = ServerSupervisor.Instance.FindServerDir();
            if (string.IsNullOrEmpty(srvDir)) return false;

            string configPath = SharedServerConfig.ConfigPath(srvDir);
            if (!File.Exists(configPath)) return false;

            string json = File.ReadAllText(configPath, Encoding.UTF8);
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;

            if (root.TryGetProperty("client", out var clientElem) &&
                clientElem.TryGetProperty("game_install_dir", out var gameDirElem))
            {
                string? clientDir = gameDirElem.GetString();
                if (!string.IsNullOrWhiteSpace(clientDir) && Directory.Exists(clientDir))
                {
                    _clientPath = clientDir;
                    _clientBuild = InspectClientResourceBuild(clientDir) ?? "";
                    _clientDetectionNote = !string.IsNullOrEmpty(_clientBuild)
                        ? $"已加载配置文件中的客户端路径 (Build {_clientBuild})"
                        : "已加载配置文件中的客户端路径。";
                    loadedAny = true;
                }
            }

            if (root.TryGetProperty("storage", out var storageElem) &&
                storageElem.TryGetProperty("cdn_cache_dir", out var cdnDirElem))
            {
                string? cdnDir = cdnDirElem.GetString();
                if (!string.IsNullOrWhiteSpace(cdnDir))
                {
                    bool factoryDefault = (cdnDir == "./cdn_cache" || cdnDir == "cdn_cache" || cdnDir == ".\\cdn_cache")
                        && !(storageElem.TryGetProperty("cdn_root_selected", out var chosen) && chosen.ValueKind == JsonValueKind.True);
                    if (factoryDefault)
                    {
                        RecommendCdnDrive();
                    }
                    else
                    {
                        _cdnDir = SharedServerConfig.AbsoluteRoot(cdnDir, configPath);
                        _cdnDriveNote = "已加载配置文件中的 CDN 缓存目录。";
                    }
                    loadedAny = true;
                }
            }

            if (root.TryGetProperty("network", out var networkElem) &&
                networkElem.TryGetProperty("default_res_version", out var resVerElem))
            {
                string? resVer = resVerElem.GetString();
                if (!string.IsNullOrWhiteSpace(resVer))
                {
                    _resVersion = resVer;
                }
            }

            if (root.TryGetProperty("lifecycle", out var lcElem) &&
                lcElem.TryGetProperty("on_close_action", out var actionElem))
            {
                string? actionStr = actionElem.GetString()?.ToLowerInvariant();
                AppConfigManager.CloseAction = actionStr switch
                {
                    "kill" => CloseActionPreference.KillServer,
                    "keep" => CloseActionPreference.KeepServer,
                    _ => CloseActionPreference.Ask
                };
            }

            if (root.TryGetProperty("presentation", out var presElem))
            {
                if (presElem.TryGetProperty("has_completed_initial_splash", out var hasElem))
                {
                    AppConfigManager.HasCompletedInitialSplash = hasElem.GetBoolean();
                }
                if (presElem.TryGetProperty("always_play_splash", out var alwaysElem))
                {
                    AppConfigManager.AlwaysPlaySplash = alwaysElem.GetBoolean();
                }
                if (presElem.TryGetProperty("theme_mode", out var themeElem))
                {
                    AppConfigManager.ThemeMode = AppConfigManager.NormalizeThemeMode(themeElem.GetString());
                }
            }

            if (loadedAny)
            {
                OnLogReceived($"[ConfigManager] 成功读取配置: {configPath}");
            }
        }
        catch (Exception ex)
        {
            OnLogReceived($"[ConfigManager] 读取配置失败: {ex.Message}");
        }

        return loadedAny;
    }

    private async Task<object> SaveConfigAsync(JsonElement p)
    {
        string? srvDir = ServerSupervisor.Instance.FindServerDir();
        if (string.IsNullOrEmpty(srvDir)) throw new IOException("未找到服务端目录，无法保存配置");

        string clientPath = TryGetString(p, "clientPath")?.Trim() ?? _clientPath;
        string cdnDir = TryGetString(p, "cdnDir")?.Trim() ?? _cdnDir;
        string resVersion = TryGetString(p, "resVersion")?.Trim() ?? _resVersion;
        string closeAction = TryGetString(p, "closeAction")?.Trim() ?? "ask";
        bool alwaysPlaySplash = TryGetBool(p, "alwaysPlaySplash") ?? AppConfigManager.AlwaysPlaySplash;

        _clientPath = clientPath;
        _clientBuild = InspectClientResourceBuild(clientPath) ?? "";
        _cdnDir = cdnDir;
        _resVersion = string.IsNullOrEmpty(resVersion) ? "auto" : resVersion;

        var pref = closeAction switch
        {
            "kill" => CloseActionPreference.KillServer,
            "keep" => CloseActionPreference.KeepServer,
            _ => CloseActionPreference.Ask
        };
        AppConfigManager.SaveCloseAction(pref);
        AppConfigManager.SavePresentationConfig(AppConfigManager.HasCompletedInitialSplash, alwaysPlaySplash);

        var patch = new
        {
            client = new { game_install_dir = _clientPath },
            network = new { default_res_version = _resVersion },
            lifecycle = new { on_close_action = closeAction },
            presentation = new
            {
                has_completed_initial_splash = AppConfigManager.HasCompletedInitialSplash,
                always_play_splash = alwaysPlaySplash,
                theme_mode = AppConfigManager.ThemeMode
            }
        };

        string effectiveCdn = string.IsNullOrWhiteSpace(_cdnDir) ? Path.Combine(srvDir, "cdn_cache") : _cdnDir;
        await SharedServerConfig.SaveAsync(srvDir, patch, effectiveCdn, ServerSupervisor.Instance.IsRunning);
        OnLogReceived($"[ConfigManager] 共享配置已保存至 {SharedServerConfig.ConfigPath(srvDir)}");
        PushStateSnapshot();

        return new { saved = true, configPath = SharedServerConfig.ConfigPath(srvDir) };
    }

    private void TryQuickDetectEnvironment()
    {
        string? clientDir = DetectGameClientPath();
        if (!string.IsNullOrEmpty(clientDir))
        {
            _clientPath = clientDir;
            _clientBuild = InspectClientResourceBuild(clientDir) ?? "";
            _clientDetectionNote = !string.IsNullOrEmpty(_clientBuild)
                ? $"已匹配客户端，资源版本: Build {_clientBuild} (v5.{(int.TryParse(_clientBuild, out int bv) && bv >= 311 ? "3" : "2")})"
                : "已从桌面快捷方式找到游戏目录，等待内核校验清单。";
        }
        RecommendCdnDrive();
    }

    private void RecommendCdnDrive()
    {
        try
        {
            string? recommendPath = SharedServerConfig.RecommendRoot();
            if (recommendPath != null)
            {
                var drive = new DriveInfo(Path.GetPathRoot(recommendPath)!);
                double freeGb = drive.AvailableFreeSpace / (1024.0 * 1024.0 * 1024.0);
                _cdnDir = recommendPath;
                _cdnDriveNote = $"推荐使用 {drive.Name[..2]} 盘作为缓存目录 (剩余可用空间: {freeGb:F1} GB)";
            }
            else
            {
                _cdnDriveNote = "未找到可推荐的非系统盘，请自行选择资源根目录。";
            }
        }
        catch { }
    }

    private static string? InspectClientResourceBuild(string clientRoot)
    {
        try
        {
            if (string.IsNullOrWhiteSpace(clientRoot) || !Directory.Exists(clientRoot)) return null;

            string[] candidates = [
                Path.Combine(clientRoot, "AetherGazer_Data", "StreamingAssets", "Windows"),
                Path.Combine(clientRoot, "StreamingAssets", "Windows"),
                Path.Combine(clientRoot, "AetherGazer_Data", "StreamingAssets"),
                Path.Combine(clientRoot, "StreamingAssets"),
                clientRoot
            ];

            foreach (var c in candidates)
            {
                string path = Path.Combine(c, "AssetHash_Info.bytes");
                if (!File.Exists(path)) continue;
                using var stream = File.OpenRead(path);
                using var manifest = JsonDocument.Parse(stream);
                if (manifest.RootElement.TryGetProperty("buildCode", out var field) &&
                    field.ValueKind == JsonValueKind.Number && field.TryGetInt32(out int build) && build > 0)
                {
                    return build.ToString();
                }
            }
        }
        catch { }
        return null;
    }

    private static string? DetectGameClientPath()
    {
        var matches = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        try
        {
            string[] desktopDirs = [
                Environment.GetFolderPath(Environment.SpecialFolder.Desktop),
                Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory)
            ];

            foreach (var d in desktopDirs)
            {
                if (!Directory.Exists(d)) continue;
                foreach (var lnk in Directory.GetFiles(d, "*.lnk"))
                {
                    string filename = Path.GetFileNameWithoutExtension(lnk);
                    if (filename.Contains("深空之眼") || filename.Contains("AetherGazer", StringComparison.OrdinalIgnoreCase)
                        || filename.Contains("AtherGazer", StringComparison.OrdinalIgnoreCase))
                    {
                        string? target = ResolveShortcutTarget(lnk);
                        if (string.IsNullOrEmpty(target) || !Path.IsPathFullyQualified(target)) continue;
                        string? drive = Path.GetPathRoot(target);
                        if (drive is not { Length: 3 } || drive[1] != ':') continue;
                        if (new DriveInfo(drive).DriveType is not (DriveType.Fixed or DriveType.Removable or DriveType.Ram)) continue;
                        if (!File.Exists(target) || Path.GetDirectoryName(target) is not { } dir) continue;
                        foreach (string root in new[] { dir, Path.Combine(dir, "AetherGazer") })
                        {
                            if (File.Exists(Path.Combine(root, "AetherGazer.exe")) &&
                                InspectClientResourceBuild(root) != null)
                            {
                                matches.Add(root);
                            }
                        }
                    }
                }
            }
        }
        catch { }

        return matches.Count == 1 ? matches.First() : null;
    }

    private static string? ResolveShortcutTarget(string shortcutPath)
    {
        try
        {
            Type? shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType != null)
            {
                dynamic shell = Activator.CreateInstance(shellType)!;
                dynamic shortcut = shell.CreateShortcut(shortcutPath);
                return shortcut.TargetPath;
            }
        }
        catch { }
        return null;
    }

    private Task<string?> PickFolderAsync(string title) =>
        ShowNativePickerAsync(hwnd => FolderPickerHelper.PickFolder(hwnd, title));

    private Task<string?> ShowNativePickerAsync(Func<IntPtr, string?> pick)
    {
        var tcs = new TaskCompletionSource<string?>(TaskCreationOptions.RunContinuationsAsynchronously);
        // Show the modal dialog outside the WebView2 callback to avoid COM reentrancy.
        if (!_dispatcher.TryEnqueue(DispatcherQueuePriority.Normal, () =>
        {
            try
            {
                IntPtr hwnd = App.MainWindowInstance != null
                    ? WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindowInstance)
                    : IntPtr.Zero;
                tcs.TrySetResult(pick(hwnd));
            }
            catch (Exception ex)
            {
                tcs.TrySetException(ex);
            }
        }))
            tcs.TrySetException(new InvalidOperationException("无法打开文件选取器"));
        return tcs.Task;
    }

    #endregion

    #region 证书管理

    private async Task<bool> CheckCertificateStatusAsync(bool logToTerminal)
    {
        try
        {
            string directory = ServerSupervisor.Instance.FindServerDir()
                ?? throw new InvalidOperationException("未定位服务端目录。");
            CertificateStatus status = await CertificateManager.InspectAsync(
                ServerSupervisor.Instance.FindPythonPath(), directory);

            _certState = new HostCertState
            {
                Ready = status.Ready,
                RootTrusted = status.RootTrusted,
                InCurrentUser = status.InCurrentUser,
                InLocalMachine = status.InLocalMachine,
                ChainValid = status.ChainValid,
                RequiresRootReplacement = status.Files.RequiresRootReplacement,
                Badge = status.Badge,
                Thumbprint = status.Files.RootThumbprint,
                RootNotAfter = status.Files.RootNotAfter,
                LeafNotAfter = status.Files.LeafNotAfter,
                Issues = new List<string>(status.Issues)
            };

            if (logToTerminal)
            {
                if (status.Ready)
                {
                    OnLogReceived($"[CertManager SUCCESS] 游戏握手证书检查通过，根指纹: {status.Files.RootThumbprint}；服务证书有效至 {status.Files.LeafNotAfter}。");
                }
                foreach (string issue in status.Issues)
                {
                    OnLogReceived("[CertManager WARNING] " + issue);
                }
            }

            return status.Ready;
        }
        catch (Exception error)
        {
            _certState = new HostCertState
            {
                Ready = false,
                Badge = "⚠️ 证书检查失败",
                Issues = [error.Message]
            };
            OnLogReceived("[CertManager ERROR] " + error.Message);
            return false;
        }
    }

    private async Task<bool> PrepareCertificateForStartupAsync()
    {
        try
        {
            string directory = ServerSupervisor.Instance.FindServerDir()
                ?? throw new InvalidOperationException("未定位服务端目录。");
            CertificateCommand prepared = await CertificateManager.RunGeneratorAsync(
                ServerSupervisor.Instance.FindPythonPath(), directory);
            if (prepared.ExitCode != 0)
            {
                LogCertificateCommand(prepared);
                await CheckCertificateStatusAsync(logToTerminal: true);
                OnLogReceived("[CertManager WARNING] 请点击【重新部署并安装根证书】后再启动游戏服务。");
                return false;
            }
            return await CheckCertificateStatusAsync(logToTerminal: true);
        }
        catch (Exception error)
        {
            _certState = new HostCertState
            {
                Ready = false,
                Badge = "⚠️ 证书准备失败",
                Issues = [error.Message]
            };
            OnLogReceived("[CertManager ERROR] " + error.Message);
            return false;
        }
    }

    private async Task RedeployCertificateAsync()
    {
        if (_redeployingCertificate || _preparingCertificate) return;
        if (ServerSupervisor.Instance.IsRunning)
        {
            OnLogReceived("[CertManager WARNING] 请先停止服务，再重新部署证书；运行中的 HTTPS 监听仍使用启动时加载的证书。");
            PostNotice("warning", "无法重部署证书", "请先停止运行中的服务端，再重新部署游戏握手证书。");
            return;
        }

        _redeployingCertificate = true;
        PushStateSnapshot();
        try
        {
            string directory = ServerSupervisor.Instance.FindServerDir()
                ?? throw new InvalidOperationException("未定位服务端目录。");
            string python = ServerSupervisor.Instance.FindPythonPath();
            CertificateStatus previous = await CertificateManager.InspectAsync(python, directory);
            bool replaceRoot = previous.Files.RequiresRootReplacement;

            OnLogReceived(replaceRoot
                ? "[CertManager] 根证书已丢失、损坏或临期，将重新生成根证书并同步 iOS 描述文件。"
                : "[CertManager] 保留现有根证书，修复服务证书及 Windows/iOS 安装文件。");

            CertificateCommand generated = await CertificateManager.RunGeneratorAsync(
                python, directory, replaceRoot ? "--force-ca" : "--force");
            LogCertificateCommand(generated);
            if (generated.ExitCode != 0)
            {
                throw new InvalidOperationException($"证书生成失败（退出码 {generated.ExitCode}），未执行系统导入。");
            }

            CertificateStatus filesCheck = await CertificateManager.InspectAsync(python, directory);
            if (!filesCheck.Files.Ready)
            {
                throw new InvalidOperationException("生成后证书检查未通过：" + string.Join("；", filesCheck.Files.Issues));
            }

            bool rootChanged = !string.Equals(previous.Files.RootThumbprint,
                filesCheck.Files.RootThumbprint, StringComparison.OrdinalIgnoreCase);

            if (rootChanged)
            {
                OnLogReceived("[CertManager WARNING] 根证书已更新：iOS 请重新安装 AetherGazer.mobileconfig，并在设置→通用→关于本机→证书信任设置开启完全信任。");
                PostNotice("warning", "iOS 根证书需要更新",
                    "新的 iOS 描述文件已同步生成。请在 iPhone 重新安装 AetherGazer.mobileconfig，并在“设置 → 通用 → 关于本机 → 证书信任设置”开启新根证书的完全信任。");
            }
            else
            {
                OnLogReceived("[CertManager] 根指纹保持不变，iOS 已信任的根无需重新安装；两份描述文件已检查同步。");
            }

            try
            {
                CertificateManager.InstallCurrentUserRoot(directory);
                OnLogReceived("[CertManager] 当前用户根证书导入并精确核验通过。");
            }
            catch (Exception error)
            {
                OnLogReceived("[CertManager WARNING] 当前用户根导入失败：" + error.Message);
            }

            try
            {
                int code = await CertificateManager.InstallMachineRootAsync(directory);
                if (code != 0) OnLogReceived($"[CertManager WARNING] 计算机根导入失败，退出码 {code}。");
            }
            catch (System.ComponentModel.Win32Exception error) when (error.NativeErrorCode == 1223)
            {
                OnLogReceived("[CertManager] 管理员授权已取消，下面检查当前用户是否仍能通过游戏握手。");
            }
            catch (Exception error)
            {
                OnLogReceived("[CertManager WARNING] 计算机根导入失败：" + error.Message);
            }

            if (!await CheckCertificateStatusAsync(logToTerminal: true))
            {
                OnLogReceived("[CertManager ERROR] 部署未完成：当前 Windows 游戏握手校验仍未通过。");
            }
            else
            {
                PostNotice("success", "证书部署完成", "本地 CA 根证书与服务握手证书已就绪。");
            }
        }
        catch (Exception error)
        {
            OnLogReceived("[CertManager ERROR] " + error.Message);
            await CheckCertificateStatusAsync(logToTerminal: true);
            PostNotice("danger", "证书部署失败", error.Message);
        }
        finally
        {
            _redeployingCertificate = false;
            PushStateSnapshot();
        }
    }

    private void LogCertificateCommand(CertificateCommand command)
    {
        foreach (string line in (command.Output + "\n" + command.Error).Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries))
        {
            OnLogReceived("[CertManager] " + line);
        }
    }

    #endregion

    #region HOSTS 管理

    private void CheckHostsStatus()
    {
        try
        {
            string hostsPath = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "drivers", "etc", "hosts");
            if (!File.Exists(hostsPath))
            {
                _hostsState = new HostHostsState
                {
                    MatchedCount = 0,
                    Status = "missing",
                    Badge = "文件未找到",
                    Detail = "系统 HOSTS 文件不存在或无法访问。",
                    OpResult = "未找到 HOSTS 文件。"
                };
                return;
            }

            string content = File.ReadAllText(hostsPath);
            int matched = CountConfiguredHostsDomains(content);
            int total = RequiredHostsDomains.Length;

            if (matched == total)
            {
                _hostsState = new HostHostsState
                {
                    MatchedCount = matched,
                    Status = "all",
                    Badge = $"已重定向 ({matched}/{total})",
                    Detail = "所有服务目标域名均已重定向解析至 127.0.0.1 本地回环。",
                    OpResult = $"检测就绪: {matched}/{total} 个目标域名已映射至 127.0.0.1"
                };
            }
            else if (matched == 0)
            {
                _hostsState = new HostHostsState
                {
                    MatchedCount = 0,
                    Status = "none",
                    Badge = $"未配置 (0/{total})",
                    Detail = "尚未配置本地域名路由规则。客户端将解析至外部远端服务。",
                    OpResult = $"检测就绪: 0/{total} 个目标域名已映射"
                };
            }
            else
            {
                _hostsState = new HostHostsState
                {
                    MatchedCount = matched,
                    Status = "partial",
                    Badge = $"部分重定向 ({matched}/{total})",
                    Detail = $"当前仅部分域名解析至本地回环 ({matched}/{total})，建议补全路由重定向配置。",
                    OpResult = $"检测就绪: {matched}/{total} 个目标域名已映射至 127.0.0.1"
                };
            }
        }
        catch (Exception ex)
        {
            _hostsState = new HostHostsState
            {
                Status = "error",
                Badge = "检测异常",
                Detail = ex.Message,
                OpResult = $"检测异常: {ex.Message}"
            };
        }
    }

    private async Task ApplyHostsAsync()
    {
        try
        {
            bool success = await ExecuteElevatedPowerShellAsync(GenerateApplyHostsScript());
            CheckHostsStatus();
            if (success)
            {
                _hostsState.OpResult = "HOSTS 写入完成，已备份原文件并刷新 DNS 缓存。";
                OnLogReceived("[HostsManager] HOSTS 规则写入完成，已刷新 DNS 解析缓存。");
            }
            else
            {
                _hostsState.OpResult = "HOSTS 写入未完成（用户取消提权或权限不足）。";
                OnLogReceived("[HostsManager WARNING] 用户取消了 UAC 提权或脚本执行未成功。");
            }
        }
        catch (Exception ex)
        {
            _hostsState.OpResult = $"写入异常: {ex.Message}";
            OnLogReceived($"[HostsManager ERROR] 写入异常: {ex.Message}");
        }
    }

    private async Task RemoveHostsAsync()
    {
        try
        {
            bool success = await ExecuteElevatedPowerShellAsync(GenerateRemoveHostsScript());
            CheckHostsStatus();
            if (success)
            {
                _hostsState.OpResult = "HOSTS 重定向已清除，已备份原文件并刷新 DNS 缓存。";
                OnLogReceived("[HostsManager] HOSTS 重定向已恢复默认，已刷新 DNS 解析缓存。");
            }
            else
            {
                _hostsState.OpResult = "HOSTS 清除未完成（用户取消提权或权限不足）。";
                OnLogReceived("[HostsManager WARNING] 用户取消了 UAC 提权或脚本执行未成功。");
            }
        }
        catch (Exception ex)
        {
            _hostsState.OpResult = $"清除异常: {ex.Message}";
            OnLogReceived($"[HostsManager ERROR] 清除异常: {ex.Message}");
        }
    }

    private static int CountConfiguredHostsDomains(string hostsContent)
    {
        var matched = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var lines = hostsContent.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries);

        foreach (var rawLine in lines)
        {
            string line = rawLine.Trim();
            if (line.StartsWith('#') || string.IsNullOrWhiteSpace(line)) continue;

            var parts = line.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length >= 2 && parts[0] == "127.0.0.1")
            {
                for (int i = 1; i < parts.Length; i++)
                {
                    string candidate = parts[i];
                    if (candidate.StartsWith('#')) break;
                    foreach (var domain in RequiredHostsDomains)
                    {
                        if (string.Equals(domain, candidate, StringComparison.OrdinalIgnoreCase))
                        {
                            matched.Add(domain);
                        }
                    }
                }
            }
        }
        return matched.Count;
    }

    private static string GenerateApplyHostsScript()
    {
        var sb = new StringBuilder();
        sb.AppendLine("$ErrorActionPreference = 'Stop'");
        sb.AppendLine("$hostsPath = [System.IO.Path]::Combine($env:windir, 'System32', 'drivers', 'etc', 'hosts')");
        sb.AppendLine("if (-not (Test-Path $hostsPath)) { exit 1 }");
        sb.AppendLine("$backupPath = \"$hostsPath.bak.$((Get-Date).ToString('yyyyMMdd_HHmmss'))\"");
        sb.AppendLine("Copy-Item -Path $hostsPath -Destination $backupPath -Force");
        sb.AppendLine("$raw = [System.IO.File]::ReadAllText($hostsPath, [System.Text.Encoding]::UTF8)");
        sb.AppendLine("$pattern = '(?s)# >>> (?:Local Server|TwilightStation) Hosts Redirect Begin >>>.*?# <<< (?:Local Server|TwilightStation) Hosts Redirect End <<<\\r?\\n?'");
        sb.AppendLine("$cleaned = [System.Text.RegularExpressions.Regex]::Replace($raw, $pattern, '')");
        sb.AppendLine("$block = @'");
        sb.AppendLine(HostsHeaderTag);
        foreach (var domain in RequiredHostsDomains) sb.AppendLine($"127.0.0.1 {domain}");
        sb.AppendLine(HostsFooterTag);
        sb.AppendLine("'@");
        sb.AppendLine("$newContent = $cleaned.TrimEnd() + \"`r`n`r`n\" + $block + \"`r`n\"");
        sb.AppendLine("[System.IO.File]::WriteAllText($hostsPath, $newContent, [System.Text.Encoding]::UTF8)");
        sb.AppendLine("ipconfig /flushdns | Out-Null");
        sb.AppendLine("exit 0");
        return sb.ToString();
    }

    private static string GenerateRemoveHostsScript()
    {
        var sb = new StringBuilder();
        sb.AppendLine("$ErrorActionPreference = 'Stop'");
        sb.AppendLine("$hostsPath = [System.IO.Path]::Combine($env:windir, 'System32', 'drivers', 'etc', 'hosts')");
        sb.AppendLine("if (-not (Test-Path $hostsPath)) { exit 1 }");
        sb.AppendLine("$backupPath = \"$hostsPath.bak.$((Get-Date).ToString('yyyyMMdd_HHmmss'))\"");
        sb.AppendLine("Copy-Item -Path $hostsPath -Destination $backupPath -Force");
        sb.AppendLine("$raw = [System.IO.File]::ReadAllText($hostsPath, [System.Text.Encoding]::UTF8)");
        sb.AppendLine("$pattern = '(?s)# >>> (?:Local Server|TwilightStation) Hosts Redirect Begin >>>.*?# <<< (?:Local Server|TwilightStation) Hosts Redirect End <<<\\r?\\n?'");
        sb.AppendLine("$cleaned = [System.Text.RegularExpressions.Regex]::Replace($raw, $pattern, '')");
        sb.AppendLine("[System.IO.File]::WriteAllText($hostsPath, $cleaned.TrimEnd() + \"`r`n\", [System.Text.Encoding]::UTF8)");
        sb.AppendLine("ipconfig /flushdns | Out-Null");
        sb.AppendLine("exit 0");
        return sb.ToString();
    }

    private static async Task<bool> ExecuteElevatedPowerShellAsync(string scriptContent)
    {
        string tempScript = Path.Combine(Path.GetTempPath(), $"localserver_hosts_{Guid.NewGuid():N}.ps1");
        try
        {
            await File.WriteAllTextAsync(tempScript, scriptContent, Encoding.UTF8);
            var psi = new ProcessStartInfo
            {
                FileName = "powershell.exe",
                Arguments = $"-NoProfile -ExecutionPolicy Bypass -File \"{tempScript}\"",
                UseShellExecute = true,
                Verb = "runas",
                WindowStyle = ProcessWindowStyle.Hidden
            };
            using var proc = Process.Start(psi);
            if (proc == null) return false;
            await proc.WaitForExitAsync();
            return proc.ExitCode == 0;
        }
        catch
        {
            return false;
        }
        finally
        {
            try { if (File.Exists(tempScript)) File.Delete(tempScript); } catch { }
        }
    }

    #endregion

    private static string? TryGetString(JsonElement obj, string name)
    {
        if (obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var elem) && elem.ValueKind == JsonValueKind.String)
        {
            return elem.GetString();
        }
        return null;
    }

    private static bool? TryGetBool(JsonElement obj, string name)
    {
        if (obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var elem))
        {
            if (elem.ValueKind == JsonValueKind.True) return true;
            if (elem.ValueKind == JsonValueKind.False) return false;
        }
        return null;
    }

    private static int? TryGetInt32(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var elem)) return null;
        if (elem.ValueKind == JsonValueKind.Number && elem.TryGetInt32(out int value)) return value;
        if (elem.ValueKind == JsonValueKind.String && int.TryParse(elem.GetString()?.Trim(), out int parsed)) return parsed;
        return null;
    }

    private static long? TryGetInt64(JsonElement obj, string name)
    {
        if (obj.ValueKind != JsonValueKind.Object || !obj.TryGetProperty(name, out var elem)) return null;
        if (elem.ValueKind == JsonValueKind.Number && elem.TryGetInt64(out long value)) return value;
        if (elem.ValueKind == JsonValueKind.String && long.TryParse(elem.GetString()?.Trim(), out long parsed)) return parsed;
        return null;
    }

    #region 数据库列举与选择性备份

    private object ListSelectableDatabases()
    {
        string? srvDir = ServerSupervisor.Instance.FindServerDir();
        if (string.IsNullOrEmpty(srvDir) || !Directory.Exists(srvDir))
        {
            return new { serverDir = "", databases = Array.Empty<object>() };
        }

        var items = new List<(string Filename, long SizeBytes, string LastWriteTime, int Priority)>();
        foreach (string fullPath in Directory.EnumerateFiles(srvDir, "*.db", SearchOption.TopDirectoryOnly))
        {
            try
            {
                var fi = new FileInfo(fullPath);
                if (!fi.Exists || fi.Length <= 0) continue;
                if (fi.LinkTarget != null) continue;

                string lower = fi.Name.ToLowerInvariant();
                if (lower.StartsWith('_') || lower.StartsWith('.') || lower.StartsWith("test_")
                    || lower.Contains("_bak_") || lower.Contains("_backup_"))
                {
                    continue;
                }

                int priority = lower == "account.db" ? 0 : lower == "account_test.db" ? 1 : 2;
                items.Add((fi.Name, fi.Length, fi.LastWriteTime.ToString("yyyy-MM-dd HH:mm:ss"), priority));
            }
            catch { }
        }

        var sorted = items
            .OrderBy(x => x.Priority)
            .ThenBy(x => x.Filename, StringComparer.OrdinalIgnoreCase)
            .Select(x => new
            {
                filename = x.Filename,
                sizeBytes = x.SizeBytes,
                lastWriteTime = x.LastWriteTime,
            })
            .ToArray();

        return new { serverDir = srvDir, databases = sorted };
    }

    private async Task<object> BackupSelectedDatabasesAsync(JsonElement p)
    {
        string? srvDir = ServerSupervisor.Instance.FindServerDir();
        if (string.IsNullOrEmpty(srvDir) || !Directory.Exists(srvDir))
        {
            throw new InvalidOperationException("未定位服务端核心目录，无法扫描数据库文件。");
        }

        var requested = new List<string>();
        if (p.ValueKind == JsonValueKind.Object && p.TryGetProperty("filenames", out var arr) && arr.ValueKind == JsonValueKind.Array)
        {
            foreach (var item in arr.EnumerateArray())
            {
                if (item.ValueKind == JsonValueKind.String)
                {
                    string name = (item.GetString() ?? "").Trim();
                    if (!string.IsNullOrEmpty(name)) requested.Add(name);
                }
            }
        }

        requested = requested.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        if (requested.Count == 0)
        {
            throw new InvalidOperationException("请至少勾选一个需要备份的数据库文件。");
        }

        var sources = new List<(string Filename, string FullPath)>();
        foreach (string filename in requested)
        {
            if (Path.GetFileName(filename) != filename || !filename.EndsWith(".db", StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidOperationException($"非法的数据库文件名: {filename}");
            }
            string srcPath = Path.GetFullPath(Path.Combine(srvDir, filename));
            if (!File.Exists(srcPath))
            {
                throw new FileNotFoundException($"找不到数据库文件: {filename}", srcPath);
            }
            sources.Add((filename, srcPath));
        }

        string? selectedRoot = await PickFolderAsync("选择备份存放目录（将自动在该目录下创建 backup 子文件夹）");
        if (string.IsNullOrWhiteSpace(selectedRoot))
        {
            return new { cancelled = true };
        }

        string backupDir = Path.Combine(selectedRoot, "backup");
        Directory.CreateDirectory(backupDir);

        string timestamp = DateTime.Now.ToString("yyyyMMdd_HHmmss");
        var copiedFiles = new List<object>();

        foreach (var (filename, srcPath) in sources)
        {
            string stem = Path.GetFileNameWithoutExtension(filename);
            string destName = $"{stem}_backup_{timestamp}.db";
            string destPath = Path.Combine(backupDir, destName);
            int seq = 1;
            while (File.Exists(destPath))
            {
                destName = $"{stem}_backup_{timestamp}_{seq++}.db";
                destPath = Path.Combine(backupDir, destName);
            }

            File.Copy(srcPath, destPath, overwrite: false);

            // 若数据库处于 WAL 模式且存在有效事务日志，一并同步 sidecar 保持快照完整性
            string walSrc = srcPath + "-wal";
            string shmSrc = srcPath + "-shm";
            if (File.Exists(walSrc) && new FileInfo(walSrc).Length > 0)
            {
                File.Copy(walSrc, destPath + "-wal", overwrite: true);
                if (File.Exists(shmSrc))
                {
                    File.Copy(shmSrc, destPath + "-shm", overwrite: true);
                }
            }

            long sizeBytes = new FileInfo(destPath).Length;
            copiedFiles.Add(new { filename, destName, sizeBytes });
        }

        OnLogReceived($"[BackupManager] 已备份 {copiedFiles.Count} 个数据库至 {backupDir}");
        return new
        {
            cancelled = false,
            selectedRoot,
            backupDir,
            timestamp,
            files = copiedFiles
        };
    }

    #endregion
}
