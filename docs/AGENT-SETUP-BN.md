# Shakil IT Assistant — Background Agent setup

## কী কাজ করে
Windows Service হিসেবে চালু হলে Agent প্রতি ৫ মিনিটে system drive-এর ফাঁকা জায়গা ও network/DNS resolution পরীক্ষা করে। DNS lookup ব্যর্থ হলে এটি শুধু local DNS cache flush করার চেষ্টা করে; router, DNS server, firewall, registry বা user files পরিবর্তন করে না।

## ইনস্টল
1. GitHub Actions থেকে `ShakilITAssistant-Windows-x64` ZIP ডাউনলোড করে Extract করুন।
2. ZIP-এর `Agent` ফোল্ডারে `ShakilITAssistant.Agent.exe` থাকবে।
3. `scripts/Install-Agent.ps1`-কে Agent EXE-এর পাশে কপি করুন, অথবা scripts ফোল্ডারসহ একই project layout রাখুন।
4. Start menu-তে PowerShell লিখে **Run as administrator** খুলুন।
5. স্ক্রিপ্টের ফোল্ডারে গিয়ে চালান: `Set-ExecutionPolicy -Scope Process Bypass` তারপর `./Install-Agent.ps1`।
6. Windows Services-এ `Shakil IT Assistant Background Agent` Automatic startup হিসেবে থাকবে।

## আনইনস্টল
Administrator PowerShell থেকে `./Uninstall-Agent.ps1` চালান। রিপোর্ট/লগ মুছে ফেলা হয় না।

## রিপোর্ট
`C:\ProgramData\ShakilITAssistant\status.txt` এবং `agent.log`।

## নিরাপত্তা সীমা
এটি এখনো AI সিদ্ধান্ত-নির্ভর repair নয়। Agent arbitrary AI-generated commands চালায় না। DNS cache flush ছাড়া অন্য কোনো repair এই সংস্করণে স্বয়ংক্রিয় নয়। Defender scan, driver repair, Windows Update, file deletion বা network configuration পরিবর্তনের আগে আলাদা permission workflow প্রয়োজন।
