import "./globals.css";

import type { Metadata } from "next";
import { Roboto } from "next/font/google";
import type { ReactNode } from "react";

import { WorkspaceProvider } from "@/components/WorkspaceContext";
import { WorkspaceShell } from "@/components/WorkspaceShell";

const roboto = Roboto({
  subsets: ["latin"],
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
