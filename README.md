# AI Code & Runtime Verifier

I built this tool to quickly catch bugs, security issues, and runtime crashes in Python files or small `.zip` projects before shipping code. Instead of just asking an LLM to read the code, it combines static checks (`ast` and `bandit`), LLM-generated `pytest` tests, and an actual sandboxed test run in one place.

**Live App:** https://ai-code-reviewer-wy2y2ennj5jztmbwex7apb.streamlit.app/

## What It Does
- **Checks `.py` files and `.zip` projects:** Parses syntax with Python's `ast` module and scans for common security issues (like hardcoded secrets or unsafe calls) using `bandit`.
- **Generates and runs unit tests:** Uses Groq to flag logic bugs and write a `pytest` suite, then runs those tests automatically.
- **Runs the entry point safely:** Executes `main.py` or `app.py` with a 10-second timeout and stripped environment variables so API keys aren't exposed to uploaded code.
- **Handles incomplete uploads:** If you upload a single `.py` file that imports a missing local module, it detects that and skips broken runtime/test steps instead of throwing false errors.
- **Protects against bad archives:** Blocks Zip-Slip path traversals, symlinks, and oversized zip extractions.
- **Tracks session history:** Saves each run in a local SQLite database scoped to the current browser session.
- **Upload & archive limits:** Accepts `.py` or `.zip` uploads up to **25 MB** (with `.zip` projects capped at **50 files** and **10 MB** extracted) and blocks unsafe paths or symlinks.

## How It Works
1. Upload a `.py` file or `.zip` project (or click **Try Sample Project** in the UI).
2. The app validates the archive and extracts it into a temporary workspace.
3. `ast` and `bandit` run static syntax and security checks.
4. Groq reviews the code and generates `pytest` cases (if the API limit is hit, the app still completes static and runtime checks).
5. `pytest` and the project's entry file run inside a restricted subprocess, and the report is saved to SQLite.

## Project Files
- `app.py` — Streamlit interface, plain-English error summaries, and session history viewer
- `verifier.py` — Archive validation, static/security checks, Groq integration, and subprocess execution
- `db.py` — SQLite setup and session-filtered run history queries
- `make_sample_zip.py` — Script to generate a sample buggy `.zip` project for testing
- `requirements.txt` — Python dependencies

## Running Locally

```bash
git clone [https://github.com/Abhishek15029/AI-Code-Reviewer.git](https://github.com/Abhishek15029/AI-Code-Reviewer.git)
cd AI-Code-Reviewer
python -m venv venv
venv\Scripts\activate  # On macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
