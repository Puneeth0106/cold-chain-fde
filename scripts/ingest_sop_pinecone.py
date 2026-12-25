"""Explicit SOP ingestion entry point. Importing this module performs no I/O."""

import hashlib
import json
import os
from pathlib import Path

from scripts.index_lifecycle import ensure_index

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
        embeddings = OpenAIEmbeddings()
    else:
        from langchain_huggingface import HuggingFaceEmbeddings
        embeddings = HuggingFaceEmbeddings(
            model_name=os.getenv("Local_Embedding_Model", "BAAI/bge-m3").strip(),
            model_kwargs={"device": "cpu"})
    index_client = pc.Index(index_name)
    vector_store = PineconeVectorStore(index_name=index_name, embedding=embeddings)
    cache_dir = project_root / "data" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    HASH_CACHE_FILE = cache_dir / "ingestion_hash_cache.json"
    hash_cache = {}
    if HASH_CACHE_FILE.exists():
        try:
            hash_cache = json.loads(HASH_CACHE_FILE.read_text())
        except (ValueError, OSError):
            hash_cache = {}

    policy_dir = project_root / "data" / "policy"
    target_patterns = ["*.md", "*.txt", "*.pdf", "*.csv", "*.xlsx"]
    current_files = {}
    for pattern in target_patterns:
        for file_path in policy_dir.glob(pattern):
            current_files[file_path.name] = file_path

    print(f"Found {len(current_files)} policy file(s) in {policy_dir}...")

    updated_cache = {}
    cache_modified = False

    cached_filenames = set(hash_cache.keys())
    current_filenames = set(current_files.keys())
    deleted_files = cached_filenames - current_filenames

    for deleted_file in deleted_files:
        print(f"🗑️ Detected deleted file: {deleted_file}. Purging from Pinecone...")
        try:
            index_client.delete(filter={"source_file": {"$eq": deleted_file}})
            cache_modified = True
        except Exception as e:
            print(f"  ❌ Failed to purge {deleted_file}: {e}")

    for file_name, file_path in current_files.items():
        file_bytes = file_path.read_bytes()
        file_hash = hashlib.md5(file_bytes).hexdigest()
        updated_cache[file_name] = file_hash

        if hash_cache.get(file_name) == file_hash:
            print(f"✨ Skipped (Unchanged): {file_name}")
            continue

        print(f"🔄 Processing updates: {file_name}...")
        cache_modified = True

        try:
            try:
                index_client.delete(filter={"source_file": {"$eq": file_name}})
            except Exception:
                pass

            chunks = parse_and_chunk_document(file_path)
            if not chunks:
                print(f"  ⚠️ No valid text chunks extracted from {file_name}.")
                continue

            explicit_ids = []
            for idx, chunk in enumerate(chunks):
                chunk.metadata["source_file"] = file_name
                chunk.metadata["file_format"] = file_path.suffix.replace(".", "").upper()
                chunk.metadata["document_type"] = "Compliance Asset"
                explicit_ids.append(f"{file_name}-chunk-{idx}")

            batch_size = 100
            total_chunks = len(chunks)
            print(f"  📤 Upserting {total_chunks} chunk(s) in batches of {batch_size}...")

            for i in range(0, total_chunks, batch_size):
                batch_docs = chunks[i : i + batch_size]
                batch_ids = explicit_ids[i : i + batch_size]
                vector_store.add_documents(documents=batch_docs, ids=batch_ids)

        except Exception as e:
            print(f"❌ Error during ingestion of {file_name}: {e}")
            updated_cache.pop(file_name, None)

    # ==========================================
    # 6. SYNC HASH CACHE
    # ==========================================
    if cache_modified:
        with open(HASH_CACHE_FILE, "w") as f:
            json.dump(updated_cache, f, indent=4)
        print("✅ Ingestion & cache update complete.")
    else:
        print("🌴 Index is already up-to-date.")

if __name__ == "__main__":
    main()
