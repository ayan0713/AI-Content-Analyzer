# Save from your iPhone (free, no server)

ADR-007: the Shortcut writes each save as one line in a text file in iCloud Drive. iCloud syncs it to the
laptop, and the app imports the file every 5 minutes while it runs. Nothing is sent to the internet
except through iCloud, and saves made while the laptop is off are imported the next time it starts.

## 1. Build the Shortcut (once, about 5 minutes)

In the **Shortcuts** app on the iPhone, tap **+** to make a new shortcut and name it **Save to Inbox**.
Add these actions in order (search for each name in the action list):

1. **Receive** ... **from Share Sheet**: tap the shortcut's settings (ⓘ), turn on **Show in Share Sheet**, and set
   the accepted types to **URLs** and **Text**. If there's no input, choose **Stop and Respond**.
2. **Get URLs from Input** (input: Shortcut Input).
3. **Expand URL** (input: URLs). Instagram sometimes shares short `/share/` links; expanding them is what
   lets the app match them with your export.
4. **Get Item from List**: **First Item** (input: Expanded URL).
5. **Format Date**: date **Current Date**, format **ISO 8601**, turn on **Include ISO 8601 Time**.
6. **Text**: insert **Formatted Date**, type one space, then insert **Item from List**. It should read like
   `2026-12-15T12:47:58-06:00 https://www.instagram.com/reel/...`
7. **Append to Text File**: append **Text** to the file path `content-inbox.txt` (service: iCloud Drive), and
   turn **Make New Line** on. The file is created on first use in the **Shortcuts** folder of iCloud Drive.
8. **Show Notification**: `Saved to inbox`.

## 2. Use it

- Instagram: tap the share (paper plane) icon on a post or reel, then **Share to...**, then **Save to Inbox**.
  Saving it inside Instagram as well is fine; duplicates are merged.
- X: tap **Share**, then **Share via...**, then **Save to Inbox**.
- Safari or any app with a share button works the same way.

Check it worked: in the **Files** app, open **iCloud Drive › Shortcuts › content-inbox.txt**. Each save is one line.

## 3. Point the app at the file (once, on the laptop)

Find the **Shortcuts** folder of iCloud Drive and copy its full path:

- **macOS:** in Finder, open **iCloud Drive › Shortcuts**, right-click the folder while holding **Option**, and
  choose **Copy "Shortcuts" as Pathname**. It is usually
  `/Users/<you>/Library/Mobile Documents/iCloud~is~workflow~my~workflows/Documents`.
  Right-click the folder and choose **Keep Downloaded**, so macOS never removes the local copy of the file.
- **Windows:** install iCloud for Windows with iCloud Drive turned on, open the iCloud Drive folder in File
  Explorer, open the Shortcuts folder and copy the path from the address bar. It is usually
  `C:\Users\<you>\iCloudDrive\iCloud~is~workflow~my~workflows`. Use forward slashes in `.env`.

Put it in `.env`, in quotes:

```bash
INBOX_DIR="/Users/<you>/Library/Mobile Documents/iCloud~is~workflow~my~workflows/Documents"
```

Then restart the app with `docker compose up -d`. New saves appear in the inbox within 5 minutes, or
import them right away:

```bash
docker compose exec app python -m content_analyzer.importers.inbox_file /inbox/content-inbox.txt
```

## Notes

- The app only reads the file. To start fresh, delete lines on the phone in the Files app; already imported
  saves stay in the inbox.
- Re-reading the same lines changes nothing, so it is safe to leave old lines in the file.
- Not yet tested on a real phone: whether Expand URL resolves every Instagram `/share/` link. If one doesn't,
  it is still imported, just not merged with the export entry for the same reel.
