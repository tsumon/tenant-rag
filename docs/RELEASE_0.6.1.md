## tenant-rag 0.6.1

This patch release updates the installation verification guide and adds a
reproducible, offline long-document retrieval comparison. No runtime,
retrieval default, API, database schema, or dependency changes.

- SciFact (300 questions): whole-document → chunked Recall@3 **0.6202 → 0.6492**.
- Reduced Chinese T2Retrieval (128 questions): **0.5029 → 0.4810**.
- Raw vector matrix sizes grew about **3.5×** and **5.4×** respectively.
  Chunking remains an opt-in evaluation, not a new runtime default.

See the [method, costs and paired results](https://github.com/tsumon/tenant-rag/blob/v0.6.1/eval/public-study/README.md#paired-results-2026-12-13).

### Install and verify

Download these **six attached assets** into an empty directory:
`tenant_rag-0.6.1-py3-none-any.whl`, `tenant_rag-0.6.1.tar.gz`,
`offline-eval.json`, `evidence-verification.txt`, `SOURCE_COMMIT.txt`,
and `SHA256SUMS`. Do not include GitHub's auto-generated Source code
archives.

Clone the release tag, then compare the full SHA from the release's linked
commit with the checkout and the bundled provenance:

```bash
git clone --depth 1 --branch v0.6.1 https://github.com/tsumon/tenant-rag.git tenant-rag-v0.6.1
cd tenant-rag-v0.6.1
asset_dir="/absolute/path/to/downloaded-assets"
release_commit="FULL_COMMIT_SHA_FROM_GITHUB_RELEASE"
test "$(git rev-parse HEAD)" = "$release_commit" &&
  python3 scripts/verify_release_download.py "$asset_dir" "$release_commit" 0.6.1
```

After verification succeeds, install the wheel:

```bash
python3 -m pip install "$asset_dir/tenant_rag-0.6.1-py3-none-any.whl"
# Or install the optional enterprise server:
python3 -m pip install "$asset_dir/tenant_rag-0.6.1-py3-none-any.whl[enterprise]"
```

Requires Python 3.10+ with SQLite FTS5 and the trigram tokenizer.
Distribution is through GitHub Releases, not PyPI.
