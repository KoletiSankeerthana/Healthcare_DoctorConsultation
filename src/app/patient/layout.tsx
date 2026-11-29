import React from "react";

/**
 * Patient portal layout segment.
 * The root layout (src/app/layout.tsx) already provides <html>, <body>,
 * AuthProvider, Navbar and Footer. This segment layout only wraps
 * patient-specific pages with an optional container if needed.
 */
export default function PatientLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <>{children}</>;
}
