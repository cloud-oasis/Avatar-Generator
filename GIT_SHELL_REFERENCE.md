# Git Shell Reference

Quick command reference for syncing the Muse AI Android project with GitHub.

## Daily workflow

```bash
# Pull the latest changes from GitHub
git stash            # only if you have unsaved local changes
git pull origin main
git stash pop        # restore your changes, if stashed

# Push your local changes to GitHub
git add .
git commit -m "Update Muse AI app"
git push origin main
```

> Replace `main` with `master` if that is your branch name. Check with `git branch`.

## Command reference

| Task | Command | Notes |
|---|---|---|
| Check status | `git status` | See modified/staged files |
| See remote repos | `git remote -v` | Confirm `origin` points to your GitHub repo |
| Fetch updates (no merge) | `git fetch origin` | Safe, doesn't touch working files |
| Pull updates | `git pull origin main` | Use `master` if that's your branch name |
| Pull and rebase local commits | `git pull --rebase origin main` | Cleaner history, avoids merge commits |
| Stash local changes | `git stash` | Restore with `git stash pop` |
| List branches | `git branch -a` | Shows local + remote branches |
| Switch branch | `git checkout main` | e.g., before pulling |
| Compare with remote | `git diff origin/main` | Preview what the pull will change |
| View recent commits | `git log --oneline -10` | Verify the update arrived |
| Stage all changes | `git add .` | Or `git add path/to/file` for specific files |
| Review staged changes | `git diff --staged` | Optional sanity check |
| Commit | `git commit -m "Message"` | Short description of the change |
| Push | `git push origin main` | Use `master` if that's your branch name |
| First push of a new branch | `git push -u origin branchname` | `-u` sets tracking for future pushes |
| Set commit identity | `git config --global user.name "Your Name"` and `git config --global user.email "you@example.com"` | Only needed on a fresh machine |
| Force push (last resort) | `git push --force-with-lease origin main` | Overwrites remote history — use with care |

## Common issues

- **Rejected (non-fast-forward)**: someone pushed before you — run `git pull --rebase origin main`, resolve conflicts if any, then push again.
- **Auth failure**: GitHub needs a personal access token (Settings → Developer settings) or an SSH key instead of your account password.
- **"Please commit your changes first"** (when pulling): stash with `git stash`, pull, then restore with `git stash pop`.
- **Nothing to push**: `git status` shows if you forgot to `add` or `commit`.
