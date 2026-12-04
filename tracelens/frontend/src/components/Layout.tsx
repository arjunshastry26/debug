import { NavLink, Outlet, useLocation } from "react-router-dom";

const NAV = [
  { to: "/traces", label: "Traces", icon: "M4 6h16M4 12h16M4 18h10" },
  { to: "/rag", label: "RAG", icon: "M5 5h6v6H5zM13 13h6v6h-6zM11 8h4a2 2 0 012 2v3" },
  { to: "/guide", label: "Guide", icon: "M6 4h9l3 3v13H6zM9 10h6M9 14h6" },
];

export function Layout() {
  const location = useLocation();
  return (
    <div className="flex h-full">
      <nav className="flex w-[52px] shrink-0 flex-col items-center gap-1 border-r border-line bg-panel py-2">
        <NavLink to="/traces" className="mb-2 flex h-8 w-8 items-center justify-center" title="TraceLens">
          <img src="/favicon.svg" alt="TraceLens" className="h-7 w-7" />
        </NavLink>
        {NAV.map((item) => {
          const active =
            location.pathname.startsWith(item.to) ||
            (item.to === "/traces" && location.pathname.startsWith("/trace/"));
          return (
            <NavLink
              key={item.to}
              to={item.to}
              title={item.label}
              className={`flex w-11 flex-col items-center gap-0.5 rounded py-1.5 text-[9.5px] ${
                active ? "bg-raised text-fg" : "text-muted hover:bg-panel-2 hover:text-fg"
              }`}
            >
              <svg viewBox="0 0 24 24" className="h-[18px] w-[18px]" fill="none" stroke="currentColor" strokeWidth={1.7}>
                <path d={item.icon} strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              {item.label}
            </NavLink>
          );
        })}
      </nav>
      <main className="min-w-0 flex-1">
        <Outlet />
      </main>
    </div>
  );
}
