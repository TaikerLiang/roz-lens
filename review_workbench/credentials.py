"""Tokens and API keys: saved in secrets.json in the data folder, readable by this user only, or held in memory for this run.
Owner decision 2026-12-29 (AD-27, issue #25), replacing AD-11: any person or program running as this user can read the file."""
import fcntl
import importlib
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager

SECRETS = "secrets.json"
COPIED = ".keychain-copied"  # marks that the keychain was copied, so deleting secrets.json later does not bring old entries back
SERVICE = "review-workbench"  # the system keychain entries of earlier versions, read once by copy_from_keychain
# Named backends only. keyring's own selection can be configured to use plaintext files, so it is never used.
SECURE = (("keyring.backends.macOS", "Keyring"), ("keyring.backends.SecretService", "Keyring"), ("keyring.backends.kwallet", "DBusKeyring"))


def secure_backend():
    for module, name in SECURE:
        try:
            cls = getattr(importlib.import_module(module), name)
            if cls.priority > 0:
                return cls()
        except Exception:  # each backend raises its own errors when unusable
            continue
    return None


def tighten(path):
    """Makes the secrets file and its folder private to this user (0600 and 0700) if they were not. Returns True if the file was open to others."""
    if path.parent.exists() and path.parent.stat().st_mode & 0o077:
        os.chmod(path.parent, 0o700)
    if path.exists() and path.stat().st_mode & 0o077:
        os.chmod(path, 0o600)
        return True
    return False


def _read(path):
    tighten(path)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not (isinstance(saved, dict) and all(isinstance(v, str) for v in saved.values())):
        raise ValueError(f"{path} is not a file of saved tokens")  # never its contents
    return saved


def _write(path, saved):
    """Atomically: a new file, private from the start, replaces the old one."""
    tighten(path)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".secrets-")  # mode 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(saved, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


@contextmanager
def _locked(folder):
    """One change to the secrets file at a time, also between the app and the demo running side by side."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


class TokenStore:
    def __init__(self, path=None):
        """path: the secrets file. Without one, everything is held in memory (the demo's synthetic GitLab token)."""
        self._path, self._memory = path, {}

    def get(self, name):
        if name in self._memory:
            return self._memory[name]
        try:
            secret = self._path and _read(self._path).get(name)
        except Exception:  # unreadable: ask the user again
            secret = None
        if secret:
            self._memory[name] = secret
        return secret

    def set(self, name, secret, remember):
        """Returns True if it was saved in the file, False if it is held in memory only."""
        self._memory[name] = secret
        if not (remember and self._path):
            return False
        try:
            self._update(name, secret)
            return True
        except Exception:
            return False

    def clear(self, name):
        """Returns False if a saved one is still there."""
        self._memory.pop(name, None)
        try:
            self._path and self._update(name, None)
            return True
        except Exception:
            return False

    def _update(self, name, secret):
        with _locked(self._path.parent):
            saved = _read(self._path)
            if saved.get(name) == secret:
                return
            if secret is None:
                del saved[name]
            else:
                saved[name] = secret
            _write(self._path, saved)


def keychain_names(home):
    """The names earlier versions used in the system keychain: the GitLab address and each model, in the app's and the demo's database."""
    names = []
    for db in (home / "review.db", home / "demo" / "review.db"):
        if not db.exists():
            continue
        c = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            gitlab = c.execute("SELECT value FROM setting WHERE key='gitlab'").fetchone()
            names += [json.loads(gitlab[0])["url"]] if gitlab else []
            names += ["ai:" + name for name, in c.execute("SELECT name FROM ai_model")]
        except sqlite3.Error:
            pass
        finally:
            c.close()
    return names


def copy_from_keychain(path, home, backend):
    """Once: copies what earlier versions saved in the system keychain, unless secrets.json already exists. The keychain is left as it is
    and is not used afterwards. Returns how many were copied and how many could not be read."""
    done = path.parent / COPIED
    with _locked(path.parent):  # the app and the demo may start together
        if done.exists() or path.exists():
            os.close(os.open(done, os.O_WRONLY | os.O_CREAT, 0o600))
            return 0, 0
        found, failed = {}, 0
        for name in keychain_names(home) if backend else ():
            try:
                secret = backend.get_password(SERVICE, name)
            except Exception:  # locked or refused
                failed += 1
                continue
            if secret:
                found[name] = secret
        _write(path, found)
        os.close(os.open(done, os.O_WRONLY | os.O_CREAT, 0o600))
    return len(found), failed
