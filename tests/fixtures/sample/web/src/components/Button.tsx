import React from "react";

/** The app's primary button (design-system primitive). */
export function Button({ label }: { label: string }) {
  return <button>{label}</button>;
}

/** A row of buttons, evenly spaced. */
export const ButtonRow = ({ children }: { children: React.ReactNode }) => <div>{children}</div>;

export default function Fallback() {
  return null;
}
