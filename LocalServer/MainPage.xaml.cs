using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.Web.WebView2.Core;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Windows.UI;

namespace LocalServer;

public sealed partial class MainPage : Page
{
    private readonly HostBridge _bridge;
    private bool _isWebViewInitialized;
    private bool _isSplashDismissed;
    private bool _isSplashWebViewInitialized;
    private DispatcherTimer? _splashSafetyTimer;

    private const string VirtualHostName = "localserver.app";
    private const string VirtualOrigin = "http://" + VirtualHostName;

    private static readonly HttpClient _apiProxyClient = CreateApiProxyClient();

    private static HttpClient CreateApiProxyClient()
    {
        var handler = new HttpClientHandler
        {
            UseProxy = false,
            CookieContainer = new CookieContainer(),
            UseCookies = true,
            AllowAutoRedirect = false,
            ServerCertificateCustomValidationCallback = (_, _, _, _) => true
        };
        return new HttpClient(handler) { Timeout = Timeout.InfiniteTimeSpan };
    }

    public MainPage()
    {
        App.TraceBoot("MainPage.ctor start");
        InitializeComponent();
        _bridge = new HostBridge(DispatcherQueue, TriggerSplashScreen);
        Loaded += MainPage_Loaded;
        App.TraceBoot("MainPage.ctor end");
    }

    private async void MainPage_Loaded(object sender, RoutedEventArgs e)
    {
        try
        {
            App.TraceBoot("MainPage_Loaded start");

            // 1. 优先初始化主 WebView2，避免被后台 python 证书检查阻塞出白屏
            await InitializeMainWebViewAsync();
            App.TraceBoot("InitializeMainWebViewAsync done");

            // 2. 启动屏叠加层（如配置开启）
            if (!AppConfigManager.HasCompletedInitialSplash || AppConfigManager.AlwaysPlaySplash)
            {
                TriggerSplashScreen(isPreview: false);
            }

            // 3. 异步初始化桌面宿主状态（探测服务端、读配置、检查证书与 HOSTS）
            await _bridge.InitializeAsync();
            App.TraceBoot("HostBridge.InitializeAsync done");
        }
        catch (Exception ex)
        {
            App.TraceBoot($"MainPage_Loaded EX: {ex}");
            Debug.WriteLine($"[MainPage_Loaded ERROR] {ex}");
        }
    }

    private async Task InitializeMainWebViewAsync()
    {
        if (_isWebViewInitialized) return;
        try
        {
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string userDataFolder = Path.Combine(localAppData, "LocalServer", "WebView2");
            Directory.CreateDirectory(userDataFolder);
            Environment.SetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER", userDataFolder);

            App.TraceBoot("AppWebView.EnsureCoreWebView2Async start");
            await AppWebView.EnsureCoreWebView2Async();
            App.TraceBoot("AppWebView.EnsureCoreWebView2Async ok");
            bool isDarkInit = AppConfigManager.ResolveIsDarkTheme();
            AppWebView.DefaultBackgroundColor = isDarkInit
                ? Color.FromArgb(255, 17, 17, 19)
                : Color.FromArgb(255, 247, 249, 252);
            var core = AppWebView.CoreWebView2;

            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = true;
            core.Settings.AreDevToolsEnabled = true;

            // WebView2 的磁盘域名映射会在浏览器内部处理整个域名，跳过 WebResourceRequested。
            core.AddWebResourceRequestedFilter(VirtualOrigin + "/*", CoreWebView2WebResourceContext.All,
                CoreWebView2WebResourceRequestSourceKinds.Document);
            core.WebResourceRequested += OnWebResourceRequested;
            core.NewWindowRequested += OnNewWindowRequested;
            core.NavigationCompleted += (_, navArgs) =>
            {
                App.TraceBoot($"AppWebView.NavigationCompleted success={navArgs.IsSuccess} status={navArgs.WebErrorStatus}");
                DispatcherQueue.TryEnqueue(() =>
                {
                    if (BootPlaceholder != null)
                    {
                        BootPlaceholder.Visibility = Visibility.Collapsed;
                    }
                });
            };

            _bridge.AttachWebView(core);
            _isWebViewInitialized = true;

            core.Navigate(VirtualOrigin + "/index.html");
            App.TraceBoot("AppWebView.Navigate called");
        }
        catch (Exception ex)
        {
            App.TraceBoot($"InitializeMainWebViewAsync EX: {ex}");
            Debug.WriteLine($"[MainPage] WebView2 初始化异常: {ex.Message}");
        }
    }

