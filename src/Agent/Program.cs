using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

Host.CreateDefaultBuilder(args)
    .UseWindowsService(options => options.ServiceName = "ShakilITAssistantAgent")
    .ConfigureServices(services => services.AddHostedService<MonitorWorker>())
    .Build()
    .Run();

public sealed class MonitorWorker : BackgroundService
{
    private readonly ILogger<MonitorWorker> _logger;
    private readonly string _dataDirectory = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
        "ShakilITAssistant");

    public MonitorWorker(ILogger<MonitorWorker> logger) => _logger = logger;

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        Directory.CreateDirectory(_dataDirectory);
        await WriteLogAsync("Shakil background monitor started.", stoppingToken);

        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                await RunDiagnosticsAsync(stoppingToken);
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
            {
                break;
            }
            catch (Exception ex)
            {
                _logger.LogError(ex, "Unexpected diagnostic failure");
                await WriteLogAsync($"ERROR: {ex.Message}", stoppingToken);
            }

            await Task.Delay(TimeSpan.FromMinutes(5), stoppingToken);
        }
    }

    private async Task RunDiagnosticsAsync(CancellationToken token)
    {
        var findings = new List<string>();
        var driveRoot = Path.GetPathRoot(Environment.GetFolderPath(Environment.SpecialFolder.Windows)) ?? "C:\\";
        var drive = new DriveInfo(driveRoot);
        var freeGb = drive.AvailableFreeSpace / 1024d / 1024d / 1024d;
        var totalGb = drive.TotalSize / 1024d / 1024d / 1024d;

        if (freeGb < 10 || (totalGb > 0 && freeGb / totalGb < 0.10))
            findings.Add($"WARNING: Low system drive space ({freeGb:F1} GB free). No files were deleted.");

        var networkAvailable = NetworkInterface.GetIsNetworkAvailable();
        if (!networkAvailable)
        {
            findings.Add("WARNING: No active network interface. No network settings were changed.");
        }
        else
        {
            var dnsWorks = await CanResolveAsync("www.microsoft.com", token);
            if (!dnsWorks)
            {
                findings.Add("WARNING: DNS lookup failed. Attempting the limited repair: flush local DNS cache.");
                var repaired = await FlushDnsCacheAsync(token);
                if (repaired)
                {
                    await Task.Delay(TimeSpan.FromSeconds(2), token);
                    dnsWorks = await CanResolveAsync("www.microsoft.com", token);
                    findings.Add(dnsWorks
                        ? "REPAIRED: DNS cache flush restored name resolution."
                        : "NOT RESOLVED: DNS cache was flushed, but name resolution still fails. Router/ISP/DNS settings were not changed.");
                }
                else
                {
                    findings.Add("NOT REPAIRED: DNS cache flush could not run (service may lack permission). No other settings were changed.");
                }
            }
            else
            {
                findings.Add("OK: DNS name resolution is working.");
            }
        }

        if (findings.Count == 0) findings.Add("OK: No monitored issues found.");
        var report = $"Checked: {DateTimeOffset.Now:O}{Environment.NewLine}" +
                     $"System drive: {driveRoot} | Free: {freeGb:F1} GB / {totalGb:F1} GB{Environment.NewLine}" +
                     $"Network interface: {(networkAvailable ? "Available" : "Unavailable")}{Environment.NewLine}" +
                     string.Join(Environment.NewLine, findings.Select(item => "• " + item)) +
                     Environment.NewLine + Environment.NewLine;

        await File.AppendAllTextAsync(Path.Combine(_dataDirectory, "agent.log"), report, token);
        await File.WriteAllTextAsync(Path.Combine(_dataDirectory, "status.txt"), report, token);
        foreach (var finding in findings) _logger.LogInformation("{Finding}", finding);
    }

    private static async Task<bool> CanResolveAsync(string host, CancellationToken token)
    {
        try
        {
            var addresses = await Dns.GetHostAddressesAsync(host, token);
            return addresses.Length > 0;
        }
        catch { return false; }
    }

    private static async Task<bool> FlushDnsCacheAsync(CancellationToken token)
    {
        try
        {
            using var process = new Process
            {
                StartInfo = new ProcessStartInfo
                {
                    FileName = "ipconfig.exe",
                    Arguments = "/flushdns",
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                }
            };
            if (!process.Start()) return false;
            await process.WaitForExitAsync(token);
            return process.ExitCode == 0;
        }
        catch { return false; }
    }

    private async Task WriteLogAsync(string message, CancellationToken token)
    {
        var line = $"[{DateTimeOffset.Now:O}] {message}{Environment.NewLine}";
        await File.AppendAllTextAsync(Path.Combine(_dataDirectory, "agent.log"), line, token);
    }
}
