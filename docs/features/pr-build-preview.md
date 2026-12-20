# Build preview for pull requests

- **Status:** in progress
- **Type:** feature

Specification and decisions: [pr-build-preview.md of the VS Code extension](https://github.com/andreas-prouza/obi-extension/blob/main/docs/features/pr-build-preview.md). Documentation: [docs/pr-build-preview.md](../pr-build-preview.md).


## Current situation

A reviewer can't see which objects a pull request builds again: only the developer sees it in VS Code after *Preview build*.


## Requirements

* `pr_preview.py`: new and changed sources between two commits → build list with `create --package` (temporary package) → Markdown with sources and levels, deleted sources, problems of `dependency.json`, errors. Never commands or variables.
* Reusable GitHub Actions workflow that posts the Markdown as one comment per pull request, updated on every push.


## Acceptance criteria

* Tests in `../obi-unit-tests/tests/test_pr_preview.py`: git changes, Markdown, escaping of names, findings, and the script on a temporary git repository.
* A pull request in a test repository gets the comment, and an update on the next push (manual, once per change of the workflow).


## Non-goals

* Other hosts than GitHub (the Markdown is separate from posting).
* Knowing what is built on the IBM i already (`object-builds.json` isn't committed).


## Decisions

* The logic is in the backend (the TypeScript port of the extension needs `vscode`), the extension only writes the workflow file.
* `create` runs unchanged as a process, with a temporary package (`obi-pr-preview-<random>`), into `.obi/tmp/pr-preview`.
* Exit code 0 also when the build list fails: the error is part of the preview.
* `pull_request`, not `pull_request_target`; fork pull requests only get the job summary.
