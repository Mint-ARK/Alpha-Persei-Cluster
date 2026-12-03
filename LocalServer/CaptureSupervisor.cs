using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Principal;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace LocalServer;

public sealed record CaptureStartOptions(
    string UpstreamHost,
    int UpstreamPort,
    string ListenHost,
    int ListenPort,
    bool WithBackhome,
    string? Name,
    long? Uid,
    bool AutoTcp = false,
    string? ImportPath = null);

public sealed class CaptureStateSnapshot
{
    public bool Supported { get; init; } = true;
    public bool AutoTcpSupported { get; init; } = true;
    public bool AutoTcp { get; init; }
    public bool IsImport { get; init; }
    public string CaptureAdapter { get; init; } = "";
    public bool Running { get; init; }
    public int? Pid { get; init; }
    public string Phase { get; init; } = "idle";
    public bool WithBackhome { get; init; }
    public string ListenHost { get; init; } = "127.0.0.1";
    public int ListenPort { get; init; } = 18105;
    public string UpstreamHost { get; init; } = "47.117.254.115";
    public int UpstreamPort { get; init; } = 8105;
    public string SaveName { get; init; } = "";
    public string Message { get; init; } = "尚未启动官服登录抓包中转";
    public long? Uid { get; init; }
    public string OutputPath { get; init; } = "";
    public string ReportPath { get; init; } = "";
    public string CapturePath { get; init; } = "";
    public string BackhomeCapturePath { get; init; } = "";
    public string BackupPath { get; init; } = "";
    public JsonElement? ReportSummary { get; init; }
    public string[] Logs { get; init; } = [];
}

/// <summary>
/// 独立托管 PC/局域网官服登录抓包转档子进程（v5_server/main.py capture），
/// 与离线主服务端隔离生命周期，通过 stdout 里程碑驱动前端状态流转。
/// </summary>
public sealed class CaptureSupervisor : IDisposable
{
    private static readonly Lazy<CaptureSupervisor> _instance = new(() => new CaptureSupervisor());
    public static CaptureSupervisor Instance => _instance.Value;

    private static readonly Regex OutputLineRegex = new(@"^存档已生成：(?<path>.+?)（UID\s+(?<uid>\d+)）$", RegexOptions.Compiled);
    private static readonly Regex GameConnectionRegex = new(@"^已识别游戏 TCP：(?<host>[\d.]+):(?<port>\d+)（(?<adapter>.*)）$", RegexOptions.Compiled);
    private const int MaxCaptureLogs = 160;

    private readonly object _lock = new();
    private JobObject? _jobObject;
    private Process? _process;
    private Task<bool>? _stopTask;
    private bool _stopRequested;

    private string _phase = "idle";
    private bool _autoTcp;
    private bool _isImport;
    private string _captureAdapter = "";
    private bool _withBackhome;
    private string _listenHost = "127.0.0.1";
    private int _listenPort = 18105;
    private string _upstreamHost = "47.117.254.115";
    private int _upstreamPort = 8105;
    private string _saveName = "";
    private string _message = "尚未启动官服登录抓包中转";
    private long? _uid;
    private string _outputPath = "";
    private string _reportPath = "";
    private string _capturePath = "";
    private string _backhomeCapturePath = "";
    private string _backupPath = "";
    private string _lastError = "";
    private JsonElement? _reportSummary;
    private readonly List<string> _logs = new();

    public event Action<string>? LogReceived;
    public event Action<CaptureStateSnapshot>? StateChanged;

    private CaptureSupervisor()
    {
        try
        {
            _jobObject = new JobObject(killOnClose: true);
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[CaptureSupervisor JobObject Warning] {ex.Message}");
        }
    }

    public bool IsRunning
    {
        get
        {
            lock (_lock)
            {
                return _process is { } process && (_stopTask is not null || !process.HasExited);
            }
        }
    }

    public CaptureStateSnapshot GetSnapshot()
    {
        lock (_lock)
        {
            return BuildSnapshotLocked();
        }
    }

