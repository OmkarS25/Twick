# Line Endings: What Was Done & Why

## The Problem

Files were saved with LF endings, causing noisy "LF will be replaced by CRLF" warnings on every commit. Fixing them one-by-one in VS Code would pollute git history with a 100+ file diff of zero functional change.

## The 3 Steps

### 1. Confirmed `core.autocrlf=true` (repo-local)

Git setting that means: store **LF** in the repo, convert to **CRLF** when writing files to disk (Windows). It was already enabled — files just hadn't been re-written yet.

### 2. Rewrote the working tree

```bash
git rm -r --cached . -q   # flush the index (working files untouched)
git reset --hard          # check everything out fresh -> autocrlf converts to CRLF
```

No commit needed — repo contents never changed, only local files were re-rendered.

### 3. Added `.gitattributes` (the permanent fix)

Line-ending rules stored **in the repo**, so every machine that clones gets identical behavior — no reliance on personal git config:

```gitattributes
* text=auto eol=crlf   # text files: LF in repo, CRLF locally
*.sh text eol=lf       # start.sh runs in Linux containers - CRLF breaks bash
*.bat text eol=crlf    # Windows batch needs CRLF
```

Committed with `git add --renormalize . && git commit`.

## The Gotcha We Hit (and fixed)

Step 2 ran *before* `.gitattributes` existed, so `start.sh` also became CRLF — which breaks Linux Docker containers with `/bin/bash^M: bad interpreter`. Fix: delete + `git checkout -- start.sh` to re-render it under the new `eol=lf` rule.

## Takeaway

- **Never fix line endings manually per-file.** Use `core.autocrlf` (machine-level) + `.gitattributes` (repo-level) instead.
- **`.gitattributes` beats config alone**: it travels with the repo, so clones behave correctly everywhere.
- **Shell scripts must stay LF**, batch scripts must stay CRLF — pin them explicitly.

## Why This Needed No Commit (But VS Code Editing Would)

Git tracks **content**, not bytes on disk. There are two separate layers:

```
┌─────────────────────────────┐         ┌─────────────────────────────┐
│  REPO (.git objects)        │  smudge │  WORKING TREE               │
│                             │ ──────► │  (files on disk)            │
│  always stores LF           │ ◄────── │  rendered per your settings │
│  this is what commits save  │ clean   │  (CRLF or LF)               │
└─────────────────────────────┘         └─────────────────────────────┘

smudge = checkout conversion    clean = commit-time normalization
(both controlled by core.autocrlf / .gitattributes)
```

**VS Code editing (needs a commit):** flipping LF→CRLF by hand changes the actual bytes of every line on disk. Git compares working tree against HEAD and sees every file as *modified*. Committing would store new CRLF blobs into the repo — permanent history pollution, broken shell scripts on Linux, phantom diffs forever.

**This approach (no commit):** no byte of content was edited. Only the *conversion rules* changed (`core.autocrlf`, `.gitattributes`), then git re-rendered the working tree from the **same blobs** via `git rm -r --cached .` + `git reset --hard`. The object database was untouched before, during, and after — `git diff` between HEAD and index is empty because the content is identical.

> **Mental model:** commits capture what's inside the repo (LF blobs). Endings on disk are just a projection controlled by filters. Change the filters → re-project for free. Edit files by hand → you've created real diffs that demand a commit.

That's also why step 3 committed only the tiny `.gitattributes` file itself — the one genuine piece of new content (the rules), not the hundreds of files whose endings changed.
