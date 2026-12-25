#!/usr/bin/env python3
"""Check OpenKorabli/KorabliUnbound commits for changes affecting LKExperienceEnhancement .unbound mods."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

ZERO_SHA = "0" * 40
MAX_DIFF_LINES = 120
MAX_TITLE_LEN = 200
MAX_BODY_LEN = 58000


def normalize_newlines(text: str) -> str:
    """Normalize CRLF and CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _find_matching_close_paren(text: str, open_idx: int) -> Tuple[Optional[int], int]:
    """Return (close_paren_index, lines_crossed) for the '(' at open_idx, ignoring strings and # comments."""
    depth = 1
    i = open_idx + 1
    n = len(text)
    line_delta = 0
    in_quote: Optional[str] = None
    in_comment = False

    while i < n:
        ch = text[i]
        if ch == "\n":
            line_delta += 1
            if in_comment:
                in_comment = False
            i += 1
            continue
        if in_comment:
            i += 1
            continue
        if in_quote is not None:
            if ch == "\\" and i + 1 < n:
                if text[i + 1] == "\n":
                    line_delta += 1
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch == "#":
            in_comment = True
            i += 1
            continue
        if ch in ("'", '"'):
            in_quote = ch
            i += 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i, line_delta
        i += 1
    return None, line_delta


def extract_symbol_block(text: str, kind: str, name: str) -> Optional[Dict[str, Any]]:
    """Extract a top-level or nested `(def <kind> <name> ...)` S-expression block.

    Ignores matches inside `#` comments and single/double-quoted string literals.
    Returns `{"start_line": int, "end_line": int, "text": str}` (1-based lines) or None.
    """
    norm = normalize_newlines(text)
    header_re = re.compile(
        rf"\(\s*def\s+{re.escape(kind)}\s+{re.escape(name)}(?=[\s()#]|$)"
    )

    n = len(norm)
    i = 0
    line = 1
    in_quote: Optional[str] = None
    in_comment = False

    while i < n:
        ch = norm[i]
        if ch == "\n":
            line += 1
            if in_comment:
                in_comment = False
            i += 1
            continue
        if in_comment:
            i += 1
            continue
        if in_quote is not None:
            if ch == "\\" and i + 1 < n:
                if norm[i + 1] == "\n":
                    line += 1
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch == "#":
            in_comment = True
            i += 1
            continue
        if ch in ("'", '"'):
            in_quote = ch
            i += 1
            continue
        if ch == "(":
            m = header_re.match(norm, i)
            if m:
                close_idx, line_delta = _find_matching_close_paren(norm, i)
                if close_idx is None:
                    return None
                return {
                    "start_line": line,
                    "end_line": line + line_delta,
                    "text": norm[i : close_idx + 1],
                }
        i += 1
    return None


def _run_git(upstream_dir: Path, args: List[str], check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", *args],
        cwd=str(upstream_dir),
        capture_output=True,
        check=check,
    )


def _git_text(upstream_dir: Path, args: List[str], check: bool = True) -> str:
    proc = _run_git(upstream_dir, args, check=check)
    return proc.stdout.decode("utf-8", errors="replace").strip()


