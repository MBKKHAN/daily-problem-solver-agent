import time
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request


def fetch_hn_problems(limit: int = 8) -> list[dict]:
    query = urllib.parse.quote("automate OR manual OR script OR workflow OR wish")
    url = f"https://hn.algolia.com/api/v1/search?query={query}&tags=story&hitsPerPage={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "daily-problem-solver-agent/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    results = []
    for hit in data.get("hits", []):
        title = (hit.get("title") or "").strip()
        if title:
            results.append({
                "source": "hacker_news",
                "id": str(hit.get("objectID", "")),
                "title": title,
                "url": hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}",
                "author": hit.get("author") or "unknown",
            })
    return results


def fetch_github_issue_problems(limit: int = 6) -> list[dict]:
    q = urllib.parse.quote('label:"feature-request" OR "automate" OR "workaround" state:open')
    url = f"https://api.github.com/search/issues?q={q}&sort=reactions&order=desc&per_page={limit}"
    headers = {
        "User-Agent": "daily-problem-solver-agent/1.0",
        "Accept": "application/vnd.github+json",
    }
    gh_token = os.getenv("GITHUB_TOKEN")
    if gh_token:
        headers["Authorization"] = f"Bearer {gh_token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []

    results = []
    for item in data.get("items", []):
        user = item.get("user") or {}
        results.append({
            "source": "github_issue",
            "id": str(item.get("id", "")),
            "title": (item.get("title") or "").strip(),
            "url": item.get("html_url") or "",
            "author": user.get("login") or "unknown",
            "author_profile": user.get("html_url") or "",
            "body_excerpt": ((item.get("body") or "").strip())[:300],
        })
    return results


def call_llm(prompt: str) -> str:
    gemini_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if gemini_key:
        env_model = (os.getenv("GEMINI_MODEL") or "").strip()
        models_to_try = [env_model] if env_model else ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
        last_err = None
        for attempt in range(3):
            for model in models_to_try:
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model}:generateContent?key={urllib.parse.quote(gemini_key)}"
                )
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.4},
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
                    parts = data["candidates"][0]["content"]["parts"]
                    text = "\n".join(p["text"] for p in parts if "text" in p).strip()
                    if text:
                        return text
                except urllib.error.HTTPError as e:
                    body = e.read().decode("utf-8", errors="replace")
                    last_err = RuntimeError(f"Gemini HTTP {e.code} on {model}: {body[:500]}")
                    if e.code in (404, 429, 500, 502, 503, 504):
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

def extract_json_object(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", cleaned).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:40] or "daily-tool"


def load_history(path: str = "history.json") -> dict:
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"seen_ids": [], "tools": []}


def save_history(history: dict, path: str = "history.json") -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2)


def run_pytest(folder: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", folder],
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode == 0, output


def main() -> None:
    history = load_history()
    seen_ids = set(history.get("seen_ids", []))

    raw_items = fetch_hn_problems() + fetch_github_issue_problems()
    fresh_items = [item for item in raw_items if item.get("id") not in seen_ids] or raw_items

    today = datetime.date.today().isoformat()
    past_tools = [t.get("slug", "") for t in history.get("tools", [])]

    prompt = f"""
You are an autonomous product & revenue finder agent.
Analyze these recent tech/developer posts and pick ONE high-urgency, practical problem that could realistically be monetized (e.g., micro-SaaS, paid CLI/API, freelance automation setup).
Avoid repeating any past tool slug: {past_tools}

Source items:
{json.dumps(fresh_items[:12], indent=2)}

Return ONLY valid JSON with these exact keys:
- "tool_name": short kebab-case name
- "source_url": reference URL from the items
- "monetization_score": integer 1-40
- "main_py": self-contained Python 3 CLI tool using standard library only (with clean argparse CLI + pure functions)
- "test_main_py": thorough pytest suite testing normal usage and edge cases
- "readme_md": markdown explaining the problem, CLI usage, and sample output
- "monetization_md": markdown covering target buyer, pricing idea (including a 7-day free trial offer), and validation steps
- "leads_md": markdown listing 3-5 relevant prospect personas/sources from the items and a personalized, non-spammy 7-day free trial outreach template (for human review before sending)
"""

    payload = extract_json_object(call_llm(prompt))
    slug = slugify(payload["tool_name"])
    folder = os.path.join("tools", f"{today}-{slug}")
    os.makedirs(folder, exist_ok=True)

    files = {
        "main.py": payload["main_py"].strip() + "\n",
        "test_main.py": payload["test_main_py"].strip() + "\n",
        "README.md": payload["readme_md"].strip() + "\n",
        "MONETIZATION.md": payload["monetization_md"].strip() + "\n",
        "LEADS.md": payload["leads_md"].strip() + "\n",
    }
    for fname, content in files.items():
        with open(os.path.join(folder, fname), "w", encoding="utf-8") as f:
            f.write(content)

    passed, test_output = False, ""
    for attempt in range(3):
        passed, test_output = run_pytest(folder)
        if passed:
            break
        repair_prompt = f"""
The pytest suite for `{folder}` failed (attempt {attempt + 1}/3).
Fix `main.py` and/or `test_main.py` and return ONLY valid JSON with keys "main_py" and "test_main_py".

Pytest output:
{test_output[-3000:]}

Current main.py:
{open(os.path.join(folder, "main.py"), encoding="utf-8").read()}

Current test_main.py:
{open(os.path.join(folder, "test_main.py"), encoding="utf-8").read()}
"""
        fixed = extract_json_object(call_llm(repair_prompt))
        if "main_py" in fixed:
            with open(os.path.join(folder, "main.py"), "w", encoding="utf-8") as f:
                f.write(fixed["main_py"].strip() + "\n")
        if "test_main_py" in fixed:
            with open(os.path.join(folder, "test_main.py"), "w", encoding="utf-8") as f:
                f.write(fixed["test_main_py"].strip() + "\n")

    if not passed:
        print("Tests failed after retries:\n", test_output)
        sys.exit(1)

    for item in fresh_items[:12]:
        if item.get("id"):
            seen_ids.add(item["id"])
    history["seen_ids"] = list(seen_ids)[-500:]
    history.setdefault("tools", []).append({
        "date": today,
        "slug": slug,
        "folder": folder,
        "score": payload.get("monetization_score"),
    })
    save_history(history)
    print(f"Success! Generated and verified: {folder}")


if __name__ == "__main__":
    main()
