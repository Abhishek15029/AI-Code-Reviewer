import ast
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from db import save_verification_run
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

MAX_ZIP_FILES = 50
MAX_UNZIPPED_BYTES = 10 * 1024 * 1024  # 10 MB cap against zip bombs


def get_python_executable() -> str:
  """Prefers the project's virtual environment Python when available."""
  project_root = Path(__file__).resolve().parent
  venv_python = project_root / "venv" / "Scripts" / "python.exe"
  if venv_python.exists():
    return str(venv_python)
  return sys.executable


def is_installed_in_target_python(module_name: str) -> bool:
  """Checks if a top-level package exists in the target Python environment."""
  py_exe = get_python_executable()
  try:
    proc = subprocess.run(
        [
            py_exe,
            "-c",
            (
                "import importlib.util, sys;"
                " sys.exit(0 if importlib.util.find_spec(sys.argv[1]) is not"
                " None else 1)"
            ),
            module_name,
        ],
        capture_output=True,
        text=True,
        timeout=5,
    )
    return proc.returncode == 0
  except Exception:
    return False


def find_missing_local_files(extract_to: Path, target_file: str) -> list[str]:
  """Finds local module imports referenced by a file that are missing in the workspace."""
  file_path = extract_to / target_file
  source = file_path.read_text(encoding="utf-8", errors="ignore")
  try:
    tree = ast.parse(source)
  except SyntaxError:
    return []

  stdlib_names = getattr(sys, "stdlib_module_names", frozenset())
  referenced_roots: set[str] = set()

  for node in ast.walk(tree):
    if isinstance(node, ast.Import):
      for alias in node.names:
        root = alias.name.split(".")[0]
        if root:
          referenced_roots.add(root)
    elif isinstance(node, ast.ImportFrom):
      if node.level == 0 and node.module:
        root = node.module.split(".")[0]
        if root:
          referenced_roots.add(root)

  missing_files: list[str] = []
  for mod in sorted(referenced_roots):
    if mod in stdlib_names:
      continue
    py_candidate = extract_to / f"{mod}.py"
    pkg_candidate = extract_to / mod / "__init__.py"
    if py_candidate.exists() or pkg_candidate.exists():
      continue
    if is_installed_in_target_python(mod):
      continue
    missing_files.append(f"{mod}.py")

  return missing_files


def prepare_workspace(
    upload_path: Path, original_filename: str, extract_to: Path
) -> tuple[list[str], str | None]:
  """Extracts a .zip project or stages a single .py file safely."""
  lower_name = original_filename.lower()

  if lower_name.endswith(".zip"):
    total_size = 0
    resolved_root = extract_to.resolve()

    with zipfile.ZipFile(upload_path, "r") as zf:
      members = zf.infolist()
      if len(members) > MAX_ZIP_FILES:
        raise ValueError(
            f"ZIP contains too many files (limit: {MAX_ZIP_FILES})."
        )

      for member in members:
        mode = (member.external_attr >> 16) & 0o170000
        if stat.S_ISLNK(mode):
          raise ValueError(f"Blocked symlink entry in ZIP: {member.filename}")

        total_size += member.file_size
        if total_size > MAX_UNZIPPED_BYTES:
          raise ValueError("Extracted ZIP exceeds 10 MB limit.")

        member_path = extract_to / member.filename
        resolved_target = member_path.resolve()
        try:
          resolved_target.relative_to(resolved_root)
        except ValueError:
          raise ValueError(f"Blocked unsafe path in ZIP: {member.filename}")

      zf.extractall(extract_to)

    py_files = [
        str(path.relative_to(extract_to))
        for path in extract_to.rglob("*.py")
        if not path.name.startswith("test_")
    ]
    entry_point = None
    for candidate in ["main.py", "app.py"]:
      if (extract_to / candidate).exists():
        entry_point = candidate
        break
    return py_files, entry_point

  if lower_name.endswith(".py"):
    target_py = extract_to / Path(original_filename).name
    target_py.write_bytes(upload_path.read_bytes())
    return [target_py.name], target_py.name

  raise ValueError("Unsupported file type. Upload a .zip or .py file.")