def resolve_commit_range(
    upstream_dir: Path,
    path_prefixes: List[str],
    head_sha: str = "",
    base_sha: str = "",
) -> Dict[str, str]:
    """Resolve full head/base commit SHAs and metadata for the upstream repo."""
    raw_head = head_sha.strip()
    if not raw_head:
        prefix_args = [p.rstrip("/") for p in path_prefixes if p.strip()]
        detected = ""
        if prefix_args:
            detected = _git_text(
                upstream_dir,
                ["log", "-n", "1", "--format=%H", "--", *prefix_args],
                check=False,
            )
        raw_head = detected or _git_text(upstream_dir, ["rev-parse", "HEAD"])

    full_head = _git_text(upstream_dir, ["rev-parse", "--verify", f"{raw_head}^{{commit}}"])

    raw_base = base_sha.strip()
    if not raw_base or raw_base == ZERO_SHA:
        parent_proc = _run_git(
            upstream_dir,
            ["rev-parse", "--verify", f"{full_head}~1^{{commit}}"],
            check=False,
        )
        full_base = (
            parent_proc.stdout.decode("utf-8", errors="replace").strip()
            if parent_proc.returncode == 0
            else ""
        )
    else:
        full_base = _git_text(upstream_dir, ["rev-parse", "--verify", f"{raw_base}^{{commit}}"])

    commit_subject = _git_text(upstream_dir, ["log", "-n", "1", "--format=%s", full_head])
    commit_date = _git_text(upstream_dir, ["log", "-n", "1", "--format=%cI", full_head])

    return {
        "head_sha": full_head,
        "base_sha": full_base,
        "commit_subject": commit_subject,
        "commit_date": commit_date,
    }


def read_upstream_file(
    upstream_dir: Path,
    sha: str,
    rel_path: str,
    path_prefixes: List[str],
) -> Tuple[Optional[str], Optional[str]]:
    """Read an upstream file trying each path prefix in order. Returns (repo_path, text) or (None, None)."""
    if not sha:
        return None, None
    rel = rel_path.replace("\\", "/").lstrip("/")
    for prefix in path_prefixes:
        norm_prefix = prefix.replace("\\", "/").lstrip("/")
        if norm_prefix and not norm_prefix.endswith("/"):
            norm_prefix += "/"
        candidate = f"{norm_prefix}{rel}"
        exists = _run_git(upstream_dir, ["cat-file", "-e", f"{sha}:{candidate}"], check=False)
        if exists.returncode == 0:
            blob = _run_git(upstream_dir, ["show", f"{sha}:{candidate}"], check=True)
            return candidate, normalize_newlines(blob.stdout.decode("utf-8", errors="replace"))
    return None, None


def _make_unified_diff(
    old_text: str,
    new_text: str,
    from_label: str,
    to_label: str,
    max_lines: int = MAX_DIFF_LINES,
) -> Tuple[str, bool]:
    lines = list(
        difflib.unified_diff(
            old_text.split("\n"),
            new_text.split("\n"),
            fromfile=from_label,
            tofile=to_label,
            n=3,
            lineterm="",
        )
    )
    truncated = False
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines.append("... (truncated, see full commit diff on GitHub)")
        truncated = True
    return "\n".join(lines), truncated


