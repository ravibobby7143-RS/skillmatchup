from collections import OrderedDict


class Cache:
    def __init__(self, capacity, ttl, clock):
        if capacity < 1:
            raise ValueError('capacity must be at least 1')
        self._capacity = capacity
        self._ttl = ttl
        self._clock = clock
        self._entries = OrderedDict()

    def _purge(self, now):
        expired = [k for k, (_, put_time) in self._entries.items()
                   if now - put_time >= self._ttl]
        for k in expired:
            del self._entries[k]

    def put(self, key, value):
        now = self._clock()
        self._purge(now)
        self._entries.pop(key, None)
        self._entries[key] = (value, now)
        while len(self._entries) > self._capacity:
            self._entries.popitem(last=False)

    def get(self, key, default=None):
        self._purge(self._clock())
        if key not in self._entries:
            return default
        self._entries.move_to_end(key)
        return self._entries[key][0]

    def __len__(self):
        self._purge(self._clock())
        return len(self._entries)
