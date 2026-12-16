"""Isolated JS AST reader for native-parser crash containment on Windows."""
from __future__ import annotations

import json
import sys

from .js_ast_extractor import JavaScriptAstAuditExtractor


def main() -> int:
    args = sys.argv[1:]
    source = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    extractor = JavaScriptAstAuditExtractor()
    if "--spans" in args:
        spans, _engine = extractor.extract_safe_sink_spans_from_source(source)
        payload: object = [list(item) for item in spans]
    elif "--validate" in args:
        valid, errors = extractor.validate_syntax_from_source(source)
        payload = {"valid": valid, "errors": errors}
    else:
        entries, _engine = extractor.extract_safe_sink_entries_from_source(source)
        payload = entries
    sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
