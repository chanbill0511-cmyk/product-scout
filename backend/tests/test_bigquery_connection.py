"""BigQuery 连接测试

测试 ProductScout 的 Google Patents BigQuery 集成是否正常工作。

运行方式（必须清除代理环境变量）:
  env -i HOME="$HOME" PATH="/usr/bin:/usr/local/bin:<venv>/bin" python tests/test_bigquery_connection.py

注意: google-cloud-bigquery Python 库在沙箱中可能 OOM，此脚本使用 REST API 直接调用。
"""

import os
import sys
import json
from pathlib import Path

if "pytest" in sys.modules:
    import pytest

    pytest.skip("BigQuery 连接脚本需要真实云凭证，按文件头说明手动运行", allow_module_level=True)

# ---- 1. 加载 .env ----
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                os.environ[k.strip()] = v.strip()

print("=" * 60)
print("ProductScout BigQuery 连接测试")
print("=" * 60)

project = os.environ.get("GOOGLE_CLOUD_PROJECT")
enabled = os.environ.get("GOOGLE_PATENTS_BIGQUERY_ENABLED", "").lower() == "true"
creds_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
max_bytes = int(os.environ.get("GOOGLE_BIGQUERY_MAX_BYTES_BILLED", "5000000000"))

if not enabled or not project:
    print("❌ 配置未启用或 PROJECT 未设置")
    sys.exit(1)

# Resolve creds path
full_creds = creds_path
if full_creds and not Path(full_creds).is_absolute():
    full_creds = str(Path(__file__).resolve().parent.parent / full_creds)
full_creds = str(Path(full_creds))
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = full_creds

print(f"  Project:  {project}")
print(f"  Creds:    {Path(full_creds).name}")
print(f"  Max bill: {max_bytes / 1e9:.1f} GB/query")

# ---- 2. Get OAuth token ----
print("\n[1/3] 获取 Access Token...")
try:
    from google.oauth2 import service_account
    import google.auth.transport.requests

    creds = service_account.Credentials.from_service_account_file(
        full_creds, scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    req = google.auth.transport.requests.Request()
    creds.refresh(req)
    token = creds.token
    print(f"  ✅ Token: {token[:30]}...")
except Exception as e:
    print(f"  ❌ {e}")
    sys.exit(1)

import requests

# ---- 3. 精确查询（验证连接） ----
print("\n[2/3] 轻量验证查询 (SELECT 1)...")
query1 = """
SELECT 1 AS ok
"""

resp = requests.post(
    f"https://bigquery.googleapis.com/bigquery/v2/projects/{project}/queries",
    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    json={"query": query1, "useLegacySql": False, "maximumBytesBilled": str(max_bytes)},
    timeout=30,
)

if resp.status_code != 200:
    print(f"  ❌ HTTP {resp.status_code}: {resp.text[:300]}")
    sys.exit(1)

data = resp.json()
rows = data.get("rows", [])
if not rows:
    print("  ❌ 验证查询未返回数据")
    sys.exit(1)
print(f"  ✅ {len(rows)} 条, Bytes billed: {int(data.get('totalBytesBilled', 0)):,}")
for row in rows:
    vals = [f.get("v", "") for f in row.get("f", [])]
    print(f"     ok={vals[0]}")

# ---- 4. 全文搜索查询 ----
print("\n[3/3] 全文搜索 (keyword: bluetooth, US design patents)...")
query2 = """
SELECT publication_number,
       (SELECT STRING_AGG(tl.text, ' ') FROM UNNEST(title_localized) tl WHERE tl.language = 'en') AS title,
       publication_date,
       CONCAT('https://patents.google.com/patent/', publication_number) AS url
FROM `patents-public-data.patents.publications`
WHERE EXISTS (SELECT 1 FROM UNNEST(title_localized) tl WHERE tl.language = 'en' AND search(tl.text, 'bluetooth'))
  AND country_code = 'US'
  AND (kind_code IN ('A1', 'A2', 'A', 'B1', 'B2') OR publication_number LIKE 'US-D%')
ORDER BY publication_date DESC
LIMIT 5
"""

resp = requests.post(
    f"https://bigquery.googleapis.com/bigquery/v2/projects/{project}/queries",
    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    json={"query": query2, "useLegacySql": False, "maximumBytesBilled": str(max_bytes)},
    timeout=30,
)

if resp.status_code != 200:
    print(f"  ❌ HTTP {resp.status_code}: {resp.text[:300]}")
    sys.exit(1)

data = resp.json()
rows = data.get("rows", [])
billed = int(data.get("totalBytesBilled", 0))
print(f"  ✅ {len(rows)} 条结果, Bytes billed: {billed:,} (约 {billed / 1e9:.2f} GB)")
for row in rows:
    vals = [f.get("v", "") for f in row.get("f", [])]
    print(f"     {vals[0]:20s} {(vals[1] or '')[:70]}")

print("\n" + "=" * 60)
print("✅ BigQuery 连接测试全部通过!")
print(f"   Google Patents 免费额度: 1TB/月")
print(f"   当前查询消耗: ~{billed / 1e9:.1f} GB/次")
