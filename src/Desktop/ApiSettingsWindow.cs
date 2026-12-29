using System.Runtime.InteropServices;
using System.Security;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace ShakilITAssistant.Desktop;

public sealed record AiProviderSettings(string PrimaryUrl, string PrimaryKey, string PrimaryModel,
    string FallbackUrl, string FallbackKey, string FallbackModel);

public static class ProviderSettingsStore
{
    private const string Target = "ShakilITAssistant.AiProviders";
    public static AiProviderSettings? Load()
    {
        if (!CredRead(Target, 1, 0, out var ptr)) return null;
        try
        {
            var c = Marshal.PtrToStructure<Credential>(ptr);
            var bytes = new byte[c.CredentialBlobSize];
            Marshal.Copy(c.CredentialBlob, bytes, 0, bytes.Length);
            return JsonSerializer.Deserialize<AiProviderSettings>(Encoding.UTF8.GetString(bytes));
        }
        finally { CredFree(ptr); }
    }
    public static void Save(AiProviderSettings settings)
    {
        var bytes = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(settings));
        var pin = GCHandle.Alloc(bytes, GCHandleType.Pinned);
        try
        {
            var c = new Credential { Type = 1, TargetName = Target, CredentialBlobSize = (uint)bytes.Length,
                CredentialBlob = pin.AddrOfPinnedObject(), Persist = 2, UserName = Environment.UserName };
            if (!CredWrite(ref c, 0)) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        }
        finally { pin.Free(); Array.Clear(bytes); }
    }
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct Credential
    {
        public uint Flags, Type;
        public string TargetName;
        public string? Comment;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        public uint CredentialBlobSize;
        public IntPtr CredentialBlob;
        public uint Persist, AttributeCount;
        public IntPtr Attributes;
        public string? TargetAlias, UserName;
    }
    [DllImport("advapi32.dll", EntryPoint = "CredWriteW", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)] private static extern bool CredWrite(ref Credential userCredential, uint flags);
    [DllImport("advapi32.dll", EntryPoint = "CredReadW", CharSet = CharSet.Unicode, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)] private static extern bool CredRead(string target, uint type, uint flags, out IntPtr credential);
    [DllImport("advapi32.dll")] private static extern void CredFree(IntPtr buffer);
}

public sealed class ApiSettingsWindow : Window
{
    private readonly TextBox[] fields = new TextBox[6];
    private readonly TextBlock status;
    public ApiSettingsWindow()
    {
        Title = "AI Provider Management — Shakil IT Assistant";
        Width = 650; Height = 690; MinWidth = 560; WindowStartupLocation = WindowStartupLocation.CenterOwner;
        Background = new SolidColorBrush(Color.FromRgb(11,16,32)); Foreground = Brushes.White;
        var root = new StackPanel { Margin = new Thickness(24) };
        root.Children.Add(new TextBlock { Text = "AI Provider Management", FontSize = 24, FontWeight = FontWeights.Bold, Margin = new Thickness(0,0,0,6) });
        root.Children.Add(new TextBlock { Text = "Primary ব্যর্থ হলে Fallback স্বয়ংক্রিয়ভাবে চেষ্টা হবে। API Key Windows Credential Manager-এ সংরক্ষিত হবে।", TextWrapping = TextWrapping.Wrap, Foreground = Brushes.LightGray, Margin = new Thickness(0,0,0,16) });
        var labels = new[] { "Primary API URL", "Primary API Key", "Primary Model ID", "Fallback API URL", "Fallback API Key", "Fallback Model ID" };
        var saved = ProviderSettingsStore.Load();
        var vals = saved is null ? new[] { "https://openrouter.ai/api/v1", "", "", "https://generativelanguage.googleapis.com/v1beta/openai", "", "" }
            : new[] { saved.PrimaryUrl, saved.PrimaryKey, saved.PrimaryModel, saved.FallbackUrl, saved.FallbackKey, saved.FallbackModel };
        for (int i=0;i<6;i++)
        {
            root.Children.Add(new TextBlock { Text = labels[i], Foreground = Brushes.LightSteelBlue, Margin = new Thickness(0,8,0,4) });
            fields[i] = new TextBox { Text = vals[i], Padding = new Thickness(10,8,10,8), Background = new SolidColorBrush(Color.FromRgb(21,29,49)), Foreground = Brushes.White, BorderBrush = new SolidColorBrush(Color.FromRgb(55,70,95)) };
            if (i==1 || i==4) fields[i].ToolTip = "Key will be stored in Windows Credential Manager. Do not share it.";
            root.Children.Add(fields[i]);
        }
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0,18,0,10) };
        var save = new Button { Content = "Save Securely", Padding = new Thickness(18,10,18,10), Margin = new Thickness(0,0,10,0) };
        save.Click += (_,_) => SaveSettings();
        var test = new Button { Content = "Test AI Connection", Padding = new Thickness(18,10,18,10) };
        test.Click += async (_,_) => { try { SaveSettings(); status.Text = "AI সংযোগ পরীক্ষা চলছে..."; var answer = await new AiProviderClient().AskAsync("You are a connectivity test. Reply briefly.", "Reply exactly: Shakil AI connection successful."); status.Text = "সফল: " + answer; } catch(Exception ex) { status.Text = "ব্যর্থ: " + ex.Message; } };
        buttons.Children.Add(save); buttons.Children.Add(test); root.Children.Add(buttons);
        status = new TextBlock { TextWrapping = TextWrapping.Wrap, Foreground = Brushes.LightGreen, Margin = new Thickness(0,8,0,0) };
        root.Children.Add(status);
        Content = new ScrollViewer { Content = root, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    }
    private void SaveSettings()
    {
        if (string.IsNullOrWhiteSpace(fields[0].Text) || string.IsNullOrWhiteSpace(fields[2].Text))
            throw new InvalidOperationException("Primary URL এবং Model ID দিন।");
        if (!Uri.TryCreate(fields[0].Text, UriKind.Absolute, out var p) || p.Scheme != Uri.UriSchemeHttps)
            throw new InvalidOperationException("Primary URL অবশ্যই HTTPS হতে হবে।");
        if (!string.IsNullOrWhiteSpace(fields[3].Text) && (!Uri.TryCreate(fields[3].Text, UriKind.Absolute, out var f) || f.Scheme != Uri.UriSchemeHttps))
            throw new InvalidOperationException("Fallback URL অবশ্যই HTTPS হতে হবে।");
        ProviderSettingsStore.Save(new AiProviderSettings(fields[0].Text.Trim(), fields[1].Text.Trim(), fields[2].Text.Trim(),
            fields[3].Text.Trim(), fields[4].Text.Trim(), fields[5].Text.Trim()));
        status.Text = "সেটিংস Windows Credential Manager-এ নিরাপদভাবে সংরক্ষিত হয়েছে।";
    }
}
