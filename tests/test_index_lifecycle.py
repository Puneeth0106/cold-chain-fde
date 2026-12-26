import importlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts.index_lifecycle import ensure_index


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.waits = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


class IndexLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.list_indexes.return_value.names.return_value = ['sop']
        self.client.describe_index.return_value = self.description()
        self.timer = FakeClock()

    def description(self, *, dimension=1024, metric='cosine', ready=True):
        return SimpleNamespace(dimension=dimension, metric=metric,
                               status=SimpleNamespace(ready=ready))

    def run_setup(self, **kwargs):
        return ensure_index(self.client, 'sop', 1024, spec='spec',
                            clock=self.timer.clock, sleep=self.timer.sleep, **kwargs)

    def tearDown(self):
        self.client.delete_index.assert_not_called()
        self.client.Index.assert_not_called()

    def test_existing_ready_index_is_preserved(self):
        self.run_setup()
        self.client.create_index.assert_not_called()
        self.assertEqual(self.timer.waits, [])

    def test_mismatched_dimension_fails_without_replacement(self):
        self.client.describe_index.return_value = self.description(dimension=1536)
        with self.assertRaisesRegex(ValueError, 'dimension'):
            self.run_setup()
        self.client.create_index.assert_not_called()

    def test_wrong_metric_fails(self):
        self.client.describe_index.return_value = self.description(metric='dotproduct')
        with self.assertRaisesRegex(ValueError, 'cosine'):
            self.run_setup()

    def test_absent_index_created_once_then_waited_for(self):
        self.client.list_indexes.return_value.names.return_value = []
        self.client.describe_index.side_effect = [self.description(ready=False), self.description()]
        self.run_setup()
        self.client.create_index.assert_called_once_with(name='sop', dimension=1024, metric='cosine', spec='spec')
        self.assertEqual(self.timer.waits, [1.0])

    def test_polling_timeout_is_bounded(self):
        self.client.describe_index.return_value = self.description(ready=False)
        with self.assertRaises(TimeoutError):
            self.run_setup(timeout=2.5)
        self.assertEqual(self.timer.waits, [1.0, 1.0, 0.5])
        self.assertEqual(self.client.describe_index.call_count, 3)

    def test_dict_sdk_response_supported(self):
        self.client.describe_index.return_value = {'dimension':1024, 'metric':'cosine', 'status':{'ready':True}}
        self.run_setup()

    def test_truthy_ready_values_are_not_readiness(self):
        self.client.describe_index.return_value = self.description(ready='false')
        with self.assertRaises(TimeoutError):
            self.run_setup(timeout=1)

    def test_missing_metadata_fails_closed(self):
        for data in [{}, {'dimension':1024}, {'dimension':'1024'}, {'dimension':1024.0}]:
            with self.subTest(data=data):
                self.client.describe_index.return_value = data
                with self.assertRaises(ValueError):
                    self.run_setup()

    def test_invalid_limits_rejected_before_network(self):
        for name in ['timeout', 'poll_interval']:
            for value in [0, -1, float('nan'), float('inf'), True, '1']:
                with self.subTest(name=name,value=value):
                    with self.assertRaises(ValueError):
                        self.run_setup(**{name:value})
        self.client.list_indexes.assert_not_called()

    def test_invalid_names_dimensions_rejected_before_network(self):
        for name, dimension in [('',1024),('  ',1024),('sop',0),('sop',True),('sop',1.5)]:
            with self.assertRaises(ValueError):
                ensure_index(self.client,name,dimension,spec='spec')
        self.client.list_indexes.assert_not_called()

    def test_provider_errors_propagate_without_replacement(self):
        for method in ['list_indexes','describe_index','create_index']:
            with self.subTest(method=method):
                client=Mock()
                client.list_indexes.return_value.names.return_value=[]
                getattr(client,method).side_effect=RuntimeError('unavailable')
                with self.assertRaisesRegex(RuntimeError,'unavailable'):
                    ensure_index(client,'sop',1024,spec='spec')
                client.delete_index.assert_not_called()

    def test_slow_describe_cannot_report_success_after_deadline(self):
        def describe(_):
            self.timer.now = 5
            return self.description()
        self.client.describe_index.side_effect=describe
        with self.assertRaises(TimeoutError):
            self.run_setup(timeout=2)


