# Cold-Chain Logistics AI Assistant

## 1. Overview

The application combines shipment telemetry, cold-chain operating procedures, and current weather to answer dispatcher questions.

### Components

- **SQLite:** shipment telemetry and audit data
- **ChromaDB:** semantic search over the incident SOP
- **LangGraph and Gemini:** agent workflow and language model
- **Open-Meteo:** current weather information
- **Streamlit:** web interface

## 2. Prerequisites

Install:

- Python 3.12
- Git
- VS Code (optional)
- A Gemini API key for agent features

## 3. Clone and configure the project

In PowerShell:

```powershell
git clone https://github.com/SohelMallick/cold-chain-logistics-ai-agent.git
Set-Location cold-chain-logistics-ai-agent
```

Create and activate a virtual environment, then install dependencies:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip check
```

Create the required data and source directories:

```powershell
New-Item -ItemType Directory -Force data\raw, data\source, data\policy, scripts, src\prompts, .streamlit | Out-Null
```

## 4. Configure environment variables

The repository includes `.env.example` with the following keys:

```text
GOOGLE_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
SQLITE_DB_PATH=data/legacy.db
AUDIT_DB_PATH=data/audit.db
CHROMA_DIR=data/chroma_db
SOP_COLLECTION=fde_sop_index_local
SOP_TOP_K=3
ADMIN_USER=admin
ADMIN_PASSWORD=
EVAL_SLEEP_SECONDS=8
```

Create a local `.env` from the template if one does not already exist:

```powershell
Copy-Item .env.example .env
```

Set the Gemini API key and a strong admin password in `.env`. Never commit `.env` or publish its values. Add the same required values to the hosting provider's secrets settings when deploying.

## 5. Prepare the shipment dataset

1. Download the logistics dataset from [Kaggle](https://www.kaggle.com/datasets/datasetengineer/logistics-and-supply-chain-dataset).
2. Review the dataset's terms before using or redistributing it.
3. Save the CSV as:

   ```text
   data/raw/dynamic_supply_chain_logistics_dataset.csv
   ```

4. Record the dataset name, source URL, and local filename in `data/source/data.txt`.

## 6. Build the SQLite telemetry database

Create `scripts/ingest_legacy_data.py` to:

1. Read the CSV from `data/raw/`.
2. Normalize column names and map telemetry fields to the database column names.
3. Add a record identifier and ingestion flag.
4. Write the records to `data/legacy.db` in the `TBL_SC_FLEET_HIST_RAW` table.
5. Create an index on the timestamp column.

Run the ingestion script from the repository root:

```powershell
python scripts/ingest_legacy_data.py
```

Verify that the database and table were created:

```powershell
python -c "import sqlite3; c=sqlite3.connect('data/legacy.db'); print(c.execute('SELECT COUNT(*), MIN(TS_UTC), MAX(TS_UTC) FROM TBL_SC_FLEET_HIST_RAW').fetchone())"
```

## 7. Ingest and search SOP documents

The document retrieval pipeline indexes operational reference material, such as the cold-chain incident SOP, so the assistant can retrieve relevant passages for a question. It is separate from the shipment CSV pipeline: shipment records belong in SQLite; policies and reference documents belong in `data/policy/`.

### 7.1 Prepare source documents

1. Put the SOP at `data/policy/Cold_Chain_Incident_SOP_v2.md`.
2. Organize Markdown with meaningful `#`, `##`, and `###` headings. The headings are used to preserve section context in retrieved chunks.
3. The ingestion script scans `POLICY_DIR` (default: `data/policy/`) recursively for `.md`, `.txt`, `.pdf`, `.csv`, and `.xlsx` files.
4. Text and PDF files should contain extractable text. Scanned PDFs require OCR before ingestion; this pipeline does not perform OCR.
5. Keep the main logistics CSV under `data/raw/` and load it with the SQLite ingestion script rather than treating telemetry rows as SOP documents.

### 7.2 Configure the ChromaDB collection

`src/sop_store.py` provides `get_sop_collection()` for every part of the application that needs the SOP index.

