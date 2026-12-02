export default function Loading() {
  return (
    <div className="min-h-screen bg-[var(--bg-canvas)] text-[var(--ink-primary)]">
      <div className="h-14 border-b border-[var(--border-hairline)] bg-[var(--bg-surface)]" />
      <div className="mx-auto flex max-w-[1440px] gap-6 px-6 py-6">
        <div className="hidden h-96 w-[240px] rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] lg:block" />
        <div className="flex-1 space-y-4">
          <div className="h-16 rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)]" />
          <div className="h-52 rounded-lg border border-dashed border-[var(--border-hairline)] bg-[var(--bg-surface)]" />
        </div>
      </div>
    </div>
  );
}
