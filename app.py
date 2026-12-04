import io
import tempfile
import uuid
import zipfile
from pathlib import Path

from db import get_run_report, list_recent_runs
import streamlit as st
from verifier import verify_uploaded_file

st.caption(
    "Upload a Python .zip project or .py file (up to 25 MB; max 50 files / 10"
    " MB unzipped) to check for problems, run automatic checks, and see if"
    " your program runs safely."
)

MAX_UPLOAD_MB = 25

st.set_page_config(page_title="AI Code & Runtime Verifier", layout="wide")
st.title("AI Code & Runtime Verifier")
st.caption(
    "Upload a Python .zip project or .py file to check for problems, "
    "run automatic checks, and see if your program runs safely."
)

if "session_id" not in st.session_state:
  st.session_state["session_id"] = str(uuid.uuid4())
session_id = st.session_state["session_id"]


def run_verification_from_bytes(
    file_bytes: bytes, filename: str, active_session: str
) -> dict:
  suffix = Path(filename).suffix.lower()
  with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
    tmp.write(file_bytes)
    tmp_path = Path(tmp.name)
  try:
    return verify_uploaded_file(tmp_path, filename, session_id=active_session)
  finally:
    if tmp_path.exists():
      tmp_path.unlink()


def build_sample_zip_bytes() -> bytes:
  buf = io.BytesIO()
  with zipfile.ZipFile(buf, "w") as zf:
    zf.writestr(
        "calculator.py",
        (
            'API_SECRET = "sk-live-998877"\n\ndef apply_discount(price,'
            " discount_pct):\n    return price - (price * discount_pct /"
            " 100)\n\ndef split_bill(total, people):\n    return total /"
            " people\n"
        ),
    )
    zf.writestr(
        "main.py",
        (
            "from calculator import apply_discount, split_bill\n\nif __name__ =="
            ' "__main__":\n    final = apply_discount(1000, 10)\n   '
            ' print("Per person:", split_bill(final, 0))\n'
        ),
    )
  return buf.getvalue()


def friendly_source_name(source: str) -> str:
  if source == "bandit":
    return "Security check"
  if source == "groq_review":
    return "Code review"
  if source == "ast_syntax":
    return "Syntax check"
  return "Code check"


def friendly_runtime_label(status: str) -> str:
  return {
      "HEALTHY": "Ran cleanly",
      "CRASHED": "Stopped with error",
      "TIMEOUT": "Took too long",
      "SKIPPED": "Skipped",
  }.get(status, "Unknown")


def friendly_test_label(status: str) -> str:
  return {
      "PASSED": "All passed",
      "FAILED": "Some failed",
      "SKIPPED": "Skipped",
  }.get(status, "Unknown")


def what_this_error_means(item: dict) -> str:
  text = f"{item.get('issue', '')} {item.get('source', '')}".lower()
  if "zero" in text or "division" in text:
    return "A value can be 0 when divided, which crashes the program."
  if "secret" in text or "password" in text or "hardcoded" in text:
    return "A secret key or password is written directly in the code."
  if "subprocess" in text:
    return "The code runs or imports a tool to execute external commands."
  if "syntaxerror" in text or item.get("source") == "ast_syntax":
    return "There is a typo or invalid Python structure in the line."
  if item.get("source") == "bandit":
    return "The scanner found a code pattern that may be unsafe."
  return "The code has a logic or input-handling flaw."


def pick_top_issue(issues: list[dict], runtime_info: dict) -> str | None:
  if runtime_info.get("status") == "CRASHED":
    entry = runtime_info.get("entry_point") or "your program"
    stderr = (runtime_info.get("stderr") or "").strip()
    last_line = stderr.splitlines()[-1] if stderr else "an error occurred"
    return f"`{entry}` stopped while running because of `{last_line}`."

  if issues:
    rank = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    sorted_issues = sorted(
        issues, key=lambda x: rank.get(str(x.get("severity", "")).upper(), 3)
    )
    top = sorted_issues[0]
    meaning = what_this_error_means(top)
    return (
        f"In `{top.get('file', 'your file')}` (line {top.get('line', 1)}): "
        f"{top.get('issue', 'issue found')} — *{meaning}*"
    )

  return None


