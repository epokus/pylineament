"""Build the Windows installer: one-folder PyInstaller build -> self-test -> Inno Setup.

    python tools/build_installer.py

Needs PyInstaller in the running Python and Inno Setup 6 (ISCC.exe). PyInstaller works in a local
folder (%USERPROFILE%\\pyi-build), which is much faster than a synced drive. The installer is
written to dist/pylineament-<version>-setup.exe.
"""
import json
import os
import shutil
import subprocess
import sys
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(os.path.expanduser('~'), 'pyi-build', 'onedir')
ISCC_CANDIDATES = [
    shutil.which('iscc'),
    os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'Inno Setup 6', 'ISCC.exe'),
    os.path.join(os.environ.get('ProgramFiles(x86)', ''), 'Inno Setup 6', 'ISCC.exe'),
    os.path.join(os.environ.get('ProgramFiles', ''), 'Inno Setup 6', 'ISCC.exe'),
]


def run(cmd, **kw):
    print('>', ' '.join(f'"{c}"' if ' ' in c else c for c in cmd), flush=True)
    subprocess.run(cmd, check=True, **kw)


def main():
    with open(os.path.join(ROOT, 'pyproject.toml'), 'rb') as f:
        version = tomllib.load(f)['project']['version']
    iscc = next((c for c in ISCC_CANDIDATES if c and os.path.exists(c)), None)
    if iscc is None:
        sys.exit('Inno Setup 6 (ISCC.exe) not found: install it from https://jrsoftware.org/isinfo.php')

    # 1. one-folder build
    env = dict(os.environ, PYLINEAMENT_ONEDIR='1')
    run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
         '--workpath', os.path.join(BUILD, 'work'), '--distpath', os.path.join(BUILD, 'dist'),
         os.path.join(ROOT, 'pylineament.spec')], env=env)
    app = os.path.join(BUILD, 'dist', 'pylineament')
    exe = os.path.join(app, 'pylineament.exe')

    # 2. self-test of the build (preview + full run on the example DEM)
    test_dir = os.path.join(BUILD, 'selftest')
    shutil.rmtree(test_dir, ignore_errors=True)
    code = subprocess.run([exe, '--self-test', os.path.join(ROOT, 'example', 'e_kal_crop2.tif'),
                           test_dir]).returncode
    with open(os.path.join(test_dir, 'self_test.json'), encoding='utf-8') as f:
        report = json.load(f)
    print(json.dumps(report, indent=2))
    if code != 0 or not report.get('ok'):
        sys.exit('self-test failed')

    # 3. installer, compiled locally (Inno Setup's output on a synced drive can vanish) and copied
    local = os.path.join(BUILD, 'installer')
    os.makedirs(local, exist_ok=True)
    run([iscc, f'/DAppVersion={version}', f'/DSourceDir={app}', f'/DOutputDir={local}',
         os.path.join(ROOT, 'installer', 'pylineament.iss')])
    name = f'pylineament-{version}-setup.exe'
    out = os.path.join(ROOT, 'dist')
    os.makedirs(out, exist_ok=True)
    setup = shutil.copy(os.path.join(local, name), os.path.join(out, name))
    print(f'\nInstaller: {setup} ({os.path.getsize(setup) / 1e6:.0f} MB)')


if __name__ == '__main__':
    main()
