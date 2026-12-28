import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "Fireplace",
  description: "Maps, monitors and repairs external API integrations",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <nav aria-label="Main">
          <Link href="/">Fireplace</Link>
          <Link href="/dependencies">Dependency Explorer</Link>
          <Link href="/impact">Change Impact</Link>
          <Link href="/repairs">Repair History</Link>
        </nav>
        <main>{children}</main>
      </body>
    </html>
  );
}
