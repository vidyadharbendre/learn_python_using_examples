# Git Workflow Guide

How changes move from your laptop into `main` in this repository, step by step.
Keep this open the first few times; after a week it becomes muscle memory.

## The big picture

```
            main  ●──────────────────────────────●  (always working, CI green)
                   \                            /
  feat/01-oop       ●── commit ── commit ── PR ┘   gh pr merge --squash
                   ↑                         ↑
              branch from              push + open
              latest main              pull request
```

Every piece of work follows the same loop:

1. **Start**: update `main`, create a branch.
2. **Work**: edit, commit small and often.
3. **Share**: push the branch to GitHub.
4. **Merge**: open a Pull Request (PR), let CI pass, squash-merge (all with `gh` in the terminal).
5. **Clean up**: update local `main`, delete the branch.

Why not merge into `main` on your own machine? A pull request runs CI (tests, lint, type
checks) *before* the code lands, and leaves a record of what changed and why. Even when
you work alone, this keeps `main` from ever being broken.

---

## One-time setup

Do these once per computer.

```bash
# Who you are (shown on every commit)
git config --global user.name "Your Name"
git config --global user.email "you@example.com"

# Make `git pull` behave predictably
git config --global pull.rebase false

# Default branch name for new repos
git config --global init.defaultBranch main

# GitHub CLI: open, check, and merge PRs from the terminal (used in step 4)
brew install gh          # macOS  (Linux/Windows: https://cli.github.com/)
gh auth login            # choose GitHub.com → HTTPS → login with a web browser
gh auth status           # confirm you are logged in

# Inside this repo: install the dev tools and the pre-commit hooks
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install --hook-type pre-commit --hook-type pre-push
```

`pre-commit install` makes the quality checks (ruff, mypy, secret scanning…) run
automatically on every `git commit`. The `pre-push` hook type also enables the quick test
run on `git push`.

---

## The daily cycle

### 1. Start: get the latest `main`, create a branch

```bash
git checkout main             # switch to main
git pull                      # download the latest main from GitHub
git checkout -b feat/01-oop   # create and switch to a new branch
```

Always pull **before** branching, so you start from the newest code.

**Branch names**: `<type>/<short-topic>`, lowercase with hyphens:

| Prefix | Use for | Example |
|---|---|---|
| `feat/` | new lessons, features | `feat/01-oop-foundations` |
| `fix/` | bug fixes | `fix/retry-timeout` |
| `docs/` | documentation only | `docs/git-workflow` |
| `test/` | tests only | `test/strings-edge-cases` |
| `chore/` | tooling, config, CI | `chore/ci-python-311` |

### 2. Work: save changes as small commits (repeat freely)

```bash
git status                    # what changed?
git diff                      # see the actual line changes
git add .                     # stage everything (or: git add path/to/file.py)
git commit -m "feat: add inheritance lesson"
```

Optional but recommended before committing, to catch issues early:

```bash
pre-commit run --all-files    # same checks the commit will run
python -m pytest              # run the tests
```

### 3. Share: push the branch to GitHub

```bash
git push -u origin feat/01-oop   # FIRST push of a new branch
git push                         # every later push on the same branch
```

`-u` ("upstream") links your local branch to the GitHub one, so plain `git push` and
`git pull` work afterwards.

### 4. Merge: open a Pull Request and merge it, all from the terminal

Uses the GitHub CLI (`gh`); see one-time setup. No browser needed.

```bash
gh pr create --fill              # 4a. open the PR (title/body from your commits)
gh pr checks --watch             # 4b. wait for CI; shows live status until it finishes
gh pr diff                       # 4c. review your own changes once, like a reviewer would
gh pr merge --squash --delete-branch   # 4d. merge + delete the branch (GitHub and local)
```

What each step does:

| Step | Command | Notes |
|---|---|---|
| 4a | `gh pr create --fill` | Creates the PR from the current branch into `main`. Prints the PR URL. |
| 4b | `gh pr checks --watch` | Waits until CI passes ✓ or fails ✗. **Only continue when all checks pass.** |
| 4c | `gh pr diff` | Shows the full diff. `gh pr view` shows title, description, and status. |
| 4d | `gh pr merge --squash --delete-branch` | Squashes all branch commits into one commit on `main`, deletes the branch on GitHub **and** locally, and switches you to `main`. |

