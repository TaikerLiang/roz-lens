"""Token storage: the operating system's secure store, or memory. There is deliberately no file-based option (AD-11)."""
import importlib

SERVICE = "review-workbench"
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


class TokenStore:
    def __init__(self, backend):
        self._backend, self._memory = backend, {}

    @property
    def can_remember(self):
        return self._backend is not None

    def get(self, instance):
        if instance in self._memory:
            return self._memory[instance]
        try:
            token = self._backend and self._backend.get_password(SERVICE, instance)
        except Exception:  # locked or unavailable: ask the user again
            token = None
        if token:
            self._memory[instance] = token
        return token

    def set(self, instance, token, remember):
        """Returns True if the token was stored securely, False if it is held in memory only."""
        self._memory[instance] = token
        if not (remember and self._backend):
            return False
        try:
            self._backend.set_password(SERVICE, instance, token)
            return True
        except Exception:
            return False

    def clear(self, instance):
        """Returns False if a stored token is still there."""
        self._memory.pop(instance, None)
        try:
            stored = self._backend and self._backend.get_password(SERVICE, instance)
        except Exception:
            return True
        try:
            if stored:
                self._backend.delete_password(SERVICE, instance)
            return True
        except Exception:
            return False
