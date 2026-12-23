from collections import OrderedDict


class Cache:
    def __init__(self, capacity, ttl, clock):
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._capacity = capacity
        self._ttl = ttl
        self._clock = clock
        self._entries = OrderedDict()

    def _is_live(self, put_time, now):
        return now - put_time < self._ttl

    def _purge(self, now):
        expired = [k for k, (_, t) in self._entries.items()
                   if not self._is_live(t, now)]
        for k in expired:
            del self._entries[k]

    def put(self, key, value):
        now = self._clock()
        self._purge(now)
        self._entries[key] = (value, now)
        self._entries.move_to_end(key)
        while len(self._entries) > self._capacity:
            self._entries.popitem(last=False)

    def get(self, key, default=None):
        item = self._entries.get(key)
        if item is None:
            return default
        value, put_time = item
        if not self._is_live(put_time, self._clock()):
            del self._entries[key]
            return default
        self._entries.move_to_end(key)
        return value

    def __len__(self):
        self._purge(self._clock())
        return len(self._entries)
