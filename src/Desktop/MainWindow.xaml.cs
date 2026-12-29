using System.Diagnostics;
using System.IO;
using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Threading;

namespace ShakilITAssistant.Desktop;

public partial class MainWindow : Window
{
    private readonly DispatcherTimer _monitorTimer = new() { Interval = TimeSpan.FromMinutes(5) };
    private bool _scanInProgress;

    public MainWindow()
    {
        InitializeComponent();
        _monitorTimer.Tick += (_, _) => RunSystemCheck();
        Closed += (_, _) => _monitorTimer.Stop();
    }

    private void Window_Loaded(object sender, RoutedEventArgs e)
    {
        RunSystemCheck();
        _monitorTimer.Start();
    }

    private void Scan_Click(object sender, RoutedEventArgs e) => RunSystemCheck();

    private void RunSystemCheck()
    {
        if (_scanInProgress) return;
        _scanInProgress = true;
        try
        {
            var drive = new DriveInfo(Path.GetPathRoot(Environment.GetFolderPath(Environment.SpecialFolder.Windows)) ?? "C:\\");
            var freeGb = drive.AvailableFreeSpace / 1024d / 1024d / 1024d;
            var totalGb = drive.TotalSize / 1024d / 1024d / 1024d;
            var memory = GetPhysicalMemory();
            var network = NetworkInterface.GetIsNetworkAvailable();
            var issues = new List<string>();
            if (freeGb < 10 || (totalGb > 0 && freeGb / totalGb < 0.10))
                issues.Add("সতর্কতা: System drive-এ জায়গা কম।");
            if (!network) issues.Add("সতর্কতা: Network connection পাওয়া যাচ্ছে না।");
            if (issues.Count == 0) issues.Add("প্রাথমিক পরীক্ষায় কোনো জরুরি সমস্যা পাওয়া যায়নি।");

            StorageValue.Text = $"{freeGb:F1} GB";
            StorageDetail.Text = $"মোট {totalGb:F1} GB • ফাঁকা জায়গা";
            MemoryValue.Text = memory.HasValue ? $"{memory.Value.TotalGb:F1} GB" : "Unavailable";
            NetworkValue.Text = network ? "Online" : "Offline";
            NetworkDetail.Text = network ? "Network interface connected" : "No active network interface";
            StatusText.Text = $"সর্বশেষ পরীক্ষা: {DateTime.Now:HH:mm:ss} • {issues.Count(x => x.StartsWith("সতর্কতা"))}টি সতর্কতা";

            var report = $"SHAKIL IT ASSISTANT — SYSTEM CHECK\nসময়: {DateTime.Now:yyyy-MM-dd HH:mm:ss}\nWindows: {Environment.OSVersion.VersionString}\nSystem drive: {drive.Name}\nStorage: {freeGb:F1} GB free / {totalGb:F1} GB\nPhysical RAM: {(memory.HasValue ? $"{memory.Value.TotalGb:F1} GB total, {memory.Value.AvailableGb:F1} GB available" : "Could not read")}\nNetwork: {(network ? "Connected" : "Disconnected")}\n\nFINDINGS\n";
            ReportBox.Text = report + string.Join("\n", issues.Select(x => "• " + x)) +
                "\n\nপরীক্ষা স্বয়ংক্রিয়ভাবে প্রতি ৫ মিনিটে পুনরাবৃত্তি হবে।";
        }
        catch (Exception ex)
        {
            StatusText.Text = "পরীক্ষা সম্পন্ন করা যায়নি";
            ReportBox.Text = $"System check error: {ex.Message}";
        }
        finally { _scanInProgress = false; }
    }

    private static (double TotalGb, double AvailableGb)? GetPhysicalMemory()
    {
        try
        {
            var status = new MEMORYSTATUSEX();
            if (!GlobalMemoryStatusEx(status)) return null;
            return (status.ullTotalPhys / 1024d / 1024d / 1024d,
                    status.ullAvailPhys / 1024d / 1024d / 1024d);
        }
        catch { return null; }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
    private sealed class MEMORYSTATUSEX
    {
        public uint dwLength = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX));
        public uint dwMemoryLoad;
        public ulong ullTotalPhys, ullAvailPhys, ullTotalPageFile, ullAvailPageFile,
                     ullTotalVirtual, ullAvailVirtual, ullAvailExtendedVirtual;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Auto, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GlobalMemoryStatusEx([In, Out] MEMORYSTATUSEX lpBuffer);

    private void ApiSettings_Click(object sender, RoutedEventArgs e)
    {
        var window = new ApiSettingsWindow { Owner = this };
        window.ShowDialog();
    }

    private void Defender_Click(object sender, RoutedEventArgs e)
    {
        if (MessageBox.Show("Microsoft Defender Quick Scan চালাবেন?", "অনুমতি প্রয়োজন",
                MessageBoxButton.YesNo, MessageBoxImage.Warning) != MessageBoxResult.Yes) return;
        try
        {
            Process.Start(new ProcessStartInfo("powershell.exe",
                "-NoProfile -Command Start-MpScan -ScanType QuickScan")
            { UseShellExecute = true, Verb = "runas" });
            ReportBox.Text += "\n\nDefender Quick Scan চালু করার অনুরোধ পাঠানো হয়েছে।";
        }
        catch (Exception ex) { ReportBox.Text += $"\n\nScan চালু করা যায়নি: {ex.Message}"; }
    }
}