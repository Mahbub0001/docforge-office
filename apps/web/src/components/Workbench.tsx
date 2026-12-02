"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  CheckCircle2,
  Download,
  Eye,
  Play,
  Trash,
} from "lucide-react";
import { docforgeClient } from "@/lib/api-client";
import {
  buildQueueItemFromFile,
  isFileAcceptedByTool,
  reorderQueueItems,
} from "@/lib/queue-helpers";
import {
  getDefaultOptionsForTool,
  getDefaultTargetForExtension,
  TOOL_BY_ID,
  TOOL_REGISTRY,
} from "@/lib/tools";
import type {
  ActiveWorkbenchTool,
  BatchRecord,
  CapabilitiesResponse,
  ConversionOptions,
  JobRecord,
  PreviewResponse,
  QueueItem,
  StorageMode,
  ToolId,
} from "@/lib/types";
import {
  formatBytes,
  validatePageRanges,
  validateUploadSize,
} from "@/lib/validators";
import { DropzoneStage } from "./DropzoneStage";
import { ItemOptionsDrawer } from "./ItemOptionsDrawer";
import { PreviewDrawer } from "./PreviewDrawer";
import { QueueItemCard } from "./QueueItemCard";
import { ToolboxRail } from "./ToolboxRail";
import { TopBar } from "./TopBar";

const ALL_ACCEPTED =
  ".docx,.doc,.pptx,.ppt,.xlsx,.xls,.pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff,image/*";

