import { useState } from "react";
import { toText } from "@/lib/format";

export function CopyButton({ value, label = "Copy" }: { value: unknown; label?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    const text = toText(value);
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1200);
  };
  return (
    <button
      type="button"
      onClick={copy}
      className="rounded border border-line px-1.5 py-0.5 text-[10px] text-muted hover:border-line-strong hover:text-fg"
      title="Copy to clipboard"
    >
      {copied ? "Copied" : label}
    </button>
  );
}
