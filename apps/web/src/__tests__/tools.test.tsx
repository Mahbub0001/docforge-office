import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { reorderQueueItems, buildQueueItemFromFile } from "../lib/queue-helpers";
import { PreviewDrawer } from "../components/PreviewDrawer";
import { QueueItemCard } from "../components/QueueItemCard";
import { Workbench } from "../components/Workbench";
import type { CapabilitiesResponse, PreviewResponse, QueueItem } from "../lib/types";

const MOCK_CAPS: CapabilitiesResponse = {
  runtime: "local",
  storage_mode: "local",
  max_file_mb: 100,
  max_batch_mb: 300,
  job_ttl_seconds: 1200,
  engines: {
    word_com: true,
    ppt_com: true,
    excel_com: true,
    libreoffice: false,
  },
  ocr: {
    rapidocr: true,
    tesseract_eng: false,
    tesseract_ben: false,
  },
};

describe("Workbench, tool switching, reordering, OCR & password UI", () => {
  beforeEach(() => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(MOCK_CAPS), {
        status: 200,
        headers: { "content-type": "application/json" },
      })
    );
    localStorage.clear();
    document.documentElement.classList.remove("dark");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("reorders queue items cleanly via Move Up / Move Down helper", () => {
    const items = ["a.pdf", "b.pdf", "c.pdf"];
    expect(reorderQueueItems(items, 1, 0)).toEqual(["b.pdf", "a.pdf", "c.pdf"]);
    expect(reorderQueueItems(items, 0, 2)).toEqual(["b.pdf", "c.pdf", "a.pdf"]);
    expect(reorderQueueItems(items, 0, -1)).toEqual(items);
  });

  it("switches tools cleanly between Smart Convert, Word to PPTX, Merge PDF, and Split PDF", async () => {
    render(<Workbench />);

    await waitFor(() => {
      expect(screen.getByText(/MS Office/i)).toBeInTheDocument();
    });

    expect(screen.getByRole("heading", { name: "Smart Convert" })).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: /Word to PPTX/i })[0]);
    expect(screen.getByRole("heading", { name: "Word to PPTX" })).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: /Merge PDF/i })[0]);
    expect(screen.getByRole("heading", { name: "Merge PDF" })).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: /Split PDF/i })[0]);
    expect(screen.getByRole("heading", { name: "Split PDF" })).toBeInTheDocument();
  });

  it("persists dark mode toggle in localStorage and html class", async () => {
    render(<Workbench />);
    await waitFor(() => {
      expect(screen.getByText(/MS Office/i)).toBeInTheDocument();
    });
    const toggle = screen.getByRole("button", { name: /Switch to dark mode/i });
    fireEvent.click(toggle);
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(localStorage.getItem("docforge-theme")).toBe("dark");
  });

  it("renders scanned PDF OCR controls and inline password unlock with aria-describedby error", async () => {
    const file = new File(["pdf"], "scan_locked.pdf", { type: "application/pdf" });
    const baseItem = buildQueueItemFromFile(file, "pdf_to_docx", "item-1");
    const item: QueueItem = {
      ...baseItem,
      status: "needs_password",
      passwordError: "Incorrect password.",
      inspection: {
        filename: "scan_locked.pdf",
        size_bytes: 3,
        detected_format: "pdf",
        mime_type: "application/pdf",
        is_valid: true,
        is_encrypted: true,
        encryption_kind: "pdf",
        page_count: 4,
        pdf_type: "scanned",
        warnings: [],
        recommended_tools: ["pdf_to_docx"],
      },
    };

    const onChangeOptions = vi.fn();
    const onUnlock = vi.fn().mockResolvedValue(undefined);
    const onMoveUp = vi.fn();
    const onMoveDown = vi.fn();

    render(
      <QueueItemCard
        item={item}
        index={1}
        totalCount={3}
        isSmartConvert={false}
        isReorderable={true}
        activeToolId="pdf_to_docx"
        storageMode="local"
        capabilities={MOCK_CAPS}
        downloadUrl={null}
        onChangeTarget={vi.fn()}
        onChangeOptions={onChangeOptions}
        onMoveUp={onMoveUp}
        onMoveDown={onMoveDown}
        onDragReorder={vi.fn()}
        onUnlock={onUnlock}
        onPreview={vi.fn()}
        onRemove={vi.fn()}
      />
    );

    // Accessible Move Up / Move Down buttons
    fireEvent.click(screen.getByRole("button", { name: "Move scan_locked.pdf up" }));
    expect(onMoveUp).toHaveBeenCalledWith(1);
    fireEvent.click(screen.getByRole("button", { name: "Move scan_locked.pdf down" }));
    expect(onMoveDown).toHaveBeenCalledWith(1);

    // Scanned PDF OCR toggle + language selector
    expect(screen.getByText(/Scanned PDF detected/i)).toBeInTheDocument();
    const ocrCheckbox = screen.getByLabelText("Enable OCR");
    fireEvent.click(ocrCheckbox);
    expect(onChangeOptions).toHaveBeenCalledWith(
      "item-1",
      expect.objectContaining({ ocr_enabled: true })
    );

    // Inline password input with aria-describedby error & submit
    const pwInput = screen.getByLabelText("PDF password required");
    expect(pwInput).toHaveAttribute("aria-describedby", "pw-error-item-1");
    expect(screen.getByText("Incorrect password.")).toHaveAttribute(
      "id",
      "pw-error-item-1"
    );
    fireEvent.change(pwInput, { target: { value: "secret123" } });
    fireEvent.click(screen.getByRole("button", { name: "Unlock and convert" }));

    await waitFor(() => {
      expect(onUnlock).toHaveBeenCalledWith("item-1", "secret123");
    });
  });

  it("blocks >4 MB files upfront in stateless_direct mode", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          ...MOCK_CAPS,
          runtime: "vercel",
          storage_mode: "stateless_direct",
        }),
        { status: 200, headers: { "content-type": "application/json" } }
      )
    );

    const { container } = render(<Workbench />);
    await waitFor(() => {
      expect(screen.getByText(/Direct <=4 MB/i)).toBeInTheDocument();
    });

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    const bigFile = new File(["x"], "huge_deck.pptx");
    Object.defineProperty(bigFile, "size", { value: 5 * 1024 * 1024 });

    fireEvent.change(input, { target: { files: [bigFile] } });

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("4 MB");
    });
  });

  it("renders PreviewDrawer slide outline cards and compression stats", () => {
    const preview: PreviewResponse = {
      kind: "slides_summary",
      total_pages: 2,
      rendered_pages: 2,
      pages: [],
      slides: [
        {
          index: 1,
          title: "Quarterly Overview",
          bullets: ["Revenue grew 18%"],
          has_table: true,
          has_image: false,
        },
      ],
      paragraphs: [],
      warnings: [],
      stats: {
        original_bytes: 1024 * 1024,
        compressed_bytes: 512 * 1024,
        saved_percent: 50,
        slide_count: 1,
      },
    };

    render(
      <PreviewDrawer
        open={true}
        loading={false}
        error={null}
        preview={preview}
        downloadUrl="/api/engine/jobs/1/download"
        filename="deck.pptx"
        onClose={vi.fn()}
      />
    );

    expect(screen.getByText("Quarterly Overview")).toBeInTheDocument();
    expect(screen.getByText("Table")).toBeInTheDocument();
    expect(screen.getByText(/Size reduced:.*-50%/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download" })).toHaveAttribute(
      "href",
      "/api/engine/jobs/1/download"
    );
  });

  it("filters incompatible staged files when switching from Smart Convert to Merge PDF", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      if (String(url).includes("/capabilities")) {
        return new Response(JSON.stringify(MOCK_CAPS), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({
          files: [
            {
              filename: "notes.docx",
              size_bytes: 4,
              detected_format: "docx",
              mime_type:
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
              is_valid: true,
              is_encrypted: false,
              warnings: [],
              recommended_tools: ["docx_to_pdf"],
            },
            {
              filename: "brief.pdf",
              size_bytes: 4,
              detected_format: "pdf",
              mime_type: "application/pdf",
              is_valid: true,
              is_encrypted: false,
              page_count: 2,
              pdf_type: "native_text",
              warnings: [],
              recommended_tools: ["pdf_to_docx"],
            },
          ],
        }),
        { status: 200, headers: { "content-type": "application/json" } }
      );
    });

    const { container } = render(<Workbench />);
    await waitFor(() => {
      expect(screen.getByText(/MS Office/i)).toBeInTheDocument();
    });

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    const docxFile = new File(["docx"], "notes.docx");
    const pdfFile = new File(["pdf"], "brief.pdf");
    fireEvent.change(input, { target: { files: [docxFile, pdfFile] } });

    await waitFor(() => {
      expect(screen.getByText("notes.docx")).toBeInTheDocument();
      expect(screen.getByText("brief.pdf")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalled();

    fireEvent.click(screen.getAllByRole("button", { name: /Merge PDF/i })[0]);

    expect(screen.queryByText("notes.docx")).not.toBeInTheDocument();
    expect(screen.getByText("brief.pdf")).toBeInTheDocument();
    expect(screen.getByText(/Queue \(1 file\)/i)).toBeInTheDocument();
  });
});
