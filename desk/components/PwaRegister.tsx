"use client";

import { useEffect } from "react";

export function PwaRegister() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    void navigator.serviceWorker.register("/sw.js").catch((error: unknown) => {
      console.error("service worker registration failed", error instanceof Error ? error.message : "unknown");
    });
  }, []);

  return null;
}
