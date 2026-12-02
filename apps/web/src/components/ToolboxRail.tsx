"use client";

import { useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  FileText,
  FolderKanban,
  Layers,
  Minimize2,
  Presentation,
  Scissors,
  Sparkles,
  Table2,
  Image as ImageIcon,
} from "lucide-react";
import { TOOL_REGISTRY, type ToolDefinition } from "@/lib/tools";
import type { ActiveWorkbenchTool, ToolId } from "@/lib/types";

interface ToolboxRailProps {
  activeTool: ActiveWorkbenchTool;
  onSelectTool: (tool: ActiveWorkbenchTool) => void;
}

const SECTIONS: {
  id: ToolDefinition["category"];
  title: string;
}[] = [
  { id: "documents", title: "Documents" },
  { id: "office_images", title: "Office and images" },
  { id: "pdf_utils", title: "PDF utilities" },
];

function getToolIcon(id: ActiveWorkbenchTool) {
  switch (id) {
    case "smart_convert":
      return Sparkles;
    case "docx_to_pdf":
    case "pdf_to_docx":
      return FileText;
    case "docx_to_pptx":
    case "pdf_to_pptx":
    case "pptx_to_pdf":
      return Presentation;
    case "xlsx_to_pdf":
      return Table2;
    case "images_to_pdf":
    case "pdf_to_images":
      return ImageIcon;
    case "merge_pdf":
      return Layers;
    case "split_pdf":
      return Scissors;
    case "compress_pdf":
      return Minimize2;
  }
}

function ToolLabel({ tool }: { tool: ToolDefinition }) {
  if (tool.fromLabel && tool.toLabel) {
    return (
      <span className="inline-flex items-center gap-1.5" aria-hidden="true">
        <span>{tool.fromLabel}</span>
        <ArrowRight className="h-3.5 w-3.5 opacity-70" />
        <span>{tool.toLabel}</span>
      </span>
    );
  }
  return <span>{tool.label}</span>;
}

export function ToolboxRail({ activeTool, onSelectTool }: ToolboxRailProps) {
  const [mobileOpen, setMobileOpen] = useState(false);

  const activeLabel =
    activeTool === "smart_convert"
      ? "Smart Convert"
      : TOOL_REGISTRY.find((t) => t.id === activeTool)?.label || "Smart Convert";

  const handleSelect = (tool: ActiveWorkbenchTool) => {
    onSelectTool(tool);
    setMobileOpen(false);
  };

  const renderRailContent = () => (
    <div className="space-y-5">
      <div>
        <button
          type="button"
          onClick={() => handleSelect("smart_convert")}
          aria-current={activeTool === "smart_convert" ? "page" : undefined}
          className={`flex min-h-[44px] w-full items-center gap-2.5 rounded-md border px-3 py-2 text-left text-sm font-semibold transition-colors ${
            activeTool === "smart_convert"
              ? "border-[var(--accent-primary)] bg-[var(--accent-tint)] text-[var(--accent-primary)]"
              : "border-transparent text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]"
          }`}
        >
          <Sparkles className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>Smart Convert</span>
        </button>
      </div>

      {SECTIONS.map((section) => {
        const items = TOOL_REGISTRY.filter((t) => t.category === section.id);
        return (
          <div key={section.id} className="space-y-1">
            <div className="px-3 pb-1 text-xs font-semibold text-[var(--ink-secondary)]">
              {section.title}
            </div>
            <ul className="space-y-0.5" role="list">
              {items.map((tool) => {
                const Icon = getToolIcon(tool.id);
                const selected = activeTool === tool.id;
                return (
                  <li key={tool.id}>
                    <button
                      type="button"
                      onClick={() => handleSelect(tool.id as ToolId)}
                      aria-label={tool.label}
                      aria-current={selected ? "page" : undefined}
                      className={`flex min-h-[44px] w-full items-center gap-2.5 rounded-md border-l-2 px-3 py-2 text-left text-sm font-medium transition-colors ${
                        selected
                          ? "border-l-[var(--accent-primary)] bg-[var(--accent-tint)] font-semibold text-[var(--accent-primary)]"
                          : "border-l-transparent text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]"
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0 opacity-85" aria-hidden="true" />
                      <ToolLabel tool={tool} />
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </div>
  );

  return (
    <aside aria-label="Document toolbox" className="lg:w-[240px] lg:shrink-0">
      {/* Mobile / Tablet collapsed switcher */}
      <div className="mb-4 lg:hidden">
        <button
          type="button"
          onClick={() => setMobileOpen((prev) => !prev)}
          aria-expanded={mobileOpen}
          className="flex min-h-[44px] w-full items-center justify-between rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3.5 py-2.5 text-sm font-semibold text-[var(--ink-primary)]"
        >
          <span className="inline-flex items-center gap-2">
            <FolderKanban className="h-4 w-4 text-[var(--accent-primary)]" aria-hidden="true" />
            <span>Tool: {activeLabel}</span>
          </span>
          <ChevronDown
            className={`h-4 w-4 text-[var(--ink-secondary)] transition-transform ${
              mobileOpen ? "rotate-180" : ""
            }`}
            aria-hidden="true"
          />
        </button>

        {mobileOpen && (
          <div className="mt-2 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-3">
            {renderRailContent()}
          </div>
        )}
      </div>

      {/* Desktop 240px fixed rail */}
      <nav className="hidden rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-3 lg:sticky lg:top-[76px] lg:block">
        {renderRailContent()}
      </nav>
    </aside>
  );
}
