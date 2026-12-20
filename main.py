import datetime
import json
import logging
import argparse
import sys, os, pathlib
import subprocess
from contextlib import suppress
import shutil


#################################################################
# Parser settings
#################################################################

parser = argparse.ArgumentParser(
  prog='OBI: Object Builder for i',
  description='Find detailed description in README.md',
  epilog='Example: ...'
)

parser.add_argument('-a', '--action', help='Run action: Create builds (json); Run builds; Get results; Open report summary; Generate object list; Generate source list; Add source to existing builds (json); Refresh the commands of existing builds (json); '
                    'Processing service: Submit builds; Watch a job; List jobs; Cancel a job',
      choices=['create', 'run', 'results', 'open_result', 'gen_obj_list', 'gen_src_list', 'add_source', 'refresh_cmds', 'submit', 'watch', 'jobs', 'cancel', 'branch_libs'], required=True)
source_or_package = parser.add_mutually_exclusive_group()
source_or_package.add_argument('-s', '--source', help='Consider single source (action create); Source to add (action add_source)', required=False)
source_or_package.add_argument('--package', help='Build package: all its sources and their dependents, whatever their hash (action create). '
                               'Name of the package in .obi/build-packages', required=False)
parser.add_argument('--branch', help='Git branch of the project, for a branch build (actions create, add_source, refresh_cmds). '
                    'Default: read from git. Only used if the config has a [branch-build] section', required=False)
parser.add_argument('-p', '--set-path', help='Path of the source project directory', required=True)
parser.add_argument('-c', '--compile-list-dir', help='Directory of the compile list (file name stays as configured); relative to the source project directory', required=False)
parser.add_argument('-e', '--editor', help='Editor to open MD file', required=False)
# Also used internally: the processing service runs a job with `-a run --job <id>`
parser.add_argument('-j', '--job', type=int, help='Job id (actions watch, cancel)', required=False)
parser.add_argument('--since', type=int, default=0, help='Only events after this number (action watch)', required=False)
branch_libs_mode = parser.add_mutually_exclusive_group()
branch_libs_mode.add_argument('--list', action='store_true', help='List the branch libraries (action branch_libs)')
branch_libs_mode.add_argument('--delete', help='Delete these branch libraries, separated by commas (action branch_libs)', required=False)

args = parser.parse_args()

if args.package is not None and args.action != 'create':
  parser.error('argument --package: only for action create')
if args.branch is not None and args.action not in ('create', 'add_source', 'refresh_cmds'):
  parser.error('argument --branch: only for actions create, add_source and refresh_cmds')
if (args.list or args.delete is not None) and args.action != 'branch_libs':
  parser.error('arguments --list, --delete: only for action branch_libs')
if args.action == 'branch_libs' and not args.list and args.delete is None:
  parser.error('action branch_libs: --list or --delete is needed')


#################################################################
# Path settings
#################################################################

sys.path.insert(0, args.set_path)
sys.path.insert(0, os.path.join( args.set_path, '.obi'))
original_dir=os.getcwd()
#os.chdir(os.path.realpath(os.path.dirname(__file__)))
os.chdir(os.path.realpath(args.set_path))


#################################################################
# Application
#################################################################


from module import obi_constants
from etc import logger_config

logging.info(f"Arguments: {vars(args)}")



def get_compile_list_file(general_config, args) -> str:

  compile_list_file = general_config.get('compile-list', '.obi/tmp/compile-list.json')

  if args.compile_list_dir:
    compile_list_file = os.path.join(args.compile_list_dir, os.path.basename(compile_list_file))

  return compile_list_file



def run_builds(args):

  if args.job is None:
    build(args)
    return

  # Started by the processing service
  from module import job_run

  app_config = properties.get_app_properties()
  build_list_file_name = get_compile_list_file(app_config['general'], args)

  with job_run.JobRun(args.job, os.getcwd(), build_list_file_name) as job:
    build(args, job)