    private CaptureStateSnapshot BuildSnapshotLocked()
    {
        bool running = _process is { } process && (_stopTask is not null || !process.HasExited);
        int? pid = running ? _process?.Id : null;
        return new CaptureStateSnapshot
        {
            Supported = true,
            AutoTcp = _autoTcp,
            IsImport = _isImport,
            CaptureAdapter = _captureAdapter,
            Running = running,
            Pid = pid,
            Phase = _phase,
            WithBackhome = _withBackhome,
            ListenHost = _listenHost,
            ListenPort = _listenPort,
            UpstreamHost = _upstreamHost,
            UpstreamPort = _upstreamPort,
            SaveName = _saveName,
            Message = _message,
            Uid = _uid,
            OutputPath = _outputPath,
            ReportPath = _reportPath,
            CapturePath = _capturePath,
            BackhomeCapturePath = _backhomeCapturePath,
            BackupPath = _backupPath,
            ReportSummary = _reportSummary,
            Logs = _logs.ToArray(),
        };
    }

    public static string[] ListCandidateListenIps()
    {
        var list = new List<string> { "127.0.0.1" };
        try
        {
            foreach (NetworkInterface ni in NetworkInterface.GetAllNetworkInterfaces())
            {
                if (ni.OperationalStatus != OperationalStatus.Up) continue;
                if (ni.NetworkInterfaceType is NetworkInterfaceType.Loopback or NetworkInterfaceType.Tunnel) continue;
                foreach (UnicastIPAddressInformation addr in ni.GetIPProperties().UnicastAddresses)
                {
                    if (addr.Address.AddressFamily != AddressFamily.InterNetwork) continue;
                    string ip = addr.Address.ToString();
                    if (!ip.StartsWith("127.", StringComparison.Ordinal) &&
                        !ip.StartsWith("169.254.", StringComparison.Ordinal) &&
                        !ip.StartsWith("198.18.", StringComparison.Ordinal) &&
                        !list.Contains(ip, StringComparer.Ordinal))
                    {
                        list.Add(ip);
                    }
                }
            }
        }
        catch { }
        return list.ToArray();
    }