def analyze_watch_entry(
    entry: Dict[str, Any],
    base_repo_path: Optional[str],
    base_text: Optional[str],
    head_repo_path: Optional[str],
    head_text: Optional[str],
) -> Optional[Dict[str, Any]]:
    """Compare a single watched upstream file between base and head revisions."""
    if base_text is None and head_text is None:
        return None

    norm_base = normalize_newlines(base_text) if base_text is not None else None
    norm_head = normalize_newlines(head_text) if head_text is not None else None

    if norm_base is not None and norm_head is None:
        return {
            "mod_file": entry["mod_file"],
            "upstream_path": entry["upstream_path"],
            "base_repo_path": base_repo_path or "",
            "head_repo_path": "",
            "notes": entry.get("notes", ""),
            "status": "deleted",
            "severity": "direct",
            "symbols": [
                {"kind": s["kind"], "name": s["name"], "status": "removed", "diff": ""}
                for s in entry.get("symbols", [])
            ],
            "file_diff": "",
            "file_diff_truncated": False,
        }

    if norm_base is None and norm_head is not None:
        return {
            "mod_file": entry["mod_file"],
            "upstream_path": entry["upstream_path"],
            "base_repo_path": "",
            "head_repo_path": head_repo_path or "",
            "notes": entry.get("notes", ""),
            "status": "added",
            "severity": "direct",
            "symbols": [
                {"kind": s["kind"], "name": s["name"], "status": "added", "diff": ""}
                for s in entry.get("symbols", [])
            ],
            "file_diff": "",
            "file_diff_truncated": False,
        }

    assert norm_base is not None and norm_head is not None
    if norm_base == norm_head:
        return None

    sym_results: List[Dict[str, Any]] = []
    has_direct = False
    for sym in entry.get("symbols", []):
        kind = str(sym["kind"])
        name = str(sym["name"])
        old_blk = extract_symbol_block(norm_base, kind, name)
        new_blk = extract_symbol_block(norm_head, kind, name)
        if old_blk is None and new_blk is None:
            sym_status = "not_found"
            sym_diff = ""
        elif old_blk is not None and new_blk is None:
            sym_status = "removed"
            has_direct = True
            sym_diff, _ = _make_unified_diff(
                old_blk["text"], "", f"a/{name}", f"b/{name}", max_lines=MAX_DIFF_LINES
            )
        elif old_blk is None and new_blk is not None:
            sym_status = "added"
            has_direct = True
            sym_diff, _ = _make_unified_diff(
                "", new_blk["text"], f"a/{name}", f"b/{name}", max_lines=MAX_DIFF_LINES
            )
        else:
            assert old_blk is not None and new_blk is not None
            if old_blk["text"] == new_blk["text"]:
                sym_status = "unchanged"
                sym_diff = ""
            else:
                sym_status = "changed"
                has_direct = True
                sym_diff, _ = _make_unified_diff(
                    old_blk["text"],
                    new_blk["text"],
                    f"a/{name} (L{old_blk['start_line']}-L{old_blk['end_line']})",
                    f"b/{name} (L{new_blk['start_line']}-L{new_blk['end_line']})",
                    max_lines=MAX_DIFF_LINES,
                )
        sym_results.append(
            {
                "kind": kind,
                "name": name,
                "status": sym_status,
                "diff": sym_diff,
                "base_lines": f"L{old_blk['start_line']}-L{old_blk['end_line']}" if old_blk else "",
                "head_lines": f"L{new_blk['start_line']}-L{new_blk['end_line']}" if new_blk else "",
            }
        )

    file_diff, file_diff_truncated = _make_unified_diff(
        norm_base,
        norm_head,
        f"a/{base_repo_path or entry['upstream_path']}",
        f"b/{head_repo_path or entry['upstream_path']}",
        max_lines=MAX_DIFF_LINES,
    )

    return {
        "mod_file": entry["mod_file"],
        "upstream_path": entry["upstream_path"],
        "base_repo_path": base_repo_path or "",
        "head_repo_path": head_repo_path or "",
        "notes": entry.get("notes", ""),
        "status": "modified",
        "severity": "direct" if has_direct else "file_only",
        "symbols": sym_results,
        "file_diff": file_diff,
        "file_diff_truncated": file_diff_truncated,
    }


def load_watch_config(config_path: Path) -> Dict[str, Any]:
    """Load and validate upstream_watch.json."""
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    if cfg.get("schema_version") != 1:
        raise ValueError(f"Unsupported schema_version: {cfg.get('schema_version')!r}")
    for field in ("upstream_repo", "path_prefixes", "watches"):
        if field not in cfg:
            raise ValueError(f"Missing required field in {config_path}: {field}")
    if not isinstance(cfg["path_prefixes"], list) or not cfg["path_prefixes"]:
        raise ValueError("path_prefixes must be a non-empty list")
    if not isinstance(cfg["watches"], list) or not cfg["watches"]:
        raise ValueError("watches must be a non-empty list")
    return cfg


