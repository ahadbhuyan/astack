#!/bin/bash
# Add files to EXISTING Google Drive folders (skips files already there). Never creates a folder.
# Usage: scripts/drive_add_files.sh <folder_id> <file> [<folder_id> <file> ...]
# Needs the gstack browser ($B) signed into the right Google account. Use the headed browser ($B connect):
# its profile keeps the Google login, while a fresh headless one often starts signed out.
# Learned on a real run: `$B click @ref` on Drive's "New" fails (two matching elements) and a JS .click()
# doesn't open the menu; the Playwright selector 'button:has-text("New") >> visible=true' works.
set -e
B="${B:-$HOME/.claude/skills/gstack/browse/dist/browse}"
[ -x "$B" ] || { echo "STOP: gstack browser not found at $B. Install gstack (github.com/garrytan/gstack) or set B to its browse binary."; exit 1; }
PATCH="(()=>{ if(!window.__gsPatched){ const orig=HTMLInputElement.prototype.click; HTMLInputElement.prototype.click=function(){ if(this.type==='file'){ this.id='gs_up'; this.style.display='block'; document.body.appendChild(this); return; } return orig.apply(this,arguments); }; window.__gsPatched=1;} const e=document.getElementById('gs_up'); if(e) e.remove(); return 'patched'})()"
LIST="[...document.querySelectorAll('[data-id]')].map(e=>(e.innerText||'').split('\n')[0]).join('|')"
while [ $# -ge 2 ]; do
  fid="$1"; f="$2"; shift 2; name=$(basename "$f")
  [ -f "$f" ] || { echo "MISSING $f (not a file, skipped)"; continue; }
  "$B" goto "https://drive.google.com/drive/folders/$fid" >/dev/null 2>&1; "$B" wait --load >/dev/null 2>&1; sleep 3
  if ! "$B" snapshot -i 2>&1 | grep -q '\[button\] "New"'; then
    echo "STOP: no New button in $fid (signed out?)"; exit 1
  fi
  if "$B" js "$LIST" 2>&1 | grep -qF "$name"; then echo "SKIP $name (already in folder)"; continue; fi
  "$B" js "$PATCH" >/dev/null
  "$B" click 'button:has-text("New") >> visible=true' >/dev/null 2>&1; sleep 1
  "$B" click '[role=menuitem]:has-text("File upload") >> visible=true' >/dev/null 2>&1; sleep 1
  "$B" upload "#gs_up" "$f" 2>&1 | tail -1
  ok=""
  for i in $(seq 1 40); do   # wait up to ~2 min for Drive's "upload complete" panel; leaving earlier can cancel it
    sleep 3
    if "$B" js "document.body.innerText" 2>&1 | grep -qiE 'uploads? complete'; then ok=1; break; fi
  done
  [ -n "$ok" ] && echo "OK $name -> $fid" || echo "NOT CONFIRMED $name -> $fid (check the folder)"
  sleep 2
done