    public (bool Started, string? Reason, CaptureStateSnapshot Snapshot) StartCapture(CaptureStartOptions options)
    {
        string? importPath = options.ImportPath;
        bool fromFile = importPath is not null;
        bool relay = !fromFile && !options.AutoTcp;
        if (importPath is not null)
        {
            if (!Path.IsPathFullyQualified(importPath) ||
                !string.Equals(Path.GetExtension(importPath), ".bin", StringComparison.OrdinalIgnoreCase) ||
                !File.Exists(importPath))
                return (false, "请选择存在的 .bin 或 .backhome.bin 文件", GetSnapshot());
            if (options.Uid is null)
                return (false, "导入抓包文件需要填写本地 UID", GetSnapshot());
        }
        else if (options.AutoTcp)
        {
            using var identity = WindowsIdentity.GetCurrent();
            if (!new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                return (false, "Windows 自动 TCP 需要管理员权限，请以管理员身份重新打开启动壳", GetSnapshot());
        }
        string upstreamHost = (options.UpstreamHost ?? "").Trim();
        var listenIp = IPAddress.Loopback;
        if (relay)
        {
            if (string.IsNullOrWhiteSpace(upstreamHost) || upstreamHost.Any(char.IsWhiteSpace) || upstreamHost.Any(char.IsControl))
                return (false, "请填写有效的官服上游地址（IP 或域名）", GetSnapshot());

            if (options.UpstreamPort is < 1 or > 65535)
                return (false, "官服上游端口必须在 1–65535 之间", GetSnapshot());

            string listenHostText = string.IsNullOrWhiteSpace(options.ListenHost) ? "127.0.0.1" : options.ListenHost.Trim();
            if (!IPAddress.TryParse(listenHostText, out var requestedListenIp) ||
                requestedListenIp.AddressFamily != AddressFamily.InterNetwork ||
                requestedListenIp.Equals(IPAddress.Any) ||
                IsMulticastIPv4(requestedListenIp))
            {
                return (false, "本机监听地址必须为有效的非通配 IPv4 地址（如 127.0.0.1 或局域网 IP）", GetSnapshot());
            }
            listenIp = requestedListenIp;
            if (options.ListenPort is < 1 or > 65535)
                return (false, "本机监听端口必须在 1–65535 之间", GetSnapshot());
        }

        string? cleanName = string.IsNullOrWhiteSpace(options.Name) ? null : options.Name.Trim();
        if (cleanName is not null)
        {
            string stem = cleanName.EndsWith(".db", StringComparison.OrdinalIgnoreCase)
                ? cleanName[..^3]
                : cleanName;
            if (string.IsNullOrWhiteSpace(stem) || stem.Length > 32 ||
                cleanName.IndexOfAny(['<', '>', ':', '"', '/', '\\', '|', '?', '*']) >= 0)
            {
                return (false, "存档名称无效（最多 32 字符，且不能包含路径或特殊字符）", GetSnapshot());
            }
            if (stem.StartsWith('.') || stem.StartsWith('_') ||
                stem.StartsWith("test_", StringComparison.OrdinalIgnoreCase) ||
                stem.Contains("_bak_", StringComparison.OrdinalIgnoreCase) ||
                stem.Contains("_backup_", StringComparison.OrdinalIgnoreCase))
            {
                return (false, "请使用可在区服列表显示的存档名称（不能以 . / _ / test_ 开头）", GetSnapshot());
            }
        }

        if (options.Uid is long uidVal && (uidVal < 1 || uidVal > 999_999_999_999))
            return (false, "UID 必须为 1–12 位正整数", GetSnapshot());

        string? srvDir = ServerSupervisor.Instance.FindServerDir();
        if (string.IsNullOrEmpty(srvDir))
            return (false, "未能定位到 v5_server 目录（main.py）", GetSnapshot());

        string mainPy = Path.Combine(srvDir, "main.py");
        if (!File.Exists(mainPy))
            return (false, $"未找到入口脚本：{mainPy}", GetSnapshot());

        string pythonExe = ServerSupervisor.Instance.FindPythonPath();

        if (relay && IsTcpPortOccupied(listenIp, options.ListenPort))
        {
            return (false, $"本机端口 {listenIp}:{options.ListenPort} 已被占用，请更换监听端口或停止冲突进程", GetSnapshot());
        }

        var args = new List<string> { "capture" };
        if (importPath is not null)
            args.AddRange(["--import-file", importPath]);
        else if (options.AutoTcp)
            args.Add("--auto-tcp");
        else
            args.AddRange([
                upstreamHost,
                options.UpstreamPort.ToString(),
                "--listen-host",
                listenIp.ToString(),
                "--listen-port",
                options.ListenPort.ToString(),
            ]);
        if (!fromFile && options.WithBackhome)
            args.Add("--with-backhome");
        if (cleanName is not null)
        {
            args.Add("--name");
            args.Add(cleanName);
        }
        if (options.Uid is long targetUid)
        {
            args.Add("--uid");
            args.Add(targetUid.ToString());
        }

        var startInfo = ServerProcessStartInfo.Create(pythonExe, mainPy, srvDir, args);
        startInfo.Environment["AG_LAUNCH_SUPERVISOR"] = "windows-capture";
        startInfo.Environment["PYTHONUNBUFFERED"] = "1";

        string route = importPath is not null
            ? $"导入文件 {Path.GetFileName(importPath)}"
            : options.AutoTcp ? "自动 TCP" : $"{listenIp}:{options.ListenPort} -> {upstreamHost}:{options.UpstreamPort}";
        CaptureStateSnapshot snapshot;
        int processId;
        Process process = new() { StartInfo = startInfo };

        lock (_lock)
        {
            if (_stopTask is not null || (_process is not null && !_process.HasExited))
                return (false, "当前已有官服采集或导入任务正在运行", BuildSnapshotLocked());

            _stopRequested = false;
            _phase = fromFile ? "converting" : "waiting_login";
            _autoTcp = !fromFile && options.AutoTcp;
            _isImport = fromFile;
            _captureAdapter = "";
            _withBackhome = !fromFile && options.WithBackhome;
            _listenHost = relay ? listenIp.ToString() : "";
            _listenPort = relay ? options.ListenPort : 0;
            _upstreamHost = relay ? upstreamHost : "";
            _upstreamPort = relay ? options.UpstreamPort : 0;
            _saveName = cleanName ?? "";
            _message = fromFile ? "正在导入抓包文件" : _autoTcp
                ? "正在准备自动 TCP 采集"
                : options.WithBackhome
                    ? $"等待客户端连接 {_listenHost}:{_listenPort}，登录后将提示进入后宅"
                    : $"等待客户端连接 {_listenHost}:{_listenPort}，收到 10201 后自动转档";
            _uid = options.Uid;
            _outputPath = "";
            _reportPath = "";
            _capturePath = importPath ?? "";
            _backhomeCapturePath = "";
            _backupPath = "";
            _lastError = "";
            _reportSummary = null;
            _logs.Clear();

            process.OutputDataReceived += (_, e) =>
            {
                if (e.Data != null) HandleProcessLine(process, e.Data, isError: false);
            };
            process.ErrorDataReceived += (_, e) =>
            {
                if (e.Data != null) HandleProcessLine(process, e.Data, isError: true);
            };
            process.Exited += (sender, eventArgs) =>
            {
                var exited = (Process)sender!;
                _ = Task.Run(async () =>
                {
                    try { await exited.WaitForExitAsync().ConfigureAwait(false); }
                    catch (InvalidOperationException) { return; }
                    HandleProcessExited(exited);
                });
            };

            try
            {
                if (!process.Start())
                {
                    process.Dispose();
                    _phase = "failed";
                    _message = "无法启动抓包进程";
                    snapshot = BuildSnapshotLocked();
                    StateChanged?.Invoke(snapshot);
                    return (false, _message, snapshot);
                }
                _process = process;
                processId = process.Id;
                _jobObject?.AddProcess(process);
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.EnableRaisingEvents = true;

                AppendLogLocked(fromFile
                    ? $"[Host] {route}"
                    : $"[Host] 启动官服抓包：{route}" + (options.WithBackhome ? "（含后宅 58003）" : "（仅登录）"));
                snapshot = BuildSnapshotLocked();
            }
            catch (Exception ex)
            {
                if (ReferenceEquals(_process, process)) _process = null;
                process.Dispose();
                _phase = "failed";
                _message = $"启动抓包进程异常：{ex.Message}";
                _lastError = _message;
                AppendLogLocked($"[ERROR] {_message}");
                snapshot = BuildSnapshotLocked();
                StateChanged?.Invoke(snapshot);
                return (false, _message, snapshot);
            }
        }

        LogReceived?.Invoke($"[Capture] 已启动 {route} (PID {processId})");
        StateChanged?.Invoke(snapshot);
        return (true, null, snapshot);
    }

    public Task<(bool Stopped, CaptureStateSnapshot Snapshot)> StopCaptureAsync()
    {
        lock (_lock)
        {
            if (_stopTask is { } runningStop)
            {
                return runningStop.ContinueWith(_ => (true, GetSnapshot()), TaskScheduler.Default);
            }
            if (_process is not Process process || process.HasExited)
            {
                if (_process is not null)
                {
                    _process.Dispose();
                    _process = null;
                }
                if (_phase is "waiting_login" or "waiting_backhome" or "converting")
                {
                    _phase = "stopped";
                    _message = "采集已停止";
                }
                var snap = BuildSnapshotLocked();
                StateChanged?.Invoke(snap);
                return Task.FromResult((true, snap));
            }

            _stopRequested = true;
            _stopTask = Task.Run(() => StopOwnedProcess(process));
            return _stopTask.ContinueWith(t => (t.Result, GetSnapshot()), TaskScheduler.Default);
        }
    }

    private bool StopOwnedProcess(Process process)
    {
        bool stopped = false;
        try
        {
            if (!process.HasExited)
            {
                LogReceived?.Invoke("[Capture] 正在停止官服采集进程...");
                try { process.Kill(entireProcessTree: true); }
                catch (InvalidOperationException) when (process.HasExited) { }
            }
            stopped = process.WaitForExit(3000);
        }
        catch (Exception ex) when (ex is InvalidOperationException or Win32Exception or AggregateException)
        {
            stopped = process.HasExited;
        }
        finally
        {
            CaptureStateSnapshot snapshot;
            lock (_lock)
            {
                if (ReferenceEquals(_process, process) && (stopped || process.HasExited))
                {
                    _process = null;
                    if (_phase is "waiting_login" or "waiting_backhome" or "converting")
                    {
                        _phase = "stopped";
                        _message = "已手动停止采集";
                    }
                    else if (_phase == "completed")
                    {
                        _message = "已完成抓包转档并关闭中转监听";
                    }
                    stopped = true;
                    try { process.Dispose(); } catch { }
                }
                _stopTask = null;
                snapshot = BuildSnapshotLocked();
            }
            StateChanged?.Invoke(snapshot);
        }
        return stopped;
    }

    private void HandleProcessLine(Process sender, string rawLine, bool isError)
    {
        string line = rawLine.Trim();
        if (string.IsNullOrEmpty(line)) return;

        LogReceived?.Invoke(isError ? $"[Capture STDERR] {line}" : $"[Capture] {line}");

        CaptureStateSnapshot? updated = null;
        string? reportPathToRead = null;

        lock (_lock)
        {
            if (!ReferenceEquals(_process, sender)) return;
            AppendLogLocked(isError ? $"[STDERR] {line}" : line);

            if (line.StartsWith("等待客户端连接", StringComparison.Ordinal) ||
                line.StartsWith("自动 TCP 已就绪", StringComparison.Ordinal))
            {
                _phase = "waiting_login";
                _message = line;
            }
            else if (GameConnectionRegex.Match(line) is { Success: true } connection)
            {
                _upstreamHost = connection.Groups["host"].Value;
                int.TryParse(connection.Groups["port"].Value, out _upstreamPort);
                _captureAdapter = connection.Groups["adapter"].Value;
                _message = line;
            }
            else if (line.Contains("账号快照已保存", StringComparison.Ordinal) && line.Contains("后宅", StringComparison.Ordinal))
            {
                _phase = "waiting_backhome";
                _message = "账号快照已完成，请在游戏内进入自己的后宅捕获 58003";
            }
            else if (line.Contains("开始合并转档", StringComparison.Ordinal) || line.Contains("开始转档", StringComparison.Ordinal))
            {
                _phase = "converting";
                _message = line;
            }
            else if (OutputLineRegex.Match(line) is { Success: true } m)
            {
                _outputPath = m.Groups["path"].Value.Trim();
                if (long.TryParse(m.Groups["uid"].Value, out long parsedUid))
                    _uid = parsedUid;
                _phase = "completed";
                _message = _isImport ? "文件导入已完成"
                    : _autoTcp ? "自动采集与转档已完成" : "抓包转档已完成；TCP 中转保持连接，可随时停止";
            }
            else if (line.StartsWith("报告：", StringComparison.Ordinal))
            {
                _reportPath = line["报告：".Length..].Trim();
                reportPathToRead = _reportPath;
            }
            else if (line.StartsWith("抓包：", StringComparison.Ordinal))
            {
                _capturePath = line["抓包：".Length..].Trim();
            }
            else if (line.StartsWith("后宅抓包：", StringComparison.Ordinal))
            {
                _backhomeCapturePath = line["后宅抓包：".Length..].Trim();
            }
            else if (line.StartsWith("备份：", StringComparison.Ordinal))
            {
                _backupPath = line["备份：".Length..].Trim();
            }
            else if (line.StartsWith("登录抓包已保留：", StringComparison.Ordinal))
            {
                _capturePath = line["登录抓包已保留：".Length..].Trim();
            }
            else if (line.StartsWith("转档失败：", StringComparison.Ordinal) ||
                     line.StartsWith("登录中转结束：", StringComparison.Ordinal) ||
                     line.StartsWith("自动采集结束：", StringComparison.Ordinal))
            {
                _lastError = line;
                if (_phase != "completed")
                {
                    _phase = "failed";
                    _message = line;
                }
            }
            else if (isError && _phase != "completed" && string.IsNullOrEmpty(_lastError))
            {
                _lastError = line;
            }

            updated = BuildSnapshotLocked();
        }

        if (!string.IsNullOrEmpty(reportPathToRead))
        {
            TryAttachReportSummary(sender, reportPathToRead);
            lock (_lock)
            {
                if (ReferenceEquals(_process, sender))
                    updated = BuildSnapshotLocked();
            }
        }

        if (updated is not null) StateChanged?.Invoke(updated);
    }

    private void TryAttachReportSummary(Process sender, string reportPath)
    {
        try
        {
            if (!File.Exists(reportPath)) return;
            using var doc = JsonDocument.Parse(File.ReadAllText(reportPath));
            var clone = doc.RootElement.Clone();
            lock (_lock)
            {
                if (ReferenceEquals(_process, sender) || string.Equals(_reportPath, reportPath, StringComparison.OrdinalIgnoreCase))
                    _reportSummary = clone;
            }
        }
        catch { }
    }

    private void HandleProcessExited(Process exitedProcess)
    {
        CaptureStateSnapshot? updated = null;
        string? reportPathToRead = null;
        lock (_lock)
        {
            if (_stopTask is not null || !ReferenceEquals(_process, exitedProcess)) return;

            int exitCode = 0;
            try { exitCode = exitedProcess.ExitCode; } catch { }

            _process = null;
            if (_stopRequested)
            {
                if (_phase is "waiting_login" or "waiting_backhome" or "converting")
                {
                    _phase = "stopped";
                    _message = "已手动停止采集";
                }
                else if (_phase == "completed")
                {
                    _message = "已完成抓包转档并结束中转";
                }
            }
            else if (_phase == "completed")
            {
                _message = _isImport ? "文件导入已完成"
                    : _autoTcp ? "自动采集与转档已完成" : "已完成抓包转档，TCP 中转已正常关闭";
                if (_reportSummary is null && !string.IsNullOrEmpty(_reportPath))
                    reportPathToRead = _reportPath;
            }
            else if (exitCode == 0 && !string.IsNullOrEmpty(_outputPath))
            {
                _phase = "completed";
                _message = "抓包转档已完成";
                if (_reportSummary is null && !string.IsNullOrEmpty(_reportPath))
                    reportPathToRead = _reportPath;
            }
            else
            {
                _phase = "failed";
                _message = !string.IsNullOrWhiteSpace(_lastError)
                    ? _lastError
                    : $"抓包进程已退出（退出码 {exitCode}）";
            }

            AppendLogLocked($"[Host] 抓包进程退出（code={exitCode}，phase={_phase}）");
            try { exitedProcess.Dispose(); } catch { }
            updated = BuildSnapshotLocked();
        }

        if (!string.IsNullOrEmpty(reportPathToRead))
        {
            TryAttachReportSummary(exitedProcess, reportPathToRead);
            lock (_lock)
            {
                if (string.Equals(_reportPath, reportPathToRead, StringComparison.OrdinalIgnoreCase))
                    updated = BuildSnapshotLocked();
            }
        }

        if (updated is not null) StateChanged?.Invoke(updated);
    }

    private void AppendLogLocked(string line)
    {
        _logs.Add(line);
        if (_logs.Count > MaxCaptureLogs)
            _logs.RemoveRange(0, _logs.Count - MaxCaptureLogs);
    }

    private static bool IsMulticastIPv4(IPAddress ip)
    {
        byte first = ip.GetAddressBytes()[0];
        return first is >= 224 and <= 239;
    }

    private static bool IsTcpPortOccupied(IPAddress listenIp, int port)
    {
        try
        {
            foreach (var ep in IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners())
            {
                if (ep.Port != port) continue;
                if (ServerPortPlan.Overlaps(ep.Address, listenIp)) return true;
            }
        }
        catch { }
        return false;
    }

    public void Dispose()
    {
        try
        {
            lock (_lock)
            {
                if (_process is { } process && !process.HasExited)
                {
                    try { process.Kill(entireProcessTree: true); } catch { }
                }
                _process?.Dispose();
                _process = null;
            }
        }
        catch { }
        _jobObject?.Dispose();
        _jobObject = null;
    }
}
