"""Local single-writer journal for retryable SOP vector updates.

The journal records every intended vector ID before the first remote mutation.
It is not a distributed transaction or a lock for other machines.
"""

import fcntl
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

SUPPORTED = {'.md', '.txt', '.pdf', '.csv', '.xlsx'}


class IngestionFailed(RuntimeError):
    def __init__(self, failures):
        self.failures = failures
        super().__init__('SOP ingestion failed for: ' + ', '.join(sorted(failures)))


@contextmanager
def journal_lock(cache_path):
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock file in place: unlinking it can permit two different locks.
    with cache_path.with_suffix('.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('Another local ingestion writer holds this cache lock') from error
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def save_state(path, state):
    """Replace a complete journal; leave the previous file on write failure."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False,
                                         encoding='utf-8') as handle:
            temporary = Path(handle.name)
            json.dump(state, handle, indent=2, sort_keys=True)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_state(path, scope):
    if not path.exists():
        return {'version': 1, 'scope': scope, 'files': {}}
    try:
        state = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError) as error:
        raise ValueError('Unreadable ingestion journal; restore it before ingestion') from error
    if (not isinstance(state, dict) or state.get('version') != 1
            or state.get('scope') != scope or not isinstance(state.get('files'), dict)):
        raise ValueError('Legacy or incompatible ingestion journal; use a reviewed migration')
    for name, entry in state['files'].items():
        if (not isinstance(name, str) or Path(name).name != name or name in {'.', '..'}
                or not isinstance(entry, dict)
                or not isinstance(entry.get('sha256'), (str, type(None)))
                or any(not isinstance(entry.get(key), list)
                       or any(not isinstance(item, str) or not item for item in entry[key])
                       for key in ('ids', 'pending_ids'))):
            raise ValueError('Malformed ingestion journal entry')
    return state


def delete_ids(index, ids):
    for start in range(0, len(ids), 100):
        index.delete(ids=ids[start:start + 100])


def synchronize(policy_dir, cache_path, *, scope, index, store, parser):
    """Synchronize one explicitly managed default namespace using exact IDs.

    Old committed vectors remain until all new batches have succeeded. Partial
    upserts can be visible; journaled IDs let a later retry remove stale work.
    """
    policy_dir, cache_path = Path(policy_dir), Path(cache_path)
    if not policy_dir.is_dir():
        raise ValueError('Policy directory must exist; absence is not a deletion request')
    with journal_lock(cache_path):
        state = load_state(cache_path, scope)
        current = {p.name: p for p in sorted(policy_dir.iterdir())
                   if p.is_file() and p.suffix.lower() in SUPPORTED}
        failures = {}
        counts = {'updated': 0, 'deleted': 0, 'skipped': 0}
        for name in sorted(set(state['files']) - set(current)):
            entry = state['files'][name]
            try:
                delete_ids(index, sorted(set(entry['ids'] + entry['pending_ids'])))
                del state['files'][name]
                save_state(cache_path, state)
                counts['deleted'] += 1
            except Exception as error:
                # Stop if local persistence failed; never continue from an
                # in-memory state that diverges from the durable journal.
                if name not in state['files']:
                    raise
                failures[name] = type(error).__name__

        for name, path in current.items():
            previous = state['files'].get(name, {'sha256': None, 'ids': [], 'pending_ids': []})
            try:
                content = path.read_bytes()
                digest = hashlib.sha256(content).hexdigest()
                if previous['sha256'] == digest and not previous['pending_ids']:
                    counts['skipped'] += 1
                    continue
                # Parse the exact bytes that were hashed, preserving the suffix.
                with tempfile.TemporaryDirectory(prefix='sop-parse-') as directory:
                    snapshot = Path(directory) / name
                    snapshot.write_bytes(content)
                    chunks = parser(snapshot)
                if not chunks or any(not chunk.page_content.strip() for chunk in chunks):
                    raise ValueError('No valid policy chunks; previous vectors preserved')
                source_id = hashlib.sha256(name.encode('utf-8')).hexdigest()
                ids = [f'sop-{source_id}-{digest}-{i}' for i in range(len(chunks))]
                for chunk in chunks:
                    chunk.metadata.update(source_file=name,
                                          file_format=path.suffix[1:].upper(),
                                          document_type='Compliance Asset')
            except Exception as error:
                failures[name] = type(error).__name__
                continue

            pending = sorted(set(previous['pending_ids'] + ids))
            state['files'][name] = {**previous, 'pending_ids': pending}
            # Do not touch the remote index unless recovery IDs are durable.
            save_state(cache_path, state)
            try:
                for start in range(0, len(chunks), 100):
                    store.add_documents(documents=chunks[start:start + 100],
                                        ids=ids[start:start + 100])
                stale = sorted(set(previous['ids'] + pending) - set(ids))
                delete_ids(index, stale)
            except Exception as error:
                failures[name] = type(error).__name__
                continue
            state['files'][name] = {'sha256': digest, 'ids': ids, 'pending_ids': []}
            save_state(cache_path, state)
            counts['updated'] += 1
        if failures:
            raise IngestionFailed(failures)
        return counts