    private void OnNewWindowRequested(CoreWebView2 sender, CoreWebView2NewWindowRequestedEventArgs args)
    {
        args.Handled = true;
        try
        {
            if (!string.IsNullOrWhiteSpace(args.Uri))
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = args.Uri,
                    UseShellExecute = true
                });
            }
        }
        catch { }
    }

    private async void OnWebResourceRequested(CoreWebView2 sender, CoreWebView2WebResourceRequestedEventArgs args)
    {
        if (!Uri.TryCreate(args.Request.Uri, UriKind.Absolute, out var uri) ||
            uri.GetLeftPart(UriPartial.Authority) != VirtualOrigin) return;

        try
        {
            if (uri.AbsolutePath.StartsWith("/api/", StringComparison.OrdinalIgnoreCase))
            {
                var deferral = args.GetDeferral();
                try
                {
                    await ProxyApiRequestAsync(sender, args, uri);
                }
                finally
                {
                    deferral.Complete();
                }
                return;
            }

            const string assetsPrefix = "/extracted_assets/";
            string path = uri.AbsolutePath;
            string? root;
            string relativePath;
            string cacheControl;
            if (path.StartsWith(assetsPrefix, StringComparison.OrdinalIgnoreCase))
            {
                string? serverDir = ServerSupervisor.Instance.FindServerDir();
                root = serverDir is null ? null : Path.Combine(serverDir, "static_web", "extracted_assets");
                relativePath = path[assetsPrefix.Length..];
                cacheControl = "public, max-age=86400";
            }
            else
            {
                root = Path.Combine(AppContext.BaseDirectory, "Assets", "WebUI");
                relativePath = path == "/" ? "index.html" : path[1..];
                cacheControl = "no-store";
            }

            args.Response = OpenLocalResource(sender.Environment, root, relativePath, cacheControl);
        }
        catch (Exception ex)
        {
            App.TraceBoot($"OnWebResourceRequested EX: {ex.Message}");
            args.Response = sender.Environment.CreateWebResourceResponse(null, 500, "Internal Server Error", "");
        }
    }

    private static CoreWebView2WebResourceResponse OpenLocalResource(CoreWebView2Environment environment,
        string? root, string relativePath, string cacheControl)
    {
        if (root is not null)
        {
            string directory = Path.TrimEndingDirectorySeparator(Path.GetFullPath(root)) + Path.DirectorySeparatorChar;
            string decoded = Uri.UnescapeDataString(relativePath).Replace('/', Path.DirectorySeparatorChar);
            string file = Path.GetFullPath(Path.Combine(directory, decoded));
            if (file.StartsWith(directory, StringComparison.OrdinalIgnoreCase) && File.Exists(file))
            {
                var stream = File.OpenRead(file).AsRandomAccessStream();
                return environment.CreateWebResourceResponse(stream, 200, "OK",
                    $"Content-Type: {GetMimeType(file)}\r\nCache-Control: {cacheControl}");
            }
        }

        return environment.CreateWebResourceResponse(null, 404, "Not Found", "Cache-Control: no-store");
    }

    private async Task ProxyApiRequestAsync(CoreWebView2 sender, CoreWebView2WebResourceRequestedEventArgs args, Uri requestUri)
    {
        try
        {
            Uri backend = _bridge.ReadyBackendUri
                ?? throw new InvalidOperationException("Python 内核的 GM 接口尚未就绪");
            Uri targetUri = new(backend, requestUri.PathAndQuery);
            using var msg = new HttpRequestMessage(new HttpMethod(args.Request.Method), targetUri);

            string? contentTypeHeader = null;
            foreach (var header in args.Request.Headers)
            {
                if (header.Key.Equals("Host", StringComparison.OrdinalIgnoreCase) ||
                    header.Key.Equals("Origin", StringComparison.OrdinalIgnoreCase) ||
                    header.Key.Equals("Referer", StringComparison.OrdinalIgnoreCase) ||
                    header.Key.Equals("Content-Length", StringComparison.OrdinalIgnoreCase) ||
                    header.Key.Equals("Connection", StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }
                if (header.Key.Equals("Content-Type", StringComparison.OrdinalIgnoreCase))
                {
                    contentTypeHeader = header.Value;
                    continue;
                }
                msg.Headers.TryAddWithoutValidation(header.Key, header.Value);
            }

            if (args.Request.Content != null)
            {
                using var reqStream = args.Request.Content.AsStreamForRead();
                using var ms = new MemoryStream();
                await reqStream.CopyToAsync(ms);
                var byteContent = new ByteArrayContent(ms.ToArray());
                if (!string.IsNullOrWhiteSpace(contentTypeHeader))
                {
                    byteContent.Headers.TryAddWithoutValidation("Content-Type", contentTypeHeader);
                }
                msg.Content = byteContent;
            }

            using var deadline = new CancellationTokenSource(ApiProxyTimeout.ForRequest(msg.Method, requestUri.AbsolutePath));
            using var resp = await _apiProxyClient.SendAsync(msg, HttpCompletionOption.ResponseContentRead, deadline.Token);
            byte[] respBytes = await resp.Content.ReadAsByteArrayAsync(deadline.Token);

            var headerLines = new List<string>();
            foreach (var h in resp.Headers)
            {
                if (h.Key.Equals("Transfer-Encoding", StringComparison.OrdinalIgnoreCase) ||
                    h.Key.Equals("Connection", StringComparison.OrdinalIgnoreCase))
                    continue;
                foreach (var val in h.Value)
                {
                    headerLines.Add($"{h.Key}: {val}");
                }
            }
            foreach (var h in resp.Content.Headers)
            {
                if (h.Key.Equals("Content-Length", StringComparison.OrdinalIgnoreCase)) continue;
                foreach (var val in h.Value)
                {
                    headerLines.Add($"{h.Key}: {val}");
                }
            }

            var outStream = new MemoryStream(respBytes, writable: false);
            var ras = outStream.AsRandomAccessStream();
            args.Response = sender.Environment.CreateWebResourceResponse(
                ras,
                (int)resp.StatusCode,
                resp.ReasonPhrase ?? "OK",
                string.Join("\r\n", headerLines));
        }
        catch (OperationCanceledException)
        {
            App.TraceBoot($"API proxy timed out: {args.Request.Method} {requestUri.AbsolutePath}");
            WriteProxyError(sender, args, 504, "Gateway Timeout", "等候 Python 内核回复超时，请检查运行日志");
        }
        catch (Exception ex)
        {
            WriteProxyError(sender, args, 503, "Service Unavailable", $"无法连接本地服务端: {ex.Message}");
        }
    }

    private static void WriteProxyError(CoreWebView2 sender, CoreWebView2WebResourceRequestedEventArgs args,
        int status, string reason, string message)
    {
        byte[] bytes = System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(
            new { code = status * 100, msg = message, data = (object?)null });
        var stream = new MemoryStream(bytes, writable: false).AsRandomAccessStream();
        args.Response = sender.Environment.CreateWebResourceResponse(
            stream, status, reason, "Content-Type: application/json; charset=utf-8");
    }

    private static string GetMimeType(string path)
    {
        return Path.GetExtension(path).ToLowerInvariant() switch
        {
            ".html" => "text/html; charset=utf-8",
            ".webp" => "image/webp",
            ".png" => "image/png",
            ".jpg" or ".jpeg" => "image/jpeg",
            ".gif" => "image/gif",
            ".svg" => "image/svg+xml",
            ".ico" => "image/x-icon",
            ".json" => "application/json",
            ".css" => "text/css",
            ".js" => "application/javascript",
            _ => "application/octet-stream"
        };
    }

    #region 品牌启动屏动效 (Brand Splash Screen)

    private async void TriggerSplashScreen(bool isPreview)
    {
        try
        {
            App.TraceBoot($"TriggerSplashScreen(isPreview={isPreview}) start");
            _isSplashDismissed = false;
            bool isDark = AppConfigManager.ResolveIsDarkTheme();
            Color splashBg = isDark ? Color.FromArgb(255, 4, 8, 20) : Color.FromArgb(255, 248, 250, 252);
            SplashOverlay.Background = new SolidColorBrush(splashBg);
            SplashOverlay.Opacity = 1.0;
            SplashOverlay.Visibility = Visibility.Visible;

            if (!_isSplashWebViewInitialized)
            {
                string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                string webView2UserDataFolder = Path.Combine(localAppData, "LocalServer", "WebView2");
                Directory.CreateDirectory(webView2UserDataFolder);
                Environment.SetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER", webView2UserDataFolder);

                await SplashWebView.EnsureCoreWebView2Async();
                SplashWebView.CoreWebView2.Settings.IsStatusBarEnabled = false;
                SplashWebView.CoreWebView2.Settings.AreDevToolsEnabled = false;
                SplashWebView.CoreWebView2.Settings.AreDefaultContextMenusEnabled = false;
                SplashWebView.CoreWebView2.WebMessageReceived += OnSplashWebMessageReceived;
                _isSplashWebViewInitialized = true;
            }

            SplashWebView.DefaultBackgroundColor = splashBg;

            string splashHtmlPath = Path.Combine(AppContext.BaseDirectory, "Assets", "splash.html");
            if (File.Exists(splashHtmlPath))
            {
                string html = File.ReadAllText(splashHtmlPath, Encoding.UTF8);
                string themeInject = $"<script>window.__SPLASH_THEME__=\"{(isDark ? "dark" : "light")}\";</script>";
                int headIdx = html.IndexOf("<head>", StringComparison.OrdinalIgnoreCase);
                html = headIdx >= 0
                    ? html.Insert(headIdx + "<head>".Length, themeInject)
                    : themeInject + html;
                SplashWebView.NavigateToString(html);
            }
            else
            {
                DismissSplashScreen(isPreview);
                return;
            }

            _splashSafetyTimer?.Stop();
            _splashSafetyTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(4500) };
            _splashSafetyTimer.Tick += (s, e) =>
            {
                _splashSafetyTimer?.Stop();
                DismissSplashScreen(isPreview);
            };
            _splashSafetyTimer.Start();
        }
        catch (Exception ex)
        {
            App.TraceBoot($"TriggerSplashScreen EX: {ex}");
            DismissSplashScreen(isPreview);
        }
    }

    private void OnSplashWebMessageReceived(CoreWebView2 sender, CoreWebView2WebMessageReceivedEventArgs args)
    {
        try
        {
            if (args.TryGetWebMessageAsString() == "splash_completed")
            {
                DismissSplashScreen(isPreview: false);
            }
        }
        catch { }
    }

    private void DismissSplashScreen(bool isPreview = false)
    {
        if (_isSplashDismissed) return;
        _isSplashDismissed = true;
        _splashSafetyTimer?.Stop();

        if (!isPreview && !AppConfigManager.HasCompletedInitialSplash)
        {
            AppConfigManager.SavePresentationConfig(hasCompleted: true, alwaysPlay: AppConfigManager.AlwaysPlaySplash);
        }

        try
        {
            var fadeAnim = new Microsoft.UI.Xaml.Media.Animation.DoubleAnimation
            {
                From = 1.0,
                To = 0.0,
                Duration = new Duration(TimeSpan.FromMilliseconds(350)),
                EasingFunction = new Microsoft.UI.Xaml.Media.Animation.CubicEase
                {
                    EasingMode = Microsoft.UI.Xaml.Media.Animation.EasingMode.EaseOut
                }
            };

            var sb = new Microsoft.UI.Xaml.Media.Animation.Storyboard();
            sb.Children.Add(fadeAnim);
            Microsoft.UI.Xaml.Media.Animation.Storyboard.SetTarget(fadeAnim, SplashOverlay);
            Microsoft.UI.Xaml.Media.Animation.Storyboard.SetTargetProperty(fadeAnim, "Opacity");
            sb.Completed += (s, e) =>
            {
                SplashOverlay.Visibility = Visibility.Collapsed;
                SplashOverlay.Opacity = 1.0;
            };
            sb.Begin();
        }
        catch
        {
            SplashOverlay.Visibility = Visibility.Collapsed;
            SplashOverlay.Opacity = 1.0;
        }
    }

    #endregion
}