def build_report(
    config: Dict[str, Any],
    upstream_dir: Path,
    head_sha: str = "",
    base_sha: str = "",
) -> Dict[str, Any]:
    """Run upstream comparison and return a structured report dict."""
    prefixes: List[str] = [str(p) for p in config["path_prefixes"]]
    rev = resolve_commit_range(upstream_dir, prefixes, head_sha=head_sha, base_sha=base_sha)

    affected: List[Dict[str, Any]] = []
    if rev["base_sha"]:
        for entry in config["watches"]:
            base_path, base_text = read_upstream_file(
                upstream_dir, rev["base_sha"], entry["upstream_path"], prefixes
            )
            head_path, head_text = read_upstream_file(
                upstream_dir, rev["head_sha"], entry["upstream_path"], prefixes
            )
            diff_item = analyze_watch_entry(entry, base_path, base_text, head_path, head_text)
            if diff_item is not None:
                affected.append(diff_item)

    direct_count = sum(1 for item in affected if item["severity"] == "direct")
    return {
        "upstream_repo": config["upstream_repo"],
        "issue_label": config.get("issue_label", "upstream-unbound"),
        "head_sha": rev["head_sha"],
        "base_sha": rev["base_sha"],
        "commit_subject": rev["commit_subject"],
        "commit_date": rev["commit_date"],
        "watched_count": len(config["watches"]),
        "affected_count": len(affected),
        "direct_count": direct_count,
        "affected": affected,
    }


def _impact_badge(item: Dict[str, Any]) -> str:
    status = item["status"]
    if status == "deleted":
        return "🚨 上游文件已删除"
    if status == "added":
        return "🟢 上游文件新增"
    if item["severity"] == "direct":
        return "🔴 覆盖符号变更"
    return "🟡 同文件其他变更"


def _affected_symbols_summary(item: Dict[str, Any]) -> str:
    hit = [
        f"`{s['name']}` ({s['status']})"
        for s in item.get("symbols", [])
        if s["status"] in ("changed", "removed", "added")
    ]
    return ", ".join(hit) if hit else "—"


def _format_line_anchor(line_range: str) -> str:
    """Format 'L8-L8' as 'L8' and keep 'L27-L163' as 'L27-L163'."""
    raw = (line_range or "").strip()
    if not raw:
        return ""
    parts = raw.split("-", 1)
    if len(parts) == 2 and parts[0] == parts[1]:
        return parts[0]
    return raw


def _github_blob_url(upstream_repo: str, sha: str, repo_path: str, line_range: str = "") -> str:
    """Build a GitHub blob permalink pointing at a specific commit, path, and optional line range."""
    if not sha or not repo_path:
        return ""
    encoded = quote(repo_path.lstrip("/"), safe="/")
    anchor = _format_line_anchor(line_range)
    suffix = f"#{anchor}" if anchor else ""
    return f"https://github.com/{upstream_repo}/blob/{sha}/{encoded}{suffix}"


