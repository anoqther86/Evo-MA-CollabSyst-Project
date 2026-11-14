# Client retries

- Retrying: The client retries idempotent GET requests at most 2 times after a transient network failure.
- Exclusion: POST requests are never retried automatically; authentication errors are not retried.

Source: https://reference.example.org/v3/retries