1. Import `src.sqlite_compat` before ChromaDB. If `pysqlite3-binary` is installed, this module makes ChromaDB use it; otherwise Python's built-in `sqlite3` is used.
2. Read `CHROMA_DIR` and `SOP_COLLECTION` from `src.config`. Defaults are `data/chroma_db/` and `fde_sop_index_local`.
3. Create the storage directory if missing and open a `chromadb.PersistentClient` at that path.
4. Get or create the configured collection and attach `DefaultEmbeddingFunction`.
5. Cache the collection object for the current Python process so app reruns can reuse it.

The default embedding function uses Chroma's local `all-MiniLM-L6-v2` ONNX model. It may download the model on first use. No embedding API key is required. Creating the collection configures embedding; document embeddings are generated when the ingestion script upserts text.

### 7.3 Split documents into chunks

`scripts/ingest_sop_chroma.py` parses supported file types and converts them into chunks:

| File type | Parsing and chunking |
|---|---|
| Markdown (`.md`) | Split at `#`, `##`, and `###` headings, then recursively split long sections. Headers are kept in the text and stored as metadata. |
| Plain text (`.txt`) | Recursively split the text. |
| PDF (`.pdf`) | Extract text page by page, then split each page separately. The page number is stored as metadata. |
| CSV and Excel (`.csv`, `.xlsx`) | Convert each row into `column: value` text, then split if needed. The row number is stored as metadata. |

The recursive text splitter targets chunks of 600 characters with 60 characters of overlap. These are character counts, not token counts. It prefers natural text separators such as paragraph breaks and lines, then splits smaller if necessary. Overlap repeats a small amount of text between adjacent chunks to retain context at boundaries.

For example, a Markdown SOP is first divided into heading sections. A short section may become one chunk; a long section may become several overlapping chunks. A chunk keeps its heading, allowing a retrieved passage to retain information about which SOP section it came from.

### 7.4 Track chunks and metadata

For each chunk, the ingestion script:

1. Creates a stable ID from the relative filename and chunk number, such as `Cold_Chain_Incident_SOP_v2.md::chunk-0`.
2. Stores the chunk text and scalar metadata, including `source_file`, `format`, `doc_type`, and `chunk_index`. Heading, page, or row metadata is retained where available.
3. Calls `collection.upsert(...)` in batches of 100. Because the collection has an embedding function, ChromaDB creates and stores each text embedding along with its document and metadata.

The embedding model is not trained on the SOP. It converts each text chunk into a numeric vector; ChromaDB later compares a question vector with the stored chunk vectors to find semantically similar text.

### 7.5 Run and verify ingestion

Run the command from the repository root:

```powershell
python scripts/ingest_sop_chroma.py
```

Check the output for the number of supported files found, the number of chunks indexed, and the total collection size. The script also runs a sample query about temperature rules and prints matching document sections. Confirm that the returned text and metadata refer to the expected SOP.

For a separate retrieval check:

```powershell
python -c "from src.sop_store import get_sop_collection; c=get_sop_collection(); r=c.query(query_texts=['What are the temperature rules for fresh perishables?'], n_results=2); print(r['documents'][0]); print(r['metadatas'][0])"
```

`query_texts` is embedded with the same collection embedding function before ChromaDB searches. The returned chunks are context for the LLM; retrieval alone does not generate an answer or guarantee the answer is correct.

### 7.6 Update and maintain the index

The ingestion script calculates a SHA-256 hash for each supported file and records hashes in `data/cache/ingestion_hash_cache.json`.

- **Unchanged file:** the hash matches, so the file is skipped.
- **New or changed file:** old chunks for that source file are deleted, the document is parsed and split again, and the new chunks are upserted.
- **Removed file:** chunks with that source filename are deleted from the collection.
- **Empty collection with an existing cache:** the script performs a full rebuild because the saved cache alone does not mean the vector data still exists.

After adding or editing a document, rerun the ingestion command. Inspect messages such as `failed` or `no text extracted`; do not assume indexing succeeded if a file reports an error.

ChromaDB storage (`data/chroma_db/`) and the hash cache (`data/cache/`) are generated data. Keep both out of Git. The source SOP and ingestion code are maintained as project files.

### 7.7 Use retrieved SOP passages in the agent