**If CI fails at 4b**: read the failure with `gh run view --log-failed`, fix the code
locally, then `git add` → `git commit` → `git push`. The PR updates automatically; run
`gh pr checks --watch` again.

**Shortcut**: `gh pr merge --squash --delete-branch --auto` right after 4a tells GitHub to
merge by itself as soon as CI passes. (Requires "Allow auto-merge" in the repo's
Settings → General; without it, use the step-by-step version.)

### 5. Clean up: bring the merge down to your machine

```bash
git checkout main             # (gh pr merge usually already did this)
git pull                      # main now contains your merged work
git branch -D feat/01-oop     # delete the local branch, if it still exists
git fetch --prune             # forget remote branches that were deleted on GitHub
git log --oneline -3          # confirm your squashed commit is on top of main
```

If `git branch -D` says `branch 'feat/01-oop' not found`, that's fine: `gh pr merge
--delete-branch` already removed it.

Why `-D` (capital)? After a *squash* merge, the commit on `main` is new, so git cannot tell
your branch was merged and a lowercase `-d` refuses. It is safe: the work is in `main`.

### The whole cycle in one block

```bash
# 1. start
git checkout main && git pull
git checkout -b feat/01-oop

# 2. work (repeat)
git status
git add .
git commit -m "feat: add inheritance lesson"

# 3. share
git push -u origin feat/01-oop

# 4. merge
gh pr create --fill
gh pr checks --watch
gh pr merge --squash --delete-branch

