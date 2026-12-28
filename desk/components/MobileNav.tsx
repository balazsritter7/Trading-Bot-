"use client";

type TabId = "overview" | "strategies" | "setups" | "news" | "macro" | "hyperliquid" | "vmaster" | "scanner";

const PRIMARY: { id: TabId; label: string }[] = [
  { id: "overview", label: "Áttekintés" },
  { id: "setups", label: "Setupok" },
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
