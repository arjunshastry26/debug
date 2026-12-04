import { useState, type ReactNode } from "react";
import { CopyButton } from "./CopyButton";
import { isEmptyValue } from "@/lib/format";

/** Collapsible, syntax-highlighted JSON tree. Strings keep their line breaks. */
export function JsonView({
  value,
  collapseDepth = 3,
  highlight,
}: {
  value: unknown;
  collapseDepth?: number;
  highlight?: string;
}) {
  return (
    <div className="font-mono text-[12px] leading-[1.55]">
      <JsonNode value={value} depth={0} collapseDepth={collapseDepth} highlight={highlight} />
    </div>
  );
}

function Highlighted({ text, highlight }: { text: string; highlight?: string }) {
  if (!highlight || highlight.length < 2) return <>{text}</>;
  const lower = text.toLowerCase();
  const needle = highlight.toLowerCase();
  const parts: ReactNode[] = [];
  let index = 0;
  let found = lower.indexOf(needle);
  while (found !== -1) {
    parts.push(text.slice(index, found));
    parts.push(
      <mark key={found} className="rounded-sm bg-warn/30 text-fg">
        {text.slice(found, found + needle.length)}
      </mark>,
    );
    index = found + needle.length;
    found = lower.indexOf(needle, index);
  }
  parts.push(text.slice(index));
  return <>{parts}</>;
}

function Primitive({ value, highlight }: { value: unknown; highlight?: string }) {
  if (value === null || value === undefined) return <span className="json-null">null</span>;
  if (typeof value === "string") {
    const multiline = value.includes("\n") || value.length > 120;
    return (
      <span className={`json-string ${multiline ? "whitespace-pre-wrap break-words" : "break-all"}`}>
        "<Highlighted text={value} highlight={highlight} />"
      </span>
    );
  }
  if (typeof value === "number") return <span className="json-number">{String(value)}</span>;
  if (typeof value === "boolean") return <span className="json-boolean">{String(value)}</span>;
  return <span>{String(value)}</span>;
}

function JsonNode({
  value,
  depth,
  collapseDepth,
  name,
  highlight,
}: {
  value: unknown;
  depth: number;
  collapseDepth: number;
  name?: string;
  highlight?: string;
}) {
  const isArray = Array.isArray(value);
  const isObject = value !== null && typeof value === "object";
  const entries: [string, unknown][] = isObject
    ? isArray
      ? (value as unknown[]).map((v, i) => [String(i), v])
      : Object.entries(value as Record<string, unknown>)
    : [];
  const [open, setOpen] = useState(depth < collapseDepth || entries.length <= 1);

  const label =
    name !== undefined ? (
      <span className="json-key">{isArray || /^\d+$/.test(name) ? name : `"${name}"`}</span>
    ) : null;

  if (!isObject) {
    return (
      <div className="pl-0">
        {label}
        {label && <span className="text-faint">: </span>}
        <Primitive value={value} highlight={highlight} />
      </div>
    );
  }

  const [openBr, closeBr] = isArray ? ["[", "]"] : ["{", "}"];
  if (entries.length === 0) {
    return (
      <div>
        {label}
        {label && <span className="text-faint">: </span>}
        <span className="text-faint">
          {openBr}
          {closeBr}
        </span>
      </div>
    );
  }
  return (
    <div>
      <button
        type="button"
        className="group -ml-3 inline-flex items-baseline text-left"
        onClick={() => setOpen((o) => !o)}
      >
        <span className="inline-block w-3 text-[9px] text-faint group-hover:text-fg">{open ? "▾" : "▸"}</span>
        {label}
        {label && <span className="text-faint">: </span>}
        <span className="text-faint">{openBr}</span>
        {!open && (
          <span className="text-faint">
            {" "}
            {entries.length} {isArray ? "items" : "keys"} {closeBr}
          </span>
        )}
      </button>
      {open && (
        <>
          <div className="ml-1 border-l border-line/70 pl-4">
            {entries.map(([key, child]) => (
              <JsonNode
                key={key}
                name={key}
                value={child}
                depth={depth + 1}
                collapseDepth={collapseDepth}
                highlight={highlight}
              />
            ))}
          </div>
          <span className="text-faint">{closeBr}</span>
        </>
      )}
    </div>
  );
}

/** A titled block for a recorded value, with copy-to-clipboard. */
export function ValueBlock({
  title,
  value,
  emptyText = "Not recorded",
  defaultOpen = true,
  asText = false,
  extra,
  highlight,
  tone,
}: {
  title: string;
  value: unknown;
  emptyText?: string;
  defaultOpen?: boolean;
  asText?: boolean;
  extra?: ReactNode;
  highlight?: string;
  tone?: "warn" | "err";
}) {
  const [open, setOpen] = useState(defaultOpen);
  const empty = isEmptyValue(value);
  const border = tone === "err" ? "border-err/40" : tone === "warn" ? "border-warn/40" : "border-line";
  return (
    <section className={`rounded border ${border} bg-panel-2`}>
      <header className="flex items-center gap-2 border-b border-line/60 px-2.5 py-1.5">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className="flex flex-1 items-center gap-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-fg"
        >
          <span className="w-2.5 text-[9px]">{open ? "▾" : "▸"}</span>
          {title}
          {empty && <span className="font-normal normal-case tracking-normal text-faint">— {emptyText}</span>}
        </button>
        {extra}
        {!empty && <CopyButton value={value} />}
      </header>
      {open && !empty && (
        <div className="max-h-[520px] overflow-auto px-3 py-2">
          {asText && typeof value === "string" ? (
            <pre className="whitespace-pre-wrap break-words font-mono text-[12px] leading-[1.55] text-fg">
              <Highlighted text={value} highlight={highlight} />
            </pre>
          ) : (
            <JsonView value={value} highlight={highlight} />
          )}
        </div>
      )}
    </section>
  );
}