def render_issue(report: Dict[str, Any]) -> Tuple[str, str]:
    """Render GitHub Issue (title, body) from a report dict."""
    upstream_repo = report["upstream_repo"]
    head_sha = report["head_sha"]
    base_sha = report["base_sha"]
    short_head = head_sha[:8]
    subject = report["commit_subject"]
    affected = report["affected"]
    count = len(affected)

    title = f"[Upstream Unbound2] {subject} ({short_head}) — {count} file(s) affected"
    if len(title) > MAX_TITLE_LEN:
        title = title[: MAX_TITLE_LEN - 3] + "..."

    commit_url = f"https://github.com/{upstream_repo}/commit/{head_sha}"
    compare_url = (
        f"https://github.com/{upstream_repo}/compare/{base_sha}...{head_sha}"
        if base_sha
        else commit_url
    )

    lines: List[str] = [
        f"<!-- korabli-unbound-sha: {head_sha} -->",
        "",
        f"上游仓库 [`{upstream_repo}`](https://github.com/{upstream_repo}) 的最新变更涉及本仓库监控的 `.unbound` 文件，请检查对应模组是否需要同步调整。",
        "",
        f"- **提交**: [`{short_head}`]({commit_url}) — {subject}",
        f"- **对比**: [`{base_sha[:8]}...{short_head}`]({compare_url})" if base_sha else f"- **对比**: [`{short_head}`]({commit_url})",
        f"- **提交时间**: `{report['commit_date']}`",
        f"- **受影响文件**: `{count}` 个（其中覆盖符号直接变更/增删 `{report['direct_count']}` 个）",
        "",
        "## 影响总览",
        "",
        "| 本仓库模组文件 | 上游文件 | 影响级别 | 受影响符号 | 说明 |",
        "| --- | --- | --- | --- | --- |",
    ]
    item_links: List[Tuple[str, str]] = []
    for item in affected:
        mod_short = f"`{item['mod_file']}`"
        up_path = item["head_repo_path"] or item["base_repo_path"] or item["upstream_path"]
        before_url = _github_blob_url(upstream_repo, base_sha, item.get("base_repo_path", ""))
        after_url = _github_blob_url(upstream_repo, head_sha, item.get("head_repo_path", ""))
        item_links.append((before_url, after_url))

        nav_parts: List[str] = []
        if before_url:
            nav_parts.append(f"[改动前]({before_url})")
        if after_url:
            nav_parts.append(f"[改动后]({after_url})")
        up_col = f"`{up_path}` ({' / '.join(nav_parts)})" if nav_parts else f"`{up_path}`"

        lines.append(
            f"| {mod_short} | {up_col} | {_impact_badge(item)} | {_affected_symbols_summary(item)} | {item.get('notes', '')} |"
        )

    lines.extend(["", "## 检查清单", ""])
    for item in affected:
        lines.append(f"- [ ] 检查 `{item['mod_file']}`（{_impact_badge(item)}）")

    lines.extend(["", "## 变更详情", ""])
    header_body = "\n".join(lines) + "\n"
    detail_parts: List[str] = []
    truncated_notice = f"\n\n> ⚠️ 变更内容过长，已截断。请前往 [完整对比]({compare_url}) 查看。"

    current_len = len(header_body)
    was_body_truncated = False

    for item, (before_url, after_url) in zip(affected, item_links):
        section_lines: List[str] = [
            "<details>",
            f"<summary><b>{_impact_badge(item)}</b> — <code>{item['mod_file']}</code></summary>",
            "",
        ]
        detail_nav: List[str] = []
        if before_url:
            detail_nav.append(f"[改动前 (`{item['base_repo_path']}`)]({before_url})")
        if after_url:
            detail_nav.append(f"[改动后 (`{item['head_repo_path']}`)]({after_url})")
        if detail_nav:
            section_lines.append(f"> 查看上游文件：{' · '.join(detail_nav)}")
            section_lines.append("")

        if item["status"] == "deleted":
            section_lines.append(f"上游文件 `{item['base_repo_path']}` 在此次提交中被删除。")
        elif item["status"] == "added":
            section_lines.append(f"上游文件 `{item['head_repo_path']}` 在此次提交中新增。")
        else:
            direct_syms = [
                s for s in item.get("symbols", []) if s["status"] in ("changed", "removed", "added") and s.get("diff")
            ]
            if direct_syms:
                section_lines.append("### 覆盖符号 Diff")
                for sym in direct_syms:
                    sym_links: List[str] = []
                    base_lines = sym.get("base_lines", "")
                    head_lines = sym.get("head_lines", "")
                    if base_lines:
                        b_sym_url = _github_blob_url(upstream_repo, base_sha, item.get("base_repo_path", ""), base_lines)
                        if b_sym_url:
                            sym_links.append(f"[改动前 ({_format_line_anchor(base_lines)})]({b_sym_url})")
                    if head_lines:
                        h_sym_url = _github_blob_url(upstream_repo, head_sha, item.get("head_repo_path", ""), head_lines)
                        if h_sym_url:
                            sym_links.append(f"[改动后 ({_format_line_anchor(head_lines)})]({h_sym_url})")
                    sym_header = f"**`{sym['kind']} {sym['name']}`** (`{sym['status']}`)"
                    if sym_links:
                        sym_header += f" — {' / '.join(sym_links)}"
                    section_lines.extend(
                        [
                            "",
                            sym_header,
                            "```diff",
                            sym["diff"],
                            "```",
                        ]
                    )
                section_lines.append("")
            if item.get("file_diff"):
                section_lines.extend(
                    [
                        "### 文件级 Diff",
                        "```diff",
                        item["file_diff"],
                        "```",
                    ]
                )
        section_lines.extend(["", "</details>", ""])
        section_text = "\n".join(section_lines) + "\n"

        if current_len + len(section_text) + len(truncated_notice) > MAX_BODY_LEN:
            was_body_truncated = True
            break
        detail_parts.append(section_text)
        current_len += len(section_text)

    body = header_body + "".join(detail_parts)
    if was_body_truncated:
        body += truncated_notice
    if len(body) > MAX_BODY_LEN:
        body = body[: MAX_BODY_LEN - len(truncated_notice)] + truncated_notice
    return title, body