# 5. clean up
git checkout main && git pull
git fetch --prune
```

### Alternative: merge locally with plain git (no pull request)

Possible, but **not recommended**: CI only runs *after* the code is already on `main`, so
a broken change can land there. Use it only when `gh` is unavailable.

```bash
pre-commit run --all-files && python -m pytest   # you are the only safety net, so check first
git checkout main
git pull
git merge --squash feat/01-oop                   # stage all branch changes as one change
git commit -m "feat: add OOP foundations module"
git push
git branch -D feat/01-oop
git push origin --delete feat/01-oop             # only if you had pushed the branch
```

Then go back to step 1 for the next piece of work.

---

## Commit messages

Format: `<type>: <what changed, in present tense>`, under about 72 characters.

```
feat: add generators lesson to 00_basics
fix: handle empty list in min_max
docs: explain mutable default pitfall
test: cover keyword-only arguments
chore: run CI on Python 3.11
```

Good messages answer *what* changed. If the *why* is not obvious, add a body:

```bash
git commit -m "fix: use utf-8 when reading files" -m "Default encoding differs on Windows."
```

---

## Golden rules

- **Never commit directly to `main`.** Always branch first.
- **Run `git status` before `git add .`** so you don't commit something by accident.
- **Use `git pull` on `main` only.** On your own feature branch you rarely need it.
- **Never force-push** (`git push --force`) to `main`.
- **Commit small and often.** One idea per commit; easy to review and to undo.
- **Never commit secrets** (`.env`, API keys, passwords). The `detect-secrets` hook helps,
  but `.gitignore` and your own `git status` check are the first line of defense.

---

## Pre-commit hooks: what they are and what to do when they fail

On `git commit`, these checks run on the files you staged:

| Hook | What it checks |
|---|---|
| end-of-file-fixer, trailing-whitespace | Whitespace tidiness (auto-fixes) |
| check-yaml / check-toml | Config files are valid |
| ruff | Lint errors (auto-fixes what it can) |
| ruff-format | Code formatting (auto-fixes) |
| mypy | Type errors (strict mode) |
| detect-secrets | Accidentally committed passwords or keys |

**If any hook fails, the commit did NOT happen.** Your changes are still there. Then:

1. Read the error output: it names the file and line.
2. If the hook **auto-fixed** files ("files were modified by this hook"), you only need to
   stage them again.
3. Otherwise fix the problem in the code.
4. Stage and commit again with the same command:
   ```bash
   git add .
   git commit -m "feat: add inheritance lesson"
   ```

### Errors we have actually hit in this repo

**`Cannot find implementation or library stub for module named "pytest"`** and
**`Untyped decorator makes function ... untyped`**
pre-commit runs mypy in its *own* isolated environment, not your `.venv`. Any package mypy
needs to understand your code must be listed under `additional_dependencies` of the mypy
hook in `.pre-commit-config.yaml`. (Fixed by adding `pytest`.)

**`Cannot find implementation or library stub for module named "lpe"`**
Same root cause: the isolated environment doesn't have this project installed. Fixed with
`mypy_path = "src"` under `[tool.mypy]` in `pyproject.toml`.

**`Function is missing a type annotation [no-untyped-def]`**
mypy is strict for tests too. Add hints, e.g. `def test_x() -> None:` and
`def test_y(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:`.

**`Unused "type: ignore" comment`**
Remove the `# type: ignore` — there is nothing left for it to ignore.

Emergency escape hatch (use rarely, and fix properly afterwards):
`git commit --no-verify -m "..."` skips the hooks. CI will still catch the problem.

---

## Common situations and how to fix them

### `fatal: The current branch ... has no upstream branch`
You ran plain `git push` on a new branch. Use `git push -u origin <branch-name>` once.

### "I want to see what I'm about to commit"
```bash
git status               # which files
git diff                 # unstaged line changes
git diff --staged        # staged line changes (what the commit will contain)
```

### "I staged a file I didn't mean to"
```bash
git restore --staged path/to/file      # unstage, keep your edits
```

### "I want to throw away my edits to a file"
```bash
git restore path/to/file               # ⚠️ permanently discards uncommitted changes
```

### "I made a typo in my last commit message" (not pushed yet)
```bash
git commit --amend -m "feat: the correct message"
```

### "I want to undo my last commit but keep the changes" (not pushed yet)
```bash
git reset --soft HEAD~1
```

### "I committed to `main` by mistake" (not pushed yet)
```bash
git branch feat/my-work          # save the commits on a new branch
git reset --hard origin/main     # move main back to match GitHub
git checkout feat/my-work        # continue on the branch
```

### "`main` moved on while I was working; update my branch"
```bash
git checkout main
git pull
git checkout feat/my-work
git merge main                   # bring the new main into your branch
```

### Merge conflicts
Git stops and marks the conflicting parts of the file:

```
<<<<<<< HEAD
your version
=======
the other version
>>>>>>> main
```

1. Edit the file to the correct final content and delete the `<<<<<<<`, `=======`,
   `>>>>>>>` marker lines.
2. `git add <file>` for each fixed file.
3. `git commit` (git pre-fills the message). To give up instead: `git merge --abort`.

### `! [rejected] ... (fetch first)` when pushing your branch
GitHub has commits your local branch doesn't (e.g. you edited on another machine):
```bash
git pull
git push
```

### "I need to switch branches but have unfinished work"
```bash
git stash                # put changes aside
git checkout other-branch
# ... later ...
git checkout feat/my-work
git stash pop            # bring them back
```

### `error: the branch 'feat/x' is not fully merged`
You used `git branch -d` after a squash merge. Confirm the PR was merged (`gh pr list --state merged`), then
use `git branch -D feat/x`.

---

## Cheat sheet

| I want to… | Command |
|---|---|
| Update `main` | `git checkout main && git pull` |
| Start new work | `git checkout -b feat/topic` |
| See what changed | `git status` · `git diff` |
| Save work | `git add .` · `git commit -m "feat: ..."` |
| Run checks first | `pre-commit run --all-files` · `python -m pytest` |
| First push of a branch | `git push -u origin feat/topic` |
| Later pushes | `git push` |
| Open a PR | `gh pr create --fill` |
| Wait for CI | `gh pr checks --watch` |
| See why CI failed | `gh run view --log-failed` |
| Review the PR diff | `gh pr diff` · `gh pr view` |
| Merge the PR | `gh pr merge --squash --delete-branch` |
| Open the PR in a browser (optional) | `gh pr view --web` |
| List my PRs | `gh pr status` · `gh pr list --state all` |
| After merge | `git checkout main && git pull && git fetch --prune` |
| List branches | `git branch` (local) · `git branch -a` (all) |
| View history | `git log --oneline --graph -15` |

## Further reading

- [Pro Git book (free)](https://git-scm.com/book/en/v2): chapters 2–3 cover everything here
- [GitHub flow](https://docs.github.com/en/get-started/using-github/github-flow): the branch → PR → merge model used here
- [About pull requests](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/proposing-changes-to-your-work-with-pull-requests/about-pull-requests)
- [Conventional Commits](https://www.conventionalcommits.org/): the `feat:` / `fix:` message style
- [pre-commit documentation](https://pre-commit.com/)
- [Oh Shit, Git!?!](https://ohshitgit.com/): plain-English fixes for common mistakes
