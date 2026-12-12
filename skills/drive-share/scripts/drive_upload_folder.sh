#!/bin/bash
# Upload local folders into a Google Drive parent folder, one Drive folder per local folder, then print
# "<drive_folder_id> <name>" for each folder now in the parent.
# Usage: scripts/drive_upload_folder.sh <parent_folder_id> <local_dir> [<local_dir> ...]
# Needs the gstack browser ($B) signed into the right Google account.
# How it works: Drive's "Folder upload" opens a native file chooser automation can't use, so we patch
# HTMLInputElement.prototype.click to put the file input into the page as #gs_up, then `$B upload`.
# Name each local folder exactly as it should appear in Drive.
set -e
PARENT="$1"; shift
B="${B:-$HOME/.claude/skills/gstack/browse/dist/browse}"
[ -x "$B" ] || { echo "STOP: gstack browser not found at $B. Install gstack (github.com/garrytan/gstack) or set B to its browse binary."; exit 1; }
"$B" goto "https://drive.google.com/drive/folders/$PARENT" >/dev/null 2>&1; sleep 5
if ! "$B" snapshot -i 2>&1 | grep -q '\[button\] "New"'; then
  echo "STOP: no New button (signed out?). Run \$B handoff, let the user sign in, then \$B resume."; exit 1
fi
PATCH="(()=>{ if(!window.__gsPatched){ const orig=HTMLInputElement.prototype.click; HTMLInputElement.prototype.click=function(){ if(this.type==='file'){ this.id='gs_up'; this.style.display='block'; document.body.appendChild(this); return; } return orig.apply(this,arguments); }; window.__gsPatched=1;} const e=document.getElementById('gs_up'); if(e) e.remove(); return 'patched'})()"
for d in "$@"; do
  [ -d "$d" ] || { echo "MISSING $d (not a folder, skipped)"; continue; }
  "$B" js "$PATCH" >/dev/null
  "$B" click 'button:has-text("New") >> visible=true' >/dev/null 2>&1; sleep 1.5
  "$B" click '[role=menuitem]:has-text("Folder upload") >> visible=true' >/dev/null 2>&1; sleep 1
  "$B" upload "#gs_up" "$d" 2>&1 | tail -1
  ok=""
  for i in $(seq 1 60); do   # leaving the page before "upload complete" cancels the upload
    sleep 3
    if "$B" js "document.body.innerText" 2>&1 | grep -qiE 'uploads? complete'; then ok=1; break; fi
  done
  [ -n "$ok" ] && echo "OK $(basename "$d")" || echo "NOT CONFIRMED $(basename "$d") (check Drive)"
done
"$B" goto "https://drive.google.com/drive/folders/$PARENT" >/dev/null 2>&1; sleep 5
"$B" js "[...new Map([...document.querySelectorAll('[data-id]')].map(e=>[e.getAttribute('data-id'),(e.innerText||'').split('\n')[0]])).entries()].filter(x=>x[1]).map(x=>x.join(' ')).join('\n')"