The SOP-search tool in `src/agent_tools.py` should call `get_sop_collection()`, search with the user's question, and return the most relevant chunks plus their source metadata. `SOP_TOP_K` controls how many results the tool requests when configured.

The agent should use retrieved SOP passages as evidence, preserve source/section information where possible, and say when the SOP does not contain an answer. Exact thresholds and required actions must be checked against the retrieved source text.

## 8. Add database access controls

Create `src/db.py` and `scripts/setup_db_security.py`.

The database layer should:

- Create a limited `VW_ACTIVE_FLEET` view containing the fields the agent needs.
- Open the agent's database connection in read-only mode.
- Use SQLite authorization controls to block writes and access to restricted tables.
- Validate queries before execution.
- Store audit records separately from the telemetry database.
- Prevent updates or deletions of audit records.

Run the setup and security checks:

```powershell
python scripts/setup_db_security.py
```

Confirm that permitted reads work and that writes, restricted tables, and unsafe statements are rejected. Rerun the setup script after rebuilding the telemetry database.

## 9. Implement agent tools

Create `src/agent_tools.py` with tools for:

- Querying the approved telemetry view using read-only SQL.
- Fetching current weather from Open-Meteo.
- Searching the SOP collection in ChromaDB.

Run the tool checks:

```powershell
python src/agent_tools.py
```

Verify successful queries, blocked write attempts, relevant SOP results, and clear handling of weather/network failures.

## 10. Implement the LangGraph agent

1. Create `src/prompts/system_prompt.md` with the agent's role, tool-use rules, SQLite query rules, safety requirements, and response format.
2. Create `src/orchestrator.py` to connect Gemini to the tools using LangGraph.
3. Load `GOOGLE_API_KEY` and `GEMINI_MODEL` from the environment.
4. Apply the system prompt to every agent interaction.
5. Run the terminal agent:

   ```powershell
   python src/orchestrator.py
   ```

Test questions that require telemetry, weather, SOP retrieval, or multiple tools. Verify that write requests are refused and that unsupported facts are not invented.

## 11. Implement the Streamlit interface

1. Create `ui.py` in the repository root.
2. Create `.streamlit/config.toml` with the app's Streamlit server configuration.
3. Run the app:

   ```powershell
   streamlit run ui.py
   ```

4. Verify the dispatch interface, tool-backed responses, and audit page.
5. Verify that the audit page rejects missing or invalid credentials.

## 12. Evaluate the agent

Create `scripts/evaluate_agent.py` to check tool routing and answer requirements. Run it with:

```powershell
python scripts/evaluate_agent.py
```

Review failed cases, update the prompt or tool descriptions as appropriate, and rerun the evaluation. Keep generated evaluation output out of source control.

## 13. Deploy the application

1. Push the completed application code to the GitHub `main` branch.
2. Create an app on Streamlit Community Cloud using the repository.
3. Set the main file to `ui.py` and select Python 3.12.
4. Add deployment secrets in TOML format:

   ```toml
   GOOGLE_API_KEY = "your-gemini-api-key"
   GEMINI_MODEL = "gemini-3.5-flash-lite"
   ADMIN_USER = "admin"
   ADMIN_PASSWORD = "use-a-strong-password"
   ```

5. Deploy and test the public app. Do not commit deployment secrets.

## 14. Git and generated files

Before committing, review the staged files:

```powershell
git status
git add <files-for-this-change>
git commit -m "Describe the change"
git push
```

Keep these files or directories out of Git:

- `.env`
- `.venv/`
- `.streamlit/secrets.toml`
- `data/audit.db`
- `data/chroma_db/`
- `data/cache/`
- `data/eval_results.csv`

Keep `data/legacy.db` available in the repository if the deployed app requires it. Confirm the dataset's terms before publishing the raw CSV.

## 15. Completion checklist

- [ ] Dependencies install and pass `pip check`.
- [ ] Telemetry database is created and verified.
- [ ] SOP ingestion completes and retrieval returns relevant results.
- [ ] Database security checks pass.
- [ ] Telemetry, weather, and SOP tools work.
- [ ] Agent answers sample questions and refuses write requests.
- [ ] Streamlit interface and audit page work locally.
- [ ] Evaluation completes and results are reviewed.
- [ ] Deployment works without exposing secrets.



