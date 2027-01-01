# LCO Desk Android app

The app is the same React app as the website, wrapped with Capacitor 8. It adds:

- **Bluetooth printing** to printers paired in phone settings (no RawBT needed).
- **Normal print** through Android's print screen (Wi-Fi printers, Save as PDF). Invoices and sticker sheets print the same way.
- **Downloads and PDF receipts** go to the phone's share screen (Save to Files, Drive, WhatsApp).
- **Update prompt**: the app checks `https://lcodesk.in/downloads/android-release.json`.
- **Notifications** through Firebase. The server sends the same notifications as Web Push (8 PM summary, sign-up alerts).

Package name: `in.lcodesk.app`. It is a **new app**, separate from the old PWABuilder app (`in.lcodesk.twa`, whose
signing key is lost). Both can be on a phone at the same time; operators remove the old one after switching.

---

## One-time setup

### 1. Firebase (for notifications)

1. Open <https://console.firebase.google.com> → **Add project** → name it `LCO Desk`. Google Analytics: off.
2. In the project, **Add app** → **Android**.
   - Package name: `in.lcodesk.app`
   - App nickname: `LCO Desk`
3. Download **google-services.json**.
4. Put it at `android\app\google-services.json`. It is in `.gitignore`, so it never goes into git.

### 2. Firebase key for the server

Use a key that can **only send notifications** (least privilege), not the Firebase admin key.

1. Open <https://console.cloud.google.com> → select the `LCO Desk` project.
2. Go to **IAM & Admin → Service Accounts → Create service account**.
   - Name: `lcodesk-fcm-sender`
   - Role: **Firebase Cloud Messaging API Admin**
3. Open the new account → **Keys → Add key → Create new key → JSON**. A `.json` file downloads.
4. On your PC (PowerShell), turn the file into one line and copy it:
   ```powershell
   [Convert]::ToBase64String([IO.File]::ReadAllBytes("$HOME\Downloads\<the-file>.json")) | Set-Clipboard
   ```
5. On the server (Session Manager → `sudo su - ubuntu` → `cd ~/lco-desk/backend` → `nano .env`), add:
   ```
   FCM_SERVICE_ACCOUNT_B64=<paste>
   ```
6. Delete the downloaded `.json` file from your PC. Never put it in git or chat.

### 3. Allow the app to call the API (CORS)

Inside the phone, the app's address is `https://app.lcodesk.in`. It never goes on the internet.

1. In the server `.env`, add it to the existing list:
   ```
   CORS_ALLOWED_ORIGINS=https://lcodesk.in,https://app.lcodesk.in,...(keep the others)
   ```
2. Restart:
   ```bash
   docker compose -f docker-compose.aws.yml up -d --force-recreate web scheduler
   ```

### 4. Signing key: make LCO Desk's own app key (once, then keep it forever)

Every future update must be signed with this **same** key. Lose it and no update can ever install over the app
again (that is what happened with the old app's key).

1. Make a folder outside the project, e.g. `C:\Users\<you>\lcodesk-keys`.
2. Create the key (it asks for a password: use a long one and write it down safely):
   ```powershell
   & "C:\Program Files\Android\Android Studio\jbr\bin\keytool.exe" -genkeypair -v -storetype PKCS12 -keystore "$HOME\lcodesk-keys\lcodesk-release.jks" -alias lcodesk -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=LCO Desk, O=LCO Desk, C=IN"
   ```
3. **Back it up now**: copy `lcodesk-release.jks` and the password to two safe places (password manager + an
   encrypted drive or private cloud folder). Never in git, chat or email.
4. Create `android\keystore.properties` (in `.gitignore`, never in git):
   ```
   storeFile=C:/Users/<you>/lcodesk-keys/lcodesk-release.jks
   storePassword=<the password>
   keyAlias=lcodesk
   keyPassword=<the same password>
   ```
   Use forward slashes `/` in the path. (PKCS12 keys use one password for both lines.)

### 5. Open the project in Android Studio once

1. First make the app's web files and the generated Android parts (they are not in git):
   ```powershell
   npm install
   npm run build:android
   ```
2. Open Android Studio → **Open** → select the `android` folder.
3. Let it sync. It downloads Gradle and the Android SDK parts the first time, and creates `local.properties`.
4. If it asks to update Android Studio or the Gradle plugin: update **Android Studio**. Do not change the Gradle plugin version (Capacitor 8 needs AGP 8.13).
5. Optional test: connect a phone with USB debugging and press **Run ▶**.

---

## Every release

1. In `android\app\build.gradle`, raise **both** numbers:
   ```
   versionCode 2          // always +1, never reused
   versionName "1.0.1"
   ```
2. Run:
   ```powershell
   cd D:\React\popna\popna-entertainment
   .\scripts\release-android.ps1 -Notes "What changed, in one short line"
   ```
   The script:
   - builds the web app for Android (`npm run build:android`);
   - builds the signed APK with Gradle;
   - uploads `downloads/lcodesk-1.0.1.apk` and `downloads/lcodesk.apk`;
   - publishes `downloads/android-release.json`.
   
   It stops if the version isn't higher than the one already published.
3. Phones see "Update available" on next start, or within 6 hours.
4. To force an update (old app no longer works with the server), add `-MinVersionCode 2`. Phones below it get no "Later" button.

> Web-only changes still go live on the **website** with `deploy-frontend.ps1` as before. The **app** carries its own copy of the web code, so app users get those changes with the next APK release.

---

## First install on a phone (switching from the old app)

1. On the phone, open `https://lcodesk.in/downloads/lcodesk.apk` in Chrome.
2. Tap the download → **Install**. The first time, Android asks to allow "Install unknown apps" for Chrome.
3. The new app appears **next to** the old one (both are called LCO Desk). Open the new one and **log in**.
4. Pick the printer: Collect → receipt → **Print** → choose it from the list.
5. When it works, **uninstall the old app** (long-press its icon → Uninstall) so nobody opens the wrong one.
   Nothing is lost: all data is on the server.

## Test checklist (real phone)

- [ ] Login, Collect a payment, receipt shows
- [ ] **Print** → printer list → pick the paired printer → it prints (try "Older printer" if nothing comes out)
- [ ] Printer type **Normal print** → Android print screen opens (Save as PDF works)
- [ ] **Download PDF receipt** → share screen → Save to Files
- [ ] **WhatsApp PDF** → share screen → WhatsApp
- [ ] Customers → Export CSV → share screen
- [ ] Pay stickers → Print → Android print screen shows the sheet
- [ ] Dashboard → 8 PM summary → **Turn on** → Android asks → a test notification arrives → tap it opens the app
- [ ] Phone offline → orange "You are offline" bar; Collect still saves offline
- [ ] Receipt QR scanned with another phone opens `https://lcodesk.in/r/...`

## Not in this version

- **BLE-only printers** (rare; most are Bluetooth Classic or dual-mode). They don't appear in the printer list. Use Normal print or WhatsApp PDF.
- **Evolute / ESYS printers**: they need Evolute's own SDK.
- **LCO Desk plan / SMS purchase** is hidden in the app (same rule as the old app, for Play Store). Operators pay on the website.
- **Back button** goes back a page. It doesn't close an open dialog first.
