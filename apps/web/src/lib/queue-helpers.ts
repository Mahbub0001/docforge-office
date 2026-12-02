import {
  getDefaultOptionsForTool,
  getDefaultTargetForExtension,
  getFileExtension,
  TOOL_BY_ID,
} from "./tools";
import type {
  ActiveWorkbenchTool,
  QueueItem,
  ToolId,
} from "./types";

export function reorderQueueItems<T>(
  items: T[],
  fromIndex: number,
  toIndex: number
): T[] {
  if (
    fromIndex < 0 ||
    toIndex < 0 ||
    fromIndex >= items.length ||
    toIndex >= items.length ||
    fromIndex === toIndex
  ) {
    return items;
  }
  const next = [...items];
  const [moved] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  return next;
}

export function buildQueueItemFromFile(
  file: File,
  activeTool: ActiveWorkbenchTool,
  localId: string
): QueueItem {
  const ext = getFileExtension(file.name);
  const targetTool: ToolId | null =
    activeTool === "smart_convert"
      ? getDefaultTargetForExtension(ext)
      : activeTool;

  return {
    localId,
    file,
    filename: file.name,
    sizeBytes: file.size,
    detectedFormat: ext || "file",
    targetTool,
    options: getDefaultOptionsForTool(targetTool),
    inspecting: false,
    inspection: null,
    status: "staged",
    progress: 0,
    warnings: [],
  };
}

export function isFileAcceptedByTool(
  filename: string,
  activeTool: ActiveWorkbenchTool
): boolean {
  const ext = getFileExtension(filename);
  if (activeTool === "smart_convert") {
    return getDefaultTargetForExtension(ext) !== null;
  }
  const def = TOOL_BY_ID[activeTool];
  return def.acceptedExtensions.includes(ext);
}
