"""
Build preview of a pull request: which objects the changes between two commits build again, by level, as Markdown
for a comment on the pull request. Only source names and levels: never commands or variables.
See docs/pr-build-preview.md
"""

import os
import re
import subprocess

from module import build_package


MARKER = '<!-- obi-build-preview -->'
MAX_ROWS = 100
MAX_FINDINGS = 20
MAX_ERROR_LINES = 20

# Source names as they may appear in a comment; anything else is shown with '?' (the names come from the pull request)
SAFE_NAME = re.compile(r'[A-Za-z0-9_$#@.\-/]+')



def code(name: str) -> str:
  """A name as inline code that can't break out of it (no backticks, no Markdown, no mentions outside the code)"""
  text = name if SAFE_NAME.fullmatch(name) else ''.join(c if SAFE_NAME.fullmatch(c) else '?' for c in name)
  return f'`{text[:200]}`'



def _source_of(path: str, source_dir: str, object_types: list) -> str | None:
  """`src/lib/qrpglesrc/a.rpgle.pgm` → `lib/qrpglesrc/a.rpgle.pgm`, if it is in the source folder and of a supported type"""
  prefix = '' if source_dir in ('', '.') else source_dir.rstrip('/') + '/'
  if not path.startswith(prefix):
    return None
  source = path[len(prefix):]
  if not build_package.is_valid_source(source) or not build_package.has_supported_type(source, object_types):
    return None
  return source



def changed_sources(name_status: str, source_dir: str, object_types: list) -> dict:
  """
  Sources changed by `git diff --name-status -z --find-renames` (paths relative to the project):
  {'new': [...], 'changed': [...], 'deleted': [...]}, each sorted. A renamed source counts as new, its old name as deleted.
  """
  result = {'new': set(), 'changed': set(), 'deleted': set()}
  fields = name_status.split('\0')
  i = 0
  while i < len(fields) and fields[i] != '':
    status = fields[i]
    kind = status[:1]
    if kind in ('R', 'C'):
      old, new = fields[i + 1], fields[i + 2]
      i += 3
    else:
      old = new = fields[i + 1]
      i += 2

    if kind == 'R':
      if (source := _source_of(old, source_dir, object_types)):
        result['deleted'].add(source)
      if (source := _source_of(new, source_dir, object_types)):
        result['new'].add(source)
    elif kind in ('A', 'C'):
      if (source := _source_of(new, source_dir, object_types)):
        result['new'].add(source)
    elif kind == 'D':
      if (source := _source_of(old, source_dir, object_types)):
        result['deleted'].add(source)
    elif (source := _source_of(new, source_dir, object_types)):
      # M, T: modified
      result['changed'].add(source)

  # A source deleted and added again in the same change is changed
  for source in result['new'] & result['deleted']:
    result['changed'].add(source)
  result['new'] -= result['changed']
  result['deleted'] -= result['changed']
  return {key: sorted(value) for key, value in result.items()}



def dependency_findings(dependency_dict, exists) -> list:
  """Entries of dependency.json that point to sources which don't exist (`exists(source)`), and self references"""
  if not isinstance(dependency_dict, dict):
    return ['dependency.json is not a JSON object']
  findings = []
  for source, entries in sorted(dependency_dict.items()):
    if not exists(source):
      findings.append(f'{code(source)} has dependencies, but the source doesn\'t exist')
    for entry in entries if isinstance(entries, list) else []:
      if not isinstance(entry, str):
        continue
      if entry == source:
        findings.append(f'{code(source)} depends on itself')
      elif not exists(entry):
        findings.append(f'{code(source)} depends on {code(entry)}, which doesn\'t exist')
  return findings



def _levels(compile_list) -> list:
  """[(level, [source, ...]), ...] of a build list"""
  levels = []
  for level in compile_list.get('compiles', []) if isinstance(compile_list, dict) else []:
    if not isinstance(level, dict):
      continue
    sources = [entry['source'] for entry in level.get('sources', []) if isinstance(entry, dict) and isinstance(entry.get('source'), str)]
    if sources:
      levels.append((level.get('level'), sources))
  return levels



def _fence(text: str) -> str:
  longest = max([len(run) for run in re.findall(r'`+', text)] + [2])
  fence = '`' * (longest + 1)
  return f'{fence}text\n{text}\n{fence}'



def preview_markdown(changes: dict, compile_list, findings: list, base: str, head: str, error: str | None = None) -> str:
  """The comment. `compile_list`: the build list for the new and changed sources (None if none or it failed)"""

  marks = {**{source: 'new' for source in changes.get('new', [])}, **{source: 'changed' for source in changes.get('changed', [])}}
  levels = _levels(compile_list) if compile_list is not None else []
  objects = sum(len(sources) for _, sources in levels)
  changed_count = len(marks)

  lines = [MARKER, '### OBI build preview', '']

  if error:
    lines += [f'⚠️ The build list could not be created for {changed_count} changed source(s):', '', _fence(error), '']
  elif changed_count == 0:
    lines += ['No new or changed sources: nothing is built.', '']
  else:
    lines += [f'{changed_count} new or changed source(s) → {objects} object(s) on {len(levels)} level(s)', '']
    rows = [(level, source) for level, sources in levels for source in sources]

    def table(selected):
      result = ['| Level | Object |', '|---|---|']
      for level, source in selected:
        mark = f' ({marks[source]})' if source in marks else ''
        result.append(f'| {"0 (copybooks)" if level == 0 else level} | {code(source)}{mark} |')
      return result

    lines += table(rows[:MAX_ROWS])
    if len(rows) > MAX_ROWS:
      counts = ' · '.join(f'level {level}: {len(sources)}' for level, sources in levels)
      lines += ['', f'Per level: {counts}', '', f'<details><summary>{len(rows) - MAX_ROWS} more objects</summary>', '']
      lines += table(rows[MAX_ROWS:])
      lines += ['', '</details>']
    lines.append('')

  deleted = changes.get('deleted', [])
  if deleted:
    lines += [f'Deleted source(s), not built (their objects on the IBM i stay): {", ".join(code(source) for source in deleted)}', '']

  if findings:
    lines += [f'⚠️ dependency.json: {len(findings)} problem(s)', '']
    lines += [f'- {finding}' for finding in findings[:MAX_FINDINGS]]
    if len(findings) > MAX_FINDINGS:
      lines.append(f'- … and {len(findings) - MAX_FINDINGS} more')
    lines.append('')

  lines.append(f'<sub>Changes from {code(base[:12])} to {code(head[:12])}. Only sources and levels; the commands depend on the configuration of the build.</sub>')
  return '\n'.join(lines) + '\n'



def git_name_status(base: str, head: str) -> str:
  """Changes of the pull request (since the merge base), paths relative to the current directory and limited to it"""
  for ref in (base, head):
    if not re.fullmatch(r'[A-Za-z0-9._/\-]+', ref) or ref.startswith('-'):
      raise ValueError(f'Invalid git ref: {ref!r}')
  result = subprocess.run(['git', 'diff', '--relative', '--name-status', '-z', '--find-renames', f'{base}...{head}', '--'],
                          capture_output=True, text=True, check=True)
  return result.stdout
