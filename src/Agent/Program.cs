using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using System.Text.Json;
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
    private ulong? _lastIdle;
    private ulong? _lastKernel;
    private ulong? _lastUser;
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
        var memory = ReadMemory();
        var cpu = ReadCpuUsage();
        var defender = await ReadDefenderStatusAsync(token);
        if (defender is { RealTimeProtectionEnabled: false })
            findings.Add("WARNING: Microsoft Defender real-time protection appears disabled. Agent did not change security settings.");
        if (defender is null)
            findings.Add("INFO: Defender status could not be read (feature unavailable or access denied).");
        if (memory.AvailablePercent < 10)
            findings.Add($"WARNING: Low available physical memory ({memory.AvailablePercent:F0}% available). No processes were terminated.");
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
                     $"CPU usage: {(cpu.HasValue ? $"{cpu.Value:F0}%" : "Unavailable")}{Environment.NewLine}" +
                     $"Physical RAM: {memory.TotalGb:F1} GB total, {memory.AvailableGb:F1} GB available ({memory.AvailablePercent:F0}% free){Environment.NewLine}" +
                     $"Microsoft Defender: {(defender is null ? "Status unavailable" : defender.RealTimeProtectionEnabled ? "Real-time protection ON" : "Real-time protection OFF")}{Environment.NewLine}" +
                     $"System drive: {driveRoot} | Free: {freeGb:F1} GB / {totalGb:F1} GB{Environment.NewLine}" +
                     $"Network interface: {(networkAvailable ? "Available" : "Unavailable")}{Environment.NewLine}" +
                     string.Join(Environment.NewLine, findings.Select(item => "• " + item)) +
                     Environment.NewLine + Environment.NewLine;

        await RotateLogIfNeededAsync(token);
        await File.AppendAllTextAsync(Path.Combine(_dataDirectory, "agent.log"), report, token);
        await File.WriteAllTextAsync(Path.Combine(_dataDirectory, "status.txt"), report, token);
        foreach (var finding in findings) _logger.LogInformation("{Finding}", finding);
    }


    private static (double TotalGb, double AvailableGb, double AvailablePercent) ReadMemory()
    {
        var status = new MEMORYSTATUSEX();
        if (!GlobalMemoryStatusEx(status) || status.ullTotalPhys == 0) return (0, 0, 0);
        var total = status.ullTotalPhys;
        var available = status.ullAvailPhys;
        return (total / 1073741824d, available / 1073741824d, available * 100d / total);
    }

    private double? ReadCpuUsage()
    {
        if (!GetSystemTimes(out var idle, out var kernel, out var user)) return null;
        var idleNow = ToUInt64(idle);
        var kernelNow = ToUInt64(kernel);
        var userNow = ToUInt64(user);
        double? result = null;
        if (_lastIdle.HasValue && _lastKernel.HasValue && _lastUser.HasValue)
        {
            var idleDelta = idleNow - _lastIdle.Value;
            var totalDelta = (kernelNow - _lastKernel.Value) + (userNow - _lastUser.Value);
            if (totalDelta > 0) result = Math.Clamp(100d * (totalDelta - idleDelta) / totalDelta, 0, 100);
        }
        _lastIdle = idleNow; _lastKernel = kernelNow; _lastUser = userNow;
        return result;
    }

    private static ulong ToUInt64(FILETIME value) =>
        ((ulong)value.dwHighDateTime << 32) | value.dwLowDateTime;

    private async Task RotateLogIfNeededAsync(CancellationToken token)
    {
        var path = Path.Combine(_dataDirectory, "agent.log");
        var oldPath = path + ".1";
        var info = new FileInfo(path);
        if (info.Exists && info.Length > 2 * 1024 * 1024)
        {
            if (File.Exists(oldPath)) File.Delete(oldPath);
            File.Move(path, oldPath);
            await File.WriteAllTextAsync(path, $"[{DateTimeOffset.Now:O}] Log rotated.{Environment.NewLine}", token);
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct FILETIME { public uint dwLowDateTime; public uint dwHighDateTime; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
    private sealed class MEMORYSTATUSEX
    {
        public uint dwLength = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX));
        public uint dwMemoryLoad;
        public ulong ullTotalPhys, ullAvailPhys, ullTotalPageFile, ullAvailPageFile,
                     ullTotalVirtual, ullAvailVirtual, ullAvailExtendedVirtual;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GlobalMemoryStatusEx([In, Out] MEMORYSTATUSEX lpBuffer);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetSystemTimes(out FILETIME lpIdleTime, out FILETIME lpKernelTime, out FILETIME lpUserTime);


    private sealed record DefenderStatus(bool RealTimeProtectionEnabled);

    private static async Task<DefenderStatus?> ReadDefenderStatusAsync(CancellationToken token)
    {
        try
        {
            const string script = "$s=Get-MpComputerStatus -ErrorAction Stop; [pscustomobject]@{RealTimeProtectionEnabled=[bool]$s.RealTimeProtectionEnabled} | ConvertTo-Json -Compress";
            using var process = new Process
            {
                StartInfo = new ProcessStartInfo
                {
                    FileName = "powershell.exe",
                    Arguments = "-NoProfile -NonInteractive -Command " + "\"" + script.Replace("\"", "\\\"") + "\"",
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                }
            };
            if (!process.Start()) return null;
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
            timeout.CancelAfter(TimeSpan.FromSeconds(12));
            var outputTask = process.StandardOutput.ReadToEndAsync(timeout.Token);
            await process.WaitForExitAsync(timeout.Token);
            var output = await outputTask;
            if (process.ExitCode != 0 || string.IsNullOrWhiteSpace(output)) return null;
            using var json = JsonDocument.Parse(output);
            if (!json.RootElement.TryGetProperty("RealTimeProtectionEnabled", out var enabled)) return null;
            return new DefenderStatus(enabled.GetBoolean());
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested) { return null; }
        catch { return null; }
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
