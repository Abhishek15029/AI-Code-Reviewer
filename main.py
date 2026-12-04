import io
import tempfile
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from verifier import verify_uploaded_file

app = FastAPI(
    title="AI-Augmented Code & Runtime Verifier",
    description="Uploads a Python .zip project or .py file, checks code/security, runs pytest, and checks runtime health.",
    version="2.0.0",
)

HTML_UI = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>CodePulse AI — Code & Runtime Verifier</title>
  <style>
    :root {
      --bg: #090d16;
      --surface: #111827;
      --surface-2: #1f2937;
      --border: #374151;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --primary: #3b82f6;
      --primary-hover: #2563eb;
    }
    * { box-sizing: border-box; font-family: 'Inter', system-ui, -apple-system, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); line-height: 1.5; }
    .container { max-width: 960px; margin: 0 auto; padding: 36px 20px 64px; }
    header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 28px; }
    .brand { display: flex; align-items: center; gap: 10px; }
    .logo { width: 36px; height: 36px; border-radius: 9px; background: linear-gradient(135deg, #3b82f6, #8b5cf6); display: grid; place-items: center; font-weight: 800; color: white; }
    h1 { margin: 0; font-size: 1.5rem; letter-spacing: -0.02em; }
    .subtitle { color: var(--muted); margin: 4px 0 0; font-size: 0.95rem; }
    .api-link { color: #93c5fd; text-decoration: none; font-size: 0.85rem; border: 1px solid #1e3a8a; background: #172554; padding: 6px 12px; border-radius: 6px; }

    .card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 22px; margin-bottom: 20px; }
    .dropzone {
      border: 2px dashed #4b5563; border-radius: 10px; padding: 28px 20px; text-align: center;
      background: #0d1320; cursor: pointer; transition: border-color 0.2s, background 0.2s;
    }
    .dropzone:hover, .dropzone.dragover { border-color: var(--primary); background: #111c33; }
    .dropzone p { margin: 6px 0; }
    .actions { display: flex; gap: 12px; margin-top: 16px; flex-wrap: wrap; }
    button {
      border: none; border-radius: 8px; padding: 11px 18px; font-weight: 600; font-size: 0.92rem;
      cursor: pointer; transition: background 0.15s;
    }
    .btn-primary { background: var(--primary); color: white; }
    .btn-primary:hover { background: var(--primary-hover); }
    .btn-secondary { background: var(--surface-2); color: var(--text); border: 1px solid var(--border); }
    .btn-secondary:hover { background: #374151; }
    button:disabled { opacity: 0.55; cursor: not-allowed; }

    .spinner {
      display: inline-block; width: 16px; height: 16px; border: 2px solid rgba(255,255,255,0.3);
      border-top-color: #fff; border-radius: 50%; animation: spin 0.7s linear infinite; vertical-align: middle; margin-right: 8px;
    }
    @keyframes spin { to { transform: rotate(360deg); } }

    .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-bottom: 20px; }
    .metric { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
    .metric-title { font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-bottom: 8px; }
    .badge { display: inline-block; padding: 4px 12px; border-radius: 999px; font-weight: 700; font-size: 0.85rem; }
    .PASSED, .HEALTHY { background: #064e3b; color: #6ee7b7; border: 1px solid #059669; }
    .FAILED, .CRASHED, .ERROR, .TIMEOUT { background: #7f1d1d; color: #fca5a5; border: 1px solid #dc2626; }
    .SKIPPED { background: #1f2937; color: #d1d5db; border: 1px solid #4b5563; }

    .issue-item { background: #0d1320; border: 1px solid var(--border); border-left: 4px solid #f59e0b; border-radius: 8px; padding: 12px 14px; margin-bottom: 10px; }
    .issue-item.HIGH { border-left-color: #ef4444; }
    .issue-item.LOW { border-left-color: #3b82f6; }
    .issue-meta { display: flex; gap: 8px; align-items: center; font-size: 0.82rem; color: var(--muted); margin-bottom: 4px; flex-wrap: wrap; }
    .tag { background: var(--surface-2); padding: 2px 8px; border-radius: 4px; color: #e5e7eb; font-family: monospace; }

    .section-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
    .section-head h3 { margin: 0; font-size: 1.05rem; }
    pre {
      background: #05080f; border: 1px solid var(--border); border-radius: 8px; padding: 14px;
      overflow-x: auto; font-size: 0.84rem; color: #e5e7eb; white-space: pre-wrap; margin: 0;
    }
    .hidden { display: none; }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div class="brand">
        <div class="logo">AI</div>
        <div>
          <h1>AI Code & Runtime Verifier</h1>
          <p class="subtitle">Static security scan, AI bug review, automated pytest generation & runtime sandbox check</p>
        </div>
      </div>
      <a href="/docs" class="api-link" target="_blank">API Docs (Swagger) ↗</a>
    </header>

    <div class="card">
      <div class="dropzone" id="dropzone" onclick="document.getElementById('fileInput').click()">
        <input type="file" id="fileInput" accept=".zip,.py" class="hidden" onchange="handleFileSelect(this.files[0])" />
        <p style="font-size: 1.05rem; font-weight: 600;" id="fileLabel">Drop your Python .zip project or .py file here, or click to browse</p>
        <p style="font-size: 0.85rem; color: var(--muted);">Max size: 5 MB • Scans AST syntax, Bandit security, Groq LLM review, pytest & runtime exit</p>
      </div>

      <div class="actions">
        <button class="btn-primary" id="verifyBtn" onclick="submitUploadedFile()">Run Verification</button>
        <button class="btn-secondary" id="demoBtn" onclick="runBuiltInDemo()">Try Sample Buggy Project (1-Click Demo)</button>
      </div>
      <div id="statusBar" style="margin-top: 14px; font-size: 0.9rem; color: #93c5fd;"></div>
    </div>

    <div id="resultsArea" class="hidden">
      <div class="metrics">
        <div class="metric">
          <div class="metric-title">Overall Verdict</div>
          <span id="overallBadge" class="badge"></span>
        </div>
        <div class="metric">
          <div class="metric-title">Automated Pytest</div>
          <span id="testBadge" class="badge"></span>
        </div>
        <div class="metric">
          <div class="metric-title">Runtime Health</div>
          <span id="runtimeBadge" class="badge"></span>
        </div>
        <div class="metric">
          <div class="metric-title">Issues Found</div>
          <div id="issueTotal" style="font-size: 1.35rem; font-weight: 700;">0</div>
        </div>
      </div>

      <div class="card">
        <div class="section-head"><h3>Files Scanned</h3></div>
        <div id="filesList" style="font-family: monospace; color: #93c5fd; font-size: 0.9rem;"></div>
      </div>

      <div class="card">
        <div class="section-head"><h3>Security & Code Review Findings</h3></div>
        <div id="issuesContainer"></div>
      </div>

      <div class="card">
        <div class="section-head"><h3>Runtime Execution Report</h3></div>
        <pre id="runtimeBox"></pre>
      </div>

      <div class="card">
        <div class="section-head"><h3>Pytest Execution Output</h3></div>
        <pre id="pytestBox"></pre>
      </div>

      <div class="card">
        <div class="section-head">
          <h3>AI-Generated Pytest Suite</h3>
          <button class="btn-secondary" style="padding: 6px 12px; font-size: 0.8rem;" onclick="copyTests()">Copy Code</button>
        </div>
        <pre id="generatedTestsBox"></pre>
      </div>
    </div>
  </div>

  <script>
    let selectedFile = null;
    const dropzone = document.getElementById("dropzone");

    dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
    dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
    dropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
      if (e.dataTransfer.files.length) handleFileSelect(e.dataTransfer.files[0]);
    });

    function handleFileSelect(file) {
      if (!file) return;
      selectedFile = file;
      document.getElementById("fileLabel").textContent = "Selected: " + file.name + " (" + Math.round(file.size / 1024) + " KB)";
    }

    function setLoading(isLoading, message) {
      document.getElementById("verifyBtn").disabled = isLoading;
      document.getElementById("demoBtn").disabled = isLoading;
      document.getElementById("statusBar").innerHTML = isLoading
        ? '<span class="spinner"></span>' + message
        : message;
    }

    async function submitUploadedFile() {
      if (!selectedFile) {
        setLoading(false, "Please choose or drop a .zip or .py file first—or click the 1-Click Demo button.");
        return;
      }
      const fd = new FormData();
      fd.append("file", selectedFile);
      await executeRequest("/verify", { method: "POST", body: fd }, "Running static analysis, Groq code review, pytest & runtime check...");
    }

    async function runBuiltInDemo() {
      await executeRequest("/verify-demo", { method: "POST" }, "Running built-in sample buggy project demo...");
    }

    async function executeRequest(url, options, loadingMsg) {
      setLoading(true, loadingMsg);
      document.getElementById("resultsArea").classList.add("hidden");

      try {
        const res = await fetch(url, options);
        const data = await res.json();
        if (!res.ok) {
          setLoading(false, "Error: " + (data.detail || "Verification failed."));
          return;
        }
        renderReport(data);
        setLoading(false, "Verification completed for " + data.project_name);
      } catch (err) {
        setLoading(false, "Network error: " + err.message);
      }
    }

    function renderReport(data) {
      setBadge("overallBadge", data.overall_status);
      setBadge("testBadge", data.automated_tests?.status || "N/A");
      setBadge("runtimeBadge", data.runtime_check?.status || "N/A");

      const issues = data.code_issues || [];
      document.getElementById("issueTotal").textContent = issues.length;
      document.getElementById("filesList").textContent = (data.files_scanned || []).join("  •  ") || "None";

      const container = document.getElementById("issuesContainer");
      if (!issues.length) {
        container.innerHTML = '<p style="color:#6ee7b7; margin:0;">No security, syntax, or logic issues flagged.</p>';
      } else {
        container.innerHTML = issues.map(i => `
          <div class="issue-item ${i.severity}">
            <div class="issue-meta">
              <span class="tag">${i.severity}</span>
              <span class="tag">${i.file}:${i.line}</span>
              <span class="tag">${i.source}</span>
            </div>
            <div>${escapeHtml(i.issue)}</div>
          </div>
        `).join("");
      }

      document.getElementById("runtimeBox").textContent = JSON.stringify(data.runtime_check, null, 2);
      document.getElementById("pytestBox").textContent = data.automated_tests?.output || "No pytest output.";
      document.getElementById("generatedTestsBox").textContent = data.generated_pytest_code || "# No tests generated";
      document.getElementById("resultsArea").classList.remove("hidden");
    }

    function setBadge(id, status) {
      const el = document.getElementById(id);
      el.textContent = status;
      el.className = "badge " + status;
    }

    function escapeHtml(str) {
      return String(str).replace(/[&<>"']/g, m => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[m]));
    }

    function copyTests() {
      const code = document.getElementById("generatedTestsBox").textContent;
      navigator.clipboard.writeText(code);
      setLoading(false, "Copied generated pytest suite to clipboard!");
    }
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def ui_home():
    return HTML_UI


@app.get("/health")
def health():
    return {"status": "ok", "docs_url": "/docs"}


@app.post("/verify")
async def verify_code(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith((".zip", ".py")):
        raise HTTPException(status_code=400, detail="Please upload a valid .zip or .py file.")

    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File exceeds 5 MB limit.")

    suffix = Path(file.filename).suffix.lower()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp_file:
        tmp_file.write(content)
        tmp_path = Path(tmp_file.name)

    try:
        return verify_uploaded_file(tmp_path, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


@app.post("/verify-demo")
def verify_demo():
    """Runs a built-in buggy project so visitors can test the live app in one click."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "calculator.py",
            'API_SECRET = "sk-live-998877"\n\ndef apply_discount(price, discount_pct):\n    return price - (price * discount_pct / 100)\n\ndef split_bill(total, people):\n    return total / people\n',
        )
        zf.writestr(
            "main.py",
            'from calculator import apply_discount, split_bill\n\nif __name__ == "__main__":\n    final = apply_discount(1000, 10)\n    print("Per person:", split_bill(final, 0))\n',
        )

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_file:
        tmp_file.write(buf.getvalue())
        tmp_path = Path(tmp_file.name)

    try:
        return verify_uploaded_file(tmp_path, "sample_buggy_project.zip")
    finally:
        if tmp_path.exists():
            tmp_path.unlink()