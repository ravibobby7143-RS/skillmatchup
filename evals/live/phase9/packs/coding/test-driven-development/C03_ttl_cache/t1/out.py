from collections import OrderedDict


class Cache:
    def __init__(self, capacity, ttl, clock):
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._capacity = capacity
        self._ttl = ttl
        self._clock = clock
        self._entries = OrderedDict()

    def _purge(self, now):
        expired = [key for key, (_, stored_at) in self._entries.items() if now - stored_at >= self._ttl]
        for key in expired:
            del self._entries[key]

    def put(self, key, value):
        now = self._clock()
        self._purge(now)
        self._entries[key] = (value, now)
        self._entries.move_to_end(key)
        while len(self._entries) > self._capacity:
            self._entries.popitem(last=False)

    def get(self, key, default=None):
        self._purge(self._clock())
        if key not in self._entries:
            return default
        value, _ = self._entries[key]
        self._entries.move_to_end(key)
        return value

    def __len__(self):
        self._purge(self._clock())
        return len(self._entries)
