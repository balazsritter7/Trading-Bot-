"use client";

type TabId = "overview" | "strategies" | "news" | "macro" | "hyperliquid" | "vmaster" | "scanner";

const PRIMARY: { id: TabId; label: string }[] = [
  { id: "overview", label: "Áttekintés" },
  { id: "strategies", label: "Stratégiák" },
  { id: "scanner", label: "Szkenner" },
  { id: "macro", label: "Makró" },
  { id: "news", label: "Hírek" },
];

function isActive(tab: TabId, id: TabId): boolean {
  if (id === "strategies") return tab === "strategies" || tab === "hyperliquid" || tab === "vmaster";
  return tab === id;
}

export function MobileNav({ tab, onTab }: { tab: TabId; onTab: (tab: TabId) => void }) {
  return (
    <nav className="bottom-nav" aria-label="Fő navigáció">
      {PRIMARY.map((item) => (
        <button
          key={item.id}
          className={`bottom-nav-btn ${isActive(tab, item.id) ? "active" : ""}`}
          onClick={() => onTab(item.id)}
        >
          {item.label}
        </button>
      ))}
    </nav>
  );
}
