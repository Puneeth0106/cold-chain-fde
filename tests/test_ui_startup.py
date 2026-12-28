"""Run the actual app without connecting to providers or SQL Server."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "src" / "ui.py"


class StartupTests(unittest.TestCase):
    def check_setup_gate(self, values, expected):
        # A sentinel proves startup does not import the provider-backed graph.
        with patch.dict(os.environ, values), patch.dict(sys.modules, {"src.orchestrator": None}):
            app = AppTest.from_file(str(APP)).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.error), 1)
        self.assertIn(expected, app.error[0].value)
        self.assertIn(".env.example", app.info[0].value)
        self.assertFalse(app.chat_input)

    def test_no_credentials_displays_setup_before_importing_providers(self):
        self.check_setup_gate({"PINECONE_API_KEY": "", "SQL_AGENT_PASSWORD": ""}, "PINECONE_API_KEY, SQL_AGENT_PASSWORD")

    def test_missing_sql_password_does_not_initialize_the_graph(self):
        self.check_setup_gate({"PINECONE_API_KEY": "synthetic-test-only", "SQL_AGENT_PASSWORD": ""}, "SQL_AGENT_PASSWORD")

    def test_whitespace_credentials_are_missing(self):
        self.check_setup_gate({"PINECONE_API_KEY": "  ", "SQL_AGENT_PASSWORD": "  "}, "PINECONE_API_KEY, SQL_AGENT_PASSWORD")
