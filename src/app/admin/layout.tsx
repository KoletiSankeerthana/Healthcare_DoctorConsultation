import React from "react";

/**
 * Admin portal segment layout.
 * The root layout (src/app/layout.tsx) already provides <html>, <body>,
 * AuthProvider, Navbar, and Footer. This segment layout wraps admin pages.
 */
export default function AdminLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <>{children}</>;
}