def build(args, job=None):

  logging.debug(f"Run build list")

  # Properties
  logging.debug("Load configs")
  app_config = properties.get_app_properties()
  general_config = app_config['general']
  build_list_file_name = get_compile_list_file(general_config, args)

  logging.debug("Load compile list")
  build_targets = {}
  with open(build_list_file_name, 'r') as f:
        build_targets = json.load(f)

  logging.debug("Remember sources needed to compile")
  sources = []
  for level_item in build_targets['compiles']:       # Level-List
    for level_list_entry in level_item['sources']:                #   |--> Source-List
      sources.append(level_list_entry['source'])
  files.sources_needs_compiled(sources, app_config)

  if job:
    job.build_started(build_targets)

  logging.debug("Run object builds")
  try:
    run_cmds.run_build_object_list(build_targets, build_list_file_name, app_config,
                                   on_event=job.on_event if job else None, cancel=job.cancel if job else None)
  except Exception as e:
    logging.exception(e)

  if job:
    job.build_finished(build_targets)

  get_results(args)



def get_results(args):

  logging.debug(f"Get results from build")

  # Properties
  app_config = properties.get_app_properties()
  general_config = app_config['general']
  build_list_file_name = get_compile_list_file(general_config, args)
  fs_encoding = general_config.get('file-system-encoding', 'utf-8')


  build_targets = {}
  with open(build_list_file_name, 'r') as f:
        build_targets = json.load(f)

  # Extract joblog, spooled file
  #results.save_outputs_in_files(build_targets, app_config)

  # Generate document
  # Because it's always executed on IBM i, encoding ist hardcoded UTF-8
  results.create_result_doc(build_targets, app_config, encoding='utf-8')



def create_build_list(args):

  logging.debug(f"Create build list")

  # Properties
  app_config = properties.get_app_properties()
  general_config = app_config['general']
  
  source_dir = os.path.join(general_config['local-base-dir'], general_config['source-dir'])
  build_list = general_config['compiled-object-list']
  object_types = general_config['supported-object-types']
  dependency_list = properties.get_json(general_config['dependency-list'])
  build_output_dir = app_config['general'].get('build-output-dir', '.obi/build-output')
  fs_encoding = app_config['general'].get('file-system-encoding', 'utf-8')

  # Before anything is removed: an invalid package leaves the previous build list as it is
  package = None
  if args.package is not None:
    package = build_package.load_package(args.package, source_dir, object_types)

  # Branch build (only if configured). An invalid config leaves the previous build list as it is, too
  build_context = branch_build.init(app_config, args.branch)

  # Removes old files and dirs
  if len(build_output_dir.strip()) < 3 or build_output_dir.strip() == '/':
    raise Exception(f'Wrong build output dir: {build_output_dir}')
  shutil.rmtree(build_output_dir, ignore_errors=True)

  # Get source list
  if package is not None:
    # All sources of the package, whatever their hash
    changed_sources_list=files.get_changed_sources(source_dir, build_list, object_types, {source: '' for source in package['sources']})

  # Source provided by parameter
  elif args.source is not None:
    changed_sources_list=files.get_changed_sources(source_dir, build_list, object_types, {args.source: ''})

  else:
    source_list = files.get_files(source_dir, object_types, fs_encoding)
    changed_sources_list=files.get_changed_sources(source_dir, build_list, object_types, source_list)

  files.writeJson(changed_sources_list, obi_constants.OBIConstants.get("CHANGED_OBJECT_LIST"))
  build_targets = dependency.get_build_order(dependency_list, changed_sources_list['new-objects'] + changed_sources_list['changed-sources'])
  build_targets = build_cmds.order_builds(build_targets)
  if package is not None:
    build_targets['package'] = build_package.package_info(package)
  if build_context is not None:
    # Incl. the branch libraries the cmds build into
    build_targets['build_context'] = build_context

  # Write source list to json
  files.writeJson(build_targets, get_compile_list_file(general_config, args))

  # Remove compiled objects from object-list (they need to get compiled)
  # Why remove during build list creation?!?!?!?!
  #toml_tools.remove_compiled_objects(build_targets, app_config)

  # Generate document
  results.create_result_doc(build_targets, app_config, fs_encoding)



