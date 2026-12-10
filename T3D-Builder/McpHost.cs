using System.IO;
using System.Net;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using ModelContextProtocol.AspNetCore;
using ModelContextProtocol.Protocol;

namespace T3D_Builder;

internal sealed class McpHost(CadSession session)
{
    public const int DefaultPort = 8766;
    private WebApplication? _app;
    private McpModel? _model;
    public int? Port { get; private set; }
    public bool Busy { get; private set; }
    public static string Address(int port) => $"http://127.0.0.1:{port}/mcp";
    public async Task Start(int port)
    {
        if (Busy || _app is not null) return;
        if (port is < 1 or > 65535) throw new ArgumentOutOfRangeException(nameof(port));
        Busy = true;
        WebApplication? app = null;
        var model = new McpModel(session);
        try
        {
            var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { Args = [], ContentRootPath = AppContext.BaseDirectory, ApplicationName = typeof(McpHost).Assembly.GetName().Name });
            builder.Logging.ClearProviders();
            builder.Services.Configure<HostOptions>(o => o.ShutdownTimeout = TimeSpan.FromSeconds(2));
            builder.WebHost.ConfigureKestrel(k => { k.Listen(IPAddress.Loopback, port); k.Limits.MaxRequestBodySize = 8 * 1024 * 1024; k.Limits.MaxConcurrentConnections = 24; k.AddServerHeader = false; });
            builder.Services.AddSingleton(model);
            builder.Services.AddMcpServer(o => { o.ServerInfo = new Implementation { Name = "t3d-builder", Version = "1.0.0" }; o.ServerInstructions = CadTools.Instructions; })
                .WithHttpTransport(o => o.SessionMode = HttpServerSessionMode.Stateless).WithTools<CadTools>();
            app = builder.Build();
            app.Use(async (ctx, next) =>
            {
                var host = ctx.Request.Host.Value;
                var origin = ctx.Request.Headers.Origin;
                if ((!string.Equals(host, $"127.0.0.1:{port}", StringComparison.OrdinalIgnoreCase) && !string.Equals(host, $"localhost:{port}", StringComparison.OrdinalIgnoreCase)) ||
                    !IPAddress.Loopback.Equals(ctx.Connection.RemoteIpAddress) ||
                    (origin.Count != 0 && (origin.Count != 1 || !string.Equals(origin[0], $"http://{host}", StringComparison.OrdinalIgnoreCase))))
                {
                    ctx.Response.StatusCode = 403;
                    return;
                }
                await next(ctx);
            });
            app.MapMcp("/mcp");
            await app.StartAsync();
            _app = app; _model = model; Port = port;
        }
        catch { model.Invalidate(); if (app is not null) await app.DisposeAsync(); throw; }
        finally { Busy = false; }
    }
    public async Task Stop()
    {
        if (Busy || _app is not { } app) return;
        Busy = true;
        // Refuse new work immediately; keep Address/Port visible until the server
        // has actually drained, then clear the published state.
        _model?.Invalidate();
        try { await app.StopAsync(); }
        finally
        {
            try { await app.DisposeAsync(); }
            finally { _model = null; _app = null; Port = null; Busy = false; }
        }
    }
}
