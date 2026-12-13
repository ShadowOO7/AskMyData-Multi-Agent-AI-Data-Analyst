from app.ratelimit import SlidingWindowLimiter


def test_limit_window_and_keys():
    now = [0.0]
    lim = SlidingWindowLimiter(2, 10.0, clock=lambda: now[0])
    assert lim.allow("a") and lim.allow("a") and not lim.allow("a")
    assert lim.allow("b")                                   # keys are independent
    assert lim.retry_after("a") == 10.0
    now[0] = 9.9
    assert not lim.allow("a")
    now[0] = 10.1
    assert lim.allow("a")
    assert lim.retry_after("zzz") == 0.0