class ImportAndStartupTests(unittest.TestCase):
    def test_ingestion_import_requires_no_providers_or_filesystem_writes(self):
        sys.modules.pop('scripts.ingest_sop_pinecone', None)
        with patch.dict(sys.modules, {name:None for name in ['pinecone','pandas','pypdf','dotenv','langchain_pinecone','langchain_openai','langchain_huggingface']}):
            with patch('pathlib.Path.mkdir', side_effect=AssertionError('unexpected mkdir')):
                module=importlib.import_module('scripts.ingest_sop_pinecone')
        self.assertTrue(callable(module.main))

    def test_failed_provisioning_never_loads_models_or_creates_cache(self):
        module=importlib.import_module('scripts.ingest_sop_pinecone')
        pinecone=Mock()
        store=Mock()
        with patch.dict(sys.modules, {'dotenv':Mock(),'pinecone':pinecone,'langchain_pinecone':store,
                                     'langchain_openai':None,'langchain_huggingface':None}):
            with patch.dict('os.environ',{'PINECONE_API_KEY':'offline-placeholder','Embeddings_model':'OPENAI'}):
                with patch.object(module,'ensure_index',side_effect=ValueError('incompatible')):
                    with patch('pathlib.Path.mkdir',side_effect=AssertionError('unexpected cache')):
                        with self.assertRaisesRegex(ValueError,'incompatible'):
                            module.main()
        pinecone.Pinecone.assert_called_once_with(api_key='offline-placeholder',timeout=10)
        pinecone.Pinecone.return_value.Index.assert_not_called()
        store.PineconeVectorStore.assert_not_called()

    def test_successful_startup_connects_journal_to_same_target(self):
        module = importlib.import_module('scripts.ingest_sop_pinecone')
        pinecone, vector_store, openai = Mock(), Mock(), Mock()
        with patch.dict(sys.modules, {'dotenv': Mock(), 'pinecone': pinecone,
                                      'langchain_pinecone': vector_store,
                                      'langchain_openai': openai}):
            with patch.dict('os.environ', {'PINECONE_API_KEY': 'offline-placeholder',
                                          'Embeddings_model': 'OPENAI'}):
                with patch.object(module, 'ensure_index'):
                    with patch.object(module, 'synchronize', return_value={'updated': 1}) as sync:
                        module.main()
        openai.OpenAIEmbeddings.assert_called_once_with(model='text-embedding-ada-002')
        kwargs = sync.call_args.kwargs
        self.assertEqual(kwargs['scope'], {'index': 'fde-sop-index-openai',
                                          'namespace': '',
                                          'embedding': 'openai:text-embedding-ada-002'})
        self.assertIs(kwargs['index'], pinecone.Pinecone.return_value.Index.return_value)
        self.assertIs(kwargs['store'], vector_store.PineconeVectorStore.return_value)
        self.assertIs(kwargs['parser'], module.parse_and_chunk_document)

    def test_ingestion_failure_propagates_out_of_cli_main(self):
        module = importlib.import_module('scripts.ingest_sop_pinecone')
        from scripts.ingestion_state import IngestionFailed
        with patch.dict(sys.modules, {'dotenv': Mock(), 'pinecone': Mock(),
                                      'langchain_pinecone': Mock(), 'langchain_openai': Mock()}):
            with patch.dict('os.environ', {'PINECONE_API_KEY': 'offline-placeholder',
                                          'Embeddings_model': 'OPENAI'}):
                with patch.object(module, 'ensure_index'):
                    with patch.object(module, 'synchronize', side_effect=IngestionFailed({'test.txt': 'ValueError'})):
                        with self.assertRaises(IngestionFailed):
                            module.main()


if __name__ == '__main__':
    unittest.main()
