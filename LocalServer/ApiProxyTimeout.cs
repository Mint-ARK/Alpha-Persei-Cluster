using System;
using System.Net.Http;
using System.Threading;

namespace LocalServer;

internal static class ApiProxyTimeout
{
    internal static TimeSpan ForRequest(HttpMethod method, string path)
    {
        // The selected, save-scoped API configuration controls AI deadlines.
        return method == HttpMethod.Post && path is (
            "/api/gm/aichat/chat" or "/api/gm/aichat/send" or
            "/api/gm/aichat/test_chat" or "/api/gm/aichat/test_connection" or
            "/api/gm/aichat/compact")
            ? Timeout.InfiniteTimeSpan
            : TimeSpan.FromSeconds(30);
    }
}
