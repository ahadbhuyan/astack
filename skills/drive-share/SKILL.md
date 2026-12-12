---
name: drive-share
description: Upload files or whole folders to Google Drive by driving the user's own signed-in browser (gstack's browse tool, no Drive API key), have the user share them, then check that each link really opens for a stranger. Use when the user wants to "upload to Drive", "put these in a Drive folder", "share a folder with a client", "add this file to their folder", "check the link works", or deliver videos and files to someone via Drive.
---

# Google Drive upload + share

Delivering files to a client means uploading them, sharing them, and being sure the link works before they click it. This skill does the uploading and the checking. You do the sharing.

## Needs
- **[gstack](https://github.com/garrytan/gstack)'s browser** (`browse`), signed in to the Google account that owns the Drive. The scripts look for it at `~/.claude/skills/gstack/browse/dist/browse`, or wherever `B` points.
- No Drive API key or Google Cloud project. Everything happens in the browser, as the user.

## Hard rules
1. **The user shares.** Claude never changes who can see a file or folder. Sharing hands your files to the world, so the user clicks Share (astack ETHOS, rule 1).
2. **The user signs in.** Never type a password or a 2-step code. Hand the browser over to them.
3. **Never delete.** If something should go, tell the user how to move it to the bin (below).
4. **Client files stay private:** each client gets their own folder, shared only with them.

## 1. Signed in?
Open the target folder with `$B goto https://drive.google.com/drive/folders/<id>`.

If there's no "New" button (or a script prints STOP), the browser is signed out:
1. `$B handoff "Sign in to Google Drive"`.
2. The user signs in themselves.
3. `$B resume`.

The headed browser (`$B connect`) keeps the Google login better than a fresh headless one.

**Check free space first** for big video uploads: a nearly full Drive fails partway through.

## 2. Upload
- **New folders**, one Drive folder per local folder and named after it:
  `~/.claude/skills/drive-share/scripts/drive_upload_folder.sh <parent_folder_id> <dir> [<dir> ...]`
  At the end it prints `<id> <name>` for every folder in the parent. Save the ids.
- **Files into existing folders.** Files already there are skipped:
  `~/.claude/skills/drive-share/scripts/drive_add_files.sh <folder_id> <file> [<folder_id> <file> ...]`

Each upload prints `OK`, or `NOT CONFIRMED` if Drive never said "upload complete". Open the folder to check a NOT CONFIRMED one.

**How it works:** Drive's upload button opens the Mac's native file picker, which automation can't use. So the scripts patch `HTMLInputElement.prototype.click`, which moves Drive's hidden file input into the page as `#gs_up`. Then they hand it the path with `$B upload "#gs_up" <path>`. No API, no extension: the same page you'd click yourself.

## 3. Share (the user does it)
Give the user these steps for each folder link:
1. Open the folder link.
2. Click **Share**.
3. Under General access, choose **Anyone with the link**, then **Viewer**. Or add only the client's email address.
4. Click **Done**.

## 4. Verify
`python3 ~/.claude/skills/drive-share/scripts/check_shared.py <folder id or link> [...]` opens each link the way a stranger would, with no sign-in.
- **OK** prints the folder's title.
- **NOT SHARED** means step 3 isn't done yet.
- **NO ANSWER** means you were offline; try again.

For a link shared with one email address only, NOT SHARED is expected. Ask the client to confirm it opens instead.

Send the client the link only after it says OK.

## Removing folders (the user does it)
Give the user these steps:
1. Open the folder.
2. Click the folder name at the top.
3. Choose **Move to bin**, and wait for the "moved to bin" message.

Items in the bin can be restored for 30 days and still count toward storage until the bin is emptied.

## Gotchas
- Drive's "New" button can't be clicked by `@ref`, because two elements match. Use the selector `button:has-text("New") >> visible=true`.
- Leaving the page before "upload complete" cancels the upload. The scripts wait: up to 2 minutes per file and 3 per folder.
- Name each local folder exactly as it should appear in Drive.

## Tests
`cd ~/.claude/skills/drive-share && python3 -m unittest discover -s scripts -p "test_*.py"`: 7 offline tests for the share check. The upload scripts drive a live Drive, so test them on a throwaway folder.