def add_source(args):

  logging.debug(f"Add source to build list")

  # Properties
  app_config = properties.get_app_properties()
  general_config = app_config['general']
  build_list_file_name = get_compile_list_file(general_config, args)
  fs_encoding = general_config.get('file-system-encoding', 'utf-8')

  # Branch build (only if configured): the build list must have been created for the same ticket
  if os.path.isfile(build_list_file_name):
    branch_build.init(app_config, args.branch, files.getJson(build_list_file_name))

  result = compile_list.add_source_to_compile_list(args.source, build_list_file_name, app_config)

  # Generate document
  results.create_result_doc(result['compile_list'], app_config, fs_encoding)

  write_status_to_file({"status": "ok", "added": result['added'], "reset": result['reset']})



def refresh_cmds(args):
  """Commands and variables of the sources of the build list, as the configuration generates them now, into status.json.
  The build list isn't changed: the client merges them (VS Code extension, docs/cli.md#refresh_cmds)"""

  logging.debug(f"Refresh the commands of the build list")

  app_config = properties.get_app_properties()
  build_list_file_name = get_compile_list_file(app_config['general'], args)

  # Branch build (only if configured): the build list must have been created for the same ticket; its libraries are used
  if os.path.isfile(build_list_file_name):
    branch_build.init(app_config, args.branch, files.getJson(build_list_file_name))

  sources = compile_list.refresh_cmds(build_list_file_name, app_config)

  write_status_to_file({"status": "ok", "sources": sources})



def open_doc_in_editor(args):
  # Properties
  app_config = properties.get_app_properties()
  # Generate document
  get_results(args)

  # Open document in editor
  editor = 'code'
  if args.editor is not None:
    editor=args.editor
  s=subprocess.run(f"{editor} {app_config['general'].get('compiled-object-list-md', '.obi/build-output/compiled-object-list.md')}", stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=True, check=False)




def generate_object_list(args):

  logging.debug(f"Generate object list")

  # Properties
  app_config = properties.get_app_properties()
  general_config = app_config['general']
  
  source_dir = os.path.join(general_config['local-base-dir'], general_config['source-dir'])
  build_list = general_config['compiled-object-list']
  object_types = general_config['supported-object-types']
  fs_encoding = app_config['general'].get('file-system-encoding', 'utf-8')

  source_list = files.get_files(source_dir, object_types, fs_encoding, with_time=True)
  files.writeJson(source_list, build_list)



def generate_source_list(args):

  logging.debug(f"Generate source list")

  # Properties
  app_config = properties.get_app_properties()
  general_config = app_config['general']
  
  source_dir = os.path.join(general_config['local-base-dir'], general_config['source-dir'])
  build_list = general_config['source-list']
  object_types = general_config['supported-object-types']
  fs_encoding = app_config['general'].get('file-system-encoding', 'utf-8')

  source_list = files.get_files(source_dir, object_types, fs_encoding, with_time=True)
  files.writeJson(source_list, build_list)


#################################################################
# Processing service
#################################################################


def print_json(content: dict):
  # ASCII: one line per object, whatever the encoding of the client
  print(json.dumps(content), flush=True)



def get_project_job(args) -> dict:

  from module import jobs

  if args.job is None:
    raise Exception('Parameter --job is missing')

  job = jobs.get_job(args.job)
  if job is None or job['project'] != os.path.realpath(os.getcwd()):
    raise Exception(f"Job {args.job} not found for this project")

  return job



