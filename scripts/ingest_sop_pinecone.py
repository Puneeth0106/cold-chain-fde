"""Explicit SOP ingestion entry point. Importing this module performs no I/O."""

import os
from pathlib import Path

from scripts.index_lifecycle import ensure_index
from scripts.ingestion_state import synchronize

def parse_and_chunk_document(doc_path: Path):
    from langchain_core.documents import Document
    from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

    ext = doc_path.suffix.lower()
    raw_chunks: list[Document] = []
    text_splitter = RecursiveCharacterTextSplitter(chunk_size=600, chunk_overlap=60)

    if ext == ".md":
        headers_to_split_on = [("#", "Header_1"), ("##", "Header_2"), ("###", "Header_3")]
        md_splitter = MarkdownHeaderTextSplitter(headers_to_split_on=headers_to_split_on)
        raw_text = doc_path.read_text(encoding="utf-8")
        header_docs = md_splitter.split_text(raw_text)
        raw_chunks = text_splitter.split_documents(header_docs)

    elif ext == ".txt":
        raw_text = doc_path.read_text(encoding="utf-8")
        raw_docs = [Document(page_content=raw_text)]
        raw_chunks = text_splitter.split_documents(raw_docs)

    elif ext == ".pdf":
        import pypdf
        pdf_docs = []
        try:
            with open(doc_path, "rb") as f:
                reader = pypdf.PdfReader(f)
                for page_num, page in enumerate(reader.pages):
                    page_text = page.extract_text()
                    if page_text and page_text.strip():
                        pdf_docs.append(Document(page_content=page_text, metadata={"page_number": page_num + 1}))
            raw_chunks = text_splitter.split_documents(pdf_docs)
        except Exception as e:
            print(f"  ❌ Error parsing PDF {doc_path.name}: {e}")
            return []

    elif ext in [".csv", ".xlsx"]:
        import pandas as pd
        try:
            df = pd.read_csv(doc_path) if ext == ".csv" else pd.read_excel(doc_path)
        except Exception as e:
            print(f"  ❌ Error reading table: {e}")
            return []

        for idx, row in df.iterrows():
            row_dict = row.to_dict()
            row_items = [
                f"{str(col)}: {str(val)}"
                for col, val in row_dict.items()
                if pd.notna(val) and str(val).strip() != ""
            ]

            if row_items:
                row_text = " | ".join(row_items)
                doc_item = Document(page_content=row_text, metadata={"row_index": int(idx)})
                raw_chunks.append(doc_item)

    # sanity check
    valid_chunks = []
    for chunk in raw_chunks:
        clean_text = chunk.page_content.strip()
        if clean_text:
            chunk.page_content = clean_text
            valid_chunks.append(chunk)

    return valid_chunks


def main():
    from dotenv import load_dotenv
    from pinecone import Pinecone, ServerlessSpec
    from langchain_pinecone import PineconeVectorStore

    project_root = Path(__file__).resolve().parent.parent
    load_dotenv(project_root / ".env")
    api_key = os.getenv("PINECONE_API_KEY")
    if not api_key:
        raise ValueError("Missing PINECONE_API_KEY")
    mode = os.getenv("Embeddings_model", "LOCAL").strip().upper()
    if mode not in {"LOCAL", "OPENAI"}:
        raise ValueError("Embeddings_model must be LOCAL or OPENAI")
    index_name = "fde-sop-index-openai" if mode == "OPENAI" else "fde-sop-index-local"
    dimension = 1536 if mode == "OPENAI" else 1024
    pc = Pinecone(api_key=api_key, timeout=10)
    ensure_index(pc, index_name, dimension,
                 spec=ServerlessSpec(cloud="aws", region="us-east-1"))
    # Create models and data clients only after compatibility and readiness pass.
    if mode == "OPENAI":
        from langchain_openai import OpenAIEmbeddings
        embeddings = OpenAIEmbeddings(model="text-embedding-ada-002")
    else:
        from langchain_huggingface import HuggingFaceEmbeddings
        embeddings = HuggingFaceEmbeddings(
            model_name=os.getenv("Local_Embedding_Model", "BAAI/bge-m3").strip(),
            model_kwargs={"device": "cpu"})
    index_client = pc.Index(index_name)
    vector_store = PineconeVectorStore(index_name=index_name, embedding=embeddings)
    report = synchronize(
        project_root / "data" / "policy",
        project_root / "data" / "cache" / "ingestion_hash_cache.json",
        scope={"index": index_name, "namespace": "", "embedding":
               "openai:text-embedding-ada-002" if mode == "OPENAI" else
               os.getenv("Local_Embedding_Model", "BAAI/bge-m3").strip()},
        index=index_client, store=vector_store, parser=parse_and_chunk_document,
    )
    print(f"SOP ingestion complete: {report}")

if __name__ == "__main__":
    main()