def run_static_and_security_checks(
    extract_to: Path, py_files: list[str]
) -> list[dict]:
  """Runs AST syntax validation and Bandit security linter."""
  issues = []

  for rel_file in py_files:
    file_path = extract_to / rel_file
    source = file_path.read_text(encoding="utf-8", errors="ignore")
    try:
      ast.parse(source)
    except SyntaxError as e:
      issues.append({
          "file": rel_file,
          "line": e.lineno or 1,
          "severity": "HIGH",
          "source": "ast_syntax",
          "issue": f"SyntaxError: {e.msg}",
      })

  py_exe = get_python_executable()
  cmd = [py_exe, "-m", "bandit", "-r", str(extract_to), "-f", "json"]
  proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
  if proc.stdout:
    try:
      bandit_data = json.loads(proc.stdout)
      for item in bandit_data.get("results", []):
        rel = os.path.relpath(item["filename"], extract_to)
        issues.append({
            "file": rel,
            "line": item.get("line_number", 1),
            "severity": item.get("issue_severity", "MEDIUM"),
            "source": "bandit",
            "issue": item.get("issue_text", "Security issue detected"),
        })
    except json.JSONDecodeError:
      pass

  return issues


def run_groq_review_and_testgen(
    extract_to: Path,
    py_files: list[str],
    missing_local_files: list[str] | None = None,
) -> dict:
  """Uses Groq API to review code bugs and optionally generate a pytest suite."""
  api_key = os.getenv("GROQ_API_KEY")
  if not api_key:
    return {
        "issues": [],
        "pytest_code": "",
        "ai_notice": (
            "AI code review and test generation are unavailable because"
            " GROQ_API_KEY is not configured."
        ),
    }

  code_bundle = []
  for rel_file in py_files[:8]:
    content = (extract_to / rel_file).read_text(
        encoding="utf-8", errors="ignore"
    )
    code_bundle.append(f"### FILE: {rel_file}\n```python\n{content[:6000]}\n```")

  joined_code = "\n\n".join(code_bundle)
  missing_note = ""
  if missing_local_files:
    missing_note = (
        "\nNote: This is a single-file upload and these related local files"
        f" were not included: {', '.join(missing_local_files)}. Do NOT report"
        " missing companion files as code bugs; focus on issues inside the"
        ' uploaded file itself, and return "pytest_code": "".'
    )

  prompt = f"""
You are a senior software engineer reviewing uploaded Python code.
Analyze the files below and return ONLY valid JSON with this exact schema:
{{
  "issues": [
    {{"file": "filename.py", "line": 1, "severity": "HIGH|MEDIUM|LOW", "issue": "short description"}}
  ],
  "pytest_code": "short, clean, runnable pytest code testing key functions and edge cases"
}}

Rules for pytest_code:
- Keep tests concise and self-contained so the JSON never gets truncated.
- Import functions directly assuming tests run in the project root directory.
- Test valid cases AND edge cases (like zero division, empty inputs, invalid types).
{missing_note}

Code files:
{joined_code}
"""

  try:
    client = Groq(api_key=api_key)
    res = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[{"role": "user", "content": prompt}],
        response_format={"type": "json_object"},
        temperature=0.1,
        max_tokens=2048,
    )
    raw_json = res.choices[0].message.content or "{}"
    parsed = json.loads(raw_json)
  except Exception as exc:
    err_msg = str(exc).lower()
    if (
        "429" in err_msg
        or "rate limit" in err_msg
        or "rate_limit" in err_msg
        or "quota" in err_msg
        or "tokens per day" in err_msg
        or "requests per day" in err_msg
    ):
      return {
          "issues": [],
          "pytest_code": "",
          "ai_notice": (
              "AI review limit reached for now. Please try again after some"
              " time. Static and runtime checks still ran below."
          ),
      }
    return {
        "issues": [],
        "pytest_code": "",
        "ai_notice": (
            "AI review could not complete right now. Please try again later."
            " Static and runtime checks still ran below."
        ),
    }

  pytest_code = parsed.get("pytest_code", "")
  if (
      isinstance(pytest_code, str)
      and "\n" not in pytest_code
      and "\\n" in pytest_code
  ):
    pytest_code = (
        pytest_code.replace("\\r\\n", "\n")
        .replace("\\n", "\n")
        .replace("\\t", "\t")
    )
    parsed["pytest_code"] = pytest_code

  parsed["ai_notice"] = ""
  return parsed


def safe_subprocess_env() -> dict:
  """Keeps OS runtime vars needed on Windows while stripping secrets like GROQ_API_KEY."""
  allowed_keys = [
      "PATH",
      "SYSTEMROOT",
      "WINDIR",
      "TEMP",
      "TMP",
      "COMSPEC",
      "PATHEXT",
  ]
  env = {k: os.environ[k] for k in allowed_keys if k in os.environ}
  env["PYTHONPATH"] = "."
  return env


