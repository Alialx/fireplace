"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

/** The home page uses the stockings instead. */
export function SiteNav() {
  if (usePathname() === "/") return null;
  return (
    <nav aria-label="Main">
      <Link href="/">Fireplace</Link>
      <Link href="/dependencies">Dependency Explorer</Link>
      <Link href="/impact">Change Impact</Link>
      <Link href="/repairs">Repair History</Link>
    </nav>
  );
}
