import threading
import time


class RateLimiter:
    """
    Thread-safe token-bucket rate limiter.
    Share ONE instance across all your ThreadPoolExecutor workers.
    """

    def __init__(self, rate=8.0, burst=8, min_rate=0.5):
        self.rate = rate                # tokens added per second
        self.capacity = burst           # max tokens the bucket can hold
        self.tokens = burst
        self.lock = threading.Lock()
        self.last_refill = time.monotonic()
        self._penalty_until = 0.0
        self._min_rate = min_rate       # never throttle below this

    def acquire(self):
        """Blocks the calling thread until it is safe to fire one request."""
        while True:
            with self.lock:
                now = time.monotonic()
                if now < self._penalty_until:
                    wait = self._penalty_until - now
                else:
                    elapsed = now - self.last_refill
                    self.last_refill = now
                    self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
                    if self.tokens >= 1:
                        self.tokens -= 1
                        return
                    wait = (1 - self.tokens) / self.rate
            time.sleep(wait)

    def penalize(self, penalty_seconds=15, slowdown_factor=0.6):
        """Server 429/503/Timeout gave error — slow down rate and pause momentarily."""
        with self.lock:
            self._penalty_until = max(self._penalty_until, time.monotonic() + penalty_seconds)
            self.rate = max(self._min_rate, self.rate * slowdown_factor)
            print(f"[RATE-LIMIT] server pushed back -> slowing to {self.rate:.2f} req/s, "
                  f"pausing {penalty_seconds}s")

    def reset(self, new_rate=None):
        """Manual reset."""
        with self.lock:
            self.rate = new_rate if new_rate else self._min_rate
            self._penalty_until = 0.0
            self.tokens = self.capacity
            print(f"[RATE-LIMIT] reset -> rate restored to {self.rate:.2f} req/s")

    def recover(self, amount=1.15, ceiling=None):
        """Climb rate back up after clean responses."""
        with self.lock:
            new_rate = self.rate * amount
            if ceiling:
                new_rate = min(new_rate, ceiling)
            self.rate = new_rate
