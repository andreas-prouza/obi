"""
Build preview of a pull request as Markdown: which objects the changes between two commits build again, by level.
Runs on any machine with the project checked out with its git history, e.g. in CI. See docs/pr-build-preview.md

  python pr_preview.py -p <project> --base <commit> [--head <commit>] [-o preview.md]
"""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys


parser = argparse.ArgumentParser(prog='OBI build preview', description='Markdown with the objects a change builds again, by level. See docs/pr-build-preview.md')
parser.add_argument('-p', '--set-path', help='Path of the OBI project (folder with .obi)', required=True)
parser.add_argument('--base', help='Base commit of the pull request', required=True)
parser.add_argument('--head', help='Head commit of the pull request (default: HEAD)', default='HEAD')
parser.add_argument('-o', '--output', help='Write the Markdown to this file (default: standard output)', required=False)
args = parser.parse_args()

OBI_DIR = os.path.dirname(os.path.realpath(__file__))
output = os.path.realpath(args.output) if args.output else None

sys.path.insert(0, OBI_DIR)
sys.path.insert(0, os.path.realpath(args.set_path))
sys.path.insert(0, os.path.join(os.path.realpath(args.set_path), '.obi'))
os.chdir(os.path.realpath(args.set_path))

from module import properties, pr_preview, build_package   # noqa: E402  (after the path settings, like main.py)


PREVIEW_DIR = '.obi/tmp/pr-preview'


def create_build_list(sources: list) -> tuple:
  """Build list of `sources` and their dependents with `main.py -a create --package`: (compile list, error text)"""
  name = f'obi-pr-preview-{secrets.token_hex(4)}'
  package_file = build_package.package_file(name)
  os.makedirs(os.path.dirname(package_file), exist_ok=True)
  with open(package_file, 'w', encoding='utf-8') as f:
    json.dump({'description': 'Temporary package of the OBI build preview', 'sources': sources}, f)

  try:
    shutil.rmtree(PREVIEW_DIR, ignore_errors=True)
    result = subprocess.run([sys.executable, os.path.join(OBI_DIR, 'main.py'), '-a', 'create', '--package', name, '-p', '.', '-c', PREVIEW_DIR],
                            capture_output=True, text=True)
    if result.returncode != 0:
      text = (result.stderr or result.stdout).strip().splitlines()
      return None, '\n'.join(text[-pr_preview.MAX_ERROR_LINES:]) or f'Exit code {result.returncode}'
    compile_list_name = os.path.basename(properties.get_app_properties()['general'].get('compile-list', 'compile-list.json'))
    with open(os.path.join(PREVIEW_DIR, compile_list_name), 'r', encoding='utf-8') as f:
      return json.load(f), None
  finally:
    os.remove(package_file)


def main() -> int:
  general = properties.get_app_properties().get('general', {})
  source_dir = os.path.normpath(os.path.join(general.get('local-base-dir', '.'), general.get('source-dir', 'src'))).replace('\\', '/')
  object_types = general.get('supported-object-types', [])

  changes = pr_preview.changed_sources(pr_preview.git_name_status(args.base, args.head), source_dir, object_types)
  built = changes['new'] + changes['changed']
  compile_list, error = create_build_list(built) if built else (None, None)

  dependency_list = properties.get_json(general.get('dependency-list', '.obi/etc/dependency.json'))
  findings = pr_preview.dependency_findings(dependency_list, lambda source: build_package.is_valid_source(source) and os.path.isfile(os.path.join(source_dir, source)))

  markdown = pr_preview.preview_markdown(changes, compile_list, findings, args.base, args.head, error)
  if output:
    with open(output, 'w', encoding='utf-8') as f:
      f.write(markdown)
  else:
    sys.stdout.write(markdown)
  # A failed build list is part of the preview (the comment shows it), not a failure of the preview
  return 0


if __name__ == '__main__':
  sys.exit(main())
