using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.DependencyInjection;
Host.CreateDefaultBuilder(args).UseWindowsService(o=>o.ServiceName="ShakilITAssistantAgent").ConfigureServices(s=>s.AddHostedService<MonitorWorker>()).Build().Run();
public sealed class MonitorWorker:BackgroundService
{
 protected override async Task ExecuteAsync(CancellationToken stoppingToken)
 {
  while(!stoppingToken.IsCancellationRequested)
  {
   try {
    var d=new DriveInfo("C");
    var dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),"ShakilITAssistant");
    Directory.CreateDirectory(dir);
    var report=$"Checked: {DateTimeOffset.Now:O}\nC free GB: {d.AvailableFreeSpace/1024d/1024/1024:F1}\nNetwork: {System.Net.NetworkInformation.NetworkInterface.GetIsNetworkAvailable()}";
    await File.WriteAllTextAsync(Path.Combine(dir,"status.txt"),report,stoppingToken);
   } catch { }
   await Task.Delay(TimeSpan.FromMinutes(15),stoppingToken);
  }
 }
}