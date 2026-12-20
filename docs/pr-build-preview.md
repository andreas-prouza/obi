[← Back to README](../README.md)

# Build preview for pull requests

- [What it shows](#what-it-shows)
- [GitHub Actions](#github-actions)
- [Command line](#command-line)
- [Security](#security)

A comment on each pull request lists the objects the change builds again, by level, so a reviewer sees the effect of a change before it is built. The comment is updated on every push.

## What it shows

```markdown
### OBI build preview
2 new or changed source(s) → 14 object(s) on 4 level(s)

| Level | Object |
|---|---|
| 1 | `mylib/qsqlsrc/orders.sqltable.file` (changed) |
| 2 | `mylib/qrpglesrc/utils.rpgle.srvpgm` |
| … | … |

Deleted source(s), not built (their objects on the IBM i stay): `mylib/qrpglesrc/old.rpgle.pgm`

⚠️ dependency.json: 1 problem(s)

- `mylib/qrpglesrc/order.rpgle.pgm` depends on `mylib/qrpglesrc/old.rpgle.pgm`, which doesn't exist
```

* **New and changed sources**: what `git diff` shows between the base of the pull request and its head (since the merge base), in the source folder and of a type in `supported-object-types`. A renamed source counts as new, its old name as deleted.
* **Objects**: these sources and all sources that depend on them, as [`create --package`](cli.md#build-packages) builds them, whatever their hash. `object-builds.json` isn't in the repository, so the preview can't know what is built on the IBM i already.
* More than 100 objects: the first 100, the rest in a collapsed block, and the number per level.
* **dependency.json**: entries that point to sources which don't exist, and sources that depend on themselves.
* If the build list can't be created (e.g. a dependency cycle), the comment shows the error.

Only source names and levels: never build commands or variables. Only the project configuration (`.obi/etc/app-config.toml`) is used; the user configuration isn't in the repository and isn't needed.

## GitHub Actions

Add `.github/workflows/obi-build-preview.yml` to the repository of the project (the VS Code extension writes it with *OBI: Add pull request build preview (GitHub)*):

```yaml
name: OBI build preview
on:
  pull_request:
permissions:
  contents: read
  pull-requests: write
jobs:
  preview:
    uses: andreas-prouza/obi/.github/workflows/pr-build-preview.yml@<release tag or commit>
    with:
      obi-ref: <the same release tag or commit>
      # project-dir: path/to/project   # if the OBI project isn't the root of the repository
```

The [reusable workflow](../.github/workflows/pr-build-preview.yml) checks out the pull request with its history and OBI at `obi-ref`, runs `pr_preview.py` and posts the comment with the `gh` CLI and the `GITHUB_TOKEN` (no third-party actions; `actions/checkout` and `actions/setup-python` are pinned to commits). The preview is also in the job summary.

Pull requests from forks get a read-only token: for them the preview is only in the job summary.

| Input | Default | |
|---|---|---|
| `obi-ref` | (required) | Release tag or commit of OBI. Use the same as after the `@` in `uses` |
| `project-dir` | `.` | Folder of the OBI project in the repository |
| `python-version` | `3.12` | |

## Command line

`pr_preview.py` works on any machine with the project and its git history, e.g. for another CI system:

```sh
python pr_preview.py -p <project> --base <commit> [--head <commit>] [-o preview.md]
```

It writes the Markdown to the file or to standard output. The build list goes to `.obi/tmp/pr-preview` of the project; a temporary build package in `.obi/build-packages` is removed again. Posting the comment is separate, so other hosts (GitLab, Azure DevOps) only need their own posting step.

## Security

* The workflow runs on `pull_request`, not `pull_request_target`: code of a pull request from a fork never runs with write access or secrets.
* Nothing connects to the IBM i, nothing is built. OBI only reads the configuration, `dependency.json` and the source names of the pull request.
* Names from the pull request are shown as inline code and characters outside the allowed source name characters are replaced, so a name can't add links, mentions or formatting to the comment.
* Pin `uses` and `obi-ref` to a release tag or a commit: with a branch, a change of OBI changes your workflow.
