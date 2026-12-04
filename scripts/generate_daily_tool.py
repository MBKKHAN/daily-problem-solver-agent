import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
HISTORY_FILE = ROOT_DIR / "history.json"
CATALOG_FILE = ROOT_DIR / "CATALOG.md"


def load_history() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_history(history: list[dict]) -> None:
    HISTORY_FILE.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")


def update_catalog(history: list[dict]) -> None:
    lines = [
        "# Daily Problem-Solving Tools Catalog",
        "",
        "Automatically generated, `pytest`-verified Python utilities targeting high-frequency operational and business bottlenecks.",
        "",
        "| Date | Tool | Summary | Path |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for item in reversed(history):
        date_col = item.get("date", "")
        title_col = item.get("title", item.get("slug", ""))
        summary_col = str(item.get("summary", "")).replace("|", "\\|").replace("\n", " ")
        path_col = item.get("path", "")
        lines.append(f"| {date_col} | **{title_col}** | {summary_col} | `{path_col}` |")
    CATALOG_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def call_llm(prompt: str) -> str:
    gemini_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if gemini_key:
        env_model = (os.getenv("GEMINI_MODEL") or "").strip()
        models_to_try = (
            [env_model]
            if env_model
            else ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
        )
        last_err = None
        for attempt in range(3):
            for model in models_to_try:
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model}:generateContent?key={urllib.parse.quote(gemini_key)}"
                )
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0.4,
                        "responseMimeType": "application/json",
                    },
                }
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=45) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    candidates = data.get("candidates") or []
                    if not candidates:
                        continue
                    parts = (candidates[0].get("content") or {}).get("parts") or []
                    text = "\n".join(
                        p["text"] for p in parts if isinstance(p, dict) and "text" in p
                    ).strip()
                    if text:
                        return text
                except urllib.error.HTTPError as e:
                    body = e.read().decode("utf-8", errors="replace")
                    last_err = RuntimeError(f"Gemini HTTP {e.code} on {model}: {body[:500]}")
                    if e.code in (400, 404, 429, 500, 502, 503, 504):
                        continue
                    raise last_err from e
            if attempt < 2:
                time.sleep(5 * (attempt + 1))
        if last_err:
            raise last_err

    if os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"):
        import boto3

        region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
        model_id = os.getenv("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")
        client = boto3.client("bedrock-runtime", region_name=region)
        resp = client.converse(
            modelId=model_id,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 4000, "temperature": 0.4},
        )
        blocks = resp["output"]["message"]["content"]
        return "\n".join(b["text"] for b in blocks if "text" in b).strip()

    if os.getenv("OPENAI_API_KEY"):
        from openai import OpenAI

        client = OpenAI()
        model_name = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        resp = client.responses.create(model=model_name, input=prompt)
        return resp.output_text.strip()

    raise RuntimeError("Set GEMINI_API_KEY, AWS credentials, or OPENAI_API_KEY before running.")


def extract_json_object(raw_text: str) -> dict:
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("LLM returned an empty response.")

    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError(f"Could not parse JSON object from LLM response: {text[:200]!r}")


def slugify(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (name or "daily-tool").lower()).strip("-")
    return cleaned[:48] or "daily-tool"


def build_prompt(history: list[dict], date_str: str) -> str:
    recent_names = [item.get("slug", "") for item in history[-20:] if item.get("slug")]
    return (
        f"Today's UTC date is {date_str}. Design a practical, high-utility Python CLI tool "
        f"that solves a high-frequency daily operational, data, billing, API, or DevOps bottleneck "
        f"with clear commercial or client-service value, using ONLY the Python standard library.\n"
        f"Avoid these already-used tool slugs: {recent_names}\n"
        f"Return ONLY a single valid JSON object with these exact keys:\n"
        f'- "slug": short kebab-case name (e.g. "csv-invoice-reconciler")\n'
        f'- "title": clear human-readable tool title\n'
        f'- "summary": 1-2 sentence problem & solution summary focused on daily operational impact\n'
        f'- "main_py": complete, clean Python code for main.py (stdlib only)\n'
        f'- "test_main_py": complete pytest test suite in test_main.py importing from main\n'
        f'- "readme_md": concise README.md with setup and CLI usage examples\n'
        f'- "monetization_md": MONETIZATION.md covering target buyer/user, daily cost of the problem, '
        f"how to package as a paid freelance service or micro-SaaS/API offer, and a short outreach/post draft\n"
    )


def main() -> None:
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    history = load_history()
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prompt = build_prompt(history, date_str)

    import ast
    import shutil

    target_dir = None
    payload = None
    slug = ""
    for attempt in range(3):
        candidate_dir = None
        try:
            raw = call_llm(prompt)
            payload = extract_json_object(raw)
            for req_key in (
                "slug",
                "title",
                "summary",
                "main_py",
                "test_main_py",
                "readme_md",
                "monetization_md",
            ):
                if not isinstance(payload.get(req_key), str) or not payload[req_key].strip():
                    raise ValueError(f"Missing or empty field: {req_key}")

            main_code = payload["main_py"].strip() + "\n"
            test_code = payload["test_main_py"].strip() + "\n"
            ast.parse(main_code, filename="main.py")
            ast.parse(test_code, filename="test_main.py")

            slug = slugify(payload["slug"])
            candidate_dir = TOOLS_DIR / f"{date_str}-{slug}"
            suffix = 2
            while candidate_dir.exists():
                candidate_dir = TOOLS_DIR / f"{date_str}-{slug}-{suffix}"
                suffix += 1
            candidate_dir.mkdir(parents=True, exist_ok=True)

            (candidate_dir / "main.py").write_text(main_code, encoding="utf-8")
            (candidate_dir / "test_main.py").write_text(test_code, encoding="utf-8")
            (candidate_dir / "README.md").write_text(payload["readme_md"].strip() + "\n", encoding="utf-8")
            (candidate_dir / "MONETIZATION.md").write_text(
                payload["monetization_md"].strip() + "\n", encoding="utf-8"
            )

            subprocess.run([sys.executable, "-m", "pytest", str(candidate_dir)], check=True)
            target_dir = candidate_dir
            break
        except Exception as exc:
            if candidate_dir and candidate_dir.exists():
                shutil.rmtree(candidate_dir, ignore_errors=True)
            if attempt == 2:
                raise RuntimeError(f"Failed after 3 attempts: {exc}") from exc
            time.sleep(2)

    assert payload is not None and target_dir is not None

    history.append(
        {
            "date": date_str,
            "slug": slug,
            "title": payload["title"].strip(),
            "summary": payload["summary"].strip(),
            "path": str(target_dir.relative_to(ROOT_DIR)),
        }
    )
    save_history(history)
    update_catalog(history)
    print(f"Success! Generated and verified: {target_dir.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
