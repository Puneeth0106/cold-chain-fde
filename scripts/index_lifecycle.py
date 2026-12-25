"""Non-destructive Pinecone provisioning with a bounded readiness wait."""

import math
import time
from collections.abc import Mapping


def _field(value, name):
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def ensure_index(client, name, dimension, *, spec, timeout=60.0, poll_interval=1.0,
                 clock=time.monotonic, sleep=time.sleep):
    """Create only absent indexes; fail closed on incompatible or unready ones.

    SDK requests need their own transport timeout. This deadline bounds polling,
    not the duration of a single network call. Never delete an existing index.
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError('An index name is required')
    if isinstance(dimension, bool) or not isinstance(dimension, int) or dimension <= 0:
        raise ValueError('Index dimension must be a positive integer')
    for value in (timeout, poll_interval):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('Polling limits must be finite positive numbers')

    deadline = clock() + timeout
    if name not in client.list_indexes().names():
        client.create_index(name=name, dimension=dimension, metric='cosine', spec=spec)
    while True:
        if clock() >= deadline:
            raise TimeoutError('Pinecone index was not ready before the polling deadline')
        description = client.describe_index(name)
        actual_dimension = _field(description, 'dimension')
        if type(actual_dimension) is not int or actual_dimension != dimension:
            raise ValueError('Existing index has an incompatible dimension; choose another index or migrate it explicitly')
        if _field(description, 'metric') != 'cosine':
            raise ValueError('Existing index must use cosine similarity; choose another index')
        if _field(_field(description, 'status'), 'ready') is True:
            if clock() >= deadline:
                raise TimeoutError('Pinecone index was not ready before the polling deadline')
            return description
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError('Pinecone index was not ready before the polling deadline')
        sleep(min(poll_interval, remaining))
