"use client";

type TabId = "overview" | "strategies" | "setups" | "news" | "macro" | "hyperliquid" | "vmaster" | "scanner";

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "Áttekintés" },
  { id: "hyperliquid", label: "Hyperliquid" },
  { id: "vmaster", label: "V-Master" },
  { id: "scanner", label: "Szkenner" },
  { id: "setups", label: "Setupok" },
  { id: "strategies", label: "Stratégiák" },
  { id: "news", label: "Hírek" },
  { id: "macro", label: "Makró" },
];

function isActive(tab: TabId, id: TabId): boolean {
  if (id === "strategies") return tab === "strategies";
  return tab === id;
}

export function MobileNav({ tab, onTab }: { tab: TabId; onTab: (tab: TabId) => void }) {
  return (
    <nav className="bottom-nav" aria-label="Fő navigáció">
      {TABS.map((item) => (
        <button
          key={item.id}
          className={`bottom-nav-btn ${isActive(tab, item.id) ? "active" : ""}`}
          onClick={() => {
            onTab(item.id);
            window.scrollTo({ top: 0, behavior: "smooth" });
          }}
        >
          {item.label}
        </button>
      ))}
    </nav>
  );
}
