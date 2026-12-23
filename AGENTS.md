# Bosco commits

- Follow [.agents/bosco.commits.json](.agents/bosco.commits.json). Write an imperative English subject in the form `type(scope): description`. Scope is optional. Mark incompatible changes with `!` before the colon and explain migration in the body.
- Inspect the staged diff and run relevant tests before committing. Use `git -c core.hooksPath=hooks commit` in a linked worktree. In a standalone clone without custom hooks, enable the tracked hook once with `git config --local core.hooksPath hooks`.
- Check the entire history with `python3 -B scripts/commits.py check`. Keep release preparation separate from tagging and publication.
