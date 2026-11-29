import React from "react";

/**
 * Doctor portal layout segment.
 * The root layout (src/app/layout.tsx) already provides <html>, <body>,
 * AuthProvider, Navbar and Footer. This segment layout only wraps
 * doctor-specific pages with an optional container if needed.
 */
export default function DoctorLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <>{children}</>;
}
