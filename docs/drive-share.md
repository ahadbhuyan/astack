# Build story: drive-share

## The problem
Free samples and client files need delivering: a video in a Drive folder, shared, with a link that works. Done by hand that's upload, wait, share, copy the link, and hope it opens for the client. Done badly, the client clicks a link that asks them to "request access", and the first impression is gone.

## What I built
```
upload (agent) → share (you) → check as a stranger (agent) → send the link (you)
```
- Two upload scripts drive Google Drive in my own signed-in browser, through gstack's `browse` tool. One makes new folders, and one adds files to existing folders, skipping files already there.
- A checker opens each link the way a stranger would. Only an OK link goes to the client.

## What broke, and what I changed
- **There's no simple Drive API path.** A Drive API key means a Google Cloud project, OAuth screens and tokens that expire. I drive the Drive website instead, as me.
- **The native file picker.** Drive's upload button opens the Mac's file chooser, and browser automation can't reach it. The fix is to patch the page's file-input `click()`, so the input lands in the page where the automation can hand it a file path. It's one line in the script now.
- **The "New" button wouldn't click.** Drive has two matching elements, so clicking by reference failed and a plain JavaScript click didn't open the menu. A visible-only selector works.
- **Leaving early cancels the upload.** The first version moved on as soon as the file was handed over, and the upload quietly died. Now the scripts wait for Drive's own "upload complete" message, and say NOT CONFIRMED when it never comes.
- **Signed-out browsers.** A fresh headless browser started signed out of Google. The headed browser keeps its login. When it's signed out anyway, the script stops and hands the browser to me to sign in.
- **A nearly full Drive.** Mine was at 94%, and a big video upload can fail partway through. The skill now says to check space first.

## Why sharing stays manual
The agent can upload and check, but never changes who can see a file. Sharing decides who can see your files. One wrong click makes a private client folder public. So it's my click, and the agent proves it worked before anything gets sent.

## What I learned
- **Automate the boring part, check the scary part.** Uploads are boring. A broken link in front of a client is the scary part, so the check matters more than the upload.
- **Wait for the system's own confirmation.** "I handed it the file" isn't "the file is there".
