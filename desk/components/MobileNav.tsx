"use client";

type TabId = "overview" | "strategies" | "news" | "macro" | "hyperliquid" | "vmaster" | "scanner";

const PRIMARY: { id: TabId; label: string; icon: string }[] = [
  { id: "overview", label: "Kezdő", icon: "⌂" },
  { id: "scanner", label: "Szkenner", icon: "◉" },
  { id: "news", label: "Hírek", icon: "✉" },
  { id: "hyperliquid", label: "Kriptó", icon: "◈" },
];

const MORE: { id: TabId; label: string }[] = [
  { id: "strategies", label: "Stratégiák" },
  { id: "macro", label: "Makró" },
  { id: "vmaster", label: "V-Master" },
];

export function MobileNav({
  tab,
  moreOpen,
  onTab,
  onMore,
}: {
  tab: TabId;
  moreOpen: boolean;
  onTab: (tab: TabId) => void;
  onMore: () => void;
}) {
  const moreActive = MORE.some((item) => item.id === tab);
  return (
    <>
      {moreOpen ? (
        <div className="more-sheet" role="dialog" aria-label="További oldalak">
          <p className="micro">További oldalak</p>
          <div className="more-pills">
            {MORE.map((item) => (
              <button
                key={item.id}
                className={`more-pill ${tab === item.id ? "active" : ""}`}
                onClick={() => onTab(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
      ) : null}
      <nav className="bottom-nav" aria-label="Fő navigáció">
        {PRIMARY.map((item) => (
          <button
            key={item.id}
            className={`bottom-nav-btn ${tab === item.id ? "active" : ""}`}
            onClick={() => onTab(item.id)}
          >
            <span aria-hidden="true">{item.icon}</span>
            {item.label}
          </button>
        ))}
        <button className={`bottom-nav-btn ${moreActive || moreOpen ? "active" : ""}`} onClick={onMore}>
          <span aria-hidden="true">☰</span>
          Több
        </button>
      </nav>
    </>
  );
}
