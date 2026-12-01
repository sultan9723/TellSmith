import type { Metadata } from "next";
import { DemoWorkspace } from "@/components/workspace/demo-workspace";

export const metadata: Metadata = { title: "Sample call · TellSmith" };

export default function DemoPage() {
  return <DemoWorkspace />;
}
