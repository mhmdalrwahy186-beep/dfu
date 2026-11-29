"use client";
import { Shell } from "@/components/shell";
import { EventsProvider } from "@/lib/events";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <EventsProvider><Shell>{children}</Shell></EventsProvider>;
}
