"""Explicit setup and offline dependency diagnostics for the v148 opener."""
import argparse
import importlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIREMENTS = ROOT / 'requirements_rpv_v148.txt'
MODULES = (('PIL.Image', 'Pillow'), ('numpy', 'NumPy'))


def dependency_problems(*, gui=True):
    problems = []
    for module, label in MODULES + ((('tkinter', 'Tkinter'),) if gui else ()):
        try:
            importlib.import_module(module)
        except Exception as exc:
            problems.append((label, f'{type(exc).__name__}: {exc}'))
    return problems


def require_dependencies(*, gui=True):
    problems = dependency_problems(gui=gui)
    if problems:
        summary = '\n'.join(f'{label}: {reason}' for label, reason in problems)
        raise RuntimeError('RPV preparation dependencies are unavailable.\n'
                           f'Python: {sys.executable}\n{summary}\n\n'
                           'While connected to the Internet, run Setup_RPV_v148.bat. '
                           'If Tkinter is missing, modify/reinstall Python with Tcl/Tk support. '
                           'Disconnect again before playback.')


def setup(*, install=False):
    print('Python:', sys.executable, flush=True)
    problems = dependency_problems()
    if install and any(label != 'Tkinter' for label, _ in problems):
        print('Installing the Python preparation dependencies using this interpreter...', flush=True)
        if not REQUIREMENTS.is_file():
            raise RuntimeError(f'Missing requirements file: {REQUIREMENTS}')
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-r', str(REQUIREMENTS)], check=True)
        importlib.invalidate_caches()
        # Verify in a clean interpreter; failed imports may leave partially loaded modules.
        subprocess.run([sys.executable, str(Path(__file__).resolve()), '--check-only'], check=True)
        return 0
    require_dependencies()
    print('PYTHON DEPENDENCIES READY.', flush=True)
    try:
        from native_release_v148 import select_build, validate_build
        build = select_build()
        dll = validate_build(build)
    except Exception as exc:
        print(f'Native build not verified: {exc}\nRun Build_ClassicUO_Playback_v148.bat.', flush=True)
    else:
        print('BUILD VERIFIED:', build, '\nNative renderer:', dll, flush=True)
        print('No rebuild needed. Disconnect from the Internet, then run Open_RPV_v148.bat.', flush=True)
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--install', action='store_true')
    options.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    try:
        sys.exit(setup(install=args.install))
    except Exception as exc:
        print(f'SETUP FAILED: {exc}', file=sys.stderr, flush=True)
        print('If pip is missing, run: py -3 -m ensurepip --upgrade', file=sys.stderr)
        sys.exit(1)
