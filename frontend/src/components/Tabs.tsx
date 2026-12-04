import type { ReactNode } from "react";

export interface TabDef {
  id: string;
  label: ReactNode;
  badge?: ReactNode;
  hidden?: boolean;
}

export function Tabs({
  tabs,
  active,
  onChange,
  size = "sm",
}: {
  tabs: TabDef[];
  active: string;
  onChange: (id: string) => void;
  size?: "sm" | "xs";
}) {
  return (
    <div className="flex items-stretch gap-0.5 overflow-x-auto border-b border-line px-2">
      {tabs
        .filter((t) => !t.hidden)
        .map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => onChange(tab.id)}
            className={`flex shrink-0 items-center gap-1.5 border-b-2 px-2 ${
              size === "sm" ? "py-2 text-[12px]" : "py-1.5 text-[11px]"
            } ${
              active === tab.id
                ? "border-accent text-fg"
                : "border-transparent text-muted hover:text-fg"
            }`}
          >
            {tab.label}
            {tab.badge}
          </button>
        ))}
    </div>
  );
}
