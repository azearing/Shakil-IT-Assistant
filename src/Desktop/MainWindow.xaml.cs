using System.Diagnostics;
using System.IO;
using System.Windows;
namespace ShakilITAssistant.Desktop;
public partial class MainWindow : Window
{
 public MainWindow(){InitializeComponent();}
 private void Scan_Click(object sender,RoutedEventArgs e)
 {
  var drive=new DriveInfo("C");
  var ram=GC.GetGCMemoryInfo().TotalAvailableMemoryBytes/(1024d*1024*1024);
  var report=$"সময়: {DateTime.Now}\nC: ড্রাইভ ফাঁকা: {drive.AvailableFreeSpace/1024d/1024/1024:F1} GB / {drive.TotalSize/1024d/1024/1024:F1} GB\nঅ্যাপের GC memory limit: {ram:F1} GB\nনেটওয়ার্ক: {(System.Net.NetworkInformation.NetworkInterface.GetIsNetworkAvailable()?"Connected":"Disconnected")}\n";
  ReportBox.Text=report; StatusText.Text="স্ক্যান সম্পন্ন";
 }
 private void Defender_Click(object sender,RoutedEventArgs e)
 {
  if(MessageBox.Show("Microsoft Defender Quick Scan চালাবেন?","অনুমতি প্রয়োজন",MessageBoxButton.YesNo,MessageBoxImage.Warning)!=MessageBoxResult.Yes)return;
  try { var p=Process.Start(new ProcessStartInfo("powershell.exe","-NoProfile -Command Start-MpScan -ScanType QuickScan"){UseShellExecute=true,Verb="runas"}); ReportBox.Text="Defender scan চালু করার অনুরোধ পাঠানো হয়েছে।"; }
  catch(Exception ex){ReportBox.Text="Scan চালু করা যায়নি: "+ex.Message;}
 }
}