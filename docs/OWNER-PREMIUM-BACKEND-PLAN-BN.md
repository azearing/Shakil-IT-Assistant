# Owner Dashboard ও Premium Backend — প্রস্তুতি

## নিরাপত্তা নীতি
- Owner authentication অবশ্যই server-side; client app-এ admin password বা secret রাখা যাবে না।
- MFA বাধ্যতামূলক করতে হবে; owner session-এ short expiry, rate limit, audit log ও recovery procedure লাগবে।
- Premium entitlement server থেকে যাচাই হবে; local config/Transaction ID দিয়ে একা Premium unlock করা যাবে না।
- bKash Personal নম্বরে manual payment হলে owner transaction independently verify করে approve করবেন। এটি automated merchant payment API নয়।
- Binance Pay integration কেবল merchant onboarding, API credentials, webhook signature verification এবং বাংলাদেশে প্রযোজ্য আইনগত অনুমোদন নিশ্চিত হলে সক্রিয় হবে।
- Payment webhook idempotent হতে হবে; একই transaction দ্বিতীয়বার credit করা যাবে না।
- Subscription revoke/approve/reject প্রতিটি কাজে actor, timestamp, reason ও payment reference audit log-এ রাখতে হবে।

## Deployment-এর আগে প্রয়োজনীয় মালিক-নিয়ন্ত্রিত তথ্য
1. HTTPS backend hosting/domain এবং database.
2. Owner-এর MFA-enabled identity account.
3. bKash merchant/authorized payment arrangement থাকলে provider-এর official API credentials; Personal account হলে manual review workflow.
4. International payment provider-এর approved merchant account ও webhook secrets.
5. Privacy policy, refund/renewal terms, support contact ও tax/business compliance review.

## বর্তমান অবস্থা
এটি implementation/security checklist; production owner dashboard, identity provider, database, webhook endpoints বা payment processing এখনো deployed নয়। কোনো payment gateway সক্রিয় বলে দাবি করা হচ্ছে না।