uploaded = st.file_uploader("Upload a .zip project or .py file", type=["zip", "py"])

col1, col2 = st.columns([1, 1])
with col1:
  verify_clicked = st.button(
      "Check My File", type="primary", disabled=(uploaded is None)
  )
with col2:
  demo_clicked = st.button("Try Sample Project")

report = None

if verify_clicked and uploaded is not None:
  if uploaded.size > MAX_UPLOAD_MB * 1024 * 1024:
    st.error(f"Please upload a file smaller than {MAX_UPLOAD_MB} MB.")
  else:
    with st.spinner("Checking your code and running tests..."):
      report = run_verification_from_bytes(
          uploaded.getvalue(), uploaded.name, session_id
      )

elif demo_clicked:
  with st.spinner("Running the sample project..."):
    report = run_verification_from_bytes(
        build_sample_zip_bytes(), "sample_buggy_project.zip", session_id
    )

if report:
  overall = report.get("overall_status", "N/A")
  test_info = report.get("automated_tests", {})
  test_status = test_info.get("status", "N/A")
  runtime_info = report.get("runtime_check", {})
  runtime_status = runtime_info.get("status", "N/A")
  issues = report.get("code_issues", [])
  missing_files = report.get("missing_local_files", [])
  ai_notice = report.get("ai_notice", "")

  st.subheader("Summary")
  if overall == "PASSED":
    if runtime_status == "SKIPPED":
      st.success(
          "Code checks passed—execution was skipped because no entry run was"
          " needed."
      )
    else:
      st.success(
          "Everything looks good—no problems found and your program ran without"
          " errors."
      )
  else:
    top_problem = pick_top_issue(issues, runtime_info)
    if top_problem:
      st.error(f"**Main problem to fix first:** {top_problem}")
    else:
      st.warning(
          "Some checks did not pass. Open the details below to see what"
          " happened."
      )

  if ai_notice:
    st.warning(ai_notice)

  if missing_files:
    st.info(
        "This file also needs these related file(s) to run: "
        + ", ".join(f"`{name}`" for name in missing_files)
        + ". Upload a `.zip` with them if you want full execution checks."
    )

  m1, m2, m3, m4 = st.columns(4)
  m1.metric("Overall Result", "Ready" if overall == "PASSED" else "Needs Fix")
  m2.metric("Function Checks", friendly_test_label(test_status))
  m3.metric("Program Run", friendly_runtime_label(runtime_status))
  m4.metric("Items Flagged", len(issues))

  st.caption(
      f"Files checked: {', '.join(report.get('files_scanned', [])) or 'None'}"
  )

  if issues:
    with st.expander(f"See all {len(issues)} flagged item(s)"):
      for item in issues:
        src = friendly_source_name(item.get("source", ""))
        meaning = what_this_error_means(item)
        st.write(
            f"- **{src}** in `{item.get('file')}` (line {item.get('line', 1)}):"
            f" {item.get('issue')} — *{meaning}*"
        )

  with st.expander("Technical Logs (For Developers)"):
    st.markdown("**Program Run Details**")
    st.json(runtime_info)
    st.markdown("**Function Check Log**")
    st.code(test_info.get("output", ""), language="text")
    st.markdown("**Generated Test Code**")
    st.code(report.get("generated_pytest_code", ""), language="python")

st.divider()
st.subheader("Your Past Verifications (This Session)")
recent_runs = list_recent_runs(session_id=session_id, limit=15)
if recent_runs:
  st.dataframe(recent_runs, use_container_width=True, hide_index=True)
  run_options = {
      f"#{r['id']} — {r['project_name']} ({r['overall_status']})": r["id"]
      for r in recent_runs
  }
  selected_label = st.selectbox("Load a saved run report", list(run_options.keys()))
  if st.button("Load Saved Report"):
    saved = get_run_report(run_options[selected_label], session_id=session_id)
    if saved:
      st.json(saved)
else:
  st.caption(
      "No saved runs in this session yet. Run a check above to store history"
      " in SQLite."
  )