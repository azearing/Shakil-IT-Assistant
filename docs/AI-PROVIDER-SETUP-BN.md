# AI Provider Setup (বাংলা)

Desktop app-এ OpenAI-compatible Chat Completions API-এর primary/fallback client যোগ করা হয়েছে। এটি API key-কে source code-এ রাখে না। AI provider-এ ডায়াগনস্টিক পাঠানোর আগে ব্যবহারকারীর সম্মতি UI থেকে নিতে হবে; স্বয়ংক্রিয়ভাবে ব্যক্তিগত ফাইল বা সম্পূর্ণ রিপোর্ট পাঠানো যাবে না।

## Windows Environment Variables
PowerShell-এ বর্তমান user-এর জন্য (নিজের provider-এর তথ্য বসাবেন):

```powershell
[Environment]::SetEnvironmentVariable('SHAKIL_AI_PRIMARY_URL','https://YOUR-PROVIDER.example/v1','User')
[Environment]::SetEnvironmentVariable('SHAKIL_AI_PRIMARY_KEY','YOUR-API-KEY','User')
[Environment]::SetEnvironmentVariable('SHAKIL_AI_PRIMARY_MODEL','YOUR-MODEL','User')
[Environment]::SetEnvironmentVariable('SHAKIL_AI_FALLBACK_URL','https://YOUR-FALLBACK.example/v1','User')
[Environment]::SetEnvironmentVariable('SHAKIL_AI_FALLBACK_KEY','YOUR-FALLBACK-KEY','User')
[Environment]::SetEnvironmentVariable('SHAKIL_AI_FALLBACK_MODEL','YOUR-FALLBACK-MODEL','User')
```

তারপর app বন্ধ করে আবার খুলুন। Provider key ব্যক্তিগত রাখুন; GitHub, screenshot বা public issue-তে দেবেন না। API provider-এর data retention, billing, model availability এবং rate limits তাদের নিজস্ব শর্তের ওপর নির্ভর করে।

## সীমাবদ্ধতা
এই commit-এ provider client ও fallback request logic আছে। Dashboard-এর AI chat/diagnostic workflow-তে এটি এখনো wired হয়নি, provider credentials না থাকলে request কাজ করবে না, এবং কোনো provider-এর সাথে live call এই CI build-এ যাচাই করা হয়নি। AI response কখনো সরাসরি shell command হিসেবে চালানো যাবে না।