function createLocalId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `item-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function Workbench() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [capabilities, setCapabilities] = useState<CapabilitiesResponse | null>(null);
  const [capabilitiesError, setCapabilitiesError] = useState<string | null>(null);

  const [activeTool, setActiveTool] = useState<ActiveWorkbenchTool>("smart_convert");
  const [items, setItems] = useState<QueueItem[]>([]);
  const [combinedOptions, setCombinedOptions] = useState<ConversionOptions>({});
  const [combinedResult, setCombinedResult] = useState<{
    batchId?: string;
    job?: JobRecord;
    memoryBlob?: Blob;
    memoryDownloadUrl?: string;
    outputFilename?: string;
    outputContentType?: string;
    outputSizeBytes?: number;
    warnings?: string[];
    stats?: PreviewResponse["stats"];
    error?: string | null;
    running?: boolean;
  } | null>(null);

  const [sizeRejections, setSizeRejections] = useState<string[]>([]);
  const [isRunningBatch, setIsRunningBatch] = useState(false);
  const [activeBatchIds, setActiveBatchIds] = useState<string[]>([]);
  const [batchExpiresAt, setBatchExpiresAt] = useState<number | null>(null);
  const [wipeSecondsRemaining, setWipeSecondsRemaining] = useState<number | null>(null);
  const [wiping, setWiping] = useState(false);

  // Preview drawer state
  const [previewState, setPreviewState] = useState<{
    open: boolean;
    loading: boolean;
    error: string | null;
    preview: PreviewResponse | null;
    downloadUrl: string | null;
    filename: string;
  }>({
    open: false,
    loading: false,
    error: null,
    preview: null,
    downloadUrl: null,
    filename: "",
  });

  const sseCleanupRef = useRef<(() => void)[]>([]);

  const storageMode: StorageMode = capabilities?.storage_mode ?? "local";
  const maxFileMb = capabilities?.max_file_mb ?? 100;

  useEffect(() => {
    const isDark = document.documentElement.classList.contains("dark");
    setTheme(isDark ? "dark" : "light");

    let cancelled = false;
    docforgeClient
      .fetchCapabilities()
      .then((cap) => {
        if (!cancelled) {
          setCapabilities(cap);
          setCapabilitiesError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setCapabilitiesError(
            err instanceof Error ? err.message : "Could not reach conversion engine"
          );
        }
      });

    return () => {
      cancelled = true;
      for (const stop of sseCleanupRef.current) {
        stop();
      }
    };
  }, []);

  useEffect(() => {
    if (!batchExpiresAt) {
      setWipeSecondsRemaining(null);
      return;
    }
    const tick = () => {
      const remaining = Math.max(0, Math.floor(batchExpiresAt - Date.now() / 1000));
      setWipeSecondsRemaining(remaining);
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [batchExpiresAt]);

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    if (next === "dark") {
      document.documentElement.classList.add("dark");
    } else {
      document.documentElement.classList.remove("dark");
    }
    try {
      localStorage.setItem("docforge-theme", next);
    } catch {
      // ignore storage failure
    }
  };

  const activeToolDef =
    activeTool === "smart_convert" ? null : TOOL_BY_ID[activeTool];
  const isCombinedTool = Boolean(activeToolDef?.multiFileCombined);
  const isReorderable =
    activeTool === "merge_pdf" || activeTool === "images_to_pdf";

  const handleSelectTool = (nextTool: ActiveWorkbenchTool) => {
    const wasCombined =
      activeTool !== "smart_convert" && Boolean(TOOL_BY_ID[activeTool].multiFileCombined);
    setActiveTool(nextTool);
    setSizeRejections([]);
    setCombinedResult(null);

    if (nextTool === "smart_convert") {
      setItems((prev) =>
        prev.map((it) => {
          const compatibleTarget =
            it.targetTool && it.targetTool !== "merge_pdf"
              ? it.targetTool
              : getDefaultTargetForExtension(it.detectedFormat);
          if (!wasCombined && it.targetTool === compatibleTarget) {
            return it;
          }
          return {
            ...it,
            targetTool: compatibleTarget,
            options: getDefaultOptionsForTool(compatibleTarget),
            status:
              it.inspection?.is_encrypted &&
              it.inspection.encryption_kind !== "legacy_office"
                ? "needs_password"
                : "staged",
            progress: 0,
            error: null,
          };
        })
      );
      return;
    }

    setCombinedOptions(getDefaultOptionsForTool(nextTool));
    setItems((prev) => {
      const kept: QueueItem[] = [];
      for (const it of prev) {
        if (!isFileAcceptedByTool(it.filename, nextTool)) {
          if (it.memoryDownloadUrl) {
            URL.revokeObjectURL(it.memoryDownloadUrl);
          }
          continue;
        }
        kept.push({
          ...it,
          targetTool: nextTool,
          options: getDefaultOptionsForTool(nextTool),
          status:
            it.inspection?.is_encrypted &&
            it.inspection.encryption_kind !== "legacy_office"
              ? "needs_password"
              : "staged",
          progress: 0,
          error: null,
        });
      }
      return kept;
    });
  };

  const handleFilesAdded = useCallback(
    async (rawFiles: File[]) => {
      const rejections: string[] = [];
      const accepted: QueueItem[] = [];

      for (const file of rawFiles) {
        const sizeCheck = validateUploadSize(file.size, storageMode, maxFileMb);
        if (!sizeCheck.allowed) {
          rejections.push(`${file.name}: ${sizeCheck.reason}`);
          continue;
        }
        if (!isFileAcceptedByTool(file.name, activeTool)) {
          const toolLabel =
            activeTool === "smart_convert"
              ? "Smart Convert"
              : TOOL_BY_ID[activeTool].label;
          rejections.push(
            `${file.name} is not supported by ${toolLabel}.`
          );
          continue;
        }
        const item = buildQueueItemFromFile(file, activeTool, createLocalId());
        item.inspecting = true;
        if (activeTool !== "smart_convert" && !isCombinedTool) {
          item.options = { ...combinedOptions };
        }
        accepted.push(item);
      }

      if (rejections.length > 0) {
        setSizeRejections(rejections);
      } else {
        setSizeRejections([]);
      }

      if (accepted.length === 0) return;

      setItems((prev) => [...prev, ...accepted]);
      setCombinedResult(null);

      try {
        const { results, blobUrls } = await docforgeClient.inspectFiles(
          accepted.map((a) => a.file),
          storageMode
        );
        setItems((prev) =>
          prev.map((existing) => {
            const idx = accepted.findIndex((a) => a.localId === existing.localId);
            if (idx === -1) return existing;
            const info = results[idx];
            const blobUrl = blobUrls[idx];
            if (!info) {
              return { ...existing, inspecting: false, blobUrl };
            }
            const nextFormat = info.detected_format || existing.detectedFormat;
            const nextOptions = { ...existing.options };
            if (
              info.pdf_type === "scanned" &&
              (existing.targetTool === "pdf_to_docx" ||
                existing.targetTool === "pdf_to_pptx")
            ) {
              nextOptions.ocr_enabled = true;
              nextOptions.ocr_language = capabilities?.ocr.tesseract_ben
                ? "ben+eng"
                : "eng";
            }
            return {
              ...existing,
              inspecting: false,
              blobUrl,
              detectedFormat: nextFormat,
              inspection: info,
              options: nextOptions,
              status:
                info.is_encrypted && info.encryption_kind !== "legacy_office"
                  ? "needs_password"
                  : existing.status,
              error: info.is_valid
                ? existing.error
                : info.unsupported_reason || info.error || "Invalid file",
            };
          })
        );
      } catch (err) {
        const message =
          err instanceof Error ? err.message : "Pre-flight inspection failed";
        setItems((prev) =>
          prev.map((existing) =>
            accepted.some((a) => a.localId === existing.localId)
              ? {
                  ...existing,
                  inspecting: false,
                  warnings: [...existing.warnings, message],
                }
              : existing
          )
        );
      }
    },
    [activeTool, capabilities, combinedOptions, isCombinedTool, maxFileMb, storageMode]
  );

  const applyBatchToItems = useCallback(
    (batch: BatchRecord, orderedLocalIds: string[], combinedMode: boolean) => {
      if (batch.expires_at) {
        setBatchExpiresAt(batch.expires_at);
      }

      if (combinedMode) {
        const job = batch.jobs[0];
        if (!job) return;
        setCombinedResult((prev) => ({
          ...prev,
          batchId: batch.batch_id,
          job,
          outputFilename: job.output_filename || undefined,
          outputContentType: job.output_content_type || undefined,
          outputSizeBytes: job.output_size_bytes ?? undefined,
          warnings: job.warnings || [],
          stats: job.stats,
          error: job.error || null,
          running:
            job.status === "queued" ||
            job.status === "inspecting" ||
            job.status === "running",
        }));

        if (
          job.status === "needs_password" &&
          typeof job.needs_password_file_index === "number"
        ) {
          const targetLocalId = orderedLocalIds[job.needs_password_file_index];
          setItems((prev) =>
            prev.map((it) =>
              it.localId === targetLocalId
                ? {
                    ...it,
                    backendBatchId: batch.batch_id,
                    backendJobId: job.job_id,
                    status: "needs_password",
                    passwordError: job.error || "Password required.",
                  }
                : it
            )
          );
        } else if (job.status === "completed") {
          setItems((prev) =>
            prev.map((it) =>
              orderedLocalIds.includes(it.localId)
                ? {
                    ...it,
                    backendBatchId: batch.batch_id,
                    backendJobId: job.job_id,
                    status: "completed",
                    progress: 100,
                    passwordError: null,
                  }
                : it
            )
          );
        }
        return;
      }

      setItems((prev) =>
        prev.map((it) => {
          const idx = orderedLocalIds.indexOf(it.localId);
          if (idx === -1) return it;
          const job = batch.jobs[idx];
          if (!job) return it;
          return {
            ...it,
            backendBatchId: batch.batch_id,
            backendJobId: job.job_id,
            status: job.status,
            progress: job.progress,
            stageLabel: job.stage,
            error: job.error ?? null,
            passwordError:
              job.status === "needs_password"
                ? job.error || "Password required to unlock file."
                : null,
            outputFilename: job.output_filename || it.outputFilename,
            outputContentType: job.output_content_type || it.outputContentType,
            outputSizeBytes: job.output_size_bytes ?? it.outputSizeBytes,
            warnings: job.warnings || it.warnings,
            stats: job.stats || it.stats,
          };
        })
      );
    },
    []
  );

  const runItems = async (targetItems: QueueItem[], combinedMode: boolean) => {
    if (targetItems.length === 0) return;

    if (combinedMode && activeTool === "merge_pdf" && targetItems.length < 2) {
      setSizeRejections(["Merge PDF requires at least 2 valid PDF files."]);
      return;
    }

    // Validate split custom ranges upfront
    if (!combinedMode) {
      for (const it of targetItems) {
        const effTool = activeTool === "smart_convert" ? it.targetTool : activeTool;
        if (effTool === "split_pdf" && it.options.split_mode === "ranges") {
          const pages = it.inspection?.page_count ?? 99999;
          const res = validatePageRanges(it.options.page_range || "", pages);
          if (!res.valid) {
            setSizeRejections([`${it.filename}: ${res.error}`]);
            return;
          }
        }
        if (it.rangeError) {
          setSizeRejections([`${it.filename}: ${it.rangeError}`]);
          return;
        }
      }
    }

    setSizeRejections([]);
    setIsRunningBatch(true);

    const orderedLocalIds = targetItems.map((i) => i.localId);

    setItems((prev) =>
      prev.map((it) =>
        orderedLocalIds.includes(it.localId)
          ? { ...it, status: "running", progress: 15, stageLabel: "Submitting..." }
          : it
      )
    );

    try {
      if (storageMode === "local") {
        const batch = await docforgeClient.submitLocalBatch({
          mode: combinedMode ? "combined" : "per_file",
          toolId: combinedMode ? (activeTool as ToolId) : undefined,
          options: combinedMode ? combinedOptions : undefined,
          items: targetItems,
        });

        setActiveBatchIds((prev) =>
          prev.includes(batch.batch_id) ? prev : [...prev, batch.batch_id]
        );
        applyBatchToItems(batch, orderedLocalIds, combinedMode);

        const stop = docforgeClient.subscribeBatchEvents(
          batch.batch_id,
          (updated) => applyBatchToItems(updated, orderedLocalIds, combinedMode),
          () => setIsRunningBatch(false)
        );
        sseCleanupRef.current.push(stop);
        return;
      }

      if (storageMode === "vercel_blob") {
        const batch = await docforgeClient.submitVercelBlobBatch({
          mode: combinedMode ? "combined" : "per_file",
          toolId: combinedMode ? (activeTool as ToolId) : undefined,
          options: combinedMode ? combinedOptions : undefined,
          items: targetItems,
        });
        setActiveBatchIds((prev) =>
          prev.includes(batch.batch_id) ? prev : [...prev, batch.batch_id]
        );
        applyBatchToItems(batch, orderedLocalIds, combinedMode);
        setIsRunningBatch(false);
        return;
      }

      // stateless_direct
      if (combinedMode) {
        const toolId = activeTool as ToolId;
        const outcome = await docforgeClient.convertStatelessDirect({
          files: targetItems.map((it) => it.file),
          toolId,
          options: {
            ...combinedOptions,
            per_file_ranges: targetItems.map((it) => it.options.page_range || null),
            passwords: targetItems.map((it) => it.password || null),
          },
          passwords: targetItems.map((it) => it.password || null),
        });

        if (outcome.ok) {
          setCombinedResult({
            memoryBlob: outcome.blob,
            memoryDownloadUrl: outcome.objectUrl,
            outputFilename: outcome.outputFilename,
            outputContentType: outcome.contentType,
            outputSizeBytes: outcome.sizeBytes,
            warnings: outcome.warnings,
            stats: outcome.stats,
            running: false,
          });
          setItems((prev) =>
            prev.map((it) =>
              orderedLocalIds.includes(it.localId)
                ? { ...it, status: "completed", progress: 100, passwordError: null }
                : it
            )
          );
        } else if (outcome.needsPassword) {
          const idx = outcome.needsPasswordFileIndex ?? 0;
          const targetId = orderedLocalIds[idx];
          setCombinedResult({ error: outcome.error, running: false });
          setItems((prev) =>
            prev.map((it) =>
              it.localId === targetId
                ? {
                    ...it,
                    status: "needs_password",
                    progress: 0,
                    passwordError: outcome.error || "Password required.",
                  }
                : it
            )
          );
        } else {
          setCombinedResult({ error: outcome.error || "Failed", running: false });
          setItems((prev) =>
            prev.map((it) =>
              orderedLocalIds.includes(it.localId)
                ? { ...it, status: "failed", error: outcome.error }
                : it
            )
          );
        }
        setIsRunningBatch(false);
        return;
      }

      // Per-file stateless_direct
      for (const item of targetItems) {
        const effTool =
          activeTool === "smart_convert"
            ? item.targetTool
            : (activeTool as ToolId);
        if (!effTool) continue;

        const outcome = await docforgeClient.convertStatelessDirect({
          files: [item.file],
          toolId: effTool,
          options: item.options,
          password: item.password || null,
        });

        setItems((prev) =>
          prev.map((it) => {
            if (it.localId !== item.localId) return it;
            if (outcome.ok) {
              return {
                ...it,
                status: "completed",
                progress: 100,
                stageLabel: "Completed",
                memoryBlob: outcome.blob,
                memoryDownloadUrl: outcome.objectUrl,
                outputFilename: outcome.outputFilename,
                outputContentType: outcome.contentType,
                outputSizeBytes: outcome.sizeBytes,
                stats: outcome.stats,
                warnings: outcome.warnings || [],
                error: null,
                passwordError: null,
              };
            }
            if (outcome.needsPassword) {
              return {
                ...it,
                status: "needs_password",
                progress: 0,
                passwordError: outcome.error || "Password required.",
              };
            }
            return {
              ...it,
              status: "failed",
              progress: 100,
              error: outcome.error || "Conversion failed.",
            };
          })
        );
      }
      setIsRunningBatch(false);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Batch submission failed";
      setSizeRejections([message]);
      setItems((prev) =>
        prev.map((it) =>
          orderedLocalIds.includes(it.localId)
            ? { ...it, status: "failed", progress: 0, error: message }
            : it
        )
      );
      setIsRunningBatch(false);
    }
  };

  const handleConvertAll = () => {
    const eligible = items.filter(
      (it) =>
        isFileAcceptedByTool(it.filename, activeTool) &&
        it.inspection?.is_valid !== false &&
        it.inspection?.encryption_kind !== "legacy_office" &&
        (isCombinedTool ||
          it.status === "staged" ||
          it.status === "failed" ||
          (it.status === "needs_password" && Boolean(it.password)))
    );
    void runItems(eligible, isCombinedTool);
  };

  const handleUnlockItem = async (localId: string, password: string) => {
    const target = items.find((it) => it.localId === localId);
    if (!target) return;

    setItems((prev) =>
      prev.map((it) =>
        it.localId === localId
          ? { ...it, password, passwordError: null }
          : it
      )
    );

    if (
      storageMode !== "stateless_direct" &&
      target.backendBatchId &&
      target.backendJobId
    ) {
      try {
        const fileIndex = isCombinedTool
          ? items.findIndex((i) => i.localId === localId)
          : 0;
        const job = await docforgeClient.unlockJob({
          storageMode,
          batchId: target.backendBatchId,
          jobId: target.backendJobId,
          password,
          fileIndex: Math.max(0, fileIndex),
        });

        if (isCombinedTool) {
          applyBatchToItems(
            {
              batch_id: target.backendBatchId,
              created_at: job.created_at,
              expires_at: batchExpiresAt || Date.now() / 1000 + 1200,
              ttl_seconds: 1200,
              status: job.status === "completed" ? "completed" : "running",
              jobs: [job],
            },
            items.map((i) => i.localId),
            true
          );
        } else {
          setItems((prev) =>
            prev.map((it) =>
              it.localId === localId
                ? {
                    ...it,
                    status: job.status,
                    progress: job.progress,
                    stageLabel: job.stage,
                    error: job.error ?? null,
                    passwordError: null,
                    outputFilename: job.output_filename || it.outputFilename,
                    outputContentType: job.output_content_type || it.outputContentType,
                    outputSizeBytes: job.output_size_bytes ?? it.outputSizeBytes,
                    stats: job.stats || it.stats,
                    warnings: job.warnings || it.warnings,
                  }
                : it
            )
          );
        }

        if (
          storageMode === "local" &&
          (job.status === "queued" || job.status === "running")
        ) {
          const stop = docforgeClient.subscribeBatchEvents(
            target.backendBatchId,
            (updated) =>
              applyBatchToItems(
                updated,
                isCombinedTool ? items.map((i) => i.localId) : [localId],
                isCombinedTool
              )
          );
          sseCleanupRef.current.push(stop);
        }
      } catch (err) {
        const message = err instanceof Error ? err.message : "Incorrect password.";
        setItems((prev) =>
          prev.map((it) =>
            it.localId === localId
              ? { ...it, status: "needs_password", passwordError: message }
              : it
          )
        );
      }
      return;
    }

    // Either pre-submit encrypted file OR stateless_direct retry
    const updatedList = items.map((it) =>
      it.localId === localId ? { ...it, password, passwordError: null } : it
    );
    const updatedTarget = updatedList.find((it) => it.localId === localId);
    if (!updatedTarget) return;
    await runItems(isCombinedTool ? updatedList : [updatedTarget], isCombinedTool);
  };

  const handleOpenPreview = async (item: QueueItem) => {
    const dl = docforgeClient.getDownloadUrl(item, storageMode);
    setPreviewState({
      open: true,
      loading: true,
      error: null,
      preview: null,
      downloadUrl: dl,
      filename: item.outputFilename || item.filename,
    });
    try {
      const preview = await docforgeClient.fetchPreview({ item, storageMode });
      setPreviewState((prev) => ({
        ...prev,
        loading: false,
        preview,
      }));
    } catch (err) {
      setPreviewState((prev) => ({
        ...prev,
        loading: false,
        error: err instanceof Error ? err.message : "Preview failed",
      }));
    }
  };

  const handleOpenCombinedPreview = async () => {
    if (!combinedResult?.job && !combinedResult?.memoryBlob) return;
    const pseudoItem: QueueItem = {
      localId: "combined",
      file: items[0]?.file || new File([], "combined.pdf"),
      filename: combinedResult.outputFilename || "combined.pdf",
      sizeBytes: combinedResult.outputSizeBytes || 0,
      detectedFormat: "pdf",
      targetTool: activeTool as ToolId,
      options: combinedOptions,
      inspecting: false,
      inspection: null,
      status: "completed",
      progress: 100,
      backendBatchId: combinedResult.batchId,
      backendJobId: combinedResult.job?.job_id,
      outputFilename: combinedResult.outputFilename,
      outputContentType: combinedResult.outputContentType,
      outputSizeBytes: combinedResult.outputSizeBytes,
      memoryBlob: combinedResult.memoryBlob,
      memoryDownloadUrl: combinedResult.memoryDownloadUrl,
      warnings: combinedResult.warnings || [],
      stats: combinedResult.stats,
    };
    await handleOpenPreview(pseudoItem);
  };

  const handleDownloadAllZip = async () => {
    if (storageMode === "stateless_direct") {
      const zipBlob = await docforgeClient.buildClientSideZip(items);
      const url = URL.createObjectURL(zipBlob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "docforge-batch.zip";
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      return;
    }

    const latestBatchId =
      activeBatchIds[activeBatchIds.length - 1] ||
      items.find((it) => it.backendBatchId)?.backendBatchId;
    if (!latestBatchId) return;
    const zipUrl = docforgeClient.getBatchZipUrl(latestBatchId, storageMode);
    if (zipUrl) {
      window.location.href = zipUrl;
    }
  };

  const handleClearQueue = () => {
    for (const it of items) {
      if (it.memoryDownloadUrl) {
        URL.revokeObjectURL(it.memoryDownloadUrl);
      }
    }
    if (combinedResult?.memoryDownloadUrl) {
      URL.revokeObjectURL(combinedResult.memoryDownloadUrl);
    }
    setItems([]);
    setCombinedResult(null);
    setSizeRejections([]);
  };

  const handleWipe = async () => {
    setWiping(true);
    try {
      await Promise.all(
        activeBatchIds.map((id) =>
          docforgeClient.wipeBatch(id, storageMode).catch(() => undefined)
        )
      );
      setActiveBatchIds([]);
      setBatchExpiresAt(null);
      handleClearQueue();
    } finally {
      setWiping(false);
    }
  };

  const completedItems = useMemo(
    () => items.filter((it) => it.status === "completed"),
    [items]
  );

  const pendingOrConvertibleCount = useMemo(() => {
    if (isCombinedTool) {
      return items.filter(
        (it) =>
          isFileAcceptedByTool(it.filename, activeTool) &&
          it.inspection?.is_valid !== false
      ).length;
    }
    return items.filter(
      (it) =>
        isFileAcceptedByTool(it.filename, activeTool) &&
        it.inspection?.is_valid !== false &&
        it.inspection?.encryption_kind !== "legacy_office" &&
        (it.status === "staged" || it.status === "failed")
    ).length;
  }, [activeTool, isCombinedTool, items]);

  const combinedDownloadUrl = useMemo(() => {
    if (!combinedResult) return null;
    if (storageMode === "local" && combinedResult.job?.job_id) {
      return `/api/engine/jobs/${combinedResult.job.job_id}/download`;
    }
    if (
      storageMode === "vercel_blob" &&
      combinedResult.batchId &&
      combinedResult.job?.job_id
    ) {
      return `/api/web/jobs/${combinedResult.batchId}?action=download&jobId=${encodeURIComponent(
        combinedResult.job.job_id
      )}`;
    }
    return combinedResult.memoryDownloadUrl || null;
  }, [combinedResult, storageMode]);

  const headingTitle =
    activeTool === "smart_convert"
      ? "Smart Convert"
      : activeToolDef?.label || "Workbench";

  const headingDescription =
    activeTool === "smart_convert"
      ? "Drop any Word, PowerPoint, Excel, PDF, or image file to inspect format, unlock passwords, or run OCR."
      : activeToolDef?.description || "";

  const acceptAttr =
    activeTool === "smart_convert"
      ? ALL_ACCEPTED
      : activeToolDef?.acceptAttr || ALL_ACCEPTED;

  const acceptedSummary =
    activeTool === "smart_convert"
      ? "Supports DOCX, DOC, PPTX, PPT, XLSX, XLS, PDF, PNG, JPG, WEBP, TIFF"
      : `Accepts ${activeToolDef?.acceptedExtensions.map((e) => `.${e}`).join(", ")}`;

  const showSharedToolOptions =
    activeTool !== "smart_convert" && activeTool !== "merge_pdf";

  return (
    <div className="flex min-h-screen flex-col bg-[var(--bg-canvas)] text-[var(--ink-primary)]">
      <TopBar
        capabilities={capabilities}
        capabilitiesError={capabilitiesError}
        theme={theme}
        onToggleTheme={toggleTheme}
        wipeSecondsRemaining={wipeSecondsRemaining}
        hasActiveBatch={activeBatchIds.length > 0 || items.length > 0}
        wiping={wiping}
        onWipe={handleWipe}
      />

      <div className="mx-auto flex w-full max-w-[1440px] flex-1 flex-col gap-6 px-4 py-6 sm:px-6 lg:flex-row">
        <ToolboxRail activeTool={activeTool} onSelectTool={handleSelectTool} />

        <main className="min-w-0 flex-1 space-y-5 pb-24">
          <div className="border-b border-[var(--border-hairline)] pb-4">
            <h1 className="font-display text-2xl font-semibold tracking-tight text-[var(--ink-primary)]">
              {headingTitle}
            </h1>
            <p className="mt-1 text-sm text-[var(--ink-secondary)]">
              {headingDescription}
            </p>
          </div>

          <DropzoneStage
            acceptAttr={acceptAttr}
            acceptedSummary={acceptedSummary}
            storageMode={storageMode}
            maxFileMb={maxFileMb}
            onFilesAdded={handleFilesAdded}
            sizeRejections={sizeRejections}
            onDismissRejections={() => setSizeRejections([])}
          />

          {showSharedToolOptions && (
            <section
              aria-label={`${headingTitle} options`}
              className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-4"
            >
              <h2 className="font-display text-sm font-semibold text-[var(--ink-primary)]">
                Conversion settings
              </h2>
              <ItemOptionsDrawer
                itemId={`global-${activeTool}`}
                toolId={activeTool as ToolId}
                options={combinedOptions}
                totalPages={items.length === 1 ? items[0].inspection?.page_count : undefined}
                capabilities={capabilities}
                onChange={(next, rangeErr) => {
                  const changedKeys = (Object.keys(next) as (keyof ConversionOptions)[]).filter(
                    (key) => next[key] !== combinedOptions[key]
                  );
                  setCombinedOptions(next);
                  if (!isCombinedTool) {
                    setItems((prev) =>
                      prev.map((it) => {
                        const patched = { ...it.options };
                        for (const key of changedKeys) {
                          (patched as Record<string, unknown>)[key] = next[key];
                        }
                        return {
                          ...it,
                          options: patched,
                          rangeError: rangeErr ?? null,
                        };
                      })
                    );
                  }
                }}
              />
            </section>
          )}

          {/* Combined output result banner for Merge PDF & Images to PDF */}
          {isCombinedTool && combinedResult && (
            <section
              aria-live="polite"
              className={`rounded-lg border p-4 ${
                combinedResult.error
                  ? "border-[var(--status-error)]/40 bg-[var(--status-error-bg)] text-[var(--status-error)]"
                  : "border-[var(--status-success)]/40 bg-[var(--status-success-bg)] text-[var(--status-success)]"
              }`}
            >
              {combinedResult.error ? (
                <p className="text-sm font-semibold">{combinedResult.error}</p>
              ) : (
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex items-center gap-2.5">
                    <CheckCircle2 className="h-5 w-5 shrink-0" aria-hidden="true" />
                    <div>
                      <p className="font-display text-sm font-semibold text-[var(--ink-primary)]">
                        {combinedResult.outputFilename || "Combined PDF ready"}
                      </p>
                      {combinedResult.outputSizeBytes != null && (
                        <p className="tabular-nums text-xs text-[var(--ink-secondary)]">
                          {formatBytes(combinedResult.outputSizeBytes)}
                        </p>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={handleOpenCombinedPreview}
                      className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3.5 text-sm font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]"
                    >
                      <Eye className="h-4 w-4" aria-hidden="true" />
                      <span>Preview</span>
                    </button>
                    {combinedDownloadUrl && (
                      <a
                        href={combinedDownloadUrl}
                        download={combinedResult.outputFilename || true}
                        className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md bg-[var(--accent-primary)] px-4 text-sm font-semibold text-white hover:bg-[var(--accent-primary-hover)]"
                      >
                        <Download className="h-4 w-4" aria-hidden="true" />
                        <span>Download PDF</span>
                      </a>
                    )}
                  </div>
                </div>
              )}
            </section>
          )}

          {/* Queue list */}
          {items.length > 0 && (
            <section aria-label="Queued documents" className="space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="font-display tabular-nums text-sm font-semibold text-[var(--ink-primary)]">
                  Queue ({items.length} {items.length === 1 ? "file" : "files"})
                </h2>
                <button
                  type="button"
                  onClick={handleClearQueue}
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md px-3 text-sm font-medium text-[var(--ink-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]"
                >
                  <Trash className="h-4 w-4" aria-hidden="true" />
                  <span>Clear queue</span>
                </button>
              </div>

              <div className="space-y-3">
                {items.map((item, idx) => (
                  <QueueItemCard
                    key={item.localId}
                    item={item}
                    index={idx}
                    totalCount={items.length}
                    isSmartConvert={activeTool === "smart_convert"}
                    isReorderable={isReorderable}
                    activeToolId={
                      activeTool === "smart_convert" ? item.targetTool : activeTool
                    }
                    storageMode={storageMode}
                    capabilities={capabilities}
                    downloadUrl={
                      isCombinedTool
                        ? null
                        : docforgeClient.getDownloadUrl(item, storageMode)
                    }
                    onChangeTarget={(id, toolId) => {
                      setItems((prev) =>
                        prev.map((it) =>
                          it.localId === id
                            ? {
                                ...it,
                                targetTool: toolId,
                                options: getDefaultOptionsForTool(toolId),
                                status: "staged",
                                progress: 0,
                              }
                            : it
                        )
                      );
                    }}
                    onChangeOptions={(id, nextOpts, rangeErr) => {
                      setItems((prev) =>
                        prev.map((it) =>
                          it.localId === id
                            ? {
                                ...it,
                                options: nextOpts,
                                rangeError: rangeErr ?? null,
                              }
                            : it
                        )
                      );
                    }}
                    onMoveUp={(i) =>
                      setItems((prev) => reorderQueueItems(prev, i, i - 1))
                    }
                    onMoveDown={(i) =>
                      setItems((prev) => reorderQueueItems(prev, i, i + 1))
                    }
                    onDragReorder={(from, to) =>
                      setItems((prev) => reorderQueueItems(prev, from, to))
                    }
                    onUnlock={handleUnlockItem}
                    onPreview={handleOpenPreview}
                    onRemove={(id) => {
                      setItems((prev) => {
                        const target = prev.find((p) => p.localId === id);
                        if (target?.memoryDownloadUrl) {
                          URL.revokeObjectURL(target.memoryDownloadUrl);
                        }
                        return prev.filter((p) => p.localId !== id);
                      });
                    }}
                  />
                ))}
              </div>
            </section>
          )}
        </main>
      </div>

      {/* Sticky Bottom Batch Action Bar */}
      {items.length > 0 && (
        <div className="sticky bottom-0 z-20 border-t border-[var(--border-hairline)] bg-[var(--bg-surface)]">
          <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
            <div className="tabular-nums text-sm font-medium text-[var(--ink-secondary)]">
              {isCombinedTool ? (
                <span>
                  {items.length} {items.length === 1 ? "file" : "files"} staged for{" "}
                  {headingTitle}
                </span>
              ) : (
                <span>
                  {completedItems.length} of {items.length} ready
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {!isCombinedTool && completedItems.length >= 2 && (
                <button
                  type="button"
                  onClick={handleDownloadAllZip}
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-4 text-sm font-semibold text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]"
                >
                  <Archive className="h-4 w-4" aria-hidden="true" />
                  <span>Download all (.zip)</span>
                </button>
              )}

              <button
                type="button"
                onClick={handleConvertAll}
                disabled={isRunningBatch || pendingOrConvertibleCount === 0}
                className="inline-flex min-h-[44px] items-center gap-2 rounded-md bg-[var(--accent-primary)] px-5 text-sm font-semibold text-white hover:bg-[var(--accent-primary-hover)] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Play className="h-4 w-4" aria-hidden="true" />
                <span>
                  {isRunningBatch
                    ? "Converting..."
                    : isCombinedTool
                      ? headingTitle
                      : "Convert all"}
                </span>
              </button>
            </div>
          </div>
        </div>
      )}

      <PreviewDrawer
        open={previewState.open}
        loading={previewState.loading}
        error={previewState.error}
        preview={previewState.preview}
        downloadUrl={previewState.downloadUrl}
        filename={previewState.filename}
        onClose={() => setPreviewState((prev) => ({ ...prev, open: false }))}
      />
    </div>
  );
}
