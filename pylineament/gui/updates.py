"""Check GitHub for a newer release of Pylineament (Qt-free except UpdateChecker).

Only the public GitHub API is contacted (no account, no data about the user or the files):
https://api.github.com/repos/epokus/pylineament/releases/latest
"""
import json
import re
import threading
import urllib.request

from PyQt5.QtCore import QObject, pyqtSignal

from .._version import __version__

REPO = 'epokus/pylineament'
LATEST_API = f'https://api.github.com/repos/{REPO}/releases/latest'
RELEASES_PAGE = f'https://github.com/{REPO}/releases/latest'


def parse_version(text):
    """'v1.3.0' -> (1, 3, 0); missing parts are 0; text without a number -> (0, 0, 0)."""
    nums = [int(n) for n in re.findall(r'\d+', str(text))[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def is_newer(latest, current=__version__):
    return parse_version(latest) > parse_version(current)


def parse_release(data):
    """Fields of a GitHub release (API JSON) used by the GUI."""
    tag = data.get('tag_name') or data.get('name') or ''
    setup = [a.get('browser_download_url') for a in data.get('assets', [])
             if str(a.get('name', '')).lower().endswith('setup.exe')]
    return {
        'version': '.'.join(map(str, parse_version(tag))),
        'tag': tag,
        'name': data.get('name') or tag,
        'page': data.get('html_url') or RELEASES_PAGE,
        'download': setup[0] if setup else None,
        'notes': data.get('body') or '',
        'published': (data.get('published_at') or '')[:10],
    }


def fetch_latest(timeout=8):
    """Latest release of the repository (see parse_release). Raises on network errors."""
    req = urllib.request.Request(LATEST_API, headers={
        'Accept': 'application/vnd.github+json',
        'User-Agent': f'pylineament-update-check/{__version__}'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse_release(json.loads(r.read().decode('utf-8')))


class UpdateChecker(QObject):
    """Runs fetch_latest in a thread and reports with signals (in the GUI thread)."""

    available = pyqtSignal(dict, bool)     # release, manual
    up_to_date = pyqtSignal(dict, bool)
    failed = pyqtSignal(str, bool)

    def __init__(self, parent=None, fetch=fetch_latest):
        super().__init__(parent)
        self._fetch = fetch
        self.busy = False

    def check(self, manual=False):
        if self.busy:
            return
        self.busy = True
        threading.Thread(target=self._run, args=(manual,), daemon=True).start()

    def _run(self, manual):
        try:
            rel = self._fetch()
        except Exception as e:  # offline, rate limit, proxy...
            self.busy = False
            self.failed.emit(str(e), manual)
            return
        self.busy = False
        (self.available if is_newer(rel['version']) else self.up_to_date).emit(rel, manual)
