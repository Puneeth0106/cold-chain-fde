import tempfile
import unittest
from pathlib import Path

from scripts.ingest_sop_pinecone import parse_and_chunk_document


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_markdown_retains_section_metadata(self):
        path = self.root / 'policy.md'
        path.write_text('# Handling\n\n## Cold cargo\n\nKeep the test cargo within its configured range.\n')
        docs = parse_and_chunk_document(path)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0].metadata['Header_2'], 'Cold cargo')
        self.assertIn('configured range', docs[0].page_content)

    def test_text_is_split_into_bounded_nonblank_chunks(self):
        path = self.root / 'policy.txt'
        path.write_text('Synthetic handling instructions. ' * 100)
        docs = parse_and_chunk_document(path)
        self.assertGreater(len(docs), 1)
        self.assertTrue(all(0 < len(doc.page_content) <= 600 for doc in docs))

    def test_blank_and_unsupported_documents_have_no_chunks(self):
        for name in ['empty.txt', 'unknown.bin']:
            path = self.root / name
            path.write_text('   ')
            self.assertEqual(parse_and_chunk_document(path), [])

    def test_csv_keeps_valid_cells_and_ignores_missing_values(self):
        path = self.root / 'fixture.csv'
        path.write_text('item,limit,comment\nbox,7,\ncrate,4,test\n')
        docs = parse_and_chunk_document(path)
        self.assertEqual(len(docs), 2)
        self.assertEqual(docs[0].metadata['row_index'], 0)
        self.assertEqual(docs[0].page_content, 'item: box | limit: 7')
        self.assertIn('comment: test', docs[1].page_content)

    def test_pdf_extracts_real_text_and_page_metadata(self):
        from pypdf import PdfWriter
        from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 72 720 Td (Synthetic cargo handling fixture.) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        path = self.root / "fixture.pdf"
        with path.open("wb") as output:
            writer.write(output)
        docs = parse_and_chunk_document(path)
        self.assertEqual(len(docs), 1)
        self.assertIn("Synthetic cargo handling fixture.", docs[0].page_content)
        self.assertEqual(docs[0].metadata["page_number"], 1)

    def test_excel_uses_real_reader(self):
        import pandas as pd
        path = self.root / 'fixture.xlsx'
        pd.DataFrame({'item':['box'], 'limit':[7]}).to_excel(path, index=False)
        docs = parse_and_chunk_document(path)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0].page_content, 'item: box | limit: 7')


if __name__ == '__main__':
    unittest.main()
