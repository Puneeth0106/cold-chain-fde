import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.ingest_sop_pinecone import parse_and_chunk_document
from scripts.ingestion_state import (
    IngestionFailed, journal_lock, load_state, save_state, synchronize,
)


class MemoryIndex:
    """Controlled vector adapter with partial-write failure injection."""
    def __init__(self):
        self.vectors = {}
        self.events = []
        self.add_calls = 0
        self.fail_add = None
        self.fail_delete = False

    def add_documents(self, *, documents, ids):
        self.add_calls += 1
        self.events.append(('add', list(ids)))
        for identifier, document in zip(ids, documents):
            self.vectors[identifier] = document
        if self.add_calls == self.fail_add:
            raise RuntimeError('synthetic failure after remote write')

    def delete(self, *, ids):
        self.events.append(('delete', list(ids)))
        if self.fail_delete:
            raise RuntimeError('synthetic deletion failure')
        for identifier in ids:
            self.vectors.pop(identifier, None)


class SynchronizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.policy = self.root / 'policy'
        self.policy.mkdir()
        self.cache = self.root / 'cache' / 'ingestion.json'
        self.index = MemoryIndex()
        self.scope = {'index': 'offline', 'namespace': '', 'embedding': 'synthetic'}
        self.path = self.policy / 'policy.txt'
        self.path.write_text('Synthetic policy version one.')

    def run_sync(self, **kwargs):
        return synchronize(self.policy, self.cache, scope=self.scope,
                           index=self.index, store=self.index,
                           parser=kwargs.get('parser', parse_and_chunk_document))

    def state(self):
        return json.loads(self.cache.read_text())

    def prime(self):
        self.run_sync()
        self.index.events.clear()
        return set(self.index.vectors)

    def test_first_sync_and_unchanged_skip_use_real_parser(self):
        self.assertEqual(self.run_sync()['updated'], 1)
        document = next(iter(self.index.vectors.values()))
        self.assertEqual(document.metadata['source_file'], 'policy.txt')
        self.assertEqual(document.metadata['file_format'], 'TXT')
        self.index.events.clear()
        self.assertEqual(self.run_sync()['skipped'], 1)
        self.assertEqual(self.index.events, [])

    def test_replacement_upserts_before_deleting_and_removes_old_ids(self):
        old = self.prime()
        self.path.write_text('Synthetic version two. ' * 150)
        self.run_sync()
        self.assertEqual([e[0] for e in self.index.events], ['add', 'delete'])
        self.assertFalse(old & set(self.index.vectors))
        self.assertEqual(set(self.index.vectors), set(self.state()['files']['policy.txt']['ids']))

    def test_empty_parse_preserves_successful_vectors_and_cache(self):
        old = self.prime()
        before = self.cache.read_bytes()
        self.path.write_text('   ')
        with self.assertRaises(IngestionFailed):
            self.run_sync()
        self.assertEqual(set(self.index.vectors), old)
        self.assertEqual(self.cache.read_bytes(), before)
        self.assertEqual(self.index.events, [])

    def test_new_empty_document_is_never_cached_as_success(self):
        self.path.write_text('   ')
        with self.assertRaises(IngestionFailed):
            self.run_sync()
        self.assertFalse(self.cache.exists())
        self.assertFalse(self.index.events)

    def test_parser_failure_preserves_old_vectors(self):
        old = self.prime()
        self.path.write_text('changed')
        with self.assertRaises(IngestionFailed):
            self.run_sync(parser=Mock(side_effect=OSError('parse failure')))
        self.assertEqual(set(self.index.vectors), old)
        self.assertEqual(self.index.events, [])

    def test_partial_batch_failure_preserves_old_and_retries_same_ids(self):
        from langchain_core.documents import Document
        old = self.prime()
        self.path.write_text('new content')
        parser = lambda _: [Document(page_content=f'chunk {i}') for i in range(205)]
        self.index.fail_add = self.index.add_calls + 2
        with self.assertRaises(IngestionFailed):
            self.run_sync(parser=parser)
        self.assertTrue(old <= set(self.index.vectors))
        self.assertEqual([e[0] for e in self.index.events], ['add', 'add'])
        pending = self.state()['files']['policy.txt']['pending_ids']
        self.assertEqual(len(pending), 205)
        self.index.fail_add = None
        self.run_sync(parser=parser)
        self.assertEqual(set(self.index.vectors), set(pending))
        self.assertEqual(self.state()['files']['policy.txt']['pending_ids'], [])

    def test_changed_content_after_failed_upsert_cleans_abandoned_ids(self):
        self.prime()
        self.path.write_text('failed version')
        self.index.fail_add = self.index.add_calls + 1
        with self.assertRaises(IngestionFailed):
            self.run_sync()
        abandoned = set(self.state()['files']['policy.txt']['pending_ids'])
        self.path.write_text('final version')
        self.index.fail_add = None
        self.run_sync()
        self.assertFalse(abandoned & set(self.index.vectors))
        self.assertEqual(len(self.index.vectors), 1)

    def test_revert_to_committed_content_with_pending_work_does_not_skip(self):
        old = self.prime()
        content = self.path.read_text()
        self.path.write_text('failed version')
        self.index.fail_add = self.index.add_calls + 1
        with self.assertRaises(IngestionFailed):
            self.run_sync()
        self.path.write_text(content)
        self.index.fail_add = None
        self.assertEqual(self.run_sync()['updated'], 1)
        self.assertEqual(set(self.index.vectors), old)

    def test_cleanup_failure_keeps_pending_state_and_retries(self):
        old = self.prime()
        old_digest = self.state()['files']['policy.txt']['sha256']
        self.path.write_text('new content')
        self.index.fail_delete = True
        with self.assertRaises(IngestionFailed):
            self.run_sync()
        self.assertEqual(self.state()['files']['policy.txt']['sha256'], old_digest)
        self.assertTrue(old <= set(self.index.vectors))
        self.index.fail_delete = False
        self.run_sync()
        self.assertFalse(old & set(self.index.vectors))
        self.assertEqual(len(self.index.vectors), 1)

    def test_deleted_source_failure_survives_other_success_and_next_retry(self):
        old = self.prime()
        self.path.unlink()
        (self.policy / 'other.TXT').write_text('other source')
        self.index.fail_delete = True
        with self.assertRaises(IngestionFailed):
            self.run_sync()
        self.assertEqual(set(self.state()['files']), {'policy.txt', 'other.TXT'})
        self.index.fail_delete = False
        self.run_sync()
        self.assertFalse(old & set(self.index.vectors))
        self.assertEqual(set(self.state()['files']), {'other.TXT'})

    def test_deleted_source_includes_partial_pending_vectors(self):
        self.prime()
        self.path.write_text('new failed content')
        self.index.fail_add = self.index.add_calls + 1
        with self.assertRaises(IngestionFailed):
            self.run_sync()
        self.path.unlink()
        self.assertEqual(self.run_sync()['deleted'], 1)
        self.assertEqual(self.index.vectors, {})
        self.assertEqual(self.state()['files'], {})

    def test_missing_policy_directory_never_means_delete_all(self):
        self.prime()
        self.path.unlink()
        self.policy.rmdir()
        with self.assertRaisesRegex(ValueError, 'directory'):
            self.run_sync()
        self.assertEqual(self.index.events, [])

    def test_missing_source_during_read_is_retryable(self):
        self.prime()
        original = Path.read_bytes
        def failing_read(path):
            if path == self.path:
                raise FileNotFoundError('synthetic race')
            return original(path)
        with patch.object(Path, 'read_bytes', failing_read):
            with self.assertRaises(IngestionFailed):
                self.run_sync()
        self.assertEqual(self.index.events, [])

    def test_snapshot_parser_sees_hashed_bytes_even_if_original_changes(self):
        initial = self.path.read_text()
        def parser(snapshot):
            self.assertEqual(snapshot.name, self.path.name)
            self.assertEqual(snapshot.read_text(), initial)
            self.path.write_text('changed during parse')
            return parse_and_chunk_document(snapshot)
        self.run_sync(parser=parser)
        self.assertEqual(next(iter(self.index.vectors.values())).page_content, initial)
        self.assertEqual(self.run_sync()['updated'], 1)

    def test_journal_is_durable_before_first_upsert(self):
        original = self.index.add_documents
        def add(**kwargs):
            self.assertEqual(set(kwargs['ids']), set(self.state()['files']['policy.txt']['pending_ids']))
            return original(**kwargs)
        self.index.add_documents = add
        self.run_sync()

    def test_journal_write_failure_prevents_remote_mutations(self):
        with patch('scripts.ingestion_state.save_state', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.run_sync()
        self.assertEqual(self.index.events, [])

    def test_commit_write_failure_can_resume_from_durable_pending_state(self):
        original = save_state
        calls = 0
        def save(path, state):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError('disk full')
            return original(path, state)
        with patch('scripts.ingestion_state.save_state', save):
            with self.assertRaises(OSError):
                self.run_sync()
        self.assertTrue(self.state()['files']['policy.txt']['pending_ids'])
        self.assertEqual(self.run_sync()['updated'], 1)
        self.assertEqual(len(self.index.vectors), 1)

    def test_incompatible_or_legacy_cache_stops_without_network(self):
        self.cache.parent.mkdir()
        for value in [{'policy.txt':'old-md5'}, [], {'version':1,'scope':{},'files':{}}]:
            self.cache.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                self.run_sync()
        self.cache.write_text('{broken')
        with self.assertRaises(ValueError):
            self.run_sync()
        self.assertEqual(self.index.events, [])

    def test_malformed_entry_stops_before_network(self):
        self.cache.parent.mkdir()
        for entry in [None, {}, {'sha256':None,'ids':[123],'pending_ids':[]}]:
            self.cache.write_text(json.dumps({'version':1,'scope':self.scope,'files':{'policy.txt':entry}}))
            with self.assertRaises(ValueError):
                self.run_sync()
        self.assertEqual(self.index.events, [])

    def test_scope_change_is_not_an_unchanged_cache_hit(self):
        self.prime()
        self.scope['embedding'] = 'other-model'
        with self.assertRaisesRegex(ValueError, 'incompatible'):
            self.run_sync()
        self.assertEqual(self.index.events, [])

    def test_second_local_writer_fails_without_network(self):
        with journal_lock(self.cache):
            with self.assertRaisesRegex(RuntimeError, 'writer'):
                self.run_sync()
        self.assertEqual(self.index.events, [])
        self.assertEqual(self.run_sync()['updated'], 1)

    def test_atomic_replace_failure_preserves_previous_journal(self):
        self.prime()
        before = self.cache.read_bytes()
        with patch('scripts.ingestion_state.os.replace', side_effect=OSError('replace failed')):
            with self.assertRaises(OSError):
                save_state(self.cache, {'incomplete': True})
        self.assertEqual(self.cache.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.cache.parent.iterdir()), ['ingestion.json','ingestion.lock'])
        load_state(self.cache, self.scope)


if __name__ == '__main__':
    unittest.main()
