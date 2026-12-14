import httpx

from scout.usage import TokenUsage, observe_usage


def test_retry_responses_do_not_inflate_tokens():
    usage = TokenUsage()
    responses = [
        httpx.Response(429, json={"error": {"message": "wait"}}),
        httpx.Response(200, json={"usage": {"prompt_tokens": 220, "completion_tokens": 15,
                                            "total_tokens": 235}}),
        httpx.Response(503, text="unavailable"),
        httpx.Response(200, json={}),
    ]
    with usage.track():
        for response in responses:
            observe_usage(response)
    observe_usage(responses[1])
    assert usage.snapshot()["totals"] == dict(calls=4, input=220, output=15, total=235,
                                               limited=1, errors=1, missing=1)


def test_nested_run_context_is_restored_on_exit():
    first, second = TokenUsage(), TokenUsage()
    with first.track():
        with second.track():
            observe_usage(httpx.Response(429))
        observe_usage(httpx.Response(200, json={"usage": {"prompt_tokens": 8, "completion_tokens": 2}}))
    assert first.snapshot()["totals"]["total"] == 10
    assert first.snapshot()["totals"]["limited"] == 0
    assert second.snapshot()["totals"]["limited"] == 1
