import type { Metadata } from "next";
import { Fraunces } from "next/font/google";
import type { ReactNode } from "react";
import { SiteNav } from "@/components/site-nav";
import "./globals.css";

const ADOBE_FONTS_PROJECT = "fpm7tyt";

// Added by a script so a slow Adobe server cannot hold back the page. The fallback font shows meanwhile.
const LOAD_ADOBE_FONTS = `document.head.append(Object.assign(document.createElement("link"), {
  rel: "stylesheet", href: "https://use.typekit.net/${ADOBE_FONTS_PROJECT}.css" }))`;

const fallback = Fraunces({ subsets: ["latin"], axes: ["SOFT", "opsz"], variable: "--font-fallback" });

export const metadata: Metadata = {
  title: "Fireplace",
  description: "Maps, monitors and repairs external API integrations",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={fallback.variable}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: LOAD_ADOBE_FONTS }} />
      </head>
      <body>
        <SiteNav />
        <main>{children}</main>
      </body>
    </html>
  );
}