def write_github_output(path: Path, values: Dict[str, str]) -> None:
    """Append key-value pairs safely to GITHUB_OUTPUT."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        for k, v in values.items():
            clean = str(v).replace("\r", " ").replace("\n", " ")
            f.write(f"{k}={clean}\n")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Check upstream KorabliUnbound commits against watched .unbound files.")
    parser.add_argument("--config", default="upstream_watch.json", help="Path to upstream_watch.json")
    parser.add_argument("--repo-root", default=".", help="Path to LKExperienceEnhancement repo root")
    parser.add_argument("--upstream-dir", required=True, help="Path to cloned OpenKorabli/KorabliUnbound repo")
    parser.add_argument("--head-sha", default="", help="Optional target commit SHA (default: latest touching unbound2)")
    parser.add_argument("--base-sha", default="", help="Optional base commit SHA (default: head~1)")
    parser.add_argument("--report-out", default="", help="Write JSON report to this path")
    parser.add_argument("--issue-title-out", default="", help="Write Issue title to this path")
    parser.add_argument("--issue-body-out", default="", help="Write Issue markdown body to this path")
    parser.add_argument("--github-output", default="", help="Append step outputs to GITHUB_OUTPUT file")
    args = parser.parse_args(argv)

    config_path = Path(args.config)
    repo_root = Path(args.repo_root)
    upstream_dir = Path(args.upstream_dir)

    config = load_watch_config(config_path)
    for entry in config["watches"]:
        mod_path = repo_root / entry["mod_file"]
        if not mod_path.is_file():
            raise FileNotFoundError(f"Watched mod_file not found: {mod_path}")

    report = build_report(
        config=config,
        upstream_dir=upstream_dir,
        head_sha=args.head_sha,
        base_sha=args.base_sha,
    )
    title, body = render_issue(report) if report["affected_count"] > 0 else ("", "")

    if args.report_out:
        out_p = Path(args.report_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.issue_title_out and title:
        p = Path(args.issue_title_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(title, encoding="utf-8")

    if args.issue_body_out and body:
        p = Path(args.issue_body_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")

    if args.github_output:
        write_github_output(
            Path(args.github_output),
            {
                "affected_count": str(report["affected_count"]),
                "direct_count": str(report["direct_count"]),
                "head_sha": report["head_sha"],
                "base_sha": report["base_sha"],
                "commit_subject": report["commit_subject"],
                "issue_label": report["issue_label"],
                "issue_title": title,
            },
        )

    print(
        f"[check-unbound] head={report['head_sha'][:8]} base={report['base_sha'][:8] or '-'} "
        f"affected={report['affected_count']}/{report['watched_count']} direct={report['direct_count']}"
    )
    for item in report["affected"]:
        print(f"  - [{item['severity']}/{item['status']}] {item['mod_file']} <- {item['upstream_path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
