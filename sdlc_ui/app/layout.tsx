import "./globals.css";

import type { Metadata } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";

import { WorkspaceProvider } from "@/components/WorkspaceContext";
import { WorkspaceShell } from "@/components/WorkspaceShell";

// Roboto (variable weight, Latin; OFL-1.1) from the pinned @fontsource-variable/roboto package: the build fetches
// nothing beyond npm, and the font is served from this origin like every other asset.
const roboto = localFont({
  src: "../node_modules/@fontsource-variable/roboto/files/roboto-latin-wght-normal.woff2",
  weight: "100 900",
  style: "normal",
  variable: "--font-roboto",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Agentic SDLC",
  description: "Explore your knowledge, draft specifications, and run SDLC workflows with Agentic SDLC.",
};

// Keep CopilotKit's `.dark` class and our `data-theme` attribute in sync before first paint,
// respecting an explicit user toggle saved in localStorage and falling back to OS preference.
const THEME_SCRIPT = `(function(){try{var s=localStorage.getItem("sdlc_theme");var m=window.matchMedia("(prefers-color-scheme: dark)");function apply(d){document.documentElement.classList.toggle("dark",d);document.documentElement.dataset.theme=d?"dark":"light";}apply(s==="dark"?true:s==="light"?false:m.matches);m.addEventListener("change",function(e){if(!localStorage.getItem("sdlc_theme"))apply(e.matches);});}catch(e){}})();`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={roboto.variable} suppressHydrationWarning>
      <head>
        {/* a fixed string, no user data */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body>
        <WorkspaceProvider>
          <WorkspaceShell>{children}</WorkspaceShell>
        </WorkspaceProvider>
      </body>
    </html>
  );
}