def submit_build(args):

  from module import jobs

  app_config = properties.get_app_properties()
  build_list_file_name = os.path.abspath(get_compile_list_file(app_config['general'], args))

  result = {"status": "ok", **jobs.submit(os.getcwd(), build_list_file_name)}

  write_status_to_file(result)
  print_json(result)



def watch_job(args):

  from module import jobs

  job = get_project_job(args)

  for event in jobs.follow(job['id'], args.since):
    print_json(event)



def list_jobs(args):

  from module import jobs

  print_json({"status": "ok", "jobs": jobs.list_jobs(os.getcwd())})



def cancel_job(args):

  from module import jobs

  result = {"status": "ok", "job": jobs.cancel(get_project_job(args)['id'])}

  write_status_to_file(result)
  print_json(result)



def branch_libs(args):
  """List or delete branch libraries (runs on IBM i)"""

  app_config = properties.get_app_properties()

  if args.list:
    result = {"status": "ok", "libs": branch_build.list_branch_libs(app_config)}
  else:
    result = {"status": "ok", **branch_build.delete_branch_libs(args.delete.split(','), app_config,
                                                                lambda cmd: run_cmds.run_pase_cmd(cmd, app_config))}

  write_status_to_file(result)
  print_json(result)



def check_environment() -> dict:
  # Check if the environment is set up correctly
  if not os.path.exists('.obi'):
    return {'status': 'error', 'message': 'Missing `.obi` directory'}

  if not os.path.exists('.obi/build-output'):
    os.makedirs('.obi/build-output', exist_ok=True)
  
  import platform
  version = platform.python_version()
  if tuple(map(int, version.split('.'))) < (3, 12, 0):
    return {
      'status': 'error', 
      'message': f'Python version {version} is too old. Requires >= 3.12.0',
      "details": f"The python version of OBIs virtual environment (venv) has version {version}, but it requires 3.13 or higher. \n\nCheck your setup in {os.path.dirname(__file__)}/venv"
      }

  return {'status': 'ok'}


action = {
  'create': create_build_list,
  'run': run_builds,
  'results': get_results,
  'open_result': open_doc_in_editor,
  'gen_obj_list': generate_object_list,
  'gen_src_list': generate_source_list,
  'add_source': add_source,
  'refresh_cmds': refresh_cmds,
  'submit': submit_build,
  'watch': watch_job,
  'jobs': list_jobs,
  'cancel': cancel_job,
  'branch_libs': branch_libs,
}

# Their result is only on stdout. They don't write status.json, because they run while a job writes it
STDOUT_ACTIONS = ('watch', 'jobs')


def write_status_to_file(status: dict):
  with open('.obi/build-output/status.json', 'w') as json_file:
    json.dump({**{"version": obi_constants.OBIConstants.OBI_BACKEND_VERSION}, **status}, json_file, indent=2, ensure_ascii=False)


if __name__ == "__main__":

  import json

  check_result = check_environment()
  if args.action in STDOUT_ACTIONS:
    if check_result['status'] != 'ok':
      print_json(check_result)
  else:
    write_status_to_file(check_result)
  if check_result['status'] != 'ok':
    logging.error(f"Environment check result: {check_result}")
    sys.exit(1)

  from module import properties
  from module import files
  from module import dependency
  from module import run_cmds
  from module import results
  #from module import toml_tools
  from module import build_cmds
  from module import compile_list
  from module import build_package
  from module import branch_build

  try:
    action[args.action](args)
  except BrokenPipeError:
    # The client of `watch` has gone (e.g. the SSH connection ended). It can continue with --since.
    logging.info(f"Output of action {args.action} closed by the client")
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
  except Exception as e:
    logging.exception(e)
    logging.error(f"Error occurred while executing action: {e}")
    error = {"status": "error", "message": str(e), "details": str(e)}
    if args.action in STDOUT_ACTIONS:
      print_json(error)
      sys.exit(1)
    write_status_to_file(error)
    if args.action in ('submit', 'cancel', 'branch_libs'):
      print_json(error)
    #sys.exit(1)
