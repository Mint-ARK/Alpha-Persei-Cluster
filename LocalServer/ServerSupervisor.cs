using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using Microsoft.Win32;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;

namespace LocalServer;

public sealed class ServerSupervisor : IDisposable
{
    private static readonly Lazy<ServerSupervisor> _instance = new(() => new ServerSupervisor());
    public static ServerSupervisor Instance => _instance.Value;

    private Process? _serverProcess;
    private Task<bool>? _stopTask;
    private JobObject? _jobObject;
    private readonly object _lock = new();

    public bool IsRunning => CurrentPid.HasValue;
    public int? CurrentPid
    {
        get
        {
            lock (_lock)
            {
                return _serverProcess is { } process && (_stopTask is not null || !process.HasExited)
                    ? process.Id : null;
            }
        }
    }
    public bool IsAttached { get; private set; }

    public string? LastResolvedServerDir { get; private set; }
    public string? CustomServerDir { get; set; }
    public Uri ConsoleBaseUri { get; private set; } = new("http://127.0.0.1");
    public Uri ConsoleHttpsUri { get; private set; } = new("https://127.0.0.1");

    public event Action<string>? LogReceived;
    public event Action<bool>? StateChanged;

    internal ServerPortPlan? ActivePortPlan { get; private set; }

    private ServerSupervisor()
    {
        try
        {
            // 构造 JobObject，killOnClose 为 false，由上层生命周期策略按需管理
            _jobObject = new JobObject(killOnClose: false);
        }
        catch (Exception ex)
        {
            Debug.WriteLine($"[JobObject Init Warning] {ex.Message}");
        }
    }

    public string FindPythonPath()
    {
        // 1. 优先查找应用目录下的独立嵌入式运行时 (便携/安装包优先)
        string appBase = AppDomain.CurrentDomain.BaseDirectory;
        string[] bundledCandidates = [
            Path.Combine(appBase, "runtime", "python", "python.exe"),
            Path.Combine(appBase, "runtime", "python.exe"),
            Path.Combine(appBase, "python", "python.exe"),
            Path.Combine(appBase, "python_embed", "python.exe")
        ];

        foreach (var candidate in bundledCandidates)
        {
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }

        // 便携版随附 Python 3.14，开发环境优先使用在本机注册的同版解释器。
        var standardCandidates = new List<string>();
        try
        {
            using var machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64);
            using var installPath = machine.OpenSubKey(@"SOFTWARE\Python\PythonCore\3.14\InstallPath");
            string? executablePath = installPath?.GetValue("ExecutablePath") as string;
            string? installDirectory = installPath?.GetValue(null) as string;
            if (!string.IsNullOrWhiteSpace(executablePath))
                standardCandidates.Add(Environment.ExpandEnvironmentVariables(executablePath.Trim('"')));
            if (!string.IsNullOrWhiteSpace(installDirectory))
                standardCandidates.Add(Path.Combine(Environment.ExpandEnvironmentVariables(installDirectory.Trim('"')), "python.exe"));
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException
            or System.Security.SecurityException or ArgumentException)
        {
            Debug.WriteLine($"[Python] 无法读取系统安装记录：{error.Message}");
        }

        string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        standardCandidates.AddRange([
            Path.Combine(localAppData, "Python", "bin", "python.exe"),
            Path.Combine(localAppData, "Programs", "Python", "Python314", "python.exe"),
            Path.Combine(localAppData, "Programs", "Python", "Python313", "python.exe"),
            Path.Combine(localAppData, "Programs", "Python", "Python312", "python.exe"),
            Path.Combine(localAppData, "Programs", "Python", "Python311", "python.exe"),
            Path.Combine(localAppData, "Programs", "Python", "Python310", "python.exe"),
            @"C:\Program Files\Python314\python.exe",
            @"C:\Program Files\Python313\python.exe",
            @"C:\Program Files\Python312\python.exe",
            @"C:\Program Files\Python311\python.exe",
            @"C:\Program Files\Python310\python.exe"
        ]);

        foreach (var candidate in standardCandidates)
        {
            if (Path.IsPathFullyQualified(candidate) && File.Exists(candidate))
            {
                try
                {
                    if (new FileInfo(candidate).Length > 0)
                        return candidate;
                }
                catch { }
            }
        }

