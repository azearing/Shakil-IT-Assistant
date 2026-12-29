# Microsoft Store Signing & Certification

MSIX artifact বর্তমানে unsigned. Signed package তৈরি করতে publisher identity-এর সাথে মেলা signing certificate (PFX) এবং password GitHub Actions Secrets-এ owner-কে দিতে হবে। Certificate/password source code বা repository file-এ রাখা যাবে না।

প্রয়োজনীয় GitHub Secrets:
- `MSIX_SIGNING_PFX_BASE64`: PFX file-এর base64 content.
- `MSIX_SIGNING_PFX_PASSWORD`: PFX password.

Certificate-এর Publisher অবশ্যই Partner Center identity-এর সাথে match করতে হবে। Certificate না থাকলে workflow unsigned package-ই রাখবে। Store certification, age rating, privacy declarations, screenshots, listing, account verification এবং Partner Center submission মানুষের দ্বারা সম্পন্ন করতে হবে; CI success মানেই Store approval নয়।
