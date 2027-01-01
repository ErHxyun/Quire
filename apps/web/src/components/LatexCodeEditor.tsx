"use client";

import { useEffect, useMemo, useRef } from "react";

interface LatexCodeEditorProps {
  value: string;
  onChange: (next: string) => void;
  onSaveAndCompile: () => void;
  highlightLine?: number | null;
  readOnly?: boolean;
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function highlightLatexLine(line: string): string {
  // Split unescaped comment first so commands inside comments stay muted
  let commentIdx = -1;
  for (let i = 0; i < line.length; i++) {
    if (line[i] === "%" && (i === 0 || line[i - 1] !== "\\")) {
      commentIdx = i;
      break;
    }
  }
  const codePart = commentIdx >= 0 ? line.slice(0, commentIdx) : line;
  const commentPart = commentIdx >= 0 ? line.slice(commentIdx) : "";

  // Tokenize code part into inline math, LaTeX commands, braces, and plain text
  const tokenRe = /(\$[^$\n]+\$|\\[a-zA-Z@]+\*?|\\[\\{}%$&_#]|[{}[\]])/g;
  let out = "";
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = tokenRe.exec(codePart)) !== null) {
    if (m.index > last) {
      out += escapeHtml(codePart.slice(last, m.index));
    }
    const tok = m[0];
    const safe = escapeHtml(tok);
    if (tok.startsWith("$")) {
      out += `<span class="text-amber-800">${safe}</span>`;
    } else if (tok === "\\begin" || tok === "\\end") {
      out += `<span class="font-semibold text-indigo-700">${safe}</span>`;
    } else if (
      tok === "\\section" ||
      tok === "\\subsection" ||
      tok === "\\subsubsection" ||
      tok === "\\title" ||
      tok === "\\author" ||
      tok === "\\documentclass" ||
      tok === "\\journal" ||
      tok === "\\usepackage" ||
      tok === "\\input" ||
      tok === "\\include" ||
      tok === "\\bibliography" ||
      tok === "\\bibliographystyle"
    ) {
      out += `<span class="font-semibold text-blue-800">${safe}</span>`;
    } else if (tok.startsWith("\\cite") || tok === "\\ref" || tok === "\\label") {
      out += `<span class="text-emerald-800">${safe}</span>`;
    } else if (tok.startsWith("\\")) {
      out += `<span class="text-sky-800">${safe}</span>`;
    } else {
      out += `<span class="text-stone-400">${safe}</span>`;
    }
    last = m.index + tok.length;
  }
  if (last < codePart.length) {
    out += escapeHtml(codePart.slice(last));
  }
  if (commentPart) {
    out += `<span class="italic text-stone-400">${escapeHtml(commentPart)}</span>`;
  }
  return out || " ";
}

export function LatexCodeEditor({
  value,
  onChange,
  onSaveAndCompile,
  highlightLine,
  readOnly = false,
}: LatexCodeEditorProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const mirrorRef = useRef<HTMLPreElement | null>(null);
  const gutterRef = useRef<HTMLDivElement | null>(null);

  const lines = useMemo(() => value.split("\n"), [value]);
  const highlightedHtml = useMemo(
    () =>
      lines
        .map((ln, idx) => {
          const lineNo = idx + 1;
          const isHot = highlightLine === lineNo;
          const inner = highlightLatexLine(ln);
          return isHot
            ? `<span class="block -mx-3 bg-amber-100/70 px-3">${inner}</span>`
            : `<span class="block">${inner}</span>`;
        })
        .join(""),
    [lines, highlightLine]
  );

  // Jump viewport to error/warning line when user clicks a diagnostic
  useEffect(() => {
    if (!highlightLine || !textareaRef.current) return;
    const lineHeight = 20;
    const targetTop = Math.max(0, (highlightLine - 5) * lineHeight);
    textareaRef.current.scrollTop = targetTop;
    if (mirrorRef.current) mirrorRef.current.scrollTop = targetTop;
    if (gutterRef.current) gutterRef.current.scrollTop = targetTop;
  }, [highlightLine]);

  function handleScroll() {
    const ta = textareaRef.current;
    if (!ta) return;
    if (mirrorRef.current) {
      mirrorRef.current.scrollTop = ta.scrollTop;
      mirrorRef.current.scrollLeft = ta.scrollLeft;
    }
    if (gutterRef.current) {
      gutterRef.current.scrollTop = ta.scrollTop;
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      onSaveAndCompile();
      return;
    }
    if (e.key === "Tab" && !readOnly) {
      e.preventDefault();
      const ta = e.currentTarget;
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      const next = value.slice(0, start) + "  " + value.slice(end);
      onChange(next);
      requestAnimationFrame(() => {
        ta.selectionStart = ta.selectionEnd = start + 2;
      });
    }
  }

  return (
    <div className="relative flex min-h-0 flex-1 overflow-hidden bg-white font-mono text-[12.5px] leading-[20px]">
      {/* Synchronized line numbers */}
      <div
        ref={gutterRef}
        aria-hidden="true"
        className="tabular w-11 shrink-0 select-none overflow-hidden border-r border-black/[0.06] bg-paper/70 py-3 pr-2.5 text-right text-[11px] leading-[20px] text-subtle"
      >
        {lines.map((_, idx) => {
          const lineNo = idx + 1;
          const isHot = highlightLine === lineNo;
          return (
            <div
              key={lineNo}
              className={isHot ? "font-semibold text-amber-800" : undefined}
            >
              {lineNo}
            </div>
          );
        })}
      </div>

      {/* Layered syntax highlight mirror + transparent editable textarea */}
      <div className="relative min-w-0 flex-1 overflow-hidden">
        <pre
          ref={mirrorRef}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 m-0 overflow-hidden whitespace-pre px-3 py-3 font-mono text-[12.5px] leading-[20px] text-ink"
          dangerouslySetInnerHTML={{ __html: highlightedHtml }}
        />
        <textarea
          ref={textareaRef}
          value={value}
          readOnly={readOnly}
          spellCheck={false}
          autoCapitalize="off"
          autoComplete="off"
          autoCorrect="off"
          wrap="off"
          onChange={(e) => onChange(e.target.value)}
          onScroll={handleScroll}
          onKeyDown={handleKeyDown}
          aria-label="LaTeX source editor"
          className="relative h-full w-full resize-none overflow-auto bg-transparent px-3 py-3 font-mono text-[12.5px] leading-[20px] text-transparent caret-ink outline-none selection:bg-accent/20"
        />
      </div>
    </div>
  );
}