def run_tests_and_runtime(
    extract_to: Path,
    generated_test_code: str,
    entry_point: str | None,
    missing_local_files: list[str] | None = None,
) -> dict:
  """Writes generated tests, runs pytest, and executes entry_point at runtime."""
  missing_local_files = missing_local_files or []

  if missing_local_files:
    test_summary = {
        "exit_code": 0,
        "status": "SKIPPED",
        "output": (
            "Skipped pytest because related file(s) were not uploaded:"
            f" {', '.join(missing_local_files)}"
        ),
    }
    runtime_summary = {
        "entry_point": entry_point,
        "status": "SKIPPED",
        "reason": (
            "Skipped running because related file(s) are needed:"
            f" {', '.join(missing_local_files)}"
        ),
    }
    return {
        "automated_tests": test_summary,
        "runtime_check": runtime_summary,
    }

  if generated_test_code.strip():
    test_file = extract_to / "test_ai_generated.py"
    test_file.write_text(generated_test_code, encoding="utf-8")

  py_exe = get_python_executable()
  pytest_proc = subprocess.run(
      [py_exe, "-m", "pytest", "-v", "--tb=short"],
      cwd=extract_to,
      env=safe_subprocess_env(),
      capture_output=True,
      text=True,
      timeout=15,
  )

  test_summary = {
      "exit_code": pytest_proc.returncode,
      "status": "PASSED" if pytest_proc.returncode == 0 else "FAILED",
      "output": (pytest_proc.stdout + "\n" + pytest_proc.stderr).strip(),
  }

  if not entry_point:
    runtime_summary = {
        "entry_point": None,
        "status": "SKIPPED",
        "reason": "No main.py, app.py, or single .py entry point found",
    }
  else:
    start = time.perf_counter()
    try:
      run_proc = subprocess.run(
          [py_exe, entry_point],
          cwd=extract_to,
          env=safe_subprocess_env(),
          capture_output=True,
          text=True,
          timeout=10,
      )
      elapsed = round(time.perf_counter() - start, 3)
      runtime_summary = {
          "entry_point": entry_point,
          "status": "HEALTHY" if run_proc.returncode == 0 else "CRASHED",
          "exit_code": run_proc.returncode,
          "execution_time_sec": elapsed,
          "stdout": run_proc.stdout.strip(),
          "stderr": run_proc.stderr.strip(),
      }
    except subprocess.TimeoutExpired:
      runtime_summary = {
          "entry_point": entry_point,
          "status": "TIMEOUT",
          "reason": "Execution exceeded 10-second limit (possible infinite loop).",
      }

  return {
      "automated_tests": test_summary,
      "runtime_check": runtime_summary,
  }


def verify_uploaded_file(
    upload_path: Path, original_filename: str, session_id: str = "default"
) -> dict:
  """Main pipeline orchestrator for .zip or .py uploads."""
  with tempfile.TemporaryDirectory() as tmp_dir:
    workspace = Path(tmp_dir)
    py_files, entry_point = prepare_workspace(
        upload_path, original_filename, workspace
    )

    if not py_files:
      return {
          "project_name": original_filename,
          "overall_status": "ERROR",
          "message": "No Python (.py) files found.",
      }

    is_single_file = original_filename.lower().endswith(".py")
    missing_local_files = (
        find_missing_local_files(workspace, py_files[0]) if is_single_file else []
    )

    static_issues = run_static_and_security_checks(workspace, py_files)
    ai_result = run_groq_review_and_testgen(
        workspace,
        py_files,
        missing_local_files=missing_local_files,
    )

    llm_issues = [
        {**item, "source": "groq_review"} for item in ai_result.get("issues", [])
    ]
    all_issues = static_issues + llm_issues

    exec_results = run_tests_and_runtime(
        workspace,
        "" if missing_local_files else ai_result.get("pytest_code", ""),
        entry_point,
        missing_local_files=missing_local_files,
    )

    tests_ok = exec_results["automated_tests"]["status"] in (
        "PASSED",
        "SKIPPED",
    )
    runtime_ok = exec_results["runtime_check"]["status"] in (
        "HEALTHY",
        "SKIPPED",
    )
    overall = (
        "PASSED" if (tests_ok and runtime_ok and len(all_issues) == 0) else "FAILED"
    )

    result = {
        "project_name": original_filename,
        "overall_status": overall,
        "files_scanned": py_files,
        "missing_local_files": missing_local_files,
        "ai_notice": ai_result.get("ai_notice", ""),
        "code_issues": all_issues,
        "generated_pytest_code": ai_result.get("pytest_code", ""),
        "automated_tests": exec_results["automated_tests"],
        "runtime_check": exec_results["runtime_check"],
    }
    result["run_id"] = save_verification_run(result, session_id=session_id)
    return result