        // 3. 查找环境变量中的 python (严格过滤 WindowsApps 假别名与空文件)
        string? envPath = Environment.GetEnvironmentVariable("PATH");
        if (!string.IsNullOrEmpty(envPath))
        {
            foreach (string p in envPath.Split(Path.PathSeparator))
            {
                string dirTrimmed = p.Trim();
                if (dirTrimmed.Contains("WindowsApps", StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }
                string candidate = Path.Combine(dirTrimmed, "python.exe");
                if (File.Exists(candidate))
                {
                    try
                    {
                        if (new FileInfo(candidate).Length > 0)
                            return candidate;
                    }
                    catch { }
                }
            }
        }

        return "python.exe";
    }

    public string? FindServerDir()
    {
        // 1. 若外部显式指定了路径（含本地持久化的自定义路径）
        string? custom = !string.IsNullOrWhiteSpace(CustomServerDir)
            ? CustomServerDir
            : AppConfigManager.LoadCustomServerDir();
        if (!string.IsNullOrWhiteSpace(custom) && Directory.Exists(custom) && File.Exists(Path.Combine(custom, "main.py")))
        {
            LastResolvedServerDir = Path.GetFullPath(custom);
            return LastResolvedServerDir;
        }

        string current = AppDomain.CurrentDomain.BaseDirectory;

        // 2. 优先检查本地同级发布目录（打包发布安装的标准形态）
        string[] localCandidates = [
            Path.Combine(current, "server"),
            Path.Combine(current, "v5_server"),
            Path.GetFullPath(Path.Combine(current, @"..\server")),
            Path.GetFullPath(Path.Combine(current, @"..\v5_server"))
        ];

        foreach (var c in localCandidates)
        {
            if (Directory.Exists(c) && File.Exists(Path.Combine(c, "main.py")))
            {
                LastResolvedServerDir = Path.GetFullPath(c);
                return LastResolvedServerDir;
            }
        }

        // 3. 向上逐级回溯寻找源码工作区（开发与调试形态，支持多级 bin/x64/Debug/net10.../win-x64 嵌套）
        DirectoryInfo? dir = new DirectoryInfo(current);
        string? repositoryServerDir = null;
        for (int i = 0; i < 12 && dir != null; i++)
        {
            string probeV5 = Path.Combine(dir.FullName, "lua解析", "v5_server");
            if (Directory.Exists(probeV5) && File.Exists(Path.Combine(probeV5, "main.py")))
            {
                LastResolvedServerDir = Path.GetFullPath(probeV5);
                return LastResolvedServerDir;
            }

            string probeServer = Path.Combine(dir.FullName, "server");
            if (Directory.Exists(probeServer) && File.Exists(Path.Combine(probeServer, "main.py")))
            {
                LastResolvedServerDir = Path.GetFullPath(probeServer);
                return LastResolvedServerDir;
            }

            string probeAlpha = Path.Combine(dir.FullName, "AlphaPerseiCluster", "server");
            if (Directory.Exists(probeAlpha) && File.Exists(Path.Combine(probeAlpha, "main.py")))
            {
                LastResolvedServerDir = Path.GetFullPath(probeAlpha);
                return LastResolvedServerDir;
            }

            string repositoryProject = Path.Combine(dir.FullName, "LocalServer", "LocalServer.csproj");
            string repositoryV5Server = Path.Combine(dir.FullName, "v5_server");
            if (repositoryServerDir == null && File.Exists(repositoryProject)
                && File.Exists(Path.Combine(repositoryV5Server, "main.py")))
            {
                repositoryServerDir = repositoryV5Server;
            }

            dir = dir.Parent;
        }

        // 4. 桌面工作区及环境变量兜底
        string desktopV5 = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Desktop), "lua解析", "v5_server");
        if (Directory.Exists(desktopV5) && File.Exists(Path.Combine(desktopV5, "main.py")))
        {
            LastResolvedServerDir = Path.GetFullPath(desktopV5);
            return LastResolvedServerDir;
        }

        string? envServer = Environment.GetEnvironmentVariable("AETHERGAZER_SERVER_DIR");
        if (!string.IsNullOrWhiteSpace(envServer) && Directory.Exists(envServer) && File.Exists(Path.Combine(envServer, "main.py")))
        {
            LastResolvedServerDir = Path.GetFullPath(envServer);
            return LastResolvedServerDir;
        }

        if (repositoryServerDir != null)
        {
            LastResolvedServerDir = Path.GetFullPath(repositoryServerDir);
            return LastResolvedServerDir;
        }

        return null;
    }

    public string? FindV5ServerDir() => FindServerDir();

    /// <summary>
    /// 重新接管面板先前保留在后台运行的服务进程
    /// </summary>
    public bool TryAttachExistingServer()
    {
        lock (_lock)
        {
            if (_stopTask is not null) return false;
            if (IsRunning) return true;

            var (pid, savedDir, processStartTime) = AppConfigManager.LoadServerState();
            if (pid is not > 0 || processStartTime is null) return false;

            Process? process = null;
            try
            {
                process = Process.GetProcessById(pid.Value);
                // 用 PID 和 Windows 进程启动时间共同确认面板此前启动的实例。
                if (process.HasExited || process.StartTime.ToUniversalTime() != processStartTime.Value.UtcDateTime ||
                    !process.ProcessName.Contains("python", StringComparison.OrdinalIgnoreCase))
                {
                    process.Dispose();
                    return false;
                }

                if (!string.IsNullOrEmpty(savedDir) && Directory.Exists(savedDir))
                    LastResolvedServerDir = savedDir;
                else
                    FindServerDir();
                if (!string.IsNullOrEmpty(LastResolvedServerDir))
                    ConfigureConsoleUris(LastResolvedServerDir);

                process.Exited += (sender, _) =>
                {
                    var exitedProcess = (Process)sender!;
                    lock (_lock)
                    {
                        if (_stopTask is not null || !ReferenceEquals(_serverProcess, exitedProcess)) return;
                        LogReceived?.Invoke($"[ServerSupervisor] 接管的后台服务主进程 (PID: {pid}) 已退出。");
                        CompleteStop(exitedProcess);
                    }
                };
                _serverProcess = process;
                IsAttached = true;
                process.EnableRaisingEvents = true;
            }
            catch (Exception ex) when (ex is ArgumentException or InvalidOperationException or Win32Exception)
            {
                if (ReferenceEquals(_serverProcess, process))
                {
                    _serverProcess = null;
                    IsAttached = false;
                }
                process?.Dispose();
                Debug.WriteLine($"[TryAttachExistingServer Error] {ex.Message}");
                return false;
            }

            if (!ReferenceEquals(_serverProcess, process)) return false;
            LogReceived?.Invoke($"[ServerSupervisor] 成功自动接管后台运行中的 Python 服务端 (PID: {pid})。");
            StateChanged?.Invoke(true);
            return true;
        }
    }

    /// <summary>
    /// 解除对当前服务进程的界面托管，使其在后台独立继续运行
    /// </summary>
    public bool DetachServer()
    {
        lock (_lock)
        {
            if (_stopTask is not null) return false;
            if (_serverProcess != null && !_serverProcess.HasExited)
            {
                int pid = _serverProcess.Id;
                AppConfigManager.SaveServerState(pid, LastResolvedServerDir ?? "", _serverProcess.StartTime);
                LogReceived?.Invoke($"[ServerSupervisor] 用户选择在后台保留服务，正在解除与进程 (PID: {pid}) 的界面托管...");

                try
                {
                    _serverProcess.EnableRaisingEvents = false;
                }
                catch { }

                _serverProcess = null;
                IsAttached = false;
            }
            return true;
        }
    }

    internal PortConflict[] ScanPortConflicts()
    {
        string? serverDir = FindServerDir();
        var plan = ServerPortPlan.Read(serverDir);
        var recorded = AppConfigManager.LoadServerState();
        bool running = IsRunning;
        var bindings = ScanListeners(plan);
        var conflicts = new List<PortConflict>();
        foreach (var group in bindings.GroupBy(binding => binding.Pid))
        {
            string processName = "无法读取进程";
            string? startedAt = null;
            bool recoverable = false;
            try
            {
                using var process = Process.GetProcessById(group.Key);
                processName = process.ProcessName;
                startedAt = process.StartTime.ToUniversalTime().ToString("o");
                recoverable = !running && MatchesRecordedOwner(process, serverDir, recorded);
            }
            catch (Exception ex) when (ex is ArgumentException or InvalidOperationException or Win32Exception)
            { }
            conflicts.Add(new(group.Key, processName, startedAt, recoverable, group.ToArray()));
        }
        return conflicts.ToArray();
    }

    internal int RecoverPortOwner(int pid, string startedAt)
    {
        lock (_lock)
        {
            if (IsRunning || _stopTask is not null)
                throw new InvalidOperationException("当前内核仍在运行，请使用正常停服。");
            string? serverDir = FindServerDir();
            if (!ScanListeners(ServerPortPlan.Read(serverDir)).Any(binding => binding.Pid == pid))
                throw new InvalidOperationException("端口占用已经变化，请重新检查。");

            using var process = Process.GetProcessById(pid);
            // Hold a Windows handle so the kill cannot target a reused PID.
            _ = process.SafeHandle;
            if (process.StartTime.ToUniversalTime().ToString("o") != startedAt ||
                !MatchesRecordedOwner(process, serverDir, AppConfigManager.LoadServerState()))
                throw new InvalidOperationException("无法确认是本启动壳登记的内核，请重新检查。");

            LogReceived?.Invoke($"[PortManager] 正在回收已登记内核 (PID: {pid})。");
            process.Kill();
            if (!process.WaitForExit(1500))
                throw new InvalidOperationException("尚未确认内核退出，请重新检查端口。");
            return 1;
        }
    }

    private static bool MatchesRecordedOwner(Process process, string? serverDir,
        (int? pid, string? serverDir, DateTimeOffset? processStartTime) recorded)
    {
        return process.Id > 4 && process.Id != Environment.ProcessId && !process.HasExited &&
            recorded.pid == process.Id && recorded.processStartTime is { } time &&
            process.StartTime.ToUniversalTime() == time.UtcDateTime &&
            (process.ProcessName.Equals("python", StringComparison.OrdinalIgnoreCase) ||
             process.ProcessName.Equals("pythonw", StringComparison.OrdinalIgnoreCase)) &&
            !string.IsNullOrEmpty(serverDir) && !string.IsNullOrEmpty(recorded.serverDir) &&
            string.Equals(Path.TrimEndingDirectorySeparator(Path.GetFullPath(serverDir)),
                          Path.TrimEndingDirectorySeparator(Path.GetFullPath(recorded.serverDir)),
                          StringComparison.OrdinalIgnoreCase);
    }

    private static PortBinding[] ScanListeners(ServerPortPlan plan)
    {
        using var scanner = Process.Start(new ProcessStartInfo
        {
            FileName = Path.Combine(Environment.SystemDirectory, "netstat.exe"),
            Arguments = "-ano",
            RedirectStandardOutput = true,
            UseShellExecute = false,
            CreateNoWindow = true,
        }) ?? throw new InvalidOperationException("无法启动端口扫描。");
        Task<string> output = scanner.StandardOutput.ReadToEndAsync();
        if (!scanner.WaitForExit(4000))
        {
            scanner.Kill();
            throw new TimeoutException("端口扫描超时，请重试。");
        }
        if (scanner.ExitCode != 0)
            throw new InvalidOperationException("端口扫描失败，请重试。");
        return plan.ParseListeners(output.GetAwaiter().GetResult());
    }

    public Task<bool> StartServerAsync(IEnumerable<string>? arguments = null) =>
        StartOwnedServer(arguments?.ToArray() ?? []);

    internal ServerPortPlan GetStatusPortPlan(string? serverDir)
    {
        if (IsRunning && ActivePortPlan is { } active) return active;
        try
        {
            return ServerPortPlan.Read(serverDir);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException
                                   or InvalidOperationException or ArgumentException)
        {
            return ServerPortPlan.Default;
        }
    }

    private void ConfigureConsoleUris(string serverDir)
    {
        var plan = GetStatusPortPlan(serverDir);
        ActivePortPlan = plan;
        string host = plan.WebBind.Equals(IPAddress.Any) ? "127.0.0.1" : plan.WebBind.ToString();
        ConsoleHttpsUri = new UriBuilder("https", host, plan.Https).Uri;
        ConsoleBaseUri = plan.Http == 0 ? ConsoleHttpsUri : new UriBuilder("http", host, plan.Http).Uri;
    }

    private Task<bool> StartOwnedServer(string[] arguments)
    {
        lock (_lock)
        {
            if (_stopTask is not null) return Task.FromResult(false);
            if (IsRunning)
            {
                return Task.FromResult(true);
            }

            string pythonExe = FindPythonPath();
            string? srvDir = FindServerDir();

            if (string.IsNullOrEmpty(srvDir))
            {
                LogReceived?.Invoke("[ServerSupervisor ERROR] 未能定位到服务核心目录 (main.py)，请核实安装路径！");
                return Task.FromResult(false);
            }

            string mainPy = Path.Combine(srvDir, "main.py");
            var startInfo = ServerProcessStartInfo.Create(pythonExe, mainPy, srvDir, arguments);
            startInfo.Environment["AG_LAUNCH_SUPERVISOR"] = "windows";
            ConfigureConsoleUris(srvDir);

            var process = new Process { StartInfo = startInfo };
            try
            {
                process.OutputDataReceived += (_, e) =>
                {
                    if (e.Data != null)
                    {
                        LogReceived?.Invoke(e.Data);
                    }
                };
                process.ErrorDataReceived += (_, e) =>
                {
                    if (e.Data != null)
                    {
                        LogReceived?.Invoke($"[STDERR] {e.Data}");
                    }
                };
                process.Exited += (sender, _) =>
                {
                    var exitedProcess = (Process)sender!;
                    lock (_lock)
                    {
                        if (_stopTask is not null || !ReferenceEquals(_serverProcess, exitedProcess)) return;
                        // main.py returns 75 after a panel-requested graceful shutdown.
                        bool restart = exitedProcess.ExitCode == 75;
                        LogReceived?.Invoke($"[ServerSupervisor] 服务主进程 (PID: {exitedProcess.Id}) 已退出。");
                        CompleteStop(exitedProcess);
                        if (restart)
                            StartOwnedServer(arguments);
                    }
                };

                if (!process.Start())
                {
                    process.Dispose();
                    return Task.FromResult(false);
                }

                _serverProcess = process;
                IsAttached = false;
                AppConfigManager.SaveServerState(process.Id, srvDir, process.StartTime);

                _jobObject?.AddProcess(process);
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                process.EnableRaisingEvents = true;
                if (!ReferenceEquals(_serverProcess, process)) return Task.FromResult(false);

                LogReceived?.Invoke($"[ServerSupervisor] 服务进程已启动，PID: {process.Id}，工作目录: {srvDir}");
                StateChanged?.Invoke(true);
                return Task.FromResult(true);
            }
            catch (Exception ex)
            {
                if (!ReferenceEquals(_serverProcess, process)) process.Dispose();
                LogReceived?.Invoke($"[ServerSupervisor ERROR] 启动服务进程异常: {ex.Message}");
                return Task.FromResult(false);
            }
        }
    }

    public Task<bool> StopServerAsync()
    {
        lock (_lock)
        {
            if (_stopTask is not null) return _stopTask;
            if (_serverProcess is not Process process) return Task.FromResult(true);
            _stopTask = Task.Run(() => StopOwnedProcess(process));
            return _stopTask;
        }
    }

    private bool StopOwnedProcess(Process process)
    {
        bool stopped = false;
        try
        {
            if (!process.HasExited)
            {
                LogReceived?.Invoke("[ServerSupervisor] 正在停止服务端进程树...");
                try { process.Kill(entireProcessTree: true); }
                catch (InvalidOperationException) when (process.HasExited) { }
            }
            stopped = process.WaitForExit(3000);
            if (!stopped)
                LogReceived?.Invoke("[ServerSupervisor WARNING] 等待服务进程退出超时。");
        }
        catch (Exception ex) when (ex is InvalidOperationException or Win32Exception or AggregateException)
        {
            stopped = process.HasExited;
            LogReceived?.Invoke($"[ServerSupervisor WARNING] 终止进程树异常: {ex.Message}");
        }
        finally
        {
            lock (_lock)
            {
                // 退出事件在主动停服期间让这里统一清理。补查超时边界上的退出。
                try
                {
                    if (stopped || process.HasExited)
                    {
                        CompleteStop(process);
                        stopped = true;
                    }
                }
                finally { _stopTask = null; }
            }
        }
        return stopped;
    }

    private void CompleteStop(Process process)
    {
        _serverProcess = null;
        IsAttached = false;
        process.Dispose();
        AppConfigManager.ClearServerState();
        StateChanged?.Invoke(false);
    }

    public void Dispose()
    {
        StopServerAsync().GetAwaiter().GetResult();
        _jobObject?.Dispose();
        _jobObject = null;
    }
}
