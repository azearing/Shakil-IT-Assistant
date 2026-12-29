# Shakil IT Assistant

Windows 11-এর জন্য .NET 8 WPF desktop assistant এবং background monitoring service-এর source project।

## Build
GitHub Actions-এ **Build Shakil IT Assistant (Windows x64)** workflow চালান। সফল হলে Artifacts থেকে `ShakilITAssistant-Windows-x64` ZIP ডাউনলোড করুন।

## অন্তর্ভুক্তি
- WPF dashboard: CPU, RAM, disk এবং network status
- Background Windows Service: read-only disk/network monitoring
- User-triggered Microsoft Defender Quick Scan
- Confirmation-gated SFC/DISM/DNS actions
- Optional OpenAI-compatible provider fallback
- Windows speech output

## নিরাপত্তা
API key source code বা config-এ রাখবেন না। Environment variable ব্যবহার করুন। App Defender বা Smart App Control বন্ধ করে না, এবং AI output-কে সরাসরি command হিসেবে চালায় না।

## অবস্থা
এটি source project; Windows compile, runtime, service install ও certification এখনো Windows environment-এ যাচাই করতে হবে। Store name reservation মানে Store approval নয়।
